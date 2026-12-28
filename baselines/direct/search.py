"""One independent proposal; no internal selection."""

DEFAULTS = {}


def run(ctx, config=None):
    cid = ctx.generate(instruction="Propose one independent hypothesis.")
    ctx.select(cid, "single independent proposal")
    return {"config": {}}
