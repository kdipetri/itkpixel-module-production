#!/usr/bin/env python3
"""Per-cluster quad module report: the last N days (default 60) vs. the N days before.

Written for the cluster leads as the basis of a 30-60 min discussion. Sections (SECTIONS): Number of
Modules -> Inventory -> Time to Completion and speed-ups -> Yield -> Outcomes and yield drivers (last
vs previous window) -> Backlog. Each opens with automatic points for discussion, then its tables and
plots (from web/plots), then a triage appendix (module lists). Electrical yield at Final Cold is
compared with the BM-batch expectation (batch effect); removals (Unhappy / Graveyard / stuck) are
treated as a site / process effect; failure categories are compared with the other clusters.
Markdown; md_to_pdf.py makes the self-contained PDF:

    python3 studies/cluster_report/cluster_report.py --cluster UK
    python3 studies/cluster_report/cluster_report.py --cluster all [--days 60]
    pandoc output/cluster_report/UK_2026-11-29.md -o UK.pdf --resource-path=output/cluster_report

Outputs in output/cluster_report/:
    <CLUSTER>_<date>.md               the report
    <CLUSTER>_<date>_modules.csv      every module with an event in either window (triage)
    <CLUSTER>_<date>_plots/           website plots embedded in the report (from web/plots; run make website first)
    <CLUSTER>_<date>_points.md        the discussion points of all tabs (for the /cluster-report skill)

Same rules as the website yield tabs (itkprod.grading.load_quads):
  * outcome = Final Cold or later / Unhappy / Graveyard / stuck, dated as the cumulative yield
    (plot_yield_evolution.prepare_denom); yield = tier pass / outcomes in the window;
  * failure category / cuts as the Yield Drivers tab (plot_yield_drivers.prepare);
  * assembled = MODULE.cts (as the production plots); site = MODULE.institution_code;
  * "now" = the latest stage change in the export, so the windows don't depend on run date.
"""
from __future__ import annotations

import argparse
import collections
import re
import shutil
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import numpy as np
import pandas as pd

from itkprod.clusters import load_module_targets
from itkprod.grading import (
    CERN_JAPAN_CLUSTER, FC_STAGES, SHORT, STUCK_COL, STUCK_MIN_AGE_DAYS,
    TIER_COLS, UG_STAGES, data_date_str, load_quads, short_batch_label,
)
from itkprod.paths import GRADED_PARQUET, INVENTORY, PLOTS, ROOT, study_output
from itkprod.stages import get_earliest_stage_timestamp, get_stage_institution

sys.path.insert(0, str(ROOT / "monitoring"))
from plot_yield_drivers import _cut_label, prepare as prepare_drivers  # noqa: E402
from plot_yield_evolution import prepare_denom  # noqa: E402
from plot_time_to_completion import DONE_CODES, _history, _legs, plot_by_site_visited  # noqa: E402

OUTPUT = study_output(__file__)

ASSEMBLY_END = pd.Timestamp("2027-07-31", tz="UTC")  # 'Cluster Capacity' tab (as optimize_bm_distribution)
COMPLETION_END = pd.Timestamp("2027-09-30", tz="UTC")  # all modules through QC
DAYS_PER_MONTH = 30.44
MIN_N = 10               # smallest group for which a yield % is quoted in the discussion points
YIELD_FLAG_PP = 5        # yield change (pp) worth raising
SITE_FLAG_PP = 10        # site yield this far from what its batch mix predicts is raised
BATCH_REF_MIN_N = 15     # batches with fewer Final Cold modules (all clusters) use the overall value as reference
ELEC_COL = TIER_COLS["electrical_loadable_nonel_no_requirements"]  # electrical pass, ignoring non-el. requirements
BATCH_FLAG_PP = 15       # batch this far below the cluster's window yield is raised
LOW_STOCK_WEEKS = 6
TIERS = [("loadable", "Loadable"), ("green", "Green"),
         ("electrical_loadable_nonel_no_requirements", "Loadable, ignoring non-electrical requirements")]
OUTCOME_LABEL = {"fc": "Final Cold or later", "unhappy_complete": "Unhappy (after FC)",
                 "unhappy_incomplete": "Unhappy (before FC)", "graveyard": "Graveyard", "stuck": "Stuck"}
# Inventory CSV row label per cluster (make_inventory display names)
INV_NAME = {"PIXEL_MODULE_JAPAN": "Japan", "PIXEL_MODULE_CERN_JAPAN": "CERN–Japan",
            "PIXEL_MODULE_FRANCE": "France", "PIXEL_MODULE_GERMANY_BMBF": "Germany BMBF",
            "PIXEL_MODULE_GERMANY_MPI": "Germany MPI", "PIXEL_MODULE_UK": "UK", "PIXEL_MODULE_USA": "USA",
            "PIXEL_MODULE_ITALY": "Italy", "PIXEL_MODULE_CERN": "CERN"}
STAGE_ORDER = ["MODULE/INIT", "MODULE/ASSEMBLY", "MODULE/WIREBONDING", "MODULE/WIREBOND_PROTECTION",
               "MODULE/INITIAL_WARM", "MODULE/PARYLENE_MASKING", "MODULE/PARYLENE_COATING",
               "MODULE/PARYLENE_UNMASKING", "MODULE/THERMAL_CYCLES", "MODULE/FINAL_WARM"]
# Report layout: (section id, title, [(plot in web/plots, caption)]). {s} = SHORT name, {c} = cluster code;
# plots that don't exist (e.g. USA thick/thin for other clusters) are skipped.
SECTIONS = [
    ("modules", "Number of Modules", [
        ("monthly_modules_{c}.png", "Monthly production"), ("cumulative_pipeline_{c}.png", "Cumulative pipeline"),
        ("monthly_modules_{c}_thick.png", "Monthly production, thick quads"),
        ("cumulative_pipeline_{c}_thick.png", "Cumulative pipeline, thick quads"),
        ("monthly_modules_{c}_thin.png", "Monthly production, thin quads"),
        ("cumulative_pipeline_{c}_thin.png", "Cumulative pipeline, thin quads")]),
    ("inventory", "Inventory", []),
    ("completion", "Time to Completion and Possible Speed-ups", [
        ("time_to_completion_km_by_quarter_{s}.png", "Time to completion by assembly quarter"),
        ("@time_per_site", "Where the time goes for modules completed in the last {d} days (first Final Cold "
                           "sign-off, or moved to Unhappy / Graveyard without one; later Final Colds are recoveries, "
                           "not counted): time per site and stage, incl. shipping. 'Other' includes an Unhappy spell "
                           "before the first Final Cold")]),
    ("yield", "Yield", [("quad_cluster_yield.png", "Yield by cluster (all time)")]),
    ("outcomes", "Outcomes and Yield Drivers, Last vs Previous {d} Days", [
        ("yield_drivers_by_month_count_{s}.png", "Failed modules by category and month assembled"),
        ("graveyard_bad_flags_by_graveyard_month_{c}.png", "Graveyard modules: BAD flags vs month moved to Graveyard")]),
    ("backlog", "Backlog", [
        ("problem_backlog_monthly_{s}.png", "Open problem modules at month end"),
        ("problem_backlog_uh_early_by_month_{s}.png", "Pulled to Unhappy early, by stage and month")]),
]
# Point groups shown per section (in this order); at most MAX_POINTS[group] from each.
SECTION_POINTS = {"modules": ["modules"], "inventory": ["inventory"], "completion": ["completion"],
                  "yield": ["yield", "site", "batch"], "outcomes": ["outcomes"], "backlog": ["backlog"]}
