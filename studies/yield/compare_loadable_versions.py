"""Compare quad 'Loadable' under upstream module-grading v1.0.0 (1.2% bad pixels,
<= 2 CC/module, OB backside flatness) with 'Loadable 5% bad' (current
graded.parquet: <= 5% bad pixels/chip, no CC in green, <= 2 CC/chip, no OB
flatness).

Both parquets go through the same itkprod.grading.load_quads denominator (FC+ /
Unhappy / Graveyard / Stuck-as-failed, loaded modules completed,
NOTCONSIDEREDINYIELDS dropped).

Output:
  output/yield/loadable_v100_vs_5pct_by_cluster.png
  output/yield/loadable_v100_vs_5pct_by_quarter.png
  output/yield/loadable_v100_vs_5pct_changed_modules.csv
"""

from __future__ import annotations

import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from itkprod.grading import (
    LEGEND_FONTSIZE,
    SHORT,
    STUCK_COL,
    add_source_note,
    load_quads,
)
from itkprod.paths import GRADED_PARQUET, GRADED_V100_PARQUET, study_output

OUTPUT = study_output(__file__)  # output/yield/<this folder>/

CLUSTER_COL = "MODULE.cluster_code"
V100_PARQUET = str(GRADED_V100_PARQUET)
NEW_PARQUET  = str(GRADED_PARQUET)
LOADABLE = "GRADING.GRADE.loadable"
SERIAL = "MODULE.serialNumber"
EL_FAIL = "GRADING.FAILURE.electrical"
NONEL_FAIL = "GRADING.FAILURE.non_electrical"

LABEL_OLD = "Loadable v1.0.0"
LABEL_NEW = "Loadable 5% bad"
COLOR_OLD = "#9e9e9e"
COLOR_NEW = "tab:green"

# Same merge as the cluster yield plot (analyze_quad_yield.YIELD_PLOT_CLUSTER_MERGE).
CLUSTER_MERGE = {"PIXEL_MODULE_CERN_JAPAN": "PIXEL_MODULE_JAPAN"}


def _first_init(stages) -> pd.Timestamp:
    try:
        for e in stages:
            if e.get("code") == "MODULE/INIT":
                return pd.to_datetime(e["dateTime"], utc=True)
    except TypeError:
        pass
    return pd.NaT


def _blockers(blob) -> list[str]:
    """Out-of-range cuts listed in a group failure blob (upstream format)."""
    if not isinstance(blob, str):
        return []
    try:
        d = json.loads(blob)
    except json.JSONDecodeError:
        return []
    if "_status" in d:
        return []
    cuts = list(d.get("out_of_range", {})) + list(d.get("target_extra", {}))
    cuts += [f"missing {c}" for c in d.get("missing", {})]
    return cuts + [k for k in d if k.startswith("MODULE.")]


def load_pair() -> pd.DataFrame:
    """One row per module in either denominator, with loadable under each version."""
    old, _ = load_quads(V100_PARQUET)
    new, _ = load_quads(NEW_PARQUET)
    keep = [SERIAL, CLUSTER_COL, "MODULE.stages", STUCK_COL, LOADABLE, EL_FAIL, NONEL_FAIL]
    m = new[keep].merge(old[[SERIAL, LOADABLE, EL_FAIL, NONEL_FAIL]], on=SERIAL,
                        how="outer", suffixes=("_new", "_old"), indicator=True)
    if (m["_merge"] != "both").any():
        print(f"  note: {int((m['_merge'] != 'both').sum())} modules are in only one denominator")
    m = m[m["_merge"] == "both"].copy()
    m["_old"] = m[f"{LOADABLE}_old"] == 1
    m["_new"] = m[f"{LOADABLE}_new"] == 1
    m["_cluster"] = m[CLUSTER_COL].replace(CLUSTER_MERGE)
    m["_quarter"] = (m["MODULE.stages"].apply(_first_init).dt.tz_localize(None)
                     .dt.to_period("Q").astype(str))
    return m


