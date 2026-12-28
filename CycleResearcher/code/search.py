"""General-LLM generator plus single-card reviewer; no training-stage simulation."""
from shared.experiments.runtime import positive

DEFAULTS = {"candidates": 6}


def run(ctx, config=None):
    cfg = {**DEFAULTS, **(config or {})}
    positive(cfg, "candidates")
    pool = []
    for _ in range(cfg["candidates"]):
        cid = ctx.generate(instruction="Act as an independent scientific hypothesis generator.")
        ctx.review(cid)
        pool.append(cid)
    ctx.select(max(pool, key=lambda i: ctx.archive[i]["quality"]), "highest single-card CycleResearcher-inspired review")
    return {"config": cfg, "pool": pool, "direct_selected": pool[0]}
