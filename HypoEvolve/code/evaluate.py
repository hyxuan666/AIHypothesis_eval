"""External scoring AFTER answer freezing. Never imported by a search controller."""
import argparse
import csv
import json
import math
from pathlib import Path

from CycleResearcher.code.run import save
from .task import digest

METRICS = ("depmap_selectivity", "ot_direct", "ot_indirect")


def read_scores(path):
    scores = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            key = (row["tcga"], row["drug_id"])
            if key in scores:
                raise ValueError("Duplicate drug/cancer score row")
            values = {}
            for metric in METRICS:
                value = None if row[metric] == "" else float(row[metric])
                if value is not None and not math.isfinite(value):
                    raise ValueError("Nonfinite external score")
                values[metric] = value
            scores[key] = values
    return scores


def evaluate(run_dir, score_file, allow_fixture=False):
    frozen = json.loads((run_dir / "selection.json").read_text(encoding="utf-8-sig"))
    result = json.loads((run_dir / "result.json").read_text(encoding="utf-8-sig"))
    if frozen["execution_mode"] != "live" and not allow_fixture:
        raise ValueError("Protocol fixtures cannot be reported as scientific results")
    if frozen["status"] != "complete" or result["status"] != "complete":
        raise ValueError("Only completed, frozen runs can enter the main comparison")
    if digest(frozen["answer"]) != frozen["answer_hash"]:
        raise ValueError("Frozen answer hash does not match")
    if frozen["selected"] != result["selected"] or frozen["answer"] != result["submission"] or frozen["input_hash"] != result["input_hash"]:
        raise ValueError("Frozen answer and run result differ")
    if (frozen.get("comparison_mode", "shared_backbone") != result.get("comparison_mode", "shared_backbone") or
            frozen.get("model_request_hash") != result.get("model_request_hash")):
        raise ValueError("Frozen model request condition and run result differ")
    candidates = [json.loads(line) for line in (run_dir / "candidates.jsonl").read_text(encoding="utf-8-sig").splitlines()]
    if digest(candidates) != frozen["pool_hash"]:
        raise ValueError("Candidate pool differs from the frozen pool")
    by_id = {c["candidate_id"]: c for c in candidates}
    if len(by_id) != len(candidates) or by_id.get(frozen["selected"]) != frozen["answer"]:
        raise ValueError("Invalid frozen candidate identities")
    # The first access to any external score occurs only after checking the freeze.
    scores = read_scores(score_file)
    evaluated = {}
    for cid, candidate in by_id.items():
        if candidate["task_id"] != frozen["answer"]["task_id"] or candidate["tcga"] != frozen["answer"]["tcga"]:
            raise ValueError("Candidate belongs to a different task")
        key = candidate["tcga"], candidate["drug_id"]
        if key not in scores:
            raise ValueError(f"Missing score row for {key}; missing metric values must be explicit blanks")
        evaluated[cid] = scores[key]
    summary = {}
    for metric in METRICS:
        present = [v[metric] for v in evaluated.values() if v[metric] is not None]
        selected = evaluated[frozen["selected"]][metric]
        best = max(present) if present else None
        summary[metric] = {"selected": selected, "pool_best": best,
            "selection_loss": best - selected if selected is not None and best is not None else None,
            "scorable_candidates": len(present), "valid_candidates": len(candidates),
            "random_mean_among_scorable": sum(present) / len(present) if present else None,
            "random_expectation": sum(present) / len(present) if present and len(present) == len(candidates) else None}
    first = (result.get("method_details") or {}).get("direct_selected")
    return {"task_id": frozen["answer"]["task_id"], "method": frozen["method"],
            "comparison_mode": frozen.get("comparison_mode", "shared_backbone"),
            "model_request_hash": frozen.get("model_request_hash"),
            "execution_mode": frozen["execution_mode"], "selected": frozen["selected"],
            "answer_hash": frozen["answer_hash"], "score_file_hash": digest(score_file.read_text(encoding="utf-8-sig")),
            "metrics": summary, "candidate_scores": evaluated,
            "same_pool_direct": {"selected": first, "scores": evaluated[first]} if first else None,
            "score_direction": "higher is better for all three frozen metrics; missing is null"}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run_dir", type=Path)
    cli.add_argument("--scores", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    args = cli.parse_args()
    try:
        if args.output.exists():
            raise ValueError("Use a new evaluation output path")
        if args.output.resolve() == args.scores.resolve():
            raise ValueError("Evaluation output cannot replace scores")
        save(evaluate(args.run_dir, args.scores), args.output)
    except (OSError, KeyError, ValueError, TypeError) as exc:
        cli.exit(1, f"Evaluation failed: {exc}\n")


if __name__ == "__main__":
    main()
