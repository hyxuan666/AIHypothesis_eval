"""Reuse the existing dual-pool controller with an injected task codec and prompts."""
from dataclasses import asdict

from .search import Config, Search
from .scoring import score

DEFAULTS = asdict(Config())


def run(ctx, config=None):
    cfg = Config(**{**DEFAULTS, **(config or {}), "seed": ctx.seed})

    def client(role):
        def chat(prompt, payload):
            return ctx.call(role, prompt, payload), {}
        return chat

    def emit(kind, data):
        if kind == "card":
            ctx.archive[data["candidate_id"]] = data
        ctx.emit("evodiverse:" + kind, data)

    search = Search(cfg, ctx.adapter.task, ctx.adapter.evidence, client("evo:generator"),
                    client("evo:judge"), emit,
                    proposal_validator=lambda raw, task, records: ctx.adapter.validate(raw),
                    submission_fn=lambda task, idea: ctx.adapter.submission(idea),
                    generator_prompt=ctx.adapter.card_prompt("seed"),
                    scorer=lambda card, task, evidence, judge: score(card, task, evidence, judge, task_view=ctx.adapter.task))
    result = search.run()
    if result["selected"]:
        ctx.select(result["selected"], "highest quality in the complete EvoDiverse archive")
    return {k: result[k] for k in ("config", "final_pools", "swaps", "attempts", "shortlist", "xi_final")}