def summarize(m: pd.DataFrame) -> None:
    n = len(m)
    print(f"Quad denominator (common to both): {n}")
    print(f"  {LABEL_OLD}: {int(m._old.sum())} ({100*m._old.mean():.1f}%)")
    print(f"  {LABEL_NEW}: {int(m._new.sum())} ({100*m._new.mean():.1f}%)")
    print(f"  both {int((m._old & m._new).sum())}, gained {int((~m._old & m._new).sum())}, "
          f"lost {int((m._old & ~m._new).sum())}, neither {int((~m._old & ~m._new).sum())}")

    gained = m[~m._old & m._new]
    reasons: dict[str, int] = {}
    for el, nonel in zip(gained[f"{EL_FAIL}_old"], gained[f"{NONEL_FAIL}_old"]):
        for cut in set(_blockers(el)) | set(_blockers(nonel)):
            reasons[cut] = reasons.get(cut, 0) + 1
    print("\n  What blocked the gained modules under v1.0.0 (inclusive, top 12):")
    for cut, k in sorted(reasons.items(), key=lambda kv: -kv[1])[:12]:
        print(f"    {k:5d}  {cut}")

    lost = m[m._old & ~m._new]
    if len(lost):
        reasons = {}
        for el, nonel, st in zip(lost[f"{EL_FAIL}_new"], lost[f"{NONEL_FAIL}_new"], lost[STUCK_COL]):
            cuts = {"stuck"} if st else set(_blockers(el)) | set(_blockers(nonel))
            for cut in cuts:
                reasons[cut] = reasons.get(cut, 0) + 1
        print("\n  What blocks the lost modules now:")
        for cut, k in sorted(reasons.items(), key=lambda kv: -kv[1])[:8]:
            print(f"    {k:5d}  {cut}")

    out = m[m._old != m._new][[SERIAL, "_cluster", "_quarter", "_old", "_new"]]
    out = out.rename(columns={"_cluster": "cluster", "_quarter": "assembly_quarter",
                              "_old": "loadable_v1.0.0", "_new": "loadable_5pct"})
    out.to_csv(f"{OUTPUT}/loadable_v100_vs_5pct_changed_modules.csv", index=False)


def _style(fig, ax) -> None:
    ax.set_ylim(0, 105)
    ax.set_ylabel("Yield (%)")
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.grid(axis="y", linestyle="--", alpha=0.5)
    ax.xaxis.grid(False)
    ax.text(0.01, 0.97, f"{LABEL_NEW}: up to 5% bad pixels per chip", transform=ax.transAxes,
            ha="left", va="top", fontsize=13, style="italic", color="#333333",
            bbox=dict(boxstyle="round,pad=0.3", facecolor="white", edgecolor="#cccccc", alpha=0.9))
    fig.legend(*ax.get_legend_handles_labels(), loc="outside right center",
               fontsize=LEGEND_FONTSIZE, framealpha=0.85)
    add_source_note(fig)


def plot_by_cluster(m: pd.DataFrame) -> None:
    g = m.groupby("_cluster").agg(n=("_old", "size"), old=("_old", "mean"), new=("_new", "mean"))
    g = g[g.n >= 5].sort_values("new", ascending=False)
    g.loc["ALL"] = [len(m), m._old.mean(), m._new.mean()]
    labels = [SHORT.get(c, c).replace("_", " ") if c != "ALL" else "All clusters" for c in g.index]
    x = np.arange(len(g))
    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=(16, 8), constrained_layout=True)
    fig.suptitle("All Clusters - Quads")
    w = 0.38
    for off, col, lbl, color in ((-w / 2, "old", LABEL_OLD, COLOR_OLD), (w / 2, "new", LABEL_NEW, COLOR_NEW)):
        bars = ax.bar(x + off, 100 * g[col], width=w, color=color, label=lbl)
        for b, v in zip(bars, 100 * g[col]):
            ax.text(b.get_x() + b.get_width() / 2, v + 1, f"{v:.0f}%", ha="center", va="bottom", fontsize=12)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{l}\n(n={int(n)})" for l, n in zip(labels, g.n)], rotation=0, fontsize=13)
    ax.axvline(len(g) - 1.5, color="#888888", linestyle=":", linewidth=1.5)
    _style(fig, ax)
    out = f"{OUTPUT}/loadable_v100_vs_5pct_by_cluster.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")
    print(g.assign(old=(100 * g.old).round(1), new=(100 * g.new).round(1),
                   delta=(100 * (g.new - g.old)).round(1)).to_string())


def plot_by_quarter(m: pd.DataFrame) -> None:
    g = m.groupby("_quarter").agg(n=("_old", "size"), old=("_old", "mean"), new=("_new", "mean"))
    g = g[g.index != "NaT"]
    x = np.arange(len(g))
    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=(16, 8), constrained_layout=True)
    fig.suptitle("All Clusters - Quads")
    for col, lbl, color in (("old", LABEL_OLD, COLOR_OLD), ("new", LABEL_NEW, COLOR_NEW)):
        ax.plot(x, 100 * g[col], color=color, linewidth=2.5, marker="o", markersize=11, label=lbl)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{q.replace('Q', ' Q')}\n(n={int(n)})" for q, n in zip(g.index, g.n)], fontsize=13)
    ax.set_xlabel("Quarter of assembly")
    _style(fig, ax)
    out = f"{OUTPUT}/loadable_v100_vs_5pct_by_quarter.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def main() -> None:
    m = load_pair()
    summarize(m)
    plot_by_cluster(m)
    plot_by_quarter(m)


if __name__ == "__main__":
    main()
