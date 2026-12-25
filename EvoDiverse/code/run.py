"""Search a single task using two temperature-controlled pools of hypothesis cards."""
import argparse
import json
import os
import time
from dataclasses import asdict
from pathlib import Path

from CycleResearcher.code.run import chat_client, save
from CycleResearcher.code.tasks import load_task, retrieve
from .search import Config, METHOD, Search


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--task", required=True, choices=("hypoevolve", "bioverge", "open"))
    cli.add_argument("--id", required=True)
    cli.add_argument("--task-file", type=Path)
    cli.add_argument("--knowledge", type=Path)
    cli.add_argument("--model", default=os.getenv("CYCLE_MODEL"), help="Generator model / deployment name")
    cli.add_argument("--judge-model", help="Defaults to generator model")
    cli.add_argument("--max-tokens", type=int, default=2048, help="Completion token cap per request")
    cli.add_argument("--output-dir", type=Path, required=True, help="A new local run directory")
    defaults = Config()
    cli.add_argument("--slots", type=int, default=defaults.slots)
    cli.add_argument("--capacity", type=int, default=defaults.capacity)
    cli.add_argument("--beta-cold", type=float, default=defaults.beta_cold)
    cli.add_argument("--beta-hot", type=float, default=defaults.beta_hot)
    cli.add_argument("--swap-every", type=int, default=defaults.swap_every)
    cli.add_argument("--swap-pairs", type=int, default=defaults.swap_pairs)
    cli.add_argument("--swap-window", type=int, default=defaults.swap_window)
    cli.add_argument("--target-rate", type=float, default=defaults.target_rate)
    cli.add_argument("--rate-tolerance", type=float, default=defaults.rate_tolerance)
    cli.add_argument("--restart-every", type=int, default=defaults.restart_every)
    cli.add_argument("--xi", type=float, default=defaults.xi)
    cli.add_argument("--fixed-xi", action="store_true")
    cli.add_argument("--mode", choices=("mh", "none", "always"), default=defaults.mode)
    cli.add_argument("--seed", type=int, default=defaults.seed)
    args = cli.parse_args()
    if not args.model or args.max_tokens < 1:
        cli.error("Provide --model or CYCLE_MODEL and a positive --max-tokens")
    judge_model = args.judge_model or args.model
    try:
        config = Config(slots=args.slots, capacity=args.capacity, beta_cold=args.beta_cold,
                        beta_hot=args.beta_hot, swap_every=args.swap_every, xi=args.xi,
                        mode=args.mode, adaptive=not args.fixed_xi, seed=args.seed, swap_pairs=args.swap_pairs,
                        swap_window=args.swap_window, target_rate=args.target_rate, rate_tolerance=args.rate_tolerance,
                        restart_every=args.restart_every)
        task = load_task(args.task, args.id, args.task_file)
        evidence = retrieve(task, args.knowledge)
        args.output_dir.mkdir(parents=True, exist_ok=False)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        cli.exit(1, f"Setup failed: {exc}\n")
    metadata = {"method": METHOD, "generator": args.model, "judge": judge_model, "max_tokens": args.max_tokens,
                "config": asdict(config), "task": task, "evidence": evidence}
    save(metadata, args.output_dir / "inputs.json")
    started = time.monotonic()
    with (args.output_dir / "events.jsonl").open("x", encoding="utf-8", buffering=1) as log:
        def emit(kind, data):
            log.write(json.dumps({"event": kind, "data": data}, ensure_ascii=False, allow_nan=False) + "\n")

        scheduler = Search(config, task, evidence, chat_client(args.model, args.max_tokens),
                           chat_client(judge_model, args.max_tokens), emit)
        try:
            result = scheduler.run()
        except (ValueError, OSError, KeyboardInterrupt) as exc:
            emit("aborted", {"error": str(exc), "attempted_requests": len(scheduler.calls)})
            cli.exit(1, f"Run interrupted; journal retained in {args.output_dir}: {exc}\n")
    result["elapsed_seconds"] = time.monotonic() - started
    result["models"] = {"generator": args.model, "judge": judge_model}
    result["max_tokens_per_call"] = args.max_tokens
    usages = [c["usage"] for c in result["calls"] if isinstance(c["usage"], dict)]
    result["tokens_reported"] = {key: sum(u[key] for u in usages if isinstance(u.get(key), int))
                                 for key in ("prompt_tokens", "completion_tokens", "total_tokens")}
    result["calls_without_total_tokens"] = sum(not isinstance((c["usage"] or {}).get("total_tokens"), int)
                                               for c in result["calls"])
    dest = args.output_dir / "result.json"
    save(result, dest)
    print(f"{result['status']}, {len(result['archive'])} scored cards, selected {result['selected']} -> {dest}")
    if result["selected"] is None:
        cli.exit(1)


if __name__ == "__main__":
    main()
