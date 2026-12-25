"""Retrieve the exact citations in a frozen evidence packet for local framework runs."""
import argparse
import json
import re
import sys
from html import unescape
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from shared.retrieval.literature import LiteratureClient
from validate_release import read_jsonl


def materialize(refs, output, cache):
    client = LiteratureClient(cache)
    references = read_jsonl(refs)
    ids = sorted({paper["pmid"] for task in references for query in task["queries"]
                  for paper in query["records"] if paper.get("pmid")})
    by_pmid = {}
    for i in range(0, len(ids), 180):
        batch = client.pubmed_records(ids[i:i + 180])
        by_pmid.update({r["pmid"]: r for r in batch["body"]["records"]})
    output.mkdir(parents=True, exist_ok=True)
    for task in references:
        for query in task["queries"]:
            for p in query["records"]:
                data = by_pmid.get(p.get("pmid"))
                if data is None:
                    if p.get("pmid"):
                        source, identifier = "MED", p["pmid"]
                    else:
                        source, identifier = urlsplit(p["url"]).path.rstrip("/").split("/")[-2:]
                    if not re.fullmatch(r"[A-Za-z0-9_-]+", identifier):
                        raise ValueError(f"Unexpected article ID: {identifier}")
                    candidates = [f"EXT_ID:{identifier}"]
                    if p.get("doi"):
                        candidates.append(f'DOI:"{p["doi"]}"')
                    hit = None
                    for exact in candidates:
                        result = client.europe_pmc(exact, 10)["body"]["resultList"]["result"]
                        hit = next((r for r in result if str(r.get("id")) == identifier and r.get("source") == source), None)
                        if hit is not None:
                            break
                    if hit is None:
                        raise ValueError(f"Unavailable frozen reference: {p['url']}")
                    data = {"title": hit.get("title"), "abstract": unescape(re.sub(r"<[^>]+>", " ", hit.get("abstractText", "")))}
                p.update({key: data[key] for key in ("title", "abstract") if data.get(key)})
        path = output / (task["task_id"] + ".json")
        path.write_text(json.dumps(task, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("refs", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args()
    materialize(args.refs, args.output, args.cache)
