"""Independently reproduce all human DrugCentral target mappings for the frozen vocabulary."""
import argparse
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from validate_release import read_tsv


def verify(args):
    manifest = json.loads((args.release / "manifest.json").read_text(encoding="utf-8"))
    policy = manifest.get("target_coverage_policy", {})
    partial = isinstance(policy, dict) and policy.get("allow_partial", False)
    names = {}
    aliases = defaultdict(set)
    for gene in read_tsv(args.hgnc):
        if gene["status"] == "Approved":
            names[gene["symbol"]] = gene["entrez_id"]
            for col in ("prev_symbol", "alias_symbol"):
                for alias in filter(None, gene[col].split("|")):
                    aliases[alias].add(gene["symbol"])
    with np.load(args.matrix, allow_pickle=False) as archive:
        columns = {str(col).rsplit(" (", 1)[1][:-1]: str(col) for col in archive["genes"]}
    drugs = {r["drug_id"] for r in read_tsv(args.release / "vocabulary.tsv")}
    expected = {(r["drug_id"], r["gene"], r["entrez"], r["depmap_column"]) for r in
                read_tsv(args.release / "evaluation/target_crosswalk.tsv") if r["drugcentral_human_interaction"] == "1"}
    found = set()
    with gzip.open(args.interactions, "rt", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            drug = "DC" + r["STRUCT_ID"]
            if drug not in drugs or r["ORGANISM"] != "Homo sapiens":
                continue
            for token in r["GENE"].split("|"):
                symbol = token.strip()
                if symbol not in names and len(aliases[symbol]) == 1:
                    symbol = next(iter(aliases[symbol]))
                eid = names.get(symbol)
                if eid not in columns and not (partial and eid):
                    raise ValueError(f"Unmapped {drug}: {token} ({r['TARGET_NAME']})")
                found.add((drug, symbol, eid, columns.get(eid, "")))
    if found != expected or {r[0] for r in found} != drugs:
        raise ValueError("DrugCentral target set differs from the frozen crosswalk")
    return len(found)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("release", "interactions", "hgnc", "matrix"):
        parser.add_argument(name, type=Path)
    print(f"Verified {verify(parser.parse_args())} drug–gene mappings")
