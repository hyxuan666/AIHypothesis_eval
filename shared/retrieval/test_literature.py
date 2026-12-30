"""Offline checks of service-wide pacing, cache reuse and rate-limit backoff."""
import io
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from .literature import LiteratureClient


class Clock:
    def __init__(self):
        self.now = 1000.0

    def sleep(self, delay):
        if delay < 0:
            raise AssertionError("Negative backoff")
        self.now += delay


class LiteratureRateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.clock = Clock()
        self.started = []
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "user-state")}))
        stack.enter_context(patch("shared.retrieval.literature.time.time", lambda: self.clock.now))
        stack.enter_context(patch("shared.retrieval.literature.time.sleep", self.clock.sleep))
        stack.enter_context(patch("shared.retrieval.literature.urlopen", self.endpoint))
        self.first = LiteratureClient(self.root / "cache-a")
        self.second = LiteratureClient(self.root / "cache-b")

    def endpoint(self, request, timeout):
        self.started.append(("pubmed" if "ncbi.nlm.nih.gov" in request.full_url else "europe_pmc", self.clock.now))
        if "efetch.fcgi" in request.full_url:
            return io.BytesIO(b"<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID>"
                              b"<Article><ArticleTitle>Protocol source</ArticleTitle></Article>"
                              b"</MedlineCitation></PubmedArticle></PubmedArticleSet>")
        return io.BytesIO(json.dumps({"esearchresult": {"count": "1", "idlist": ["1"]},
                                     "resultList": {"result": []}}).encode())

    def test_pubmed_search_and_fetch_share_clock_across_clients_and_caches(self):
        self.assertEqual(self.first.clock_file, self.second.clock_file)
        self.first.pubmed("first query")
        self.second.pubmed_records([1])
        self.first.pubmed("second query")
        times = [when for service, when in self.started if service == "pubmed"]
        self.assertEqual(len(times), 3)
        self.assertTrue(all(right - left >= 1.0 for left, right in zip(times, times[1:])))

    def test_cache_hit_does_not_send_request_or_consume_another_slot(self):
        entry = self.first.pubmed("cached query")
        now = self.clock.now
        self.assertEqual(entry, self.first.pubmed("cached query"))
        self.assertEqual(len(self.started), 1)
        self.assertEqual(self.clock.now, now)

    def test_providers_have_independent_shared_limits(self):
        self.first.pubmed("query")
        self.first.europe_pmc("first query")
        self.second.europe_pmc("second query")
        self.assertEqual(self.started[0][1], self.started[1][1])
        self.assertGreaterEqual(self.started[2][1] - self.started[1][1], 1.0)

    def test_429_honours_retry_after_before_next_network_request(self):
        attempts = []
        def throttled(request, timeout):
            attempts.append(self.clock.now)
            if len(attempts) == 1:
                headers = Message()
                headers["Retry-After"] = "7"
                raise HTTPError(request.full_url, 429, "Rate limit", headers, io.BytesIO())
            return self.endpoint(request, timeout)
        with patch("shared.retrieval.literature.urlopen", throttled):
            self.first.pubmed("retry query")
        self.assertEqual(len(attempts), 2)
        self.assertGreaterEqual(attempts[1] - attempts[0], 7)

    def test_non_retryable_http_error_stops_after_one_request(self):
        attempts = []
        def denied(request, timeout):
            attempts.append(self.clock.now)
            raise HTTPError(request.full_url, 403, "Denied", Message(), io.BytesIO())
        with patch("shared.retrieval.literature.urlopen", denied), self.assertRaises(HTTPError):
            self.first.pubmed("denied query")
        self.assertEqual(len(attempts), 1)


if __name__ == "__main__":
    unittest.main()
