"""Materialize offline drug–cancer scores from the frozen evaluation maps."""
import argparse
import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

if __package__:
    from .prepare_cohorts import cohorts
    from .validate_release import read_tsv
else:
    from prepare_cohorts import cohorts
    from validate_release import read_tsv


def finite_median(values):
    available = values[np.isfinite(values)]
    return (float(np.median(available)), len(available)) if len(available) else (None, 0)


def depmap_target_scores(effects, cohort_indices, genes, gene_index, pan=None):
    """Ignore unmeasured targets; retain per-target model counts and missing reasons."""
    pan = {} if pan is None else pan
    details = []
    for gene in genes:
        column = gene_index.get(gene["depmap_column"])
        item = {"ensembl": gene["ensembl"], "gene": gene["gene"], "depmap_column": gene["depmap_column"],
                "pan_models": 0, "cancer_models": 0, "selectivity": None}
        if column is None:
            item["missing_reason"] = "no_matrix_column"
        else:
            if column not in pan:
                pan[column] = finite_median(effects[:, column])
            global_median, global_count = pan[column]
            cancer_median, cancer_count = finite_median(effects[cohort_indices, column])
            item.update(pan_models=global_count, cancer_models=cancer_count)
            if global_median is None or cancer_median is None:
                item["missing_reason"] = "no_finite_measurements"
            else:
                # Keep float32 subtraction for the complete-data v1 scores.
                item["selectivity"] = float(np.asarray(global_median, dtype=effects.dtype) -
                                            np.asarray(cancer_median, dtype=effects.dtype))
                item["missing_reason"] = ""
        details.append(item)
    available = [r["selectivity"] for r in details if r["selectivity"] is not None]
    return max(available, default=None), details


def associations(path, urls, diseases):
    if path and path.suffix == ".json":
        records = json.loads(path.read_text(encoding="utf-8"))
    else:
        import duckdb
        inputs = sorted(str(p) for p in path.glob("*.parquet")) if path else urls
        if not inputs:
            raise ValueError("No association shards supplied")
        with duckdb.connect() as db:
            db.execute("SET threads=3")
            records = db.execute("SELECT targetId,diseaseId,associationScore FROM read_parquet(?) "
                                 "WHERE diseaseId IN (SELECT unnest(?))", [inputs, list(diseases)]).fetchall()
    mapping = {(t, d): s for t, d, s in records if s is not None}
    if len(mapping) != len(records):
        raise ValueError("Unexpected null or duplicate target–disease association")
    return mapping


def prepare(args):
    cancer_rows = read_tsv(args.release / "cancers.tsv")
    measured = defaultdict(list)
    for code, model, version in cohorts(args.matrix, args.metadata, Path(__file__).with_name("cohort_rules.tsv")):
        measured[code].append(model)
    targets = defaultdict(list)
    for r in read_tsv(args.release / "evaluation/target_crosswalk.tsv"):
        if r["open_targets_moa"] == "1":
            targets[r["drug_id"]].append(r)
    part_urls = json.loads((args.release / "audit/sources.json").read_text(encoding="utf-8"))[
        "open_targets_associations"]["part_urls"]
    diseases = {r["ot_disease_id"] for r in cancer_rows}
    maps = {mode: associations(getattr(args, "ot_" + mode), part_urls["association_overall_" + mode], diseases)
            for mode in ("direct", "indirect")}
    coverage = {r["pair_id"]: r for r in read_tsv(args.release / "evaluation/coverage.tsv")}
    with np.load(args.matrix, allow_pickle=False) as matrix:
        gene_index = {str(g): i for i, g in enumerate(matrix["genes"])}
        model_index = {str(m): i for i, m in enumerate(matrix["depmap_id"])}
        effects = matrix["scores"]
    pan = {}
    policy = json.loads((args.release / "manifest.json").read_text(encoding="utf-8")).get("target_coverage_policy", {})
    partial = isinstance(policy, dict) and policy.get("allow_partial", False)
    rows = []
    for c in cancer_rows:
        code = c["tcga"]
        ids = sorted(measured[code])
        digest = hashlib.sha256(("\n".join(ids) + "\n").encode()).hexdigest()
        if digest != c["models_sha256"] or version != c["metadata_release"]:
            raise ValueError(f"Model cohort differs from frozen release for {code}")
        ix = [model_index[m] for m in ids]
        for drug, genes in targets.items():
            pair = code + "__" + drug
            score, details = depmap_target_scores(effects, ix, genes, gene_index, pan)
            usable = [g for g in details if g["selectivity"] is not None]
            if score is None or not np.isfinite(score):
                raise ValueError(f"Undefined DepMap score for {pair}")
            if not partial and (len(usable) != len(genes) or any(
                    g["pan_models"] != effects.shape[0] or g["cancer_models"] != len(ix) for g in details)):
                raise ValueError(f"Incomplete target measurements in strict release for {pair}")
            row = dict(pair_id=pair, tcga=code, drug_id=drug, model_count=len(ids),
                       n_ot_targets=len(genes), depmap_selectivity=score)
            if partial:
                expected_count = int(coverage[pair]["depmap_finite_targets"])
                if len(usable) != expected_count:
                    raise ValueError(f"Unexpected usable target count for {pair}")
                row.update(n_depmap_targets=len(usable),
                    missing_depmap_targets="|".join(g["ensembl"] for g in details if g["selectivity"] is None),
                    min_depmap_target_models=min(g["cancer_models"] for g in usable))
            for mode, mapping in maps.items():
                available = [mapping[g["ensembl"], c["ot_disease_id"]] for g in genes
                             if (g["ensembl"], c["ot_disease_id"]) in mapping]
                if len(available) != int(coverage[pair][mode + "_association_targets"]):
                    raise ValueError(f"Unexpected {mode} coverage for {pair}")
                row["ot_" + mode] = max(available, default="")
            rows.append(row)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("release", "matrix", "metadata", "output"):
        parser.add_argument(name, type=Path)
    for mode in ("direct", "indirect"):
        parser.add_argument("--ot-" + mode, type=Path, help="26.09 Parquet shard directory or filtered triples JSON")
    prepare(parser.parse_args())
