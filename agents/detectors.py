#!/usr/bin/env python3
"""Nightly change detectors for ITk pixel quad module production (no AI calls).

Runs after the website is published. Computes a fixed set of production metrics, compares each with its own
recent history and writes the changes worth a look, with effect size and significance:

  /data/karri/itkpixel-agents/detectors/<data-date>.json   one record per metric x group x window
  /data/karri/itkpixel-agents/detectors/<data-date>.md     short human summary, flagged items first

A triage agent reads the flags together with the findings ledger (docs/findings/). Flags must be few and
meaningful, so every flag needs a minimum n, a minimum effect size *and* significance after a Benjamini-Hochberg
correction over all tests of the run. 'strong' = a clear, sizeable change with enough n; 'watch' = borderline.

Metrics (definitions in DEFINITIONS below and in BUILD_NOTES.md):
   1 yield          loadable yield of completed quads, last 30 / 60 d vs the previous 180 d, per cluster / BM batch
   2 failure_mix    failure category of newly failed quads (yield-drivers categories), last 60 d vs previous 180 d
   3 ug_inflow      moves to Unhappy / Graveyard per cluster, last 7 / 28 d vs previous 84 d; bulk days apart
   4 unhappy_backlog open Unhappy episodes per cluster: size, ages, growth over 3+ weeks
   5 throughput     quads assembled (MODULE.cts) and first-Final-Cold-completed, last 7 / 28 d vs previous 56 d
   6 time_to_completion  median days MODULE.cts -> first Final Cold, last 60 d vs previous 180 d
   7 etest_drift    tuned threshold / tuned noise / bad pixels at FC and FW per test site and thickness,
                    last 30 d vs previous 90 d, as residuals from the BM-flavour reference (Micron150 separate)
   8 new_version    YARR / analysis versions new at a site since the last run
   9 loading_failures  Unhappy / Graveyard moves at loading sites or after a loaded stage
  10 flex_qc        flex QC Ready share of decisions per QC site, last 60 d vs previous 180 d
  11 data_check     parquet rows / columns vs the previous run; required columns missing or newly empty

Usage:
  python3 agents/detectors.py                 # current export -> <out>/<data-date>.{json,md}
  python3 agents/detectors.py --as-of 2026-07-01   # back-test: event metrics cut at that date
                                                   # -> <out>/backtest/asof_<date>.{json,md}
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import resource
import subprocess
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from scipy import stats

from itkprod.paths import DATA, METADATA, ROOT

sys.path[:0] = [str(ROOT / "monitoring"), str(ROOT / "studies" / "retests")]

from itkprod.grading import (  # noqa: E402
    FC_DATE_COL,
    FC_STAGES,
    LOADABLE_COL,
    PARQUET,
    SHORT,
    STUCK_COL,
    compact_batch_label,
    data_date_str,
    load_quads,
)

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=UserWarning, message=".*PeriodArray.*")
pd.options.mode.chained_assignment = None

OUT_DIR = Path(os.environ.get("ITKPROD_DETECTOR_DIR", "/data/karri/itkpixel-agents/detectors"))

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

BULK_MIN = 15                 # moves of one kind by one cluster on one day = bulk day (agents/checklist.md)
TOGGLE_DAYS = 1.0             # a UG move undone within a day is a bookkeeping toggle
MIN_N = 20                    # minimum recent n for any flag
Q_WATCH, Q_STRONG, Q_WATCH_BIG = 0.05, 0.01, 0.10
LOADED_PREFIXES = ("OB_LOADED_MODULE_CELL/", "LLS/")
HOLIDAYS = [("12-20", "01-06"), ("08-01", "08-25")]   # (month-day) windows overlapping these get 'holiday'
                                                     # (Christmas / New Year shutdown, August holidays)
KNOWN_BULK = {   # (cluster short, day, kind) -> what it was (agents/checklist.md)
    ("Japan", "2026-06-18", "UNHAPPY"): "known: Japan clean-up of old HPK batches (114 quads)",
    ("Japan", "2026-06-18", "GRAVEYARD"): "known: Japan clean-up of old HPK batches",
    ("CERN_JAPAN", "2026-10-06", "GRAVEYARD"): "known: Japan-CERN cell-isolation write-off",
    ("CERN_JAPAN", "2026-10-07", "GRAVEYARD"): "known: Japan-CERN cell-isolation write-off",
    ("Japan", "2026-10-06", "GRAVEYARD"): "known: Japan-CERN cell-isolation write-off (modules not reclassified)",
    ("Japan", "2026-10-07", "GRAVEYARD"): "known: Japan-CERN cell-isolation write-off (modules not reclassified)",
    ("*", "2026-10-06", "GRAVEYARD"): "known: Japan-CERN cell-isolation write-off (any grouping, e.g. loading site)",
    ("*", "2026-10-07", "GRAVEYARD"): "known: Japan-CERN cell-isolation write-off (any grouping, e.g. loading site)",
    ("France", "2026-10-15", "GRAVEYARD"): "known: France sensor cleavage in one batch of parylene-coated modules "
                                           "(24 quads; user, 2026-12-14)",
}

FLEX_KNOWN_BULK = {   # (flex QC site code, day) -> what it was (user / triage, 2026-12-14)
    ("PUC", "2026-11-16"): "known: HR1 batch written off at PUC (Graveyard / Unhappy)",
    ("OKLAHOMA", "2026-11-20"): "known: GO2 batch written off at Oklahoma (Graveyard)",
}
KNOWN_HOLDS = {   # (cluster short, batch label) -> why its idle modules are not a loss (user, 2026-12-14)
    ("Japan", "HPK 54"): "known: HPK 54 quads deliberately on hold at HR since Jun 2026",
}
# Bare-module reception metrology recorded as all zeros (BMBF, Bonn, receptions Jan-Sep 2026): placeholder records,
# known to the user; the grading will be changed to treat them as missing (2026-12-14). Until then a module whose only
# failing cuts are bare-module metrology with a zero record is 'unknown', left out of the yield / failure-mix trends.
ZERO_BM_COLS = [f"BARE_MODULE_0.BAREMODULERECEPTION.QUAD_BARE_MODULE_METROLOGY.{c}"
                for c in ("FECHIPS_X", "FECHIPS_Y", "SENSOR_X")]
ZERO_BM_CUT_PREFIX = "QUAD_BARE_MODULE_METROLOGY."

CHECKLIST = {  # slug -> agents/checklist.md item it refers to
    "bulk-day": "Single days with >= 15 moves by one cluster: bulk moves / write-offs (kept out of the trend here)",
    "signoff-bulk-entry": "Sign-offs are often bulk-entered (parylene weeks late; Japan skips ASSEMBLY); a weekly "
                          "count of sign-offs can spike or drop without a change in work",
    "recent-cohort": "Completion-dated windows mix old backlog and quick outcomes; recent cohorts are incomplete",
    "decision-timing": "Failures are often signed off later than passes, so recent decisions look better",
    "rework-leaves-denominator": "Modules in rework leave the yield denominator until they complete again",
    "stuck-dating": "Stuck modules (INIT > 165 d, idle > 90 d) are dated when they became stuck; a cohort can "
                    "cross the threshold together",
    "batch-vs-site": "Electrical yield follows the BM batch, removals follow the site: check both",
    "small-n": "Small group: n close to the minimum",
    "micron150": "Micron150 batches read ~42 e noise: compared within their own reference group",
    "version-rollout": "A YARR / analysis version changed at this site in the window: possible software effect",
    "latest-test-only": "The export keeps only the latest test per stage (retests replace earlier results)",
    "iv-no-test": "IV codes 0 / 2 = no test, graded as an IV failure",
    "holiday": "Window overlaps the Christmas / New Year shutdown",
    "throughput-scaling": "Counts scale with throughput; compare with the throughput records of the same cluster",
    "graveyard-reversible": "Graveyard is reversible; current state used",
    "schema-change": "Export schema change: check that columns exist and are filled for the whole period",
    "known-artefact": "Matches a known artefact listed in agents/checklist.md",
    "zero-metrology": "Bare-module reception metrology recorded as all zeros (BMBF / Bonn, Jan-Sep 2026): placeholder "
                      "records failing the metrology cuts; left out of the trend until the grading treats them as missing",
    "known-hold": "Modules deliberately on hold (KNOWN_HOLDS): idle, not lost",
    "batch-tail": "A batch's last completions are enriched in problem modules (late Unhappy / Graveyard), so a "
                  "batch's recent yield tends to sit below its earlier yield",
}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def short(code: str) -> str:
    return SHORT.get(code, str(code).replace("PIXEL_MODULE_", ""))


def fnum(x, nd=3):
    """JSON-safe number."""
    if x is None:
        return None
    try:
        if isinstance(x, (np.integer,)):
            return int(x)
        x = float(x)
    except (TypeError, ValueError):
        return x
    if math.isnan(x) or math.isinf(x):
        return None
    return round(x, nd)


def fisher_p(k1, n1, k0, n0) -> float:
    if n1 == 0 or n0 == 0:
        return np.nan
    return float(stats.fisher_exact([[k1, n1 - k1], [k0, n0 - k0]])[1])


def day_dispersion(ok: pd.Series, day: pd.Series, min_days: int = 5) -> float:
    """Overdispersion of a pass / fail series clustered by day (Pearson chi2 / dof, >= 1). Outcomes are signed off
    in batches (bulk Ready / Unhappy sign-offs, stuck cohorts), so days, not modules, are the independent units."""
    g = pd.DataFrame({"k": ok.astype(float), "d": day}).groupby("d")["k"].agg(["sum", "size"])
    if len(g) < min_days:
        return 1.0
    p = g["sum"].sum() / g["size"].sum()
    if p <= 0 or p >= 1:
        return 1.0
    chi2 = (((g["sum"] - g["size"] * p) ** 2) / (g["size"] * p * (1 - p))).sum()
    return float(max(1.0, chi2 / (len(g) - 1)))


def prop_test(rec_ok: pd.Series, rec_day: pd.Series, base_ok: pd.Series, base_day: pd.Series) -> tuple[float, float, float]:
    """(p, z, phi): two-proportion z-test with the variance inflated by the day-clustered overdispersion phi (the
    larger of the two windows' estimates). Falls back to Fisher's exact test when phi = 1 and counts are small."""
    n_r, n_b = len(rec_ok), len(base_ok)
    if n_r == 0 or n_b == 0:
        return np.nan, np.nan, np.nan
    k_r, k_b = int(rec_ok.sum()), int(base_ok.sum())
    phi = max(day_dispersion(rec_ok, rec_day), day_dispersion(base_ok, base_day))
    p_pool = (k_r + k_b) / (n_r + n_b)
    if p_pool in (0, 1):
        return 1.0, 0.0, phi
    se = math.sqrt(phi * p_pool * (1 - p_pool) * (1 / n_r + 1 / n_b))
    z = (k_r / n_r - k_b / n_b) / se
    p = float(2 * stats.norm.sf(abs(z)))
    if phi == 1.0 and min(k_r, n_r - k_r, k_b, n_b - k_b) < 5:
        p = fisher_p(k_r, n_r, k_b, n_b)
    return p, z, phi


def rate_p(k_r, t_r, k_b, t_b, alternative="two-sided") -> float:
    """Poisson rate comparison, conditional binomial test."""
    if k_r + k_b == 0:
        return np.nan
    return float(stats.binomtest(int(k_r), int(k_r + k_b), t_r / (t_r + t_b), alternative=alternative).pvalue)


def mwu_p(a, b) -> float:
    if len(a) < 3 or len(b) < 3:
        return np.nan
    return float(stats.mannwhitneyu(a, b, alternative="two-sided").pvalue)


def bh(pvals: np.ndarray) -> np.ndarray:
    """Benjamini-Hochberg q-values (NaN-aware)."""
    p = np.asarray(pvals, dtype=float)
    q = np.full_like(p, np.nan)
    ok = ~np.isnan(p)
    m = ok.sum()
    if m == 0:
        return q
    order = np.argsort(p[ok])
    ranked = p[ok][order] * m / np.arange(1, m + 1)
    ranked = np.minimum.accumulate(ranked[::-1])[::-1].clip(max=1)
    qq = np.empty(m)
    qq[order] = ranked
    q[ok] = qq
    return q


def in_window(t: pd.Series, ref: pd.Timestamp, start_days: float, end_days: float = 0) -> pd.Series:
    """t in (ref - start_days, ref - end_days]."""
    return (t > ref - pd.Timedelta(days=start_days)) & (t <= ref - pd.Timedelta(days=end_days))


def overlaps_holiday(ref: pd.Timestamp, days: float) -> bool:
    start = (ref - pd.Timedelta(days=days)).date()
    end = ref.date()
    for y in range(start.year - 1, end.year + 1):
        for h0, h1 in HOLIDAYS:
            a = dt.date.fromisoformat(f"{y}-{h0}")
            b = dt.date.fromisoformat(f"{y + (1 if h1 < h0 else 0)}-{h1}")
            if start <= b and end >= a:
                return True
    return False


def known_bulk(group: str, day: str, kind: str) -> str | None:
    return KNOWN_BULK.get((group, day, kind)) or KNOWN_BULK.get(("*", day, kind))


def bm_flavour(name) -> str:
    """BM reference group: vendor + sensor ('Advafab Micron150', 'Advafab HPK', 'HPK-HPK in-kind', 'IZM', ...)."""
    if not isinstance(name, str):
        return "unknown"
    m = re.match(r"\s*(.*?)\s+Quad Bare Module", name)
    return m.group(1).strip() if m else name.strip()


def rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


class Recorder:
    """Collects records; flags are assigned at the end (after BH over all p-values)."""

    def __init__(self):
        self.records: list[dict] = []

    def add(self, metric, group, window, value, baseline, n, effect, *, p=None, z=None, level=0, n_baseline=None,
            unit="", note="", checklist=(), cap=None, rule_flag=None, **extra) -> dict:
        r = dict(metric=metric, group=group, window=window, value=fnum(value), baseline=fnum(baseline),
                 n=None if n is None else int(n), n_baseline=None if n_baseline is None else int(n_baseline),
                 effect=fnum(effect), unit=unit, p=fnum(p, 6), z=fnum(z, 2), q=None, level=int(level),
                 flag="none", note=note, checklist=sorted(set(checklist)), _cap=cap, _rule=rule_flag)
        r.update({k: (fnum(v) if isinstance(v, (float, np.floating, np.integer)) else v) for k, v in extra.items()})
        self.records.append(r)
        return r

    def finalize(self) -> None:
        q = bh(np.array([np.nan if r["p"] is None else r["p"] for r in self.records]))
        for r, qq in zip(self.records, q):
            r["q"] = fnum(qq, 6)
            if r["_rule"] is not None:
                flag = r["_rule"]
            elif np.isnan(qq):
                flag = "none"
            elif r["level"] >= 2 and qq < Q_STRONG:
                flag = "strong"
            elif (r["level"] >= 1 and qq < Q_WATCH) or (r["level"] >= 2 and qq < Q_WATCH_BIG):
                flag = "watch"
            else:
                flag = "none"
            if r["_cap"] == "watch" and flag == "strong":
                flag = "watch"
            if r["_cap"] == "none":
                flag = "none"
            r["flag"] = flag
            del r["_cap"], r["_rule"]


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def stage_events(quads: pd.DataFrame) -> pd.DataFrame:
    """One row per stage sign-off: serial, cluster (short), code, t (UTC), sorted by serial and time."""
    sn, cl, code, t = [], [], [], []
    for s, c, st in zip(quads["MODULE.serialNumber"], quads["MODULE.cluster_code"], quads["MODULE.stages"]):
        if st is None or isinstance(st, float):
            continue
        for e in st:
            if e.get("dateTime"):
                sn.append(s)
                cl.append(c)
                code.append(e.get("code") or "")
                t.append(e["dateTime"])
    ev = pd.DataFrame({"serial": sn, "cluster": pd.Series(cl).map(short), "code": code,
                       "t": pd.to_datetime(pd.Series(t), utc=True, format="ISO8601", errors="coerce")})
    ev = ev.dropna(subset=["t"]).sort_values(["serial", "t"], kind="mergesort").reset_index(drop=True)
    # next event of the same module (for toggles)
    same = ev["serial"].shift(-1) == ev["serial"]
    ev["t_next"] = ev["t"].shift(-1).where(same)
    ev["code_next"] = ev["code"].shift(-1).where(same)
    return ev


def ug_kind(code: pd.Series) -> pd.Series:
    """UNHAPPY / GRAVEYARD for codes ending so (module or loaded-stage codes), else ''."""
    return np.select([code.str.endswith("/UNHAPPY"), code.str.endswith("/GRAVEYARD")], ["UNHAPPY", "GRAVEYARD"], "")


def ug_moves(ev: pd.DataFrame) -> pd.DataFrame:
    """Moves into Unhappy / Graveyard, without bookkeeping toggles (undone within TOGGLE_DAYS) and without
    repeats of the same state (Unhappy -> Unhappy)."""
    kind = pd.Series(ug_kind(ev["code"]), index=ev.index)
    m = ev[kind != ""].copy()
    m["kind"] = kind[kind != ""]
    prev_same = (ev["serial"].shift(1) == ev["serial"]) & (pd.Series(ug_kind(ev["code"].shift(1).fillna("")),
                                                                     index=ev.index) == kind)
    m = m[~prev_same.loc[m.index]]
    nxt_kind = pd.Series(ug_kind(m["code_next"].fillna("")), index=m.index)
    toggle = m["t_next"].notna() & ((m["t_next"] - m["t"]).dt.total_seconds() < TOGGLE_DAYS * 86400) \
        & (nxt_kind == "")
    m["toggle"] = toggle
    m["day"] = m["t"].dt.strftime("%Y-%m-%d")
    return m


def bulk_days(moves: pd.DataFrame, group_col: str = "cluster") -> pd.DataFrame:
    """(group, day, kind, n) with n >= BULK_MIN, toggles excluded."""
    g = moves[~moves["toggle"]].groupby([group_col, "day", "kind"]).size().rename("n").reset_index()
    return g[g["n"] >= BULK_MIN].sort_values("day").reset_index(drop=True)


def mark_bulk(moves: pd.DataFrame, bulk: pd.DataFrame, group_col: str = "cluster") -> pd.Series:
    keys = set(zip(bulk[group_col], bulk["day"], bulk["kind"]))
    return pd.Series([(g, d, k) in keys for g, d, k in zip(moves[group_col], moves["day"], moves["kind"])],
                     index=moves.index)


class Ctx:
    """Everything loaded once."""

    def __init__(self, as_of: str | None, verbose: bool = True):
        self.t0 = time.time()
        self.verbose = verbose
        self.log("loading graded quads (itkprod.grading.load_quads)")
        self.denom, self.quads = load_quads()
        self.log(f"  {len(self.denom)} in denominator, {len(self.quads)} quads")
        self.ev = stage_events(self.quads)
        self.export_ref = self.ev["t"].max()
        self.ref = (pd.Timestamp(as_of, tz="UTC") + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
                    if as_of else self.export_ref)
        self.as_of = as_of
        self.ev = self.ev[self.ev["t"] <= self.ref]
        self.moves = ug_moves(self.ev)
        self.bulk = bulk_days(self.moves)
        self.moves["bulk"] = mark_bulk(self.moves, self.bulk)
        self.log(f"  {len(self.ev)} stage events up to {self.ref}; {len(self.bulk)} bulk days")

    def log(self, msg: str) -> None:
        if self.verbose:
            print(f"[{time.time() - self.t0:6.1f}s, {rss_mb():5.0f} MB] {msg}", flush=True)


# ---------------------------------------------------------------------------
# 1 + 2. Yield and failure-category mix
# ---------------------------------------------------------------------------

YIELD_WINDOWS = (30, 60)
YIELD_BASE = 180


def prepare_yield(ctx: Ctx) -> pd.DataFrame:
    from plot_yield_evolution import prepare_denom
    from plot_yield_drivers import prepare as prepare_drivers
    d = prepare_denom(ctx.denom)
    ctx.log("  prepare_denom done")
    d = prepare_drivers(d)
    ctx.log("  yield-driver categories done")
    d["cluster"] = d["MODULE.cluster_code"].map(short)
    d["batch"] = d["BARE_MODULE_0.batch_number"].map(compact_batch_label)
    d["loadable"] = d[LOADABLE_COL].eq(1)
    d["_day"] = d["_date"].dt.strftime("%Y-%m-%d")
    # outcome dated on a bulk day of the same cluster and kind (write-offs, clean-ups): out of the trend
    kind = np.select([d["MODULE.currentStage_code"] == "MODULE/UNHAPPY",
                      d["MODULE.currentStage_code"] == "MODULE/GRAVEYARD"], ["UNHAPPY", "GRAVEYARD"], "")
    keys = set(zip(ctx.bulk["cluster"], ctx.bulk["day"], ctx.bulk["kind"]))
    d["_bulk"] = [(c, dd, k) in keys for c, dd, k in zip(d["cluster"], d["_day"], kind)]
    zero = zero_bm_serials()
    d["_zero_bm"] = d["MODULE.serialNumber"].isin(zero)
    # failing only on bare-module metrology with a zero record: unknown until the grading is fixed
    d["_zero_only"] = d["_zero_bm"] & ~d["loadable"] & [
        bool(c) and all(x.startswith(ZERO_BM_CUT_PREFIX) for x in c) if isinstance(c, set) else False
        for c in d["_cuts"]]
    d["_hold"] = [(c, b) in KNOWN_HOLDS for c, b in zip(d["cluster"], d["batch"])]
    return d[d["_date"].notna() & (d["_date"] <= ctx.ref)]


def zero_bm_serials() -> set:
    """Production-export serials whose bare-module reception metrology is all zeros (ZERO_BM_COLS)."""
    try:
        z = pd.read_parquet(PARQUET, columns=["MODULE.serialNumber", *ZERO_BM_COLS])
    except (KeyError, ValueError, OSError):
        return set()
    m = z[ZERO_BM_COLS].apply(pd.to_numeric, errors="coerce").eq(0).all(axis=1)
    return set(z.loc[m, "MODULE.serialNumber"])


def yield_level(eff_pp: float, n_r: int, n_b: int, batch: bool) -> int:
    """Clusters: watch >= 10 pp, strong >= 15 pp. Batches need more (a batch's last completions are enriched in
    problem modules, see 'batch-tail'): watch >= 15 pp, strong >= 25 pp."""
    lo, hi = (15, 25) if batch else (10, 15)
    if n_r < MIN_N or n_b < 30:
        return 0
    if abs(eff_pp) >= hi and n_r >= 30:
        return 2
    return 1 if abs(eff_pp) >= lo else 0


def detect_yield(ctx: Ctx, d: pd.DataFrame, R: Recorder) -> None:
    """Loadable yield of quads with an outcome (Final Cold or later / Unhappy / Graveyard) in the window. Stuck
    modules, which the yield counts as failed, are left out here and tracked by the 'stuck' metric: they are dated
    when they cross the 165 d / 90 d thresholds, so a cohort of idle modules (e.g. Japan modules held for CERN)
    lands in one window and would read as a yield drop. Bulk-day outcomes are left out as well."""
    groups = [("All", d)] + [(f"cluster:{c}", g) for c, g in d.groupby("cluster")]
    groups += [(f"batch:{b}", g) for b, g in d.groupby("batch")]
    for W in YIELD_WINDOWS:
        for name, g in groups:
            is_batch = name.startswith("batch:")
            rec_all = g[in_window(g["_date"], ctx.ref, W)]
            base_all = g[in_window(g["_date"], ctx.ref, W + YIELD_BASE, W)]
            keep_r = ~rec_all["_bulk"] & ~rec_all[STUCK_COL] & ~rec_all["_zero_only"]
            keep_b = ~base_all["_bulk"] & ~base_all[STUCK_COL] & ~base_all["_zero_only"]
            rec, base = rec_all[keep_r], base_all[keep_b]
            n_r, n_b = len(rec), len(base)
            if is_batch and n_r < MIN_N:
                continue        # only batches active in the window
            if n_r == 0 and n_b == 0:
                continue
            k_r, k_b = int(rec["loadable"].sum()), int(base["loadable"].sum())
            y_r = 100 * k_r / n_r if n_r else np.nan
            y_b = 100 * k_b / n_b if n_b else np.nan
            eff = y_r - y_b
            p, z, phi = prop_test(rec["loadable"], rec["_day"], base["loadable"], base["_day"])
            cl = ["rework-leaves-denominator", "recent-cohort"]
            if is_batch:
                cl.append("batch-tail")
            notes = []
            # official yield definition (stuck = failed, bulk days in) for reference
            y_r_off = 100 * rec_all["loadable"].mean() if len(rec_all) else np.nan
            y_b_off = 100 * base_all["loadable"].mean() if len(base_all) else np.nan
            st_r, st_b = int(rec_all[STUCK_COL].sum()), int(base_all[STUCK_COL].sum())
            nb_r, nb_b = int((rec_all["_bulk"] & ~rec_all[STUCK_COL]).sum()), \
                int((base_all["_bulk"] & ~base_all[STUCK_COL]).sum())
            if nb_r or nb_b:
                cl.append("bulk-day")
                notes.append(f"bulk-day outcomes left out ({nb_r} recent, {nb_b} baseline)")
            if st_r or st_b:
                notes.append(f"stuck left out ({st_r} recent, {st_b} baseline)")
            zr, zb = int(rec_all["_zero_only"].sum()), int(base_all["_zero_only"].sum())
            if zr or zb:
                cl.append("zero-metrology")
                notes.append(f"zero-metrology failures left out ({zr} recent, {zb} baseline)")
            if st_r or st_b or nb_r or nb_b:
                notes.append(f"official yield (stuck = failed, bulk days in) {y_r_off:.1f}% vs {y_b_off:.1f}%")
            if name.startswith("cluster:"):
                cl.append("batch-vs-site")
                top = rec.loc[~rec["loadable"], "batch"].value_counts().head(2)
                if len(top):
                    notes.append("recent failures mostly from " + ", ".join(f"{b} ({n})" for b, n in top.items()))
            if is_batch and n_r:
                cc = rec["cluster"].value_counts()
                fails = rec.loc[~rec["loadable"], "cluster"].value_counts()
                notes.append("recent outcomes at " + ", ".join(f"{c} {v}/{n_r}" for c, v in cc.head(3).items())
                             + ("; failures at " + ", ".join(f"{c} {v}" for c, v in fails.head(2).items())
                                if len(fails) else ""))
                if len(cc) and cc.iloc[0] / n_r >= 0.5:
                    cl.append("batch-vs-site")
            if phi > 2:
                notes.append(f"outcomes clustered in days (dispersion {phi:.1f})")
            if n_r < 30:
                cl.append("small-n")
            if overlaps_holiday(ctx.ref, W):
                cl.append("holiday")
            lvl = yield_level(eff, n_r, n_b, is_batch)
            R.add("yield", name, f"{W}d vs prev {YIELD_BASE}d", y_r, y_b, n_r, eff, n_baseline=n_b,
                  p=p, z=z, level=lvl, unit="pp (loadable %, outcomes only)", cap="watch" if eff > 0 else None,
                  dispersion=phi, official_value=y_r_off, official_baseline=y_b_off, k=k_r, k_baseline=k_b,
                  note=f"loadable {k_r}/{n_r} vs {k_b}/{n_b}" + ("; " + "; ".join(notes) if notes else ""),
                  checklist=cl)


STUCK_WINDOW, STUCK_BASE = 30, 180


def detect_stuck(ctx: Ctx, d: pd.DataFrame, R: Recorder) -> None:
    """Modules becoming stuck (counted as failed by the yield), per cluster: last 30 d vs previous 180 d."""
    s = d[d[STUCK_COL]]
    held = s[s["_hold"]]
    s = s[~s["_hold"]]
    groups = [("All", s)] + [(f"cluster:{c}", g) for c, g in s.groupby("cluster")]
    for name, g in groups:
        h = held if name == "All" else held[held["cluster"] == name.split(":", 1)[1]]
        h_r = int(in_window(h["_date"], ctx.ref, STUCK_WINDOW).sum())
        k_r = int(in_window(g["_date"], ctx.ref, STUCK_WINDOW).sum())
        k_b = int(in_window(g["_date"], ctx.ref, STUCK_WINDOW + STUCK_BASE, STUCK_WINDOW).sum())
        if k_r + k_b == 0:
            continue
        r_r, r_b = 30 * k_r / STUCK_WINDOW, 30 * k_b / STUCK_BASE
        ratio = r_r / r_b if r_b else np.inf
        lvl = 0
        if k_r >= 10 and ratio >= 2 and r_r - r_b >= 5:
            lvl = 1
        if k_r >= 20 and ratio >= 3 and r_r - r_b >= 10:
            lvl = 2
        rec = g[in_window(g["_date"], ctx.ref, STUCK_WINDOW)]
        stage = rec["MODULE.currentStage_code"].str.replace("MODULE/", "").value_counts().head(3)
        top = rec["batch"].value_counts().head(2)
        R.add("stuck", name, f"{STUCK_WINDOW}d vs prev {STUCK_BASE}d", r_r, r_b, k_r, r_r - r_b, n_baseline=k_b,
              p=rate_p(k_r, STUCK_WINDOW, k_b, STUCK_BASE), level=lvl, unit="modules becoming stuck / 30 d",
              cap="none" if r_r <= r_b else "watch", ratio=None if np.isinf(ratio) else ratio,
              note=f"{k_r} became stuck in {STUCK_WINDOW} d vs {k_b} in the previous {STUCK_BASE} d"
                   + (f"; at stage {', '.join(f'{k} ({v})' for k, v in stage.items())}" if k_r else "")
                   + (f"; batches {', '.join(f'{k} ({v})' for k, v in top.items())}" if k_r else "")
                   + (f"; {h_r} on known hold left out ({', '.join(sorted(set(h['batch'])))})" if h_r else ""),
              checklist=["stuck-dating"] + (["known-hold"] if h_r else []))


MIX_WINDOW, MIX_BASE = 60, 180


def detect_failure_mix(ctx: Ctx, d: pd.DataFrame, R: Recorder) -> None:
    """Rate of each failure category per completed quad, recent vs baseline (increases only). Stuck modules and
    bulk-day outcomes are left out (own metrics)."""
    zero = d[d["_zero_only"] & ~d["_bulk"] & ~d[STUCK_COL]]
    d = d[~d["_bulk"] & ~d[STUCK_COL] & ~d["_zero_only"]]
    groups = [("All", d)] + [(f"cluster:{c}", g) for c, g in d.groupby("cluster")]
    for name, g in groups:
        z = zero if name == "All" else zero[zero["cluster"] == name.split(":", 1)[1]]
        z_r = int(in_window(z["_date"], ctx.ref, MIX_WINDOW).sum())
        rec = g[in_window(g["_date"], ctx.ref, MIX_WINDOW)]
        base = g[in_window(g["_date"], ctx.ref, MIX_WINDOW + MIX_BASE, MIX_WINDOW)]
        n_r, n_b = len(rec), len(base)
        if n_r < MIN_N or n_b < 30:
            continue
        cats = set(rec["_cat"].dropna()) | set(base["_cat"].dropna())
        for c in sorted(cats):
            k_r, k_b = int((rec["_cat"] == c).sum()), int((base["_cat"] == c).sum())
            r_r, r_b = 100 * k_r / n_r, 100 * k_b / n_b
            ratio = (k_r / n_r) / (k_b / n_b) if k_b else np.inf
            diff = r_r - r_b
            lvl = 0
            if k_r >= 5 and diff >= 3 and ratio >= 2:
                lvl = 1
            if k_r >= 10 and diff >= 5 and ratio >= 2.5:
                lvl = 2
            cl = ["recent-cohort"]
            if c.startswith("Stuck"):
                cl.append("stuck-dating")
            if c in ("IV Measure", "Missing data only"):
                cl.append("iv-no-test")     # a missing FW / FC IV test (codes 0 / 2) shows up as missing data
            if c in ("Graveyard", "Unhappy, no failed test"):
                cl.append("graveyard-reversible" if c == "Graveyard" else "rework-leaves-denominator")
            if c == "Non-electrical tests" and z_r:
                cl.append("zero-metrology")
            top = rec.loc[rec["_cat"] == c, "batch"].value_counts().head(2)
            note = f"{k_r}/{n_r} completed vs {k_b}/{n_b}"
            if c == "Non-electrical tests" and z_r:
                note += f"; {z_r} zero-metrology failures left out"
            if k_r and len(top):
                note += "; mostly " + ", ".join(f"{b} ({n})" for b, n in top.items())
            p, z, phi = prop_test(rec["_cat"] == c, rec["_day"], base["_cat"] == c, base["_day"])
            if phi > 2:
                note += f"; clustered in days (dispersion {phi:.1f})"
            R.add("failure_mix", f"{name} | {c}", f"{MIX_WINDOW}d vs prev {MIX_BASE}d", r_r, r_b, n_r, diff,
                  n_baseline=n_b, p=p, z=z, level=lvl, unit="pp of completed quads", dispersion=phi,
                  cap="none" if diff <= 0 else None, ratio=None if np.isinf(ratio) else ratio, k=k_r, k_baseline=k_b,
                  note=note, checklist=cl)


# ---------------------------------------------------------------------------
# 3 + 9. Unhappy / Graveyard inflow, loading-site failures
# ---------------------------------------------------------------------------

INFLOW_WINDOWS = (7, 28)
INFLOW_BASE = 84


def inflow_records(ctx: Ctx, R: Recorder, metric: str, moves: pd.DataFrame, bulk: pd.DataFrame,
                   group_col: str, extra_cl=()) -> None:
    """Rate of moves per kind and group, recent vs previous INFLOW_BASE days, toggles and bulk days excluded."""
    m = moves[~moves["toggle"] & ~moves["bulk"]]
    groups = [("All", m)] + [(f"{group_col}:{c}", g) for c, g in m.groupby(group_col)]
    for kind in ("UNHAPPY", "GRAVEYARD"):
        for name, g in groups:
            g = g[g["kind"] == kind]
            for W in INFLOW_WINDOWS:
                k_r = int(in_window(g["t"], ctx.ref, W).sum())
                k_b = int(in_window(g["t"], ctx.ref, W + INFLOW_BASE, W).sum())
                if k_r + k_b == 0:
                    continue
                rate_r, rate_b = 7 * k_r / W, 7 * k_b / INFLOW_BASE
                ratio = rate_r / rate_b if rate_b else np.inf
                excess = rate_r - rate_b
                lvl = 0
                kmin = 10 if W == 7 else 15     # 7 d: a handful of moves is noise (USA fired on 6, 2026-12-13)
                if k_r >= kmin and ratio >= 2 and excess >= 2:
                    lvl = 1
                if k_r >= 2 * kmin and ratio >= 3 and excess >= 4:
                    lvl = 2
                cl = ["throughput-scaling", *extra_cl]
                grp_bulk = bulk if name == "All" else bulk[bulk[group_col] == name.split(":", 1)[1]]
                rb = grp_bulk[(grp_bulk["kind"] == kind)
                              & (pd.to_datetime(grp_bulk["day"], utc=True) > ctx.ref - pd.Timedelta(days=W + INFLOW_BASE))]
                note = f"{k_r} moves in {W} d vs {k_b} in the previous {INFLOW_BASE} d (per week {rate_r:.1f} vs {rate_b:.1f})"
                if len(rb):
                    cl.append("bulk-day")
                    note += "; bulk days left out: " + ", ".join(f"{r[group_col]} {r['day']} ({r['n']})"
                                                                 for _, r in rb.iterrows())
                if overlaps_holiday(ctx.ref, W):
                    cl.append("holiday")
                R.add(metric, f"{name} | {kind}", f"{W}d vs prev {INFLOW_BASE}d", rate_r, rate_b, k_r, excess,
                      n_baseline=k_b, p=rate_p(k_r, W, k_b, INFLOW_BASE), level=lvl, unit="moves / week",
                      cap="none" if excess <= 0 else None, ratio=None if np.isinf(ratio) else ratio,
                      note=note, checklist=cl)


def bulk_records(ctx: Ctx, R: Recorder, metric: str, bulk: pd.DataFrame, group_col: str, recent_days=28) -> None:
    """Each bulk day in the last `recent_days`: one rule-based 'watch' record (a new write-off is worth a look)."""
    for _, b in bulk.iterrows():
        day = pd.Timestamp(b["day"], tz="UTC")
        recent = day > ctx.ref - pd.Timedelta(days=recent_days)
        known = known_bulk(b[group_col], b["day"], b["kind"])
        R.add(f"{metric}_bulk_day", f"{group_col}:{b[group_col]} | {b['kind']}", b["day"], b["n"], None, b["n"],
              None, unit="moves on one day", rule_flag="watch" if (recent and not known) else "none",
              note=(known or "bulk day: kept out of the trend") + ("" if recent else " (older than "
                                                                   f"{recent_days} d, listed for reference)"),
              checklist=["bulk-day"] + (["known-artefact"] if known else []))


def detect_ug_inflow(ctx: Ctx, R: Recorder) -> None:
    m = ctx.moves[ctx.moves["code"].str.startswith("MODULE/")]
    inflow_records(ctx, R, "ug_inflow", m, ctx.bulk, "cluster")
    bulk_records(ctx, R, "ug_inflow", ctx.bulk, "cluster")


def loading_sites() -> dict[str, set[str]]:
    js = json.loads((METADATA / "service_sites.json").read_text())
    base = {s for s, role in js["all"].items() if role.startswith("loading")}
    out = {"*": base}
    for cl, sites in js.items():
        if cl.startswith("PIXEL_MODULE"):
            out[short(cl)] = base | {s for s, role in sites.items() if role.startswith("loading")}
    return out


def detect_loading_failures(ctx: Ctx, R: Recorder) -> None:
    """UG moves (module or loaded-stage codes) of quads that were at a loading site at the time (last location
    arrival <= move + 1 d grace) or had a loaded-stage sign-off before the move."""
    sites = loading_sites()
    loc = {}
    for s, locs in zip(ctx.quads["MODULE.serialNumber"], ctx.quads["MODULE.locations"]):
        if locs is None or isinstance(locs, float) or len(locs) == 0:
            continue
        loc[s] = sorted((pd.Timestamp(l["dateTime"]), l.get("institution")) for l in locs if l.get("dateTime"))
    first_loaded = ctx.ev[ctx.ev["code"].str.startswith(LOADED_PREFIXES)].groupby("serial")["t"].min()
    m = ctx.moves.copy()
    site_at, why = [], []
    for s, t, c, code in zip(m["serial"], m["t"], m["cluster"], m["code"]):
        here = None
        for lt, inst in loc.get(s, []):
            if lt <= t + pd.Timedelta(days=1):
                here = inst
            else:
                break
        fl = first_loaded.get(s)
        if code.startswith(LOADED_PREFIXES) or (fl is not None and fl < t):
            why.append("after loaded stage")
        elif here in sites.get(c, sites["*"]):
            why.append("at loading site")
        else:
            why.append("")
        site_at.append(here or "unknown")
    m["site"], m["why"] = site_at, why
    m = m[m["why"] != ""]
    # bulk days of loading-site moves, by loading site (the Oct 2026 cell-isolation write-off is at HR/CERN)
    bulk = bulk_days(m, "site")
    m["bulk"] = mark_bulk(m, bulk, "site")
    inflow_records(ctx, R, "loading_failures", m, bulk, "site", extra_cl=("known-artefact",) if len(bulk) else ())
    bulk_records(ctx, R, "loading_failures", bulk, "site")
    tot = m[~m["toggle"]]
    R.add("loading_failures_total", "All", "all time", len(tot), None, len(tot), None, rule_flag="none",
          unit="moves", note="all loading-site Unhappy / Graveyard moves so far: " +
          ", ".join(f"{k} {v}" for k, v in tot.groupby(["site", "kind"]).size().sort_values(ascending=False)
                    .head(8).items()), checklist=["known-artefact"])


# ---------------------------------------------------------------------------
# 4. Unhappy backlog
# ---------------------------------------------------------------------------

def detect_backlog(ctx: Ctx, R: Recorder) -> dict:
    from retest_recovery import episodes
    ep = episodes(ctx.quads)
    ep["t_unhappy"] = pd.to_datetime(ep["t_unhappy"], utc=True)
    ep["t_next"] = pd.to_datetime(ep["t_next"], utc=True)
    ep = ep[ep["t_unhappy"] <= ctx.ref]
    ep.loc[ep["t_next"] > ctx.ref, "t_next"] = pd.NaT       # as-of: still open then
    cl_map = dict(zip(ctx.quads["MODULE.serialNumber"], ctx.quads["MODULE.cluster_code"].map(short)))
    ep["cluster"] = ep["serial"].map(cl_map)
    ep["day"] = ep["t_unhappy"].dt.strftime("%Y-%m-%d")
    keys = set(zip(ctx.bulk["cluster"], ctx.bulk["day"])) & {(c, d) for c, d, k in
                                                            zip(ctx.bulk["cluster"], ctx.bulk["day"], ctx.bulk["kind"])
                                                            if k == "UNHAPPY"}
    ep["bulk"] = [(c, d) in keys for c, d in zip(ep["cluster"], ep["day"])]
    # bookkeeping toggles (returned within a day) are not backlog
    ep = ep[~(ep["t_next"].notna() & ((ep["t_next"] - ep["t_unhappy"]).dt.total_seconds() < TOGGLE_DAYS * 86400))]
    weeks = [ctx.ref - pd.Timedelta(days=7 * k) for k in range(12, -1, -1)]

    def open_at(e, t):
        return (e["t_unhappy"] <= t) & (e["t_next"].isna() | (e["t_next"] > t))

    series = {}
    for name, g in [("All", ep)] + [(f"cluster:{c}", x) for c, x in ep.groupby("cluster")]:
        nb = g[~g["bulk"]]
        s_all = [int(open_at(g, t).sum()) for t in weeks]
        s = [int(open_at(nb, t).sum()) for t in weeks]
        series[name] = {"weeks": [t.strftime("%Y-%m-%d") for t in weeks], "open": s_all, "open_no_bulk": s}
        now = g[open_at(g, ctx.ref)]
        age = (ctx.ref - now["t_unhappy"]).dt.total_seconds() / 86400
        # consecutive weekly increases (no bulk), most recent first
        grow = 0
        for a, b in zip(s[::-1][1:], s[::-1][:-1]):
            if b > a:
                grow += 1
            else:
                break
        b3, b0 = s[-4], s[-1]
        win = (nb["t_unhappy"] > weeks[-4]) & (nb["t_unhappy"] <= ctx.ref)
        k_in = int(win.sum())
        k_out = int(((nb["t_next"] > weeks[-4]) & (nb["t_next"] <= ctx.ref)).sum())
        p = float(stats.binomtest(k_in, k_in + k_out, 0.5, alternative="greater").pvalue) if k_in + k_out else np.nan
        g_abs, g_rel = b0 - b3, (b0 - b3) / max(b3, 1)
        lvl = 0
        if grow >= 3 and g_abs >= 10 and g_rel >= 0.25:
            lvl = 1
        if grow >= 3 and g_abs >= 20 and g_rel >= 0.5:
            lvl = 2
        cl = ["rework-leaves-denominator"]
        if g["bulk"].any() and open_at(g[g["bulk"]], ctx.ref).any():
            cl += ["bulk-day", "known-artefact"]
        note = (f"open now {len(now)} (excl. bulk-day episodes {b0}); 3 weeks ago {b3}; in {k_in} / out {k_out} in "
                f"3 weeks; {grow} consecutive weekly increases; age median {age.median():.0f} d, "
                f"> 90 d {int((age > 90).sum())}, > 180 d {int((age > 180).sum())}")
        R.add("unhappy_backlog", name, "now vs 3 weeks ago", b0, b3, len(now), g_abs, p=p, level=lvl,
              unit="open episodes (no bulk days)", cap="none" if g_abs <= 0 else None,
              age_median_d=fnum(age.median(), 1) if len(age) else None, n_over_90d=int((age > 90).sum()),
              n_over_180d=int((age > 180).sum()), weekly_increases=grow, note=note, checklist=cl)
    return series


# ---------------------------------------------------------------------------
# 5 + 6. Throughput and time to completion
# ---------------------------------------------------------------------------

def first_fc(ctx: Ctx) -> pd.Series:
    """serial -> first Final-Cold-or-later sign-off (FC_STAGES or a loaded stage, not Unhappy / Graveyard)."""
    e = ctx.ev
    is_fc = e["code"].isin(FC_STAGES) | (e["code"].str.startswith(LOADED_PREFIXES) & (ug_kind(e["code"]) == ""))
    return e[is_fc].groupby("serial")["t"].min()


def detect_throughput(ctx: Ctx, R: Recorder) -> None:
    q = ctx.quads
    asm = pd.DataFrame({"serial": q["MODULE.serialNumber"].to_numpy(),
                        "cluster": q["MODULE.cluster_code"].map(short).to_numpy(),
                        "t": pd.to_datetime(q["MODULE.cts"], utc=True, errors="coerce").reset_index(drop=True)})
    fc = first_fc(ctx).rename("t").reset_index()
    fc["cluster"] = fc["serial"].map(dict(zip(asm["serial"], asm["cluster"])))
    for what, df in (("assembled", asm.dropna(subset=["t"])), ("first_final_cold", fc)):
        df = df[df["t"] <= ctx.ref]
        df["day"] = df["t"].dt.strftime("%Y-%m-%d")
        groups = [("All", df)] + [(f"cluster:{c}", g) for c, g in df.groupby("cluster")]
        for name, g in groups:
            weekly = [int(in_window(g["t"], ctx.ref, 7 * (k + 1), 7 * k).sum()) for k in range(9)]  # 0 = last week
            x, base = weekly[0], np.array(weekly[1:9])
            med = float(np.median(base))
            mad = 1.4826 * float(np.median(np.abs(base - med)))
            sigma = max(mad, math.sqrt(max(med, 1.0)), 1.0)
            z = (x - med) / sigma
            if med < 3 and x < 3:
                continue          # cluster not active
            cl = ["signoff-bulk-entry"] if what == "first_final_cold" else []
            if overlaps_holiday(ctx.ref, 7):
                cl.append("holiday")
            day_max = g[in_window(g["t"], ctx.ref, 7)].groupby("day").size().max() if x else 0
            if what == "first_final_cold" and day_max >= BULK_MIN:
                cl.append("bulk-day")
            rel = (x - med) / max(med, 1)
            lvl = 0
            if abs(z) >= 3 and abs(x - med) >= 5 and max(med, x) >= 8:
                lvl = 1
            if abs(z) >= 4 and abs(rel) >= 0.5 and max(med, x) >= 15:
                lvl = 2
            # increases are bulk sign-offs or ramp-up: recorded, never flagged; holidays cap drops at watch
            cap = "none" if x >= med else ("watch" if "holiday" in cl else None)
            R.add("throughput", f"{name} | {what}", "7d vs prev 8 weeks", x, med, x, x - med, n_baseline=int(base.sum()),
                  p=rate_p(x, 7, int(base.sum()), 56), z=z, level=lvl, unit="modules / week",
                  cap=cap, weekly_prev=[int(v) for v in base[::-1]],
                  note=f"last week {x} vs median {med:.0f} of the previous 8 weeks {list(map(int, base[::-1]))}"
                       + (f"; busiest day {int(day_max)}" if x else ""), checklist=cl)
            # sustained change: 28 d vs the previous 56 d
            k_r = int(in_window(g["t"], ctx.ref, 28).sum())
            k_b = int(in_window(g["t"], ctx.ref, 84, 28).sum())
            r_r, r_b = 7 * k_r / 28, 7 * k_b / 56
            rel = (r_r - r_b) / max(r_b, 1)
            lvl = 0
            if max(k_r, k_b / 2) >= MIN_N and abs(rel) >= 0.4:
                lvl = 1
            if max(k_r, k_b / 2) >= 40 and abs(rel) >= 0.6:
                lvl = 2
            cl2 = [c for c in cl if c != "holiday"]
            if overlaps_holiday(ctx.ref, 28):
                cl2.append("holiday")
            cap = "none" if r_r >= r_b else ("watch" if "holiday" in cl2 else None)
            R.add("throughput", f"{name} | {what}", "28d vs prev 56d", r_r, r_b, k_r, r_r - r_b, n_baseline=k_b,
                  p=rate_p(k_r, 28, k_b, 56), level=lvl, unit="modules / week", cap=cap,
                  note=f"{k_r} in 28 d vs {k_b} in the previous 56 d", checklist=cl2)


TTC_WINDOW, TTC_BASE = 60, 180


def detect_ttc(ctx: Ctx, R: Recorder) -> None:
    q = ctx.quads
    cts = pd.to_datetime(q["MODULE.cts"], utc=True, errors="coerce")
    cts.index = q["MODULE.serialNumber"].to_numpy()
    cts = cts[~cts.index.duplicated()]
    cl = pd.Series(q["MODULE.cluster_code"].map(short).to_numpy(), index=q["MODULE.serialNumber"].to_numpy())
    cl = cl[~cl.index.duplicated()]
    fc = first_fc(ctx)
    df = pd.DataFrame({"done": fc})
    df["cts"] = cts.reindex(df.index)
    df["cluster"] = cl.reindex(df.index)
    df["days"] = (df["done"] - df["cts"]).dt.total_seconds() / 86400
    df = df[(df["days"] >= 0) & (df["done"] <= ctx.ref)]
    for name, g in [("All", df)] + [(f"cluster:{c}", x) for c, x in df.groupby("cluster")]:
        r = g.loc[in_window(g["done"], ctx.ref, TTC_WINDOW), "days"]
        b = g.loc[in_window(g["done"], ctx.ref, TTC_WINDOW + TTC_BASE, TTC_WINDOW), "days"]
        if len(r) < 5 or len(b) < 5:
            continue
        m_r, m_b = float(r.median()), float(b.median())
        diff, rel = m_r - m_b, (m_r - m_b) / max(m_b, 1)
        lvl = 0
        if len(r) >= MIN_N and len(b) >= 30 and abs(diff) >= 21 and abs(rel) >= 0.3:
            lvl = 1
        if len(r) >= 30 and len(b) >= 30 and abs(diff) >= 45 and abs(rel) >= 0.5:
            lvl = 2
        old = int((r > 365).sum())
        R.add("time_to_completion", name, f"{TTC_WINDOW}d vs prev {TTC_BASE}d", m_r, m_b, len(r), diff,
              n_baseline=len(b), p=mwu_p(r, b), level=lvl, unit="days (median, MODULE.cts -> first Final Cold)",
              cap="none" if diff < 0 else None,     # faster recent completions: mostly cohort selection
              note=f"quartiles {r.quantile(.25):.0f}/{m_r:.0f}/{r.quantile(.75):.0f} d vs "
                   f"{b.quantile(.25):.0f}/{m_b:.0f}/{b.quantile(.75):.0f} d; {old} recent completions > 1 year old",
              checklist=["recent-cohort", "signoff-bulk-entry"])


# ---------------------------------------------------------------------------
# 7 + 8. Electrical drift and software versions
# ---------------------------------------------------------------------------

E_STAGES = {"FC": "MODULE/FINAL_COLD", "FW": "MODULE/FINAL_WARM"}
CHIP_Q = {"threshold": "TUNING_TUNED_THRESHOLD_MEAN_{i}", "noise": "TUNING_TUNED_NOISE_MEAN_{i}"}
YARR_TESTS = ["TUNING", "MIN_HEALTH_TEST", "PIXEL_FAILURE_ANALYSIS", "SLDO", "DATA_TRANSMISSION", "ANALOG_READBACK"]
DRIFT_WINDOW, DRIFT_BASE = 30, 90
DRIFT_MIN_ABS = {"threshold": 25.0, "noise": 6.0, "log_bad_pixels": 0.15}   # minimal absolute shift (e, e, dex)


def etest_columns() -> list[str]:
    have = set(pq.read_schema(PARQUET).names)
    cols = ["MODULE.serialNumber"]
    for st in E_STAGES.values():
        p = f"MODULE.{st}.E_SUMMARY."
        cols += [p + "date", p + "institution_code", p + "ANALYSIS_VERSION", p + "MODULE_BAD_PIXEL_NUMBER"]
        cols += [p + f.format(i=i) for f in CHIP_Q.values() for i in range(1, 5)]
        cols += [p + f"{t}_YARR_VERSION_1" for t in YARR_TESTS]
    return [c for c in cols if c in have]


def load_etests(ctx: Ctx) -> pd.DataFrame:
    """One row per module x stage (FC / FW) with a test: site, date, module-level quantities, versions."""
    raw = pd.read_parquet(PARQUET, columns=etest_columns())
    raw = raw.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    q = ctx.quads.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    raw = raw[raw.index.isin(q.index)]
    out = []
    for key, st in E_STAGES.items():
        p = f"MODULE.{st}.E_SUMMARY."
        if p + "date" not in raw:
            continue
        f = pd.DataFrame(index=raw.index)
        f["stage"] = key
        f["date"] = pd.to_datetime(raw[p + "date"], utc=True, errors="coerce", format="ISO8601")
        f["site"] = raw.get(p + "institution_code")
        for qn, pat in CHIP_Q.items():
            chips = [raw[p + pat.format(i=i)] for i in range(1, 5) if p + pat.format(i=i) in raw]
            f[qn] = pd.concat(chips, axis=1).median(axis=1) if chips else np.nan
        f["log_bad_pixels"] = np.log10(1 + raw[p + "MODULE_BAD_PIXEL_NUMBER"]) \
            if p + "MODULE_BAD_PIXEL_NUMBER" in raw else np.nan
        yarr = None
        for t in YARR_TESTS:
            c = p + f"{t}_YARR_VERSION_1"
            if c in raw:
                yarr = raw[c] if yarr is None else yarr.fillna(raw[c])
        f["yarr"] = yarr
        f["analysis"] = raw.get(p + "ANALYSIS_VERSION")
        out.append(f[f["date"].notna()])
    e = pd.concat(out).reset_index().rename(columns={"MODULE.serialNumber": "serial"})
    e["thickness"] = e["serial"].map(q["GRADING.MODULE.module_type"]).map({"L1_quad": "thin", "L2_quad": "thick"})
    e["flavour"] = e["serial"].map(q["BARE_MODULE_0.batch_number"]).map(bm_flavour)
    e["cluster"] = e["serial"].map(q["MODULE.cluster_code"]).map(short)
    return e


def detect_etest_drift(ctx: Ctx, e: pd.DataFrame, R: Recorder) -> None:
    e = e[e["date"] <= ctx.ref].copy()
    start_recent = ctx.ref - pd.Timedelta(days=DRIFT_WINDOW)
    for qn in ("threshold", "noise", "log_bad_pixels"):
        # reference per (stage, thickness, BM flavour) from everything before the recent window: removes the
        # vendor / sensor mix (Micron150 ~42 e noise is its own flavour)
        hist = e[e["date"] <= start_recent]
        refmed = hist.groupby(["stage", "thickness", "flavour"])[qn].median()
        key = list(zip(e["stage"], e["thickness"], e["flavour"]))
        e["_res"] = e[qn].to_numpy() - np.array([refmed.get(k, np.nan) for k in key])
        for (site, stage, thick), g in e.dropna(subset=["_res"]).groupby(["site", "stage", "thickness"]):
            r = g[in_window(g["date"], ctx.ref, DRIFT_WINDOW)]
            b = g[in_window(g["date"], ctx.ref, DRIFT_WINDOW + DRIFT_BASE, DRIFT_WINDOW)]
            if len(r) < 10 or len(b) < 10:
                continue
            m_r, m_b = float(r["_res"].median()), float(b["_res"].median())
            scale = 1.4826 * float(np.median(np.abs(b["_res"] - m_b)))
            scale = max(scale, DRIFT_MIN_ABS[qn] / 2)
            shift = m_r - m_b
            zs = shift / scale
            lvl = 0
            if len(r) >= MIN_N and len(b) >= MIN_N and abs(zs) >= 0.5 and abs(shift) >= DRIFT_MIN_ABS[qn]:
                lvl = 1
            if len(r) >= 30 and len(b) >= 30 and abs(zs) >= 1.0 and abs(shift) >= 2 * DRIFT_MIN_ABS[qn]:
                lvl = 2
            cl = ["latest-test-only"]
            if "Advafab Micron150" in set(r["flavour"]) | set(b["flavour"]):
                cl.append("micron150")
            notes = []
            for vk in ("yarr", "analysis"):
                new = set(r[vk].dropna()) - set(b[vk].dropna())
                if new:
                    share = r[vk].isin(new).mean()
                    if share >= 0.2:
                        cl.append("version-rollout")
                        notes.append(f"new {vk} {sorted(new)} in {share:.0%} of recent tests")
            fl_r = r["flavour"].value_counts(normalize=True).head(2)
            notes.append("recent BM mix " + ", ".join(f"{k} {v:.0%}" for k, v in fl_r.items()))
            raw_r, raw_b = float(r[qn].median()), float(b[qn].median())
            R.add("etest_drift", f"{site} | {stage} | {thick} | {qn}", f"{DRIFT_WINDOW}d vs prev {DRIFT_BASE}d",
                  raw_r, raw_b, len(r), shift, n_baseline=len(b), p=mwu_p(r["_res"], b["_res"]), z=zs, level=lvl,
                  cap="watch" if (qn == "log_bad_pixels" and shift < 0) else None,
                  unit={"threshold": "e", "noise": "e", "log_bad_pixels": "log10(1+bad px)"}[qn] +
                       " (effect = shift of the residual from the BM-flavour reference)",
                  note=f"medians (raw) {raw_r:.3g} vs {raw_b:.3g}; residual shift {shift:+.3g} = {zs:+.2f} robust sd; "
                       + "; ".join(notes), checklist=cl)


def version_state(e: pd.DataFrame) -> dict:
    """{'site|stage|kind': {version: first-seen ISO date}}."""
    out = {}
    for kind in ("yarr", "analysis"):
        g = e.dropna(subset=[kind, "site"]).groupby(["site", "stage", kind])["date"].min()
        for (site, stage, v), t in g.items():
            out.setdefault(f"{site}|{stage}|{kind}", {})[str(v)] = t.strftime("%Y-%m-%d")
    return out


def detect_versions(ctx: Ctx, e: pd.DataFrame, R: Recorder, prev_state: dict | None, recent_days=21) -> dict:
    """One record per (kind, version) that is new at one or more sites since the previous run (first run: first
    seen at the site in the last `recent_days`). 'watch' when the version is new to the whole production; a site
    adopting a version already used elsewhere is recorded without a flag (the drift records note it)."""
    e = e[e["date"] <= ctx.ref]
    cur = version_state(e)
    prev = (prev_state or {}).get("versions")
    first_any = {}
    for kind in ("yarr", "analysis"):
        for v, t in e.dropna(subset=[kind]).groupby(kind)["date"].min().items():
            first_any[(kind, str(v))] = t
    seen_before = {(k.split("|")[2], v) for k, vs in (prev or {}).items() for v in vs}
    new = {}   # (kind, version) -> [(site, stage, first, n)]
    for key, vers in cur.items():
        site, stage, kind = key.split("|")
        for v, first in vers.items():
            if prev is not None:
                is_new = v not in prev.get(key, {})
            else:
                is_new = pd.Timestamp(first, tz="UTC") > ctx.ref - pd.Timedelta(days=recent_days)
            if is_new:
                n = int(((e["site"] == site) & (e["stage"] == stage) & (e[kind].astype(str) == v)).sum())
                new.setdefault((kind, v), []).append((site, stage, first, n))
    for (kind, v), sites in sorted(new.items()):
        t0 = first_any[(kind, v)]
        if prev is not None:
            overall = (kind, v) not in seen_before
            why = "not in the previous run's export" if overall else "new at these sites since the previous run"
        else:
            overall = t0 > ctx.ref - pd.Timedelta(days=recent_days)
            why = (f"first seen in the production in the last {recent_days} d" if overall else
                   f"new at these sites in the last {recent_days} d; used elsewhere since {t0:%Y-%m-%d}")
        n = sum(s[3] for s in sites)
        site_txt = ", ".join(f"{s}/{st} {f} ({k})" for s, st, f, k in sorted(sites, key=lambda x: x[2]))
        R.add("new_version", f"{kind} {v}", f"since {t0:%Y-%m-%d}", len({s[0] for s in sites}), None, n, None,
              rule_flag="watch" if overall else "none", unit="sites newly using it", version=v,
              first_seen=f"{t0:%Y-%m-%d}", sites=[list(s) for s in sites],
              note=f"{kind} {v}: {why}; sites (stage, first test, tests): {site_txt}",
              checklist=["version-rollout", "latest-test-only"])
    return cur


# ---------------------------------------------------------------------------
# 10. Flex QC
# ---------------------------------------------------------------------------

FLEX_WINDOWS, FLEX_BASE = (30, 60), 180


def detect_flex(ctx: Ctx, R: Recorder) -> None:
    from pcb_parquet import SITE_LABEL, build_pcb_data, pcb_frame
    p = pcb_frame(build_pcb_data())
    p = p[(p["family"] != "Tecnomec") & p["outcome"].isin(["Ready", "Unhappy", "Graveyard"])]
    p["t"] = pd.to_datetime(p["outcome_ts"]).dt.tz_localize("UTC")
    p = p[p["t"] <= ctx.ref]
    p["ready"] = p["outcome"] == "Ready"
    p["day"] = p["t"].dt.strftime("%Y-%m-%d")
    # decisions are signed off in bulk (hundreds of Ready on one day; batches written off to Graveyard together),
    # so the test uses the day-clustered dispersion; bulk failure days in the window are named in the note
    fails = p[~p["ready"]].groupby(["site", "day"]).size()
    bulk_fail = fails[fails >= BULK_MIN]
    # failures signed off on a bulk day (>= BULK_MIN by one site; batch write-offs) are kept out of the trend, as
    # for modules, and listed as bulk-day records ('watch' if in the last 28 d)
    bf_keys = set(bulk_fail.index)
    p["bulk"] = ~p["ready"] & pd.Series([(s, dd) in bf_keys for s, dd in zip(p["site"], p["day"])], index=p.index)
    for (s, dd), n in bulk_fail.items():
        recent = pd.Timestamp(dd, tz="UTC") > ctx.ref - pd.Timedelta(days=28)
        if not recent and pd.Timestamp(dd, tz="UTC") <= ctx.ref - pd.Timedelta(days=FLEX_BASE + max(FLEX_WINDOWS)):
            continue
        sub = p[(p["site"] == s) & (p["day"] == dd) & p["bulk"]]
        known = FLEX_KNOWN_BULK.get((s, dd))
        R.add("flex_qc_bulk_day", f"site:{SITE_LABEL.get(s, s)}", dd, int(n), None, int(n), None,
              unit="flex failures on one day", rule_flag="watch" if (recent and not known) else "none",
              note=(f"{known}; " if known else "") + "failures signed off together: " + ", ".join(f"{k} {v}" for k, v in sub["outcome"].value_counts()
                                                                   .items()) + "; batches " +
                   ", ".join(f"{k} ({v})" for k, v in sub["batch"].value_counts().head(3).items())
                   + ("" if recent else " (older than 28 d, listed for reference)"),
              checklist=["bulk-day"] + (["known-artefact"] if known else []))
    p = p[~p["bulk"]]
    groups = [("All", p)] + [(f"site:{SITE_LABEL.get(s, s)}", g) for s, g in p.groupby("site")]
    for W in FLEX_WINDOWS:
        for name, g in groups:
            r = g[in_window(g["t"], ctx.ref, W)]
            b = g[in_window(g["t"], ctx.ref, W + FLEX_BASE, W)]
            if len(r) + len(b) == 0:
                continue
            k_r, k_b = int(r["ready"].sum()), int(b["ready"].sum())
            y_r = 100 * k_r / len(r) if len(r) else np.nan
            y_b = 100 * k_b / len(b) if len(b) else np.nan
            eff = y_r - y_b
            pval, z, phi = prop_test(r["ready"], r["day"], b["ready"], b["day"])
            lvl = 0
            if len(r) >= MIN_N and len(b) >= 30 and abs(eff) >= 10:
                lvl = 1
            if len(r) >= 40 and len(b) >= 30 and abs(eff) >= 15:
                lvl = 2
            top = r.loc[~r["ready"], "batch"].value_counts().head(2)
            cl = ["decision-timing"] + (["small-n"] if len(r) < 30 else [])
            t_lo = (ctx.ref - pd.Timedelta(days=W)).strftime("%Y-%m-%d")
            bf = [(s, dd, n) for (s, dd), n in bulk_fail.items()
                  if t_lo < dd <= ctx.ref.strftime("%Y-%m-%d") and (name == "All" or SITE_LABEL.get(s, s) == name[5:])]
            notes = [f"Ready {k_r}/{len(r)} vs {k_b}/{len(b)} (by decision date, {r['day'].nunique()} vs "
                     f"{b['day'].nunique()} decision days, dispersion {phi:.1f})"]
            if len(top):
                notes.append("recent failures mostly " + ", ".join(f"{k} ({v})" for k, v in top.items()))
            if bf:
                cl.append("bulk-day")
                notes.append("bulk failure days left out: " + ", ".join(f"{s} {dd} ({n})" for s, dd, n in bf))
            R.add("flex_qc", name, f"{W}d vs prev {FLEX_BASE}d", y_r, y_b, len(r), eff, n_baseline=len(b),
                  p=pval, z=z, level=lvl, unit="pp (Ready share of decisions)", dispersion=phi,
                  cap="watch" if eff > 0 else None, note="; ".join(notes), checklist=cl)


# ---------------------------------------------------------------------------
# 11. Data checks
# ---------------------------------------------------------------------------

REQUIRED = {
    "graded.parquet": ["MODULE.serialNumber", "MODULE.cluster_code", "MODULE.currentStage_code", "MODULE.cts",
                       "MODULE.stages", "MODULE.locations", "BARE_MODULE_0.batch_number", LOADABLE_COL,
                       "GRADING.MODULE.module_type", FC_DATE_COL, "MODULE.MODULE/FINAL_COLD.E_SUMMARY.institution_code",
                       "MODULE.MODULE/FINAL_WARM.E_SUMMARY.date", "MODULE.MODULE/FINAL_WARM.E_SUMMARY.institution_code",
                       "MODULE.MODULE/FINAL_COLD.E_SUMMARY.TUNING_TUNED_THRESHOLD_MEAN_1",
                       "MODULE.MODULE/FINAL_COLD.E_SUMMARY.TUNING_TUNED_NOISE_MEAN_1",
                       "MODULE.MODULE/FINAL_COLD.E_SUMMARY.MODULE_BAD_PIXEL_NUMBER",
                       "MODULE.MODULE/FINAL_COLD.E_SUMMARY.TUNING_YARR_VERSION_1",
                       "MODULE.MODULE/FINAL_COLD.E_SUMMARY.ANALYSIS_VERSION",
                       "GRADING.FAILURE.electrical", "GRADING.FAILURE.non_electrical"],
    "df_pixel_flex.parquet": ["PCB.serialNumber", "PCB.stages", "PCB.locations", "PCB.populated_batch_number",
                              "PCB.PCB_DESIGN_VERSION", "PCB.hasParent_MODULE"],
    "df_pixel_modules.parquet": ["MODULE.serialNumber", "MODULE.cts"],
}


def nonnull_fraction(path: Path, cols: list[str]) -> dict[str, float]:
    """Non-null (and non-empty for lists) fraction per column, read column by column."""
    out = {}
    for c in cols:
        s = pd.read_parquet(path, columns=[c])[c]
        nn = s.notna()
        if s.dtype == object:
            nn &= ~s.map(lambda x: hasattr(x, "__len__") and not isinstance(x, str) and len(x) == 0)
        out[c] = float(nn.mean()) if len(s) else 0.0
    return out


def detect_data(ctx: Ctx, R: Recorder, prev_state: dict | None) -> dict:
    prev = (prev_state or {}).get("data", {})
    state = {}
    for path in sorted(DATA.glob("*.parquet")):
        f = pq.ParquetFile(path)
        md = f.schema_arrow.metadata or {}
        ts = md.get(b"timestamp", b"").decode()[:19] or None
        names = set(f.schema_arrow.names)
        st = {"rows": f.metadata.num_rows, "cols": f.metadata.num_columns, "timestamp": ts,
              "mtime": dt.datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")}
        req = REQUIRED.get(path.name, [])
        if req:
            present = [c for c in req if c in names]
            st["nonnull"] = nonnull_fraction(path, present)
            missing = [c for c in req if c not in names]
            st["missing_required"] = missing
            empty = [c for c, v in st["nonnull"].items() if v == 0]
            if missing or empty:
                R.add("data_check", f"{path.name} | required columns", "now", len(missing) + len(empty), 0,
                      len(req), None, rule_flag="strong", unit="columns",
                      note=f"missing {missing}; all empty {empty}", checklist=["schema-change"])
        p = prev.get(path.name)
        if p:
            d_rows = st["rows"] - p["rows"]
            rel = d_rows / max(p["rows"], 1)
            flag = "strong" if rel <= -0.05 else ("watch" if rel <= -0.005 else "none")
            R.add("data_check", f"{path.name} | rows", "vs previous run", st["rows"], p["rows"], st["rows"], d_rows,
                  rule_flag=flag, unit="rows", note=f"{d_rows:+d} rows ({rel:+.1%})", checklist=["schema-change"])
            d_cols = st["cols"] - p["cols"]
            lost = sorted(set(p.get("colnames_required", [])) - names)
            flag = "strong" if lost else ("watch" if abs(d_cols) > 0.05 * max(p["cols"], 1) else "none")
            R.add("data_check", f"{path.name} | columns", "vs previous run", st["cols"], p["cols"], st["cols"], d_cols,
                  rule_flag=flag, unit="columns", note=f"{d_cols:+d} columns" + (f"; required lost {lost}" if lost else ""),
                  checklist=["schema-change"])
            for c, v in st.get("nonnull", {}).items():
                v0 = p.get("nonnull", {}).get(c)
                if v0 is None:
                    continue
                if (v0 > 0 and v == 0) or (v0 - v) >= 0.2:
                    R.add("data_check", f"{path.name} | {c}", "vs previous run", v, v0, st["rows"], v - v0,
                          rule_flag="strong" if v == 0 else "watch", unit="non-null fraction",
                          note="newly empty" if v == 0 else f"filled fraction {v0:.2f} -> {v:.2f}",
                          checklist=["schema-change"])
        st["colnames_required"] = [c for c in req if c in names]
        state[path.name] = st
    # graded parquet older than the export it was graded from
    g, x = DATA / "graded.parquet", DATA / "df_pixel_modules_expanded_with_qc.parquet"
    if g.exists() and x.exists() and g.stat().st_mtime < x.stat().st_mtime:
        R.add("data_check", "graded.parquet | freshness", "now", None, None, None, None, rule_flag="strong",
              note="graded.parquet is older than df_pixel_modules_expanded_with_qc.parquet: grading not rerun",
              checklist=["schema-change"])
    # all-zero bare-module reception metrology per cluster: new placeholder records still arriving?
    zero = zero_bm_serials()
    q = ctx.quads.drop_duplicates("MODULE.serialNumber")
    zc = q[q["MODULE.serialNumber"].isin(zero)]["MODULE.cluster_code"].map(short).value_counts().to_dict()
    state["_zero_bm_metrology"] = zc
    pz = ((prev_state or {}).get("data", {}) or {}).get("_zero_bm_metrology", {})
    for c in sorted(set(zc) | set(pz)):
        n_now, n_prev = int(zc.get(c, 0)), pz.get(c)
        grow = n_now - n_prev if n_prev is not None else None
        R.add("data_check", f"zero bare-module metrology | cluster:{c}", "vs previous run", n_now, n_prev, n_now, grow,
              rule_flag="watch" if (grow is not None and grow >= 5) or (n_prev is None and pz and n_now >= 5)
              else "none", unit="quads",
              note=f"{n_now} production quads with all-zero reception metrology"
                   + (f" ({grow:+d} since the previous run)" if grow is not None else ""),
              checklist=["zero-metrology"])
    # production quad count vs previous run
    n = len(ctx.quads)
    p = (prev_state or {}).get("n_quads")
    if p:
        rel = (n - p) / p
        R.add("data_check", "production quads", "vs previous run", n, p, n, n - p,
              rule_flag="strong" if rel < -0.02 else ("watch" if rel < -0.002 else "none"), unit="quads",
              note=f"{n - p:+d} production quads (load_quads)", checklist=["schema-change"])
    return state


def suppress_all_driven(records: list[dict], share_min: float = 0.5) -> None:
    """An 'All' yield / failure-mix flag that one flagged cluster explains (>= share_min of the All excess, excess =
    k - n * baseline rate) repeats that cluster's flag: unflag it and say which cluster drives it."""
    def excess(r):
        if not r.get("n") or not r.get("n_baseline") or r.get("k") is None:
            return None
        return r["k"] - r["n"] * r["k_baseline"] / r["n_baseline"]
    for r in records:
        if r["metric"] not in ("yield", "failure_mix") or r["flag"] == "none" or not r["group"].startswith("All"):
            continue
        cat = r["group"].split(" | ", 1)[1] if " | " in r["group"] else None
        ex_all = excess(r)
        if not ex_all:
            continue
        best = None
        for c in records:
            if c["metric"] != r["metric"] or c["window"] != r["window"] or c["flag"] == "none":
                continue
            if not c["group"].startswith("cluster:"):
                continue
            ccat = c["group"].split(" | ", 1)[1] if " | " in c["group"] else None
            if ccat != cat:
                continue
            ex = excess(c)
            if ex is not None and ex / ex_all >= share_min and (best is None or ex > best[1]):
                best = (c["group"], ex)
        if best:
            r["note"] += f"; driven by {best[0]} ({best[1] / ex_all:.0%} of the excess): flag on the cluster record"
            r["flag"] = "none"
            r["suppressed"] = best[0]


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

FLAG_ORDER = {"strong": 0, "watch": 1, "none": 2}


def key_of(r: dict) -> str:
    return f"{r['metric']}|{r['group']}|{r['window']}" + (f"|{r.get('version')}" if r.get("version") else "")


def previous_run(out_dir: Path, data_date: str) -> tuple[Path | None, dict | None]:
    cands = sorted(p for p in out_dir.glob("????-??-??.json") if p.stem < data_date)
    if not cands:
        return None, None
    try:
        return cands[-1], json.loads(cands[-1].read_text())
    except (OSError, json.JSONDecodeError):
        return cands[-1], None


def compare(records: list[dict], prev: dict | None) -> dict:
    if not prev:
        return {"previous": None}
    old = {key_of(r): r for r in prev.get("records", [])}
    new = {key_of(r): r for r in records}
    out = {"previous": prev.get("meta", {}).get("data_date") or "unknown", "new": [], "escalated": [],
           "deescalated": [], "cleared": [],
           "persisting": []}
    for k, r in new.items():
        f0 = old.get(k, {}).get("flag", "none")
        f1 = r["flag"]
        if f1 != "none" and f0 == "none":
            out["new"].append(k)
        elif f1 == "strong" and f0 == "watch":
            out["escalated"].append(k)
        elif f1 == "watch" and f0 == "strong":
            out["deescalated"].append(k)
        elif f1 != "none":
            out["persisting"].append(k)
    for k, r in old.items():
        if r.get("flag", "none") != "none" and new.get(k, {}).get("flag", "none") == "none":
            out["cleared"].append(k)
    return out


def md_cell(x) -> str:
    if x is None:
        return "–"
    if isinstance(x, float):
        return f"{x:.3g}" if abs(x) < 1000 else f"{x:.0f}"
    return str(x).replace("|", "/")


def write_md(path: Path, meta: dict, records: list[dict], changes: dict, bulk: pd.DataFrame,
             backlog: dict) -> None:
    L = [f"# Production change detectors — data {meta['data_date']}", ""]
    L += [f"- Reference time {meta['ref']}" + (f" (back-test as of {meta['as_of']})" if meta["as_of"] else ""),
          f"- {meta['n_records']} records, {meta['n_tests']} tests (BH over all), "
          f"**{meta['n_strong']} strong, {meta['n_watch']} watch**. Runtime {meta['runtime_s']:.0f} s, "
          f"peak memory {meta['peak_rss_mb']:.0f} MB.", ""]
    flagged = sorted([r for r in records if r["flag"] != "none"],
                     key=lambda r: (FLAG_ORDER[r["flag"]], r["metric"], -(abs(r["z"] or 0)), r["q"] or 1))
    L += ["## Flagged", ""]
    if flagged:
        L += ["| flag | metric | group | window | value | baseline | effect | n | q | note | checklist |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in flagged:
            L.append("| " + " | ".join(md_cell(x) for x in (
                r["flag"], r["metric"], r["group"], r["window"], r["value"], r["baseline"],
                r["effect"], r["n"], r["q"], r["note"], ", ".join(r["checklist"]))) + " |")
    else:
        L.append("Nothing flagged.")
    L += ["", "## Changes since the previous run", ""]
    if not changes.get("previous"):
        L.append("No previous run.")
    else:
        L.append(f"Previous run: data {changes['previous']}.")
        for k in ("new", "escalated", "deescalated", "cleared"):
            v = changes.get(k, [])
            L.append(f"- {k}: {len(v)}" + (": " + "; ".join(v[:15]) + (" …" if len(v) > 15 else "") if v else ""))
        L.append(f"- persisting: {len(changes.get('persisting', []))}")
    L += ["", "## Bulk days (≥ 15 Unhappy / Graveyard moves by one cluster on one day; kept out of the trends)", ""]
    if len(bulk):
        L += ["| day | cluster | kind | moves | note |", "|---|---|---|---|---|"]
        for _, b in bulk.iterrows():
            L.append(f"| {b['day']} | {b['cluster']} | {b['kind']} | {b['n']} | "
                     f"{known_bulk(b['cluster'], b['day'], b['kind']) or ''} |")
    L += ["", "## Open Unhappy backlog (weekly, all episodes / without bulk-day episodes)", ""]
    if backlog:
        wk = backlog["All"]["weeks"]
        L += ["| group | " + " | ".join(w[5:] for w in wk[-6:]) + " |", "|---" * 7 + "|"]
        for g, s in backlog.items():
            L.append(f"| {g} | " + " | ".join(f"{a}/{b}" for a, b in zip(s["open"][-6:], s["open_no_bulk"][-6:])) + " |")
    L += ["", "## Records per metric", "", "| metric | records | tested | strong | watch |", "|---|---|---|---|---|"]
    for m in sorted({r["metric"] for r in records}):
        rs = [r for r in records if r["metric"] == m]
        L.append(f"| {m} | {len(rs)} | {sum(r['p'] is not None for r in rs)} | "
                 f"{sum(r['flag'] == 'strong' for r in rs)} | {sum(r['flag'] == 'watch' for r in rs)} |")
    used = sorted({c for r in flagged for c in r["checklist"]})
    if used:
        L += ["", "## Checklist items on flagged records", ""]
        L += [f"- **{c}**: {CHECKLIST.get(c, '')}" for c in used]
    L += ["", "Definitions: `agents/detectors.py` docstring and `BUILD_NOTES.md` in this folder. Flags need "
          "n ≥ 20, an effect above the metric's threshold and BH q < 0.05 (watch) / q < 0.01 with a larger effect "
          "(strong); improvements are capped at watch.", ""]
    path.write_text("\n".join(L))


def git_rev() -> str | None:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, timeout=10).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def ancestors() -> set[int]:
    pids, pid = set(), os.getpid()
    while pid > 1:
        pids.add(pid)
        try:
            pid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return pids


def busy() -> str | None:
    """A grading or the daily update is running (other than our own parent chain, so the detectors can be called
    at the end of monitoring/daily_update.sh): return what, else None."""
    mine = ancestors()
    for pat in ("grade.py", "daily_update"):
        r = subprocess.run(["pgrep", "-f", pat], capture_output=True, text=True)
        pids = [p for p in r.stdout.split() if int(p) not in mine]
        # pgrep -f also matches shells whose command line merely contains the pattern; check the cmdline
        for pid in pids:
            try:
                cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="ignore")
            except OSError:
                continue
            if pat in cmd and "detectors.py" not in cmd and "pgrep" not in cmd and "claude" not in cmd:
                return f"{pat} (pid {pid})"
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--as-of", help="back-test: cut event-based metrics at this date (YYYY-MM-DD); state-based "
                                    "metrics (grades, current stage) are still from the export")
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    ap.add_argument("--no-flex", action="store_true", help="skip the flex QC detector")
    ap.add_argument("--wait", action="store_true", help="wait (up to 3 h) while a grading / daily update runs")
    ap.add_argument("--force", action="store_true", help="skip the check for a running grading / daily update")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    for _ in range(0 if args.force else 36):
        b = busy()
        if not b:
            break
        if not args.wait:
            print(f"{b} is running; not starting (use --wait)", file=sys.stderr)
            return 3
        time.sleep(300)
    else:
        if not args.force:
            print("still busy after 3 h; giving up", file=sys.stderr)
            return 3

    t0 = time.time()
    data_date = data_date_str()
    out_dir = args.out_dir / "backtest" if args.as_of else args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"asof_{args.as_of}" if args.as_of else data_date
    prev_path, prev = (None, None) if args.as_of else previous_run(args.out_dir, data_date)
    prev_state = (prev or {}).get("state")

    ctx = Ctx(args.as_of, verbose=not args.quiet)
    R = Recorder()

    ctx.log("1-2 yield and failure mix")
    d = prepare_yield(ctx)
    detect_yield(ctx, d, R)
    detect_stuck(ctx, d, R)
    detect_failure_mix(ctx, d, R)
    del d
    ctx.log("3 Unhappy / Graveyard inflow")
    detect_ug_inflow(ctx, R)
    ctx.log("4 Unhappy backlog")
    backlog = detect_backlog(ctx, R)
    ctx.log("5-6 throughput, time to completion")
    detect_throughput(ctx, R)
    detect_ttc(ctx, R)
    ctx.log("7-8 electrical drift, versions")
    e = load_etests(ctx)
    detect_etest_drift(ctx, e, R)
    versions = detect_versions(ctx, e, R, prev_state)
    del e
    ctx.log("9 loading-site failures")
    detect_loading_failures(ctx, R)
    if not args.no_flex:
        ctx.log("10 flex QC")
        detect_flex(ctx, R)
    ctx.log("11 data checks")
    data_state = detect_data(ctx, R, prev_state)
    R.finalize()
    suppress_all_driven(R.records)

    records = sorted(R.records, key=lambda r: (FLAG_ORDER[r["flag"]], r["metric"], r["group"], r["window"]))
    changes = compare(records, prev)
    meta = {
        "data_date": data_date, "ref": ctx.ref.isoformat(), "export_ref": ctx.export_ref.isoformat(),
        "as_of": args.as_of, "run_at": dt.datetime.now().isoformat(timespec="seconds"), "git": git_rev(),
        "previous_file": str(prev_path) if prev_path else None,
        "n_records": len(records), "n_tests": sum(r["p"] is not None for r in records),
        "n_strong": sum(r["flag"] == "strong" for r in records), "n_watch": sum(r["flag"] == "watch" for r in records),
        "runtime_s": round(time.time() - t0, 1), "peak_rss_mb": round(rss_mb(), 0),
        "settings": {"bulk_min": BULK_MIN, "min_n": MIN_N, "q_watch": Q_WATCH, "q_strong": Q_STRONG,
                     "yield_windows": YIELD_WINDOWS, "yield_base": YIELD_BASE},
    }
    bulk = ctx.bulk.copy()
    state = {"versions": versions, "data": data_state, "n_quads": len(ctx.quads),
             "bulk_days": bulk.to_dict(orient="records")}
    out = {"meta": meta, "checklist_items": CHECKLIST, "records": records, "changes": changes,
           "backlog_weekly": backlog, "state": state}
    (out_dir / f"{stem}.json").write_text(json.dumps(out, indent=1, default=str))
    write_md(out_dir / f"{stem}.md", meta, records, changes, bulk, backlog)
    ctx.log(f"wrote {out_dir / stem}.json/.md: {meta['n_strong']} strong, {meta['n_watch']} watch, "
            f"{meta['n_records']} records; peak {rss_mb():.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
