"""Horizontal bar chart of BAD_* flags on quad modules, per cluster plus all
quad modules combined.

Each flag's bar is stacked by the module's current stage: Final Cold (not
Unhappy/Graveyard) / Unhappy Complete (reached Final Cold) / Unhappy Incomplete
(removed before completing Final Cold) / Graveyard.

Output:
  output/yield/bad_flags_<cluster>.png
  output/yield/bad_flags_all_clusters.png
"""

from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import pandas as pd
import seaborn as sns

from itkprod.grading import (
    FC_DATE_COL,
    FC_STAGES,
    FC_UG_COLORS,
    SHORT,
    UG_STAGES,
    add_source_note,
    load_quads,
)
from itkprod.paths import study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

STAGE_KEYS = ("fc", "unhappy_complete", "unhappy_incomplete", "graveyard")


def tally_bad_flags_by_stage(grp: pd.DataFrame) -> dict[str, dict[str, int]]:
    """Return {flag: {stage_key: n}} (keys in STAGE_KEYS) — counts of BAD_*
    flags in MODULE.flags, split by the module's current stage. Unhappy is split
    into Complete / Incomplete by whether a FINAL_COLD E_SUMMARY date exists."""
    stage = grp["MODULE.currentStage_code"]
    is_fc = stage.isin(FC_STAGES) & ~stage.isin(UG_STAGES)
    is_uh = stage == "MODULE/UNHAPPY"
    has_fc = pd.to_datetime(grp[FC_DATE_COL], utc=True, errors="coerce").notna()
    is_uhc = is_uh & has_fc
    is_uhi = is_uh & ~has_fc
    is_gr = stage == "MODULE/GRAVEYARD"

    counts: dict[str, dict[str, int]] = {}
    for flags, fc, uhc, uhi, gr in zip(grp["MODULE.flags"], is_fc, is_uhc, is_uhi, is_gr):
        stage_key = (
            "fc" if fc else "unhappy_complete" if uhc
            else "unhappy_incomplete" if uhi else "graveyard" if gr else None
        )
        if stage_key is None:
            continue
        try:
            for flag in flags:
                if "BAD" in flag:
                    counts.setdefault(flag, dict.fromkeys(STAGE_KEYS, 0))
                    counts[flag][stage_key] += 1
        except TypeError:
            pass
    return counts


def plot_bad_flags(title: str, grp: pd.DataFrame) -> plt.Figure | None:
    """Return a Figure with a horizontal bar chart of BAD_* flag counts, each bar
    stacked by Final Cold (not UG) / Unhappy Complete / Unhappy Incomplete / Graveyard, or None if no flags."""
    n_total = len(grp)
    counts = tally_bad_flags_by_stage(grp)
    if not counts:
        return None

    flags = sorted(counts, key=lambda f: sum(counts[f].values()))
    fc = [counts[f]["fc"] for f in flags]
    uhc = [counts[f]["unhappy_complete"] for f in flags]
    uhi = [counts[f]["unhappy_incomplete"] for f in flags]
    gr = [counts[f]["graveyard"] for f in flags]
    left_uhc = fc
    left_uhi = [a + b for a, b in zip(fc, uhc)]
    left_gr = [a + b for a, b in zip(left_uhi, uhi)]
    totals = [a + b for a, b in zip(left_gr, gr)]

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(
        figsize=(10, max(4, 0.45 * len(flags))), constrained_layout=True
    )
    fig.suptitle(f"{title}  (n={n_total} modules)")

    bars = ax.barh(flags, fc, color=FC_UG_COLORS["fc"], alpha=0.85, label="Final Cold")
    ax.barh(flags, uhc, left=left_uhc, color=FC_UG_COLORS["unhappy_complete"], alpha=0.85, label="Unhappy Complete")
    ax.barh(flags, uhi, left=left_uhi, color=FC_UG_COLORS["unhappy_incomplete"], alpha=0.85, label="Unhappy Incomplete")
    ax.barh(flags, gr, left=left_gr, color=FC_UG_COLORS["graveyard"], alpha=0.85, label="Graveyard")

    for bar, total in zip(bars, totals):
        frac = 100 * total / n_total
        ax.text(
            total + max(totals) * 0.02, bar.get_y() + bar.get_height() / 2,
            f"{total}  ({frac:.1f}%)", va="center", ha="left", fontsize=10,
        )

    ax.set_xlabel("Number of modules")
    ax.xaxis.set_major_locator(mticker.MaxNLocator(integer=True))
    ax.set_xlim(right=max(totals) * 1.35)
    ax.grid(axis="x", linestyle="--", linewidth=0.6, alpha=0.5)
    ax.yaxis.grid(False)
    ax.set_axisbelow(True)
    ax.legend(loc="lower right", framealpha=0.85)
    return fig


def save_bad_flags_fig(slug: str, display_name: str, grp: pd.DataFrame) -> None:
    fig = plot_bad_flags(f"{display_name} — BAD flags", grp)
    if fig is None:
        return
    out = f"{OUTPUT}/bad_flags_{slug}.png"
    add_source_note(fig)
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def main() -> None:
    denom, _ = load_quads()

    for cluster in sorted(SHORT.keys()):
        grp   = denom[denom["MODULE.cluster_code"] == cluster]
        short = SHORT.get(cluster, cluster.replace("PIXEL_MODULE_", ""))
        save_bad_flags_fig(short, short.replace("_", " "), grp)

    save_bad_flags_fig("all_clusters", "All clusters", denom)


if __name__ == "__main__":
    main()
