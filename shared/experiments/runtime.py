"""Generic, injected-model execution. Algorithms depend on this API, not a task file."""
import copy
import hashlib
import json
import math
import random
import time
from dataclasses import asdict, dataclass

from CycleResearcher.code.workflow import CRITERIA, review
from EvoDiverse.code.scoring import score


class BudgetExceeded(RuntimeError):
    pass


@dataclass(frozen=True)
class Budget:
    max_calls: int = 512
    max_completion_tokens: int = 2048

    def __post_init__(self):
        if type(self.max_calls) is not int or self.max_calls < 1:
            raise ValueError("max_calls must be positive")
        if type(self.max_completion_tokens) is not int or self.max_completion_tokens < 1:
            raise ValueError("max_completion_tokens must be positive")


def nonempty(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty {name}")
    return value.strip()


def number(value, low, high, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} must be finite in [{low}, {high}]")
    return value


def positive(config, *names):
    for name in names:
        if type(config[name]) is not int or config[name] < 1:
            raise ValueError(f"{name} must be a positive integer")


class Context:
    def __init__(self, adapter, chat, budget=None, seed=42, emit=None):
        self.adapter = adapter
        self.chat = chat
        self.budget = budget or Budget()
        self.seed = seed
        self.rng = random.Random(seed)
        self.emit = emit or (lambda kind, data: None)
        self.archive = {}
        self.calls = []
        self.selected = None
        self.selection = None
        self.retrieval_calls = 0

    def call(self, role, instruction, data=None):
        if len(self.calls) >= self.budget.max_calls:
            raise BudgetExceeded("Model request limit reached")
        # No caller can override these two authoritative input fields.
        payload = {**copy.deepcopy(data or {}), "task": copy.deepcopy(self.adapter.task),
                   "records": copy.deepcopy(self.adapter.records)}
        guidance = self.adapter.role_prompt(role, payload) if hasattr(self.adapter, "role_prompt") else ""
        prompt = self.adapter.common_prompt()
        if guidance:
            prompt += "\n\nTask guidance for this role:\n" + guidance
        prompt += "\n\nRole and response contract:\n" + instruction
        entry = {"call_id": len(self.calls) + 1, "role": role, "usage": None, "status": "requested",
                 "prompt_hash": hashlib.sha256(prompt.encode("utf-8")).hexdigest()}
        if hasattr(self.chat, "describe_role"):
            entry.update(self.chat.describe_role(role, payload))
        self.calls.append(entry)
        self.emit("request", {**entry, "prompt": prompt, "payload": payload})
        start = time.monotonic()
        try:
            if hasattr(self.chat, "call_role"):
                raw, meta = self.chat.call_role(role, prompt, payload)
            else:
                raw, meta = self.chat(prompt, payload)
            entry.update(meta)
            entry.update(status="responded", elapsed_seconds=time.monotonic() - start)
            self.emit("response", {**entry, "raw": raw})
            if not isinstance(raw, dict):
                raise ValueError("Expected a JSON object")
            if hasattr(self.adapter, "normalize_response"):
                raw, changes = self.adapter.normalize_response(role, raw)
                if changes:
                    self.emit("protocol_adjustment", {"call_id": entry["call_id"], "role": role,
                        "policy": "lossless-output-v1", "changes": changes})
            return raw
        except Exception as exc:
            entry.update(getattr(exc, "meta", {}))
            entry.update(status="failed", error_type=type(exc).__name__, elapsed_seconds=time.monotonic() - start)
            self.emit("failure", dict(entry))
            raise

    def call_checked(self, role, instruction, data, validator):
        """One bounded contract repair; both attempts consume and log ordinary calls."""
        raw = self.call(role, instruction, data)
        try:
            return validator(raw)
        except (KeyError, TypeError, ValueError) as exc:
            self.emit("protocol_violation", {"call_id": self.calls[-1]["call_id"], "role": role,
                "policy": "one-contract-repair-v1", "error": str(exc), "repair_limit": 1})
            correction = (instruction + "\n\nCorrect only the response contract for the SAME role and input. "
                "Do not add evidence, change the research goal or use external information. "
                "Return one corrected JSON object. This is the only repair attempt.\n"
                "Validation error: " + str(exc) + "\nPrevious response: " +
                json.dumps(raw, ensure_ascii=False))
            repaired = self.call(role, correction, data)
            try:
                result = validator(repaired)
            except (KeyError, TypeError, ValueError) as repair_error:
                self.emit("protocol_repair", {"call_id": self.calls[-1]["call_id"], "role": role,
                    "policy": "one-contract-repair-v1", "status": "invalid", "error": str(repair_error)})
                raise
            self.emit("protocol_repair", {"call_id": self.calls[-1]["call_id"], "role": role,
                "policy": "one-contract-repair-v1", "status": "valid"})
            return result

    def add(self, idea, parents=(), operator="seed", **provenance):
        cid = f"H{len(self.archive) + 1:04d}"
        if any(p not in self.archive for p in parents):
            raise ValueError("Unknown candidate parent")
        candidate = {"candidate_id": cid, "idea": copy.deepcopy(idea), "parents": list(parents),
                     "operator": operator, **provenance}
        self.archive[cid] = candidate
        self.emit("candidate", candidate)
        return cid

    def views(self, ids):
        # Exclude algorithm scores, provenance and IDs from scientific comparisons.
        return [copy.deepcopy(self.archive[i]["idea"]) for i in ids]

    def generate(self, operator="seed", parents=(), instruction="", allow_empty=False, **data):
        raw = self.call("generator:" + operator,
            "Act as the hypothesis generation/evolution agent. " + instruction + "\n" +
            self.adapter.card_prompt(operator), {"parents": self.views(parents), **data})
        if allow_empty and not raw:
            return None
        try:
            idea = self.adapter.validate(raw)
        except (KeyError, ValueError, TypeError) as exc:
            self.emit("invalid_candidate", {"call_id": self.calls[-1]["call_id"], "error": str(exc)})
            raise ValueError(f"Invalid candidate: {exc}") from exc
        return self.add(idea, parents, operator)

    def clone(self, cid, parents, operator, **provenance):
        return self.add(self.archive[cid]["idea"], parents, operator, copied_from=cid, **provenance)

    def select(self, cid, rule):
        if cid not in self.archive:
            raise ValueError("Cannot select a candidate outside the archive")
        self.selected, self.selection = cid, rule
        self.emit("selection", {"selected": cid, "rule": rule})
        return cid

    def compare(self, a, b, role="pairwise", **data):
        order = [a, b]
        self.rng.shuffle(order)
        reviews = data.pop("reviews", None)
        if reviews is not None:
            data.update(A_review=reviews[order[0]], B_review=reviews[order[1]])
        raw = self.call(role, "Act as the pairwise comparison agent. Apply the shared criteria. "
            "Compare A and B. Return JSON {winner: A|B|TIE, confidence: HIGH|MEDIUM|LOW, "
            "reason: a brief scientific justification}. Do not prefer a proposal for its position.",
            {"A": self.views(order[:1])[0], "B": self.views(order[1:])[0], **data})
        if raw.get("winner") not in ("A", "B", "TIE") or raw.get("confidence") not in ("HIGH", "MEDIUM", "LOW"):
            raise ValueError("Invalid pairwise verdict")
        reason = nonempty(raw.get("reason"), "comparison reason")
        result = 0.5 if raw["winner"] == "TIE" else float(order[0 if raw["winner"] == "A" else 1] == a)
        event = {"a": a, "b": b, "display_order": order, "score_a": result, "reason": reason,
                 "confidence": raw["confidence"]}
        self.emit("comparison", event)
        return result

    def review(self, cid, evidence_checks=False):
        card = self.archive[cid]

        def judge(prompt, payload):
            return self.call("reviewer", prompt, payload), {}

        if evidence_checks:
            result = score(card, self.adapter.task, self.adapter.evidence, judge, task_view=self.adapter.task)
            quality = result["quality"]
        else:
            result = review({**card, "task": self.adapter.task, "retrieval": self.adapter.evidence}, judge, task_view=self.adapter.task)
            quality = result["mean_score"] / 4
        card["review"] = result
        card["quality"] = quality
        self.emit("review", {"candidate_id": cid, **result})
        return quality

    def rank(self, ids):
        order = list(ids)
        self.rng.shuffle(order)
        raw = self.call("ranker", "Act as the hypothesis ranking agent. Apply the shared criteria. "
            "Return JSON {ranking: an array of ALL supplied candidate labels ordered strongest first, "
            "reason: a brief scientific justification}. Use each label exactly once.",
            {"candidates": [{"label": f"C{i+1}", "hypothesis": self.views([cid])[0]} for i, cid in enumerate(order)]})
        ranking = raw.get("ranking")
        labels = {f"C{i+1}": cid for i, cid in enumerate(order)}
        if not isinstance(ranking, list) or any(not isinstance(x, str) for x in ranking) or len(ranking) != len(labels) or set(ranking) != set(labels):
            raise ValueError("Ranking must be a permutation of all candidate labels")
        nonempty(raw.get("reason"), "ranking reason")
        result = [labels[k] for k in ranking]
        self.emit("ranking", {"display_order": order, "ranking": result, "reason": raw["reason"]})
        return result

    def feedback(self, cid, instruction, role="reflection", **data):
        raw = self.call(role, instruction + " Return JSON {feedback: a concise scientific critique and concrete checks}.",
                        {"hypothesis": self.views([cid])[0], **data})
        return nonempty(raw.get("feedback"), "feedback")

    def result(self):
        usages = [c["usage"] for c in self.calls if isinstance(c.get("usage"), dict)]
        totals = {k: sum(u[k] for u in usages if type(u.get(k)) is int)
                  for k in ("prompt_tokens", "completion_tokens", "total_tokens")}
        return {"archive": self.archive, "selected": self.selected, "selection_rule": self.selection,
                "valid_candidates": len(self.archive),
                "distinct_choices": len({c["idea"]["choice"] for c in self.archive.values()}),
                "submission": self.adapter.export(self.archive[self.selected]) if self.selected else None,
                "calls": self.calls, "tokens_reported": totals, "budget": asdict(self.budget),
                "calls_without_total_tokens": sum(type((c.get("usage") or {}).get("total_tokens")) is not int for c in self.calls),
                "retrieval_calls": self.retrieval_calls}
