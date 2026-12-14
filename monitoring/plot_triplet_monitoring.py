"""Triplet yield, time to completion and backlog plots for the Triplets page, from the graded parquet.

Reuses the quad scripts' plot code on the triplets (itkprod.grading.load_triplets): each quad module's
`load_quads`, `SHORT`, `PLOTS`, `KIND`, yield tiers and small-sample thresholds are swapped for the triplet
ones, then its main() runs. Triplet clusters follow the module flavour (GRADING.MODULE.module_type), as on
the rest of the Triplets page: R0 (TRIPLET_RING0), R0.5 (TRIPLET_RING0P5), Stave (TRIPLET_STAVE); a site
building another flavour (e.g. Italy on R0) counts under that flavour.

Yield tiers (user, Dec 2026: the quad "up to 5% bad pixels per chip" relaxation is not wanted for triplets):
both from the upstream v1.0.0 grading (data/graded_v1.0.0.parquet), so the failure blobs behind the yield
drivers are the v1.0.0 ones.
- Loadable v1.0.0 = GRADING.GRADE.loadable of the v1.0.0 grading.
- Loadable v1.0.0 & No Non-el = electrically loadable under v1.0.0 (bitmap_electrical != 0, i.e. green or any
  yellow electrical profile), with no non-electrical requirements. Same definition as the branch's
  electrical_loadable_nonel_no_requirements (checked identical on the branch parquet).
Stuck triplets fail both. Yield drivers are made for each tier (yield_drivers_* and yield_drivers_*_nonel).

Stage histories: triplets get no parylene coating and no wirebond protection. Sites still sign off
INITIAL_COLD, PARYLENE_MASKING / COATING / UNMASKING, WIREBOND_PROTECTION and POST_PARYLENE_COLD to step the
module through the quad flow: no test records are uploaded there and the sign-offs come minutes after the
previous one (Dec 2026 export). They are removed before the time-to-completion and backlog plots, so the time
goes to the next stage with a real step. POST_PARYLENE_WARM is used by Bergen (R0) for a warm electrical test
before thermal cycling (E_SUMMARY + visual inspection, ~100 triplets); it is kept only for triplets with an
E_SUMMARY there and shown as "Warm test before TC". Genoa files its pre-TC warm test for R0.5 under
THERMAL_CYCLES, so for R0.5 it is part of the Thermal Cycles bar.

Outputs in web/plots/triplets/ (per-cluster files end in _R0, _R0.5, _Stave; all-cluster files have no suffix):
- Yield:   triplet_cluster_yield, triplet_site_yield_<C>, triplet_yield_by_{batch,quarter,month}_*,
           triplet_yield_cumulative_*, yield_drivers_{pareto,cuts,...}[_<C>] (Loadable v1.0.0),
           yield_drivers_{pareto,cuts,...}_nonel[_<C>] (Loadable v1.0.0 & No Non-el)
- Time:    time_to_completion_{km_by_quarter,stages,within,open_age}[_<C>], time_to_completion_by_site_visited_<C>
- Backlog: problem_backlog_*[_<C>]
Run: PYTHONPATH=src python3 monitoring/plot_triplet_monitoring.py   (part of `make yield`)
"""

from __future__ import annotations

import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import pandas as pd

import itkprod.grading as grading
from itkprod.clusters import load_module_targets
from itkprod.grading import STUCK_COL, V100_COL, V100_PARQUET, load_triplets
from itkprod.paths import PLOTS, ROOT

sys.path.insert(0, str(ROOT / "monitoring"))
import analyze_quad_yield as ay          # noqa: E402
import plot_problem_backlog as pb        # noqa: E402
import plot_time_to_completion as ttc    # noqa: E402
import plot_yield_drivers as yd          # noqa: E402
import plot_yield_evolution as ye        # noqa: E402

