"""Task-scoped request configuration with explicit method/role routing."""
import copy
import json
import math
import os
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .client import chat_client

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REQUESTS = ROOT / "HypoEvolve/model_requests.json"
METHOD_ROLES = {
    "direct": ("generation",),
    "generate_rank": ("generation", "ranking"),
    "tree_of_thoughts": ("planning", "evaluation", "generation", "review"),
    "bioverge": ("generation", "evaluation"),
    "moose_chem": ("screening", "generation", "feedback", "evaluation"),
    "hypoevolve": ("generation", "comparison", "evolution"),
    "co_scientist": ("generation", "reflection", "proximity", "ranking", "evolution", "meta_review"),
    "cycleresearcher": ("generation", "review"),
    "evodiverse": ("generation", "review"),
}
REQUEST_DEFAULTS = {"api": "chat_completions", "base_url": "https://api.openai.com/v1",
    "api_key_env": "OPENAI_API_KEY", "model": "", "known_training_cutoff": None,
    "training_cutoff_source": None, "temperature": None, "max_completion_tokens": 8192,
    "token_parameter": "max_completion_tokens", "json_mode": True, "timeout_seconds": 180,
    "extra_body": {}, "headers_env": {}}
PROTECTED_BODY = {"model", "messages", "input", "instructions", "stream", "tools", "tool_choice",
                  "max_tokens", "max_completion_tokens", "max_output_tokens", "response_format", "temperature",
                  "background", "api_key", "authorization", "headers"}


def load_env(path=None):
    """Read a local .env without executing or interpolating its contents.

    Existing nonempty process variables win. Values and line contents are never
    included in diagnostics. Quoted single-line values and optional export work.
    """
    path = Path(path or ROOT / ".env")
    if not path.exists():
        return
    for index, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, separator, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ValueError(f"Invalid .env syntax at line {index}; use NAME=value")
        if value.startswith(("'", '"')):
            if len(value) < 2 or value[-1] != value[0]:
                raise ValueError(f"Unclosed .env quote at line {index}")
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        if not os.environ.get(key) and value:
            os.environ[key] = value


def role_name(method, event_role, payload=None):
    if event_role.startswith("generator:"):
        operator = event_role.split(":", 1)[1]
        return "evolution" if method in ("hypoevolve", "co_scientist") and operator != "seed" else "generation"
    aliases = {"reviewer": "review", "ranker": "ranking", "pairwise": "comparison",
        "tree:expand": "planning", "tree:value": "evaluation", "bioverge:generator": "generation",
        "bioverge:evaluator": "evaluation", "moose:screen": "screening", "moose:feedback": "feedback",
        "moose:evaluate": "evaluation", "co:reflection": "reflection", "co:proximity": "proximity",
        "co:ranking": "ranking", "co:meta_review": "meta_review", "evo:generator": "generation", "evo:judge": "review"}
    if event_role == "bioverge:single":
        phase = (payload or {}).get("phase")
        if phase not in ("generator", "evaluator"):
            raise ValueError("Single-agent request must identify its generation/evaluation phase")
        return "generation" if phase == "generator" else "evaluation"
    if event_role not in aliases:
        raise ValueError(f"Unregistered model request role: {event_role}")
    return aliases[event_role]


