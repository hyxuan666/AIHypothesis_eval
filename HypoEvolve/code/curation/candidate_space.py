"""Build an auditable FDA/target candidate universe and offline score matrix.

This evaluator-side tool must never be imported by a generator. Numerical suitability
is not literature clearance: every selected drug still needs the recorded searches.
"""
import argparse
import csv
import gzip
import hashlib
import json
import re
import zipfile
from collections import defaultdict, Counter
from pathlib import Path

import numpy as np

from prepare_cohorts import cohorts


def tsv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def write_tsv(path, rows):
    rows = list(rows)
    if not rows:
        raise ValueError(f"Refusing to write an empty table: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def build(source, release, output, min_measured_targets=1):
    if min_measured_targets < 1:
        raise ValueError("At least one measured mechanism target is required")
    output.mkdir(parents=True, exist_ok=True)
    approved = {r[1].lower(): r[0] for r in csv.reader((source / "FDA_Approved.csv").open(encoding="utf-8-sig"))}
    human = defaultdict(list)
    with gzip.open(source / "drug.target.interaction.tsv.gz", "rt", encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            if row["ORGANISM"] == "Homo sapiens":
                human[row["STRUCT_ID"]].append(row)
    mol, moa = json.loads((source / "ot-derived.json").read_text(encoding="utf-8"))
    by_name, aliases, parents, molecules = defaultdict(set), defaultdict(set), {}, {}
    for mid, name, parent, synonyms, brands, _ in mol:
        parents[mid] = parent or mid
        molecules[mid] = (name, synonyms or [], brands or [])
        by_name[name.lower()].add(mid)
        for item in synonyms or []:
            aliases[item["label"].lower()].add(mid)
    targets = defaultdict(set)
    for ids, genes in moa:
        for mid in ids:
            targets[parents.get(mid, mid)].update(genes)
    oncology = defaultdict(set)
    for mid, did, label, _ in json.loads((source / "ot-oncology-flags.json").read_text(encoding="utf-8")):
        oncology[parents.get(mid, mid)].add((did, label))
    hg = {r["symbol"]: r for r in tsv(source / "hgnc_complete_set.txt") if r["status"] == "Approved"}
    ensembl = {r["ensembl_gene_id"]: r for r in hg.values() if r["ensembl_gene_id"]}
    previous = defaultdict(set)
    for symbol, row in hg.items():
        for column in ("prev_symbol", "alias_symbol"):
            for name in filter(None, row[column].split("|")):
                previous[name].add(symbol)
    with np.load(source / "depmap_chronos.npz", allow_pickle=False) as matrix:
        columns = {str(c).rsplit(" (", 1)[1][:-1]: (i, str(c)) for i, c in enumerate(matrix["genes"])}
        model_indices = {str(m): i for i, m in enumerate(matrix["depmap_id"])}
        scores = matrix["scores"]
    finite_columns = np.isfinite(scores).any(axis=0)
    with zipfile.ZipFile(source / "openfda-20261224.zip") as archive:
        applications = json.loads(archive.read(archive.namelist()[0]))["results"]
    fda = defaultdict(set)
    single = set()
    for app in applications:
        for product in app.get("products", []):
            if product.get("marketing_status") not in {"Prescription", "Over-the-counter"}:
                continue
            ingredients = product.get("active_ingredients", [])
            for ingredient in ingredients:
                name = ingredient["name"].lower().strip()
                fda[name].add((app["application_number"], product.get("brand_name", "").lower() if len(ingredients) == 1 else ""))
                if len(ingredients) == 1:
                    single.add(name)
    # Include newer FDA ingredients missing from the static DrugCentral approved list.
    for sid, rows in human.items():
        name = rows[0]["DRUG_NAME"].lower()
        if name in fda or any(re.fullmatch(re.escape(name) + r"-[a-z]{4}", x) for x in fda):
            approved.setdefault(name, sid)
    salts = ("hydrochloride|bromide|bromide monohydrate|tartrate|maleate|mesylate|besylate|sodium|potassium|fumarate|sulfate|citrate|hydrobromide|phosphate|succinate|dihydrochloride|acetate|malate|tosylate|calcium|monohydrate|dihydrate|benzoate|isethionate|methylsulfate|dimaleate|phosphate monohydrate|ethanesulfonate").split("|")
    forbidden = {"dpp4-i", "dpp-4 inhibitor", "oral", "injection", "solution", "tablet", "nasal", "car", "ns", "cgrp", "acetate", "phosphate", "calcium", "potassium", "sodium", "pge1", "gp", "hgh", "acth", "fsh", "hcg", "rgh", "peg"}
    candidates, dispositions, crosswalk = [], [], []
    for name, sid in sorted(approved.items()):
        matches = by_name[name] or aliases[name] or by_name[re.sub(r"-[a-z]{4}$", "", name)]
        mids = {parents[mid] for mid in matches}
        reasons = []
        mid = next(iter(mids)) if len(mids) == 1 else ""
        if not mid:
            reasons.append("ambiguous_or_missing_OpenTargets_identity")
        ot = targets[mid]
        measured = {g for g in ot if g in ensembl and ensembl[g]["entrez_id"] in columns
                    and finite_columns[columns[ensembl[g]["entrez_id"]][0]]}
        if len(measured) < min_measured_targets:
            reasons.append("insufficient_measured_MOA_targets")
        chem = molecules.get(mid, (name, [], []))
        synonyms = {x["label"].lower().strip() for x in chem[1] + chem[2] if x["source"] == "ChEMBL"}
        bases = {name, chem[0].lower()} | {s for s in synonyms if len(s) >= 5}
        ingredients = {s for s in fda if s in bases or any(s == name + " " + salt for salt in salts)
                       or re.fullmatch(re.escape(name) + r"-[a-z]{4}", s)}
        if not ingredients:
            reasons.append("no_current_FDA_product_match")
        if oncology[mid]:
            reasons.append("oncology_indication_flag")
        disposition = {"drug_id": "DC" + sid, "ingredient": name, "chembl_id": mid,
            "annotated_MOA_targets": len(ot), "measured_MOA_targets": len(measured),
            "missing_MOA_targets": "|".join(sorted(ot - measured)),
            "oncology_indication_flags": len(oncology[mid]),
            "fda_ingredients": "|".join(sorted(ingredients)),
            "disposition": "|".join(reasons) if reasons else "eligible_for_literature_review"}
        dispositions.append(disposition)
        if reasons:
            continue
        hits = set().union(*(fda[n] for n in ingredients))
        names = synonyms | {name, chem[0].lower()} | ingredients | {brand for _, brand in hits}
        names = {s for s in names if 3 <= len(s) <= 100 and s.isascii() and s not in forbidden
                 and not s.isdigit() and " component of " not in s and not any(c in s for c in '"|')}
        known_genes, dc_moa = set(), set()
        for interaction in human[sid]:
            for symbol in interaction["GENE"].split("|"):
                if symbol not in hg and len(previous[symbol]) == 1:
                    symbol = next(iter(previous[symbol]))
                if symbol in hg:
                    known_genes.add(symbol)
                    if interaction["MOA"] == "1":
                        dc_moa.add(symbol)
        candidates.append({**disposition, "aliases": "|".join(sorted(names)),
            "fda_applications": "|".join(sorted({a for a, _ in hits})),
            "us_single_ingredient_product": bool(ingredients & single),
            "open_targets_genes": "|".join(sorted(ot)), "measured_targets": "|".join(sorted(measured)),
            "drugcentral_genes": "|".join(sorted(known_genes)),
            "oncology_labels": "|".join(sorted(label for _, label in oncology[mid]))})
        for gene in sorted(ot):
            h = ensembl.get(gene, {})
            column = columns.get(h.get("entrez_id"), (None, ""))[1]
            crosswalk.append({"drug_id": "DC" + sid, "gene": h.get("symbol", ""), "ensembl": gene,
                "entrez": h.get("entrez_id", ""), "hgnc_id": h.get("hgnc_id", ""),
                "depmap_column": column, "depmap_measured": int(bool(column)),
                "drugcentral_human_interaction": int(h.get("symbol") in known_genes),
                "drugcentral_moa": int(h.get("symbol") in dc_moa), "open_targets_moa": 1})
    # A salt/alias of the same DrugCentral identity cannot count as another drug.
    deduplicated = {}
    for drug in candidates:
        key = drug["drug_id"]
        if key not in deduplicated:
            deduplicated[key] = drug
        else:
            existing = deduplicated[key]
            for field in ("aliases", "fda_ingredients", "fda_applications"):
                existing[field] = "|".join(sorted(set(existing[field].split("|")) | set(drug[field].split("|"))))
    candidates = list(deduplicated.values())
    unique_cross = {(r["drug_id"], r["ensembl"]): r for r in crosswalk}
    write_tsv(output / "universe_eligibility.tsv", dispositions)
    write_tsv(output / "candidate_metadata.tsv", candidates)
    write_tsv(output / "candidate_target_crosswalk.tsv", unique_cross.values())
    genes = sorted({g for d in candidates for g in d["measured_targets"].split("|")})
    selected_columns = [columns[ensembl[g]["entrez_id"]][0] for g in genes]
    effects = scores[:, selected_columns]
    finite_effects = np.where(np.isfinite(effects), effects, np.nan)
    pan = np.nanmedian(finite_effects, axis=0)
    gene_indices = {g: i for i, g in enumerate(genes)}
    members = defaultdict(list)
    for cancer, model, _ in cohorts(source / "depmap_chronos.npz", source / "Model_hf.csv",
                                   Path(__file__).with_name("cohort_rules.tsv")):
        members[cancer].append(model)
    ot_maps = {}
    for mode in ("direct", "indirect"):
        rows = json.loads((source / f"ot-associations/association_overall_{mode}.json").read_text(encoding="utf-8"))
        ot_maps[mode] = {(g, d): s for g, d, s in rows if s is not None}
        if len(rows) != len(ot_maps[mode]):
            raise ValueError("Unexpected null/duplicate association")
    rows = []
    for cancer in tsv(release / "cancers.tsv"):
        code, disease = cancer["tcga"], cancer["ot_disease_id"]
        ix = [model_indices[m] for m in sorted(members[code])]
        cancer_effects = finite_effects[ix, :]
        counts = np.isfinite(cancer_effects).sum(axis=0)
        medians = np.full(len(genes), np.nan, dtype=effects.dtype)
        valid = counts > 0
        medians[valid] = np.nanmedian(cancer_effects[:, valid], axis=0)
        delta = pan - medians
        for drug in candidates:
            available = [g for g in drug["measured_targets"].split("|") if np.isfinite(delta[gene_indices[g]])]
            best = max(available, key=lambda g: float(delta[gene_indices[g]])) if available else None
            row = {"tcga": code, "task_id": cancer["task_id"], "model_count": len(ix),
                "drug_id": drug["drug_id"], "ingredient": drug["ingredient"],
                "annotated_MOA_targets": drug["annotated_MOA_targets"], "measured_MOA_targets": len(available),
                "depmap": float(delta[gene_indices[best]]) if best else "",
                "best_depmap_gene": ensembl[best]["symbol"] if best else "",
                "min_depmap_target_models": min((int(counts[gene_indices[g]]) for g in available), default=0)}
            for mode, mapping in ot_maps.items():
                values = [mapping[g, disease] for g in drug["open_targets_genes"].split("|") if (g, disease) in mapping]
                row["ot_" + mode] = max(values, default="")
                row[mode + "_association_targets"] = len(values)
            rows.append(row)
    write_tsv(output / "all_eligible_scores.tsv", rows)
    summary = {"approved_names_checked": len(dispositions), "eligible_drugs": len(candidates),
        "pairs": len(rows), "min_measured_targets": min_measured_targets,
        "partially_covered_drugs": sum(d["measured_MOA_targets"] < d["annotated_MOA_targets"] for d in candidates),
        "dispositions": dict(Counter(d["disposition"] for d in dispositions)),
        "inputs_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in
            (source / "FDA_Approved.csv", source / "openfda-20261224.zip", source / "ot-derived.json",
             source / "hgnc_complete_set.txt", source / "drug.target.interaction.tsv.gz")}}
    (output / "universe_manifest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--min-measured-targets", type=int, default=1)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.release, args.output, args.min_measured_targets), ensure_ascii=False))
