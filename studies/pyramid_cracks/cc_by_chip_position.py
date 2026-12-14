"""Disabled core columns by chip position (E_SUMMARY FE index 1-4) per bare-module batch.

Finding (Dec 2026): on HPK-HPK CERN-order quads, chip 1 carries one disabled CC far more often than chips 2-4
(15-24% of chips in batches #1-8, 24-52% in #9-14, ~4% from #15), at every cluster and mostly already at Initial
Warm, i.e. it comes with the bare module. France reported crack damage on HPK-CERN modules; a fixed-position defect
from bare-module handling would give exactly this. Other series are flat across positions.

Outputs (output/pyramid_cracks/): cc_by_chip_position.png (per batch: % of chip-1 chips with >= 1 disabled CC vs
the mean of chips 2-4), cc_by_chip_position.csv; summary printed.

Run: PYTHONPATH=src:studies/pyramid_cracks python3 studies/pyramid_cracks/cc_by_chip_position.py
"""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from cc_by_batch_month import SERIES, batch_key
from cc_per_chip import CC_DESC, OUTPUT, load

MIN_MODULES = 15        # batches with fewer modules are not plotted
FE1_COLOR, OTHER_COLOR = "#f47230", "#257de0"


def table(chips: pd.DataFrame) -> pd.DataFrame:
    keys = chips["batch"].map(batch_key)
    chips = chips.assign(series=keys.map(lambda k: k[0]), num=keys.map(lambda k: k[1]),
                         label=keys.map(lambda k: k[2]))

    def one(g: pd.DataFrame) -> pd.Series:
        f1, rest = g[g["fe"] == 1], g[g["fe"] != 1]
        new1 = f1[(f1["cc"] >= 1)]
        return pd.Series({"modules": g["sn"].nunique(), "fe1_pct": 100 * (f1["cc"] >= 1).mean(),
                          "fe234_pct": 100 * (rest["cc"] >= 1).mean(),
                          "fe1_at_iw": int((new1["cc_IW"] >= 1).sum()), "fe1_with_iw": int(new1["cc_IW"].notna().sum()),
                          "first_assembled": pd.to_datetime(g["assembled"]).min().strftime("%Y-%m")})

    t = chips.groupby(["series", "num", "label", "batch"]).apply(one, include_groups=False).reset_index()
    return t[t["modules"] >= MIN_MODULES].sort_values(["series", "num"]).reset_index(drop=True)


def plot(t: pd.DataFrame) -> None:
    x = np.arange(len(t))
    fig, ax = plt.subplots(figsize=(20, 5.5))
    ax.plot(x, t["fe1_pct"], "o-", color=FE1_COLOR, lw=1.5, ms=5, label="chip 1 (E_SUMMARY FE 1)")
    ax.plot(x, t["fe234_pct"], "s-", color=OTHER_COLOR, lw=1.5, ms=4, label="chips 2-4 (mean)")
    for s, g in t.groupby("series"):
        lo, hi = g.index.min(), g.index.max()
        if lo > 0:
            ax.axvline(lo - 0.5, color="#bbb", lw=0.8)
        if hi - lo >= 2:
            ax.text((lo + hi) / 2, 0.97, SERIES[s][1], transform=ax.get_xaxis_transform(), ha="center", va="top",
                    fontsize=10, color="#333")
    ax.set_xticks(x, t["label"], rotation=90, fontsize=7)
    ax.set_xlim(-0.7, len(t) - 0.3)
    ax.set_ylim(0, max(t["fe1_pct"].max(), t["fe234_pct"].max()) * 1.15)
    ax.set_ylabel("% of chips with ≥ 1 disabled core column")
    ax.set_title(f"Disabled core columns by chip position, per bare-module batch (production quads, {CC_DESC}; "
                 f"batches with ≥ {MIN_MODULES} modules)", fontsize=12, pad=10)
    ax.grid(axis="x", visible=False)
    ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(0.0, 0.92))
    fig.savefig(OUTPUT / "cc_by_chip_position.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    chips, _ = load()
    t = table(chips)
    t.drop(columns=["series", "num"]).to_csv(OUTPUT / "cc_by_chip_position.csv", index=False)
    plot(t)
    pd.set_option("display.width", 200)
    for s in sorted(t["series"].unique()):
        g = t[t["series"] == s]
        print(f"{SERIES[s][1]:12s} chip 1 {g.fe1_pct.median():5.1f}% vs chips 2-4 {g.fe234_pct.median():4.1f}% "
              f"(median over {len(g)} batches); chip-1 CCs already at IW: {int(g.fe1_at_iw.sum())} of "
              f"{int(g.fe1_with_iw.sum())} with an IW result")
    hpk_cern = next(k for k, s in enumerate(SERIES) if s[0] == "hpk_cern")
    cols = ["label", "modules", "fe1_pct", "fe234_pct", "first_assembled"]
    print(t.loc[t["series"] == hpk_cern, cols].round(1).to_string(index=False))


if __name__ == "__main__":
    main()
