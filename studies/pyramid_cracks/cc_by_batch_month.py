"""Chips with at least n disabled core columns (n = 2, 3, 4), by bare-module batch and by month of assembly x
cluster. Same chip table as cc_per_chip.py (production quads as filter_components, disabled CCs at the warm test: Final Warm, else Initial Warm).

Outputs (output/pyramid_cracks/):
- cc_ge{2,3,4}_by_batch.png: batches on x, grouped by series (Advafab HPK, Advafab Micron150, Advafab V2
  qualification, HPK in-kind, HPK CERN order, IZM) and ordered by batch number; top = number of chips with >= n
  disabled CCs, bottom = % of the batch's chips (batches differ ~10x in size).
- cc_ge{2,3,4}_month_cluster.png: % of the chips assembled in each month (MODULE.cts) x cluster (module site ->
  cluster) with >= n disabled CCs; cells with < MIN_CELL chips are greyed out; row labels give the cluster rate.
- cc_by_batch.csv: per batch, chips and chips with >= 2 / 3 / 4.

Run: PYTHONPATH=src python3 studies/pyramid_cracks/cc_by_batch_month.py
"""
import re

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from cc_per_chip import CC_DESC, NO_BATCH, OUTPUT, load

NS = (2, 3, 4)
MIN_CELL = 20   # chips (5 modules): smaller month x cluster cells get no rate
# series in display order: (key, label prefix, regex on the batch name, colour)
SERIES = [
    ("adv_hpk", "Adv-HPK", r"^Advafab HPK", "#257de0"),
    ("adv_m150", "Adv-M150", r"^Advafab Micron150", "#00b894"),
    ("adv_v2", "Adv-V2 qual", r"^Advafab V2", "#7a5195"),
    ("hpk_ik", "HPK in-kind", r"^HPK-HPK in-kind", "#f47230"),
    ("hpk_cern", "HPK CERN", r"^HPK-HPK CERN", "#f2a600"),
    ("izm", "IZM", r"^IZM", "#008a17"),
    ("none", "no batch", re.escape(NO_BATCH), "#8a8f98"),
]
CLUSTERS = ["Japan", "France", "Germany_BMBF", "Germany_MPI", "UK", "Italy", "USA", "CERN"]


def batch_key(name: str) -> tuple[int, float, str, str]:
    """(series index, batch number, short label, colour) for one batch name."""
    for k, (_, label, rx, color) in enumerate(SERIES):
        if re.search(rx, name):
            m = re.search(r"batch\s+([\d.]+)", name)
            num = float(m.group(1)) if m else -1.0
            short = label if num < 0 else f"{label} {m.group(1)}"
            return k, num, short, color
    return len(SERIES), -1.0, name[:20], "#8a8f98"


def by_batch(chips: pd.DataFrame) -> pd.DataFrame:
    t = chips.groupby("batch").agg(chips=("cc", "size"), **{f"ge{n}": ("cc", lambda x, n=n: int((x >= n).sum()))
                                                           for n in NS})
    keys = {b: batch_key(b) for b in t.index}
    t["series"] = [keys[b][0] for b in t.index]
    t["num"] = [keys[b][1] for b in t.index]
    t["label"] = [keys[b][2] for b in t.index]
    t["color"] = [keys[b][3] for b in t.index]
    return t.sort_values(["series", "num"])


