"""Budgeted two-pool evolutionary search over structured hypothesis cards."""
import json
import math
import random
from collections import Counter, deque
from dataclasses import asdict, dataclass
from urllib.error import HTTPError

from CycleResearcher.code.tasks import query_terms, submission
from CycleResearcher.code.workflow import GENERATOR, validate_idea
from .scoring import score


METHOD = "EvoDiverse-inspired/card-search-v1"
POOLS = ("cold", "hot")
OPERATORS = {
    "seed": "Develop an independent initial hypothesis from the task and evidence.",
    "refine": "Refine the primary parent's causal claim. Address its main weakness with a "
              "specific discriminating prediction; use the second parent only if relevant.",
    "recombine": "Explore a different mechanism. Recombine useful premises from the parents "
                 "or replace an assumption. Avoid merely rephrasing an existing idea.",
    "restart": "Start a new line of inquiry. Prefer an unexplored choice or causal pathway.",
}


@dataclass(frozen=True)
class Config:
    slots: int = 48
    capacity: int = 4
    beta_cold: float = 6
    beta_hot: float = 1
    swap_every: int = 5
    swap_pairs: int = 2
    swap_window: int = 4
    target_rate: float = 0.30
    rate_tolerance: float = 0.10
    restart_every: int = 4
    xi: float = 1
    mode: str = "mh"
    adaptive: bool = True
    seed: int = 42

    def __post_init__(self):
        if self.slots < 4 or self.slots % 2:
            raise ValueError("slots must be even and at least 4 (includes initialization)")
        if self.capacity < 2 or self.swap_every < 1:
            raise ValueError("capacity must be >= 2 and swap_every >= 1")
        if min(self.swap_pairs, self.swap_window, self.restart_every) < 1:
            raise ValueError("swap_pairs, swap_window and restart_every must be positive")
        if not 0 <= self.rate_tolerance <= min(self.target_rate, 1 - self.target_rate) or not math.isfinite(self.target_rate):
            raise ValueError("The target acceptance band must be within [0,1]")
        if not 0 <= self.beta_hot < self.beta_cold <= 100 or not 0.25 <= self.xi <= 4:
            raise ValueError("Require 0 <= beta_hot < beta_cold <= 100, and 0.25 <= xi <= 4")
        if self.mode not in ("mh", "none", "always"):
            raise ValueError("Unknown exchange mode")


def sample_pool(ids, archive, beta, count, rng):
    remaining = list(ids)
    selected = []
    for _ in range(min(count, len(remaining))):
        weights = [math.exp(-beta * archive[i]["energy"]) for i in remaining]
        item = rng.choices(remaining, weights=weights, k=1)[0]
        remaining.remove(item)
        selected.append(item)
    return selected


def swap_probability(h_cold, h_hot, config, xi):
    return math.exp(min(0, xi * (config.beta_cold - config.beta_hot) * (h_cold - h_hot)))


def adjust_xi(xi, rate, target=0.3, tolerance=0.1):
    if rate > target + tolerance and not math.isclose(rate, target + tolerance):
        return min(4, xi * 1.1)
    if rate < target - tolerance and not math.isclose(rate, target - tolerance):
        return max(0.25, xi * 0.9)
    return xi


def fingerprint(idea):
    def normalize(value):
        return " ".join(value.casefold().split())

    fields = {k: normalize(v) if isinstance(v, str) else v
              for k, v in idea.items() if k not in ("support", "title")}
    fields["support"] = sorted(tuple(normalize(c[k]) for k in ("source_id", "claim", "quote"))
                               for c in idea["support"])
    return json.dumps(fields, sort_keys=True, ensure_ascii=False)


def shortlist(ranked):
    selected = {}
    for card in ranked:
        terms = query_terms(card["idea"]["mechanism"])
        if any(len(terms & other) / max(1, len(terms | other)) >= 0.7 for other in selected.values()):
            continue
        selected[card["candidate_id"]] = terms
        if len(selected) == 5:
            break
    return list(selected)