MAX_POINTS = {"site": 2, "batch": 2, "completion": 4}
# Points whose text starts with one of these come first in their group (most useful for the discussion).
POINT_PRIORITY = ("Median assembly", "Largest queue", "No ", "open modules assembled")
AGE_BINS = [(60, "< 60 d"), (120, "60–120 d"), (STUCK_MIN_AGE_DAYS, f"120–{STUCK_MIN_AGE_DAYS} d"),
            (np.inf, f"> {STUCK_MIN_AGE_DAYS} d")]
ACTIVITY_STAGES = [("MODULE/INIT", "Assembly"), ("MODULE/INITIAL_WARM", "Initial Warm"),
                   ("MODULE/PARYLENE_UNMASKING", "Parylene"), ("MODULE/FINAL_COLD", "Final Cold")]


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def _stage_info(stages) -> tuple[pd.Timestamp, str | None]:
    """(time of the last stage change, the stage signed off before the current one)."""
    try:
        h = [(e.get("code"), pd.to_datetime(e["dateTime"], utc=True)) for e in stages]
    except TypeError:
        return pd.NaT, None
    if not h:
        return pd.NaT, None
    h.sort(key=lambda x: x[1])
    return h[-1][1], (h[-2][0] if len(h) > 1 else None)


def load() -> tuple[pd.DataFrame, pd.DataFrame, pd.Timestamp]:
    denom, allq = load_quads()
    info = allq["MODULE.stages"].apply(_stage_info)
    allq["_last_change"] = [x[0] for x in info]
    allq["_prev_stage"] = [x[1] for x in info]
    allq["_asm"] = pd.to_datetime(allq["MODULE.cts"], utc=True, errors="coerce")
    ref = allq["_last_change"].max()
    d = prepare_drivers(prepare_denom(denom))
    d["_asm"] = pd.to_datetime(d["MODULE.cts"], utc=True, errors="coerce")
    d["_prev_stage"] = allq.loc[d.index, "_prev_stage"]
    return d, allq, ref


def _short_stage(code) -> str:
    return str(code).replace("MODULE/", "").replace("_", " ").title() if code else "—"


def _pp(x: float) -> str:
    """Signed percentage-point / day change without '-0'."""
    r = int(round(x))
    return f"{r:+d}" if r else "0"


def _pct(k, n) -> str:
    return f"{100 * k / n:.0f}%" if n else "—"


def _md_table(df: pd.DataFrame, index: bool = True) -> str:
    return df.to_markdown(index=index) if len(df) else "_none_"


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

