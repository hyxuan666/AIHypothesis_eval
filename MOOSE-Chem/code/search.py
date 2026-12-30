"""Controlled MOOSE-Chem: screened inspirations, mutation/refinement, recombination.

The controller follows the 2024 paper and the pinned official Screening and
HypothesisGenerationEA implementations. Chemistry/Excel/global-client dependencies
are replaced with injected task and chat interfaces. No reference answers are read.
"""
from shared.experiments.runtime import nonempty, number, positive

DEFAULTS = {"rounds": 3, "beam": 15, "screen_window": 15, "screen_keep": 3,
            "inspirations": 3, "mutations": 3, "refinement_steps": 2}
CRITERIA = ("validity", "novelty", "significance", "potential")


def screen(ctx, records, parent, cfg):
    candidates = list(records)
    while len(candidates) > cfg["inspirations"]:
        selected = []
        for start in range(0, len(candidates), cfg["screen_window"]):
            window = candidates[start:start + cfg["screen_window"]]
            keep = min(cfg["screen_keep"], len(window))
            if len(window) <= keep:
                selected.extend(window)
                continue
            by_id = {r["id"]: r for r in window}

            def validate_selection(raw):
                ids = raw.get("selected_ids")
                if not isinstance(ids, list) or len(ids) != keep or any(not isinstance(i, str) or i not in by_id for i in ids) or len(set(ids)) != keep:
                    raise ValueError(f"selected_ids must contain exactly {keep} distinct IDs from {list(by_id)}")
                nonempty(raw.get("reason"), "screening reason")
                return ids

            ids = ctx.call_checked("moose:screen", "Act as the inspiration screening agent. Select supplied source IDs "
                "that can contribute a useful, nontrivial scientific connection to the research question "
                "and optional existing hypothesis. An inspiration entry may also include a hypothesis "
                "already developed from it; assess their compatibility for recombination. Prefer complementary principles over mere word similarity. "
                "Return JSON {selected_ids: exactly keep distinct source IDs from screening_window, "
                "reason: why they can inspire a hypothesis}. All frozen records remain visible as shared context.",
                {"screening_window": window, "keep": keep, "parent": ctx.views([parent])[0] if parent else None},
                validate_selection)
            selected.extend(by_id[i] for i in ids)
            ctx.emit("inspiration_screen", {"parent": parent, "window": list(by_id), "selected": ids})
        if len(selected) >= len(candidates):
            raise ValueError("Screening configuration does not reduce the inspiration pool")
        candidates = selected
    return candidates


def evaluate(ctx, cid):
    raw = ctx.call("moose:evaluate", "Act as the MOOSE hypothesis evaluator. Return JSON {scores: "
        "{validity, novelty, significance, potential}, reasons: an object with the same keys}. "
        "Use scores 1 to 5. Validity concerns scientific plausibility and evidence; novelty is relative "
        "to supplied sources; significance concerns addressing this same research goal; potential concerns "
        "whether the idea can be productively developed and tested. Apply the shared task criteria. "
        "State uncertainty when sources cannot establish novelty or efficacy.", {"hypothesis": ctx.views([cid])[0]})
    scores = {k: number(raw["scores"][k], 1, 5, k) for k in CRITERIA}
    reasons = {k: nonempty(raw["reasons"][k], k) for k in CRITERIA}
    ctx.archive[cid]["moose_evaluation"] = {"scores": scores, "reasons": reasons}
    ctx.archive[cid]["quality"] = sum(scores.values()) / 20
    ctx.emit("moose_evaluation", {"candidate_id": cid, "scores": scores, "reasons": reasons})


def run(ctx, config=None):
    cfg = {**DEFAULTS, **(config or {})}
    positive(cfg, *DEFAULTS)
    if cfg["screen_keep"] >= cfg["screen_window"] or cfg["inspirations"] < cfg["screen_keep"]:
        raise ValueError("Require screen_keep < screen_window and inspirations >= screen_keep")
    if not ctx.adapter.records:
        raise ValueError("MOOSE inspiration search requires a nonempty frozen evidence corpus")
    all_scored = []
    rounds = []
    origin_best = {}

    def develop(parent, inspiration, alternatives, recombine=False, inter=False):
        current = None
        feedback = None
        anchors = ([parent] if parent else []) + (alternatives if recombine else [])
        for step in range(cfg["refinement_steps"]):
            lineage = list(dict.fromkeys(anchors + ([current] if current else [])))
            current = ctx.generate("moose_inter_recombine" if inter else "moose_recombine" if recombine else "moose_mutation", lineage,
                instruction=("Combine the current hypothesis with the hypothesis developed independently from the other inspiration. "
                             "Integrate complementary principles and preserve ONE coherent intervention." if inter else
                             "Combine the strongest complementary aspects of the supplied mutation lines." if recombine else
                             "Find a distinct way to connect the research background and the selected inspiration."),
                selected_inspiration=inspiration, feedback=feedback,
                other_mutations=ctx.views(alternatives) if step == 0 and not recombine else [], step=step + 1)
            inherited = ctx.archive[parent].get("inspirations", []) if parent else []
            ctx.archive[current]["inspirations"] = list(dict.fromkeys(inherited + [inspiration["id"]]))
            feedback = ctx.feedback(current, "Act as the MOOSE refinement critic. Give concrete feedback on "
                "validity, novelty relative to sources, clarity, and significance for the goal. Identify "
                "weak connections between the background and inspiration. Do not add external evidence.", role="moose:feedback")
        evaluate(ctx, current)
        all_scored.append(current)
        return current

    developed = []
    # Independent inspiration islands are developed first. Later rounds screen
    # (inspiration, best island hypothesis) pairs, as in the official Inter-EA.
    for inspiration in screen(ctx, ctx.adapter.records, None, cfg):
        mutations = []
        for _ in range(cfg["mutations"]):
            mutations.append(develop(None, inspiration, mutations))
        island = mutations[:]
        if len(mutations) > 1:
            island.append(develop(None, inspiration, mutations, recombine=True))
        developed.extend(island)
        origin_best[inspiration["id"]] = max(island, key=lambda i: ctx.archive[i]["quality"])
    beam = sorted(origin_best.values(), key=lambda i: -ctx.archive[i]["quality"])[:cfg["beam"]]
    for round_id in range(1, cfg["rounds"] + 1):
        if round_id > 1:
            developed = []
            for parent in beam:
                used = ctx.archive[parent]["inspirations"]
                partners = [{**source, "hypothesis": ctx.views([origin_best[source["id"]]])[0]}
                            for source in ctx.adapter.records if source["id"] in origin_best and source["id"] not in used]
                for inspiration in screen(ctx, partners, parent, cfg):
                    partner = origin_best[inspiration["id"]]
                    developed.append(develop(parent, inspiration, [partner], recombine=True, inter=True))
        if not developed:
            break
        if round_id > 1:
            beam = sorted(developed, key=lambda i: -ctx.archive[i]["quality"])[:cfg["beam"]]
        state = {"round": round_id, "developed": developed, "beam": beam[:]}
        rounds.append(state)
        ctx.emit("moose_round", state)
        ctx.select(max(all_scored, key=lambda i: ctx.archive[i]["quality"]), "highest MOOSE self-evaluation over developed hypotheses")
    return {"config": cfg, "rounds": rounds, "ranked": sorted(all_scored, key=lambda i: -ctx.archive[i]["quality"])}
