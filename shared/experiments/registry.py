"""Explicit method names, task adapters and reproduction labels."""
from importlib import import_module

METHODS = {
    "direct": ("baselines.direct.search", "baselines.direct.adapters.hypoevolve", "Direct/controlled-v1"),
    "generate_rank": ("baselines.generate_rank.search", "baselines.generate_rank.adapters.hypoevolve", "Generate-Rank/controlled-v1"),
    "tree_of_thoughts": ("baselines.tree_of_thoughts.search", "baselines.tree_of_thoughts.adapters.hypoevolve", "ToT/BFS-controlled-v1"),
    "bioverge": ("BioVerge.code.search", "BioVerge.code.adapters.hypoevolve", "BioVerge/frozen-evidence-adaptation-v1"),
    "moose_chem": ("MOOSE-Chem.code.search", "MOOSE-Chem.code.adapters.hypoevolve", "MOOSE-Chem/frozen-evidence-adaptation-v1"),
    "hypoevolve": ("HypoEvolve.code.search", "HypoEvolve.code.adapters.hypoevolve", "HypoEvolve/paper-reimplementation-v1"),
    "co_scientist": ("Co-Scientist.code.search", "Co-Scientist.code.adapters.hypoevolve", "Co-Scientist/six-role-mechanism-v1"),
    "cycleresearcher": ("CycleResearcher.code.search", "CycleResearcher.code.adapters.hypoevolve", "CycleResearcher-inspired/general-llm-controlled-v1"),
    "evodiverse": ("EvoDiverse.code.controlled", "EvoDiverse.code.adapters.hypoevolve", "EvoDiverse-inspired/card-search-controlled-v1"),
}


def load(method, task="hypoevolve"):
    if task != "hypoevolve":
        raise ValueError("Only the HypoEvolve task adapter is registered in this release")
    algorithm, adapter, label = METHODS[method]
    return import_module(algorithm), import_module(adapter).create, label
