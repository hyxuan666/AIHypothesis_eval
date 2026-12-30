import json
import os
import subprocess
import sys
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from .tasks import ROOT, load_task, retrieve
from .workflow import CRITERIA, IDEA_FIELDS, generate, review


def example_idea(task):
    return {**{key: "Illustrative hypothesis" for key in IDEA_FIELDS},
            "choice": task["choices"][0] if task["choices"] else None, "support": []}


class WorkflowTest(unittest.TestCase):
    def test_bioverge_inputs_cutoff_and_citations(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "questions.tsv"
            source.write_text("Entity_Name1\tEntity_Name2\tRelation\tTriplet\tPMID\n"
                              "Entity A\tEntity B\tHIDDEN\tHIDDEN\tHIDDEN\n", encoding="utf-8")
            task = load_task("bioverge", "BV-0001", source)
            kb = Path(tmp) / "corpus.jsonl"
            rows = [{"id": year, "title": "Entity A", "abstract": "A measured observation.",
                     "publication_date": year + "-12-31"} for year in ("2023", "2024")]
            kb.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
            idea = example_idea(task)
            citation = {"claim": "An observation about A", "source_id": "2023",
                        "quote": "A measured observation."}
            idea["support"].append(citation)

            def writer(prompt, payload):
                self.assertNotIn("HIDDEN", json.dumps(payload))
                self.assertEqual([p["id"] for p in payload["records"]], ["2023"])
                return idea, {}

            candidate = generate(task, writer, kb)
            self.assertEqual(candidate["submission"]["relation"], idea["choice"])
            citation["quote"] = "A fabricated quote"
            with self.assertRaisesRegex(ValueError, "Untraceable"):
                generate(task, writer, kb)
            with self.assertRaisesRegex(ValueError, "Untraceable"):
                generate(task, lambda *_: (idea, {}))
            idea.update(support=[], choice="not-a-relation")
            with self.assertRaisesRegex(ValueError, "vocabulary"):
                generate(task, writer, kb)

    def test_frozen_packet(self):
        task = load_task("hypoevolve", "C003")
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            paper = {"pmid": "1", "title": "Example"}
            packet = {"task_id": task["task_id"], "tcga": task["tcga"], "cutoff": "2026-12-25",
                      "queries": [{"query": "example", "records": [dict(paper, abstract="First version"),
                                                                    dict(paper, abstract="Second version")]}]}
            path = folder / "C003.json"
            path.write_text(json.dumps(packet), encoding="utf-8")
            self.assertEqual(retrieve(task, folder)["records"],
                             [{"id": "PMID:1", "title": "Example", "abstract": "First version"}])
            packet["task_id"] = "C004"
            path.write_text(json.dumps(packet), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "different task"):
                retrieve(task, folder)

    def test_generate_and_review_commands(self):
        calls = []

        class Endpoint(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                payload = json.loads(body["messages"][1]["content"])
                calls.append((self.path, body["model"], payload))
                if "idea" in payload:
                    scores = dict.fromkeys(CRITERIA, 3)
                    scores["evidence_support"] = None
                    answer = {"scores": scores, "reasons": dict.fromkeys(CRITERIA, "Reason"),
                              "strength": "Clear", "main_weakness": "Untested", "suggested_check": "Compare"}
                else:
                    answer = example_idea(payload["task"])
                response = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer)}}],
                            "model": "offline-fixture", "usage": {"total_tokens": 10}}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(response).encode())

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Endpoint) as server, TemporaryDirectory() as tmp:
            env = dict(os.environ, OPENAI_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1",
                       OPENAI_API_KEY="", CYCLE_MODEL="test", NO_PROXY="127.0.0.1")
            cmd = [sys.executable, "-m", "CycleResearcher.code.run"]
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                candidate_path = Path(tmp) / "candidate.json"
                rating_path = Path(tmp) / "rating.json"
                task_args = ["--task", "hypoevolve", "--id", "C003"]
                for args in (["generate", *task_args, "--output", str(candidate_path)],
                             ["review", str(candidate_path), "--model", "critic", "--output", str(rating_path)]):
                    subprocess.run(cmd + args, cwd=ROOT, env=env, check=True, timeout=10)
                candidate = json.loads(candidate_path.read_text(encoding="utf-8"))
                rating = json.loads(rating_path.read_text(encoding="utf-8"))
                self.assertEqual(candidate["candidate_id"], rating["candidate_id"])
                self.assertEqual(rating["mean_score"], 3)
                self.assertEqual(rating["review_call"]["usage"]["total_tokens"], 10)
                self.assertEqual(candidate["submission"]["FINAL DRUG"], candidate["idea"]["choice"])
                self.assertEqual(set(calls[1][2]), {"task", "idea", "records"})
                self.assertEqual([entry[:2] for entry in calls], [("/v1/chat/completions", "test"),
                                                                  ("/v1/chat/completions", "critic")])
                external = Path(tmp) / "idea.json"
                external.write_text(json.dumps(candidate["idea"]), encoding="utf-8")
                subprocess.run(cmd + ["review", str(external), *task_args, "--output", str(rating_path)],
                               cwd=ROOT, env=env, check=True, timeout=10)
                note = Path(tmp) / "idea.txt"
                note.write_text("One untested idea.", encoding="utf-8")
                subprocess.run(cmd + ["review", str(note), *task_args, "--output", str(rating_path)],
                               cwd=ROOT, env=env, check=True, timeout=10)
                self.assertEqual(calls[-1][2]["idea"], {"idea": "One untested idea.", "support": []})
                adjusted = review(candidate, lambda *_: ({"scores": dict.fromkeys(CRITERIA, 4),
                    "reasons": dict.fromkeys(CRITERIA, "Original model reason"), "strength": "Clear",
                    "main_weakness": "Untested", "suggested_check": "Compare"}, {}))
                self.assertIsNone(adjusted["scores"]["evidence_support"])
                self.assertEqual(adjusted["raw_scores"]["evidence_support"], 4)
                self.assertEqual(adjusted["protocol_adjustments"][0]["rule"], "empty_corpus")
            finally:
                server.shutdown()
                worker.join()
