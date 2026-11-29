"""Failure reasons for quads that pass Final Cold but fail Final Warm (electrical,
loosest electrical category; see compare_fw_fc.py).

Output:
  output/stage_comparison/fc_pass_fw_fail_modules.csv  — one row per module
  output/stage_comparison/fc_pass_fw_fail_table.png    — summary by test + per-module table
"""

from __future__ import annotations

import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

import compare_fw_fc as m
from itkprod.grading import (
    PARQUET,
    SHORT,
    STUCK_COL,
    data_date_str,
    load_quads,
)

OUT = m.OUT
FAMILY = {  # test prefix -> family label
    "PIXEL_FAILURE_ANALYSIS": "Pixel failures", "MODULE_BAD_PIXEL_NUMBER": "Pixel failures",
    "GRADING.MODULE_DISABLED_COLUMNS_NUMBER": "Disabled core columns", "MIN_HEALTH_TEST": "Min health",
    "TUNING_TUNED": "Tuning", "SLDO": "SLDO", "LP_MODE": "LP mode", "VCAL_CALIBRATION": "VCAL calib.",
    "ADC_CALIBRATION": "ADC calib.", "ANALOG_READBACK": "Analog readback", "DATA_TRANSMISSION": "Data transm.",
    "IV_MEASURE": "IV", "INJECTION_CAPACITANCE": "Inj. capacitance",
}
DEAD = (-1, -999, 153600)  # values indicating a chip that did not run / is fully masked


def fw_failures(blob: str) -> list[tuple[str, dict]]:
    out = []
    for k, v in json.loads(blob).items():
        if v.get("stage") == m.FW and v.get("reason") != "data_unavailable":
            cut = k.split(".E_SUMMARY.")[-1] if ".E_SUMMARY." in k else "IV_MEASURE.passed_QC*"
            out.append((cut, v))
    return out


def family(cut: str) -> str:
    return next((f for p, f in FAMILY.items() if cut.startswith(p)), cut)


def dead_chips(fails) -> list[str]:
    chips = set()
    for _, v in fails:
        vals = v.get("values")
        if isinstance(vals, dict):
            chips |= {c.replace("chip_", "") for c, x in vals.items() if x in DEAD}
    return sorted(chips)


def short_values(cut: str, v: dict) -> str:
    rng = v.get("range")
    if "values" in v and isinstance(v["values"], dict):
        fc = v.get("failed_chips") or []
        vals = {c: x for c, x in v["values"].items() if not fc or int(c.split("_")[1]) in fc}
        txt = ", ".join(f"c{c.split('_')[1]}={x}" for c, x in list(vals.items())[:2])
    else:
        txt = f"{v.get('actual')}"
    name = m.pretty(cut).split(": ")[-1].replace("MIN_HEALTH_", "").replace("PIXEL_FAILURE_", "").replace("TUNING_TUNED_", "")
    return f"{name} {txt} (ok {rng[0]:g}-{rng[1]:g})" if rng else f"{name} {txt}"


