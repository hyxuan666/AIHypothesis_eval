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

# Author task criteria without the comparison agent's identity or output command.
# These exact criteria, including the counterexamples, are shared by EVERY role.
ASSESSMENT_CRITERIA = COMPARISON.split("\n\n", 1)[1].split("\n\nRespond in exactly this format:", 1)[0]

GUIDANCE_VERSION = "hypoevolve-author-guidance-v4-primary-target"
CITATION_CONTRACT_VERSION = "exact-quote-title-first-v1"
GUIDANCE_SOURCE = {
    "paper": "arxiv:2609.15938v1",
    "url": "https://arxiv.org/html/2609.15938v1",
    "templates": "Appendix D.1-D.4; author TeX sections/8_appendix.tex",
    "operators": "Section 3.1; author TeX sections/3_method.tex",
    "code_status": "Cancer-experiment official code has not been obtained.",
    "unpublished_values": ["preferences", "articles_with_reasoning"],
}

# Shared project safeguards, not additional author-published preferences.
PREFERENCES = """Prefer cancer-specific dependencies or drivers, target evidence in the named cancer,
and concrete falsifiable predictions with a comparator and a refuting observation.
Distinguish established observations from the proposed mechanism and its assumptions.
Generic cytotoxicity and mechanisms applying equally to all cancers are insufficient.
Assess novelty only relative to the supplied sources; absence of a match is not proof
of global novelty. Do not invent citations or completed experiments."""

CANDIDATE_DESCRIPTION = """The research product is ONE drug-repurposing hypothesis for the specified
cancer. Its six author-defined fields are TITLE (concise descriptive title), SUMMARY
(one sentence), HYPOTHESIS (clear statement in 2-3 sentences), RATIONALE (mechanisms,
literature evidence and testability), FINAL DRUG and CANCER TYPE (TCGA code).
These describe the candidate being generated or assessed; they are not a response
format for every role. Each role must follow only its own response contract."""

GENERATION_GUIDANCE = """Formulate a novel, robust drug-repurposing hypothesis using the shared goal,
literature and criteria. Explain how the chosen drug's mechanism connects to a
dependency, driver or pathway of the named cancer, and give a falsifiable prediction.
Use only candidate context actually supplied to this call. Return one allowed drug
for the same cancer. Do not introduce a multi-drug treatment."""

ASSESSMENT_GUIDANCE = """Assess the supplied scientific content using the shared author criteria:
cancer specificity, evidence implicating the proposed target, and falsifiability.
Consider whether the proposed drug and its rationale actually address that dependency.
Apply these same criteria in this role's existing scale or comparison format. Assess
what is supplied; do not supply missing evidence or rewrite the candidate as if it
had already satisfied the criteria."""

SINGLE_REVIEW_GUIDANCE = """Interpret task_fit as answering this cancer's drug-repurposing goal, including
specificity rather than only a valid drug name. Interpret mechanistic_coherence as
the coherence of the proposed drug action, target/pathway and cancer dependency in
the rationale. Interpret testability as a concrete falsifiable prediction, and
evidence_support as supplied evidence for the stated premises and target involvement
in this cancer. Keep the role's existing score range and missing-evidence rules."""

MOOSE_REVIEW_GUIDANCE = """Interpret validity through the proposed mechanism and target evidence;
significance through addressing this cancer-specific research goal; potential through
whether the proposal can be developed into a concrete testable hypothesis. Novelty
has the same supplied-source scope as in the shared task guidance. Keep the existing
four dimensions and scale; do not add an efficacy claim or an external score."""

NOVELTY_GUIDANCE = """Where this method checks novelty, assess whether a supplied source already makes
substantially the same drug-repurposing claim for this cancer and mechanism. An
established premise, target observation or drug action alone is not the full proposal.
No matching supplied source establishes only corpus-relative novelty, not global novelty."""

REFINEMENT_GUIDANCE = """Develop the supplied proposal using its feedback. Preserve useful mechanistic
content and address weaknesses in cancer specificity, target evidence or falsifiability.
Recheck the drug-mechanism connection if changing the intervention or an assumption.
Do not merely expand the wording or claim that a suggested experiment was completed."""

