"""Load only model-visible task fields and retrieve task-specific frozen evidence."""
import csv
import json
import re
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FILES = {
    "hypoevolve": ROOT / "HypoEvolve/data/tasks.jsonl",
    "bioverge": ROOT / "BioVerge/data/topk_test_set.csv",
}
# The public BioVerge generation prompt excludes the generic 'associate' label.
RELATIONS = ["treat", "cause", "negative_correlate", "positive_correlate", "stimulate",
             "inhibit", "cotreat", "compare", "interact", "prevent", "drug_interact"]


def text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty text for {field}")
    return value.strip()


def load_task(kind, task_id, path=None):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", task_id):
        raise ValueError("Invalid task ID")
    source = path or DEFAULT_FILES.get(kind)
    if source is None:
        raise ValueError("Supply --task-file for an open question")
    task = {"kind": kind, "task_id": task_id}
    with source.open(encoding="utf-8-sig", newline="") as stream:
        if kind == "bioverge":
            for index, row in enumerate(csv.DictReader(stream, delimiter="\t"), start=1):
                if task_id == f"BV-{index:04d}":
                    return {**task, "source_entity": text(row["Entity_Name1"], "source entity"),
                            "target_entity": text(row["Entity_Name2"], "target entity"),
                            "question": "Predict a relation from the source entity to the target entity.",
                            "choices": RELATIONS}
        else:
            for line in stream:
                row = json.loads(line)
                if row["task_id"] != task_id:
                    continue
                if kind == "open":
                    return {**task, "question": text(row["question"], "question"),
                            "survey": row.get("survey", ""), "choices": []}
                drugs = row["allowed_drugs"]
                if not isinstance(drugs, list) or not drugs:
                    raise ValueError("Missing drug vocabulary")
                return {**task, "question": text(row["goal"], "goal"),
                        "cancer": text(row["cancer"], "cancer"), "tcga": text(row["tcga"], "tcga"),
                        "choices": [text(drug, "drug name") for drug in drugs]}
    raise ValueError(f"Unknown {kind} task {task_id}")


CUTOFF = {"bioverge": date(2023, 12, 31), "hypoevolve": date(2026, 12, 25)}


def query_terms(value):
    terms = set()
    for word in re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", value.casefold()):
        if word[0].isascii():
            if word not in {"a", "an", "and", "of", "in", "the", "to", "is", "what", "for"}:
                terms.add(word)
        else:
            terms.update(word[i:i + 2] for i in range(max(1, len(word) - 1)))
    return terms


def search_local(path, query, cutoff):
    """Return up to five records, ranked by query term overlap, then by source ID."""
    terms = query_terms(query)
    hits = []
    seen = set()
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            row = json.loads(line)
            if cutoff and date.fromisoformat(row["publication_date"]) > cutoff:
                continue
            record = {"id": text(row["id"], "source ID"), "title": text(row["title"], "title"),
                      "abstract": text(row["abstract"], "abstract") if row.get("abstract") else ""}
            if record["id"] in seen:
                raise ValueError(f"Duplicate source ID: {record['id']}")
            seen.add(record["id"])
            score = len(terms & query_terms(record["title"] + " " + record["abstract"]))
            if score:
                hits.append((score, record))
    hits.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
    return [record for _, record in hits[:5]]


def retrieve(task, knowledge=None):
    """Search a local visible corpus or look up a task's frozen query results."""
    key = task["task_id"]
    query = task["question"]
    if task["kind"] == "hypoevolve":
        query = task["cancer"] + " " + task["tcga"]
    elif task["kind"] == "bioverge":
        query = task["source_entity"] + " " + task["target_entity"]
    cutoff = CUTOFF.get(task["kind"])
    if knowledge is None:
        return {"backend": "empty", "task_id": key, "queries": [query], "records": []}
    if knowledge.is_file():
        return {"backend": "local", "task_id": key, "queries": [query],
                "records": search_local(knowledge, query, cutoff)}
    packet = json.loads((knowledge / f"{key}.json").read_text(encoding="utf-8-sig"))
    if packet["task_id"] != key:
        raise ValueError("Evidence packet belongs to a different task")
    if task["kind"] == "hypoevolve" and packet.get("tcga") != task["tcga"]:
        raise ValueError("Evidence packet belongs to a different cancer")
    historical = task["kind"] == "bioverge"
    if cutoff and date.fromisoformat(packet["cutoff"]) > cutoff:
        raise ValueError("Evidence packet exceeds the task cutoff")
    records = {}
    queries = []
    for group in packet["queries"]:
        queries.append(text(group["query"], "query"))
        for paper in group["records"]:
            if historical and date.fromisoformat(paper["publication_date"]) > cutoff:
                raise ValueError("BioVerge paper exceeds the historical cutoff")
            source_id = "PMID:" + str(paper["pmid"]) if paper.get("pmid") else text(paper.get("url"), "url")
            # Read the materialized text. The ID-only audit file is not a source of claims.
            record = {"id": source_id, "title": text(paper.get("title"), "paper title"),
                      "abstract": text(paper["abstract"], "abstract") if paper.get("abstract") else ""}
            # Providers can format the same abstract differently; keep the first frozen version.
            records.setdefault(source_id, record)
    return {"backend": "frozen", "task_id": key, "queries": queries, "records": list(records.values())}


def submission(task, idea):
    if task["kind"] == "hypoevolve":
        return {"TITLE": idea["title"], "SUMMARY": idea["idea"],
                "HYPOTHESIS": " ".join([idea["idea"], idea["mechanism"], idea["prediction"]]),
                "RATIONALE": idea["principle"] + " " + idea["rationale"],
                "FINAL DRUG": idea["choice"], "CANCER TYPE": task["cancer"]}
    if task["kind"] == "bioverge":
        return {"relation": idea["choice"], "description": idea["idea"] + " " + idea["mechanism"]}
    return {"hypothesis": idea["idea"]}
