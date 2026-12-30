"""Reprice actual saved calls with an explicitly supplied user price table."""
import argparse
import hashlib
import json
from pathlib import Path

from .costs import usage_summary


def reprice(source, prices=None):
    source = Path(source)
    if source.suffix == ".jsonl":
        calls = [json.loads(line) for line in source.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        elapsed = sum(c.get("wall_seconds", c.get("elapsed_seconds", 0)) for c in calls)
        candidates = None
        basis = "sum_of_request_wall_seconds"
    else:
        result = json.loads(source.read_text(encoding="utf-8-sig"))
        calls = result["calls"]
        elapsed = result.get("elapsed_seconds")
        candidates = len(result["archive"]) if "archive" in result else None
        basis = "per_run_wall_seconds"
    return {"source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "elapsed_basis": basis,
            **usage_summary(calls, prices, elapsed, candidates)}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path, help="Search result.json or posthoc llm_evaluation_calls.jsonl")
    cli.add_argument("--prices", type=Path, help="JSON {schema_version:1, models:{model_id:{input_per_million,output_per_million,cached_input_per_million?}}}")
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    if args.output.exists():
        raise ValueError("Use a new cost report output path")
    prices = None
    if args.prices:
        data = json.loads(args.prices.read_text(encoding="utf-8-sig"))
        if data.get("schema_version") != 1 or not isinstance(data.get("models"), dict) or set(data) != {"schema_version", "models"}:
            raise ValueError("Invalid explicit model price table")
        prices = data["models"]
    report = reprice(args.source, prices)
    if args.prices:
        report["price_table_sha256"] = hashlib.sha256(args.prices.read_bytes()).hexdigest()
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
