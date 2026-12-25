"""Deterministic mechanism checks; the fixture's scores have no scientific meaning."""
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

from CycleResearcher.code.tasks import ROOT
from CycleResearcher.code.workflow import CRITERIA
from .search import Config, Search, adjust_xi, sample_pool, swap_probability


TASK = {"kind": "open", "task_id": "demo", "question": "How might tile color affect warming?",
        "survey": "", "choices": []}
RECORD = {"id": "fixture-1", "title": "Illustrative tile observation", "abstract": "Tile color differed."}
EVIDENCE = {"task_id": "demo", "records": [RECORD], "backend": "fixture"}


class Fixture:
    def __init__(self):
        self.n = 0

    def generate(self, prompt, payload):
        self.n += 1
        motifs = ("surface absorption", "conduction to the base", "air circulation", "surface finish")
        motif = motifs[self.n % len(motifs)]
        support = [{"source_id": RECORD["id"], "claim": "Tiles differed in color.",
                    "quote": "Tile color differed."}] if payload["records"] else []
        idea = {"idea": f"Illustrative claim {self.n}", "title": str(self.n), "mechanism": motif,
                "principle": "Illustrative thermal mechanism.", "rationale": "Fixture assumption.",
                "prediction": "The temperature ordering should change with the proposed factor.",
                "choice": None, "support": support}
        return idea, {"usage": {"total_tokens": 10}}

    def judge(self, prompt, payload):
        assert set(payload) == {"task", "idea", "records"}
        n = int(payload["idea"]["title"])
        scores = {"task_fit": n % 5, "testability": (n // 2) % 5, "mechanistic_coherence": 3,
                  "evidence_support": 4 if payload["records"] else None}
        checks = [{"index": 0, "source_id": RECORD["id"], "verdict": "partial",
                   "reason": "Illustrative partial support."}] if payload["records"] else []
        return {"scores": scores, "reasons": dict.fromkeys(CRITERIA, "Test reason."),
                "strength": "Clarity", "main_weakness": "Unverified", "suggested_check": "Compare tiles",
                "evidence_checks": checks}, {"usage": {"total_tokens": 12}}


def trial(config=Config(), evidence=EVIDENCE, generator=None, judge=None):
    fixture = Fixture()
    return Search(config, TASK, evidence, generator or fixture.generate, judge or fixture.judge,
                  lambda *_: None).run()


class SchedulerTests(unittest.TestCase):
    def test_swaps_move_both_members_or_neither(self):
        s = Search(Config(swap_pairs=1), TASK, EVIDENCE, None, None, lambda *_: None)
        s.archive = {"A": {"energy": .9}, "B": {"energy": .1}}
        s.pools = {"cold": ["A"], "hot": ["B"]}
        s.exchange(1)
        self.assertEqual(s.pools, {"cold": ["B"], "hot": ["A"]})
        s.exchange(2)
        self.assertFalse(s.swaps[-1]["accepted"])
        self.assertEqual(s.pools, {"cold": ["B"], "hot": ["A"]})
        self.assertFalse(s.calls)

    def test_temperature_changes_selection_pressure(self):
        import random
        archive = {"high": {"energy": 0}, "low": {"energy": 1}}
        def frequency(beta):
            rng = random.Random(15)
            return sum(sample_pool(archive, archive, beta, 1, rng) == ["high"] for _ in range(1000))
        self.assertGreater(frequency(6), 980)
        self.assertLess(frequency(1), 800)

    def test_gate_and_adaptation(self):
        cfg = Config()
        self.assertEqual(swap_probability(.6, .2, cfg, 1), 1)
        self.assertEqual(swap_probability(.2, .2, cfg, 1), 1)
        self.assertAlmostEqual(swap_probability(.2, .4, cfg, 1), math.exp(-1))
        for rate, expected in [(0, .9), (.2, 1), (.4, 1), (.5, 1.1)]:
            self.assertAlmostEqual(adjust_xi(1, rate), expected)
        self.assertEqual(adjust_xi(4, 1), 4)
        self.assertEqual(adjust_xi(.25, 0), .25)

    def test_archive_lineage_budget_and_replay(self):
        r = trial()
        self.assertEqual(r, trial())
        self.assertEqual(r["call_counts"], {"generator": 48, "judge": 48})
        self.assertEqual(len(r["swaps"]), 8)
        self.assertTrue(any(s["accepted"] for s in r["swaps"]))
        archive = r["archive"]
        self.assertEqual(archive[r["selected"]]["quality"], max(c["quality"] for c in archive.values()))
        self.assertIn(r["selected"], r["shortlist"])
        for event in r["attempts"]:
            card = archive[event["candidate_id"]]
            self.assertTrue(all(archive[p]["slot"] < card["slot"] for p in card["parents"]))
            self.assertEqual(card["components"]["evidence_support"], .5)
            self.assertAlmostEqual(card["energy"] + card["quality"], 1)
        cold, hot = r["final_pools"]["cold"], r["final_pools"]["hot"]
        self.assertEqual((len(cold), len(hot), len(set(cold + hot))), (4, 4, 8))
        for mode in ("none", "always"):
            alt = trial(Config(mode=mode))
            self.assertEqual(alt["call_counts"], r["call_counts"])
            self.assertEqual(len(alt["swaps"]), 0 if mode == "none" else 8)
            self.assertTrue(all(s["accepted"] for s in alt["swaps"]))

    def test_failed_duplicate_missing_evidence(self):
        fixed = Fixture().generate("", {"records": []})
        empty = {**EVIDENCE, "records": []}
        r = trial(Config(slots=8), empty, generator=lambda *_: fixed)
        self.assertEqual(r["call_counts"], {"generator": 8, "judge": 1})
        self.assertEqual(len(r["archive"]), 1)
        self.assertIsNone(r["archive"][r["selected"]]["scores"]["evidence_support"])
        r = trial(Config(slots=4), generator=lambda *_: ({}, {}))
        self.assertEqual(r["status"], "no_valid_candidate")
        self.assertEqual(r["call_counts"], {"generator": 4})
        invalid = fixed[0].copy()
        invalid["support"] = [{"claim": "Unverified", "source_id": "made-up", "quote": "Missing"}]
        r = trial(Config(slots=4), generator=lambda *_: (invalid, {}))
        self.assertEqual(r["call_counts"], {"generator": 4})
        self.assertIsNone(r["selected"])
        r = trial(Config(slots=4), judge=lambda *_: ({"evidence_checks": []}, {}))
        self.assertEqual(r["call_counts"], {"generator": 4, "judge": 4})
        self.assertFalse(r["archive"])

    def test_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = run_offline_example(Path(tmp))
            self.assertEqual(r["method"], "EvoDiverse-inspired/card-search-v1")
            self.assertEqual(r["call_counts"], {"generator": 48, "judge": 48})
            self.assertEqual(r["calls_without_total_tokens"], 0)


def run_offline_example(folder):
    """Exercise the real HTTP/CLI path with synthetic input and a local test server."""
    fixture = Fixture()

    class Endpoint(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            prompt, user = request["messages"]
            payload = json.loads(user["content"])
            fn = fixture.judge if "idea" in payload else fixture.generate
            answer, meta = fn(prompt["content"], payload)
            response = {"model": "synthetic-fixture", **meta, "choices": [
                {"finish_reason": "stop", "message": {"content": json.dumps(answer)}}]}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())

        def log_message(self, *args):
            pass

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "tasks.jsonl").write_text(json.dumps(TASK), encoding="utf-8")
    (folder / "sources.jsonl").write_text(json.dumps(RECORD), encoding="utf-8")
    with HTTPServer(("127.0.0.1", 0), Endpoint) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            env = dict(os.environ, OPENAI_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1",
                       OPENAI_API_KEY="", NO_PROXY="127.0.0.1")
            subprocess.run([sys.executable, "-m", "EvoDiverse.code.run", "--task", "open", "--id", "demo",
                            "--task-file", str(folder / "tasks.jsonl"), "--knowledge", str(folder / "sources.jsonl"),
                            "--output-dir", str(folder / "run"), "--model", "synthetic-fixture"],
                           check=True, cwd=ROOT, env=env, timeout=60)
        finally:
            server.shutdown()
            worker.join()
    return json.loads((folder / "run/result.json").read_text(encoding="utf-8"))
