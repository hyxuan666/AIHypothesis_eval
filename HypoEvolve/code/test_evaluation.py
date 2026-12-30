"""Offline tests for scientific content integrity, blinding and complete-pool metrics."""
import copy
import csv
import json
import tempfile
import unittest
from pathlib import Path

from shared.experiments.costs import usage_summary
from shared.experiments.fixture import FixtureChat
from shared.experiments.models import REQUEST_DEFAULTS, public_request_spec
from shared.experiments.run import execute
from shared.experiments.runtime import Context
from shared.experiments import test_adapters
from .case_report import lineage
from .frozen import load_frozen, read_json, scientific_view
from .human_review import analyze_ratings, generate_review, paired_stats
from .llm_evaluate import (DIMENSIONS, MECHANISM, EvaluationStopped, FormatError,
                          evaluate_run, summarize, validate_judgment)
from .target_alignment import TargetMatcher
from .task import digest


def fixture_judgment(payload):
    return {"candidate_id": payload["evaluation_id"], "scores": {d: {"score": 2, "reason": "FIXTURE; no scientific result",
            "evidence_refs": [], "missing_links": []} for d in DIMENSIONS}, "uncertainty": "high", "overall_comment": "FIXTURE ONLY"}


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        test_adapters.AdapterTests.setUp(self)
        self.spec = {**REQUEST_DEFAULTS, "model": "protocol-fixture", "api_key_env": None, "base_url": "https://private.invalid/v1"}

    def make_run(self, method="generate_rank", log_level="full"):
        run = self.root / (method + log_level)
        execute(method, "T1", run, knowledge=self.knowledge, task_file=self.tasks, fixture=True,
                profile={"methods": {"generate_rank": {"candidates": 3}}, "budget": {}}, log_level=log_level)
        return run

    def test_primary_explicit_unspecified_and_mismatch_warning(self):
        raw = FixtureChat().card(self.adapter.task, self.adapter.records)
        idea = self.adapter.validate(raw)
        self.assertEqual(idea["primary_target"], "UNSPECIFIED")
        raw["PRIMARY_TARGET"] = "NOT_IN_TARGETS"
        self.assertEqual(self.adapter.validate(raw)["protocol_warnings"], ["primary_target_not_literal_member_of_targets"])
        raw.pop("PRIMARY_TARGET")
        with self.assertRaises(KeyError):
            self.adapter.validate(raw)

    def test_only_exact_public_cancer_name_is_normalized(self):
        raw = FixtureChat().card(self.adapter.task, self.adapter.records)
        raw["CANCER TYPE"] = self.adapter.task["cancer"]
        normalized, changes = self.adapter.normalize_response("generator:seed", raw)
        self.assertEqual(normalized["CANCER TYPE"], self.adapter.task["tcga"])
        self.assertEqual(raw["CANCER TYPE"], self.adapter.task["cancer"])
        self.assertEqual(changes[0]["rule"], "exact_public_cancer_name_to_tcga")
        raw["CANCER TYPE"] = "Different cancer"
        normalized, _ = self.adapter.normalize_response("generator:seed", raw)
        with self.assertRaises(ValueError):
            self.adapter.validate(normalized)

    def test_flat_internal_scores_are_repacked_without_rescoring(self):
        fixture, events = FixtureChat(), []
        def flat_client(prompt, payload):
            raw, meta = fixture(prompt, payload)
            if "scores" in raw:
                raw.update(raw.pop("scores"))
            return raw, meta
        ctx = Context(self.adapter, flat_client, emit=lambda k, v: events.append((k, copy.deepcopy(v))))
        cid = ctx.generate()
        self.assertEqual(ctx.review(cid, evidence_checks=True), .5)
        response = next(v["raw"] for k, v in events if k == "response" and "task_fit" in v["raw"])
        self.assertNotIn("scores", response)
        self.assertEqual(response["task_fit"], 2)
        adjustment = next(v for k, v in events if k == "protocol_adjustment")
        self.assertEqual(adjustment["changes"][0]["rule"], "nest_complete_flat_internal_scores")
        incomplete = {"task_fit": 2}
        result, changes = self.adapter.normalize_response("evo:judge", incomplete)
        self.assertEqual(result, incomplete)
        self.assertFalse(changes)

    def test_export_freezes_scientific_content_and_lineage(self):
        run = self.make_run()
        source = load_frozen(run, True)
        for c in source["candidates"]:
            self.assertTrue(set(("primary_target", "targets", "claimed_targets", "mechanism", "prediction", "rationale", "support", "parents", "operator", "submission")) <= set(c))
        self.assertFalse(source["provenance"]["legacy_hash_limitation"])
        path = run / "candidates.jsonl"
        pool = source["raw_candidates"]
        pool[0]["mechanism"] += " altered"
        path.write_text("\n".join(json.dumps(c) for c in pool), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "frozen pool"):
            load_frozen(run, True)

    def test_context_hash_and_incomplete_runs_rejected(self):
        run = self.make_run("direct")
        path = run / "inputs.json"
        i = read_json(path)
        i["evidence"]["records"][0]["title"] = "tampered"
        path.write_text(json.dumps(i), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "public task/evidence"):
            load_frozen(run, True)
        path = run / "result.json"
        r = read_json(path); r["status"] = "failed"
        path.write_text(json.dumps(r), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "completed"):
            load_frozen(run, True)

    def test_legacy_hydration_never_selects_target(self):
        run = self.make_run("direct")
        source = load_frozen(run, True)
        pool = [{k: c[k] for k in ("task_id", "candidate_id", "tcga", "drug_id", "claimed_targets", "support", "evidence_status", "submission")} for c in source["candidates"]]
        (run / "candidates.jsonl").write_text("\n".join(json.dumps(c) for c in pool), encoding="utf-8")
        f, r = source["frozen"], source["result"]
        f.update(answer=pool[0], pool_hash=digest(pool), answer_hash=digest(pool[0]))
        r["submission"] = pool[0]
        for name, value in (("selection.json", f), ("result.json", r)):
            (run / name).write_text(json.dumps(value), encoding="utf-8")
        old = load_frozen(run, True)
        self.assertTrue(old["provenance"]["legacy_hash_limitation"])
        self.assertEqual(old["candidates"][0]["primary_target"], "UNSPECIFIED")
        self.assertEqual(old["candidates"][0]["primary_target_status"], "legacy_missing_primary_target")

    def test_all_candidates_evaluated_and_blinded(self):
        run = self.make_run()
        seen = []
        def client(prompt, payload):
            seen.append(copy.deepcopy(payload))
            return fixture_judgment(payload), {"usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}, "returned_model": "protocol-fixture"}
        out = self.root / "judgments"
        summary = evaluate_run(run, out, self.spec, client=client, allow_fixture=True)
        self.assertEqual(len(seen), 3)
        self.assertTrue(summary["pool_complete"])
        self.assertEqual(summary["usage"]["total_tokens"], 90)
        self.assertEqual(summary["selected_mechanism_quality"], 2)
        for payload in seen:
            self.assertEqual(set(payload), {"task", "records", "evaluation_id", "candidate"})
            self.assertNotIn("method", payload["candidate"])
            self.assertNotIn("candidate_id", payload["candidate"])
            self.assertNotIn("LEAK_SENTINEL", json.dumps(payload))
            self.assertFalse(set(payload["candidate"]) & {"selected", "parents", "review", "depmap_selectivity", "ot_direct", "quality"})
        evaluate_run(run, out, self.spec, client=client, allow_fixture=True)
        self.assertEqual(len(seen), 3)  # Identical frozen sources resume without paid duplicates.

    def test_selected_scope_does_not_claim_full_pool_best(self):
        summary = evaluate_run(self.make_run(), self.root / "selected", self.spec,
            scope="selected", client=lambda p, x: (fixture_judgment(x), {}), allow_fixture=True)
        self.assertEqual(summary["evaluated_candidates"], 1)
        self.assertIsNone(summary["pool_best_mechanism_quality"])
        self.assertFalse(summary["pool_complete"])

    def test_validation_and_computed_mean_excludes_value(self):
        raw = fixture_judgment({"evaluation_id": "E1"})
        raw["scores"]["conditional_scientific_value"]["score"] = 5
        self.assertEqual(validate_judgment(raw, "E1", ["P1"])["mechanism_quality_mean"], 2)
        for value in (True, 2.5, "2", -1, 6):
            bad = copy.deepcopy(raw); bad["scores"][MECHANISM[0]]["score"] = value
            with self.assertRaises(FormatError):
                validate_judgment(bad, "E1", [])
        raw["scores"][MECHANISM[0]]["evidence_refs"] = ["OUTSIDE"]
        with self.assertRaisesRegex(ValueError, "out-of-packet"):
            validate_judgment(raw, "E1", [])
        raw = fixture_judgment({"evaluation_id": "E1"})
        raw["hidden_score"] = 5
        with self.assertRaises(FormatError):
            validate_judgment(raw, "E1", [])

    def test_unapproved_evidence_not_repaired_into_a_score(self):
        seen = []
        def client(prompt, payload):
            seen.append(payload)
            raw = fixture_judgment(payload)
            raw["scores"][MECHANISM[0]]["evidence_refs"] = ["INVENTED"]
            return raw, {}
        summary = evaluate_run(self.make_run("direct"), self.root / "badref", self.spec, client=client, allow_fixture=True)
        self.assertEqual(len(seen), 1)
        self.assertFalse(summary["pool_complete"])
        self.assertIsNone(summary["selected_mechanism_quality"])

    def test_one_format_repair_counted_and_failure_not_zero(self):
        n = []
        def client(prompt, payload):
            n.append(payload)
            answer = fixture_judgment(payload)
            if len(n) == 1:
                answer["scores"][MECHANISM[0]]["score"] = "2"
            return answer, {}
        summary = evaluate_run(self.make_run("direct"), self.root / "repair", self.spec, client=client, allow_fixture=True)
        self.assertEqual(summary["usage"]["api_calls"], 2)
        self.assertIn("format_repair", n[1])
        run = self.make_run()
        summary = evaluate_run(run, self.root / "invalid", self.spec, client=lambda p, x: ({}, {}), allow_fixture=True)
        self.assertEqual(summary["evaluated_candidates"], 0)
        self.assertIsNone(summary["selected_mechanism_quality"])
        self.assertIsNone(summary["pool_best_mechanism_quality"])

    def test_nested_score_structure_is_repaired_without_model_call(self):
        calls, originals = [], []
        def client(prompt, payload):
            raw = fixture_judgment(payload)
            originals.append(copy.deepcopy(raw))
            inner = {**raw["scores"][MECHANISM[0]], **{d: raw["scores"][d] for d in DIMENSIONS[1:]}}
            nested = {"candidate_id": raw["candidate_id"], "scores": {MECHANISM[0]: inner,
                       "uncertainty": raw["uncertainty"], "overall_comment": raw["overall_comment"]}}
            calls.append(payload)
            return nested, {}
        out = self.root / "nested"
        result = evaluate_run(self.make_run("direct"), out, self.spec, client=client, allow_fixture=True)
        judgment = json.loads((out / "llm_judgments.jsonl").read_text(encoding="utf-8"))["judgment"]
        self.assertEqual(judgment["scores"], originals[0]["scores"])
        self.assertEqual(len(calls), 1)
        self.assertTrue(result["pool_complete"])

    def test_model_format_repair_cannot_rewrite_scientific_reasons(self):
        calls = []
        def client(prompt, payload):
            calls.append(payload)
            raw = fixture_judgment(payload)
            if len(calls) == 1:
                raw["candidate_id"] = "WRONG_FORMAT_LABEL"
            else:
                raw["scores"][MECHANISM[0]]["reason"] = "CHANGED SCIENTIFIC ASSESSMENT"
            return raw, {}
        result = evaluate_run(self.make_run("direct"), self.root / "rescore", self.spec, client=client, allow_fixture=True)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result["evaluated_candidates"], 0)
        self.assertIsNone(result["pool_best_mechanism_quality"])

    def test_budget_and_fixture_guard(self):
        run = self.make_run("direct")
        with self.assertRaisesRegex(ValueError, "fixtures"):
            load_frozen(run)
        with self.assertRaises(EvaluationStopped):
            evaluate_run(run, self.root / "budget", self.spec, max_calls=0, client=lambda p, x: ({}, {}), allow_fixture=True)
        summary = read_json(self.root / "budget/llm_evaluation_summary.json")
        self.assertIsNone(summary["pool_best_mechanism_quality"])

    def test_target_matching_all_categories_and_no_fuzzy(self):
        cross = self.root / "targets.tsv"
        cross.write_text("drug_id\tgene\tensembl\tentrez\thgnc_id\tdepmap_column\tdrugcentral_human_interaction\tdrugcentral_moa\topen_targets_moa\n"
                         "D1\tA\tENSG1\t1\tHGNC:1\tA (1)\t1\t1\t1\nD1\tB\tENSG2\t2\tHGNC:2\t\t1\t1\t0\nD1\tC\tENSG3\t3\tHGNC:3\t\t1\t0\t0\n", encoding="utf-8")
        matcher = TargetMatcher(cross)
        self.assertEqual(matcher.match("HGNC:1", "D1")["category"], "open_targets_moa")
        self.assertEqual(matcher.match("B", "D1")["category"], "drugcentral_moa_only")
        self.assertEqual(matcher.match("C", "D1")["category"], "drugcentral_interaction_only")
        self.assertEqual(matcher.match("AA", "D1")["category"], "unmapped")
        self.assertEqual(matcher.match("MAPK pathway", "D1")["category"], "non_gene_or_pathway")
        c = {"candidate_id": "H1", "drug_id": "D1", "primary_target": "MULTI_TARGET", "primary_target_status": "multi_target", "targets": ["A", "B", "UNKNOWN"]}
        result = matcher.candidate(c)
        self.assertIsNone(result["primary_target_count"])
        self.assertEqual(result["declared_primary_list_entry_count"], 3)
        self.assertEqual(result["declared_list_matched_count"], 2)
        self.assertTrue(result["primary_set_ambiguous"])
        self.assertIsNone(result["primary_match_fraction"])
        c["primary_target"], c["primary_target_status"] = "UNSPECIFIED", "unspecified"
        self.assertEqual(matcher.candidate(c)["primary_alignments"], [])

    def test_blind_review_and_empty_human_analysis(self):
        source = load_frozen(self.make_run(), True)
        records = [{"cohort": "test", "task_id": "T1", "method": "generate_rank", "candidate": c,
                    "context": source["context"], "run_dir": source["root"], "judgment": None} for c in source["candidates"]]
        out = self.root / "human"
        count = generate_review(records, out)
        self.assertEqual(count, 3)
        with (out / "human_blind_review.tsv").open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f, delimiter="\t"))
        self.assertFalse(set(rows[0]) & {"method", "selected", "parents", "depmap_selectivity", "candidate_id"})
        self.assertTrue(all(row[d] == "" for row in rows for d in DIMENSIONS))
        result = analyze_ratings(out / "blind_key.json", [], out / "agreement.json")
        self.assertEqual(result["status"], "awaiting_human_scores")
        self.assertIsNone(result["dimensions"][MECHANISM[0]]["llm_vs_human_mean"]["spearman"])

    def test_lineage_actual_edges_only(self):
        result = {"archive": {"H1": {"parents": [], "operator": "seed"}, "H2": {"parents": ["H1"], "operator": "refine"}}, "selected": "H2"}
        graph = lineage(result)
        self.assertIn("n0 --> n1", graph)
        self.assertIn("style n1", graph)
        self.assertEqual(graph.count("-->"), 1)

    def test_usage_costs_and_constant_agreement(self):
        calls = [{"role": "generation", "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}, "returned_model": "M"},
                 {"role": "review", "usage": None, "status": "failed"}]
        result = usage_summary(calls)
        self.assertEqual(result["usd"], "unavailable")
        self.assertEqual(result["calls_without_reported_usage"], 1)
        self.assertEqual(result["failed_calls"], 1)
        priced = usage_summary(calls[:1], {"M": {"input_per_million": 1, "output_per_million": 2}})
        self.assertAlmostEqual(priced["usd"], .00014)
        public = public_request_spec(self.spec)
        self.assertNotIn("private.invalid", json.dumps(public))
        self.assertNotIn("api_key_env", public)
        self.assertIsNone(paired_stats([2, 2], [2, 2])["spearman"])
        self.assertEqual(paired_stats([0, 2, 5], [0, 2, 5])["quadratic_weighted_kappa"], 1)

    def test_two_experts_are_merged_without_rounding_their_mean(self):
        out = self.root / "experts"
        out.mkdir()
        key = {"key": {"B1": {"judgment": fixture_judgment({"evaluation_id": "E1"})}}}
        (out / "key.json").write_text(json.dumps(key), encoding="utf-8")
        paths = []
        for name, score in (("a", 1), ("b", 2)):
            p = out / (name + ".tsv")
            with p.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["blind_id", *DIMENSIONS], delimiter="\t")
                w.writeheader(); w.writerow({"blind_id": "B1", **{d: score for d in DIMENSIONS}})
            paths.append(p)
        analysis = analyze_ratings(out / "key.json", paths, out / "agreement.json")
        self.assertEqual(analysis["status"], "exploratory_analysis")
        row = analysis["dimensions"][MECHANISM[0]]["llm_vs_human_mean"]
        self.assertEqual(row["n"], 1)
        self.assertEqual(row["mae"], .5)

    def test_hgnc_ambiguous_alias_is_not_guessed(self):
        cross = self.root / "cross.tsv"
        cross.write_text("drug_id\tgene\tensembl\tentrez\thgnc_id\tdepmap_column\tdrugcentral_human_interaction\tdrugcentral_moa\topen_targets_moa\n", encoding="utf-8")
        hgnc = self.root / "hgnc.tsv"
        hgnc.write_text("symbol\tstatus\thgnc_id\tensembl_gene_id\tentrez_id\tname\talias_symbol\tprev_symbol\talias_name\tprev_name\n"
                        "A\tApproved\tHGNC:1\tENSG1\t1\tgene a\tSHARED\t\t\t\n"
                        "B\tApproved\tHGNC:2\tENSG2\t2\tgene b\tSHARED\t\t\t\n", encoding="utf-8")
        self.assertEqual(TargetMatcher(cross, hgnc).match("SHARED", "D1")["category"], "ambiguous")

    def test_summary_logging_keeps_candidates_but_omits_raw_requests(self):
        run = self.make_run("direct", "summary")
        events = [json.loads(line) for line in (run / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        request = next(e["data"] for e in events if e["event"] == "request")
        response = next(e["data"] for e in events if e["event"] == "response")
        self.assertNotIn("prompt", request)
        self.assertNotIn("payload", request)
        self.assertNotIn("raw", response)
        self.assertTrue(any(e["event"] == "candidate" for e in events))
        self.assertEqual(len(load_frozen(run, True)["candidates"]), 1)

    def test_summary_logging_also_omits_namespaced_evodiverse_responses(self):
        run = self.root / "evo_summary"
        execute("evodiverse", "T1", run, knowledge=self.knowledge, task_file=self.tasks,
                fixture=True, profile={"methods": {"evodiverse": {"slots": 4, "capacity": 2}}, "budget": {}}, log_level="summary")
        events = [json.loads(line) for line in (run / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        responses = [e for e in events if e["event"].endswith("response")]
        self.assertTrue(any(e["event"] == "evodiverse:response" for e in responses))
        self.assertTrue(all("raw" not in e["data"] for e in responses))
        self.assertTrue(any(e["event"] == "evodiverse:card" and "idea" in e["data"] for e in events))


if __name__ == "__main__":
    unittest.main()