def validate_extra(extra):
    if not isinstance(extra, dict) or set(extra) & PROTECTED_BODY:
        raise ValueError("extra_body must be an object and cannot override model, prompt, tools, token limits or credentials")
    if isinstance(extra.get("text"), dict) and "format" in extra["text"]:
        raise ValueError("Set json_mode instead of extra_body.text.format")
    def inspect(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key.casefold() in ("api_key", "authorization", "headers"):
                    raise ValueError("Keep credentials in environment variables, not extra_body")
                inspect(item)
        elif isinstance(value, list):
            for item in value:
                inspect(item)
    inspect(extra)
    json.dumps(extra, allow_nan=False)


def validate_headers_env(headers):
    """Only header names and environment variable names belong in public config."""
    if not isinstance(headers, dict):
        raise ValueError("headers_env must map header names to environment variable names")
    seen = set()
    for header, variable in headers.items():
        if (not isinstance(header, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", header)
                or header.casefold() in {"authorization", "host", "content-type", "content-length",
                                         "connection", "transfer-encoding"}
                or header.casefold() in seen):
            raise ValueError("Invalid, duplicate or reserved header in headers_env; use api_key_env for Authorization")
        if not isinstance(variable, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", variable):
            raise ValueError("headers_env values must be environment variable NAMES, never header values")
        seen.add(header.casefold())


class ModelRequests:
    def __init__(self, path, expected_task=None):
        self.path = Path(path)
        self.data = json.loads(self.path.read_text(encoding="utf-8-sig"))
        allowed = {"schema_version", "task", "comparison_mode", "defaults", "methods", "cutoff_policy", "_comment"}
        if (not isinstance(self.data, dict) or set(self.data) - allowed or
                type(self.data.get("schema_version")) is not int or self.data["schema_version"] != 1):
            raise ValueError("Invalid model request file or unsupported schema_version")
        self.task = self.data.get("task")
        if self.task not in ("hypoevolve", "bioverge", "moose_chem") or expected_task and self.task != expected_task:
            raise ValueError("Model request file belongs to a different task")
        self.mode = self.data.get("comparison_mode", "shared_backbone")
        if self.mode not in ("shared_backbone", "heterogeneous_system"):
            raise ValueError("comparison_mode must be shared_backbone or heterogeneous_system")
        self.defaults = self._patch(self.data.get("defaults", {}))
        self.methods = self.data.get("methods", {})
        if not isinstance(self.methods, dict) or set(self.methods) - set(METHOD_ROLES):
            raise ValueError("Unknown method in model request file")
        policy = self.data.get("cutoff_policy", {})
        if not isinstance(policy, dict) or set(policy) - {"require_known", "latest_allowed"}:
            raise ValueError("Unknown cutoff_policy field")
        self.require_cutoff = policy.get("require_known", False)
        if type(self.require_cutoff) is not bool:
            raise ValueError("cutoff_policy.require_known must be boolean")
        latest = policy.get("latest_allowed")
        if latest is not None and (not isinstance(latest, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", latest)):
            raise ValueError("cutoff_policy.latest_allowed must be YYYY-MM-DD or null")
        self.latest_cutoff = date.fromisoformat(latest) if latest else None
        self.resolved = {}
        for method, roles in METHOD_ROLES.items():
            method_config = self.methods.get(method, {})
            if not isinstance(method_config, dict) or set(method_config) - {"defaults", "roles"}:
                raise ValueError(f"Unknown request fields for {method}")
            role_config = method_config.get("roles", {})
            if not isinstance(role_config, dict) or set(role_config) - set(roles):
                raise ValueError(f"Unknown role for {method}; allowed: {', '.join(roles)}")
            method_defaults = self._patch(method_config.get("defaults", {}))
            for role in roles:
                spec = {**copy.deepcopy(REQUEST_DEFAULTS), **copy.deepcopy(self.defaults), **copy.deepcopy(method_defaults),
                        **copy.deepcopy(self._patch(role_config.get(role, {})))}
                self._validate(spec, method, role)
                self.resolved[method, role] = spec
        if self.mode == "shared_backbone":
            signatures = {json.dumps({k: v for k, v in spec.items() if k not in ("api_key_env", "training_cutoff_source")},
                                     sort_keys=True, allow_nan=False) for spec in self.resolved.values()}
            if len(signatures) != 1:
                raise ValueError("shared_backbone requires identical request settings for all methods and roles; "
                                 "use heterogeneous_system to label a deliberate model/request change")

    @staticmethod
    def _patch(value):
        if not isinstance(value, dict) or set(value) - set(REQUEST_DEFAULTS):
            raise ValueError("Unknown model request field; fill model/base_url/api_key_env and supported request options")
        return value

    def _validate(self, spec, method, role):
        validate_request_spec(spec, method + "." + role, self.path.name, self.require_cutoff, self.latest_cutoff)

    def for_method(self, method):
        return {role: copy.deepcopy(self.resolved[method, role]) for role in METHOD_ROLES[method]}


class RoleClient:
    def __init__(self, requests, method, token_ceiling=None, require_credentials=True, client_override=None):
        self.requests, self.method = requests, method
        self.specs = requests.for_method(method)
        self.clients = {}
        for role, spec in self.specs.items():
            if token_ceiling is not None:
                spec["max_completion_tokens"] = min(spec["max_completion_tokens"], token_ceiling)
            key_env = spec["api_key_env"]
            if require_credentials and key_env and not os.environ.get(key_env):
                raise ValueError(f"Missing {key_env}; fill the local .env or set this environment variable")
            if require_credentials:
                for variable in spec["headers_env"].values():
                    if not os.environ.get(variable):
                        raise ValueError(f"Missing {variable}; fill the local .env or set this environment variable")
            options = {k: spec[k] for k in ("api", "base_url", "api_key_env", "timeout_seconds", "extra_body", "headers_env")}
            self.clients[role] = client_override or chat_client(spec["model"], spec["max_completion_tokens"], spec["temperature"],
                                                               spec["token_parameter"], spec["json_mode"], **options)

    def describe_role(self, event_role, payload=None):
        role = role_name(self.method, event_role, payload)
        if role not in self.specs:
            raise ValueError(f"Role {role} is not configured for {self.method}")
        return {"model_role": role, "request_settings": public_request_spec(self.specs[role])}

    def call_role(self, event_role, prompt, payload):
        role = role_name(self.method, event_role, payload)
        raw, meta = self.clients[role](prompt, payload)
        return raw, {**meta, "model_role": role, "known_training_cutoff": self.specs[role]["known_training_cutoff"]}

    def public_metadata(self):
        return {"comparison_mode": self.requests.mode, "task": self.requests.task,
                "roles": {role: public_request_spec(spec) for role, spec in self.specs.items()}}


def validate_request_spec(spec, label="standalone", config_name="request config", require_cutoff=False, latest_cutoff=None):
    if not isinstance(spec["model"], str) or not spec["model"].strip():
        raise ValueError(f"Fill defaults.model in {config_name} ({label})")
    if spec["api"] not in ("chat_completions", "responses"):
        raise ValueError("api must be chat_completions or responses")
    if not isinstance(spec["base_url"], str):
        raise ValueError("base_url must be an HTTP(S) API root")
    url = urlsplit(spec["base_url"])
    if url.scheme not in ("http", "https") or not url.netloc or url.username or url.password or url.query or url.fragment:
        raise ValueError("base_url must be an HTTP(S) root without credentials, query or fragment")
    key_env = spec["api_key_env"]
    if key_env is not None and (not isinstance(key_env, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key_env)):
        raise ValueError("api_key_env must be an environment variable NAME, or null for an unauthenticated local server")
    cap = spec["max_completion_tokens"]
    if type(cap) is not int or cap < 1:
        raise ValueError("max_completion_tokens must be a positive integer")
    timeout = spec["timeout_seconds"]
    if isinstance(timeout, bool) or not isinstance(timeout, (float, int)) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout_seconds must be finite and positive")
    temperature = spec["temperature"]
    if temperature is not None and (isinstance(temperature, bool) or not isinstance(temperature, (float, int)) or
                                    not math.isfinite(temperature) or not 0 <= temperature <= 2):
        raise ValueError("temperature must be null or a finite number in [0,2]")
    if type(spec["json_mode"]) is not bool or spec["token_parameter"] not in ("max_completion_tokens", "max_tokens"):
        raise ValueError("Invalid json_mode or token_parameter")
    cutoff = spec["known_training_cutoff"]
    if cutoff is not None and (not isinstance(cutoff, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cutoff)):
        raise ValueError("known_training_cutoff must be YYYY-MM-DD or null")
    parsed = date.fromisoformat(cutoff) if cutoff is not None else None
    if (require_cutoff and parsed is None) or (latest_cutoff and (parsed is None or parsed > latest_cutoff)):
        raise ValueError(f"{label} does not satisfy the task's declared model training cutoff policy")
    if spec["training_cutoff_source"] is not None and not isinstance(spec["training_cutoff_source"], str):
        raise ValueError("training_cutoff_source must be a URL/note string or null")
    validate_extra(spec["extra_body"])
    validate_headers_env(spec["headers_env"])


def public_request_spec(spec):
    """Log reproducible settings without the relay address or authentication wiring."""
    import hashlib
    result = copy.deepcopy(spec)
    result["endpoint_sha256"] = hashlib.sha256(result.pop("base_url").encode()).hexdigest()
    result["authentication_configured"] = bool(result.pop("api_key_env", None) or result.pop("headers_env", {}))
    result.pop("headers_env", None)
    return result
