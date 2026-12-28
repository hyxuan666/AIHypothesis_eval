"""Task-independent BFS over partial scientific proposals, then complete cards.

The sample -> value -> greedy beam schedule follows the official ToT BFS.
The original mathematical/string tasks cannot express scientific hypothesis cards;
this implementation adapts the task callbacks and retains explicit partial states.
"""
from shared.experiments.runtime import nonempty, number, positive

DEFAULTS = {"branching": 3, "beam": 3, "depth": 3}


def run(ctx, config=None):
    cfg = {**DEFAULTS, **(config or {})}
    positive(cfg, "branching", "beam", "depth")
    if cfg["depth"] < 2:
        raise ValueError("depth must include a partial-proposal stage and a final-card stage")
    beam = [{"node_id": "root", "proposal": "", "parent": None}]
    nodes = beam[:]
    for depth in range(1, cfg["depth"]):
        expanded = []
        seen = {}
        for parent in beam:
            for branch in range(cfg["branching"]):
                raw = ctx.call("tree:expand", "Act as a scientific proposal planner. Extend the supplied partial proposal "
                    "by ONE concrete scientific step. First specify an intervention and a proposed dependency, "
                    "then elaborate causal mechanism, boundaries and discriminating tests as depth permits. "
                    "Return JSON {proposal: the accumulated partial scientific proposal}. This is a draft proposal, "
                    "not a report of private deliberations. Do not assert experiments have been completed.",
                    {"partial_proposal": parent["proposal"], "stage": depth, "stages": cfg["depth"], "branch": branch})
                node = {"node_id": f"N{len(nodes):04d}", "proposal": nonempty(raw.get("proposal"), "proposal"),
                        "parent": parent["node_id"], "depth": depth}
                signature = " ".join(node["proposal"].casefold().split())
                if signature in seen:
                    # The official get_values assigns zero to repeated partial
                    # states instead of spending another value-model request.
                    node.update(value=0, reason="Duplicate partial proposal at this depth", duplicate_of=seen[signature])
                else:
                    evaluation = ctx.call("tree:value", "Act as the partial scientific proposal evaluator. "
                        "Apply the shared criteria to the progress possible at this stage. Assess whether the "
                        "partial proposal can lead to a specific, supported and falsifiable hypothesis. "
                        "Return JSON {value: number from 0 to 4, reason: a brief scientific justification}.",
                        {"partial_proposal": node["proposal"], "stage": depth, "stages": cfg["depth"]})
                    node["value"] = number(evaluation.get("value"), 0, 4, "tree value")
                    node["reason"] = nonempty(evaluation.get("reason"), "value reason")
                    seen[signature] = node["node_id"]
                nodes.append(node)
                expanded.append(node)
                ctx.emit("tree_node", node)
        beam = sorted(expanded, key=lambda n: -n["value"])[:cfg["beam"]]
        ctx.emit("tree_beam", {"depth": depth, "node_ids": [n["node_id"] for n in beam]})
    leaves = []
    for node in beam:
        for _ in range(cfg["branching"]):
            cid = ctx.generate("tree_complete", instruction="Complete the supplied partial scientific proposal into one hypothesis.",
                               partial_proposal=node["proposal"])
            ctx.archive[cid]["tree_parent"] = node["node_id"]
            ctx.review(cid)
            leaves.append(cid)
    best = max(leaves, key=lambda i: ctx.archive[i]["quality"])
    ctx.select(best, "BFS final leaf with highest independent review")
    return {"config": cfg, "nodes": nodes, "leaves": leaves}