def main() -> None:
    denom, _ = load_quads()
    denom = denom[~denom[STUCK_COL]]
    cols = ["MODULE.serialNumber", m.PATH_COL, "MODULE.MODULE/FINAL_WARM.E_SUMMARY.date",
            "MODULE.MODULE/FINAL_COLD.E_SUMMARY.date"]
    x = pd.read_parquet(PARQUET, columns=cols).drop_duplicates("MODULE.serialNumber")
    df = denom[["MODULE.serialNumber", "MODULE.cluster_code", "MODULE.currentStage_code",
                "BARE_MODULE_0.batch_number"]].merge(x, on="MODULE.serialNumber")
    df = df[df[cols[2]].notna() & df[cols[3]].notna()]
    fw = df[m.PATH_COL].apply(lambda b: m.stage_cuts(b, m.FW))
    fc = df[m.PATH_COL].apply(lambda b: m.stage_cuts(b, m.FC))
    s = df[(fw.apply(len) > 0) & (fc.apply(len) == 0)].copy()
    s["fails"] = s[m.PATH_COL].apply(fw_failures)
    s["families"] = s.fails.apply(lambda f: sorted({family(c) for c, _ in f}))
    s["dead"] = s.fails.apply(dead_chips)
    s["n_cuts"] = s.fails.apply(len)
    s["cluster"] = s["MODULE.cluster_code"].map(lambda c: SHORT.get(c, c).replace("_", " "))
    s["stage"] = s["MODULE.currentStage_code"].str.replace("MODULE/", "").str.replace("_", " ").str.title()
    s["fw_date"] = pd.to_datetime(s[cols[2]], utc=True).dt.strftime("%Y-%m-%d")
    s["fc_date"] = pd.to_datetime(s[cols[3]], utc=True).dt.strftime("%Y-%m-%d")

    def reason(r) -> str:
        if r.dead:
            return f"Chip {'/'.join(r.dead)} not working at FW ({r.n_cuts} cuts)"
        if r.n_cuts == 1:
            return short_values(*r.fails[0])
        return "; ".join(short_values(c, v) for c, v in r.fails[:2]) + (f"; +{r.n_cuts - 2} more" if r.n_cuts > 2 else "")
    s["reason"] = s.apply(reason, axis=1)
    s = s.sort_values(["dead", "n_cuts"], key=lambda c: c.map(len) if c.name == "dead" else c, ascending=False)

    csv = s[["MODULE.serialNumber", "cluster", "stage", "fw_date", "fc_date", "n_cuts",
             "families", "reason"]].rename(columns={"MODULE.serialNumber": "serial"})
    csv.assign(families=csv.families.apply(", ".join)).to_csv(f"{OUT}/fc_pass_fw_fail_modules.csv", index=False)

    # summary by family (modules failing at least one cut of the family)
    fam = pd.Series([f for fs in s.families for f in fs]).value_counts()
    n = len(s)
    print(f"{n} modules pass FC and fail FW")
    print(f"  chip not working at FW: {int((s.dead.apply(len) > 0).sum())}; single cut: {int((s.n_cuts == 1).sum())}")
    print(fam.to_string())
    print(csv[["serial", "cluster", "reason"]].to_string(index=False))

    fig = plt.figure(figsize=(17, 0.36 * n + 6.5), constrained_layout=True)
    gs = fig.add_gridspec(2, 1, height_ratios=[len(fam) * 0.36 + 1.3, 0.36 * n + 1])
    ax0, ax1 = fig.add_subplot(gs[0]), fig.add_subplot(gs[1])
    fig.suptitle(f"All Clusters - Quads: {n} modules passing Final Cold but failing Final Warm (electrical)", fontsize=20)
    for a in (ax0, ax1):
        a.axis("off")
    t0 = ax0.table(cellText=[[f, v, f"{100 * v / n:.0f}%"] for f, v in fam.items()],
                   colLabels=["Failing test at Final Warm", "Modules", "% of the 44"], loc="center",
                   cellLoc="center", colWidths=[0.3, 0.12, 0.12])
    t0.auto_set_font_size(False); t0.set_fontsize(13); t0.scale(1, 1.45)
    rows = csv[["serial", "cluster", "stage", "fw_date", "fc_date", "reason"]].to_numpy().tolist()
    t1 = ax1.table(cellText=rows, colLabels=["Serial", "Cluster", "Current stage", "FW test", "FC test", "Why it fails Final Warm"],
                   loc="upper center", cellLoc="left", colWidths=[0.1, 0.08, 0.09, 0.07, 0.07, 0.59])
    t1.auto_set_font_size(False); t1.set_fontsize(10.5); t1.scale(1, 1.32)
    for t in (t0, t1):
        for (r, c), cell in t.get_celld().items():
            cell.set_edgecolor("#cccccc")
            if r == 0:
                cell.set_text_props(fontweight="bold"); cell.set_facecolor("#eeeeee")
    fig.text(0.01, -0.01,
             "Pass/fail per stage under the loosest electrical category (<= 5% bad pixels/chip, <= 2 CC/chip, marginal trims, "
             "SLDO linearity); missing data ignored. 'Chip not working': a chip reads -1 / -999 / fully masked at FW. "
             f"Values: c<chip>=<value> (ok range). Data: {data_date_str()}",
             ha="left", va="top", fontsize=10.5, color="#444444")
    fig.savefig(f"{OUT}/fc_pass_fw_fail_table.png", dpi=140, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {OUT}/fc_pass_fw_fail_table.png")


if __name__ == "__main__":
    main()