class ClusterReport:
    def __init__(self, cluster: str, d: pd.DataFrame, allq: pd.DataFrame, ref: pd.Timestamp, days: int):
        self.c, self.ref, self.days = cluster, ref, days
        self.name = SHORT.get(cluster, cluster)
        self.d = d[d["MODULE.cluster_code"] == cluster]
        self.a = allq[allq["MODULE.cluster_code"] == cluster]
        w = pd.Timedelta(days=days)
        self.win = {"prev": (ref - 2 * w, ref - w), "cur": (ref - w, ref)}
        self.points: dict[str, list[str]] = collections.defaultdict(list)  # report section -> points
        self.d_all = d
        self._completion: dict[str, pd.DataFrame] = {}
        # Electrical yield is mostly a property of the bare-module batch; removals (Unhappy / Graveyard /
        # stuck) mostly of handling and process. Reference: electrical yield at Final Cold per BM batch,
        # all clusters, all time; site and window changes are compared with their batch mix.
        # Modules failing only on missing test data are left out of electrical yields (an upload question).
        fc = d[(d["_outcome"] == "fc") & (d["_cat"] != "Missing data only")]
        el = fc[ELEC_COL] == 1
        g = el.groupby(fc["BARE_MODULE_0.batch_number"]).agg(["mean", "size"])
        self.overall_e = float(el.mean())
        self.batch_e = g.loc[g["size"] >= BATCH_REF_MIN_N, "mean"]
        oth = fc["MODULE.cluster_code"] != cluster  # the same batch at the other clusters
        g = el[oth].groupby(fc.loc[oth, "BARE_MODULE_0.batch_number"]).agg(["mean", "size"])
        self.batch_e_other = g.loc[g["size"] >= BATCH_REF_MIN_N, "mean"]

    def _in(self, s: pd.Series, key: str) -> pd.Series:
        lo, hi = self.win[key]
        return (s > lo) & (s <= hi)

    def outcomes(self, key: str) -> pd.DataFrame:
        return self.d[self._in(self.d["_date"], key)]

    def assembled(self, key: str) -> pd.DataFrame:
        return self.a[self._in(self.a["_asm"], key)]

    def split(self, o: pd.DataFrame) -> dict:
        """Electrical yield at Final Cold (observed, expected from the BM batches) and removal rate."""
        fc = o[(o["_outcome"] == "fc") & (o["_cat"] != "Missing data only")]
        return {"n": len(o), "n_fc": len(fc), "y": self.ly(o),
                "e": float((fc[ELEC_COL] == 1).mean()) if len(fc) else np.nan,
                "e_exp": float(fc["BARE_MODULE_0.batch_number"].map(self.batch_e).fillna(self.overall_e).mean())
                if len(fc) else np.nan,
                "rm": float((o["_outcome"] != "fc").mean()) if len(o) else np.nan}

    @staticmethod
    def ly(o: pd.DataFrame) -> float:
        return float((o[TIER_COLS["loadable"]] == 1).mean()) if len(o) else np.nan

    def _wlabel(self, key: str) -> str:
        lo, hi = self.win[key]
        return f"{lo:%d %b} – {hi:%d %b %Y}"

    # -- 1. headline ---------------------------------------------------------
    def headline(self) -> str:
        """Outcomes and yield, previous vs last window, grouped for readability."""
        v = {}
        for key in ("prev", "cur"):
            o, sp = self.outcomes(key), self.split(self.outcomes(key))
            fc = o[o["_outcome"] == "fc"]
            c = self.completion(key)
            tt = c.loc[c["fc"], "days"]
            v[key] = {
                "Assembled": len(self.assembled(key)),
                "Reached Final Cold or later": len(fc),
                "Moved to Unhappy before Final Cold": int((o["_outcome"] == "unhappy_incomplete").sum()),
                "Moved to Unhappy after Final Cold": int((o["_outcome"] == "unhappy_complete").sum()),
                "Moved to Graveyard": int((o["_outcome"] == "graveyard").sum()),
                "Became stuck": int((o["_outcome"] == "stuck").sum()),
                "**Outcomes (yield denominator)**": len(o),
                **{lbl: self.ly(o) if cat == "loadable" else (float((o[TIER_COLS[cat]] == 1).mean()) if len(o)
                                                             else np.nan) for cat, lbl in TIERS},
                "Electrical yield at Final Cold (excl. missing data)": sp["e"],
                "First Final Cold sign-off in the window": len(tt),
                "Median days, assembly → first Final Cold": float(tt.median()) if len(tt) else np.nan,
            }
        groups = [("Modules", ["Assembled", "Reached Final Cold or later", "Moved to Unhappy before Final Cold",
                               "Moved to Unhappy after Final Cold", "Moved to Graveyard", "Became stuck",
                               "**Outcomes (yield denominator)**"]),
                  ("Yield (of outcomes)", [lbl for _, lbl in TIERS]
                   + ["Electrical yield at Final Cold (excl. missing data)"]),
                  ("Time to completion (first Final Cold; later ones are recoveries)",
                   ["First Final Cold sign-off in the window", "Median days, assembly → first Final Cold"])]
        rows = []
        for g, keys in groups:
            rows.append({"": f"**{g}**", f"Previous {self.days} d": "", f"Last {self.days} d": "", "Change": ""})
            for k in keys:
                p, c = v["prev"][k], v["cur"][k]
                if g.startswith("Yield"):
                    fmt = lambda x: f"{x:.0%}" if x == x else "—"
                    ch = f"{_pp((c - p) * 100)} pp" if p == p and c == c else ""
                elif g.startswith("Time") and k.startswith("Median"):
                    fmt = lambda x: f"{x:.0f}" if x == x else "—"
                    ch = f"{_pp(c - p)} d" if p == p and c == c else ""
                else:
                    fmt, ch = str, _pp(c - p)
                rows.append({"": f"&nbsp;&nbsp;{k}", f"Previous {self.days} d": fmt(p), f"Last {self.days} d": fmt(c),
                             "Change": ch})
        self._yield_points()
        return pd.DataFrame(rows).to_markdown(index=False, colalign=("left", "right", "right", "right"))

    def _yield_points(self):
        o0, o1 = self.outcomes("prev"), self.outcomes("cur")
        if min(len(o0), len(o1)) >= MIN_N:
            a, b = self.split(o0), self.split(o1)
            if abs(b["y"] - a["y"]) * 100 >= YIELD_FLAG_PP:
                word = "up" if b["y"] > a["y"] else "down"
                txt = (f"Loadable yield {word} {abs(b['y'] - a['y']) * 100:.0f} pp: {a['y']:.0%} → {b['y']:.0%} "
                       f"(n = {a['n']} → {b['n']}). ")
                if min(a["n_fc"], b["n_fc"]) >= MIN_N:
                    txt += (f"Electrical yield at Final Cold {a['e']:.0%} → {b['e']:.0%}; the BM batches tested "
                            f"predict {a['e_exp']:.0%} → {b['e_exp']:.0%} (batch mix "
                            f"{_pp((b['e_exp'] - a['e_exp']) * 100)} pp). ")
                txt += ("Most of the electrical change is the batch mix. "
                        if (b["e_exp"] - a["e_exp"]) * (b["e"] - a["e"]) > 0
                        and abs(b["e_exp"] - a["e_exp"]) >= 0.5 * abs(b["e"] - a["e"])
                        else "The batch mix does not explain the electrical change. ") if min(a["n_fc"], b["n_fc"]) >= MIN_N \
                    and abs(b["e"] - a["e"]) * 100 >= YIELD_FLAG_PP else ""
                txt += f"Removed (Unhappy / Graveyard / stuck) {a['rm']:.0%} → {b['rm']:.0%} of outcomes."
                self.points["yield"].append(txt)
        else:
            self.points["yield"].append(f"Few outcomes (n = {len(o0)} → {len(o1)}): yield changes between the "
                                        "windows are not significant.")
        early = int((o1["_outcome"] == "unhappy_incomplete").sum())
        if early >= 3:
            self.points["backlog"].append(
                f"{early} modules moved to Unhappy before Final Cold in the last {self.days} d: waiting for a "
                "decision, rework, or test capacity?")
        late = int((o1["_outcome"] == "unhappy_complete").sum())
        if late >= 3:
            self.points["outcomes"].append(f"{late} modules moved to Unhappy after their Final Cold in the last "
                                            f"{self.days} d: what was found after QC?")
        fc0, fc1 = (int((o["_outcome"] == "fc").sum()) for o in (o0, o1))
        if fc0 and abs(fc1 - fc0) >= max(10, 0.25 * fc0):
            self.points["completion"].append(f"Final Cold completions {fc0} → {fc1} ({(fc1 - fc0) / fc0:+.0%}).")
        tt = {k: self.completion(w).loc[lambda x: x["fc"], "days"] for k, w in (("p", "prev"), ("c", "cur"))}
        if min(len(tt["p"]), len(tt["c"])) >= MIN_N and abs(tt["c"].median() - tt["p"].median()) >= 15:
            self.points["completion"].append(
                f"Median assembly → first Final Cold {tt['p'].median():.0f} → {tt['c'].median():.0f} d for modules "
                f"completing in each window: which sites / stages changed (time per site plot)?")

    # -- 2. pace vs target ---------------------------------------------------
    def pace(self) -> str:
        build = load_module_targets("build").get(self.c)
        deliver = load_module_targets("deliver").get(self.c)
        m_asm = max((ASSEMBLY_END - self.ref).days / DAYS_PER_MONTH, 0.1)
        m_done = max((COMPLETION_END - self.ref).days / DAYS_PER_MONTH, 0.1)
        per_month = self.days / DAYS_PER_MONTH
        lc = TIER_COLS["loadable"]
        rate = {"asm": {k: len(self.assembled(k)) / per_month for k in self.win},
                "qc": {k: len(self.outcomes(k)) / per_month for k in self.win},
                "ld": {k: int((self.outcomes(k)[lc] == 1).sum()) / per_month for k in self.win}}
        asm_total, n_out = len(self.a), len(self.d)
        loadable_total = int((self.d[lc] == 1).sum())
        y_cur = self.ly(self.outcomes("cur"))
        lines = ["| | Value |", "|---|---|"]
        for key, lbl in (("asm", "Assembled"), ("qc", "Through QC (Final Cold or later, Unhappy, Graveyard, stuck)"),
                         ("ld", "Loadable")):
            n0, n1 = (round(rate[key][k] * per_month) for k in ("prev", "cur"))
            lines.append(f"| {lbl}, previous → last {self.days} d | {n0} → {n1} "
                         f"({rate[key]['prev']:.0f} → {rate[key]['cur']:.0f} / month) |")
        need = {}
        if build:
            left_a, left_q = max(build - asm_total, 0), max(build - n_out, 0)
            need["asm"], need["qc"] = left_a / m_asm, left_q / m_done
            lines += [f"| Still to assemble by {ASSEMBLY_END:%d %b %Y} ({m_asm:.1f} months): build target {build} − "
                      f"{asm_total} assembled | {left_a} → **{need['asm']:.0f} / month** |",
                      f"| Still to complete by {COMPLETION_END:%d %b %Y} ({m_done:.1f} months): build target {build} − "
                      f"{n_out} through QC | {left_q} → **{need['qc']:.0f} / month** |"]
        if deliver:
            left_l = max(deliver - loadable_total, 0)
            need["ld"] = left_l / m_done
            lines.append(f"| Loadable still needed by {COMPLETION_END:%d %b %Y}: deliver target {deliver} − "
                         f"{loadable_total} loadable | {left_l} → **{need['ld']:.0f} / month** |")
        if build and deliver and y_cur == y_cur:
            proj = loadable_total + y_cur * max(build - n_out, 0)
            lines.append(f"| Projected loadable at build target: {loadable_total} + last-{self.days}-d yield "
                         f"({y_cur:.0%}) × {max(build - n_out, 0)} not yet through QC | {proj:.0f} "
                         f"({proj - deliver:+.0f} vs deliver) |")
            if proj < deliver:
                self.points["modules"].append(
                    f"At the last-{self.days}-d yield ({y_cur:.0%}) the build target gives ~{proj:.0f} loadable "
                    f"quads, {deliver - proj:.0f} short of the deliver target ({deliver}): more modules to build, "
                    "or a yield recovery (which BM batches are coming)?")
        what = {"asm": "assembly", "qc": "through QC", "ld": "loadable"}
        short = [f"{what[k]} {rate[k]['cur']:.0f} vs {n:.0f}" for k, n in need.items() if rate[k]["cur"] < 0.9 * n]
        if short:
            self.points["modules"].append(f"Below the pace the targets need (per month, last {self.days} d vs needed): "
                                          + "; ".join(short) + ". What limits it: parts, people, tooling or test "
                                          "capacity?")
        if need and all(rate[k]["cur"] >= 0.9 * n for k, n in need.items()):
            self.points["modules"].append("All three rates are at or above what the targets need: keep the pace "
                                          "(any risks ahead: holidays, parts, people)?")
        return "\n".join(lines)

    def activity(self) -> str:
        """Distinct modules signing off each key stage, per site of the sign-off: last vs previous window
        (as the website's Recent Activity table, which covers 30 days; Japan: Final Warm for Parylene)."""
        a = self.a
        rows = {}
        # Same dating as the rest of the report: Assembly = MODULE.cts; Final Cold = reached Final Cold or
        # later, dated by the Final Cold E_SUMMARY (as the yield). Middle stages: earliest sign-off.
        fc_date = self.d.loc[self.d["_outcome"] == "fc", "_date"].reindex(a.index)
        for stage, col in ACTIVITY_STAGES:
            eff = stage
            if stage == "MODULE/PARYLENE_UNMASKING" and self.c == "PIXEL_MODULE_JAPAN":
                eff = "MODULE/FINAL_WARM"
            if stage == "MODULE/INIT":
                ts = a["_asm"]
            elif stage == "MODULE/FINAL_COLD":
                ts = fc_date
            else:
                ts = pd.to_datetime(a["MODULE.stages"].apply(
                    lambda st: get_earliest_stage_timestamp(st, eff) if st is not None and not isinstance(st, float)
                    else None), utc=True, errors="coerce")
            for key in self.win:
                m = self._in(ts, key)
                sites = [get_stage_institution(i, l if l is not None and not isinstance(l, float) else [], eff)
                         for i, l in zip(a.loc[m, "MODULE.institution_code"], a.loc[m, "MODULE.locations"])]
                for site, n in pd.Series(sites, dtype=object).value_counts().items():
                    rows.setdefault(site, {})[(col, key)] = n
        t = pd.DataFrame.from_dict(rows, orient="index").fillna(0).astype(int).sort_index()
        if not len(t):
            return "_no sign-offs in either window_"
        for _, col in ACTIVITY_STAGES:
            p = t[(col, "prev")] if (col, "prev") in t else pd.Series(0, index=t.index)
            c = t[(col, "cur")] if (col, "cur") in t else pd.Series(0, index=t.index)
            if p.sum() and abs(c.sum() - p.sum()) >= max(10, 0.25 * p.sum()):
                self.points["completion"].append(f"{col} sign-offs {p.sum()} → {c.sum()} "
                                               f"({(c.sum() - p.sum()) / p.sum():+.0%}).")
            for site in t.index[(p >= 10) & (c == 0)]:
                self.points["completion"].append(f"No {col} sign-offs at {site} in the last {self.days} d "
                                               f"({p[site]} before): moved elsewhere, paused, or not signed off?")
        t.loc["**Total**"] = t.sum()
        out = pd.DataFrame(index=t.index)
        for _, col in ACTIVITY_STAGES:
            p, c = t.get((col, "prev"), 0), t.get((col, "cur"), 0)
            out[col] = [f"{x} → **{y}**" for x, y in zip(p if hasattr(p, "__iter__") else [0] * len(t),
                                                         c if hasattr(c, "__iter__") else [0] * len(t))]
        out.index.name = "Site"
        return _md_table(out)

    # -- 3. by site ------------------------------------------------------------
    def by_site(self) -> str:
        rows = []
        sites = sorted(set(self.a["MODULE.institution_code"].dropna()))
        for s in sites:
            r = {"Site": s}
            for key, tag in (("prev", "prev"), ("cur", "last")):
                o = self.outcomes(key)
                o = o[o["MODULE.institution_code"] == s]
                asm = self.assembled(key)
                n, k = len(o), int((o[TIER_COLS["loadable"]] == 1).sum())
                r[f"Assembled ({tag})"] = int((asm["MODULE.institution_code"] == s).sum())
                r[f"Outcomes ({tag})"] = n
                r[f"Loadable ({tag})"] = _pct(k, n)
                if key == "cur":
                    r["U / G / stuck (last)"] = "{} / {} / {}".format(
                        int(o["_outcome"].str.startswith("unhappy").sum()),
                        int((o["_outcome"] == "graveyard").sum()), int((o["_outcome"] == "stuck").sum()))
            if any(v for k, v in r.items() if k.startswith(("Assembled", "Outcomes"))):
                o1 = self.outcomes("cur")
                o1 = o1[o1["MODULE.institution_code"] == s]
                sp = self.split(o1)
                r["Electrical at FC: observed / BM-batch expected (last)"] = (
                    f"{sp['e']:.0%} / {sp['e_exp']:.0%}" if sp["n_fc"] else "—")
                rows.append(r)
                self._site_points(s)
        return _md_table(pd.DataFrame(rows), index=False)

    def _site_points(self, site: str) -> None:
        o = {k: self.outcomes(k)[lambda x: x["MODULE.institution_code"] == site] for k in self.win}
        sp = {k: self.split(v) for k, v in o.items()}
        c = self.split(self.outcomes("cur"))
        b = sp["cur"]
        if b["n_fc"] >= MIN_N and abs(b["e"] - b["e_exp"]) * 100 >= SITE_FLAG_PP:
            word = "below" if b["e"] < b["e_exp"] else "above"
            self.points["site"].append(
                f"{site}: electrical yield at Final Cold {b['e']:.0%} (n = {b['n_fc']}, last {self.days} d), {word} "
                f"the {b['e_exp']:.0%} its BM batches reach elsewhere: "
                + ("testing / handling at the site, or a bad sub-lot?" if word == "below" else "what works well here?"))
        if b["n"] >= MIN_N and c["n"] and (b["rm"] - c["rm"]) * 100 >= SITE_FLAG_PP:
            self.points["site"].append(
                f"{site}: {b['rm']:.0%} of outcomes removed (Unhappy / Graveyard / stuck) vs {c['rm']:.0%} for the "
                f"cluster (n = {b['n']}): handling or process at the site, not the batch.")

    # -- 4. by BM batch --------------------------------------------------------
    def by_batch(self) -> str:
        o = self.outcomes("cur")
        if not len(o):
            return "_no outcomes in the window_"
        c = self.split(o)
        rows = []
        for b, g in o.groupby("BARE_MODULE_0.batch_number"):
            k = int((g[TIER_COLS["loadable"]] == 1).sum())
            top = g.loc[g["_cat"].notna(), "_cat"].value_counts()
            rows.append({"BM batch": short_batch_label(b), "Outcomes": len(g), "Loadable": _pct(k, len(g)),
                         "Unhappy": int(g["_outcome"].str.startswith("unhappy").sum()),
                         "Graveyard": int((g["_outcome"] == "graveyard").sum()),
                         "Stuck": int((g["_outcome"] == "stuck").sum()),
                         "Main loss": f"{top.index[0]} ({top.iloc[0]})" if len(top) else "—"})
            sp = self.split(g)
            if sp["n_fc"] >= MIN_N and c["e"] == c["e"] and sp["e"] < c["e"] - BATCH_FLAG_PP / 100:
                ref = self.batch_e_other.get(b, np.nan)
                where = (f"it reaches {ref:.0%} at Final Cold at the other clusters, so "
                         + ("the batch itself is weak" if ref < c["e"] - BATCH_FLAG_PP / 100 * 0.5
                            else "the problem looks specific to this cluster")) if ref == ref else "too few modules of this batch elsewhere to tell batch from site"
                self.points["batch"].append(
                    f"BM batch {short_batch_label(b)}: electrical yield at Final Cold {sp['e']:.0%} (n = {sp['n_fc']}) vs "
                    f"{c['e']:.0%} for the cluster; {where}. Main loss: {rows[-1]['Main loss']}.")
        t = pd.DataFrame(rows).sort_values("Outcomes", ascending=False)
        return _md_table(t, index=False)

    # -- 5. failure drivers ----------------------------------------------------
    def drivers(self) -> str:
        cnt, ns = {}, {}
        for key in ("prev", "cur"):
            o = self.outcomes(key)
            ns[key] = len(o)
            cnt[key] = o["_cat"].value_counts()
        cats = sorted(set(cnt["prev"].index) | set(cnt["cur"].index),
                      key=lambda c: -cnt["cur"].get(c, 0))
        rows = [{"Category (highest-priority failing test)": c,
                 f"Previous {self.days} d": f"{cnt['prev'].get(c, 0)} ({_pct(cnt['prev'].get(c, 0), ns['prev'])})",
                 f"Last {self.days} d": f"{cnt['cur'].get(c, 0)} ({_pct(cnt['cur'].get(c, 0), ns['cur'])})"}
                for c in cats]
        if cats and ns["cur"] >= MIN_N:
            grow = max(cats, key=lambda c: cnt["cur"].get(c, 0) / ns["cur"]
                       - (cnt["prev"].get(c, 0) / ns["prev"] if ns["prev"] else 0))
            d_pp = 100 * (cnt["cur"].get(grow, 0) / ns["cur"]
                          - (cnt["prev"].get(grow, 0) / ns["prev"] if ns["prev"] else 0))
            if d_pp >= YIELD_FLAG_PP:
                self.points["outcomes"].append(f"Biggest growing loss: **{grow}**, {d_pp:+.0f} pp of outcomes "
                                   f"({cnt['prev'].get(grow, 0)} → {cnt['cur'].get(grow, 0)} modules).")
        miss = int(cnt["cur"].get("Missing data only", 0))
        if miss >= 3:
            self.points["yield"].append(f"{miss} modules in the last {self.days} d are not loadable only because "
                                           "test data are missing: upload or retest? (appendix B)")
        # most frequent individual cuts in the current window
        cuts = collections.Counter(c for s in self.outcomes("cur")["_cuts"] for c in s)
        cut_rows = [{"Cut": _cut_label(c), "Modules failing it": n} for c, n in cuts.most_common(10)]
        out = _md_table(pd.DataFrame(rows), index=False)
        out += f"\n\nMost frequent individual cuts among the last {self.days} d's non-loadable modules " \
               "(a module can fail several):\n\n" + _md_table(pd.DataFrame(cut_rows), index=False)
        return out

    # -- 6. WIP and stock ------------------------------------------------------
    def wip(self) -> str:
        a = self.a[~self.a["MODULE.currentStage_code"].isin(FC_STAGES | UG_STAGES)].copy()
        if not len(a):
            return "_no open modules_", ""
        age = (self.ref - a["_asm"]).dt.days
        a["_age"] = pd.cut(age, [-1] + [b for b, _ in AGE_BINS], labels=[l for _, l in AGE_BINS])
        t = pd.crosstab(a["MODULE.currentStage_code"], a["_age"]).reindex(columns=[l for _, l in AGE_BINS],
                                                                          fill_value=0)
        order = [s for s in STAGE_ORDER if s in t.index] + sorted(s for s in t.index if s not in STAGE_ORDER)
        t = t.loc[order]
        t.index = [_short_stage(s) for s in t.index]
        t["Total"] = t.sum(axis=1)
        idle = (self.ref - a["_last_change"]).dt.days
        t["Median days since last sign-off"] = idle.groupby(
            a["MODULE.currentStage_code"].map(_short_stage)).median().round().reindex(t.index)
        t.loc["**Total**"] = list(t.drop(columns="Median days since last sign-off").sum()) + [round(idle.median())]
        t.index.name = "Current stage"
        n_stuck = int(a[STUCK_COL].sum()) if STUCK_COL in a else 0
        q = t.drop(index="**Total**")["Total"].sort_values(ascending=False)
        if len(q) and q.iloc[0] >= 10:
            st = q.index[0]
            self.points["completion"].append(
                f"Largest queue: {st}, {q.iloc[0]} open modules ({q.iloc[0] / q.sum():.0%} of open; median "
                f"{t.at[st, 'Median days since last sign-off']:.0f} d since their last sign-off). Can it be sped up?")
        old = int((age > STUCK_MIN_AGE_DAYS).sum())
        if old >= 5:
            self.points["completion"].append(f"{old} open modules assembled more than {STUCK_MIN_AGE_DAYS} d ago "
                               f"({n_stuck} of them stuck: no sign-off for > 90 d). Plan for each?")
        unh = self.a[self.a["MODULE.currentStage_code"] == "MODULE/UNHAPPY"]
        wait = (self.ref - unh["_last_change"]).dt.days
        txt = _md_table(t.astype(object))
        note = (f"Currently Unhappy: **{len(unh)}** (median {wait.median():.0f} d since moved; "
                f"{(wait > 60).sum()} > 60 d)." if len(unh) else "Currently Unhappy: **0**.")
        if (wait > 60).sum() >= 5:
            self.points["backlog"].append(f"{(wait > 60).sum()} modules have sat in Unhappy for more than 60 d: "
                               "decide (rework / Graveyard / accept)?")
        return txt, note

    def unusual_drivers(self) -> None:
        """Failure categories much more common here than at the other clusters (last window)."""
        lo, hi = self.win["cur"]
        w = self.d_all[(self.d_all["_date"] > lo) & (self.d_all["_date"] <= hi)]
        mine = w["MODULE.cluster_code"] == self.c
        n_m, n_o = int(mine.sum()), int((~mine).sum())
        if n_m < MIN_N or n_o < MIN_N:
            return
        r_m = w.loc[mine, "_cat"].value_counts() / n_m
        r_o = w.loc[~mine, "_cat"].value_counts() / n_o
        odd = [(c, r, r_o.get(c, 0.0)) for c, r in r_m.items()
               if r * n_m >= 5 and r - r_o.get(c, 0.0) >= 0.05 and r >= 2 * r_o.get(c, 0.0)]
        if odd:
            odd.sort(key=lambda x: x[2] - x[1])
            self.points["yield"].append(
                f"Unusual compared with the other clusters (share of outcomes, last {self.days} d): "
                + "; ".join(f"**{c}** {r:.0%} vs {o:.0%}" for c, r, o in odd[:3]) + ".")

    def problem_points(self) -> None:
        """Backlog (newly stuck) and Graveyard Modules points."""
        o0, o1 = self.outcomes("prev"), self.outcomes("cur")
        st = o1[o1["_outcome"] == "stuck"]
        if len(st) >= 3:
            where = ", ".join(f"{_short_stage(k)} {v}" for k, v in st["MODULE.currentStage_code"].value_counts()
                              .head(3).items())
            self.points["backlog"].append(f"{len(st)} modules became stuck in the last {self.days} d ({where}): "
                                           "really stalled, or done but not signed off? (appendix C)")
        g0, g1 = o0[o0["_outcome"] == "graveyard"], o1[o1["_outcome"] == "graveyard"]
        if len(g1) or len(g0):
            sites = ", ".join(f"{k} {v}" for k, v in g1["MODULE.institution_code"].value_counts().items())
            line = f"Moved to Graveyard: {len(g0)} → {len(g1)}" + (f" (last {self.days} d: {sites})." if sites else ".")
            flags = collections.Counter(
                re.sub(r"FECHIP\d", "FECHIP*", f) for fl in g1["MODULE.flags"]
                if fl is not None and not isinstance(fl, float) for f in set(fl) if str(f).startswith("BAD"))
            if flags:
                line += " Most common BAD flags: " + ", ".join(f"{k} ({v})" for k, v in flags.most_common(3)) + "."
            if len(g1) >= 3:
                line += " Graveyard losses are mostly handling / process, not the batch: which step?"
            self.points["outcomes"].append(line)

    def stock(self) -> str:
        path = INVENTORY / "module_stage_tally.csv"
        if not path.exists():
            return "_web/inventory/module_stage_tally.csv missing: run `make inventory`_"
        t = pd.read_csv(path, index_col=0)
        row = INV_NAME.get(self.c)
        if row not in t.index:
            return "_cluster not in the inventory table_"
        flex, bm = int(t.at[row, "Unasm. Flex"]), int(t.at[row, "Unasm. BM"])
        per_week = len(self.assembled("cur")) / self.days * 7
        weeks = min(flex, bm) / per_week if per_week else np.inf
        if weeks < LOW_STOCK_WEEKS:
            short = "bare modules" if bm < flex else "flexes"
            wk = "Less than 1 week" if weeks < 1.5 else f"Only ~{weeks:.0f} weeks"
            self.points["inventory"].append(f"{wk} of {short} in stock at the current pace "
                               f"({bm} BMs, {flex} flexes, {per_week:.0f} assembled/week).")
        date = pd.Timestamp(path.stat().st_mtime, unit="s").date()
        return (f"| Unassembled flexes | Unassembled bare modules | Assembled / week (last {self.days} d) | "
                f"Weeks of stock (limiting part) |\n|---|---|---|---|\n"
                f"| {flex} | {bm} | {per_week:.1f} | {weeks:.0f} |\n\n"
                f"_From the website inventory table ({path.name}, {date})._")

    # -- appendix -----------------------------------------------------------------
    def triage(self) -> tuple[str, pd.DataFrame]:
        ev = []
        for key in ("prev", "cur"):
            o = self.outcomes(key).copy()
            o["_window"] = key
            ev.append(o)
        ev = pd.concat(ev)
        ev["_flags"] = ev["MODULE.flags"].apply(
            lambda f: ", ".join(sorted(f)) if f is not None and not isinstance(f, float) else "")
        ev["_cutlist"] = ev["_cuts"].apply(lambda s: "; ".join(sorted(_cut_label(c) for c in s)))
        csv = pd.DataFrame({
            "serial": ev["MODULE.serialNumber"], "window": ev["_window"],
            "site": ev["MODULE.institution_code"], "bm_batch": ev["BARE_MODULE_0.batch_number"],
            "assembled": ev["_asm"].dt.date, "outcome_date": ev["_date"].dt.date,
            "outcome": ev["_outcome"].map(OUTCOME_LABEL), "current_stage": ev["MODULE.currentStage_code"],
            "stage_before": ev["_prev_stage"],
            **{f"{c}": (ev[TIER_COLS[c]] == 1) for c, _ in TIERS},
            "category": ev["_cat"], "cuts": ev["_cutlist"], "flags": ev["_flags"]})
        cur = ev[ev["_window"] == "cur"]

        def tbl(df, extra):
            t = pd.DataFrame({"Serial": df["MODULE.serialNumber"], "Site": df["MODULE.institution_code"],
                              "BM batch": df["BARE_MODULE_0.batch_number"].map(short_batch_label), **extra(df)})
            return _md_table(t.sort_values(["Site", "Serial"]), index=False)

        bad = cur[~cur["_outcome"].isin(["fc", "stuck"])].sort_values("_date")  # stuck: list C
        parts = [f"### A. Moved to Unhappy / Graveyard, last {self.days} d ({len(bad)})\n\n",
                 tbl(bad, lambda df: {"Date": df["_date"].dt.date, "Outcome": df["_outcome"].map(OUTCOME_LABEL),
                                      "Stage before": df["_prev_stage"].map(_short_stage),
                                      "Category": df["_cat"].fillna("— (loadable)"),
                                      "Cuts": df["_cutlist"].str.slice(0, 90), "Flags": df["_flags"]})]
        nl = cur[(cur["_outcome"] == "fc") & (cur[TIER_COLS["loadable"]] != 1)]
        parts += [f"\n\n### B. Reached Final Cold but not loadable, last {self.days} d ({len(nl)})\n\n",
                  tbl(nl, lambda df: {"FC date": df["_date"].dt.date, "Category": df["_cat"],
                                      "Cuts": df["_cutlist"].str.slice(0, 120)})]
        a = self.a
        stuck = a[a.get(STUCK_COL, False) == True]  # noqa: E712
        parts += [f"\n\n### C. Currently stuck (all time, {len(stuck)})\n\n",
                  tbl(stuck, lambda df: {"Assembled": df["_asm"].dt.date,
                                         "Stage": df["MODULE.currentStage_code"].map(_short_stage),
                                         "Last sign-off": df["_last_change"].dt.date,
                                         "Location": df["MODULE.currentLocation_code"]})]
        return "".join(parts), csv

    # -- assemble ------------------------------------------------------------------
    def _copy(self, src: Path, dest_dir: Path, stale: list[str]) -> str:
        if src.stat().st_mtime < GRADED_PARQUET.stat().st_mtime:
            stale.append(src.name)
        dest_dir.mkdir(exist_ok=True)
        shutil.copy2(src, dest_dir / src.name)
        return f"{dest_dir.name}/{src.name}"

    def completion(self, key: str) -> pd.DataFrame:
        """Modules completing in window `key`, for the time-to-completion numbers. Completion = the module's
        FIRST Final-Cold-or-later sign-off (later Final Colds are recoveries, studied separately); modules
        that never reached Final Cold complete at their first move to Unhappy / Graveyard. Time runs from
        the first MODULE/INIT. Columns: days, event, legs, fc (True if the completion is a Final Cold)."""
        if key in self._completion:
            return self._completion[key]
        rows = {}
        for idx, r in self.a.iterrows():
            h = sorted(_history(r["MODULE.stages"]), key=lambda x: x[1])
            init = next((t for c, t in h if c == "MODULE/INIT"), pd.NaT)
            if pd.isna(init):
                continue
            done = next((t for c, t in h if c in FC_STAGES and t >= init), pd.NaT)
            fc = pd.notna(done)
            if not fc:
                done = next((t for c, t in h if c in UG_STAGES and t >= init), pd.NaT)
            if pd.isna(done) or not self._in(pd.Series([done]), key).iloc[0]:
                continue
            # an Unhappy / Graveyard spell before the first Final Cold doesn't stop the clock ('Other')
            h2 = [("MODULE/EARLIER_UNHAPPY" if (c in DONE_CODES and t < done) else c, t) for c, t in h if t <= done]
            rows[idx] = {"days": (done - init).total_seconds() / 86400, "event": True, "fc": fc,
                         "legs": _legs(h2, init, done, r["MODULE.institution_code"], r["MODULE.locations"])}
        out = pd.DataFrame.from_dict(rows, orient="index", columns=["days", "event", "legs", "fc"])
        self._completion[key] = out
        return out

    def time_per_site(self, dest_dir: Path) -> Path | None:
        """Time per site and stage (website plot_by_site_visited) for the modules that completed in the last
        window: the window's outcomes (Final Cold or later, Unhappy, Graveyard) except stuck ones. Time runs
        from assembly to the first completing sign-off."""
        coh = self.completion("cur")
        if not len(coh):
            return None
        dest_dir.mkdir(exist_ok=True)
        name = f"time_per_site_last{self.days}d_{self.name}.png"
        label = self.name.replace("_", " ")
        plot_by_site_visited(coh, label, name, out_dir=dest_dir, min_site_n=5,
                             title=f"{label} quads completed in the last {self.days} d "
                                   f"({self._wlabel('cur')}) — time spent per site")
        return dest_dir / name

    def _inventory_csv(self, name: str) -> str | None:
        path = INVENTORY / name.format(c=self.c)
        if not path.exists():
            return None
        t = pd.read_csv(path, index_col=0)
        t.index.name = t.index.name or ""
        return _md_table(t)

    def write(self) -> str:
        date = f"{self.ref:%Y-%m-%d}"
        stem = f"{self.name}_{date}"
        plot_dir, stale = OUTPUT / f"{stem}_plots", []

        headline, pace, site = self.headline(), self.pace(), self.by_site()
        drivers, activity = self.drivers(), self.activity()
        self.by_batch()  # discussion flags only
        self.problem_points()
        _, unhappy = self.wip()
        stock = self.stock()
        loc = self._inventory_csv("location_inventory_{c}.csv")
        self.unusual_drivers()
        # Report text per section: (before the plots, after the plots)
        text = {
            "modules": (f"**Pace vs targets**\n\n{pace}", ""),
            "inventory": (f"**Stock**\n\n{stock}", f"**Location summary** (website table)\n\n{loc}" if loc else ""),
            "completion": (f"**Modules through key stages, previous → last {self.days} d** (by site where the stage "
                           f"was done; Assembled and Final Cold dated as on the other pages)\n\n{activity}", ""),
            "outcomes": (headline, ""),
            "backlog": ("", unhappy),
        }
        sections = []
        for sec, title, plots in SECTIONS:
            before, after = text.get(sec, ("", ""))
            imgs = []
            for tmpl, cap in plots:
                cap = cap.format(d=self.days)
                if tmpl == "@time_per_site":
                    f = self.time_per_site(plot_dir)
                    if f is not None:
                        imgs.append(f"![{cap}]({plot_dir.name}/{f.name})")
                    continue
                f = PLOTS / tmpl.format(s=self.name, c=self.c)
                if f.exists():
                    imgs.append(f"![{cap}]({self._copy(f, plot_dir, stale)})")
            def rank(p):
                return next((i for i, k in enumerate(POINT_PRIORITY) if p.startswith(k) or k in p[:40]), 99)
            pts = [p for grp in SECTION_POINTS[sec]
                   for p in sorted(self.points.get(grp, []), key=rank)[:MAX_POINTS.get(grp, 99)]]
            if pts:
                before = "**For discussion**\n\n" + "\n".join(f"- {p}" for p in pts) + (f"\n\n{before}" if before else "")
            if not (before or after or imgs):
                continue
            # Images on consecutive lines are laid out side by side by md_to_pdf.py.
            sections.append((title.format(d=self.days), "\n\n".join(x for x in (before, "\n".join(imgs), after) if x)))
        appendix, csv = self.triage()
        appendix += f"\n\n### D. Failure categories, last {self.days} d vs previous {self.days} d\n\n{drivers}"
        csv.to_csv(OUTPUT / f"{stem}_modules.csv", index=False)
        # Discussion points are shown at the top of each tab; also collected in _points.md (skill / internal use).
        pts = "\n\n".join(f"## {tab}\n\n" + "\n".join(f"- {p}" for p in v) for tab, v in self.points.items() if v)
        (OUTPUT / f"{stem}_points.md").write_text(f"# {self.name}: automatic discussion points ({date})\n\n"
                                                  f"{pts or 'No automatic flags raised.'}\n")
        note = (f"  \n_Note: {len(stale)} website plots are older than the graded parquet; run `make website` "
                "and regenerate._" if stale else "")
        md = [f"# {self.name}: quad module production report",
              f"**Last {self.days} days:** {self._wlabel('cur')}  \n**Previous {self.days} days:** "
              f"{self._wlabel('prev')}  \n**Data:** PDB export of {date} (graded {data_date_str()}), "
              f"same yield rules as the production website.{note}"]
        for i, (title, body) in enumerate(sections):
            md.append(("\\newpage\n\n" if i else "") + f"## {title}\n\n{body}")
        md.append("## Definitions\n\n"
                  "- **Outcome**: a module reaching Final Cold or later, moved to Unhappy or Graveyard, or becoming "
                  f"stuck (open, assembled > {STUCK_MIN_AGE_DAYS} d ago, no sign-off for > 90 d; counted as failed). "
                  "Dated by the Final Cold E_SUMMARY, the move to Unhappy/Graveyard, or the date it became stuck.\n"
                  "- **Yield** = modules passing the tier / outcomes in the window. Loadable allows up to 5% bad "
                  "pixels per chip; *no non-el. req.* ignores the non-electrical requirements.\n"
                  "- **Assembled** = module creation in the PDB (`MODULE.cts`). **Site** = assembly institution.\n"
                  "- **Category** = the highest-priority failing test (Yield Drivers tab); Unhappy/Graveyard "
                  "modules that left the flow without a failed test are listed as such.")
        md.append(f"\\newpage\n\n## Appendix: module lists for triage\n\n"
                  f"Full list with both windows: `{stem}_modules.csv`.\n\n{appendix}")
        out = OUTPUT / f"{stem}.md"
        out.write_text("\n\n".join(md) + "\n")
        return str(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cluster", required=True,
                    help="short name (UK, Japan, CERN_JAPAN, Germany_BMBF, ...), cluster code, or 'all'")
    ap.add_argument("--days", type=int, default=60, help="window length in days (default 60)")
    args = ap.parse_args()
    by_short = {v.lower(): k for k, v in SHORT.items()}
    if args.cluster.lower() == "all":
        clusters = list(SHORT)
    else:
        c = by_short.get(args.cluster.lower()) or args.cluster.upper()
        if c not in SHORT:
            sys.exit(f"unknown cluster {args.cluster!r}; choose from {', '.join(SHORT.values())} or all")
        clusters = [c]
    d, allq, ref = load()
    for c in clusters:
        r = ClusterReport(c, d, allq, ref, args.days)
        print("Saved:", r.write())


if __name__ == "__main__":
    main()