class Search:
    def __init__(self, config, task, evidence, generator, judge, emit, *,
                 proposal_validator=None, submission_fn=None, generator_prompt=None, scorer=None):
        if task["task_id"] != evidence["task_id"]:
            raise ValueError("Task and evidence packet mismatch")
        self.config = config
        self.task = task
        self.evidence = evidence
        self.generator = generator
        self.judge = judge
        self.emit = emit
        self.proposal_validator = proposal_validator or validate_idea
        self.submission_fn = submission_fn or submission
        self.generator_prompt = GENERATOR if generator_prompt is None else generator_prompt
        self.scorer = scorer or score
        self.rng = random.Random(config.seed)
        self.swap_rng = random.Random(config.seed + 1)
        self.pools = {p: [] for p in POOLS}
        self.archive = {}
        self.seen = {}
        self.calls = []
        self.attempts = []
        self.swaps = []
        self.xi = config.xi
        self.window = deque(maxlen=config.swap_window)

    def call(self, role, client, prompt, payload):
        entry = {"role": role, "slot": len(self.attempts), "usage": None}
        self.calls.append(entry)
        self.emit("request", dict(entry))
        raw, meta = client(prompt, payload)
        entry.update(meta)
        self.emit("response", {**entry, "raw": raw})
        return raw, meta

    def step(self, pool, epoch):
        ids = self.pools[pool]
        beta = self.config.beta_cold if pool == "cold" else self.config.beta_hot
        operator = "refine" if pool == "cold" else "recombine"
        if epoch <= 2 or not ids:
            operator = "seed"
        elif pool == "hot" and (epoch - 2) % self.config.restart_every == 0:
            operator = "restart"
        parents = [] if operator in ("seed", "restart") else sample_pool(ids, self.archive, beta, 2, self.rng)
        context = [{"idea": self.archive[i]["idea"], "critique": self.archive[i]["weakness"],
                    "next_check": self.archive[i]["next_check"]} for i in parents]
        payload = {"task": self.task, "records": self.evidence["records"], "parents": context,
                   "operator": operator}
        if operator in ("seed", "recombine", "restart"):
            payload["explored_directions"] = [self.archive[i]["idea"]["idea"] for i in ids]
        attempt = {"slot": len(self.attempts) + 1, "epoch": epoch, "pool": pool, "operator": operator,
                   "parents": parents}
        self.attempts.append(attempt)
        self.emit("proposal", dict(attempt))
        cid = f"H{len(self.attempts):04d}"
        try:
            style = ("Prefer a well-grounded, specific explanation." if pool == "cold" else
                     "Explore a distinct, plausible alternative that can be disproved.")
            raw, _ = self.call("generator", self.generator, self.generator_prompt + "\n" + OPERATORS[operator] + " " + style, payload)
            idea = self.proposal_validator(raw, self.task, self.evidence["records"])
            citations = [(c["source_id"], c["quote"]) for c in idea["support"]]
            if len(citations) != len(set(citations)):
                raise ValueError("Repeated source and quote in the same card")
            signature = fingerprint(idea)
            if signature in self.seen:
                attempt.update(status="duplicate", duplicate_of=self.seen[signature])
                return
            card = {"candidate_id": cid, "idea": idea, "parents": parents, "operator": operator,
                    "birth_pool": pool, "slot": attempt["slot"]}
            card.update(self.scorer(card, self.task, self.evidence,
                              lambda p, d: self.call("judge", self.judge, p, d)))
        except (KeyError, ValueError, TypeError, IndexError) as error:
            if isinstance(error.__cause__, HTTPError):
                raise
            attempt.update(status="invalid", error=str(error))
            return
        self.archive[cid] = card
        self.seen[signature] = cid
        ids.append(cid)
        if len(ids) > self.config.capacity:
            elite = [min(ids, key=lambda i: self.archive[i]["energy"])] if pool == "cold" else []
            eligible = [i for i in ids if i not in elite]
            ids[:] = elite + sample_pool(eligible, self.archive, beta, self.config.capacity - len(elite), self.rng)
        attempt.update(status="scored", candidate_id=cid, quality=card["quality"])
        self.emit("card", card)

    def exchange(self, epoch):
        if self.config.mode == "none":
            return
        cold, hot = self.pools["cold"], self.pools["hot"]
        pairs = min(self.config.swap_pairs, len(cold), len(hot))
        left = self.swap_rng.sample(range(len(cold)), pairs)
        right = self.swap_rng.sample(range(len(hot)), pairs)
        for i, j in zip(left, right):
            a, b = cold[i], hot[j]
            probability = swap_probability(self.archive[a]["energy"], self.archive[b]["energy"], self.config, self.xi)
            threshold = probability if self.config.mode == "mh" else 1.0
            draw = self.swap_rng.random()
            accepted = draw < threshold
            event = {"epoch": epoch, "cold": a, "hot": b, "xi": self.xi, "mh_probability": probability,
                     "threshold": threshold, "draw": draw, "accepted": accepted}
            if accepted:
                cold[i], hot[j] = b, a
            self.window.append(accepted)
            self.swaps.append(event)
            self.emit("swap", event)
        if pairs and self.config.mode == "mh" and self.config.adaptive and len(self.window) == self.window.maxlen:
            self.xi = adjust_xi(self.xi, sum(self.window) / len(self.window),
                                self.config.target_rate, self.config.rate_tolerance)

    def run(self):
        if self.attempts:
            raise ValueError("Create a new search for a new budget")
        for epoch in range(1, self.config.slots // 2 + 1):
            for pool in POOLS:
                self.step(pool, epoch)
                self.emit("attempt", self.attempts[-1])
            if epoch > 2 and (epoch - 2) % self.config.swap_every == 0:
                self.exchange(epoch)
            self.emit("pools", {"epoch": epoch, "cold": self.pools["cold"][:],
                                "hot": self.pools["hot"][:], "xi_next": self.xi})
        ranked = sorted(self.archive.values(), key=lambda c: (-c["quality"], c["slot"]))
        best = ranked[0] if ranked else None
        return {"method": METHOD, "config": asdict(self.config), "task": self.task, "evidence": self.evidence,
                "status": "complete" if best else "no_valid_candidate", "selected": best["candidate_id"] if best else None,
                "submission": self.submission_fn(self.task, best["idea"]) if best else None,
                "shortlist": shortlist(ranked), "distinct_choices": len({c["idea"]["choice"] for c in ranked}
                                                                       - {None}),
                "archive": self.archive, "final_pools": self.pools, "swaps": self.swaps, "xi_final": self.xi,
                "attempts": self.attempts, "calls": self.calls, "call_counts": dict(Counter(c["role"] for c in self.calls))}
