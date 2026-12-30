"""Check the frozen files, Cartesian product, vocabulary, coverage and screening evidence."""
import argparse
import csv
import hashlib
import itertools
import json
from collections import Counter, defaultdict
from pathlib import Path


def read_tsv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_jsonl(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def require(value, message):
    if not value:
        raise ValueError(message)


def validate(root):
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    for name, expected in manifest["files"].items():
        require(hashlib.sha256((root / name).read_bytes()).hexdigest() == expected, f"Changed file: {name}")
        if manifest.get("text_line_endings") == "LF":
            require(b"\r\n" not in (root / name).read_bytes(), f"Nonportable line endings: {name}")
    for name, expected in manifest["curation_rule_sha256_lf"].items():
        rule = Path(__file__).with_name(name).read_bytes().replace(b"\r\n", b"\n")
        require(hashlib.sha256(rule).hexdigest() == expected, f"Changed curation rule: {name}")
    vocabulary = read_tsv(root / "vocabulary.tsv")
    names = [r["ingredient"] for r in vocabulary]
    drugs = {r["drug_id"] for r in vocabulary}
    require(len(names) == len(set(names)) == len(drugs) == manifest["drugs"], "Duplicate or missing drugs")
    cancers = read_tsv(root / "cancers.tsv")
    codes = {r["tcga"] for r in cancers}
    require(len(codes) == len(cancers) == manifest["cancers"], "Duplicate or missing cancers")
    assignments = {r["task_id"]: r["tcga"] for r in cancers}
    tasks = read_jsonl(root / "tasks.jsonl")
    require(len(tasks) == len(assignments) == len(codes), "Task cardinality")
    require({r["task_id"]: r["tcga"] for r in tasks} == assignments, "Task identity")
    for r in tasks:
        require(r["allowed_drugs"] == names and r["output_fields"] == [
            "TITLE", "SUMMARY", "HYPOTHESIS", "RATIONALE", "FINAL DRUG", "CANCER TYPE"], "Task schema")
    packets = read_jsonl(root / "evidence_refs.jsonl")
    require(len(packets) == len(tasks) and {r["task_id"]: r["tcga"] for r in packets} == assignments,
            "Evidence packet identity")
    for packet in packets:
        queries = packet["queries"]
        require([r["axis"] for r in queries] == ["mechanism", "vulnerability", "response"], "Evidence queries")
        for r in queries:
            require(1 <= len(r["records"]) <= 6 and all(p["url"] and p["sources"] for p in r["records"]),
                    "Empty or invalid supporting evidence")
    queries = read_jsonl(root / "audit/queries.jsonl")
    q = {r["query_id"]: r for r in queries}
    require(len(q) == len(queries) == 4 * len(drugs), "Missing queries")
    evidence = defaultdict(set)
    for r in queries:
        require(r["complete"] and r["total"] == len(r["ids"]) and r["drug_id"] in drugs, r["query_id"])
        for k in r["ids"]:
            evidence[r["drug_id"], k].add(r["source"])
    reviews = read_tsv(root / "audit/record_decisions.tsv")
    require(len(reviews) == len(evidence), "Incomplete judgments")
    require({(r["drug_id"], r["record_id"]) for r in reviews} == set(evidence), "Evidence identity")
    for r in reviews:
        require(set(r["sources"].split("|")) == evidence[r["drug_id"], r["record_id"]]
                and bool(r["reason"]) and r["judgment"] == "no_direct_antitumor_intervention_for_task", r["record_id"])
    pairs = read_tsv(root / "audit/pair_screen.tsv")
    expected = set(itertools.product(codes, drugs))
    require(len(pairs) == len(expected) == manifest["pairs"], "Pair count")
    require({(r["tcga"], r["drug_id"]) for r in pairs} == expected, "Pair grid")
    for r in pairs:
        require(r["pair_id"] == r["tcga"] + "__" + r["drug_id"]
                and assignments[r["task_id"]] == r["tcga"], "Pair identity")
        for col, source in [("pubmed_query", "pubmed"), ("europe_pmc_query", "europe_pmc"),
                            ("supplementary_pubmed", "pubmed_title"), ("registry_query", "clinicaltrials_gov")]:
            record = q[r[col]]
            require((record["source"],record["drug_id"]) == (source,r["drug_id"]), r["pair_id"])
    cross = read_tsv(root / "evaluation/target_crosswalk.tsv")
    ot = Counter(r["drug_id"] for r in cross if r["open_targets_moa"] == "1")
    dc = {r["drug_id"] for r in cross if r["drugcentral_human_interaction"] == "1"}
    policy = manifest.get("target_coverage_policy", {})
    partial = isinstance(policy, dict) and policy.get("allow_partial", False)
    require(set(ot) == dc == drugs and all((not r["depmap_column"] and partial) or
                r["depmap_column"].endswith(f'({r["entrez"]})') for r in cross),
            "Target crosswalk")
    cells = read_tsv(root / "evaluation/coverage.tsv")
    require(len(cells) == len(expected) and {r["pair_id"] for r in cells} == {r["pair_id"] for r in pairs},
            "Scoring coverage grid")
    for r in cells:
        count = int(r["depmap_finite_targets"])
        total = ot[r["pair_id"].split("__")[1]]
        require((1 <= count <= total if partial else count == total)
                and int(r["model_count"]) >= 1, r["pair_id"])
        if partial:
            require(int(r["annotated_moa_targets"]) == total and
                    int(r["missing_depmap_target_count"]) == total - count, r["pair_id"])
    for mode in ("direct", "indirect"):
        count = sum(int(r[f"{mode}_association_targets"]) > 0 for r in cells)
        require(count == manifest[f"ot_{mode}_scorable"], f"Open Targets {mode} coverage")
    return f"{len(tasks)} tasks, {len(drugs)} drugs, {len(pairs)} pairs, {len(queries)} queries, {len(reviews)} judgments"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path)
    print(validate(parser.parse_args().release))
