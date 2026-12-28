"""Core templates transcribed from arXiv:2609.15938v1, Appendix Prompt Templates.

Source: the author's TeX, sections/8_appendix.tex. Formatting only is normalized.
The public drug-list template is abbreviated; the frozen local vocabulary replaces it.
Placeholder values (preferences, literature analysis) are project adaptations, not
published verbatim prompt values. See implementation.md for the adaptation boundary.
"""

GENERATION = """You are an expert tasked with formulating a novel and robust hypothesis to address the following objective. You have conducted a thorough review of relevant literature and developed a logical framework for addressing the objective.

Goal: {goal}

Criteria for a strong hypothesis: {preferences}

Literature review and analytical rationale: {articles_with_reasoning}

Required Output Format:
TITLE: [A concise, descriptive title]
SUMMARY: [Single-sentence summary]
HYPOTHESIS: [Clear statement in 2-3 sentences]
RATIONALE: [Detailed explanation including key mechanisms, evidence from literature, and testability]
FINAL DRUG: [Drug name]
CANCER TYPE: [TCGA cancer type]"""

COMPARISON = """Compare two drug repurposing hypotheses for the SAME cancer type and pick the stronger one.

A stronger hypothesis is one whose proposed drug acts on a dependency that is SPECIFIC to this cancer type, a lineage-defining oncogene, a mutated or amplified driver, or a pathway this tumour type is selectively addicted to.

Judge on:
1. Specificity. Would this drug plausibly work better in THIS cancer than in an arbitrary other cancer? A mechanism that applies equally to every tumour type is WEAKER, not stronger, because it does not explain why this cancer was chosen.
2. Target evidence. Is the named target actually implicated in this cancer type?
3. Testability. Does the hypothesis make a concrete, falsifiable prediction?

Explicitly DO NOT reward: generic cytotoxicity, broadly pleiotropic agents, or mechanisms that reduce to "this pathway matters in cancer generally".

Respond in exactly this format:
REASONING: <one to three sentences explaining your choice>
CONFIDENCE: <HIGH | MEDIUM | LOW>
WINNER=<A | B | TIE>"""

COMBINATION = """You are synthesizing a unified hypothesis from multiple parent hypotheses.
Goal: {goal}
Parent hypotheses: {hypotheses}
Review feedback: {reviews}
Instructions: Integrate the strongest aspects from each parent into a coherent unified hypothesis. Preserve beneficial mechanisms while addressing identified weaknesses. The offspring should be superior to any individual parent."""

OUT_OF_BOX = """You are generating a novel hypothesis inspired by but distinct from provided concepts.
Goal: {goal}
Inspiration (use analogy, not replication): {hypotheses}
Instructions:
1. Identify promising avenues for exploration
2. Develop a detailed, original hypothesis leveraging analogous principles
3. This should not be a mere aggregation of existing methods; think out-of-the-box"""

# The same substantive task instructions are included in EVERY role's prompt.
# Pairwise formatting is replaced by JSON by the transport contract, not by an LLM.
PREFERENCES = """Prefer cancer-specific dependencies or drivers, target evidence in the named cancer,
and concrete falsifiable predictions with a comparator and a refuting observation.
Distinguish established observations from the proposed mechanism and its assumptions.
Generic cytotoxicity and mechanisms applying equally to all cancers are insufficient.
Assess novelty only relative to the supplied sources; absence of a match is not proof
of global novelty. Do not invent citations or completed experiments."""

CARD_SCHEMA = """Return a JSON object with TITLE, SUMMARY, HYPOTHESIS, RATIONALE,
FINAL DRUG, CANCER TYPE (all nonempty strings), MECHANISM (causal steps),
PREDICTION (comparison, expected observation and a possible refutation),
TARGETS (a nonempty array of proposed target genes or explicitly named pathways),
and support (an array of {source_id, claim, quote}). FINAL DRUG must exactly match
one allowed name; CANCER TYPE must exactly match task.tcga. Copy each short quote
verbatim from its source title or abstract; use supplied source IDs only. Cite
premises rather than claim the source proves the full new hypothesis. If evidence
is unavailable or irrelevant, use support: []. Additional fields make the six
published fields machine-checkable; they add no task facts. Return JSON only."""
