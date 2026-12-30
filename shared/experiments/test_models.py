"""Request routing, credential isolation, API dialects and cutoff policy tests."""
import copy
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from .client import ModelError, chat_client
from .fixture import FixtureChat
from .models import METHOD_ROLES, ROOT, ModelRequests, RoleClient, load_env, role_name
from .run import execute, main


class RequestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "requests.json"
        self.data = {"schema_version": 1, "task": "hypoevolve", "comparison_mode": "shared_backbone",
            "defaults": {"model": "test-base", "base_url": "http://localhost:1234/v1", "api_key_env": "TEST_TASK_API_KEY",
                         "max_completion_tokens": 4096}, "methods": {}}
        self.knowledge = self.root / "evidence"
        self.knowledge.mkdir()
        packet = {"task_id": "C003", "tcga": "BRCA", "cutoff": "2026-12-25",
                  "queries": [{"query": "protocol test", "records": [
                      {"pmid": str(900000001 + i), "title": f"Synthetic protocol source {i}",
                       "abstract": "A synthetic observation for a protocol test."} for i in range(6)]}]}
        (self.knowledge / "C003.json").write_text(json.dumps(packet), encoding="utf-8")

    def requests(self, data=None):
        self.path.write_text(json.dumps(data or self.data), encoding="utf-8")
        return ModelRequests(self.path)

    def test_method_and_role_inheritance_and_shared_backbone_guard(self):
        data = copy.deepcopy(self.data)
        data["methods"] = {"hypoevolve": {"defaults": {"max_completion_tokens": 3000},
            "roles": {"comparison": {"model": "test-judge", "max_completion_tokens": 1000}}}}
        with self.assertRaisesRegex(ValueError, "shared_backbone"):
            self.requests(data)
        data["comparison_mode"] = "heterogeneous_system"
        specs = self.requests(data).for_method("hypoevolve")
        self.assertEqual(specs["generation"]["model"], "test-base")
        self.assertEqual(specs["generation"]["max_completion_tokens"], 3000)
        self.assertEqual(specs["comparison"]["model"], "test-judge")
        self.assertEqual(specs["comparison"]["max_completion_tokens"], 1000)

    def test_cutoff_policy_applies_to_every_internal_role(self):
        data = copy.deepcopy(self.data)
        data["task"] = "bioverge"
        data["cutoff_policy"] = {"require_known": True, "latest_allowed": "2023-12-31"}
        with self.assertRaisesRegex(ValueError, "training cutoff"):
            self.requests(data)
        data["defaults"]["known_training_cutoff"] = "2023-10-01"
        self.requests(data)
        data["comparison_mode"] = "heterogeneous_system"
        data["methods"] = {"generate_rank": {"roles": {"ranking": {"known_training_cutoff": "2024-01-01"}}}}
        with self.assertRaisesRegex(ValueError, "training cutoff"):
            self.requests(data)

    def test_unknown_method_role_secret_and_reserved_body_rejected(self):
        bads = [
            {"methods": {"unknown": {}}},
            {"methods": {"hypoevolve": {"roles": {"unknown": {}}}}},
            {"defaults": {**self.data["defaults"], "api_key": "not-a-real-key"}},
            {"defaults": {**self.data["defaults"], "extra_body": {"model": "hidden-override"}}},
            {"defaults": {**self.data["defaults"], "extra_body": {"metadata": {"authorization": "not-a-real-key"}}}},
            {"defaults": {**self.data["defaults"], "base_url": "https://user:password@example.test/v1"}},
        ]
        for override in bads:
            with self.subTest(override=next(iter(override))), self.assertRaises(ValueError):
                self.requests({**self.data, **override})

    def test_env_precedence_and_no_interpolation(self):
        env = self.root / ".env"
        env.write_text("# local values\nTEST_TASK_API_KEY='file-key'\nOTHER_NAME=${NO_EXPANSION}\nexport THIRD_NAME=value # note\n", encoding="utf-8")
        with patch.dict(os.environ, {"TEST_TASK_API_KEY": "existing-key"}, clear=True):
            load_env(env)
            self.assertEqual(os.environ["TEST_TASK_API_KEY"], "existing-key")
            self.assertEqual(os.environ["OTHER_NAME"], "${NO_EXPANSION}")
            self.assertEqual(os.environ["THIRD_NAME"], "value")

    def test_custom_header_credentials_are_required_but_never_metadata(self):
        data = copy.deepcopy(self.data)
        data["defaults"]["headers_env"] = {"x-openai-actor-authorization": "TEST_ACTOR_AUTH"}
        requests = self.requests(data)
        with patch.dict(os.environ, {"TEST_TASK_API_KEY": "test-only"}, clear=True):
            with self.assertRaisesRegex(ValueError, "TEST_ACTOR_AUTH"):
                RoleClient(requests, "direct")
        with patch.dict(os.environ, {"TEST_TASK_API_KEY": "test-only", "TEST_ACTOR_AUTH": "private-header-value"}):
            client = RoleClient(requests, "direct")
            metadata = json.dumps(client.public_metadata())
            self.assertNotIn("TEST_ACTOR_AUTH", metadata)
            self.assertIn('"authentication_configured": true', metadata)
            self.assertNotIn("private-header-value", metadata)

    def test_custom_header_config_rejects_values_and_reserved_names(self):
        for headers in ({"Authorization": "TEST_AUTH"}, {"Host": "TEST_HOST"},
                        {"X-Test\r\nInjected": "TEST_AUTH"}, {"X-Test": "Bearer secret"},
                        {"X-Test": "TEST_AUTH", "x-test": "TEST_OTHER"}):
            data = copy.deepcopy(self.data)
            data["defaults"]["headers_env"] = headers
            with self.subTest(headers=list(headers)), self.assertRaises(ValueError):
                self.requests(data)

    def test_missing_key_fails_before_run_directory_or_model_call(self):
        requests = self.requests()
        output = self.root / "output"
        with patch.dict(os.environ, {}, clear=True), patch("shared.experiments.client.urlopen") as endpoint:
            with self.assertRaisesRegex(ValueError, "TEST_TASK_API_KEY"):
                execute("direct", "C003", output, requests=requests)
            self.assertFalse(output.exists())
            endpoint.assert_not_called()

    def test_router_selects_the_role_and_records_only_key_name(self):
        data = copy.deepcopy(self.data)
        data["comparison_mode"] = "heterogeneous_system"
        data["methods"] = {"hypoevolve": {"roles": {"comparison": {"model": "judge-model"}}}}
        requests = self.requests(data)
        sent = []
        def factory(model, cap, temperature, parameter, json_mode, **options):
            def chat(prompt, payload):
                sent.append((model, cap, options))
                return {"ok": True}, {"requested_model": model}
            return chat
        with patch.dict(os.environ, {"TEST_TASK_API_KEY": "unit-test-secret"}), patch("shared.experiments.models.chat_client", factory):
            client = RoleClient(requests, "hypoevolve", token_ceiling=2000)
            _, meta = client.call_role("pairwise", "test", {})
            self.assertEqual(meta["requested_model"], "judge-model")
            self.assertEqual(sent[0][1], 2000)
            self.assertNotIn("unit-test-secret", json.dumps(client.public_metadata()))
        self.assertEqual(role_name("bioverge", "bioverge:single", {"phase": "evaluator"}), "evaluation")

    def test_routed_fixtures_and_request_metadata_for_all_nine_methods(self):
        requests = self.requests()
        profile = json.loads((ROOT / "HypoEvolve/configs/smoke.json").read_text())
        for method in METHOD_ROLES:
            with self.subTest(method=method):
                output = self.root / method
                result = execute(method, "C003", output, requests=requests, fixture=True, profile=profile,
                                 knowledge=self.knowledge)
                self.assertEqual(result["status"], "complete")
                self.assertEqual(result["comparison_mode"], "shared_backbone")
                self.assertTrue(all(c["model_role"] in METHOD_ROLES[method] for c in result["calls"]))
                self.assertTrue(all(c["request_settings"]["model"] == "test-base" for c in result["calls"]))
                self.assertTrue(all(c["requested_model"] == "protocol-fixture" for c in result["calls"]))
                inputs = json.loads((output / "inputs.json").read_text(encoding="utf-8"))
                self.assertEqual(inputs["model_routing"]["roles"][METHOD_ROLES[method][0]]["max_completion_tokens"], 4096)

    def test_preflight_performs_no_network_and_creates_no_output(self):
        self.requests()
        args = ["run", "--method", "hypoevolve", "--ids", "C003", "--closed-book", "--requests", str(self.path), "--check"]
        with patch.dict(os.environ, {"TEST_TASK_API_KEY": "unit-test-secret"}), patch("sys.argv", args), patch("shared.experiments.client.urlopen") as endpoint:
            main()
            endpoint.assert_not_called()
        self.assertFalse((self.root / "output").exists())

    def test_task_request_mismatch_rejected(self):
        self.requests()
        with self.assertRaisesRegex(ValueError, "different task"):
            ModelRequests(self.path, "moose_chem")

    def test_inputs_record_resolved_api_settings(self):
        data = copy.deepcopy(self.data)
        data["defaults"].update(api="responses", temperature=0.3, known_training_cutoff="2023-10-01")
        requests = self.requests(data)
        output = self.root / "response-settings"
        execute("direct", "C003", output, requests=requests, fixture=True)
        inputs = json.loads((output / "inputs.json").read_text(encoding="utf-8"))
        self.assertEqual(inputs["token_parameter"], "max_output_tokens")
        self.assertEqual(inputs["known_training_cutoff"], "2023-10-01")
        self.assertEqual(inputs["temperature"], 0.3)


