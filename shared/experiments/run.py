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
from .registry import METHODS, load
from .runtime import Budget, BudgetExceeded, Context


def read_profile(path):
    if path is None:
        return {"profile": "method-defaults", "methods": {}, "budget": {}}
    profile = json.loads(path.read_text(encoding="utf-8-sig"))
    if set(profile) - {"profile", "methods", "budget"}:
        raise ValueError("Unknown profile fields")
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
    names += [__name__, "shared.experiments.runtime", "shared.experiments.client", "shared.experiments.registry", "shared.experiments.fixture",
              type(adapter).__module__, "HypoEvolve.code.prompts", "CycleResearcher.code.tasks",
              "CycleResearcher.code.workflow", "EvoDiverse.code.search", "EvoDiverse.code.scoring"]
    files = {Path(importlib.import_module(name).__file__).resolve() for name in names}
    files.add(Path(algorithm.__file__).resolve())
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(files)}


def execute(method, task_id, output, *, knowledge=None, task_file=None, profile=None, fixture=False,
            model=None, seed=42, temperature=None, training_cutoff=None,
            token_parameter="max_completion_tokens", json_mode=True):
    profile = profile or {"profile": "method-defaults", "methods": {}, "budget": {}}
    algorithm, create_adapter, label = load(method)
    adapter = create_adapter(task_id, knowledge, task_file)
    config = {**algorithm.DEFAULTS, **profile.get("methods", {}).get(method, {})}
    if method == "evodiverse":
        config["seed"] = seed
    budget = Budget(**profile.get("budget", {}))
    if not fixture and not model:
        raise ValueError("Provide --model (or HYPOTHESIS_MODEL) for a live run")
    # Refuse to overwrite a run, including partial journals and frozen selections.
    output.mkdir(parents=True, exist_ok=False)
    mode = "fixture" if fixture else "live"
    metadata = {"schema_version": 1, "method": method, "method_label": label,
        "execution_mode": mode, "task": adapter.task, "evidence": adapter.evidence,
        "input_hash": adapter.input_hash, "config": config, "profile": profile.get("profile"),
        "shared_prompt": adapter.common_prompt(), "shared_prompt_hash": digest(adapter.common_prompt()),
        "model": "protocol-fixture" if fixture else model, "known_training_cutoff": training_cutoff,
        "temperature": temperature, "scheduler_seed": seed, "token_parameter": token_parameter,
        "json_mode": json_mode, "python": sys.version, "git": git_revision(),
        "source_files": code_fingerprints(algorithm, adapter)}
    save(metadata, output / "inputs.json")
    client = FixtureChat() if fixture else chat_client(model, budget.max_completion_tokens, temperature, token_parameter, json_mode)
    started = time.monotonic()
    status, error, details = "complete", None, None
    with (output / "events.jsonl").open("x", encoding="utf-8", buffering=1) as log:
        def emit(kind, data):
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
            "execution_mode": mode, "status": status, "error": error, "input_hash": adapter.input_hash,
            "task_id": task_id, "method_details": details, "elapsed_seconds": time.monotonic() - started}
        emit("finished", {"status": status, "selected": ctx.selected, "error": error})
    # Freeze before any evaluator is constructed or opened.
    exported = [adapter.export(candidate) for candidate in ctx.archive.values()]
    with (output / "candidates.jsonl").open("x", encoding="utf-8") as stream:
        for candidate in exported:
            stream.write(json.dumps(candidate, ensure_ascii=False, allow_nan=False) + "\n")
    if ctx.selected is not None:
        frozen = {"schema_version": 1, "method": method, "execution_mode": mode, "status": status,
                  "input_hash": adapter.input_hash, "selected": ctx.selected,
                  "answer": adapter.export(ctx.archive[ctx.selected]), "pool_hash": digest(exported)}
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
    cli.add_argument("--output-dir", type=Path, required=True, help="New local run root")
    cli.add_argument("--fixture", action="store_true", help="Deterministic protocol test, NOT a scientific experiment")
    cli.add_argument("--model", default=os.getenv("HYPOTHESIS_MODEL"))
    cli.add_argument("--seed", type=int, default=42, help="Scheduler seed; does not seed the remote model")
    cli.add_argument("--temperature", type=float)
    cli.add_argument("--training-cutoff", help="Known model training cutoff; omitted means unknown")
    cli.add_argument("--token-parameter", choices=("max_completion_tokens", "max_tokens"), default="max_completion_tokens")
    cli.add_argument("--no-json-mode", action="store_true", help="For endpoints without response_format support")
    args = cli.parse_args()
    try:
        if not args.fixture and not args.model:
            raise ValueError("Provide --model or HYPOTHESIS_MODEL; --fixture is only for protocol tests")
        profile = read_profile(args.config)
        methods = list(METHODS) if "all" in args.method else list(dict.fromkeys(args.method))
        if args.closed_book and "moose_chem" in methods:
            raise ValueError("MOOSE needs actual inspiration records; select other methods for closed-book")
        args.output_dir.mkdir(parents=True, exist_ok=False)
        failed = False
        for task_id in dict.fromkeys(args.ids):
            for method in methods:
                result = execute(method, task_id, args.output_dir / task_id / method,
                    knowledge=args.knowledge, task_file=args.task_file, profile=profile, fixture=args.fixture,
                    model=args.model, seed=args.seed, temperature=args.temperature, training_cutoff=args.training_cutoff,
                    token_parameter=args.token_parameter, json_mode=not args.no_json_mode)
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
