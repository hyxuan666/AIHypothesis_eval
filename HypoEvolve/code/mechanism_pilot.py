"""Small development pilot orchestration, with an explicit preflight budget."""
import argparse
import copy
import json
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

from shared.experiments.models import ModelRequests, load_env
from shared.experiments.run import execute, prepare, read_profile
from .case_report import build_reports
from .frozen import load_frozen, read_json, scientific_view
from .llm_evaluate import EvaluationStopped, evaluate_run, read_config

ROOT = Path(__file__).resolve().parents[2]
METHODS = ("direct", "generate_rank", "bioverge", "hypoevolve", "evodiverse")
TASKS = ("C003", "C020")


def initialize(output, old_root, search_config, evaluator_config):
    output = Path(output).resolve()
    path = output / "batch.json"
    if path.exists():
        return read_json(path)
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for result_path in sorted(Path(old_root).resolve().rglob("result.json")):
        r = read_json(result_path)
        rows.append({"cohort": "legacy_v1_gpt6luna", "task_id": r["task_id"], "method": r["method"],
                     "run_dir": str(result_path.parent), "analysis_dir": str(output / "legacy_evaluation" / r["task_id"] / r["method"]),
                     "scores": str(ROOT / "HypoEvolve/local/offline-evaluation/verified_scores.tsv"),
                     "crosswalk": str(ROOT / "HypoEvolve/data/releases/v1/evaluation/target_crosswalk.tsv")})
    for task in TASKS:
        for method in METHODS:
            run = output / task / method
            rows.append({"cohort": "new_v2_gpt5.6luna", "task_id": task, "method": method,
                         "run_dir": str(run), "analysis_dir": str(run),
                         "scores": str(ROOT / "HypoEvolve/local/offline-evaluation/v2/verified_scores.tsv"),
                         "crosswalk": str(ROOT / "HypoEvolve/data/evaluation/target_crosswalk.tsv")})
    manifest = {"schema_version": 1, "purpose": "development_only_not_heldout", "runs": rows,
                "search_requests": str(Path(search_config).resolve()), "evaluator_requests": str(Path(evaluator_config).resolve()),
                "profile": str(ROOT / "HypoEvolve/configs/mechanism_pilot.json"),
                "evidence": str(ROOT / "HypoEvolve/local/evidence-by-task"),
                "hgnc": str(ROOT / "HypoEvolve/local/audit-inputs/hgnc_complete_set.txt"),
                "limits": {"search_calls": 400, "posthoc_calls": 278, "posthoc_max_candidates": 139}}
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def preflight(output, manifest):
    requests = ModelRequests(Path(manifest["search_requests"]), "hypoevolve")
    evaluator = read_config(manifest["evaluator_requests"])
    if evaluator["model"] != "gpt-6-sol":
        raise ValueError("Pinned evaluator must be gpt-6-sol; no automatic model substitution")
    profile = read_profile(Path(manifest["profile"]))
    old_candidates, old_calls, old_tokens = 0, 0, 0
    for entry in manifest["runs"]:
        if entry["cohort"].startswith("new_"):
            *_, metadata = prepare(entry["method"], entry["task_id"], knowledge=Path(manifest["evidence"]),
                                   requests=requests, profile=profile)
            if metadata["model"] != "gpt-5.6-luna":
                raise ValueError("Pinned experiment model must be gpt-5.6-luna")
        else:
            result = read_json(Path(entry["run_dir"]) / "result.json")
            if result["status"] == "complete":
                old_candidates += len(load_frozen(Path(entry["run_dir"]))["candidates"])
            if entry["method"] in METHODS:
                old_calls += len(result["calls"])
                old_tokens += result["tokens_reported"]["total_tokens"]
        for key in ("scores", "crosswalk"):
            if not Path(entry[key]).exists():
                raise ValueError("Missing required frozen material: " + key)
    search_expected = 126
    estimate = round(old_tokens / old_calls * search_expected)
    # A transparent character-based range is only a planning estimate, never
    # presented as provider-token accounting or a hard total-token budget.
    input_chars = []
    from .llm_evaluate import evaluation_prompt
    for entry in manifest["runs"]:
        if entry["cohort"].startswith("legacy_"):
            r = read_json(Path(entry["run_dir"]) / "result.json")
            if r["status"] != "complete":
                continue
            source = load_frozen(Path(entry["run_dir"]))
            for c in source["candidates"]:
                input_chars.append(len(json.dumps({**source["context"], "candidate": scientific_view(c)}, ensure_ascii=False)) + len(evaluation_prompt()))
    mean_chars = sum(input_chars) / len(input_chars)
    n = old_candidates + 50
    budget = {"search_model": "gpt-5.6-luna", "evaluator_model": evaluator["model"],
              "old_frozen_candidates": old_candidates, "new_expected_candidates": 50, "new_max_candidates": 58,
              "new_runs": 10, "search_expected_calls": search_expected, "search_algorithm_upper_calls": 150,
              "search_hard_call_cap": manifest["limits"]["search_calls"],
              "search_estimated_tokens": estimate, "search_estimated_token_range": [round(.7 * estimate), round(1.5 * estimate)],
              "posthoc_expected_calls": n, "posthoc_hard_call_cap": manifest["limits"]["posthoc_calls"],
              "posthoc_estimated_token_range": [round(n * (mean_chars / 4 + 1500)), round(n * (mean_chars / 1.5 + 3500))],
              "per_search_completion_cap": 8192, "per_evaluation_completion_cap": evaluator["max_completion_tokens"],
              "usd": "unavailable", "note": "Token ranges are estimates. Call and per-request output caps do not cap total input+output tokens. No prices supplied. No PubMed requests."}
    (Path(output) / "audit/budget_preflight.json").write_text(json.dumps(budget, ensure_ascii=False, indent=2), encoding="utf-8")
    return budget