class ResponsesTests(unittest.TestCase):
    def test_json_mode_hint_is_in_wire_input_and_recorded_separately(self):
        response = {"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": '{"ok": true}'}]}]}
        def endpoint(request, timeout):
            body = json.loads(request.data)
            self.assertIn("json", body["input"].lower())
            self.assertEqual(json.loads(body["input"].split("Input data:\n", 1)[1]), {"task": "test"})
            return io.BytesIO(json.dumps(response).encode())
        with patch("shared.experiments.client.urlopen", endpoint):
            raw, meta = chat_client("model", api="responses")("Return JSON", {"task": "test"})
        self.assertEqual(raw, {"ok": True})
        self.assertIn("JSON", meta["input_prefix"])

    def test_custom_header_is_sent_only_as_an_unredirected_header(self):
        sent = []
        response = {"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": '{"ok": true}'}]}]}
        def endpoint(request, timeout):
            sent.append(request)
            return io.BytesIO(json.dumps(response).encode())
        with patch.dict(os.environ, {"TEST_TASK_API_KEY": "private-api-value", "TEST_ACTOR_AUTH": "private-header-value"}), \
                patch("shared.experiments.client.urlopen", endpoint):
            client = chat_client("model", api="responses", api_key_env="TEST_TASK_API_KEY",
                                 headers_env={"x-openai-actor-authorization": "TEST_ACTOR_AUTH"})
            raw, meta = client("Return JSON", {})
        self.assertEqual(raw, {"ok": True})
        headers = {key.casefold(): value for key, value in sent[0].unredirected_hdrs.items()}
        self.assertEqual(headers["x-openai-actor-authorization"], "private-header-value")
        self.assertEqual(headers["authorization"], "Bearer private-api-value")
        self.assertNotIn("private-header-value", json.dumps(meta))
        self.assertNotIn("private-api-value", sent[0].data.decode())

    def test_responses_payload_usage_and_public_text_only(self):
        sent = []
        response = {"id": "r-test", "model": "returned-snapshot", "status": "completed",
            "usage": {"input_tokens": 10, "output_tokens": 4, "total_tokens": 14},
            "output": [{"type": "reasoning", "summary": [{"text": "IGNORE_PRIVATE_ITEM"}]},
                       {"type": "message", "content": [{"type": "output_text", "text": '{"ok": true}'}]}]}
        def endpoint(request, timeout):
            sent.append(request)
            return io.BytesIO(json.dumps(response).encode())
        with patch("shared.experiments.client.urlopen", endpoint):
            client = chat_client("requested-snapshot", 3000, api="responses", extra_body={"reasoning": {"effort": "medium"}, "text": {"verbosity": "low"}})
            raw, meta = client("Return a JSON object", {"task": "test"})
        self.assertEqual(raw, {"ok": True})
        self.assertEqual(meta["usage"]["prompt_tokens"], 10)
        self.assertEqual(meta["usage"]["completion_tokens"], 4)
        body = json.loads(sent[0].data)
        self.assertEqual(body["max_output_tokens"], 3000)
        self.assertEqual(body["text"]["format"]["type"], "json_object")
        self.assertEqual(body["text"]["verbosity"], "low")
        self.assertNotIn("IGNORE_PRIVATE_ITEM", json.dumps((raw, meta)))

    def test_incomplete_responses_preserve_usage(self):
        response = {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
                    "usage": {"input_tokens": 5, "output_tokens": 100, "total_tokens": 105}, "output": []}
        with patch("shared.experiments.client.urlopen", lambda request, timeout: io.BytesIO(json.dumps(response).encode())):
            with self.assertRaises(ModelError) as captured:
                chat_client("test", api="responses")("Return JSON", {})
        self.assertEqual(captured.exception.meta["usage"]["total_tokens"], 105)
        self.assertEqual(captured.exception.meta["incomplete_details"]["reason"], "max_output_tokens")


if __name__ == "__main__":
    unittest.main()
