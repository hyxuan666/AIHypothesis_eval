"""Independent candidate pool; preserve first and rank a blinded permutation."""
from shared.experiments.runtime import positive

DEFAULTS = {"candidates": 6}


def run(ctx, config=None):
    cfg = {**DEFAULTS, **(config or {})}
    positive(cfg, "candidates")
    ids = [ctx.generate(instruction="Propose one independent hypothesis.") for _ in range(cfg["candidates"])]
    ranking = ctx.rank(ids)
    ctx.select(ranking[0], "listwise ranking of the independent candidate pool")
    return {"config": cfg, "pool": ids, "direct_selected": ids[0], "ranking": ranking,
            "random_selection_distribution": {i: 1 / len(ids) for i in ids}}
