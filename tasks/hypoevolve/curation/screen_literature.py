"""Screen drug–cancer combinations using logical unions to reduce API traffic.

Run from the repository root. Input TSV: drug_id, ingredient, aliases (pipe-delimited).
Outputs are retrieval records only; classification of the intervention is a separate step.
"""
import argparse
import csv
import json
import sys
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from shared.retrieval.literature import LiteratureClient


def read_tsv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def union_query(source, aliases, terms, cutoff):
    def quote(s):
        return '"' + s.replace('"', ' ').strip() + '"'
    if source == "pubmed":
        drugs = " OR ".join(quote(s) + "[tw]" for s in aliases)
        diseases = " OR ".join(quote(t) + "[tw]" for t in terms)
        return f'({drugs}) AND ({diseases}) AND ("1800/01/01"[dp] : "{cutoff.replace("-", "/")}"[dp])'
    def group(field, values):
        return field + ":(" + " OR ".join(quote(x) for x in values) + ")"
    drugs = group("TITLE_ABS", aliases) + " OR " + group("CHEM", aliases)
    diseases = group("TITLE_ABS", terms) + " OR " + group("KW", terms)
    return f"({drugs}) AND ({diseases}) AND FIRST_PDATE:[1800-01-01 TO {cutoff}]"


def screen(source, drugs, tasks, output, cache, cutoff, limit):
    terms = sorted({t for row in tasks for t in row["terms"].split("|")})
    client = LiteratureClient(cache / source)
    target = output / source
    target.mkdir(parents=True, exist_ok=True)
    def search(drug):
        aliases = sorted(set(drug["aliases"].split("|")) | {drug["ingredient"]})
        query = union_query(source, aliases, terms, cutoff)
        dest = target / (drug["drug_id"] + ".json")
        if dest.exists():
            previous = json.loads(dest.read_text(encoding="utf8"))
            if previous.get("query") == query and previous.get("complete"):
                return
        result = dict(source=source, drug_id=drug["drug_id"], ingredient=drug["ingredient"],
                      aliases=aliases, query=query, cutoff=cutoff)
        try:
            if source == "pubmed":
                response = client.pubmed(query, limit)
                data = response["body"]["esearchresult"]
                if data.get("ERROR") or data.get("errorlist", {}).get("fieldsnotfound"):
                    raise ValueError(str(data)[:240])
                result.update(count=int(data["count"]), pmids=data["idlist"],
                              translation=data["querytranslation"],warnings=data.get("warninglist",{}))
                result["complete"] = len(result["pmids"]) == result["count"]
            else:
                response = client.europe_pmc(query, limit, result_type="lite")
                data = response["body"]
                result.update(count=data["hitCount"], records=data["resultList"]["result"])
                result["complete"] = len(result["records"]) == result["count"]
            result["retrieved_utc"] = response["retrieved_utc"]
        except (OSError, ValueError, KeyError) as exc:
            result.update(complete=False, error=str(exc)[:500])
        tmp = dest.with_suffix(".tmp")
        tmp.write_text(json.dumps(result,ensure_ascii=False),encoding="utf8")
        tmp.replace(dest)
    with ThreadPoolExecutor(max_workers=3 if source=="europe_pmc" else 2) as pool:
        list(pool.map(search,drugs))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("drugs",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--terms",type=Path,default=Path(__file__).with_name("disease_search_terms.tsv"))
    parser.add_argument("--cache",type=Path,required=True)
    parser.add_argument("--cutoff",type=date.fromisoformat,required=True)
    parser.add_argument("--limit",type=int,default=100)
    args=parser.parse_args()
    drugs, tasks=read_tsv(args.drugs),read_tsv(args.terms)
    if not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")
    if not drugs or not tasks:
        parser.error("Both drugs and diseases are required")
    if len({r["drug_id"] for r in drugs})!=len(drugs):
        parser.error("Drug IDs must be unique")
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs=[pool.submit(screen,s,drugs,tasks,args.output,args.cache,args.cutoff.isoformat(),args.limit) for s in ["pubmed","europe_pmc"]]
        for job in jobs:
            job.result()
    incomplete = [(s,d["drug_id"]) for s in ("europe_pmc","pubmed") for d in drugs
                  if not json.loads((args.output/s/(d["drug_id"]+".json")).read_text(encoding="utf8")).get("complete")]
    if incomplete:
        parser.exit(2, f"{len(incomplete)} incomplete searches. See per-drug results before interpreting any negatives.\n")
