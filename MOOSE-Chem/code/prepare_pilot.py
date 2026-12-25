"""Export only the questions and surveys visible to MOOSE-Chem pilot methods."""
import argparse
import csv
import json
from pathlib import Path

from openpyxl import load_workbook


PROJECT = Path(__file__).resolve().parents[1]


def background(row, field):
    for name in (field + " (strict)", field):
        value = row[name]
        if isinstance(value, str) and value.strip() not in {"", "NA", "N/A"}:
            return value.strip()
    raise ValueError(f"Missing {field} for upstream case {row['No']}")


def prepare(workbook, manifest):
    with manifest.open(encoding="utf-8-sig", newline="") as f:
        selected = list(csv.DictReader(f, delimiter="\t"))
    book = load_workbook(workbook, read_only=True, data_only=True)
    try:
        rows = iter(book["Overall"].values)
        headers = next(rows)
        annotations = [dict(zip(headers, row)) for row in rows]
    finally:
        book.close()
    result = []
    for case in selected:
        idx = int(case["background_question_id"])
        if not 0 <= idx < len(annotations) or int(annotations[idx]["No"]) != idx:
            raise ValueError(f"Upstream row differs for {idx}")
        row = annotations[idx]
        result.append({
            "task_id": case["task_id"],
            "question": background(row, "Background Question"),
            "survey": background(row, "Background Little Survey"),
        })
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=PROJECT / "local/pilot-inputs.jsonl")
    args = parser.parse_args()
    tasks = prepare(PROJECT / "code/upstream/Data/chem_research_2024.xlsx", PROJECT / "data/pilot-10.tsv")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("".join(json.dumps(task, ensure_ascii=False) + "\n" for task in tasks), encoding="utf-8")
    print(f"{len(tasks)} tasks: {args.output}")
