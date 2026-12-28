"""Paper reimplementation of HypoEvolve's generational controller (task independent)."""
import itertools
import math

from shared.experiments.runtime import number, positive

DEFAULTS = {"population": 6, "offspring": 6, "generations": 3, "crossover_rate": 0.6,
            "mutation_rate": 0.15, "bt_prior": 0.5, "parent_selection": "tournament"}


def bradley_terry(ids, matches, prior=0.5, iterations=10000, tolerance=1e-10):
    """MM estimate with symmetric pseudo-comparisons to keep separated fits finite.

    A tie contributes half a win to each side. Geometric-mean normalization fixes
    the unidentifiable multiplicative scale. No external evaluation enters this fit.
    """
    number(prior, 1e-9, 100, "bt_prior")
    if len(ids) < 2 or len(set(ids)) != len(ids):
        raise ValueError("Bradley-Terry requires at least two distinct candidate IDs")
    wins = {i: prior * (len(ids) - 1) for i in ids}
    totals = {i: {} for i in ids}
    for a, b in itertools.combinations(ids, 2):
        totals[a][b] = totals[b][a] = 2 * prior
    for a, b, outcome in matches:
        if a == b or a not in wins or b not in wins:
            raise ValueError("Invalid comparison pair")
        number(outcome, 0, 1, "outcome")
        wins[a] += outcome
        wins[b] += 1 - outcome
        totals[a][b] += 1
        totals[b][a] += 1
    strengths = {i: 1.0 for i in ids}
    for _ in range(iterations):
        new = {i: wins[i] / sum(n / (strengths[i] + strengths[j]) for j, n in totals[i].items()) for i in ids}
        center = sum(math.log(v) for v in new.values()) / len(ids)
        new = {i: v / math.exp(center) for i, v in new.items()}
        change = max(abs(math.log(new[i] / strengths[i])) for i in ids)
        strengths = new
        if change < tolerance:
            break
    return {i: math.log(v) for i, v in strengths.items()}


def tournament(ids, fitness, rng, exclude=None):
    """Exactly sample the size-2 tournament distribution, optionally conditioned.

    Enumerating outcomes avoids an infinite rejection loop for tied populations.
    Fitness ties choose either contender with equal probability.
    """
    outcomes, weights = [], []
    for a, b in itertools.combinations(ids, 2):
        winners = [a, b] if fitness[a] == fitness[b] else [max((a, b), key=fitness.get)]
        for winner in winners:
            if winner != exclude:
                outcomes.append(winner)
                weights.append(1 / len(winners))
    if not outcomes:
        raise ValueError("No distinct second parent can win a tournament; use population >= 3")
    return rng.choices(outcomes, weights=weights, k=1)[0]


def run(ctx, config=None):
    cfg = {**DEFAULTS, **(config or {})}
    positive(cfg, "population", "offspring", "generations")
    if cfg["population"] < 3:
        raise ValueError("population must be >= 3 for distinct tournament parents")
    for key in ("crossover_rate", "mutation_rate"):
        number(cfg[key], 0, 1, key)
    number(cfg["bt_prior"], 1e-9, 100, "bt_prior")
    if cfg["parent_selection"] not in ("tournament", "random"):
        raise ValueError("Unknown parent selection")
    population = []
    for _ in range(cfg["population"]):
        population.append(ctx.generate(instruction="Initialize the hypothesis population with a distinct mechanism, "
            "pathway or intervention. Avoid merely rephrasing the already initialized hypotheses.",
            initialized_hypotheses=ctx.views(population)))
    scale = None
    generations = []

    def score_population(ids, previous):
        nonlocal scale
        matches = [(a, b, ctx.compare(a, b)) for a, b in itertools.combinations(ids, 2)]
        latent = bradley_terry(ids, matches, cfg["bt_prior"])
        if scale is None:
            spread = max(latent.values()) - min(latent.values())
            scale = 60 / spread if spread > 1e-12 else 1.0
            offset = 50 - scale * sum(latent.values()) / len(latent)
        else:
            anchors = [i for i in ids if i in previous]
            offset = sum(previous[i] - scale * latent[i] for i in anchors) / len(anchors)
        fitness = {i: scale * latent[i] + offset for i in ids}
        ctx.emit("population_fitness", {"ids": ids, "matches": matches, "latent": latent,
                                       "fitness": fitness, "scale": scale, "offset": offset})
        return fitness

    fitness = score_population(population, {})
    ctx.select(max(population, key=fitness.get), "initial population Bradley-Terry maximum")
    generations.append({"generation": 0, "population": population[:], "fitness": fitness.copy()})
    for generation in range(1, cfg["generations"] + 1):
        offspring = []
        for _ in range(cfg["offspring"]):
            def parent(exclude=None):
                if cfg["parent_selection"] == "random":
                    return ctx.rng.choice([i for i in population if i != exclude])
                return tournament(population, fitness, ctx.rng, exclude)

            first = parent()
            parents = [first]
            child = first
            operators = []
            cross = ctx.rng.random() < cfg["crossover_rate"]
            if cross:
                parents.append(parent(first))
                op = ctx.rng.choice(("combination", "inspiration"))
                operators.append(op)
                proposal = ctx.generate(op, parents, allow_empty=True, instruction=(
                    "Integrate compatible strengths from both parents into ONE coherent proposal." if op == "combination" else
                    "Use both parents as inspirations to develop a different coherent proposal."))
                child = proposal or ctx.clone(first, parents, "empty_crossover_copy")
            if not cross or ctx.rng.random() < cfg["mutation_rate"]:
                op = ctx.rng.choice(("drug_substitution", "out_of_box"))
                operators.append(op)
                proposal = ctx.generate(op, [child], allow_empty=True, instruction=(
                    "Replace the selected intervention with another allowed choice while retaining and checking the mechanistic argument." if op == "drug_substitution" else
                    "Reconsider the assumptions and explore an analogous but distinct explanation."))
                child = proposal or ctx.clone(child, [child], "empty_mutation_copy")
            ctx.archive[child].update(generation=generation, reproduction_parents=parents, operators=operators)
            offspring.append(child)
        combined = population + offspring
        fitness = score_population(combined, fitness)
        population = sorted(combined, key=lambda i: -fitness[i])[:cfg["population"]]
        ctx.select(population[0], "final retained population Bradley-Terry maximum")
        state = {"generation": generation, "offspring": offspring, "population": population[:],
                 "fitness": fitness.copy()}
        generations.append(state)
        ctx.emit("generation", state)
    return {"config": cfg, "generations": generations, "fitness_scale": scale}