RECOMBINATION_GUIDANCE = """Integrate compatible mechanisms or evidence from the supplied parents into
one coherent drug-repurposing explanation, addressing their supplied weaknesses.
The result still selects ONE allowed drug for the same cancer; parents are sources
of useful premises, not a request for combination drug therapy."""

INSPIRATION_GUIDANCE = """Use the supplied parents as inspiration for a different explanation aligned
with the same cancer goal. Develop an analogous principle rather than merely joining
their wording. Connect the resulting mechanism to one allowed drug and a falsifiable
prediction. Do not assume evidence for one parent proves the new proposal."""

DRUG_SUBSTITUTION_GUIDANCE = """Change the proposed compound to another name in the allowed vocabulary while
retaining the mechanistic argument, as in the author's drug-substitution operator.
Check that the replacement drug can plausibly act through that argument; changing
the drug name alone does not supply target evidence or establish efficacy."""

GROUNDING_GUIDANCE = """Improve the supplied proposal's rationale using the frozen literature. Check
which premises and target observations are supported in the named cancer, and qualify
unsupported steps. Preserve a single-drug proposal and do not invent new source facts."""

COHERENCE_GUIDANCE = """Improve coherence between the selected drug, the proposed target/pathway and
the cancer-specific dependency. Preserve compatible parts of the explanation and
make its assumptions explicit within the supplied evidence and same research goal."""

SIMPLIFICATION_GUIDANCE = """Make the supplied single-drug hypothesis clearer and easier to test. Retain
the essential cancer-specific mechanism and target rationale, and state a concrete
falsifiable prediction. Simplification must not omit a necessary causal premise."""

SCREENING_GUIDANCE = """Select inspirations that can inform the shared cancer-specific goal: target
involvement, a relevant dependency or driver, a mechanistic connection, or a testable
prediction. Judge the actual source content and its applicability, including any
supplied parent. Select only within screening_window; the complete frozen corpus
remains common context. Do not generate or select a final drug hypothesis in this role."""

PROXIMITY_GUIDANCE = """Assess similarity of the supplied scientific proposals by their drug action,
target/pathway, cancer dependency and mechanistic assumptions. This role measures
proximity; it does not score quality, decide a winner or propose a replacement."""

CARD_SCHEMA = """Return a JSON object with TITLE, SUMMARY, HYPOTHESIS, RATIONALE,
FINAL DRUG, CANCER TYPE, MECHANISM, PREDICTION (all eight fields must be nonempty
strings, not arrays or objects). MECHANISM describes causal steps in text;
PREDICTION describes a comparison, expected observation and a possible refutation.
PRIMARY_TARGET (a nonempty string naming the most important DIRECT drug target in
this hypothesis; use a standard gene symbol when justified, MULTI_TARGET only for
inseparable co-primary targets listed in TARGETS, or UNSPECIFIED when unknown).
Do not invent a target to fill this field. A downstream pathway is not automatically
a direct drug target. Do not choose a primary target merely because it is first in
TARGETS. TARGETS (a nonempty array of proposed target genes or explicitly named pathways),
and support (an array of {source_id, claim, quote}). FINAL DRUG must exactly match
one allowed name; CANCER TYPE must exactly match task.tcga. Copy each short quote
verbatim from its source title or abstract; use supplied source IDs only. Cite
premises rather than claim the source proves the full new hypothesis. If evidence
is unavailable or irrelevant, use support: []. Additional fields make the six
published fields machine-checkable; they add no task facts. SUMMARY is one sentence;
HYPOTHESIS is a clear statement in 2-3 sentences; RATIONALE explains mechanisms,
literature evidence and testability. For support[].quote, prefer copying one complete
source title character-for-character. An abstract quote must be one contiguous
verbatim excerpt. Do not paraphrase, translate, join separate passages, add ellipses
or change punctuation inside quote; put your interpretation in support[].claim.
If you cannot provide an exact quote, omit that support item. Return JSON only."""
