"""Run controlled methods on HypoEvolve; use --fixture for offline protocol checks."""
import argparse
import hashlib
import importlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from CycleResearcher.code.run import save
from HypoEvolve.code.task import digest
from .client import chat_client
from .fixture import FixtureChat
from .models import DEFAULT_REQUESTS, ModelRequests, RoleClient, load_env
from .registry import METHODS, load
from .runtime import Budget, BudgetExceeded, Context
from .costs import usage_summary
from HypoEvolve.code.frozen import public_context


def read_profile(path):
    if path is None:
        return {"profile": "method-defaults", "methods": {}, "budget": {}}
    profile = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(profile, dict) or set(profile) - {"profile", "methods", "budget"}:
        raise ValueError("Unknown profile fields")
    if not isinstance(profile.get("methods", {}), dict) or not isinstance(profile.get("budget", {}), dict):
        raise ValueError("Profile methods and budget must be JSON objects")
    if set(profile.get("methods", {})) - set(METHODS):
        raise ValueError("Unknown method in profile")
    Budget(**profile.get("budget", {}))
    for method, config in profile.get("methods", {}).items():
        module, _, _ = load(method)
        if not isinstance(config, dict) or set(config) - set(module.DEFAULTS):
            raise ValueError(f"Unknown configuration keys for {method}")
    return profile


def git_revision():
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], text=True, encoding="utf-8", stderr=subprocess.DEVNULL))
        return {"commit": revision, "dirty": dirty}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}


def code_fingerprints(algorithm, adapter):
    """Identify current source even when the working tree is not committed yet."""
    from .registry import METHODS as registry
    root = Path(__file__).resolve().parents[2]
    names = [entry[0] for entry in registry.values()]
    names += [entry[1] for entry in registry.values()]
    names += [__name__, "shared.experiments.runtime", "shared.experiments.client", "shared.experiments.registry", "shared.experiments.fixture", "shared.experiments.models",
              type(adapter).__module__, "HypoEvolve.code.prompts", "CycleResearcher.code.tasks",
              "CycleResearcher.code.workflow", "EvoDiverse.code.search", "EvoDiverse.code.scoring",
              "HypoEvolve.code.frozen", "shared.experiments.costs"]
    files = {Path(importlib.import_module(name).__file__).resolve() for name in names}
    files.add(Path(algorithm.__file__).resolve())
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(files)}


def prepare(method, task_id, *, knowledge=None, task_file=None, profile=None, fixture=False,
            model=None, seed=42, temperature=None, training_cutoff=None,
            token_parameter="max_completion_tokens", json_mode=True, requests=None):
    profile = profile or {"profile": "method-defaults", "methods": {}, "budget": {}}
    algorithm, create_adapter, label = load(method)
    adapter = create_adapter(task_id, knowledge, task_file)
    config = {**algorithm.DEFAULTS, **profile.get("methods", {}).get(method, {})}
    if method == "evodiverse":
        config["seed"] = seed
    budget_options = dict(profile.get("budget", {}))
    if method == "moose_chem" and not adapter.records:
        raise ValueError("MOOSE needs actual frozen inspiration records")
    if requests is not None:
        if model is not None or temperature is not None or training_cutoff is not None or token_parameter != "max_completion_tokens" or not json_mode:
            raise ValueError("Use the request JSON file for model/transport settings; do not combine it with CLI request overrides")
        if not isinstance(requests, ModelRequests):
            requests = ModelRequests(requests, "hypoevolve")
        if requests.task != adapter.name:
            raise ValueError("Model request file belongs to a different task")
        client = RoleClient(requests, method, budget_options.get("max_completion_tokens"),
                            require_credentials=not fixture, client_override=FixtureChat() if fixture else None)
        budget_options["max_completion_tokens"] = max(s["max_completion_tokens"] for s in client.specs.values())
        routing = client.public_metadata()
        models = {s["model"] for s in client.specs.values()}
        model_metadata = {"model": "protocol-fixture" if fixture else next(iter(models)) if len(models) == 1 else None,
                          "comparison_mode": requests.mode, "model_routing": routing,
                          "model_request_file": str(requests.path.resolve()), "model_request_hash": digest(requests.data)}
        for field in ("known_training_cutoff", "temperature", "json_mode"):
            values = {s[field] for s in client.specs.values()}
            model_metadata[field] = next(iter(values)) if len(values) == 1 else None
        token_fields = {"max_output_tokens" if s["api"] == "responses" else s["token_parameter"] for s in client.specs.values()}
        model_metadata["token_parameter"] = next(iter(token_fields)) if len(token_fields) == 1 else None
    else:
        if not fixture and not model:
            raise ValueError("Provide --requests / task request configuration, or --model for legacy CLI mode")
        legacy_budget = Budget(**budget_options)
        client = FixtureChat() if fixture else chat_client(model, legacy_budget.max_completion_tokens, temperature, token_parameter, json_mode)
        model_metadata = {"model": "protocol-fixture" if fixture else model, "comparison_mode": "shared_backbone",
                          "model_routing": None, "model_request_file": None, "model_request_hash": None,
                          "known_training_cutoff": training_cutoff, "temperature": temperature,
                          "token_parameter": token_parameter, "json_mode": json_mode}
    budget = Budget(**budget_options)
    return algorithm, adapter, label, config, budget, client, model_metadata


