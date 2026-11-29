"""Final Warm vs Final Cold for the case to reduce / drop Final Warm.

Population: quads in the yield denominator (itkprod.grading.load_quads, not stuck) with an
E_SUMMARY at both FINAL_WARM and FINAL_COLD.

"Passes at a stage" = no out-of-range cut evaluated at that stage under the
loosest electrical path, yellow_electrical_and_modules_with_cc (all electrical
relaxations combined: <= 5% bad pixels/chip, <= 2 CC/chip, marginal trims,
SLDO linearity). A module passing any electrical category passes this one, so
this is "electrically loadable judged on that stage alone". Missing-data
entries are ignored. Non-electrical criteria are not involved.

Output:
  output/stage_comparison/fw_vs_fc_table.png / .csv  — FW x FC pass/fail table
  output/stage_comparison/fw_vs_fc_failures.png      — per cut: modules failing it at
      FW and at FC, over all modules tested at both stages
"""

from __future__ import annotations

import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from itkprod.grading import (
    LEGEND_FONTSIZE,
    PARQUET,
    STUCK_COL,
    data_date_str,
    load_quads,
)
from itkprod.paths import study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

OUT = str(OUTPUT)
PATH_COL = "GRADING.FAILURE.electrical.yellow_electrical_and_modules_with_cc"
FW, FC = "MODULE/FINAL_WARM", "MODULE/FINAL_COLD"
COLORS = {FW: "#e07b39", FC: "#283593"}
TOP_N = 16


def stage_cuts(blob, stage: str) -> set[str]:
    """Out-of-range cuts at `stage` in a per-path failure blob (missing data ignored)."""
    if not isinstance(blob, str) or len(blob) < 3:
        return set()
    out = set()
    for key, d in json.loads(blob).items():
        if d.get("stage") == stage and d.get("reason") != "data_unavailable":
            cut = key.split(".E_SUMMARY.")[-1] if ".E_SUMMARY." in key else key.split("/", 1)[-1].split(".", 1)[-1]
            out.add(cut)
    return out