def run_search(output, manifest, fixture=False):
    requests = ModelRequests(Path(manifest["search_requests"]), "hypoevolve")
    profile = read_profile(Path(manifest["profile"]))
    used = sum(len(read_json(Path(e["run_dir"]) / "result.json")["calls"]) for e in manifest["runs"]
               if e["cohort"].startswith("new_") and (Path(e["run_dir"]) / "result.json").exists())
    for entry in manifest["runs"]:
        if not entry["cohort"].startswith("new_"):
            continue
        if entry.get("include_in_search") is False:
            continue
        run = Path(entry["run_dir"])
        if (run / "result.json").exists():
            result = read_json(run / "result.json")
            if result.get("error") and any(c.get("status") == "failed" for c in result["calls"]):
                raise EvaluationStopped("Previous search API failure; investigate before continuing")
            continue
        if run.exists():
            raise EvaluationStopped("Partial run directory exists without a result; preserve and investigate")
        remaining = manifest["limits"]["search_calls"] - used
        if remaining < profile["budget"]["max_calls"]:
            raise EvaluationStopped("Search call budget too small for next run")
        result = execute(entry["method"], entry["task_id"], run, knowledge=Path(manifest["evidence"]),
                         profile=profile, fixture=fixture, requests=requests, log_level="full")
        used += len(result["calls"])
        print(json.dumps({"phase": "search", "task": entry["task_id"], "method": entry["method"], "status": result["status"],
                          "calls": len(result["calls"]), "candidates": len(result["archive"]), "selected": result["selected"]}), flush=True)
        if result["status"] == "budget_exhausted" or any(c.get("status") == "failed" for c in result["calls"]):
            raise EvaluationStopped("Search budget/API failure; no model substitution or protocol relaxation")
    return used


def run_evaluations(output, manifest):
    spec = read_config(manifest["evaluator_requests"])
    if spec["model"] != "gpt-6-sol":
        raise ValueError("Wrong pinned evaluator model")
    used, count = 0, 0
    for entry in manifest["runs"]:
        run = Path(entry["run_dir"])
        if not (run / "result.json").exists() or read_json(run / "result.json")["status"] != "complete":
            continue
        pool = load_frozen(run)
        count += len(pool["candidates"])
    if count > manifest["limits"]["posthoc_max_candidates"]:
        raise EvaluationStopped("Frozen candidate count exceeds authorized pilot budget")
    for entry in manifest["runs"]:
        path = Path(entry["analysis_dir"]) / "llm_evaluation_calls.jsonl"
        if path.exists():
            used += len(path.read_text(encoding="utf-8").splitlines())
    for entry in manifest["runs"]:
        run, out = Path(entry["run_dir"]), Path(entry["analysis_dir"])
        if not (run / "result.json").exists() or read_json(run / "result.json")["status"] != "complete":
            continue
        before = len((out / "llm_evaluation_calls.jsonl").read_text(encoding="utf-8").splitlines()) if (out / "llm_evaluation_calls.jsonl").exists() else 0
        cap = before + manifest["limits"]["posthoc_calls"] - used
        summary = evaluate_run(run, out, spec, scope="all", max_calls=cap)
        used += summary["usage"]["api_calls"] - before
        print(json.dumps({"phase": "evaluation", "cohort": entry["cohort"], "task": entry["task_id"], "method": entry["method"],
                          "evaluated": summary["evaluated_candidates"], "pool": summary["valid_candidates"],
                          "selected": summary["selected_mechanism_quality"], "pool_best": summary["pool_best_mechanism_quality"]}), flush=True)
    return used


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=("preflight", "search", "evaluate", "report"))
    cli.add_argument("--output-dir", required=True, type=Path)
    cli.add_argument("--search-requests", type=Path, default=ROOT / "HypoEvolve/local/mechanism_search_requests.private.json")
    cli.add_argument("--evaluator-requests", type=Path, default=ROOT / "HypoEvolve/local/evaluator_requests.private.json")
    cli.add_argument("--old-root", type=Path, default=ROOT / "runs/hypoevolve-live-pilot-20261229")
    cli.add_argument("--bypass-system-proxy", action="store_true",
                     help="Use direct verified TLS for configured relay hosts in this process only")
    args = cli.parse_args()
    load_env()
    manifest = initialize(args.output_dir, args.old_root, args.search_requests, args.evaluator_requests)
    if args.bypass_system_proxy:
        hosts = []
        for config_path in (manifest["search_requests"], manifest["evaluator_requests"]):
            data = read_json(config_path)
            spec = data.get("request", data.get("defaults", {}))
            hosts.append(urlsplit(spec["base_url"]).hostname)
        os.environ["no_proxy"] = ",".join(filter(None, [os.environ.get("no_proxy", os.environ.get("NO_PROXY", "")), *hosts]))
    if args.command == "preflight":
        print(json.dumps(preflight(args.output_dir, manifest), ensure_ascii=False, indent=2))
    elif args.command == "search":
        preflight(args.output_dir, manifest)
        run_search(args.output_dir, manifest)
    elif args.command == "evaluate":
        preflight(args.output_dir, manifest)
        run_evaluations(args.output_dir, manifest)
    else:
        result = build_reports(args.output_dir / "batch.json")
        print(json.dumps({k: v for k, v in result.items() if k != "costs"}))


if __name__ == "__main__":
    main()
