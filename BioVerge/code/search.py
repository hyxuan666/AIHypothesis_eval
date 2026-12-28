"""BioVerge's generation/evaluation loop with safe tools over fixed evidence.

Controlled adaptation of official double_agent.py and single_agent.py. The original
entity/KG APIs are replaced by frozen source search/read, not by executable strings.
"""
from CycleResearcher.code.tasks import query_terms
from shared.experiments.runtime import nonempty, number, positive

DEFAULTS = {"rounds": 10, "inner_steps": 10, "threshold": 50, "memory": "separate"}
TOOLS = """You may return {action: search, query: text} or {action: read, source_ids: [IDs]} to
inspect the supplied frozen corpus. These tools expose no new evidence. Do not emit
code or executable API calls. All original source records are already visible."""


def tool(ctx, raw):
    ctx.retrieval_calls += 1
    if raw.get("action") == "search":
        query = nonempty(raw.get("query"), "query")
        terms = query_terms(query)
        records = sorted(ctx.adapter.records, key=lambda r: (-len(terms & query_terms(r["title"] + " " + r["abstract"])), r["id"]))[:5]
        event = {"action": "search", "query": query, "records": records}
    elif raw.get("action") == "read":
        ids = raw.get("source_ids")
        sources = {r["id"]: r for r in ctx.adapter.records}
        if not isinstance(ids, list) or any(not isinstance(i, str) or i not in sources for i in ids):
            raise ValueError("Unknown frozen source ID")
        event = {"action": "read", "records": [sources[i] for i in ids]}
    else:
        raise ValueError("Invalid evidence action")
    ctx.emit("tool", event)
    return event


def run(ctx, config=None):
    cfg = {**DEFAULTS, **(config or {})}
    positive(cfg, "rounds", "inner_steps")
    number(cfg["threshold"], 0, 100, "threshold")
    if cfg["memory"] not in ("separate", "shared", "single"):
        raise ValueError("Unknown memory architecture")
    history = {"generator": [], "evaluator": []}
    shared_memory = []
    proposal = None
    feedback = None
    assessments = []
    for outer in range(cfg["rounds"]):
        for role in ("generator", "evaluator"):
            memory = history[role] if cfg["memory"] == "separate" else shared_memory
            completed = False
            for _ in range(cfg["inner_steps"]):
                if role == "generator":
                    instruction = ("Act as the BioVerge hypothesis generator. Propose a new hypothesis or revise it "
                        "using the evaluator feedback. " + TOOLS + " For a proposal return JSON "
                        "{action: propose, hypothesis: a hypothesis object obeying this contract}:\n" + ctx.adapter.card_prompt("revise"))
                else:
                    instruction = ("Act as the BioVerge hypothesis evaluator. Check novelty relative to the supplied "
                        "sources and scientific plausibility, applying all shared criteria. " + TOOLS +
                        " For an assessment return JSON {action: assess, is_new: true|false, score: number from 0 to 100, "
                        "feedback: specific critique and suggested improvements}. is_new only means no prior match "
                        "was found in this frozen corpus, not worldwide novelty.")
                if cfg["memory"] == "single":
                    instruction = ("You are one BioVerge agent alternating generation and evaluation, with one chronological memory. "
                                   f"Your current phase is {role}. " + instruction)
                raw = ctx.call("bioverge:single" if cfg["memory"] == "single" else "bioverge:" + role, instruction, {"proposal": ctx.views([proposal])[0] if proposal else None,
                    "feedback": feedback, "memory": memory, "round": outer + 1,
                    "phase": role,
                    "threshold": cfg["threshold"], "architecture": cfg["memory"]})
                if raw.get("action") in ("search", "read"):
                    observation = tool(ctx, raw)
                    history[role].append(observation)
                    shared_memory.append({"role": role, **observation})
                    memory = history[role] if cfg["memory"] == "separate" else shared_memory
                    continue
                if role == "generator" and raw.get("action") == "propose":
                    proposal = ctx.add(ctx.adapter.validate(raw["hypothesis"]), [proposal] if proposal else [], "bioverge_revise")
                    history[role].append({"proposal": ctx.views([proposal])[0]})
                    shared_memory.append({"role": role, "proposal": ctx.views([proposal])[0]})
                elif role == "evaluator" and raw.get("action") == "assess":
                    if type(raw.get("is_new")) is not bool:
                        raise ValueError("is_new must be boolean")
                    assessment = {"candidate_id": proposal, "is_new": raw["is_new"],
                        "score": number(raw.get("score"), 0, 100, "score"),
                        "feedback": nonempty(raw.get("feedback"), "feedback")}
                    assessments.append(assessment)
                    feedback = assessment["feedback"]
                    history[role].append(assessment)
                    shared_memory.append({"role": role, **assessment})
                    ctx.archive[proposal]["assessment"] = assessment
                    ctx.select(proposal, "latest evaluated BioVerge proposal")
                else:
                    raise ValueError("Unexpected BioVerge action for this role")
                completed = True
                break
            if not completed:
                raise ValueError(f"BioVerge {role} exceeded inner_steps without a final action")
        if assessments[-1]["is_new"] and assessments[-1]["score"] >= cfg["threshold"]:
            return {"config": cfg, "assessments": assessments, "stop_reason": "threshold"}
    return {"config": cfg, "assessments": assessments, "stop_reason": "round_limit"}