def plot_batches(t: pd.DataFrame, n: int, overall: float) -> None:
    x = np.arange(len(t))
    fig, (ax, ax2) = plt.subplots(2, 1, figsize=(20, 8), sharex=True, gridspec_kw={"height_ratios": [1.3, 1]})
    k = t[f"ge{n}"].values
    pct = 100 * k / t["chips"].values
    ax.bar(x, k, 0.8, color=t["color"].values)
    ax.set_ylim(0, k.max() * 1.15 + 1)
    ax2.bar(x, pct, 0.8, color=t["color"].values)
    ax2.axhline(overall, color="#333", lw=1, ls=":")
    ax2.text(len(t) - 0.5, overall, f" all chips {overall:.1f}%", va="bottom", ha="right", fontsize=8, color="#333")
    # small batches: hatch the % bar so a 1-of-40 spike is not over-read
    for xi, (c, p) in enumerate(zip(t["chips"].values, pct)):
        if c < 80 and p > 0:
            ax2.bar(xi, p, 0.8, color="none", edgecolor="white", hatch="///", lw=0)
    ax.set_ylabel(f"chips with ≥ {n} disabled CCs")
    ax2.set_ylabel("% of the batch's chips")
    ax.set_title(f"Chips with at least {n} disabled core columns, by bare-module batch "
                 f"({int(k.sum())} chips of {int(t['chips'].sum())}; {CC_DESC})", fontsize=12, pad=10)
    for a in (ax, ax2):
        a.grid(axis="x", visible=False)
        a.set_xlim(-0.7, len(t) - 0.3)
    # series dividers and names
    for s, g in t.reset_index().groupby("series", sort=True):
        lo, hi = g.index.min(), g.index.max()
        if lo > 0:
            for a in (ax, ax2):
                a.axvline(lo - 0.5, color="#bbb", lw=0.8)
        if hi - lo >= 3:  # narrow series are named by their tick labels only
            ax.text((lo + hi) / 2, 0.97, SERIES[s][1] if s < len(SERIES) else "other",
                    transform=ax.get_xaxis_transform(), ha="center", va="top", fontsize=10, color="#333")
    ax2.set_xticks(x, t["label"].values, rotation=90, fontsize=7)
    ax2.text(0.0, -0.42, "Hatched % bars: batch with < 80 chips measured. Batch size = chips with a disabled-CC count "
             "(4 per module).", transform=ax2.transAxes, fontsize=8, color="#555")
    fig.savefig(OUTPUT / f"cc_ge{n}_by_batch.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def plot_month_cluster(chips: pd.DataFrame, n: int) -> None:
    d = chips.copy()
    d["month"] = pd.to_datetime(d["assembled"]).dt.to_period("M")  # naive UTC
    months = pd.period_range(d["month"].min(), d["month"].max(), freq="M")
    sel = d[d["cc"] >= n]
    cnt = sel.groupby(["cluster", "month"]).size().unstack("month").reindex(index=CLUSTERS, columns=months).fillna(0)
    tot = d.groupby(["cluster", "month"]).size().unstack("month").reindex(index=CLUSTERS, columns=months).fillna(0)
    # drop leading months with nothing assembled anywhere
    first = np.argmax(tot.sum().values > 0)
    cnt, tot = cnt.iloc[:, first:], tot.iloc[:, first:]
    fig, ax = plt.subplots(figsize=(max(10, 0.42 * cnt.shape[1] + 3), 4.8))
    k, n_tot = cnt.values.astype(float), tot.values.astype(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        pct = 100 * k / n_tot
    ok = n_tot >= MIN_CELL
    shown = np.where(ok, pct, np.nan)
    vmax = max(np.nanpercentile(shown, 98), 1) if np.any(ok) else 1   # a few tiny cells must not set the scale
    im = ax.imshow(shown, aspect="auto", cmap="Blues", vmin=0, vmax=vmax, interpolation="none")
    # light grey: some chips assembled, but fewer than MIN_CELL (rate not shown); white: nothing assembled
    ax.imshow(np.where(~ok & (n_tot > 0), 1.0, np.nan), aspect="auto", cmap="Greys", vmin=0, vmax=10,
              interpolation="none")
    for i in range(k.shape[0]):
        for j in range(k.shape[1]):
            if ok[i, j] and k[i, j] > 0:
                ax.text(j, i, f"{pct[i, j]:.0f}" if pct[i, j] >= 9.5 else f"{pct[i, j]:.1f}", ha="center",
                        va="center", fontsize=6.5, color="white" if pct[i, j] > 0.6 * vmax else "#222")
    rates = {c: 100 * cnt.loc[c].sum() / tot.loc[c].sum() if tot.loc[c].sum() else np.nan for c in CLUSTERS}
    ylabels = [f"{c} ({rates[c]:.1f}%)" for c in CLUSTERS]
    ax.set_yticks(range(len(CLUSTERS)), ylabels)
    labels = [m.strftime("%b %y") if (m.month in (1, 4, 7, 10)) else "" for m in cnt.columns]
    ax.set_xticks(range(cnt.shape[1]), labels, rotation=90, fontsize=8)
    ax.set_xticks(np.arange(-0.5, cnt.shape[1]), minor=True)
    ax.set_yticks(np.arange(-0.5, len(CLUSTERS)), minor=True)
    ax.grid(which="minor", color="white", lw=1)
    ax.grid(which="major", visible=False)
    ax.tick_params(which="minor", length=0)
    ax.set_xlabel("month of assembly (MODULE.cts)")
    ax.set_title(f"% of chips with at least {n} disabled core columns, by month of assembly × cluster "
                 f"(production quads, {CC_DESC}; {len(sel)} of {len(d)} chips = {100 * len(sel) / len(d):.1f}%)\n"
                 f"cell = % of the chips assembled that month; blank = 0 or nothing assembled; light grey = fewer than "
                 f"{MIN_CELL} chips ({MIN_CELL // 4} modules); row label = cluster overall", fontsize=10)
    fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01, label="% of chips", extend="max")
    fig.savefig(OUTPUT / f"cc_ge{n}_month_cluster.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    chips, _ = load()
    t = by_batch(chips)
    t.drop(columns=["color"]).to_csv(OUTPUT / "cc_by_batch.csv")
    for n in NS:
        overall = 100 * (chips["cc"] >= n).mean()
        plot_batches(t, n, overall)
        plot_month_cluster(chips, n)
        print(f">= {n} CCs: {(chips.cc >= n).sum()} chips ({overall:.2f}%)")
    print(f"{len(t)} batches, {len(chips)} chips; outputs in {OUTPUT}")


if __name__ == "__main__":
    main()
