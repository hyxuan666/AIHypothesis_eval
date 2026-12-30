"""Transparent target-record alignment, independent of database numeric scores."""
import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

from .frozen import file_hash, load_frozen


def key(value):
    return str(value).strip().casefold()


class TargetMatcher:
    def __init__(self, crosswalk, hgnc=None):
        self.by_drug, self.exact, self.aliases = defaultdict(dict), defaultdict(set), defaultdict(set)
        self.sources = {"crosswalk_sha256": file_hash(crosswalk)}
        with Path(crosswalk).open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                gene = row["gene"]
                self.by_drug[row["drug_id"]][gene] = row
                for field in ("gene", "ensembl", "entrez", "hgnc_id"):
                    if row[field]:
                        self.exact[key(row[field])].add(gene)
        if hgnc:
            self.sources.update(hgnc_sha256=file_hash(hgnc), alias_source="HGNC complete set; approved records only",
                                alias_source_url="https://www.genenames.org/download/archive/")
            with Path(hgnc).open(encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f, delimiter="\t"):
                    if row["status"] != "Approved":
                        continue
                    gene = row["symbol"]
                    for field in ("symbol", "hgnc_id", "ensembl_gene_id", "entrez_id", "name"):
                        if row.get(field):
                            self.exact[key(row[field])].add(gene)
                    for field in ("alias_symbol", "prev_symbol", "alias_name", "prev_name"):
                        for alias in row.get(field, "").split("|"):
                            if alias:
                                self.aliases[key(alias)].add(gene)

    def match(self, name, drug_id):
        term = key(name)
        if re.fullmatch(r"ensg\d+\.\d+", term):
            term = term.rsplit(".", 1)[0]
        genes = self.exact.get(term) or self.aliases.get(term) or set()
        origin = "standard_identifier" if term in self.exact else "hgnc_alias" if genes else None
        out = {"claimed_target": name, "mapping_source": origin, "mapped_genes": sorted(genes)}
        if len(genes) > 1:
            return {**out, "category": "ambiguous"}
        if not genes:
            pathway = re.search(r"\b(pathway|signalling|signaling|axis|cascade)\b|通路|信号轴", term)
            return {**out, "category": "non_gene_or_pathway" if pathway else "unmapped"}
        gene = next(iter(genes))
        row = self.by_drug.get(drug_id, {}).get(gene)
        if row is None:
            return {**out, "category": "unmapped", "note": "gene identified; no matching target record for this drug"}
        if row["open_targets_moa"] == "1":
            category = "open_targets_moa"
        elif row["drugcentral_moa"] == "1":
            category = "drugcentral_moa_only"
        elif row["drugcentral_human_interaction"] == "1":
            category = "drugcentral_interaction_only"
        else:
            category = "unmapped"
        return {**out, "category": category, "depmap_available": bool(row["depmap_column"]),
                "identifiers": {k: row[k] for k in ("gene", "ensembl", "entrez", "hgnc_id")}}

    def candidate(self, candidate):
        drug = candidate["drug_id"]
        primary = candidate.get("primary_target", "UNSPECIFIED")
        status = candidate.get("primary_target_status", "legacy_missing_primary_target")
        targets = candidate.get("targets", candidate.get("claimed_targets", []))
        if status == "legacy_missing_primary_target":
            category, members = status, []
        elif primary == "UNSPECIFIED":
            category, members = "unspecified", []
        elif primary == "MULTI_TARGET":
            category, members = "multi_target", [self.match(t, drug) for t in targets]
        else:
            members = [self.match(primary, drug)]
            category = members[0]["category"]
        claimed = [self.match(t, drug) for t in targets]
        matched = sum(x["category"] in ("open_targets_moa", "drugcentral_moa_only", "drugcentral_interaction_only") for x in members)
        ambiguous_set = primary == "MULTI_TARGET" and any(not x.get("mapped_genes") or x["category"] == "ambiguous" for x in members)
        known = list(self.by_drug.get(drug, {}).values())
        return {"candidate_id": candidate["candidate_id"], "drug_id": drug, "primary_target": primary,
                "primary_target_status": status, "category": category,
                "primary_set_ambiguous": ambiguous_set,
                "primary_target_count": None if ambiguous_set else len(members),
                "declared_primary_list_entry_count": len(members), "declared_list_matched_count": matched,
                "primary_matched_count": None if ambiguous_set else matched,
                "primary_match_fraction": matched / len(members) if members and not ambiguous_set else None,
                "ambiguity_note": "MULTI_TARGET list contains non-gene, ambiguous or unidentified objects; no subset is automatically promoted to primary." if ambiguous_set else None,
                "primary_alignments": members, "claimed_target_alignments": claimed,
                "known_target_count": len(known), "known_moa_target_count": sum(r["drugcentral_moa"] == "1" for r in known),
                "known_depmap_target_count": sum(bool(r["depmap_column"]) for r in known),
                "known_moa_depmap_target_count": sum(r["drugcentral_moa"] == "1" and bool(r["depmap_column"]) for r in known),
                "known_open_targets_moa_target_count": sum(r["open_targets_moa"] == "1" for r in known),
                "sources": self.sources,
                "interpretation": "Unmapped is not false. No database score chooses the model's primary target."}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run_dir", type=Path)
    cli.add_argument("--crosswalk", type=Path, required=True)
    cli.add_argument("--hgnc", type=Path)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    source = load_frozen(args.run_dir)
    if args.output.exists():
        raise ValueError("Use a new target alignment output")
    matcher = TargetMatcher(args.crosswalk, args.hgnc)
    args.output.write_text(json.dumps([matcher.candidate(c) for c in source["candidates"]], ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
