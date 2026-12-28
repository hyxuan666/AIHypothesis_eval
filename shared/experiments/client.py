"""Minimal OpenAI-compatible JSON chat transport, with explicit usage on failures."""
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ModelError(RuntimeError):
    def __init__(self, message, meta=None):
        super().__init__(message)
        self.meta = meta or {}


def chat_client(model, max_tokens=2048, temperature=None, token_parameter="max_completion_tokens", json_mode=True):
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    if not model:
        raise ValueError("A model / deployment name is required")
    if token_parameter not in ("max_completion_tokens", "max_tokens"):
        raise ValueError("Unsupported completion token parameter")

    def chat(prompt, payload):
        body = {"model": model, "messages": [{"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}], token_parameter: max_tokens}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if temperature is not None:
            body["temperature"] = temperature
        req = Request(base + "/chat/completions", data=json.dumps(body).encode("utf-8"),
                      headers={"Content-Type": "application/json"})
        if key := os.environ.get("OPENAI_API_KEY"):
            req.add_unredirected_header("Authorization", "Bearer " + key)
        start = time.monotonic()
        meta = {"requested_model": model, "usage": None, "max_completion_tokens": max_tokens}
        try:
            with urlopen(req, timeout=120) as response:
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
            choice = result["choices"][0]
            if not isinstance(choice, dict):
                raise ValueError("Model choice must be a JSON object")
            meta["finish_reason"] = choice.get("finish_reason")
            if meta["finish_reason"] != "stop":
                raise ValueError(f"Incomplete model output ({meta['finish_reason']})")
            raw = json.loads(choice["message"]["content"])
            if not isinstance(raw, dict):
                raise ValueError("Model output is not a JSON object")
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            # Preserve malformed/truncated public answer text for diagnosis;
            # never record authorization headers or HTTP error response bodies.
            if isinstance(result.get("choices"), list) and result["choices"]:
                first = result["choices"][0]
                if isinstance(first, dict) and isinstance(first.get("message"), dict):
                    meta["output_text"] = first["message"].get("content")
            raise ModelError(str(exc), meta) from exc
        return raw, meta

    return chat
