"""Rebuild the adapted DepMap cohorts from pinned source files (requires NumPy)."""
import argparse
import csv
import hashlib
from pathlib import Path

import numpy as np


MATRIX_SHA256 = "ddf274da2aa5f89cf630bc8150dcd3a2c722466bd18ff6fb6d18fe161f8a0c67"
METADATA = {"a15d75dffcc5219111ca39598948df9a": "26Q1", "a7423dbf345fcf5a822ab5fc7e854e5c": "26Q3"}


def cohorts(matrix, metadata, rules):
    if hashlib.sha256(matrix.read_bytes()).hexdigest() != MATRIX_SHA256:
        raise ValueError("Unexpected 26Q3 matrix digest")
    version = METADATA.get(hashlib.md5(metadata.read_bytes()).hexdigest())
    if version is None:
        raise ValueError("Unrecognised DepMap model metadata release")
    with np.load(matrix, allow_pickle=False) as data:
        measured = dict(zip(map(str, data["depmap_id"]), map(str, data["lineage"]), strict=True))
    with metadata.open(encoding="utf-8-sig", newline="") as f:
        models = [m for m in csv.DictReader(f) if measured.get(m["ModelID"]) == m["OncotreeLineage"]]
    result = []
    with rules.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            primary = r["primary_disease"]
            codes = set(filter(None, r["subtype_codes"].split("|")))
            if bool(primary) == bool(codes):
                raise ValueError(f"Ambiguous mapping for {r['tcga']}")
            members = sorted({m["ModelID"] for m in models if m["OncotreeLineage"] == r["lineage"]
                              and (m["OncotreePrimaryDisease"] == primary if primary else m["OncotreeCode"] in codes)})
            if not members:
                raise ValueError(f"No measured models for {r['tcga']}")
            result.extend((r["tcga"], model, version) for model in members)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix", type=Path)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rules", type=Path, default=Path(__file__).with_name("cohort_rules.tsv"))
    args = parser.parse_args()
    result = cohorts(args.matrix, args.metadata, args.rules)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(["tcga", "measured_26q3_model_id", "metadata_release"])
        writer.writerows(result)
