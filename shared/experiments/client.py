"""Minimal OpenAI-compatible JSON chat transport, with explicit usage on failures."""
import json
import copy
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ModelError(RuntimeError):
    def __init__(self, message, meta=None):
        super().__init__(message)
        self.meta = meta or {}


def chat_client(model, max_tokens=2048, temperature=None, token_parameter="max_completion_tokens", json_mode=True,
                *, api="chat_completions", base_url=None, api_key_env="OPENAI_API_KEY", timeout_seconds=120,
                extra_body=None, headers_env=None):
    base = (base_url or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
    if not model:
        raise ValueError("A model / deployment name is required")
    if token_parameter not in ("max_completion_tokens", "max_tokens"):
        raise ValueError("Unsupported completion token parameter")
    if api not in ("chat_completions", "responses"):
        raise ValueError("Unsupported API transport")
    # Validate even for direct users of this transport, not only file routing.
    if extra_body:
        from .models import validate_extra
        validate_extra(extra_body)
    if headers_env is not None:
        from .models import validate_headers_env
        validate_headers_env(headers_env)

    def chat(prompt, payload):
        content = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        # Some Responses gateways check only input, not instructions, for JSON mode.
        # Record this fixed public prefix in metadata so the wire input is reproducible.
        input_prefix = "Return a JSON object according to the assigned response contract.\nInput data:\n" if api == "responses" and json_mode else ""
        if api == "responses":
            body = {"model": model, "instructions": prompt, "input": input_prefix + content, "max_output_tokens": max_tokens,
                    "store": False}
            if json_mode:
                body["text"] = {"format": {"type": "json_object"}}
            endpoint = "/responses"
        else:
            body = {"model": model, "messages": [{"role": "system", "content": prompt},
                {"role": "user", "content": content}], token_parameter: max_tokens}
            if json_mode:
                body["response_format"] = {"type": "json_object"}
            endpoint = "/chat/completions"
        if temperature is not None:
            body["temperature"] = temperature
        for key, value in (extra_body or {}).items():
            if key == "text" and isinstance(value, dict) and api == "responses":
                body["text"] = {**body.get("text", {}), **copy.deepcopy(value)}
            else:
                body[key] = copy.deepcopy(value)
        req = Request(base + endpoint, data=json.dumps(body, allow_nan=False).encode("utf-8"),
                      headers={"Content-Type": "application/json"})
        if api_key_env and (key := os.environ.get(api_key_env)):
            req.add_unredirected_header("Authorization", "Bearer " + key)
        for header, variable in (headers_env or {}).items():
            value = os.environ.get(variable)
            if not value:
                raise ModelError(f"Missing header environment variable {variable}")
            if "\r" in value or "\n" in value:
                raise ModelError(f"Header environment variable {variable} contains a newline")
            # Custom credentials must not be copied onto redirected requests.
            req.add_unredirected_header(header, value)
        start = time.monotonic()
        meta = {"requested_model": model, "api": api, "usage": None, "max_completion_tokens": max_tokens,
                "completion_token_parameter": "max_output_tokens" if api == "responses" else token_parameter}
        if input_prefix:
            meta["input_prefix"] = input_prefix
        try:
            with urlopen(req, timeout=timeout_seconds) as response:
                result = json.load(response)
        except HTTPError as exc:
            raise ModelError(f"Model endpoint returned HTTP {exc.code}", meta) from exc
        except (URLError, OSError, ValueError) as exc:
            raise ModelError(f"Model transport failed ({type(exc).__name__})", meta) from exc
        if not isinstance(result, dict):
            raise ModelError("Model response root must be a JSON object", meta)
        meta.update(returned_model=result.get("model"), usage=result.get("usage"),
                    elapsed_seconds=time.monotonic() - start, response_id=result.get("id"))
        try:
            if api == "responses":
                usage = result.get("usage")
                if isinstance(usage, dict):
                    meta["usage"] = {**usage, **{dest: usage[src] for src, dest in (
                        ("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens")) if src in usage}}
                meta["finish_reason"] = result.get("status")
                pieces = []
                for item in result.get("output", []):
                    if item.get("type") != "message":
                        continue  # Never collect a model's private reasoning items.
                    for part in item.get("content", []):
                        if part.get("type") == "refusal":
                            raise ValueError("Model refused the request")
                        if part.get("type") == "output_text":
                            pieces.append(part["text"])
                output_text = "".join(pieces)
                meta["output_text"] = output_text
                if result.get("status") != "completed":
                    meta["incomplete_details"] = result.get("incomplete_details")
                    raise ValueError(f"Incomplete model output ({result.get('status')})")
                raw = json.loads(output_text)
                if not isinstance(raw, dict):
                    raise ValueError("Model output is not a JSON object")
                # Successful parsed output is journaled separately by Context.
                meta.pop("output_text", None)
                return raw, meta
            choice = result["choices"][0]
            if not isinstance(choice, dict):
                raise ValueError("Model choice must be a JSON object")
            meta["finish_reason"] = choice.get("finish_reason")
            if meta["finish_reason"] != "stop":
                raise ValueError(f"Incomplete model output ({meta['finish_reason']})")
            raw = json.loads(choice["message"]["content"])
            if not isinstance(raw, dict):
                raise ValueError("Model output is not a JSON object")
        except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
            # Preserve malformed/truncated public answer text for diagnosis;
            # never record authorization headers or HTTP error response bodies.
            if isinstance(result.get("choices"), list) and result["choices"]:
                first = result["choices"][0]
                if isinstance(first, dict) and isinstance(first.get("message"), dict):
                    meta["output_text"] = first["message"].get("content")
            raise ModelError(str(exc), meta) from exc
        return raw, meta

    return chat
