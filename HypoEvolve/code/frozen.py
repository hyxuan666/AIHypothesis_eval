"""Read verified frozen runs; no external score tables are opened here."""
import hashlib
import json
from pathlib import Path

from .task import digest


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def scientific_view(candidate):
    """Explicit allowlist. Never forward method metadata, selection or reviews."""
    submission = candidate["submission"]
    return {"candidate_schema_version": candidate.get("candidate_schema_version", 1),
            "title": submission["TITLE"], "summary": submission["SUMMARY"],
            "hypothesis": submission["HYPOTHESIS"], "drug": submission["FINAL DRUG"],
            "cancer": submission["CANCER TYPE"],
            "primary_target": candidate.get("primary_target", "UNSPECIFIED"),
            "primary_target_status": candidate.get("primary_target_status", "legacy_missing_primary_target"),
            "targets": candidate.get("targets", candidate.get("claimed_targets", [])),
            "mechanism": candidate.get("mechanism", ""), "prediction": candidate.get("prediction", ""),
            "rationale": candidate.get("rationale", submission["RATIONALE"]),
            "support": [{k: item[k] for k in ("source_id", "claim", "quote")}
                        for item in candidate.get("support", [])]}


def public_context(inputs):
    task = {k: inputs["task"][k] for k in ("kind", "task_id", "question", "cancer", "tcga", "choices")}
    records = [{k: r[k] for k in ("id", "title", "abstract")} for r in inputs["evidence"]["records"]]
    return {"task": task, "records": records}


def load_frozen(run_dir, allow_fixture=False):
    root = Path(run_dir)
    frozen, result, inputs = [read_json(root / name) for name in ("selection.json", "result.json", "inputs.json")]
    if frozen["execution_mode"] != "live" and not allow_fixture:
        raise ValueError("Protocol fixtures cannot be reported as scientific results")
    if frozen["status"] != "complete" or result["status"] != "complete":
        raise ValueError("Only completed, frozen runs can be evaluated")
    if digest(frozen["answer"]) != frozen["answer_hash"]:
        raise ValueError("Frozen answer hash does not match")
    if (frozen["selected"] != result["selected"] or frozen["answer"] != result["submission"]
            or frozen["input_hash"] != result["input_hash"] or frozen["input_hash"] != inputs["input_hash"]):
        raise ValueError("Frozen answer and run result differ")
    for field in ("comparison_mode", "model_request_hash"):
        if frozen.get(field) != result.get(field):
            raise ValueError("Frozen model request condition differs")
    candidates = [json.loads(line) for line in (root / "candidates.jsonl").read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if digest(candidates) != frozen["pool_hash"]:
        raise ValueError("Candidate pool differs from the frozen pool")
    by_id = {c["candidate_id"]: c for c in candidates}
    if len(by_id) != len(candidates) or by_id.get(frozen["selected"]) != frozen["answer"]:
        raise ValueError("Invalid frozen candidate identities")
    if set(by_id) != set(result["archive"]):
        raise ValueError("Archive and frozen pool IDs differ")
    context = public_context(inputs)
    if frozen.get("public_context_hash") and frozen["public_context_hash"] != digest(context):
        raise ValueError("Frozen public task/evidence differs")
    rich = []
    for candidate in candidates:
        c = dict(candidate)
        if c["task_id"] != inputs["task"]["task_id"] or c["tcga"] != inputs["task"]["tcga"]:
            raise ValueError("Candidate belongs to a different task")
        archive = result["archive"][c["candidate_id"]]
        if "mechanism" not in c:
            # Historical pool hashes covered the old sparse export only. Preserve
            # that limitation and separately fingerprint the untouched source file.
            idea = archive["idea"]
            c.update(mechanism=idea.get("mechanism", ""), prediction=idea.get("prediction", ""),
                     rationale=idea.get("rationale", c["submission"]["RATIONALE"]),
                     primary_target="UNSPECIFIED", primary_target_status="legacy_missing_primary_target",
                     candidate_schema_version=1, parents=archive.get("parents", []), operator=archive.get("operator"))
        rich.append(c)
    return {"root": root, "frozen": frozen, "result": result, "inputs": inputs,
            "candidates": rich, "raw_candidates": candidates, "context": context,
            "provenance": {"files": {name: file_hash(root / name) for name in
                ("inputs.json", "candidates.jsonl", "selection.json", "result.json")},
                "pool_hash": frozen["pool_hash"], "public_context_hash": digest(context),
                "scientific_content_hash": digest([scientific_view(c) for c in rich]),
                "legacy_hash_limitation": any(c.get("candidate_schema_version", 1) < 2 for c in rich)}}
