"""Protocol, scientific-comparison and answer-isolation regression tests."""
import copy
import hashlib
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
from HypoEvolve.code.prompts import GUIDANCE_VERSION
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

    def test_shared_prompt_has_task_guidance_without_another_roles_commands(self):
        prompt = self.adapter.common_prompt()
        for content in ("lineage-defining oncogene", "mutated or amplified driver",
                        "generic cytotoxicity", "Target evidence", "Testability",
                        "Open Targets", "DepMap", "No precomputed"):
            self.assertIn(content, prompt)
        for command in ("You are an expert tasked", "Compare two drug repurposing hypotheses",
                        "Required Output Format:", "WINNER=", "You are synthesizing",
                        "Return a JSON object with TITLE"):
            self.assertNotIn(command, prompt)
        self.assertIn("3-drug vocabulary", prompt)
        self.assertNotIn("SIMVASTATIN", prompt)

    def test_out_of_role_inputs_are_rejected_before_a_model_call(self):
        ctx = self.context()
        cases = (("reviewer", {"idea": {}, "parents": []}),
                 ("evo:judge", {"idea": {}, "operator": "refine"}),
                 ("ranker", {"candidates": [], "generation_order": []}),
                 ("co:proximity", {"candidates": [], "ratings": {}}),
                 ("tree:value", {"partial_proposal": "draft", "memory": []}),
                 ("pairwise", {"A": {}, "B": {}, "A_review": "not a native pairwise input"}))
        for role, data in cases:
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, "role boundary"):
                ctx.call(role, "test", data)
        self.assertEqual(ctx.calls, [])
        self.assertEqual(ctx.chat.count, 0)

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
        adjacent = HypoEvolveTask("T1", self.knowledge, self.tasks)
        self.assertEqual(adjacent.drug_ids, self.adapter.drug_ids)
        self.assertEqual(adjacent.public_source_hashes["vocabulary_sha256"], hashlib.sha256(self.vocab.read_bytes()).hexdigest())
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
            ctx.compare(a, b, role="co:ranking", reviews=reviews)
            self.assertEqual(seen[-1]["A_review"], mapping[seen[-1]["A"]["title"]])
            self.assertEqual(seen[-1]["B_review"], mapping[seen[-1]["B"]["title"]])

    def test_text_list_normalization_preserves_raw_response_and_role(self):
        events = []
        raw = FixtureChat().card(self.adapter.task, self.adapter.records)
        raw["MECHANISM"] = ["First unverified causal step.", "Second step with uncertainty."]
        ctx = Context(self.adapter, lambda *_: (copy.deepcopy(raw), {}),
                      emit=lambda k, v: events.append((k, copy.deepcopy(v))))
        cid = ctx.generate()
        self.assertEqual(ctx.archive[cid]["idea"]["mechanism"], "\n".join(raw["MECHANISM"]))
        response = next(v for k, v in events if k == "response")
        self.assertEqual(response["raw"]["MECHANISM"], raw["MECHANISM"])
        self.assertTrue(any(k == "protocol_adjustment" for k, _ in events))
        bad = {**raw, "MECHANISM": ["Step", {"invented": "mapping"}]}
        with self.assertRaises(ValueError):
            self.context(lambda *_: (bad, {})).generate()
        unchanged, changes = self.adapter.normalize_response("reviewer", raw)
        self.assertEqual(unchanged, raw)
        self.assertEqual(changes, [])

    def test_uncited_evidence_score_is_derived_and_original_is_preserved(self):
        fixture = FixtureChat()
        def chat(prompt, payload):
            raw, meta = fixture(prompt, payload)
            raw["scores"]["evidence_support"] = None
            return raw, meta
        ctx = self.context(chat)
        cid = ctx.add(self.adapter.validate(fixture.card(self.adapter.task, [])))
        for evidence_checks in (False, True):
            ctx.review(cid, evidence_checks=evidence_checks)
            report = ctx.archive[cid]["review"]
            self.assertEqual(report["scores"]["evidence_support"], 0)
            self.assertIsNone(report["raw_scores"]["evidence_support"])
            self.assertEqual(report["protocol_adjustments"][0]["rule"], "uncited_idea")

    def test_moose_contract_repair_is_bounded_counted_and_keeps_same_input(self):
        module, _, _ = load("moose_chem")
        fixture, seen = FixtureChat(), []
        def chat(prompt, payload):
            seen.append((prompt, copy.deepcopy(payload)))
            if len(seen) == 1:
                return {"selected_ids": ["not-in-window"], "reason": "Initial invalid selection"}, {}
            return fixture(prompt, payload)
        events = []
        ctx = Context(self.adapter, chat, emit=lambda k, v: events.append((k, copy.deepcopy(v))))
        cfg = {"inspirations": 3, "screen_window": 5, "screen_keep": 2}
        chosen = module.screen(ctx, self.adapter.records, None, cfg)
        self.assertEqual(len(chosen), 3)
        self.assertEqual(len(ctx.calls), 2)
        self.assertEqual(seen[0][1], seen[1][1])
        self.assertIn("Previous response:", seen[1][0])
        self.assertTrue(any(k == "protocol_violation" for k, _ in events))
        broken = self.context(lambda *_: ({"selected_ids": [], "reason": "Invalid"}, {}))
        with self.assertRaisesRegex(ValueError, "exactly"):
            module.screen(broken, self.adapter.records, None, cfg)
        self.assertEqual(len(broken.calls), 2)
        limited = self.context(lambda *_: ({"selected_ids": [], "reason": "Invalid"}, {}), Budget(max_calls=1))
        with self.assertRaises(BudgetExceeded):
            module.screen(limited, self.adapter.records, None, cfg)
        self.assertEqual(len(limited.calls), 1)

    def test_all_nine_controllers_on_synthetic_task(self):
        profile = read_profile(ROOT / "HypoEvolve/configs/smoke.json")
        for method in METHODS:
            with self.subTest(method=method):
                module, _, _ = load(method)
                events = []
                ctx = Context(self.adapter, FixtureChat(), emit=lambda k, v: events.append((k, copy.deepcopy(v))))
                details = module.run(ctx, profile["methods"][method])
                self.assertIn(ctx.selected, ctx.archive)
                self.assertEqual(self.adapter.export(ctx.archive[ctx.selected])["tcga"], "TEST")
                self.assertNotIn("LEAK_SENTINEL", json.dumps(ctx.result()))
                for request in (v for k, v in events if k == "request"):
                    self.assertTrue(request["prompt"].startswith(self.adapter.common_prompt()))
                    self.assertIn("Task guidance for this role:\n", request["prompt"])
                    self.assertEqual(request["payload"]["task"], self.adapter.task)
                    self.assertEqual(request["payload"]["records"], self.adapter.records)
                    if request["role"] in ("reviewer", "evo:judge"):
                        self.assertEqual(set(request["payload"]), {"task", "records", "idea"})
                        self.assertNotIn("Return a JSON object with TITLE", request["prompt"])
                        self.assertNotIn("You are synthesizing a unified hypothesis", request["prompt"])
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

    def test_evo_operation_guidance_reaches_generators_but_not_judges(self):
        events = []
        ctx = Context(self.adapter, FixtureChat(), emit=lambda k, v: events.append((k, copy.deepcopy(v))))
        module, _, _ = load("evodiverse")
        module.run(ctx, {"slots": 16, "capacity": 2})
        generators = [v for k, v in events if k == "request" and v["role"] == "evo:generator"]
        self.assertEqual({v["payload"]["operator"] for v in generators}, {"seed", "refine", "recombine", "restart"})
        for request in generators:
            operator = request["payload"]["operator"]
            guidance = request["prompt"].split("Task guidance for this role:\n")[1].split("Role and response contract:\n")[0]
            if operator == "refine":
                self.assertIn("cancer specificity, target evidence or falsifiability", guidance)
            elif operator == "recombine":
                self.assertIn("not a request for combination drug therapy", guidance)
            elif operator == "restart":
                self.assertIn("independent explanation", guidance)
            else:
                self.assertNotIn("Integrate compatible mechanisms", guidance)
        for request in (v for k, v in events if k == "request" and v["role"] == "evo:judge"):
            self.assertEqual(set(request["payload"]), {"task", "records", "idea"})

    def test_drug_substitution_and_partial_planning_get_only_their_own_contract(self):
        events = []
        ctx = Context(self.adapter, FixtureChat(), emit=lambda k, v: events.append((k, copy.deepcopy(v))))
        first = ctx.generate()
        ctx.generate("drug_substitution", [first])
        ctx.call("tree:expand", "Act as a scientific proposal planner. Return JSON {proposal: text}.",
                 {"partial_proposal": "", "stage": 1, "stages": 3, "branch": 0})
        requests = [v for k, v in events if k == "request"]
        self.assertNotIn("Change the proposed compound", requests[0]["prompt"])
        self.assertIn("Change the proposed compound to another name", requests[1]["prompt"])
        self.assertEqual(len(requests[1]["payload"]["parents"]), 1)
        self.assertIn("only the requested partial-proposal stage", requests[2]["prompt"])
        self.assertNotIn("Return a JSON object with TITLE", requests[2]["prompt"])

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
        events = []
        ctx = Context(self.adapter, FixtureChat(), emit=lambda k, v: events.append((k, copy.deepcopy(v))))
        module.run(ctx, {"population": 3, "offspring": 6, "rounds": 1, "matches": 4, "reflection_passes": 1})
        self.assertTrue(set(module.OPERATORS).issubset({c["operator"] for c in ctx.archive.values()}))
        instructions = {v["role"].split(":", 1)[1]: v["prompt"].split("Task guidance for this role:\n")[1]
                        for k, v in events if k == "request" and v["role"].startswith("generator:")}
        self.assertEqual(len({instructions[op] for op in module.OPERATORS}), 6)
        self.assertIn("target observations are supported in the named cancer", instructions["grounding"])
        self.assertIn("ONE allowed drug", instructions["combination"])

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
            inputs = json.loads((output / "inputs.json").read_text(encoding="utf-8"))
            self.assertEqual(inputs["prompt_policy"]["version"], GUIDANCE_VERSION)
            events = [json.loads(line) for line in (output / "events.jsonl").read_text(encoding="utf-8").splitlines()]
            for request in (v["data"] for v in events if v["event"] == "request"):
                self.assertEqual(request["prompt_hash"], hashlib.sha256(request["prompt"].encode("utf-8")).hexdigest())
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
