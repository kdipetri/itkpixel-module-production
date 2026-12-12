"""Monthly rate each quad cluster needs to finish its build target, next to its recent rate.

Columns, per cluster (rows) and in total:
- To build by 31 Jul 2027: build target (metadata/module_targets.json) − quads assembled (MODULE.cts), spread over
  the months left.
- To test by 30 Sep 2027: build target − quads through QC (Final Cold or later, Unhappy, Graveyard, stuck: the
  yield denominator), spread over the months left.
- Loadable by 30 Sep 2027: deliver target − quads loadable with no non-electrical requirements (up to 5% bad pixels
  per chip; GRADING tier electrical_loadable_nonel_no_requirements), spread over the months left.
- The recent rate of each (last --days days, default 60) and needed / recent.
The definitions match the cluster report's "Needed rates" table. The reference date is the latest stage change in the
data. CERN_JAPAN's build target (600) is the new CERN/Jp production; its assembled count includes the old
Japan-assembled modules shipped to CERN.

Outputs: output/production/needed_rates.csv and needed_rates.md (also printed).
Run: PYTHONPATH=src python3 studies/production/needed_rates.py [--days 60]
"""

from __future__ import annotations

import argparse
import sys

import pandas as pd

from itkprod.clusters import load_module_targets
from itkprod.grading import SHORT, TIER_COLS, load_quads
from itkprod.paths import ROOT, study_output

sys.path.insert(0, str(ROOT / "monitoring"))
from plot_yield_evolution import prepare_denom  # noqa: E402

OUTPUT = study_output(__file__)
BUILD_END = pd.Timestamp("2027-07-31", tz="UTC")
TEST_END = pd.Timestamp("2027-09-30", tz="UTC")
DAYS_PER_MONTH = 30.44


def _last_change(stages) -> pd.Timestamp:
    try:
        return max(pd.to_datetime(e["dateTime"], utc=True) for e in stages)
    except (TypeError, ValueError, KeyError):
        return pd.NaT


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=60, help="window for the recent rates (default 60)")
    args = ap.parse_args()

    denom, allq = load_quads()
    ref = allq["MODULE.stages"].apply(_last_change).max()
    asm = pd.to_datetime(allq["MODULE.cts"], utc=True, errors="coerce")
    tested = pd.to_datetime(prepare_denom(denom)["_date"], utc=True, errors="coerce")
    lo = ref - pd.Timedelta(days=args.days)
    per_month = args.days / DAYS_PER_MONTH
    m_build = max((BUILD_END - ref).days / DAYS_PER_MONTH, 0.1)
    m_test = max((TEST_END - ref).days / DAYS_PER_MONTH, 0.1)
    targets, deliver = load_module_targets("build"), load_module_targets("deliver")
    loadable = denom[TIER_COLS["electrical_loadable_nonel_no_requirements"]] == 1

    rows = []
    for c in SHORT:
        if c not in targets:
            continue
        a, dd = allq["MODULE.cluster_code"] == c, denom["MODULE.cluster_code"] == c
        n_asm, n_test = int(a.sum()), int(dd.sum())
        r_asm = ((asm[a] > lo) & (asm[a] <= ref)).sum() / per_month
        r_test = ((tested[dd] > lo) & (tested[dd] <= ref)).sum() / per_month
        n_ld = int((dd & loadable).sum())
        r_ld = ((tested[dd & loadable] > lo) & (tested[dd & loadable] <= ref)).sum() / per_month
        left_b, left_t = max(targets[c] - n_asm, 0), max(targets[c] - n_test, 0)
        left_l = max(deliver[c] - n_ld, 0)
        rows.append({"Cluster": SHORT[c].replace("_", " "), "Build target": targets[c],
                     "Assembled": n_asm, "Left to build": left_b,
                     "Needed build / month": left_b / m_build, "Recent build / month": r_asm,
                     "Through QC": n_test, "Left to test": left_t,
                     "Needed test / month": left_t / m_test, "Recent test / month": r_test,
                     "Deliver target": deliver[c], "Loadable": n_ld, "Left loadable": left_l,
                     "Needed loadable / month": left_l / m_test, "Recent loadable / month": r_ld})
    t = pd.DataFrame(rows)
    tot = t.drop(columns="Cluster").sum()
    t = pd.concat([t, pd.DataFrame([{"Cluster": "Total", **tot}])], ignore_index=True)
    t["Build: needed / recent"] = t["Needed build / month"] / t["Recent build / month"]
    t["Test: needed / recent"] = t["Needed test / month"] / t["Recent test / month"]
    t["Loadable: needed / recent"] = t["Needed loadable / month"] / t["Recent loadable / month"]
    t.round(2).to_csv(OUTPUT / "needed_rates.csv", index=False)

    def cell(r, left, need, rec, ratio):
        x = r[ratio]
        x = f", {x:.1f}×" if pd.notna(x) and x != float("inf") else ""
        return f"{int(r[left])} left: **{r[need]:.0f}** ({r[rec]:.0f}{x})"
    show = pd.DataFrame({
        "Cluster": t["Cluster"],
        f"To build by {BUILD_END:%d %b}": t.apply(cell, axis=1, args=("Left to build", "Needed build / month",
                                                                       "Recent build / month", "Build: needed / recent")),
        f"To test by {TEST_END:%d %b}": t.apply(cell, axis=1, args=("Left to test", "Needed test / month",
                                                                     "Recent test / month", "Test: needed / recent")),
        f"Loadable by {TEST_END:%d %b}": t.apply(cell, axis=1, args=("Left loadable", "Needed loadable / month",
                                                                      "Recent loadable / month",
                                                                      "Loadable: needed / recent"))})
    head = (f"# Needed monthly rates per cluster (data up to {ref:%d %b %Y})\n\n"
            f"To build by {BUILD_END:%d %b %Y} ({m_build:.1f} months left) and to test by {TEST_END:%d %b %Y} "
            f"({m_test:.1f} months left), from the build target. Recent = last {args.days} d. "
            "Through QC = Final Cold or later, Unhappy, Graveyard or stuck. CERN-Japan's target is the new CERN/Jp "
            "production; its assembled count includes the old Japan-assembled modules. Loadable = loadable with no "
            "non-electrical requirements (≤ 5% bad pixels per chip), against the deliver target, by "
            f"{TEST_END:%d %b %Y}; recent = loadable modules through QC in the window.\n\n"
            "Each cell: modules left: **needed per month** (recent per month, needed / recent). "
            "Targets and counts are in needed_rates.csv.\n\n")
    md = head + show.to_markdown(index=False) + "\n"
    (OUTPUT / "needed_rates.md").write_text(md)
    print(md)
    print(f"Saved: {OUTPUT / 'needed_rates.csv'}, {OUTPUT / 'needed_rates.md'}")


if __name__ == "__main__":
    main()
