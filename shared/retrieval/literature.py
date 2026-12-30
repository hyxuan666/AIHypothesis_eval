"""Rate-limited searches of PubMed and Europe PMC. Cache responses locally per snapshot."""
import hashlib
import json
import os
import time
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4
from xml.etree import ElementTree


def _pubmed_metadata(response):
    root = ElementTree.parse(response).getroot()
    if root.find(".//ERROR") is not None:
        raise ValueError("PubMed did not return the requested records")
    result = []
    for node in root.findall("PubmedArticle"):
        citation = node.find("MedlineCitation")
        title = citation.find("Article/ArticleTitle")
        ids = {a.get("IdType"): a.text for a in node.findall("PubmedData/ArticleIdList/ArticleId")}
        result.append({
            "pmid": citation.findtext("PMID"), "doi": ids.get("doi"), "pmcid": ids.get("pmc"),
            "title": "" if title is None else "".join(title.itertext()),
            "abstract": " ".join("".join(a.itertext()) for a in citation.findall("Article/Abstract/AbstractText")),
            "mesh": [d.text for d in citation.findall("MeshHeadingList/MeshHeading/DescriptorName")],
        })
    return {"records": result}


class LiteratureClient:
    """Use one client per provider in a batch. A run may resume from its existing cache."""

    def __init__(self, cache):
        self.cache = Path(cache)
        self.cache.mkdir(parents=True, exist_ok=True)
        # All project processes for this OS user share a clock for each service.
        state = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".cache") / "AIHypothesisEval"
        state.mkdir(parents=True, exist_ok=True)
        self.clock_file = state / "literature-rate.sqlite3"
        with closing(sqlite3.connect(self.clock_file, timeout=30)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS limits (service TEXT PRIMARY KEY, next_call REAL NOT NULL)")

    def _gate(self, service, backoff=0):
        while True:
            with closing(sqlite3.connect(self.clock_file, timeout=30)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT next_call FROM limits WHERE service = ?", (service,)).fetchone()
                now = time.time()
                next_call = row[0] if row else 0
                if backoff or next_call <= now:
                    db.execute("INSERT OR REPLACE INTO limits VALUES (?, ?)",
                               (service, max(next_call, now + (backoff or 1.05))))
                    return
            time.sleep(max(0, next_call - time.time()))

    def _get(self, url, params):
        # The query, retrieval mode and date constraint are part of the cache key.
        key = hashlib.sha256((url + "?" + urlencode(sorted(params.items()))).encode()).hexdigest()
        cache_file = self.cache / (key + ".json")
        if cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))
        options = dict(params)
        if "ncbi.nlm.nih.gov" in url:
            options["tool"] = "AIHypothesisEval"
            if os.getenv("NCBI_EMAIL"):
                options["email"] = os.environ["NCBI_EMAIL"]
        encoded = urlencode(options)
        post = len(encoded) > 3000
        endpoint = url + "POST" if post and url.endswith("/rest/search") else url
        request = Request(endpoint if post else endpoint + "?" + encoded, data=encoded.encode() if post else None,
                          headers={"User-Agent": "AIHypothesisEval/1.0"})
        service = "pubmed" if "ncbi.nlm.nih.gov" in url else "europe_pmc"
        for attempt in range(5):
            self._gate(service)
            try:
                with urlopen(request, timeout=45) as response:
                    body = _pubmed_metadata(response) if params.get("retmode") == "xml" else json.load(response)
                if "error" in body or "ERROR" in body:
                    raise ValueError("Provider rejected the query: " + str(body)[:300])
                entry = {"retrieved_utc": datetime.now(timezone.utc).isoformat(), "body": body}
                tmp = cache_file.with_name(key + "." + uuid4().hex + ".tmp")
                tmp.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
                tmp.replace(cache_file)
                return entry
            except (HTTPError, URLError, TimeoutError, ConnectionError) as exc:
                if isinstance(exc, HTTPError) and exc.code not in {429, 500, 502, 503, 504}:
                    raise
                delay = 2 ** (attempt + 1)
                if isinstance(exc, HTTPError) and (wait := exc.headers.get("Retry-After")):
                    if wait.isdigit():
                        delay = max(delay, int(wait))
                    else:
                        delay = max(delay, parsedate_to_datetime(wait).timestamp() - time.time())
                self._gate(service, delay)
                if attempt == 4:
                    raise

    def pubmed(self, query, limit=100):
        return self._get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
                         {"db": "pubmed", "retmode": "json", "retmax": limit, "term": query})

    def pubmed_records(self, pmids):
        """Retrieve up to 200 PMIDs per call; compare returned IDs to requested IDs before review."""
        ids = sorted({str(p) for p in pmids})
        if not ids or len(ids) > 200 or not all(p.isdigit() for p in ids):
            raise ValueError("Expected 1 to 200 numeric PubMed identifiers")
        return self._get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi",
                         {"db": "pubmed", "retmode": "xml", "id": ",".join(ids)})

    def europe_pmc(self, query, limit=100, cursor="*", result_type="core"):
        return self._get("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                         {"query": query, "format": "json", "resultType": result_type, "pageSize": limit,
                          "cursorMark": cursor})
