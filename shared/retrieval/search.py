"""Retrieve a common literature evidence packet for hypothesis-generation frameworks."""
import argparse
import json
import re
from html import unescape
from datetime import date
from pathlib import Path

from .literature import LiteratureClient


def search(topic, cutoff, limit, cache, include_abstracts=False):
    client = LiteratureClient(cache)
    quoted = cutoff.replace("-", "/")
    p_query = f'({topic}) AND ("1800/01/01"[dp] : "{quoted}"[dp])'
    e_query = f"({topic}) AND FIRST_PDATE:[1800-01-01 TO {cutoff}]"
    pubmed = client.pubmed(p_query, limit)
    epmc = client.europe_pmc(e_query, limit, result_type="core" if include_abstracts else "lite")
    p = pubmed["body"]["esearchresult"]
    e = epmc["body"]
    if p.get("ERROR") or p.get("errorlist", {}).get("fieldsnotfound"):
        raise ValueError(f"Invalid PubMed query: {topic}")
    papers = {}
    for pmid in p["idlist"]:
        papers["MED:" + pmid] = {"sources": ["pubmed"], "pmid": pmid,
                                 "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"}
    if p["idlist"]:
        for record in client.pubmed_records(p["idlist"])["body"]["records"]:
            paper = papers["MED:" + record["pmid"]]
            paper.update({k: record[k] for k in ("doi", "title", "pmcid")})
            if include_abstracts and record["abstract"]:
                paper["abstract"] = record["abstract"]
    for r in e["resultList"]["result"]:
        key = "MED:" + r["pmid"] if r.get("pmid") else r["source"] + ":" + r["id"]
        paper = papers.setdefault(key, {"sources": []})
        paper["sources"].append("europe_pmc")
        paper.update({k: r[k] for k in ("pmid", "pmcid", "doi", "title") if r.get(k)})
        if include_abstracts and r.get("abstractText"):
            paper.setdefault("abstract", unescape(re.sub(r"<[^>]+>", " ", r["abstractText"])).strip())
        if r.get("license"):
            paper["reported_license"] = r["license"]
        paper.setdefault("url", f'https://europepmc.org/article/{r["source"]}/{r["id"]}')
    return {"topic": topic, "cutoff": cutoff, "limit_per_provider": limit,
            "queries": {"pubmed": p_query, "europe_pmc": e_query},
            "retrieved_utc": {"pubmed": pubmed["retrieved_utc"], "europe_pmc": epmc["retrieved_utc"]},
            "total_hits": {"pubmed": int(p["count"]), "europe_pmc": e["hitCount"]},
            "pubmed_warnings": p.get("warninglist", {}), "papers": list(papers.values())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("topic", help="Search terms or a Boolean query valid in both services")
    parser.add_argument("--cutoff", type=date.fromisoformat, required=True)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--abstracts", action="store_true", help="Include available abstracts for local review")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.limit <= 100:
        parser.error("--limit must be between 1 and 100 per provider")
    packet = search(args.topic, args.cutoff.isoformat(), args.limit, args.cache, args.abstracts)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(packet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
