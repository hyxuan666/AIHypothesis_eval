"""Freeze the reviewed score-informed task version without using framework outputs."""
import argparse
import csv
import gzip
import hashlib
import json
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from prepare_cohorts import cohorts
from prepare_scores import depmap_target_scores
from validate_release import validate, read_tsv


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_tsv(path, rows):
    rows = list(rows)
    if not rows:
        raise ValueError(f"Unexpected empty table: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows), encoding="utf-8", newline="\n")


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def freeze(args):
    validate(args.parent)
    config = json.loads(args.config.read_text(encoding="utf-8"))
    if digest(args.parent / "manifest.json") != config["parent_manifest_sha256"]:
        raise ValueError("This configuration requires the pinned v1 release, not the current default or another parent")
    if (args.output / "manifest.json").exists():
        raise ValueError("Use a fresh output directory; frozen releases are never overwritten")
    args.output.mkdir(parents=True, exist_ok=True)
    source, parent, local = args.source, args.parent, args.curation
    old_vocabulary = {r["drug_id"]: r for r in read_tsv(parent / "vocabulary.tsv")}
    if set(old_vocabulary) & set(config["new_drugs"]):
        raise ValueError("New-drug identities must be distinct from the parent vocabulary")
    old_cross = read_tsv(parent / "evaluation/target_crosswalk.tsv")
    old_cancers = {r["tcga"]: r for r in read_tsv(parent / "cancers.tsv")}
    cancers = [old_cancers[code] for code in config["cancers"]]
    assert all(int(c["model_count"]) >= config["minimum_cancer_models"] for c in cancers)
    metadata = {r["drug_id"]: r for r in read_tsv(local / "expanded/candidate_metadata.tsv")}
    queue = {r["drug_id"]: r for r in read_tsv(local / "review_queue.tsv")}
    judgments = read_tsv(local / "manual_decisions.tsv")
    by_judgment = {(r["drug_id"], r["record_id"]): r for r in judgments}
    if len(by_judgment) != len(judgments):
        raise ValueError("Duplicate manual review")
    hg = {r["symbol"]: r for r in read_tsv(source / "hgnc_complete_set.txt") if r["status"] == "Approved"}
    ensembl = {r["ensembl_gene_id"]: r for r in hg.values() if r["ensembl_gene_id"]}
    aliases = defaultdict(set)
    for symbol, row in hg.items():
        for field in ("prev_symbol", "alias_symbol"):
            for name in filter(None, row[field].split("|")):
                aliases[name].add(symbol)
    with np.load(source / "depmap_chronos.npz", allow_pickle=False) as matrix:
        gene_index = {str(name): i for i, name in enumerate(matrix["genes"])}
        by_entrez = {str(name).rsplit(" (", 1)[1][:-1]: str(name) for name in matrix["genes"]}
        model_index = {str(name): i for i, name in enumerate(matrix["depmap_id"])}
        effects = matrix["scores"]
    human = defaultdict(list)
    with gzip.open(source / "drug.target.interaction.tsv.gz", "rt", encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            if row["ORGANISM"] == "Homo sapiens":
                human["DC" + row["STRUCT_ID"]].append(row)
    vocabulary, crosswalk = dict(old_vocabulary), list(old_cross)
    checks = []
    with zipfile.ZipFile(source / "openfda-20261224.zip") as archive:
        applications = {a["application_number"]: a for a in json.loads(archive.read(archive.namelist()[0]))["results"]}
    for drug in config["new_drugs"]:
        record = metadata[drug]
        literature = json.loads((local / "merged" / (drug + ".json")).read_text(encoding="utf-8"))
        assert literature["all_complete"], drug
        assert {(drug, r["id"]) for r in literature["records"]} <= set(by_judgment), drug
        assert all(by_judgment[drug, r["id"]]["judgment"] == "no_direct_antitumor_intervention_for_task"
                   for r in literature["records"]), drug
        actual, single, dates = set(), False, []
        for application in record["fda_applications"].split("|"):
            app = applications[application]
            dates.extend(r["submission_status_date"] for r in app.get("submissions", [])
                         if r.get("submission_status") == "AP" and r.get("submission_status_date", "99999999") <= config["cutoff"].replace("-", ""))
            for product in app.get("products", []):
                if product.get("marketing_status") not in {"Prescription", "Over-the-counter"}:
                    continue
                ingredients = {r["name"].lower() for r in product.get("active_ingredients", [])}
                match = ingredients & set(queue[drug]["aliases"].split("|"))
                if match:
                    actual.update(match)
                    single |= len(ingredients) == 1
        assert actual and dates, (drug, "unconfirmed approval")
        vocabulary[drug] = {"drug_id": drug, "ingredient": record["ingredient"], "chembl_id": record["chembl_id"],
            "curation_id": drug, "source": "v2_reviewed_addition", "fda_ingredients": "|".join(sorted(actual)),
            "us_single_ingredient_product": single, "fda_applications": record["fda_applications"],
            "aliases": queue[drug]["aliases"]}
        dc, moa = set(), set()
        for interaction in human[drug]:
            for name in interaction["GENE"].split("|"):
                symbol = name.strip()
                if symbol not in hg and len(aliases[symbol]) == 1:
                    symbol = next(iter(aliases[symbol]))
                if symbol not in hg:
                    raise ValueError(f"Unresolved identity, distinct from missing measurements: {drug}/{name}")
                dc.add(symbol)
                if interaction["MOA"] == "1":
                    moa.add(symbol)
        ot = {ensembl[gene]["symbol"] for gene in record["open_targets_genes"].split("|")}
        assert dc & ot, drug
        for symbol in sorted(dc | ot):
            gene = hg[symbol]
            crosswalk.append({"drug_id": drug, "gene": symbol, "ensembl": gene["ensembl_gene_id"],
                "entrez": gene["entrez_id"], "hgnc_id": gene["hgnc_id"],
                "depmap_column": by_entrez.get(gene["entrez_id"], ""),
                "drugcentral_human_interaction": int(symbol in dc), "drugcentral_moa": int(symbol in moa),
                "open_targets_moa": int(symbol in ot)})
        checks.append({"drug_id": drug, "ingredient": record["ingredient"], "first_recorded_approval": min(dates),
            "fda_applications": record["fda_applications"], "chembl_id": record["chembl_id"],
            "annotated_moa_targets": len(ot), "matrix_moa_targets": sum(hg[g]["entrez_id"] in by_entrez for g in ot),
            "distinct_records_reviewed": len(literature["records"]), "all_four_searches_complete": True})
    targets = defaultdict(list)
    for row in crosswalk:
        if str(row["open_targets_moa"]) == "1":
            targets[row["drug_id"]].append(row)
    members = defaultdict(list)
    for code, model, _ in cohorts(source / "depmap_chronos.npz", source / "Model_hf.csv", Path(__file__).with_name("cohort_rules.tsv")):
        members[code].append(model)
    ot_maps = {}
    for mode in ("direct", "indirect"):
        data = json.loads((source / f"ot-associations/association_overall_{mode}.json").read_text(encoding="utf-8"))
        ot_maps[mode] = {(target, disease): value for target, disease, value in data if value is not None}
        assert len(ot_maps[mode]) == len(data)
    scores, coverage, details, pan = {}, {}, {}, {}
    for cancer in cancers:
        code, disease = cancer["tcga"], cancer["ot_disease_id"]
        indices = [model_index[m] for m in sorted(members[code])]
        assert hashlib.sha256(("\n".join(sorted(members[code])) + "\n").encode()).hexdigest() == cancer["models_sha256"]
        for drug in vocabulary:
            value, target_details = depmap_target_scores(effects, indices, targets[drug], gene_index, pan)
            available = [r for r in target_details if r["selectivity"] is not None]
            assert value is not None and available, (code, drug)
            row = {"pair_id": code + "__" + drug, "tcga": code, "drug_id": drug, "model_count": len(indices),
                "n_ot_targets": len(targets[drug]), "depmap_selectivity": value,
                "n_depmap_targets": len(available), "missing_depmap_targets": "|".join(r["ensembl"] for r in target_details if r["selectivity"] is None),
                "min_depmap_target_models": min(r["cancer_models"] for r in available)}
            cell = {"pair_id": row["pair_id"], "depmap_finite_targets": len(available), "model_count": len(indices),
                "annotated_moa_targets": len(targets[drug]), "missing_depmap_target_count": len(targets[drug]) - len(available),
                "missing_depmap_targets": row["missing_depmap_targets"], "min_depmap_target_models": row["min_depmap_target_models"]}
            for mode, mapping in ot_maps.items():
                values = [mapping[g["ensembl"], disease] for g in targets[drug] if (g["ensembl"], disease) in mapping]
                row["ot_" + mode] = max(values, default="")
                cell[mode + "_association_targets"] = len(values)
            scores[code, drug], coverage[code, drug], details[code, drug] = row, cell, target_details
    protected = set(config["new_drugs"]) | {d for d, r in old_vocabulary.items() if r["source"] == "workbook"}
    selected = set(vocabulary)

    def objective(pool):
        counts, ceiling = [], 0
        for cancer in cancers:
            rows = [scores[cancer["tcga"], d] for d in pool]
            count = sum(r["depmap_selectivity"] >= config["preferred_high_depmap"] or
                        (r["ot_direct"] != "" and r["ot_direct"] >= config["preferred_high_ot_direct"]) for r in rows)
            counts.append(count)
            ceiling += max(r["depmap_selectivity"] for r in rows) / config["preferred_high_depmap"]
            ceiling += max((r["ot_direct"] for r in rows if r["ot_direct"] != ""), default=0) / config["preferred_high_ot_direct"]
        return min(counts), sum(min(config["preferred_high_candidates_per_cancer"], n) for n in counts), ceiling

    removed = []
    while len(selected) > config["drug_count"]:
        choices = [(objective(selected - {drug}), hashlib.sha256((config["tie_seed"] + "|" + drug).encode()).hexdigest(), drug)
                   for drug in selected - protected]
        quality, _, drug = max(choices)
        selected.remove(drug)
        removed.append({"drug_id": drug, "ingredient": vocabulary[drug]["ingredient"],
            "reason": "redundant_for_predeclared_coverage_and_ceiling_objective", "objective_after_removal": json.dumps(quality)})
    assert objective(selected)[0] >= config["minimum_high_candidates_per_cancer"]
    ordered = sorted(selected, key=lambda d: vocabulary[d]["ingredient"])
    public_vocabulary = [vocabulary[d] for d in ordered]
    write_tsv(args.output / "vocabulary.tsv", public_vocabulary)
    write_tsv(args.output / "evaluation/target_crosswalk.tsv", [r for r in crosswalk if r["drug_id"] in selected])
    write_tsv(args.output / "evaluation/coverage.tsv", [coverage[c["tcga"], d] for c in cancers for d in ordered])
    args.scores.parent.mkdir(parents=True, exist_ok=True)
    write_tsv(args.scores, [scores[c["tcga"], d] for c in cancers for d in ordered])
    target_rows = [{"tcga": c["tcga"], "drug_id": d, **r} for c in cancers for d in ordered for r in details[c["tcga"], d]]
    write_tsv(args.scores.with_name("target_details.tsv"), target_rows)
    cases = []
    for cancer in cancers:
        code = cancer["tcga"]
        cases.append({**cancer, "depmap_scorable": len(ordered),
            **{"ot_" + mode + "_scorable": sum(scores[code, d]["ot_" + mode] != "" for d in ordered)
               for mode in ("direct", "indirect")}})
    write_tsv(args.output / "cancers.tsv", cases)
    old_tasks = {r["tcga"]: r for r in read_jsonl(parent / "tasks.jsonl")}
    write_jsonl(args.output / "tasks.jsonl", [{**old_tasks[c["tcga"]], "allowed_drugs": [r["ingredient"] for r in public_vocabulary]}
                                           for c in cancers])
    references = {r["tcga"]: r for r in read_jsonl(parent / "evidence_refs.jsonl")}
    write_jsonl(args.output / "evidence_refs.jsonl", [references[c["tcga"]] for c in cancers])
    queries = [r for r in read_jsonl(parent / "audit/queries.jsonl") if r["drug_id"] in selected]
    reviews = [r for r in read_tsv(parent / "audit/record_decisions.tsv") if r["drug_id"] in selected]
    for drug in config["new_drugs"]:
        for service in ("pubmed", "europe_pmc", "pubmed_title", "clinicaltrials_gov"):
            value = json.loads((local / "search" / service / (drug + ".json")).read_text(encoding="utf-8"))
            assert value["complete"], (drug, service)
            if service.startswith("pubmed"):
                identifiers = value["pmids"]
            elif service == "europe_pmc":
                identifiers = [r.get("pmid") or r.get("pmcid") or r["source"] + ":" + r["id"] for r in value["records"]]
            else:
                identifiers = [r["protocolSection"]["identificationModule"]["nctId"] for r in value["studies"]]
            assert value["count"] == len(identifiers)
            query = value.get("query") or {"query.intr": value["query_intr"], "query.cond": value["query_cond"],
                    "filter.advanced": "AREA[StudyFirstPostDate]RANGE[MIN, " + config["cutoff"] + "]"}
            queries.append({"query_id": drug + "." + service, "source": service, "drug_id": drug,
                "query": query, "retrieved_utc": value["retrieved_utc"], "total": len(identifiers),
                "complete": True, "ids": identifiers, "warnings": value.get("warnings", {})})
        reviews.extend({k: row[k] for k in ("drug_id", "record_id", "sources", "judgment", "reason", "url")}
                       for row in judgments if row["drug_id"] == drug)
    write_jsonl(args.output / "audit/queries.jsonl", queries)
    write_tsv(args.output / "audit/record_decisions.tsv", reviews)
    qmap = {r["query_id"]: r for r in queries}
    summaries, pairs = [], []
    for drug in ordered:
        summaries.append({"drug_id": drug, **{s: qmap[drug + "." + s]["total"] for s in
            ("pubmed", "europe_pmc", "pubmed_title")}, "registry": qmap[drug + ".clinicaltrials_gov"]["total"],
            "distinct_records_reviewed": sum(r["drug_id"] == drug for r in reviews)})
        for cancer in cancers:
            pairs.append({"pair_id": cancer["tcga"] + "__" + drug, "task_id": cancer["task_id"], "tcga": cancer["tcga"],
                "drug_id": drug, "screen": "no_direct_evidence_retrieved",
                "pubmed_query": drug + ".pubmed", "europe_pmc_query": drug + ".europe_pmc",
                "supplementary_pubmed": drug + ".pubmed_title", "registry_query": drug + ".clinicaltrials_gov"})
    write_tsv(args.output / "audit/pair_screen.tsv", pairs)
    write_tsv(args.output / "audit/screening_counts.tsv", summaries)
    write_tsv(args.output / "audit/new_drug_checks.tsv", checks)
    write_tsv(args.output / "audit/removed_v1_drugs.tsv", removed)
    exclusions = []
    for code, row in old_cancers.items():
        if code in config["cancers"]:
            continue
        reason = ("fewer_than_8_measured_models" if int(row["model_count"]) < config["minimum_cancer_models"] else
                  "identical_DepMap_cohort_represented_by_another_retained_task" if code in {"KIRP", "LGG", "READ"} else
                  "no_cleared_candidate_meets_predeclared_high_score_threshold")
        exclusions.append({"tcga": code, "cancer": row["cancer"], "model_count": row["model_count"], "reason": reason})
    write_tsv(args.output / "audit/removed_v1_cancers.tsv", exclusions)
    for filename in ("positive_controls.tsv", "prior_examples.tsv", "workbook_drugs.tsv", "sources.json"):
        destination = args.output / "audit" / filename
        destination.write_bytes((parent / "audit" / filename).read_bytes())
    (args.output / "audit/selection_protocol.json").write_bytes(args.config.read_bytes().replace(b"\r\n", b"\n"))
    universe = json.loads((local / "expanded/universe_manifest.json").read_text(encoding="utf-8"))
    (args.output / "audit/universe_manifest.json").write_text(json.dumps(universe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (args.output / "README.md").write_text("# HypoEvolve 任务集 v2\n\n" +
        f"{len(cancers)} 个癌种、{len(ordered)} 种共用药物、{len(pairs)} 个配对。外部指标用于构建本版区分度；不是原论文药表复现。\n\n" +
        "保留药物批准、既有研究核查及固定证据要求；至少一个机制靶点可计算，逐对记录缺测靶点。\n\n" +
        "生成器只读取 tasks.jsonl、完整药表和固定文献；评分、锚点和选题统计不进入模型输入。\n",
        encoding="utf-8", newline="\n")
    manifest = {"state": "frozen_adapted", "dataset_version": config["version"], "parent_version": config["parent_version"],
        "parent_manifest_sha256": digest(parent / "manifest.json"), "cutoff": config["cutoff"],
        "created_utc": datetime.now(timezone.utc).isoformat(), "cancers": len(cancers), "drugs": len(ordered), "pairs": len(pairs),
        "splits": dict(Counter(r["split"] for r in cases)), "target_coverage_policy": config["target_coverage_policy"],
        "construction_seen_external_scores": True, "generator_sees_external_scores": False,
        "text_line_endings": "LF",
        "held_out_definition": "No framework tuning on these cases; their external scores were inspected during dataset construction.",
        "new_drugs": len(config["new_drugs"]), "retained_v1_drugs": len(ordered) - len(config["new_drugs"]),
        "record_drug_judgments": len(reviews), "queries": len(queries),
        "ot_direct_scorable": sum(int(r["ot_direct_scorable"]) for r in cases),
        "ot_indirect_scorable": sum(int(r["ot_indirect_scorable"]) for r in cases),
        "matrix_release": "26Q3", "model_metadata_release": "26Q1", "metadata_release": "26Q1",
        "cohort_definition": "Unchanged v1 cancer cohorts; 26Q1 pathology intersected with 26Q3 measured IDs and lineage.",
        "curation_rule_sha256_lf": {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                                   for name in ("cohort_rules.tsv", "disease_search_terms.tsv")},
        "files": {p.relative_to(args.output).as_posix(): digest(p) for p in sorted(args.output.rglob("*")) if p.is_file()}}
    (args.output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    validate(args.output)
    return {"version": config["version"], "cancers": len(cancers), "drugs": len(ordered), "pairs": len(pairs),
            "new_drugs": len(config["new_drugs"]), "reviews": len(reviews), "selection_objective": objective(selected)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("parent", "source", "curation", "config", "output", "scores"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(freeze(args), ensure_ascii=False))
