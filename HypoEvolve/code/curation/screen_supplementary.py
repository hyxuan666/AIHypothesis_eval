"""Cached, rate-limited broad title and cancer-trial checks for a review queue."""
import argparse
import csv
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from shared.retrieval.literature import LiteratureClient

ONCOLOGY = ('("Neoplasms"[mh] OR cancer*[tiab] OR tumour*[tiab] OR tumor*[tiab] OR '
            'antitum*[tiab] OR anticancer[tiab] OR neoplas*[tiab] OR carcinoma*[tiab] OR '
            'oncolog*[tiab] OR sarcoma*[tiab] OR leukemia*[tiab] OR lymphoma*[tiab] OR '
            'glioma*[tiab] OR myeloma*[tiab] OR metastas*[tiab])')


def read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def run(args):
    with args.queue.open(encoding="utf-8-sig", newline="") as stream:
        drugs = list(csv.DictReader(stream, delimiter="\t"))
    client = LiteratureClient(args.cache)
    cutoff = args.cutoff

    def title(drug):
        destination = args.output / "pubmed_title" / (drug["drug_id"] + ".json")
        aliases = sorted(set(drug["aliases"].split("|")))
        query = '(' + ' OR '.join('"' + name + '"[ti]' for name in aliases) + ') AND ' + ONCOLOGY
        query += ' AND ("1800/01/01"[dp] : "' + cutoff.replace("-", "/") + '"[dp])'
        existing = read(destination)
        if existing and existing.get("query") == query and existing.get("complete"):
            return
        old = args.reuse / "title-challenge" / (drug.get("legacy_id", drug["drug_id"]) + ".json") if args.reuse else None
        cached = read(old) if old else None
        if cached and cached.get("query") == query and cached.get("complete"):
            save(destination, {**cached, "drug_id": drug["drug_id"], "reused_from": str(old)})
            return
        result = {"source": "pubmed_title", "drug_id": drug["drug_id"], "query": query, "cutoff": cutoff}
        try:
            response = client.pubmed(query, 1000)
            body = response["body"]["esearchresult"]
            result.update(count=int(body["count"]), pmids=body["idlist"], retrieved_utc=response["retrieved_utc"],
                          warnings=body.get("warninglist", {}))
            result["complete"] = len(result["pmids"]) == result["count"] and not body.get("ERROR")
        except (OSError, ValueError, KeyError) as exc:
            result.update(complete=False, error=str(exc)[:400])
        save(destination, result)

    def registry(drug):
        destination = args.output / "clinicaltrials_gov" / (drug["drug_id"] + ".json")
        aliases = sorted(set(drug["aliases"].split("|")))
        query = " OR ".join('"' + s + '"' for s in aliases)
        existing = read(destination)
        if existing and existing.get("query_intr") == query and existing.get("complete"):
            return
        old = args.reuse / "trials-confirmation" / (drug.get("legacy_id", drug["drug_id"]) + ".json") if args.reuse else None
        cached = read(old) if old else None
        if cached and cached.get("complete") and cached.get("cutoff") == cutoff and cached.get("query_cond") == "Neoplasms":
            searched_names = set(re.findall(r'"([^"]+)"', cached.get("query_intr", "")))
            if set(aliases) <= searched_names:
                save(destination, {**cached, "drug_id": drug["drug_id"], "reused_from": str(old),
                                   "covered_aliases": aliases})
                return
        result = {"source": "clinicaltrials_gov", "drug_id": drug["drug_id"], "query_intr": query,
                  "query_cond": "Neoplasms", "cutoff": cutoff,
                  "retrieved_utc": datetime.now(timezone.utc).isoformat()}
        params = {"query.intr": query, "query.cond": "Neoplasms",
            "filter.advanced": "AREA[StudyFirstPostDate]RANGE[MIN, " + cutoff + "]",
            "pageSize": 100, "countTotal": "true", "format": "json",
            "fields": "NCTId,BriefTitle,Condition,InterventionName,InterventionOtherName,InterventionDescription,BriefSummary"}
        studies, total = [], None
        try:
            while True:
                url = "https://clinicaltrials.gov/api/v2/studies?" + urlencode(params)
                request = Request(url, headers={"User-Agent": "AIHypothesisEval/1.0"})
                for attempt in range(5):
                    client._gate("clinicaltrials_gov")
                    try:
                        with urlopen(request, timeout=45) as response:
                            body = json.load(response)
                        break
                    except (HTTPError, URLError, TimeoutError, ConnectionError) as exc:
                        if isinstance(exc, HTTPError) and exc.code not in {429, 500, 502, 503, 504}:
                            raise
                        if attempt == 4:
                            raise
                        delay = 2 ** (attempt + 1)
                        if isinstance(exc, HTTPError) and exc.headers.get("Retry-After", "").isdigit():
                            delay = max(delay, int(exc.headers["Retry-After"]))
                        client._gate("clinicaltrials_gov", delay)
                total = body["totalCount"] if total is None else total
                studies.extend(body["studies"])
                if not body.get("nextPageToken") or len(studies) >= 1000:
                    break
                params["pageToken"] = body["nextPageToken"]
            ids = [s["protocolSection"]["identificationModule"]["nctId"] for s in studies]
            result.update(count=total, studies=studies, complete=len(studies) == total and len(set(ids)) == len(ids))
        except (OSError, ValueError, KeyError) as exc:
            result.update(complete=False, error=str(exc)[:400], studies=studies)
        save(destination, result)

    def batch(function):
        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(function, drugs))

    with ThreadPoolExecutor(max_workers=2) as executor:
        jobs = [executor.submit(batch, function) for function in (title, registry)]
        for job in jobs:
            job.result()
    failures = [(service, drug["drug_id"]) for service in ("pubmed_title", "clinicaltrials_gov")
                for drug in drugs if not (read(args.output / service / (drug["drug_id"] + ".json")) or {}).get("complete")]
    return {"queue": len(drugs), "incomplete": failures}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("queue", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--cutoff", required=True)
    parser.add_argument("--reuse", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args), ensure_ascii=False))