OUT = PLOTS / "triplets"
FLAVOUR_CLUSTER = {"R0_triplet": "TRIPLET_RING0", "R05_triplet": "TRIPLET_RING0P5", "L0_triplet": "TRIPLET_STAVE"}
SHORT = {"TRIPLET_RING0": "R0", "TRIPLET_RING0P5": "R0.5", "TRIPLET_STAVE": "Stave"}
ALL_TITLE = "All Clusters - Triplets"

LOADABLE = "GRADING.GRADE.loadable"
NONEL = "GRADING.GRADE.electrical_loadable_nonel_no_requirements"
TIERS = [  # (category, marker colour, edge colour, label), as itkprod.grading.TIER_STYLE
    ("loadable", "green", "green", "Loadable v1.0.0"),
    ("electrical_loadable_nonel_no_requirements", "yellow", "goldenrod", "Loadable v1.0.0 & No Non-el"),
]
CRITERIA_NOTE = "Upstream module-grading v1.0.0 criteria"
FOOTNOTE = (
    "Loadable v1.0.0: upstream module-grading v1.0.0 criteria (<= 1.2% bad pixels per module, "
    "<= 2 core columns per module).\n"
    "Loadable v1.0.0 & No Non-el: electrically loadable under v1.0.0, with no non-electrical requirements.\n"
    "Denominator: triplets at Final Cold or later, Unhappy, Graveyard, or stuck (assembled > 165 d ago and "
    "no stage change for > 90 d; counted as failed)."
)
# Pass-through sign-offs (no parylene, no wirebond protection on triplets; no test data uploaded there)
FAKE_STAGES = {"MODULE/INITIAL_COLD", "MODULE/PARYLENE_MASKING", "MODULE/PARYLENE_COATING",
               "MODULE/PARYLENE_UNMASKING", "MODULE/WIREBOND_PROTECTION", "MODULE/POST_PARYLENE_COLD"}
PPW = "MODULE/POST_PARYLENE_WARM"
PPW_TEST = f"MODULE.{PPW}.E_SUMMARY.date"
PPW_GROUP = "Warm test before TC"


def _strip_stages(stages, keep_ppw: bool):
    if stages is None or isinstance(stages, float):
        return stages
    drop = FAKE_STAGES if keep_ppw else FAKE_STAGES | {PPW}
    return [e for e in stages if e.get("code") not in drop]


def load() -> tuple:
    denom, allt = load_triplets(V100_PARQUET)
    ppw = pd.read_parquet(V100_PARQUET, columns=["MODULE.serialNumber", PPW_TEST])
    has_ppw = set(ppw.loc[ppw[PPW_TEST].notna(), "MODULE.serialNumber"])
    for d in (denom, allt):
        d["MODULE.cluster_code"] = d["GRADING.MODULE.module_type"].map(FLAVOUR_CLUSTER)
        d[NONEL] = (d["GRADING.GRADE.bitmap_electrical"].fillna(0) != 0) & ~d[STUCK_COL]
        d[LOADABLE] = (d[LOADABLE] == 1) & ~d[STUCK_COL]
        d[V100_COL] = d[LOADABLE]
        d["MODULE.stages"] = [_strip_stages(st, sn in has_ppw)
                              for st, sn in zip(d["MODULE.stages"], d["MODULE.serialNumber"])]
    return denom, allt


