"""Run a general-LLM idea generator or review one saved idea."""
import argparse
import hashlib
import json
import os
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .tasks import DEFAULT_FILES, load_task, retrieve
from .workflow import generate, review


def chat_client(model, max_tokens):
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    headers = {"Content-Type": "application/json"}

    def chat(instruction, payload):
        messages = [{"role": "system", "content": instruction},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
        request = {"model": model, "messages": messages, "max_completion_tokens": max_tokens,
                   "response_format": {"type": "json_object"}}
        req = Request(base + "/chat/completions", data=json.dumps(request).encode(), headers=headers)
        if key := os.environ.get("OPENAI_API_KEY"):
            req.add_unredirected_header("Authorization", f"Bearer {key}")
        start = time.monotonic()
        try:
            with urlopen(req, timeout=120) as response:
                body = json.load(response)
        except HTTPError as error:
            raise ValueError(f"Model endpoint returned HTTP {error.code}. Check endpoint, model, access and quota.") from error
        result = body["choices"][0]
        if result.get("finish_reason") != "stop":
            raise ValueError(f"Incomplete model output ({result.get('finish_reason')})")
        raw = json.loads(result["message"]["content"])
        if not isinstance(raw, dict):
            raise ValueError("Expected the model to return a JSON object")
        call = {"requested_model": model, "returned_model": body.get("model"),
                "usage": body.get("usage"), "max_completion_tokens": max_tokens,
                "elapsed_seconds": round(time.monotonic() - start, 3)}
        return raw, call
    return chat


def save(result, output):
    serialized = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if output is None:
        print(serialized, end="")
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile("w", dir=output.parent, encoding="utf-8", delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(serialized)
        tmp.replace(output)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    writer = commands.add_parser("generate", help="Generate one candidate")
    critic = commands.add_parser("review", help="Review one candidate or an external structured idea")
    critic.add_argument("input", type=Path)
    for cmd in (writer, critic):
        cmd.add_argument("--task", choices=("bioverge", "hypoevolve", "open"), required=cmd == writer)
        cmd.add_argument("--id", required=cmd == writer, help="Public task ID")
        cmd.add_argument("--task-file", type=Path, help="Override task source; required for open questions")
        cmd.add_argument("--knowledge", type=Path, help="Local JSONL corpus or directory of frozen task packets; default empty")
        cmd.add_argument("--model", default=os.getenv("CYCLE_MODEL"))
        cmd.add_argument("--max-tokens", type=int, default=2048)
        cmd.add_argument("--output", type=Path, help="Destination JSON file; default is stdout")
    args = parser.parse_args()
    if not args.model or args.max_tokens < 1:
        parser.error("Provide --model or CYCLE_MODEL and a positive --max-tokens")
    if bool(args.task) != bool(args.id):
        parser.error("--task and --id must be given together")
    if not args.task and (args.task_file or args.knowledge):
        parser.error("A saved candidate uses its original evidence; use --task and --id for a bare idea")
    inputs = [args.task_file or DEFAULT_FILES.get(args.task), getattr(args, "input", None), args.knowledge]
    if args.knowledge and args.knowledge.is_dir():
        inputs.append(args.knowledge / f"{args.id}.json")
    if args.output and any(path and path.resolve() == args.output.resolve() for path in inputs):
        parser.error("Use an output file distinct from the task, knowledge and candidate inputs")
    chat = chat_client(args.model, args.max_tokens)
    try:
        task = load_task(args.task, args.id, args.task_file) if args.task else None
        if args.command == "generate":
            result = generate(task, chat, args.knowledge)
        else:
            data = args.input.read_bytes()
            content = data.decode("utf-8-sig")
            if task is not None and args.input.suffix.lower() == ".txt":
                candidate = content
            else:
                candidate = json.loads(content)
            if task is not None:
                candidate = {"task": task, "idea": candidate, "retrieval": retrieve(task, args.knowledge),
                             "candidate_id": hashlib.sha256(data).hexdigest()}
            result = review(candidate, chat)
        save(result, args.output)
    except (OSError, URLError, ValueError, KeyError, TypeError, IndexError) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
