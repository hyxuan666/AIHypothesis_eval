"""Bounded six-role Co-Scientist mechanism reimplementation with frozen sources.

Supervisor scheduling is deterministic; generation, reflection, ranking, proximity,
evolution and meta-review use injected model roles. This is not Google's internal
distributed implementation or a reproduction of its full research tools.
"""
import itertools

from shared.experiments.runtime import nonempty, number, positive

DEFAULTS = {"population": 6, "offspring": 6, "rounds": 3, "matches": 30,
            "reflection_passes": 3, "elo_k": 32, "evolve": True}
OPERATORS = ("grounding", "coherence", "inspiration", "combination", "simplification", "out_of_box")


def elo_update(left, right, outcome, k=32):
    expected = 1 / (1 + 10 ** ((right - left) / 400))
    shift = k * (outcome - expected)
    return left + shift, right - shift


def run(ctx, config=None):
    cfg = {**DEFAULTS, **(config or {})}
    positive(cfg, "population", "offspring", "rounds", "matches", "reflection_passes")
    number(cfg["elo_k"], 1, 128, "elo_k")
    if cfg["population"] < 2 or type(cfg["evolve"]) is not bool:
        raise ValueError("Require population >= 2 and boolean evolve")
    pool = [ctx.generate(instruction="Act as the generation agent; independently propose a plausible, original and testable hypothesis.")
            for _ in range(cfg["population"])]
    ratings = {i: 1500.0 for i in pool}
    reflections = {}
    rounds = []
    meta = None

    def reflect(cid):
        modes = ("Check the scientific premises, assumptions and existing evidence.",
                 "Verify the mechanism and proposed tests against the full frozen source context.",
                 "Challenge the hypothesis adversarially: seek counterevidence and competing explanations.")
        reflections[cid] = [ctx.feedback(cid, "Act as the reflection agent. " + modes[i % len(modes)],
                                        role="co:reflection", meta_review=meta)
                            for i in range(cfg["reflection_passes"])]

    def tournament(pool, new_ids):
        order = list(pool)
        ctx.rng.shuffle(order)
        labels = {f"C{i+1}": cid for i, cid in enumerate(order)}
        raw = ctx.call("co:proximity", "Act as the proximity agent. For every unordered pair of candidate labels, "
            "rate scientific mechanism similarity from 0 to 1. Return JSON {pairs: [{a: label, b: label, similarity: number}]}. "
            "Base proximity on mechanisms and assumptions rather than writing style.",
            {"candidates": [{"label": label, "hypothesis": ctx.views([cid])[0]} for label, cid in labels.items()]})
        pairs = {}
        for item in raw["pairs"]:
            a, b = item["a"], item["b"]
            if a not in labels or b not in labels or a == b:
                raise ValueError("Invalid proximity pair")
            key = tuple(sorted((labels[a], labels[b])))
            if key in pairs:
                raise ValueError("Duplicate proximity pair")
            pairs[key] = number(item["similarity"], 0, 1, "similarity")
        if set(pairs) != {tuple(sorted(p)) for p in itertools.combinations(pool, 2)}:
            raise ValueError("Proximity graph must cover all candidate pairs")
        available = list(pairs)
        matches = []
        for _ in range(min(cfg["matches"], len(available))):
            # Similar, new and strong proposals receive more matches, as in the paper.
            weights = [1 + 2 * pairs[p] + sum(i in new_ids for i in p) +
                       sum(max(0, ratings[i] - 1500) / 400 for i in p) for p in available]
            pair = ctx.rng.choices(available, weights=weights, k=1)[0]
            available.remove(pair)
            a, b = pair
            outcome = ctx.compare(a, b, role="co:ranking", reviews={a: reflections[a], b: reflections[b]})
            ratings[a], ratings[b] = elo_update(ratings[a], ratings[b], outcome, cfg["elo_k"])
            matches.append({"a": a, "b": b, "outcome": outcome})
        ctx.emit("co_tournament", {"proximity": [{"a": p[0], "b": p[1], "similarity": v} for p, v in pairs.items()],
                                   "matches": matches, "ratings": ratings.copy()})
        return sorted(pool, key=lambda i: -ratings[i]), matches

    new_ids = pool[:]
    for round_id in range(cfg["rounds"] + 1):
        for cid in new_ids:
            reflect(cid)
        pool, matches = tournament(pool, new_ids)
        ctx.select(pool[0], "highest Elo in the retained Co-Scientist tournament population")
        raw = ctx.call("co:meta_review", "Act as the meta-review agent. Synthesize the reflection reports and "
            "tournament outcomes into recurring weaknesses, promising directions and concrete guidance "
            "for the next generation. Return JSON {feedback: concise scientific guidance}.",
            {"hypotheses": [{"id": i, "hypothesis": ctx.views([i])[0]} for i in pool], "reflections": [reflections[i] for i in pool],
             "tournament": matches, "ratings": {i: ratings[i] for i in pool}})
        meta = nonempty(raw.get("feedback"), "meta-review feedback")
        pool = pool[:cfg["population"]]
        rounds.append({"round": round_id, "population": pool[:], "ratings": {i: ratings[i] for i in pool}, "meta_review": meta})
        if round_id == cfg["rounds"] or not cfg["evolve"]:
            break
        new_ids = []
        for index in range(cfg["offspring"]):
            operator = OPERATORS[(round_id * cfg["offspring"] + index) % len(OPERATORS)]
            parents = pool[:2] if operator in ("combination", "inspiration") else [pool[index % len(pool)]]
            cid = ctx.generate(operator, parents, instruction="Act as the evolution agent. Use the named "
                "operator to improve grounding, coherence, feasibility or distinctiveness without inventing "
                "experimental results. Simplification should make the idea easier to falsify.",
                evolution_operator=operator, feedback=meta, reflections=[reflections[i] for i in parents])
            ratings[cid] = 1500.0
            new_ids.append(cid)
        pool.extend(new_ids)
        ctx.emit("co_supervisor", {"next_round": round_id + 1, "new_ids": new_ids, "pool": pool[:]})
    return {"config": cfg, "rounds": rounds, "ratings": ratings, "reflections": reflections}