def patch(denom, allt) -> None:
    """Point the quad scripts at the triplets."""
    for m in (ay, pb, ttc, yd, ye):
        m.load_quads = lambda *a, **k: (denom.copy(), allt.copy())
        m.SHORT = SHORT
        m.PLOTS = OUT
    for m in (pb, ttc):
        m.KIND = "Triplets"
        m.CLUSTER_MERGE = {}
    ye.ALL_TITLE = ALL_TITLE
    ye.CLUSTER_TITLE = SHORT
    yd.DENOM_NOTE = yd.DENOM_NOTE.replace("quads", "triplets")
    # yield tiers: v1.0.0 loadable and v1.0.0 with no non-electrical requirements (columns set in load())
    for m in (ay, ye):
        m.add_v100_loadable = lambda *a, **k: True
    ye.CATEGORIES = TIERS
    ay.GRADE_DEFS[:] = [(LOADABLE, TIERS[0][3], "tab:green"), (NONEL, TIERS[1][3], "#fdd835")]
    ay.YIELD_BAR_FOOTNOTE = FOOTNOTE
    grading.CRITERIA_NOTE = CRITERIA_NOTE
    # time to completion: no parylene / wirebond-protection groups (sign-offs stripped in load())
    groups = []
    for g, codes, col in ttc.STAGE_GROUPS:
        if codes and all(c in FAKE_STAGES for c in codes):
            continue
        groups.append((PPW_GROUP, (PPW,), "#7986cb") if g == "Post-parylene tests" else (g, codes, col))
    ttc.STAGE_GROUPS = groups
    ttc._CODE_TO_GROUP = {c: g for g, codes, _ in groups for c in codes}
    ttc.HIGHLIGHT = ()
    ttc.STAGE_NOTE = ttc.STAGE_NOTE.replace("reds = parylene steps, white % = their combined share; ", "")
    # few triplets: lower the minimum group sizes
    ttc.MIN_CLUSTER_N, ttc.MIN_SITE_N, ttc.MIN_QUARTER_N, ttc.MIN_MONTH_N, ttc.MIN_ROUTE_N = 5, 3, 5, 3, 3
    yd.MIN_QUARTER_N, yd.MIN_MONTH_N = 5, 3


def cluster_site_yield(allt) -> None:
    targets = load_module_targets("build", prefix="TRIPLET_")
    clusters, _, cdenom, t = ay.prepare_cluster_yield_data(allt, raw_targets=targets)
    labels = [SHORT[c] for c in clusters]
    fig = ay.build_yield_fig(clusters, labels, t, cdenom, title=ALL_TITLE)
    _save(fig, "triplet_cluster_yield.png")
    for c in clusters:
        site = ay.prepare_site_data(c, t)
        if site is None:
            continue
        sites, sdenom, grp = site
        fig = ay.build_yield_fig(sites, [ay.institution_label(s) for s in sites], grp, sdenom,
                                 group_col=ay.SITE_COL, title=f"{SHORT[c]} - Triplets", all_label="All sites")
        _save(fig, f"triplet_site_yield_{SHORT[c]}.png")


def yield_drivers(denom) -> None:
    """Yield drivers for each tier: not Loadable v1.0.0 (v1.0.0 electrical + non-electrical failure blobs) and
    not electrically loadable (electrical blob only)."""
    for tier, suffix, drop_nonel in ((LOADABLE, "", False), (NONEL, "_nonel", True)):
        d = denom.copy()
        if drop_nonel:
            d[ay.RELAXED_NON_EL_FAIL_COL] = None
        yd.LOADABLE = tier
        df = yd.prepare(d)
        order, colors = yd.category_colors(df)
        name = dict((f"GRADING.GRADE.{c}", lbl) for c, *_, lbl in TIERS)[tier]
        print(f"{name}: denominator {len(df)}, failed {int(df['_cat'].notna().sum())}")
        print(df["_cat"].value_counts().to_string())
        yd.make_all(df, f"All triplets, {name}", suffix, order, colors)
        for code, short in sorted(SHORT.items()):
            yd.make_all(df[df["MODULE.cluster_code"] == code], f"{short}, {name}", f"{suffix}_{short}", order, colors)
    yd.LOADABLE = LOADABLE


def _save(fig, name: str) -> None:
    fig.savefig(OUT / name, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {OUT / name}")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    denom, allt = load()
    print(f"Triplets: {len(allt)} ({len(denom)} in the yield denominator); "
          f"{allt['MODULE.cluster_code'].value_counts().to_dict()}")
    patch(denom, allt)
    cluster_site_yield(allt)
    ye.main()
    yield_drivers(denom)
    pb.main()
    ttc.main()
    for f in OUT.glob("quad_*.png"):          # plot_yield_evolution names its files quad_*
        f.replace(OUT / f.name.replace("quad_", "triplet_", 1))


if __name__ == "__main__":
    main()
