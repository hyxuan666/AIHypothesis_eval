"""Protocol, scientific-comparison and answer-isolation regression tests."""
import copy
import io
import itertools
import json
import math
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from HypoEvolve.code.evaluate import evaluate
from HypoEvolve.code.search import bradley_terry, tournament
from HypoEvolve.code.task import HypoEvolveTask
from .client import ModelError, chat_client
from .fixture import FixtureChat
from .registry import METHODS, load
from .run import execute, read_profile
from .runtime import Budget, BudgetExceeded, Context


ROOT = Path(__file__).resolve().parents[2]


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.tasks = self.root / "tasks.jsonl"
        self.tasks.write_text(json.dumps({"task_id": "T1", "tcga": "TEST", "cancer": "Test cancer",
            "goal": "Select one drug for Test cancer.", "allowed_drugs": ["drug-a", "drug-b", "drug-c"],
            "hidden_answer": "LEAK_SENTINEL"}) + "\n", encoding="utf-8")
        self.vocab = self.root / "vocabulary.tsv"
        self.vocab.write_text("ingredient\tdrug_id\thidden_score\ndrug-a\tD1\tLEAK_SENTINEL\n"
                              "drug-b\tD2\tLEAK_SENTINEL\ndrug-c\tD3\tLEAK_SENTINEL\n", encoding="utf-8")
        self.knowledge = self.root / "evidence"
        self.knowledge.mkdir()
        packet = {"task_id": "T1", "tcga": "TEST", "cutoff": "2026-12-25", "hidden_answer": "LEAK_SENTINEL",
            "queries": [{"query": "test cancer", "records": [{"pmid": str(i + 1), "title": f"Source title {i}",
                "abstract": "A supplied observation with experimental boundaries.", "hidden_score": "LEAK_SENTINEL"}
                for i in range(6)]}]}
        (self.knowledge / "T1.json").write_text(json.dumps(packet), encoding="utf-8")
        self.adapter = HypoEvolveTask("T1", self.knowledge, self.tasks, self.vocab)

    def context(self, chat=None, budget=None):
        return Context(self.adapter, chat or FixtureChat(), budget)

    def test_adapter_allowlist_and_same_facts_for_all_roles(self):
        events = []
        ctx = Context(self.adapter, FixtureChat(), emit=lambda k, v: events.append((k, copy.deepcopy(v))))
        a, b = ctx.generate(), ctx.generate()
        ctx.review(a)
        ctx.compare(a, b)
        ctx.rank([a, b])
        requests = [v for k, v in events if k == "request"]
        self.assertEqual(len(requests), 5)
        for request in requests:
            self.assertTrue(request["prompt"].startswith(self.adapter.common_prompt()))
            self.assertEqual(request["payload"]["task"], self.adapter.task)
            self.assertEqual(request["payload"]["records"], self.adapter.records)
            self.assertNotIn("LEAK_SENTINEL", json.dumps(request))
        reviewed = next(v for v in requests if v["role"] == "reviewer")["payload"]["idea"]
        self.assertIn("targets", reviewed)
        self.assertIn("summary", reviewed)

    def test_wrong_drug_cancer_and_fabricated_quote_are_rejected(self):
        raw = FixtureChat().card(self.adapter.task, self.adapter.records)
        for field, value in (("FINAL DRUG", "outside-drug"), ("CANCER TYPE", "WRONG")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.adapter.validate({**raw, field: value})
        wrong = copy.deepcopy(raw)
        wrong["support"][0]["quote"] = "Invented quote"
        with self.assertRaises(ValueError):
            self.adapter.validate(wrong)

    def test_vocabulary_and_evidence_identity(self):
        with self.assertRaises(ValueError):
            HypoEvolveTask("T1", self.knowledge, self.tasks, ROOT / "HypoEvolve/data/vocabulary.tsv")
        packet = json.loads((self.knowledge / "T1.json").read_text())
        packet["tcga"] = "OTHER"
        (self.knowledge / "T1.json").write_text(json.dumps(packet))
        with self.assertRaises(ValueError):
            HypoEvolveTask("T1", self.knowledge, self.tasks, self.vocab)

    def test_model_cannot_override_shared_inputs(self):
        seen = []
        def chat(prompt, payload):
            seen.append(payload)
            return {}, {}
        self.context(chat).call("test", "test", {"task": {"bad": True}, "records": ["bad"]})
        self.assertEqual(seen[0]["records"], self.adapter.records)
        self.assertEqual(seen[0]["task"], self.adapter.task)

    def test_generic_review_accepts_adapter_public_task_schema(self):
        self.adapter.task["kind"] = "future_task"
        self.adapter.task["public_domain"] = "another scientific task"
        ctx = self.context()
        cid = ctx.generate()
        self.assertGreaterEqual(ctx.review(cid), 0)
        self.assertGreaterEqual(ctx.review(cid, evidence_checks=True), 0)

    def test_budget_counts_failed_attempt_and_keeps_reported_usage(self):
        def fail(prompt, payload):
            raise ModelError("truncated", {"usage": {"total_tokens": 12}})
        ctx = self.context(fail, Budget(max_calls=1))
        with self.assertRaises(ModelError):
            ctx.call("test", "test")
        with self.assertRaises(BudgetExceeded):
            ctx.call("test", "test")
        self.assertEqual(ctx.result()["tokens_reported"]["total_tokens"], 12)

    def test_review_missing_evidence_and_uncited_evidence(self):
        raw = FixtureChat().card(self.adapter.task, [])
        ctx = self.context()
        cid = ctx.add(self.adapter.validate(raw))
        ctx.review(cid)
        self.assertEqual(ctx.archive[cid]["review"]["scores"]["evidence_support"], 0)
        self.adapter.records = []
        self.adapter.evidence["records"] = []
        ctx = self.context()
        cid = ctx.add(self.adapter.validate(raw))
        ctx.review(cid)
        self.assertIsNone(ctx.archive[cid]["review"]["scores"]["evidence_support"])

    def test_pairwise_reflections_follow_shuffled_positions(self):
        fixture = FixtureChat()
        seen = []
        def chat(prompt, payload):
            seen.append(copy.deepcopy(payload))
            return fixture(prompt, payload)
        ctx = self.context(chat)
        a, b = ctx.generate(), ctx.generate()
        reviews = {a: "review-a", b: "review-b"}
        mapping = {ctx.archive[a]["idea"]["title"]: "review-a", ctx.archive[b]["idea"]["title"]: "review-b"}
        for _ in range(10):
            ctx.compare(a, b, reviews=reviews)
            self.assertEqual(seen[-1]["A_review"], mapping[seen[-1]["A"]["title"]])
            self.assertEqual(seen[-1]["B_review"], mapping[seen[-1]["B"]["title"]])

    def test_all_nine_controllers_on_synthetic_task(self):
        profile = read_profile(ROOT / "HypoEvolve/configs/smoke.json")
        for method in METHODS:
            with self.subTest(method=method):
                module, _, _ = load(method)
                ctx = self.context()
                details = module.run(ctx, profile["methods"][method])
                self.assertIn(ctx.selected, ctx.archive)
                self.assertEqual(self.adapter.export(ctx.archive[ctx.selected])["tcga"], "TEST")
                self.assertNotIn("LEAK_SENTINEL", json.dumps(ctx.result()))
                if method == "hypoevolve":
                    for generation in details["generations"][1:]:
                        self.assertEqual(len(generation["population"]), 3)
                        self.assertEqual(len(generation["offspring"]), 2)
                        self.assertEqual(len(generation["fitness"]), 5)
                elif method == "evodiverse":
                    self.assertTrue(details["swaps"])
                elif method == "tree_of_thoughts":
                    self.assertTrue(any(n.get("depth") == 2 for n in details["nodes"]))
                    self.assertTrue(any(n.get("duplicate_of") and n["value"] == 0 for n in details["nodes"]))
                elif method == "moose_chem":
                    self.assertTrue(any(c["operator"] == "moose_recombine" for c in ctx.archive.values()))
                    self.assertTrue(any(c["operator"] == "moose_inter_recombine" for c in ctx.archive.values()))

    def test_hypoevolve_empty_mutation_copies_parent_and_preserves_count(self):
        fixture = FixtureChat()
        def chat(prompt, payload):
            if "Role and response contract:\nAct as the hypothesis generation/evolution agent." in prompt and payload["parents"]:
                return {}, {}
            return fixture(prompt, payload)
        module, _, _ = load("hypoevolve")
        ctx = self.context(chat)
        details = module.run(ctx, {"population": 3, "offspring": 3, "generations": 1, "crossover_rate": 0})
        self.assertEqual(len(details["generations"][1]["offspring"]), 3)
        self.assertTrue(all(ctx.archive[i]["operator"] == "empty_mutation_copy" for i in details["generations"][1]["offspring"]))

    def test_ranking_rejects_missing_or_repeated_label(self):
        ctx = self.context()
        ids = [ctx.generate(), ctx.generate()]
        ctx.chat = lambda p, d: ({"ranking": ["C1", "C1"], "reason": "bad"}, {})
        with self.assertRaises(ValueError):
            ctx.rank(ids)

    def test_co_scientist_six_evolution_operators(self):
        module, _, _ = load("co_scientist")
        ctx = self.context()
        module.run(ctx, {"population": 3, "offspring": 6, "rounds": 1, "matches": 4, "reflection_passes": 1})
        self.assertTrue(set(module.OPERATORS).issubset({c["operator"] for c in ctx.archive.values()}))

    def test_bioverge_memory_variants_keep_role_memory_isolated(self):
        module, _, _ = load("bioverge")
        for memory in ("separate", "shared", "single"):
            events = []
            ctx = Context(self.adapter, FixtureChat(), emit=lambda k, v: events.append((k, copy.deepcopy(v))))
            module.run(ctx, {"rounds": 2, "inner_steps": 3, "memory": memory})
            requests = [v for k, v in events if k == "request"]
            first_reviewer = next(v for v in requests if "hypothesis evaluator" in v["prompt"])
            if memory == "separate":
                self.assertEqual(first_reviewer["payload"]["memory"], [])
            else:
                self.assertTrue(first_reviewer["payload"]["memory"])
            if memory == "single":
                self.assertTrue(all(v["role"] == "bioverge:single" for v in requests))


class FitnessTests(unittest.TestCase):
    def test_bt_ties_and_ordering(self):
        ids = ["a", "b", "c"]
        tied = bradley_terry(ids, [(a, b, 0.5) for a, b in itertools.combinations(ids, 2)])
        self.assertTrue(all(abs(v) < 1e-9 for v in tied.values()))
        ranked = bradley_terry(ids, [("a", "b", 1), ("a", "c", 1), ("b", "c", 1)])
        self.assertGreater(ranked["a"], ranked["b"])
        self.assertGreater(ranked["b"], ranked["c"])
        self.assertTrue(all(math.isfinite(v) for v in ranked.values()))
        reversed_fit = bradley_terry(ids, [("b", "a", 0), ("c", "a", 0), ("c", "b", 0)])
        for cid in ids:
            self.assertAlmostEqual(ranked[cid], reversed_fit[cid])

    def test_tournament_matches_exact_paper_probabilities(self):
        class Capture:
            def choices(self, outcomes, weights, k):
                self.outcomes, self.weights = outcomes, weights
                return outcomes[:1]
        ids = list("abcdef")
        rng = Capture()
        fitness = {i: 6 - k for k, i in enumerate(ids)}
        tournament(ids, fitness, rng)
        self.assertEqual(rng.outcomes.count("a") / len(rng.outcomes), 1 / 3)
        self.assertEqual(rng.outcomes.count("e") / len(rng.outcomes), 1 / 15)
        self.assertNotIn("f", rng.outcomes)
        tournament(ids, fitness, rng, "a")
        self.assertNotIn("a", rng.outcomes)


class FrozenRunTests(unittest.TestCase):
    def test_freezing_offline_missing_scores_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "run"
            result = execute("generate_rank", "C003", output, fixture=True)
            frozen = json.loads((output / "selection.json").read_text(encoding="utf-8"))
            self.assertEqual(result["submission"], frozen["answer"])
            scores = Path(tmp) / "scores.tsv"
            candidates = [json.loads(line) for line in (output / "candidates.jsonl").read_text(encoding="utf-8").splitlines()]
            rows = ["tcga\tdrug_id\tdepmap_selectivity\tot_direct\tot_indirect"]
            for i, candidate in enumerate(candidates):
                rows.append(f"BRCA\t{candidate['drug_id']}\t{i/10}\t\t0.2")
            scores.write_text("\n".join(rows) + "\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                evaluate(output, scores)
            graded = evaluate(output, scores, allow_fixture=True)
            self.assertIsNone(graded["metrics"]["ot_direct"]["selected"])
            self.assertEqual(graded["metrics"]["ot_direct"]["scorable_candidates"], 0)
            self.assertGreaterEqual(graded["metrics"]["depmap_selectivity"]["selection_loss"], 0)
            candidates[0]["drug_id"] = "tampered"
            (output / "candidates.jsonl").write_text("\n".join(map(json.dumps, candidates)))
            with self.assertRaisesRegex(ValueError, "frozen pool"):
                evaluate(output, scores, allow_fixture=True)

    def test_exhausted_run_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "run"
            result = execute("generate_rank", "C003", output, fixture=True, profile={"budget": {"max_calls": 1}})
            self.assertEqual(result["status"], "budget_exhausted")
            self.assertIsNone(result["selected"])
            self.assertEqual(len(result["calls"]), 1)
            self.assertTrue((output / "events.jsonl").exists())
            with self.assertRaises(FileExistsError):
                execute("direct", "C003", output, fixture=True)


class ClientTests(unittest.TestCase):
    def test_nonobject_response_raises_a_recordable_transport_error(self):
        with patch("shared.experiments.client.urlopen", lambda request, timeout: io.BytesIO(b"[]")):
            with self.assertRaisesRegex(ModelError, "response root") as captured:
                chat_client("test-model")("Return JSON", {})
        self.assertEqual(captured.exception.meta["requested_model"], "test-model")

    def test_transport_cap_and_truncated_output_usage(self):
        body = {"model": "returned-model", "usage": {"total_tokens": 123},
                "choices": [{"finish_reason": "length", "message": {"content": "{"}}]}
        requests = []
        def endpoint(request, timeout):
            requests.append(request)
            return io.BytesIO(json.dumps(body).encode())
        with patch("shared.experiments.client.urlopen", endpoint), patch.dict("os.environ", {"OPENAI_API_KEY": "test-only-secret"}):
            client = chat_client("test-model", 77, token_parameter="max_tokens")
            with self.assertRaises(ModelError) as captured:
                client("Return JSON.", {"task": "test"})
        request = json.loads(requests[0].data)
        self.assertEqual(request["max_tokens"], 77)
        self.assertNotIn("max_completion_tokens", request)
        self.assertEqual(captured.exception.meta["usage"]["total_tokens"], 123)
        self.assertEqual(captured.exception.meta["output_text"], "{")
        self.assertNotIn("test-only-secret", str(captured.exception.meta))


if __name__ == "__main__":
    unittest.main()