def pretty(cut: str) -> str:
    test, _, param = cut.rpartition(".")
    if cut.startswith("IV_MEASURE"):
        return "IV measurement"
    if cut == "GRADING.MODULE_DISABLED_COLUMNS_NUMBER":
        return "Disabled core columns"
    if cut == "MODULE_BAD_PIXEL_NUMBER":
        return "Module bad pixels"
    for pre in ("ANALOG_READBACK.", "PIXEL_FAILURE_ANALYSIS.", "MIN_HEALTH_TEST.", "TUNING_TUNED.",
                "ADC_CALIBRATION.", "VCAL_CALIBRATION.", "DATA_TRANSMISSION.", "SLDO.", "LP_MODE.",
                "INJECTION_CAPACITANCE."):
        if cut.startswith(pre):
            name = pre[:-1].replace("_", " ").title().replace("Sldo", "SLDO").replace("Adc", "ADC").replace("Vcal", "VCAL").replace("Lp ", "LP ")
            return f"{name}: {param}"
    return cut


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    denom, _ = load_quads()
    denom = denom[~denom[STUCK_COL]]
    extra = pd.read_parquet(PARQUET, columns=["MODULE.serialNumber", PATH_COL,
                                              "MODULE.MODULE/FINAL_WARM.E_SUMMARY.date",
                                              "MODULE.MODULE/FINAL_COLD.E_SUMMARY.date"])
    df = denom[["MODULE.serialNumber"]].merge(extra.drop_duplicates("MODULE.serialNumber"), on="MODULE.serialNumber")
    df = df[df["MODULE.MODULE/FINAL_WARM.E_SUMMARY.date"].notna() & df["MODULE.MODULE/FINAL_COLD.E_SUMMARY.date"].notna()]
    df["fw_cuts"] = df[PATH_COL].apply(lambda b: stage_cuts(b, FW))
    df["fc_cuts"] = df[PATH_COL].apply(lambda b: stage_cuts(b, FC))
    fw_p, fc_p = df.fw_cuts.apply(len) == 0, df.fc_cuts.apply(len) == 0
    n = len(df)

    # ---- table ----
    cells = {("pass", "pass"): int((fw_p & fc_p).sum()), ("pass", "fail"): int((fw_p & ~fc_p).sum()),
             ("fail", "pass"): int((~fw_p & fc_p).sum()), ("fail", "fail"): int((~fw_p & ~fc_p).sum())}
    tab = pd.DataFrame([[cells[("pass", "pass")], cells[("pass", "fail")]],
                        [cells[("fail", "pass")], cells[("fail", "fail")]]],
                       index=["Pass Final Warm", "Fail Final Warm"], columns=["Pass Final Cold", "Fail Final Cold"])
    tab["Total"] = tab.sum(axis=1)
    tab.loc["Total"] = tab.sum()
    tab.to_csv(f"{OUT}/fw_vs_fc_table.csv")
    print(f"Quads tested at both FW and FC: {n}")
    print(tab.to_string())
    n_fc = int(fc_p.sum())
    print(f"Pass FC: {n_fc}; of those fail FW: {cells[('fail','pass')]} ({100*cells[('fail','pass')]/n_fc:.1f}%)")
    print(f"Pass FW: {int(fw_p.sum())}; of those fail FC: {cells[('pass','fail')]} ({100*cells[('pass','fail')]/fw_p.sum():.1f}%)")

    sns.set_theme(style="white", context="talk")
    fig, ax = plt.subplots(figsize=(12, 3.6), constrained_layout=True)
    ax.axis("off")
    ax.set_title(f"All Clusters - Quads: Final Warm vs Final Cold (electrical, {n} quads tested at both)",
                 fontsize=19, pad=10)
    body = [[f"{v}  ({100 * v / n:.1f}%)" for v in row] for row in tab.to_numpy()]
    t = ax.table(cellText=body, rowLabels=tab.index, colLabels=tab.columns, loc="center", cellLoc="center")
    t.auto_set_font_size(False)
    t.set_fontsize(16)
    t.scale(1, 2.2)
    shade = {(1, 0): "#c8e6c9", (2, 1): "#ffcdd2", (1, 1): "#fff3e0", (2, 0): "#fff3e0"}
    for (r, c), cell in t.get_celld().items():
        cell.set_edgecolor("#bbbbbb")
        if (r, c) in shade:
            cell.set_facecolor(shade[(r, c)])
        if r == 0 or c == -1 or r == 3 or c == 2:
            cell.set_text_props(fontweight="bold")
    ax.text(0.5, -0.08,
            f"Of {n_fc} modules passing Final Cold, {cells[('fail','pass')]} ({100*cells[('fail','pass')]/n_fc:.1f}%) fail Final Warm.   "
            f"Of {int(fw_p.sum())} passing Final Warm, {cells[('pass','fail')]} ({100*cells[('pass','fail')]/fw_p.sum():.1f}%) fail Final Cold.",
            transform=ax.transAxes, ha="center", va="bottom", fontsize=14)
    fig.text(0.01, -0.03,
             "Pass = no out-of-range electrical cut at that stage under the loosest electrical category (all relaxations: "
             "<= 5% bad pixels/chip, <= 2 CC/chip, marginal trims, SLDO linearity);\nmissing data ignored. "
             f"Yield-denominator quads, stuck excluded. Data: {data_date_str()}",
             ha="left", va="top", fontsize=11, color="#444444", linespacing=1.4)
    fig.savefig(f"{OUT}/fw_vs_fc_table.png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {OUT}/fw_vs_fc_table.png")

    # ---- failures per cut, all modules tested at both stages ----
    cnt = {FW: {}, FC: {}}
    for col, st in (("fw_cuts", FW), ("fc_cuts", FC)):
        for cuts in df[col]:
            for c in cuts:
                cnt[st][c] = cnt[st].get(c, 0) + 1
    f = pd.DataFrame(cnt).fillna(0).astype(int)
    f = f.loc[f.max(axis=1).sort_values(ascending=False).index[:TOP_N]]
    f = f.iloc[::-1]
    print(f.rename(columns={FW: "FW", FC: "FC"}).iloc[::-1].to_string())

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=(14, 0.55 * len(f) + 3), constrained_layout=True)
    ax.set_title(f"All Clusters - Quads: failing cuts at Final Warm and Final Cold ({n} quads tested at both)",
                 fontsize=19, pad=10)
    y = np.arange(len(f))
    h = 0.4
    for off, st, lbl in ((h / 2, FW, "Final Warm"), (-h / 2, FC, "Final Cold")):
        bars = ax.barh(y + off, f[st], height=h, color=COLORS[st], label=f"{lbl} (any cut: {int((~(fw_p if st == FW else fc_p)).sum())})")
        for b, v in zip(bars, f[st]):
            if v:
                ax.text(v + f.to_numpy().max() * 0.01, b.get_y() + b.get_height() / 2, str(v),
                        va="center", fontsize=12)
    ax.set_yticks(y)
    ax.set_yticklabels([pretty(c) for c in f.index], fontsize=14)
    ax.set_xlabel("Modules failing the cut at that stage")
    ax.set_xlim(0, f.to_numpy().max() * 1.12)
    ax.yaxis.grid(False)
    ax.legend(loc="lower right", fontsize=LEGEND_FONTSIZE - 3, framealpha=0.9)
    ax.text(0.99, 0.99, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right", va="top",
            fontsize=11, color="gray")
    fig.text(0.01, -0.01,
             f"Top {TOP_N} cuts. A module can fail several cuts. Evaluated under the loosest electrical category "
             "(all relaxations); missing data ignored.",
             ha="left", va="top", fontsize=11, color="#444444")
    fig.savefig(f"{OUT}/fw_vs_fc_failures.png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {OUT}/fw_vs_fc_failures.png")


if __name__ == "__main__":
    main()