def execute(method, task_id, output, *, knowledge=None, task_file=None, profile=None, fixture=False,
            model=None, seed=42, temperature=None, training_cutoff=None,
            token_parameter="max_completion_tokens", json_mode=True, requests=None, log_level="full"):
    if log_level not in ("full", "summary"):
        raise ValueError("log_level must be full or summary")
    algorithm, adapter, label, config, budget, client, model_metadata = prepare(
        method, task_id, knowledge=knowledge, task_file=task_file, profile=profile, fixture=fixture,
        model=model, seed=seed, temperature=temperature, training_cutoff=training_cutoff,
        token_parameter=token_parameter, json_mode=json_mode, requests=requests)
    # Refuse to overwrite a run, including partial journals and frozen selections.
    output.mkdir(parents=True, exist_ok=False)
    mode = "fixture" if fixture else "live"
    metadata = {"schema_version": 1, "method": method, "method_label": label,
        "execution_mode": mode, "task": adapter.task, "evidence": adapter.evidence,
        "input_hash": adapter.input_hash, "config": config, "profile": (profile or {}).get("profile", "method-defaults"),
        "shared_prompt": adapter.common_prompt(), "shared_prompt_hash": digest(adapter.common_prompt()),
        "prompt_policy": adapter.prompt_metadata() if hasattr(adapter, "prompt_metadata") else None,
        **model_metadata, "scheduler_seed": seed, "python": sys.version, "git": git_revision(),
        "source_files": code_fingerprints(algorithm, adapter), "log_level": log_level}
    save(metadata, output / "inputs.json")
    started = time.monotonic()
    status, error, details = "complete", None, None
    with (output / "events.jsonl").open("x", encoding="utf-8", buffering=1) as log:
        def emit(kind, data):
            if log_level == "summary":
                data = dict(data)
                event_type = kind.rsplit(":", 1)[-1]
                if event_type == "request":
                    if "payload" in data:
                        data["payload_hash"] = digest(data["payload"])
                    data.pop("prompt", None)
                    data.pop("payload", None)
                if event_type == "response":
                    if "raw" in data:
                        data["raw_response_hash"] = digest(data["raw"])
                    data.pop("raw", None)
                data.pop("output_text", None)
            log.write(json.dumps({"event": kind, "data": data}, ensure_ascii=False, allow_nan=False) + "\n")

        ctx = Context(adapter, client, budget, seed, emit)
        try:
            details = algorithm.run(ctx, config)
            if ctx.selected is None:
                status = "no_valid_candidate"
        except BudgetExceeded as exc:
            status, error = "budget_exhausted", str(exc)
        except (Exception, KeyboardInterrupt) as exc:
            status = "interrupted" if isinstance(exc, KeyboardInterrupt) else "failed"
            error = f"{type(exc).__name__}: {exc}"
        result = {**ctx.result(), "schema_version": 1, "method": method, "method_label": label,
            "comparison_mode": model_metadata["comparison_mode"], "model_request_hash": model_metadata["model_request_hash"],
            "model_routing": model_metadata["model_routing"],
            "execution_mode": mode, "status": status, "error": error, "input_hash": adapter.input_hash,
            "task_id": task_id, "method_details": details, "elapsed_seconds": time.monotonic() - started}
        result["usage_summary"] = usage_summary(result["calls"], elapsed_seconds=result["elapsed_seconds"],
                                                 successful_candidates=len(ctx.archive))
        if log_level == "summary":
            for call in result["calls"]:
                call.pop("output_text", None)
        emit("finished", {"status": status, "selected": ctx.selected, "error": error})
    # Freeze before any evaluator is constructed or opened.
    exported = [adapter.export(candidate) for candidate in ctx.archive.values()]
    with (output / "candidates.jsonl").open("x", encoding="utf-8") as stream:
        for candidate in exported:
            stream.write(json.dumps(candidate, ensure_ascii=False, allow_nan=False) + "\n")
    if ctx.selected is not None:
        frozen = {"schema_version": 1, "method": method, "execution_mode": mode, "status": status,
                  "comparison_mode": model_metadata["comparison_mode"], "model_request_hash": model_metadata["model_request_hash"],
                  "input_hash": adapter.input_hash, "selected": ctx.selected,
                  "answer": adapter.export(ctx.archive[ctx.selected]), "pool_hash": digest(exported),
                  "public_context_hash": digest(public_context(metadata))}
        frozen["answer_hash"] = digest(frozen["answer"])
        save(frozen, output / "selection.json")
    save(result, output / "result.json")
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--method", nargs="+", choices=[*METHODS, "all"], required=True)
    cli.add_argument("--ids", nargs="+", required=True, help="Public task IDs, e.g. C003 C020")
    cli.add_argument("--task-file", type=Path)
    evidence = cli.add_mutually_exclusive_group(required=True)
    evidence.add_argument("--knowledge", type=Path, help="Frozen evidence packet directory")
    evidence.add_argument("--closed-book", action="store_true", help="Explicit empty evidence condition; MOOSE is unavailable")
    cli.add_argument("--config", type=Path, help="Checked-in profile JSON")
    cli.add_argument("--output-dir", type=Path, help="New local run root; not needed with --check")
    cli.add_argument("--requests", type=Path, help="Task request JSON; default HypoEvolve/model_requests.json unless --model is explicit")
    cli.add_argument("--env-file", type=Path, help="Local secrets file; default repository .env")
    cli.add_argument("--check", action="store_true", help="Validate local task, evidence, requests and key presence; no network calls or output directory")
    cli.add_argument("--fixture", action="store_true", help="Deterministic protocol test, NOT a scientific experiment")
    cli.add_argument("--log-level", choices=("full", "summary"), default="full")
    cli.add_argument("--model", help="Legacy single-model CLI mode; cannot combine with --requests")
    cli.add_argument("--seed", type=int, default=42, help="Scheduler seed; does not seed the remote model")
    cli.add_argument("--temperature", type=float)
    cli.add_argument("--training-cutoff", help="Known model training cutoff; omitted means unknown")
    cli.add_argument("--token-parameter", choices=("max_completion_tokens", "max_tokens"))
    cli.add_argument("--no-json-mode", action="store_true", help="For endpoints without response_format support")
    args = cli.parse_args()
    try:
        load_env(args.env_file)
        if args.requests and args.model:
            raise ValueError("Choose --requests or the legacy --model flag")
        request_file = args.requests or (None if args.model else DEFAULT_REQUESTS)
        requests = ModelRequests(request_file, "hypoevolve") if request_file and request_file.exists() else None
        if request_file and not request_file.exists():
            raise ValueError("Model request file does not exist")
        if requests and (args.temperature is not None or args.training_cutoff is not None or args.token_parameter or args.no_json_mode):
            raise ValueError("Edit the request JSON for temperature, cutoff and transport settings; CLI overrides would hide the configuration")
        model = args.model or (os.getenv("HYPOTHESIS_MODEL") if requests is None else None)
        if not args.check and args.output_dir is None:
            raise ValueError("Provide --output-dir for an experiment")
        profile = read_profile(args.config)
        methods = list(METHODS) if "all" in args.method else list(dict.fromkeys(args.method))
        if args.closed_book and "moose_chem" in methods:
            raise ValueError("MOOSE needs actual inspiration records; select other methods for closed-book")
        # Preflight every selected run before the first potentially paid request.
        for task_id in dict.fromkeys(args.ids):
            for method in methods:
                _, adapter, _, _, budget, _, models = prepare(method, task_id,
                    knowledge=args.knowledge, task_file=args.task_file, profile=profile, fixture=args.fixture,
                    model=model, seed=args.seed, temperature=args.temperature, training_cutoff=args.training_cutoff,
                    token_parameter=args.token_parameter or "max_completion_tokens", json_mode=not args.no_json_mode,
                    requests=requests)
                if args.check:
                    print(f"{task_id} ({adapter.task['tcga']}) {method}: local checks OK; "
                          f"evidence={len(adapter.records)}; model={models['model'] or 'see roles'}; "
                          f"condition={models['comparison_mode']}; max_calls={budget.max_calls}; "
                          f"completion_cap={budget.max_completion_tokens}")
        if args.check:
            print("No API request sent. Endpoint availability, quota and actual model ID are not checked.")
            return
        args.output_dir.mkdir(parents=True, exist_ok=False)
        failed = False
        for task_id in dict.fromkeys(args.ids):
            for method in methods:
                result = execute(method, task_id, args.output_dir / task_id / method,
                    knowledge=args.knowledge, task_file=args.task_file, profile=profile, fixture=args.fixture,
                    model=model, seed=args.seed, temperature=args.temperature, training_cutoff=args.training_cutoff,
                    token_parameter=args.token_parameter or "max_completion_tokens", json_mode=not args.no_json_mode,
                    requests=requests, log_level=args.log_level)
                print(f"{task_id} {method}: {result['status']}; mode={result['execution_mode']}; "
                      f"calls={len(result['calls'])}; candidates={len(result['archive'])}; selected={result['selected']}")
                if result["error"]:
                    print(result["error"], file=sys.stderr)
                failed |= result["status"] != "complete"
        if failed:
            cli.exit(1)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        cli.exit(1, f"Setup failed: {exc}\n")


if __name__ == "__main__":
    main()
