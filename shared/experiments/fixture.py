"""Deterministic protocol fixture. These responses are NOT scientific results."""
import itertools


class FixtureChat:
    def __init__(self):
        self.count = 0
        self.bio_steps = {"generator": 0, "evaluator": 0}

    def card(self, task, records):
        index = self.count
        note = f"PROTOCOL FIXTURE {index}; no scientific hypothesis or efficacy claim."
        support = []
        if records:
            source = records[0]
            support = [{"source_id": source["id"], "claim": "This is the supplied source title.", "quote": source["title"][:60]}]
        return {"TITLE": note, "SUMMARY": note, "HYPOTHESIS": note, "RATIONALE": note,
                "FINAL DRUG": task["choices"][index % len(task["choices"])], "CANCER TYPE": task["tcga"],
                "MECHANISM": note, "PREDICTION": note, "PRIMARY_TARGET": "UNSPECIFIED",
                "TARGETS": ["FIXTURE_TARGET"], "support": support}

    def __call__(self, prompt, payload):
        self.count += 1
        role = prompt.split("Role and response contract:\n", 1)[-1]
        task, records = payload["task"], payload["records"]
        if "BioVerge hypothesis generator" in role:
            self.bio_steps["generator"] += 1
            raw = ({"action": "search", "query": task["cancer"]} if self.bio_steps["generator"] == 1 else
                   {"action": "propose", "hypothesis": self.card(task, records)})
        elif "BioVerge hypothesis evaluator" in role:
            self.bio_steps["evaluator"] += 1
            raw = ({"action": "read", "source_ids": [records[0]["id"]]} if self.bio_steps["evaluator"] == 1 and records else
                   {"action": "assess", "is_new": self.bio_steps["evaluator"] >= 3,
                    "score": 75, "feedback": "FIXTURE: inspect the proposal and revise."})
        elif "proximity agent" in role:
            labels = [c["label"] for c in payload["candidates"]]
            raw = {"pairs": [{"a": a, "b": b, "similarity": 0.5} for a, b in itertools.combinations(labels, 2)]}
        elif "meta-review agent" in role or "Return JSON {feedback:" in role:
            raw = {"feedback": "FIXTURE: test protocol boundaries; no biological inference."}
        elif "inspiration screening agent" in role:
            raw = {"selected_ids": [r["id"] for r in payload["screening_window"][:payload["keep"]]], "reason": "FIXTURE screening."}
        elif "MOOSE hypothesis evaluator" in role:
            scores = {k: 3 for k in ("validity", "novelty", "significance", "potential")}
            raw = {"scores": scores, "reasons": {k: "FIXTURE score." for k in scores}}
        elif "partial scientific proposal evaluator" in role:
            raw = {"value": 2, "reason": "FIXTURE partial proposal."}
        elif "scientific proposal planner" in role:
            raw = {"proposal": f"FIXTURE partial proposal at stage {payload['stage']}, branch {payload['branch']}."}
        elif "pairwise comparison agent" in role:
            raw = {"winner": ("A", "B", "TIE")[self.count % 3], "confidence": "LOW", "reason": "FIXTURE comparison."}
        elif "hypothesis ranking agent" in role:
            raw = {"ranking": [c["label"] for c in reversed(payload["candidates"])], "reason": "FIXTURE ranking."}
        elif "Independently review the single idea" in role:
            scores = {k: 2 for k in ("task_fit", "mechanistic_coherence", "testability", "evidence_support")}
            scores["evidence_support"] = (2 if payload["idea"].get("support") else 0) if records else None
            raw = {"scores": scores, "reasons": {k: "FIXTURE score." for k in scores}, "strength": "FIXTURE.",
                   "main_weakness": "FIXTURE lacks scientific meaning.", "suggested_check": "Use a real model for science."}
            if "evidence_checks" in role:
                raw["evidence_checks"] = [{"index": i, "source_id": s["source_id"], "verdict": "partial", "reason": "FIXTURE."}
                                          for i, s in enumerate(payload["idea"]["support"])]
        else:
            raw = self.card(task, records)
        return raw, {"requested_model": "protocol-fixture", "returned_model": "protocol-fixture",
                     "usage": None, "fixture": True, "max_completion_tokens": None}
