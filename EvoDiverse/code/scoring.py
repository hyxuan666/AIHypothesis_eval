"""Score one blinded card against the task's frozen evidence."""
from CycleResearcher.code.tasks import text
from CycleResearcher.code.workflow import review


EVIDENCE_PROMPT = """
Also return evidence_checks, one object per support item, in the original order.
Each object must contain index (zero-based position), source_id, verdict and reason. Use entails, partial,
unsupported or contradicts. Compare the premise to the full supplied source
context, including experimental system, direction and limits of applicability.
Evaluate support for that premise, not whether the full proposed idea is true.
If no premises were cited return an empty array."""
SUPPORT_VALUE = {"entails": 1, "partial": 0.5, "unsupported": 0, "contradicts": 0}


def score(card, task, evidence, judge, *, task_view=None):
    checks = []

    def judge_with_checks(prompt, payload):
        raw, call = judge(prompt + EVIDENCE_PROMPT, payload)
        supplied = raw["evidence_checks"]
        citations = card["idea"]["support"]
        if not isinstance(supplied, list) or len(supplied) != len(citations):
            raise ValueError("Expected one verdict per cited premise")
        for index, (item, citation) in enumerate(zip(supplied, citations)):
            if type(item["index"]) is not int or item["index"] != index:
                raise ValueError("Evidence check index does not match the cited premise")
            if item["source_id"] != citation["source_id"] or item["verdict"] not in SUPPORT_VALUE:
                raise ValueError("Invalid source ID or entailment verdict")
            checks.append({"index": index, "source_id": item["source_id"], "verdict": item["verdict"],
                           "reason": text(item["reason"], "evidence check reason")})
        return raw, call

    report = review({**card, "task": task, "retrieval": evidence}, judge_with_checks, task_view=task_view)
    scores = report["scores"]
    parts = {k: scores[k] / 4 for k in ("task_fit", "mechanistic_coherence", "testability")}
    if evidence["records"]:
        entailment = sum(SUPPORT_VALUE[c["verdict"]] for c in checks) / len(checks) if checks else 0
        parts["evidence_support"] = min(entailment, scores["evidence_support"] / 4)
    quality = sum(parts.values()) / len(parts)
    return {"quality": quality, "energy": 1 - quality, "components": parts, "evidence_checks": checks,
            "scores": scores, "raw_scores": report["raw_scores"],
            "protocol_adjustments": report["protocol_adjustments"],
            "reasons": report["reasons"], "strength": report["strength"],
            "weakness": report["main_weakness"], "next_check": report["suggested_check"]}
