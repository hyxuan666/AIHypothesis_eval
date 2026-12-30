"""Optional exportable figures; use only completed, fully evaluated real pools."""
import argparse
import csv
from pathlib import Path


def plot_pilot(root):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    root = Path(root)
    with (root / "evaluation/method_summary.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r.get("execution_mode") == "live"]
    cohorts = list(dict.fromkeys(r["cohort"] for r in rows if "initial_failure" not in r["cohort"]))
    labels = {"direct": "Direct", "generate_rank": "Gen-Rank", "bioverge": "BioVerge", "hypoevolve": "HypoEvolve",
              "evodiverse": "EvoDiverse", "co_scientist": "Co-Scientist", "cycleresearcher": "CycleResearcher",
              "moose_chem": "MOOSE", "tree_of_thoughts": "ToT"}
    fig, axes = plt.subplots(len(cohorts), 2, figsize=(15, 4.3 * len(cohorts)), squeeze=False, constrained_layout=True)
    for i, cohort in enumerate(cohorts):
        for j, task in enumerate(("C003", "C020")):
            ax = axes[i, j]
            subset = [r for r in rows if r["cohort"] == cohort and r["task_id"] == task]
            for x, row in enumerate(subset):
                chosen, best = row.get("selected_mechanism_quality"), row.get("pool_best_mechanism_quality")
                if chosen and best:
                    ax.plot([x, x], [float(chosen), float(best)], color="#9daebd", lw=3, zorder=1)
                    ax.scatter(x - .06, float(chosen), color="#2468b4", label="Selected" if x == 0 else None, s=55)
                    ax.scatter(x + .06, float(best), color="#cf7c13", marker="D", label="Pool best" if x == 0 else None, s=40)
                else:
                    label = "failed run" if row.get("status") != "complete" else "incomplete evaluation"
                    ax.text(x, .15, label, rotation=90, color="#8b4040", ha="center", va="bottom", fontsize=8)
            ax.set_xticks(range(len(subset)), [labels.get(r["method"], r["method"]) for r in subset], rotation=35, ha="right")
            ax.set_xlim(-.6, max(.6, len(subset) - .4))
            ax.set_ylim(0, 5.2)
            ax.set_ylabel("Mechanism quality (0-5)")
            ax.set_title(cohort + " / " + task)
            ax.grid(axis="y", alpha=.2)
    handles, legend_labels = next(((ax.get_legend_handles_labels()) for ax in axes.flat if ax.get_legend_handles_labels()[0]), ([], []))
    if handles:
        fig.legend(handles, legend_labels, loc="outside upper center", ncol=2, frameon=False)
    for suffix in ("png", "svg"):
        fig.savefig(root / "reports" / ("mechanism_quality." + suffix), dpi=170, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    plot_pilot(cli.parse_args().root)
