"""Timeline of quad modules flagged BAD_DURING_MASKING_UNMASKING.

x-axis: date the module was moved to Graveyard (last such stage entry); if it
never reached Graveyard, the date of its latest PARYLENE_* stage entry.
y-axis: module cluster.

Output: output/yield/bad_during_masking_unmasking_timeline.png
"""

from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from itkprod.grading import (
    SHORT,
    VENDOR_COLORS,
    add_source_note,
    load_quads,
    vendor,
)
from itkprod.paths import study_output

OUTPUT = study_output(__file__)  # output/yield/<this folder>/

FLAG = "BAD_DURING_MASKING_UNMASKING"


def _has_flag(flags) -> bool:
    try:
        return FLAG in list(flags)
    except TypeError:
        return False


def _event_date(stages) -> tuple[pd.Timestamp, str]:
    """(date, kind): last Graveyard entry, else latest PARYLENE_* entry."""
    gv = par = None
    try:
        for e in stages:
            code = e.get("code", "")
            if code == "MODULE/GRAVEYARD":
                gv = e["dateTime"]
            elif code.startswith("MODULE/PARYLENE_"):
                par = e["dateTime"]
    except TypeError:
        pass
    if gv is not None:
        return pd.to_datetime(gv, utc=True), "Moved to Graveyard"
    if par is not None:
        return pd.to_datetime(par, utc=True), "Latest parylene stage"
    return pd.NaT, "No date"


def main() -> None:
    _, all_quads = load_quads()
    flagged = all_quads[all_quads["MODULE.flags"].apply(_has_flag)].copy()
    ev = flagged["MODULE.stages"].apply(_event_date)
    flagged["_date"] = [e[0] for e in ev]
    flagged["_kind"] = [e[1] for e in ev]
    print(f"Quad modules with {FLAG}: {len(flagged)}")
    print(flagged["MODULE.currentStage_code"].value_counts().to_string())
    print(flagged["_kind"].value_counts().to_string())
    flagged = flagged.dropna(subset=["_date"])

    clusters = [c for c in SHORT if c in set(all_quads["MODULE.cluster_code"])]
    ypos = {c: i for i, c in enumerate(clusters)}
    counts = flagged["MODULE.cluster_code"].value_counts()
    print(counts.to_string())

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=(14, 7), constrained_layout=True)
    rng = np.random.default_rng(0)
    styles = {"Moved to Graveyard": ("#555555", "o"), "Latest parylene stage": ("#E07B00", "D")}
    for kind, (color, marker) in styles.items():
        sub = flagged[flagged["_kind"] == kind]
        y = sub["MODULE.cluster_code"].map(ypos) + rng.uniform(-0.2, 0.2, len(sub))
        ax.scatter(sub["_date"].dt.tz_localize(None), y, s=90, alpha=0.7,
                   color=color, marker=marker, edgecolor="white", label=f"{kind} ({len(sub)})")
    ax.set_yticks(range(len(clusters)))
    ax.set_yticklabels([f"{SHORT[c].replace('_', ' ')}  (n={counts.get(c, 0)})" for c in clusters])
    ax.set_ylim(-0.6, len(clusters) - 0.4)
    ax.invert_yaxis()
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    plt.setp(ax.get_xticklabels(), rotation=45, ha="right")
    ax.set_xlabel("Date moved to Graveyard (or latest parylene stage)")
    ax.set_title(f"{FLAG} — {len(flagged)} quad modules")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.3), ncol=2, frameon=False)
    add_source_note(fig)
    out = f"{OUTPUT}/bad_during_masking_unmasking_timeline.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")

    # --- Version 2: coloured by hybridisation vendor ---
    flagged["_vendor"] = flagged["BARE_MODULE_0.batch_number"].apply(vendor)
    fig, ax = plt.subplots(figsize=(14, 7), constrained_layout=True)
    rng = np.random.default_rng(0)
    for v, sub in flagged.groupby("_vendor"):
        y = sub["MODULE.cluster_code"].map(ypos) + rng.uniform(-0.2, 0.2, len(sub))
        ax.scatter(sub["_date"].dt.tz_localize(None), y, s=90, alpha=0.8,
                   color=VENDOR_COLORS.get(v, "#888888"), edgecolor="white",
                   label=f"{v} ({len(sub)})")
    _style_axes(ax, clusters, counts, ypos)
    ax.set_title(f"{FLAG} — by hybridisation vendor")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.3), ncol=4, frameon=False)
    add_source_note(fig)
    out = f"{OUTPUT}/bad_during_masking_unmasking_timeline_by_vendor.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")
    print(pd.crosstab(flagged["MODULE.cluster_code"].map(SHORT), flagged["_vendor"]).to_string())

    # --- Version 3: month x cluster heatmap of module counts ---
    months = pd.period_range(flagged["_date"].min().tz_localize(None).to_period("M"),
                             flagged["_date"].max().tz_localize(None).to_period("M"), freq="M")
    mat = np.zeros((len(clusters), len(months)), dtype=int)
    mon = flagged["_date"].dt.tz_localize(None).dt.to_period("M")
    for c, m in zip(flagged["MODULE.cluster_code"], mon):
        mat[ypos[c], months.get_loc(m)] += 1
    fig, ax = plt.subplots(figsize=(14, 7), constrained_layout=True)
    im = ax.imshow(mat, aspect="auto", cmap="YlOrRd", vmin=0)
    for i in range(mat.shape[0]):
        for j in range(mat.shape[1]):
            if mat[i, j]:
                ax.text(j, i, mat[i, j], ha="center", va="center",
                        color="white" if mat[i, j] > mat.max() * 0.6 else "black")
    ax.set_xticks(range(len(months)))
    ax.set_xticklabels([m.strftime("%b %y") for m in months], rotation=45, ha="right")
    ax.set_yticks(range(len(clusters)))
    ax.set_yticklabels([f"{SHORT[c].replace('_', ' ')}  (n={counts.get(c, 0)})" for c in clusters])
    ax.grid(False)
    fig.colorbar(im, ax=ax, label="Number of modules")
    ax.set_xlabel("Month moved to Graveyard (or latest parylene stage)")
    ax.set_title(f"{FLAG} — modules per month")
    add_source_note(fig)
    out = f"{OUTPUT}/bad_during_masking_unmasking_monthly_heatmap.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def _style_axes(ax, clusters, counts, ypos) -> None:
    ax.set_yticks(range(len(clusters)))
    ax.set_yticklabels([f"{SHORT[c].replace('_', ' ')}  (n={counts.get(c, 0)})" for c in clusters])
    ax.set_ylim(-0.6, len(clusters) - 0.4)
    ax.invert_yaxis()
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    plt.setp(ax.get_xticklabels(), rotation=45, ha="right")
    ax.set_xlabel("Date moved to Graveyard (or latest parylene stage)")


if __name__ == "__main__":
    main()
