#!/usr/bin/env python3
"""The case for dropping Final Warm (FW): repeatable analysis + generated note.

    PYTHONPATH=src python3 studies/final_warm/final_warm_case.py [--pdf]

Proposal: drop every FW test (config tests, minimum health, tuning, pixel failure analysis) and keep a
shortened warm IV only for modules without a warm IV after parylene.

Every argument is backed by a figure or table in output/final_warm/ and the numbers in the note
(output/final_warm/final_warm_case.md) are computed here. Selections: base S0 = production outer-system quads (thin L1 quads dropped)
(fw_data.py docstring); each section adds only the cuts it needs, listed in the note's selection table.
--pdf also renders the note via studies/cluster_report/md_to_pdf.py.

Inputs: data/graded.parquet (selection, failure blobs, disabled core columns), the raw export (test
values, versions, IV), ../module-grading/examples (criteria; section 12).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

import fw_data as F
from fw_data import FC, FW, IW, PPW, TC, UNM, es, ivc
from itkprod.grading import STUCK_COL, short_batch_label
from itkprod.paths import CACHE, ROOT, study_output

OUTPUT = study_output(__file__)
GRADING_REPO = ROOT.parent / "module-grading"
plt.rcParams.update({"font.size": 10.5, "axes.titlesize": 12, "savefig.dpi": 200, "savefig.bbox": "tight"})
plt.style.use("seaborn-v0_8-whitegrid")
C_FW, C_FC, C_BOTH, C_IW, C_GREY = "#e07b39", "#3a6abf", "#7d5ba6", "#3f9a68", "#a0a0a0"
SINCE_COST = pd.Timestamp("2026-06-01", tz="UTC")   # current FW procedure (durations)
SINCE_IV = pd.Timestamp("2026-01-01", tz="UTC")     # IV sweep times / post-parylene IV coverage
MIN_SITE = 20
REMOVED = {"MODULE/UNHAPPY", "MODULE/GRAVEYARD"}

SEL: list[tuple[str, str, int]] = []                # (section, selection, n) for the selection table
NUM: dict[str, object] = {}                         # numbers quoted in the note


def sel(section: str, text: str, n: int) -> None:
    SEL.append((section, text, int(n)))


def save(fig, name: str) -> str:
    fig.savefig(OUTPUT / name)
    plt.close(fig)
    return name


def md_table(df: pd.DataFrame, index=True) -> str:
    d = df.reset_index().rename(columns={"index": ""}) if index else df
    cols = [str(c) for c in d.columns]
    fmt = lambda v: (f"{v:,}" if isinstance(v, (int, np.integer)) else
                     f"{int(v):,}" if isinstance(v, (float, np.floating)) and v == v and float(v).is_integer() else
                     f"{v:,.1f}" if isinstance(v, (float, np.floating)) and v == v else
                     "" if v is None or (isinstance(v, float) and v != v) else str(v))
    rows = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    rows += ["| " + " | ".join(fmt(v) for v in r) + " |" for r in d.itertuples(index=False)]
    return "\n".join(rows)


def pct(a, b) -> str:
    return f"{100 * a / b:.1f}%" if b else "–"


def dstats(x: pd.Series) -> dict:
    x = pd.Series(x).dropna()
    return {"n": len(x), "median": x.median(), "p10": x.quantile(.1), "p90": x.quantile(.9)}


# ── 1. cost ───────────────────────────────────────────────────────────────────
def _site_sweeps(q, stage, since):
    d = q[F.iv_time(q, stage) >= since]
    s = pd.DataFrame({"site": d[ivc(stage, "institution_code")], "min": F.iv_sweep_minutes(d, stage)}).dropna()
    return s


def _hbox(ax, data, labels, color):
    """color: one colour or one per box."""
    """Horizontal box plot, first item on top: box = quartiles, line = median, whiskers 1.5 IQR, no outliers."""
    pos = np.arange(len(data))[::-1]
    bp = ax.boxplot(data, positions=pos, vert=False, widths=0.6, showfliers=False, patch_artist=True,
                    medianprops={"color": "#222", "lw": 1.6}, whiskerprops={"color": "#666"},
                    capprops={"color": "#666"}, boxprops={"edgecolor": "#555", "lw": 0.8})
    for b, c in zip(bp["boxes"], color if isinstance(color, list) else [color] * len(data)):
        b.set_facecolor(c)
    ax.set_yticks(pos)
    ax.set_yticklabels(labels, fontsize=8.5)
    ax.grid(axis="y", visible=False)
    return pos


def sec_cost(q):
    fwd = F._ts(q[es(FW, "date")])
    d = q[fwd >= SINCE_COST]
    sel("1 Cost", f"S0 with a FW E_SUMMARY since {SINCE_COST:%Y-%m-%d} (current procedure); per test, the records "
        "that ran it", len(d))
    tests, rows = [], []
    for t in F.FW_TESTS:                                   # IV first, then the order the tests run in
        if t == "IV_MEASURE":
            v, name = F.iv_sweep_minutes(d, FW), "IV (sweep)"
        else:
            v = pd.to_numeric(d.get(es(FW, f"{t}_MEASUREMENT_DURATION_1")), errors="coerce") / 60
            name = F.FAMILY.get(t, t)
        v = v.dropna()
        if len(v) < 0.01 * len(d):
            continue
        tests.append((name, v))
        rows.append((name, 100 * len(v) / len(d), v.quantile(.25), v.median(), v.quantile(.75), v.quantile(.9), len(v)))
    t = pd.DataFrame(rows, columns=["Test", "% of FW records running it", "Q1 (min)", "Median (min)", "Q3 (min)",
                                    "P90 (min)", "n"]
                     ).set_index("Test")
    full = pd.to_numeric(d[es(FW, "MODULE_SLDO")], errors="coerce") != -1
    sweep = F.iv_sweep_minutes(d, FW)
    durs = pd.concat([pd.to_numeric(d[es(FW, f"{x}_MEASUREMENT_DURATION_1")], errors="coerce")
                      for x in F.FW_TESTS[1:] if es(FW, f"{x}_MEASUREMENT_DURATION_1") in d], axis=1).sum(axis=1, min_count=1) / 60
    tot_full = (durs + sweep.fillna(0))[full].median()
    tot_red = (durs + sweep.fillna(0))[~full].median()
    NUM.update(cost_full=tot_full, cost_reduced=tot_red, cost_n=len(d),
               cost_full_p90=(durs + sweep.fillna(0))[full].quantile(.9), cost_reduced_p90=(durs + sweep.fillna(0))[~full].quantile(.9),
               cost_full_n=int((durs.notna() & full).sum()), cost_reduced_n=int((durs.notna() & ~full).sum()))
    t.round(1).to_csv(OUTPUT / "01_fw_test_durations.csv")

    sw = {"FW": _site_sweeps(q, FW, SINCE_IV)}
    sel("1 Cost", f"S0 with a FW IV sweep (IV_ARRAY_time) since {SINCE_IV:%Y-%m-%d}; sites shown if >= {MIN_SITE} at FW", len(sw["FW"]))
    agg = {k: v.groupby("site")["min"].agg(n="size", q1=lambda x: x.quantile(.25), median="median",
                                           q3=lambda x: x.quantile(.75)) for k, v in sw.items()}
    g = agg["FW"][agg["FW"].n >= MIN_SITE].sort_values("median")
    sites = [x for x in g.index]
    both = pd.concat({k: v.reindex(sites) for k, v in agg.items()}, axis=1)
    both.round(1).to_csv(OUTPUT / "01_iv_sweep_minutes_by_site.csv")
    NUM.update(iv_fast=g["median"].min(), iv_slow=g["median"].max(), iv_fast_site=g.index[0],
               iv_slow_site=g.index[-1], iv_median=sw["FW"]["min"].median())

    note = "Box: quartiles; line: median; whiskers: 1.5 × IQR (outliers not drawn); records in brackets."
    figs = []
    fig, a = plt.subplots(figsize=(7.5, 5.2))
    _hbox(a, [v.values for _, v in tests], [f"{n} ({len(v):,})" for n, v in tests], C_FW)
    a.set_xlabel("Measurement time per module (min)")
    a.set_title(f"Final Warm tests in running order (since {SINCE_COST:%b %Y})\nmedian total: full FW "
                f"{tot_full:.0f} min, reduced FW {tot_red:.0f} min", loc="left", fontsize=11)
    fig.text(0.01, -0.03, note, fontsize=8, color="#555")
    figs.append(save(fig, "01_fw_test_times.png"))
    hi = max(np.nanpercentile(np.concatenate([sw[k]["min"].values for k in sw]), 99), 10)
    s_ = sw["FW"]
    data = [s_.loc[s_.site == x, "min"].values for x in sites]
    fig, ax = plt.subplots(figsize=(7.5, 5.2))
    _hbox(ax, data, [f"{x} ({len(v)})" for x, v in zip(sites, data)], C_FW)
    ax.set_xlim(0, hi)
    ax.set_xlabel("IV sweep duration (min)")
    ax.set_title(f"Final Warm IV sweep time by site (since {SINCE_IV:%b %Y})", loc="left", fontsize=11)
    fig.text(0.01, -0.03, note, fontsize=8, color="#555")
    figs.append(save(fig, "01_fw_iv_by_site.png"))

    # total FW measurement time per module and site (current procedure)
    tot = pd.DataFrame({"site": d[es(FW, "institution_code")], "min": durs + sweep.fillna(0), "full": full})
    tot = tot[durs.notna()]
    ts = tot.groupby("site")["min"].agg(["size", "median"])
    ts = ts[ts["size"] >= MIN_SITE].sort_values("median")
    red = tot.groupby("site")["full"].mean().reindex(ts.index) < 0.5
    sel("1 Cost", f"Total per module: the FW records above with test durations, sites with >= {MIN_SITE}", int(ts["size"].sum()))
    ts.assign(reduced=red).round(1).to_csv(OUTPUT / "01_fw_total_minutes_by_site.csv")
    sldo = pd.to_numeric(d[es(FW, "SLDO_MEASUREMENT_DURATION_1")], errors="coerce") / 60
    sl = sldo.groupby(d[es(FW, "institution_code")]).median().reindex(ts.index[~red.values]).dropna()
    NUM.update(sldo_slow=sl.max(), sldo_slow_site=sl.idxmax(), sldo_fast=sl.min(), sldo_fast_site=sl.idxmin())
    NUM.update(tot_fast=ts["median"].min(), tot_fast_site=ts.index[0], tot_slow=ts["median"].max(),
               tot_slow_site=ts.index[-1])
    # bar = median total, split by each test group's share of the site's summed FW time; line = median → Q3
    dur = lambda x: pd.to_numeric(d[es(FW, f"{x}_MEASUREMENT_DURATION_1")], errors="coerce").fillna(0) / 60
    groups = {"IV sweep": sweep.fillna(0), "SLDO": dur("SLDO"),
              "other config tests": sum(dur(x) for x in ["ADC_CALIBRATION", "ANALOG_READBACK", "VCAL_CALIBRATION",
                                                         "INJECTION_CAPACITANCE", "LP_MODE", "DATA_TRANSMISSION"]
                                        if es(FW, f"{x}_MEASUREMENT_DURATION_1") in d),
              "minimum health": dur("MIN_HEALTH_TEST"), "tuning": dur("TUNING"),
              "pixel failure analysis": dur("PIXEL_FAILURE_ANALYSIS")}
    gcol = ["#9b8ec4", "#d9774b", "#f2b880", "#b3d1ec", "#5b8fc7", "#2d5a8c"]   # IV | config (warm) | YARR (blues)
    G = pd.DataFrame(groups).loc[tot.index]
    # sites that upload no IV time points: estimate the sweep from their own timed IVs at any stage (all export
    # modules, incl. pre-production), added on top of the median total and drawn hatched
    no_iv = [x for x in ts.index if (G.loc[tot.site == x, "IV sweep"] > 0).mean() < 0.5]
    est = {}
    if no_iv:
        stg = ["INITIAL_WARM", "POST_PARYLENE_WARM", "FINAL_WARM", "FINAL_COLD"]
        cols = [ivc(f"MODULE/{x}", f) for x in stg for f in ("institution_code", "IV_ARRAY_time")]
        raw = pq.read_table(F.RAW, columns=cols).to_pandas()
        for site in no_iv:
            v = pd.concat([F.iv_sweep_minutes(raw[raw[ivc(f"MODULE/{x}", "institution_code")] == site], f"MODULE/{x}")
                           for x in stg]).dropna()
            if len(v):
                est[site] = (v.median(), len(v))
    NUM.update(iv_est=est)
    share = G.groupby(tot.site).sum().reindex(ts.index)
    share = share.div(share.sum(axis=1), axis=0)
    q3 = tot.groupby("site")["min"].quantile(.75).reindex(ts.index)
    seg = share.mul(ts["median"], axis=0)
    for site, (m, _) in est.items():
        seg.loc[site, "IV sweep"] = m          # estimated; the measured totals had no IV time
    tot_plot = seg.sum(axis=1)
    q3 = q3 + (tot_plot - ts["median"])
    seg.assign(total_median=ts["median"], q3=q3).round(1).to_csv(OUTPUT / "01_fw_total_by_site_split.csv")
    fig, ax = plt.subplots(figsize=(8, 5.6))
    y = np.arange(len(ts))[::-1]
    left = np.zeros(len(ts))
    isest = np.array([x in est for x in ts.index])
    for (g, c) in zip(groups, gcol):
        ax.barh(y[~isest] if g == "IV sweep" else y, (seg[g][~isest] if g == "IV sweep" else seg[g]),
                left=left[~isest] if g == "IV sweep" else left, color=c, height=0.65, edgecolor="white", lw=0.8, label=g)
        if g == "IV sweep" and isest.any():
            ax.barh(y[isest], seg[g][isest], left=left[isest], color="white", height=0.65, edgecolor=c, hatch="////",
                    lw=0.8, label="IV sweep (estimated)")
        left += seg[g].values
    ax.hlines(y, tot_plot, q3, color="#555", lw=1.3)
    ax.plot(q3, y, "|", color="#555", ms=9, mew=1.3)
    for yy, m in zip(y, tot_plot):
        ax.text(m - 1, yy, f"{m:.0f}", ha="right", va="center", fontsize=7.5, color="white")
    ax.set_yticks(y)
    ax.set_yticklabels([f"{x}{' (reduced FW)' if red[x] else ''} ({n})" for x, n in ts["size"].items()], fontsize=8.5)
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, q3.max() * 1.05)
    ax.set_xlabel("Final Warm measurement time per module (min)")
    ax.set_title(f"Final Warm measurement time per module, by site (since {SINCE_COST:%b %Y})", loc="left", fontsize=11)
    h, l = ax.get_legend_handles_labels()
    ax.legend(h, l, ncol=3, fontsize=8, loc="upper left", bbox_to_anchor=(0, -0.1), frameon=False)
    fig.text(0.01, -0.1, "Bar: median total, split by each test group's share of the site's total FW time. "
             "Line: up to the upper quartile. Records in brackets.\nHatched: IV sweep estimated from the site's own "
             "timed IVs (no time points uploaded at FW). Stand time (cooling, connecting, upload) not included.",
             fontsize=8, color="#555", va="top")
    figs.append(save(fig, "01_fw_total_by_site.png"))
    figs.append(_fw_session(d, groups, gcol, red))
    return {"table": t, "figs": figs, "iv_sites": both}


SESSION_MAX_H = 24          # a record's tests are split into separate runs at gaps longer than this
CLOCK_TOL_MIN = 30          # clocks line up if |median gap config-test block <-> YARR block| <= this (offsets are >= 1 h)
YARR_TESTS = ["MIN_HEALTH_TEST", "TUNING", "PIXEL_FAILURE_ANALYSIS"]


# IV + config-test timestamps are local wall time labelled UTC at some sites / periods (YARR scans are true UTC):
# read them as local time in the site's zone where that lines them up with the YARR scans (_clock_table)
SITE_TZ = {"ANL": "America/Chicago", "APS": "America/Chicago", "LBNL_PIXEL_MODULES": "America/Los_Angeles",
           "SLAC": "America/Los_Angeles", "UCSC": "America/Los_Angeles", "HR": "Asia/Tokyo", "KEK": "Asia/Tokyo",
           "GL": "Europe/London", "LIV": "Europe/London", "OX": "Europe/London", "RAL": "Europe/London",
           "EDI": "Europe/London", "GOETTINGEN": "Europe/Berlin", "MPP": "Europe/Berlin", "BONN": "Europe/Berlin",
           "SIEGEN": "Europe/Berlin", "INFN_BOLOGNA": "Europe/Rome", "INFN_LECCE": "Europe/Rome",
           "INFN_UDINE": "Europe/Rome", "INFN_TRENTO": "Europe/Rome", "INFN_GENOVA": "Europe/Rome",
           "INFN_MILANO": "Europe/Rome", "UIO": "Europe/Oslo", "UNIBERGEN": "Europe/Oslo", "CERN": "Europe/Zurich",
           "IJCLAB": "Europe/Paris", "IRFU": "Europe/Paris", "LPNHE": "Europe/Paris", "IFAE": "Europe/Madrid"}
CLOCK = None                # {(site, "YYYY-MM"): "utc" | "local"}, set by _clock_table; missing = not usable


def _site_of(d, stage):
    return d[es(stage, "institution_code")].fillna(d[ivc(stage, "institution_code")]) \
        if ivc(stage, "institution_code") in d else d[es(stage, "institution_code")]


def _local_to_utc(ts, site):
    out = pd.Series(pd.NaT, index=ts.index, dtype="datetime64[ns, UTC]")
    for x, tz in SITE_TZ.items():
        k = (site == x) & ts.notna()
        if k.any():
            out[k] = ts[k].dt.tz_localize(None).dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    return out


def _clock_table(d):
    """Per site x month of the FW records in d: does reading the IV / config times as labelled ("utc") or as local
    time ("local") put the median gap between the IV / config-test block and the YARR block (either order) within
    CLOCK_TOL_MIN? The closer reading wins. Months with < 5
    records take the site's overall choice."""
    S, E = _raw_intervals(d, FW)
    cfg = [k for k in S if k not in YARR_TESTS]
    site = _site_of(d, FW)
    y0, y1 = S[YARR_TESTS].min(axis=1), E[YARR_TESTS].max(axis=1)

    def sep(c0, c1):      # gap between the config block and the YARR block, whichever runs first (< 0: interleaved)
        return np.maximum((y0 - c1).dt.total_seconds(), (c0 - y1).dt.total_seconds()) / 60
    Sl = pd.DataFrame({k: _local_to_utc(S[k], site) for k in cfg})
    El = Sl + (E[cfg] - S[cfg])
    sw = {"utc": sep(S[cfg].min(axis=1), E[cfg].max(axis=1)), "local": sep(Sl.min(axis=1), El.max(axis=1))}
    month = S[cfg].min(axis=1).dt.strftime("%Y-%m")
    t = pd.DataFrame({"site": site, "month": month, **sw}).dropna()

    def pick(g):
        m = g[["utc", "local"]].median()
        best = m.abs().idxmin()
        return pd.Series({"n": len(g), "median_gap_as_labelled": m["utc"], "median_gap_as_local": m["local"],
                          "clock": best if abs(m[best]) <= CLOCK_TOL_MIN else None})
    bym = t.groupby(["site", "month"]).apply(pick)
    bys = t.groupby("site").apply(pick)
    small = bym["n"] < 5
    bym.loc[small, "clock"] = [bys.loc[x, "clock"] for x, _ in bym.index[small]]
    return bym, bys


def _test_intervals(d, stage):
    """(start, end) frames, one column per test (IV + E_SUMMARY tests) of `stage`, IV / config times corrected with
    CLOCK (rows with no usable clock: NaT)."""
    S, E = _raw_intervals(d, stage)
    if CLOCK is None:
        return S, E
    cfg = [k for k in S if k not in YARR_TESTS]
    site = _site_of(d, stage)
    month = S[cfg].min(axis=1).dt.strftime("%Y-%m")
    clk = pd.Series([CLOCK.get((a, b)) for a, b in zip(site, month)], index=d.index)
    loc = clk == "local"
    dur = E - S
    for k in cfg:
        S.loc[loc, k] = _local_to_utc(S.loc[loc, k], site[loc])
    E = S + dur
    bad = clk.isna() & S[YARR_TESTS].notna().any(axis=1)
    S.loc[bad.values] = pd.NaT
    E.loc[bad.values] = pd.NaT
    return _main_run(S, E, stage)


SPLIT_COUNT = {}            # stage -> records whose tests were split into separate runs


def _main_run(S, E, stage):
    """A stage record can combine tests from different runs (e.g. an IV weeks before the rest, or one test redone
    later). Split each record's tests at gaps > SESSION_MAX_H and keep the run with the most test time."""
    span = (E.max(axis=1) - S.min(axis=1)).dt.total_seconds() / 3600
    n = 0
    for i in span.index[span > SESSION_MAX_H]:
        iv = sorted((a, b, k) for k, a, b in zip(S.columns, S.loc[i], E.loc[i]) if pd.notna(a))
        runs, cur, end = [], [], None
        for a, b, k in iv:
            if end is not None and (a - end).total_seconds() / 3600 > SESSION_MAX_H:
                runs.append(cur)
                cur = []
            cur.append((a, b, k))
            end = b if end is None or not cur[:-1] else max(end, b)
        runs.append(cur)
        if len(runs) > 1:
            best = max(runs, key=lambda r: sum((b - a).total_seconds() for a, b, _ in r))
            drop = [k for r in runs if r is not best for _, _, k in r]
            S.loc[i, drop] = pd.NaT
            E.loc[i, drop] = pd.NaT
            n += 1
    SPLIT_COUNT[stage] = SPLIT_COUNT.get(stage, 0) + n
    return S, E


def _raw_intervals(d, stage):
    """(start, end) frames, one column per test (IV + E_SUMMARY tests) of `stage`, as recorded."""
    start, dur = {}, {}
    ivd = ivc(stage, "MEASUREMENT_DURATION")
    start["IV"] = F.iv_time(d, stage)
    dur["IV"] = F.iv_sweep_minutes(d, stage).fillna(pd.to_numeric(d[ivd], errors="coerce") / 60 if ivd in d else np.nan)
    for x in F.FW_TESTS[1:]:
        c = es(stage, f"{x}_MEASUREMENT_DATE_1")
        if c in d:
            start[x] = F._ts(d[c])
            dur[x] = pd.to_numeric(d[es(stage, f"{x}_MEASUREMENT_DURATION_1")], errors="coerce") / 60
    S = pd.DataFrame(start)
    E = pd.DataFrame({k: start[k] + pd.to_timedelta(dur[k], unit="min") for k in start})
    return S.where(E.notna()), E.where(S.notna())


def _fw_session(d, groups, gcol, red):
    """Stand session per module = first FW test start -> last FW test end (IV + all E_SUMMARY tests), split into
    time with a test running (union of the test intervals) and pauses between tests. Only for sites whose IV / config
    test clock agrees with the YARR clock (elsewhere the IV and config tests are local time labelled UTC, so the span
    is off by whole hours; see docs/knowledge/project_etest_timestamps.md)."""
    global CLOCK
    bym, bys = _clock_table(Q_ALL)
    CLOCK = {k: v for k, v in bym["clock"].items() if v is not None}
    bym.round(1).to_csv(OUTPUT / "01_fw_clock_check_by_site_month.csv")
    S, E = _test_intervals(d, FW)
    cfg = [k for k in S if k not in YARR_TESTS]
    m = lambda x: x.dt.total_seconds() / 60
    site = d[es(FW, "institution_code")]
    ok_sites = site.unique()

    def busy(i):                              # union of the test intervals, minutes
        iv = sorted((a, b) for a, b in zip(S.loc[i], E.loc[i]) if pd.notna(a))
        tot, cur0, cur1 = 0.0, None, None
        for a, b in iv:
            if cur1 is None or a > cur1:
                tot += 0 if cur1 is None else (cur1 - cur0).total_seconds()
                cur0, cur1 = a, b
            else:
                cur1 = max(cur1, b)
        return (tot + (cur1 - cur0).total_seconds()) / 60 if cur1 is not None else np.nan

    span = m(E.max(axis=1) - S.min(axis=1))
    keep = site.isin(ok_sites) & S[YARR_TESTS].notna().any(axis=1) & S[cfg].notna().any(axis=1) & span.notna()
    long_ = keep & (span > 60 * SESSION_MAX_H)
    keep &= ~long_
    r = pd.DataFrame({"site": site[keep], "session": span[keep]})
    r["busy"] = [busy(i) for i in r.index]
    r["pause"] = (r["session"] - r["busy"]).clip(lower=0)
    st = r.groupby("site").agg(n=("session", "size"), session=("session", "median"), busy=("busy", "median"),
                               q3=("session", lambda x: x.quantile(.75)))
    st = st[st["n"] >= MIN_SITE].sort_values("session")
    nloc = sum(v == "local" for v in CLOCK.values())
    sel("1 Cost", f"Stand session: the FW records above whose IV/config-test clock lines up with the YARR clock (as "
        f"labelled or read as local time, per site x month: |median gap config block <-> YARR block| <= {CLOCK_TOL_MIN} min; "
        f"{nloc} site-months read as local time), with config tests or an IV and YARR scans, "
        f"tests split into runs at gaps > {SESSION_MAX_H} h, the run with the most test time kept "
        f"({SPLIT_COUNT.get(FW, 0)} records split; {int(long_.sum())} runs still > {SESSION_MAX_H} h left out)",
        int(st["n"].sum()))
    # test time split by the same groups as the total plot (share of the site's summed test time); pauses grey
    G = pd.DataFrame(groups).loc[r.index].groupby(r["site"]).sum().reindex(st.index)
    seg = G.div(G.sum(axis=1), axis=0).mul(st["busy"], axis=0)
    seg["pauses between tests"] = (st["session"] - st["busy"]).clip(lower=0)
    seg.assign(session_median=st["session"], q3=st["q3"], n=st["n"]).round(1).to_csv(OUTPUT / "01_fw_session_by_site.csv")
    bys.round(1).to_csv(OUTPUT / "01_fw_clock_check_by_site.csv")
    rr = r[r.site.isin(st.index)]
    NUM.update(sess_all=(rr["session"].median(), rr["session"].quantile(.9), len(rr), len(st)),
               pause_all=(rr["pause"].median(), rr["pause"].quantile(.9)))
    NUM.update(sess=st, sess_long=int(long_.sum()),
               sess_excl=sorted(x for x, n in site.value_counts().items() if n >= MIN_SITE and x not in st.index),
               sess_local=sorted({a for (a, _), v in CLOCK.items() if v == "local"} & set(st.index)))

    fig, ax = plt.subplots(figsize=(8, 4.8))
    y = np.arange(len(st))[::-1]
    left = np.zeros(len(st))
    for g_, c in zip(seg.columns, gcol + ["#d4d4d4"]):
        ax.barh(y, seg[g_], left=left, color=c, height=0.65, edgecolor="white", lw=0.8, label=g_)
        left += seg[g_].values
    xmax = 1.6 * st["session"].max()
    q3c = st["q3"].clip(upper=xmax * 0.97)
    ax.hlines(y, st["session"], q3c, color="#555", lw=1.3)
    for yy, q_, qc in zip(y, st["q3"], q3c):
        if q_ > qc:
            ax.plot(qc, yy, ">", color="#555", ms=6)
            ax.text(qc, yy + 0.38, f"Q3 {q_ / 60:.0f} h", ha="right", va="bottom", fontsize=7.5, color="#555")
        else:
            ax.plot(qc, yy, "|", color="#555", ms=9, mew=1.3)
    for yy, (tot_, b_) in zip(y, zip(st["session"], st["busy"])):
        ax.text(tot_ - 2, yy, f"{tot_:.0f}", ha="right", va="center", fontsize=7.5, color="#333")
    ax.set_yticks(y)
    ax.set_yticklabels([f"{x}{' (reduced FW)' if red.get(x, False) else ''} ({n})" for x, n in st["n"].items()],
                       fontsize=8.5)
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, xmax)
    ax.set_xlabel("Minutes per module, first FW test start → last FW test end")
    ax.set_title(f"Final Warm time on the stand per module, by site (since {SINCE_COST:%b %Y})", loc="left", fontsize=11)
    ax.legend(ncol=4, fontsize=8, loc="upper left", bbox_to_anchor=(0, -0.11), frameon=False)
    fig.text(0.01, -0.1, "Bar: median session; coloured = time with a test running (median, split as in the total "
             "plot), grey = pauses between tests. Line: up to the upper quartile.\nIV/config-test times read as local time where the site records them so (see note). "
             f"Tests more than {SESSION_MAX_H} h apart count as separate runs (main run kept).\nMounting, connecting and cooling between modules are not in the "
             "session: see the changeover figure.", fontsize=8, color="#555", va="top")
    figs = [save(fig, "01_fw_session_by_site.png")]
    r["s"], r["e"] = S.min(axis=1)[r.index], E.max(axis=1)[r.index]
    return figs + [_fw_loads(r[r.site.isin(st.index)], st)]


MHT_TRIM_SIGMA = 150      # e; FW minimum health on a trimmed (earlier-tune) config: threshold spread below this
OUTER_QUAD_PREFIX = "20UPGM2"   # outer-system (thick) quads; the thin L1 quads 20UPIM1 are left out of S0
Q_ALL = None               # S0 frame, set in main (all stages, for changeovers)
CHANGEOVER_MAX_H = 4        # a gap up to this long between a load and the next test session counts as a changeover


def _fw_loads(r, st):
    """Most sites test several modules at once (multi-module box or several stands): FW sessions that overlap in time
    are merged into one stand load. Stand time per module = load span / modules in the load. Changeover = end of a
    load -> start of the next test session at the site of any stage (IW / PPW / FW / FC, S0 only), if
    <= CHANGEOVER_MAX_H; it is measurable only where loads follow each other the same day."""
    other = []
    Q = Q_ALL
    for stg in [IW, PPW, FW, FC]:
        S, E = _test_intervals(Q, stg)
        o = pd.DataFrame({"site": Q[es(stg, "institution_code")], "s": S.min(axis=1), "e": E.max(axis=1)}).dropna()
        o["stage"] = stg.replace("MODULE/", "")
        other.append(o[(o.e - o.s) < pd.Timedelta(hours=SESSION_MAX_H)])
    other = pd.concat(other).sort_values("s")
    rows, co = [], []
    for site, g in r.sort_values("s").groupby("site"):
        loads, cur = [], None
        for sn, s_, e_ in zip(g.index, g.s, g.e):
            if cur and s_ <= cur[1]:
                cur = [cur[0], max(cur[1], e_), cur[2] + 1, cur[3] | {sn}]
            else:
                if cur:
                    loads.append(cur)
                cur = [s_, e_, 1, {sn}]
        loads.append(cur)
        oo = other[other.site == site]
        o = oo.s.values
        for a, b, n, sns in loads:
            rows.append((site, n, (b - a).total_seconds() / 60))
            i = np.searchsorted(o, b.tz_convert(None).to_datetime64(), side="right")
            if i < len(o):
                gap = (pd.Timestamp(o[i], tz="UTC") - b).total_seconds() / 60
                if gap <= 60 * CHANGEOVER_MAX_H:
                    co.append((site, gap, oo.stage.iloc[i], oo.index[i] in sns))
    L = pd.DataFrame(rows, columns=["site", "modules", "span"])
    L["per_module"] = L["span"] / L["modules"]
    C = pd.DataFrame(co, columns=["site", "gap", "next_stage", "same_module"])
    C.round(1).to_csv(OUTPUT / "01_fw_changeovers.csv", index=False)
    NUM.update(stand_all=(L["per_module"].median(), L["per_module"].quantile(.9), len(L)),
               co_kind={k: (C.loc[C.same_module == (k == "cool"), "gap"].median(),
                            C.loc[C.same_module == (k == "cool"), "gap"].quantile(.9),
                            int((C.same_module == (k == "cool")).sum())) for k in ("cool", "swap")})
    NUM.update(co_n=len(C), co_cool=int(C.same_module.sum()), co_cool_med=C.loc[C.same_module, "gap"].median(),
               co_swap_med=C.loc[~C.same_module, "gap"].median())
    t = pd.DataFrame({"loads": L.groupby("site").size(), "modules_per_load_median": L.groupby("site")["modules"].median(),
                      "modules_per_load_max": L.groupby("site")["modules"].max(),
                      "load_span_median_min": L.groupby("site")["span"].median(),
                      "stand_min_per_module_median": L.groupby("site")["per_module"].median(),
                      "stand_min_per_module_q3": L.groupby("site")["per_module"].quantile(.75),
                      "session_median_min": st["session"],
                      "changeovers": C.groupby("site").size(), "changeover_median_min": C.groupby("site")["gap"].median()}
                     ).reindex(st.index)
    t["changeovers"] = t["changeovers"].fillna(0).astype(int)
    t.round(1).to_csv(OUTPUT / "01_fw_stand_loads_by_site.csv")
    NUM.update(loads=t)
    sel("1 Cost", f"Stand loads: the stand-session records above; overlapping sessions at a site merged into one load; "
        f"changeover = load end -> next test session (IW/PPW/FW/FC, S0) at the site within {CHANGEOVER_MAX_H} h",
        int(L["modules"].sum()))

    t = t.sort_values("stand_min_per_module_median")
    fig, ax = plt.subplots(figsize=(8, 4.6))
    y = np.arange(len(t))[::-1]
    ax.barh(y + 0.17, t["session_median_min"], height=0.32, color="#d4d4d4", edgecolor="white",
            label="one module's session (previous figure)")
    ax.barh(y - 0.17, t["stand_min_per_module_median"], height=0.32, color="#5b8fc7", edgecolor="white",
            label="stand time per module = load span ÷ modules in the load")
    ax.hlines(y - 0.17, t["stand_min_per_module_median"], t["stand_min_per_module_q3"], color="#555", lw=1.2)
    ax.plot(t["stand_min_per_module_q3"], y - 0.17, "|", color="#555", ms=7, mew=1.2)
    for yy, (_, x) in zip(y, t.iterrows()):
        ax.text(x["session_median_min"] + 3, yy + 0.17, f"{x['session_median_min']:.0f}", va="center", fontsize=7.5,
                color="#555")
        ax.text(x["stand_min_per_module_q3"] + 3, yy - 0.17, f"{x['stand_min_per_module_median']:.0f}", va="center",
                fontsize=7.5, color="#2d5a8c")
        co_ = (f"changeover {x['changeover_median_min']:.0f} min (n={int(x['changeovers'])})" if x["changeovers"] >= 10
               else "changeover not measurable")
        ax.annotate(f"{x['modules_per_load_median']:.0f} modules/load (max {x['modules_per_load_max']:.0f}); {co_}",
                    (1.01, yy), xycoords=("axes fraction", "data"), va="center", fontsize=7.5, color="#333")
    ax.set_yticks(y)
    ax.set_yticklabels([f"{x} ({n})" for x, n in t["loads"].items()], fontsize=8.5)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Minutes")
    ax.set_title(f"Final Warm stand time per module when modules share a stand load (since {SINCE_COST:%b %Y})",
                 loc="left", fontsize=11)
    ax.legend(fontsize=8, loc="upper left", bbox_to_anchor=(0, -0.12), frameon=False, ncol=1)
    fig.text(0.01, -0.12, f"Load = FW sessions at a site that overlap in time (multi-module box or parallel stands); "
             f"loads in brackets. Blue: median, line to the upper quartile.\nChangeover = end of a load → next test "
             f"session at the site (IW, PPW, FW or FC) within {CHANGEOVER_MAX_H} h; shown where ≥ 10. Tests of "
             "non-production modules are not in the sample.", fontsize=8, color="#555", va="top")
    figs = [save(fig, "01_fw_stand_loads_by_site.png")]
    return figs + [_changeover_fig(C)]


def _changeover_fig(C):
    """Gaps after a FW load: the same modules continuing to Final Cold (warm -> cold in the same box: cool-down) vs.
    a different module's session (module swap). Box per site and kind where >= 10 gaps; every gap drawn as a dot."""
    C = C.assign(kind=np.where(C.same_module, "cool", "swap"))
    kinds = {"cool": ("same modules → Final Cold (cool-down)", C_FC), "swap": ("next module (unmount / mount)", C_FW)}
    sites = C.groupby("site")["gap"].size()
    sites = sites[sites >= 10].index
    order = C[C.site.isin(sites)].groupby("site")["gap"].median().sort_values().index.tolist()
    fig, ax = plt.subplots(figsize=(8, 0.6 * len(order) + 1.4))
    rng = np.random.default_rng(1)
    ys = np.arange(len(order))[::-1]
    for (k, (lab, c)), off in zip(kinds.items(), [0.18, -0.18]):
        for x, yy in zip(order, ys):
            v = C.loc[(C.site == x) & (C.kind == k), "gap"].values
            if len(v) >= 10:
                bp = ax.boxplot([v], positions=[yy + off], vert=False, widths=0.3, showfliers=False, patch_artist=True,
                                medianprops={"color": "#222", "lw": 1.5}, whiskerprops={"color": "#666"},
                                capprops={"color": "#666"}, boxprops={"edgecolor": "#555", "lw": 0.8, "facecolor": c,
                                                                      "alpha": 0.35})
                ax.text(60 * CHANGEOVER_MAX_H + 4, yy + off, f"{np.median(v):.0f} (n={len(v)})", va="center",
                        fontsize=7.5, color="#333")
            ax.scatter(v, yy + off + rng.uniform(-0.1, 0.1, len(v)), s=11, color=c, alpha=0.85, lw=0, zorder=3,
                       label=lab if x == order[0] else None)
    ax.set_yticks(ys)
    ax.set_yticklabels(order, fontsize=8.5)
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, 60 * CHANGEOVER_MAX_H + 40)
    ax.set_xticks(range(0, 60 * CHANGEOVER_MAX_H + 1, 30))
    ax.set_xlabel("Minutes from the end of a Final Warm load to the next test session at the site")
    ax.set_title(f"Gap after a Final Warm load, by site (since {SINCE_COST:%b %Y})", loc="left", fontsize=11)
    ax.legend(fontsize=8, loc="upper left", bbox_to_anchor=(0, -0.07), frameon=False, ncol=2)
    fig.text(0.01, -0.03, f"Next session at the site (IW, PPW, FW or FC) within {CHANGEOVER_MAX_H} h; longer gaps are "
             "breaks, not changeovers. Box (where ≥ 10): quartiles, line: median (value right); dots: single gaps.\n"
             "Upper limits: a gap also contains any idle time of the stand.", fontsize=8, color="#555", va="top")
    return save(fig, "01_fw_changeover_by_site.png")


TEST_INFO = [
    ("IV (sweep)", "IV measure", "Ramps the sensor bias from 0 to 200 V and records the leakage current. Checks for sensor "
     "damage from handling, parylene or thermal cycling."),
    ("ADC calibration", "ADC calibration", "Calibrates each chip's internal ADC (slope, offset, linearity) against known "
     "voltages, so that the later readback values are in physical units."),
    ("Analog readback", "Analog readback", "Reads all internal voltages, currents and temperature sensors through the "
     "chip's monitoring multiplexer. Checks the trims (VDDA, VDDD, reference current) and that the temperature sensors "
     "agree."),
    ("SLDO", "SLDO", "Scans the module input current and measures the chips' input voltages, regulated supplies and "
     "shunt currents. Checks that the serial-powering regulators behave (linearity, offsets, overhead)."),
    ("VCAL calibration", "VCAL calibration", "Calibrates the charge-injection DAC (high and medium range) against "
     "voltage, which converts injected charge into electrons for the scans."),
    ("Injection capacitance", "Injection capacitance", "Measures each chip's injection capacitor, the other half of the "
     "charge calibration."),
    ("LP mode", "LP mode", "Puts the chips in the low-power configuration, checks currents and voltages, and checks that "
     "the digital readout still works."),
    ("Data transmission", "Data transmission", "Measures the eye diagram (eye width) of each data link, and checks data "
     "merging in 4-to-1 and 2-to-1 modes."),
    ("Minimum health", "Minimum health test", "Quick digital, analog, threshold and ToT scans. Finds dead or bad pixels, "
     "disabled columns, and an untuned threshold or noise."),
    ("Tuning", "Tuning", "Tunes the global threshold and the per-pixel trims (TDAC) to the target threshold and ToT. "
     "Records the tuned threshold mean, spread and noise."),
    ("Pixel failure analysis", "Pixel failure analysis", "Full scan sequence including crosstalk and zero-bias or source "
     "scans. Finds disconnected and merged bumps and noisy or failing pixels; gives the bad-pixel counts behind the "
     "grade."),
]


def _test_table(t, N):
    """Section 1 table: every row = median, 90th percentile and sample size, in minutes: FW tests in running order, the
    totals, then the stand time."""
    rows = []
    for key, name, _ in TEST_INFO:
        if key in t.index:
            r = t.loc[key]
            rows.append((name, r["Median (min)"], r["P90 (min)"], int(r["n"])))
        else:
            rows.append((f"{name} (not uploaded)", np.nan, np.nan, 0))
    rows += [("Total, full FW", N["cost_full"], N["cost_full_p90"], N["cost_full_n"]),
             ("Total, reduced FW (IV, tuning, PFA)", N["cost_reduced"], N["cost_reduced_p90"], N["cost_reduced_n"]),
             ("Stand session per module (first test → last test)", *N["sess_all"][:3]),
             ("Pauses between tests within the session", *N["pause_all"], N["sess_all"][2]),
             ("Stand time per module in a shared load", *N["stand_all"]),
             ("Cool-down: gap to Final Cold of the same modules", *N["co_kind"]["cool"]),
             ("Changeover: gap to the next module", *N["co_kind"]["swap"])]
    d = pd.DataFrame(rows, columns=["Step", "Median (min)", "90th percentile (min)", "N"])
    d.round(1).to_csv(OUTPUT / "01_fw_tests_table.csv", index=False)
    f = lambda v: "–" if v != v else f"{v:.1f}"
    lines = ["| Step | Median (min) | 90th percentile (min) | N |", "|---|---:|---:|---:|"]
    lines += [f"| {a} | {f(b)} | {f(c)} | {n:,} |" for a, b, c, n in rows]
    return ("\n".join(lines) + f"\n\nN = FW records (tests, totals), modules (session, pauses), loads, or gaps. "
            f"IV: median sweep per site {N['iv_fast']:.0f}–{N['iv_slow']:.0f} min. Totals are medians of the per-module "
            "totals, not sums of the medians; reduced FW = HR, OX (also minimum health) and LIV. Stand time: "
            f"{N['sess_all'][3]} sites with usable clocks, a record's tests split into runs at gaps > {SESSION_MAX_H} h (main run kept), gaps ≤ {CHANGEOVER_MAX_H} h; "
            "gaps are upper limits (they include idle stand time); per site in the figures below. 90th percentile: "
            "1 in 10 records takes longer (mostly the slow sites).")


# ── 2. adoption of a reduced FW ───────────────────────────────────────────────
def sec_adoption(q):
    d = q[q[es(FW, "date")].notna()].copy()
    d["date"] = F._ts(d[es(FW, "date")])
    d = d[d["date"] >= pd.Timestamp("2025-07-01", tz="UTC")]
    d["site"] = d[es(FW, "institution_code")]
    d["reduced"] = pd.to_numeric(d[es(FW, "MODULE_SLDO")], errors="coerce") == -1
    d["month"] = d["date"].dt.tz_localize(None).dt.to_period("M")
    sel("2 Adoption", "S0 with a FW E_SUMMARY since 2025-07 (reduced = SLDO link -1, i.e. skipped)", len(d))
    red_sites = d[d.reduced].site.value_counts()
    red_sites = red_sites[red_sites >= MIN_SITE].index.tolist()
    rows = []
    for site in red_sites:
        g = d[d.site == site]
        m = g.groupby("month").reduced.mean()
        first = m[m >= 0.5].index.min()
        r = g[g.reduced]
        runs = []
        for t in F.FW_TESTS:
            col = ivc(FW, "MEASUREMENT_DURATION") if t == "IV_MEASURE" else es(FW, f"{t}_MEASUREMENT_DURATION_1")
            if col in r and pd.to_numeric(r[col], errors="coerce").notna().mean() >= 0.5:
                runs.append("IV" if t == "IV_MEASURE" else F.FAMILY.get(t, t).lower())
        rows.append((site, str(first), int(len(r)), int((r.date >= pd.Timestamp("2026-06-01", tz="UTC")).sum()),
                     " + ".join(runs)))
    t = pd.DataFrame(rows, columns=["Site", "First month ≥ 50% reduced", "Reduced FW records",
                                    "of which since Jun 2026", "Tests run (≥ 50% of reduced records)"]).set_index("Site")
    t.to_csv(OUTPUT / "02_reduced_fw_sites.csv")
    NUM.update(reduced_total=int(d.reduced.sum()), reduced_sites=", ".join(red_sites))
    fig, ax = plt.subplots(figsize=(9, 4.4))
    months = pd.period_range(d.month.min(), d.month.max(), freq="M")
    colors = ["#c0392b", "#2e86c1", "#8e44ad", "#16a085", "#d68910"]
    for site, c in zip(red_sites, colors):
        m = d[d.site == site].groupby("month").reduced.agg(["mean", "size"]).reindex(months)
        ax.plot(np.arange(len(months)), 100 * m["mean"].where(m["size"] >= 3), marker="o", color=c, lw=2,
                label=f"{site} ({int((d.site == site).sum())} FW records)")
    o = d[~d.site.isin(red_sites)].groupby("month").reduced.mean().reindex(months)
    ax.plot(np.arange(len(months)), 100 * o, color=C_GREY, lw=2, ls="--", label="all other sites")
    ax.set_xticks(np.arange(len(months))[::2])
    ax.set_xticklabels([m.strftime("%b %y") for m in months][::2], fontsize=9)
    ax.set_ylim(-3, 103)
    ax.set_ylabel("% of Final Warm records without SLDO")
    ax.set_title("Sites already running a reduced Final Warm (months with ≥ 3 records)", loc="left")
    ax.legend(fontsize=9, loc="center left")
    return {"table": t, "fig": save(fig, "02_reduced_fw_adoption.png")}


# ── 3. FW vs FC electrical ────────────────────────────────────────────────────
def sec_fwfc(q):
    d = q[q[es(FW, "date")].notna() & q[es(FC, "date")].notna()].copy()
    d["same"] = F.same_versions(d, FW, FC)
    sel("3 FW vs FC", "S0 with FW and FC E_SUMMARY", len(d))
    sel("3 FW vs FC", "  + same versions at FW and FC (PFA + tuning YARR, E_SUMMARY + PFA analysis)", d.same.sum())
    d["fw"] = d[F.BLOB].apply(lambda b: F.stage_cuts(b, FW))
    d["fc"] = d[F.BLOB].apply(lambda b: F.stage_cuts(b, FC))
    d["fwp"], d["fcp"] = d.fw.apply(len) == 0, d.fc.apply(len) == 0
    d["fw_fam"] = d.fw.apply(lambda c: {F.family(k) for k in c})
    d["fc_fam"] = d.fc.apply(lambda c: {F.family(k) for k in c})

    def tab(x):
        t = pd.crosstab(x.fwp.map({True: "Pass FW", False: "Fail FW"}), x.fcp.map({True: "Pass FC", False: "Fail FC"}))
        t = t.reindex(index=["Pass FW", "Fail FW"], columns=["Pass FC", "Fail FC"]).fillna(0).astype(int)
        t.index.name, t.columns.name = "", None
        return t
    s = d[d.same]
    t_same, t_all, t_diff = tab(s), tab(d), tab(d[~d.same])
    both = s[~s.fwp & ~s.fcp]
    share = (both.fw_fam.combine(both.fc_fam, lambda a, b: bool(a & b))).mean()
    subset = (both.fw_fam.combine(both.fc_fam, lambda a, b: a <= b)).mean()
    fam_rows = []
    for fam in sorted({f for x in s.fw_fam for f in x} | {f for x in s.fc_fam for f in x}):
        a, b = s.fw_fam.apply(lambda x: fam in x), s.fc_fam.apply(lambda x: fam in x)
        fam_rows.append((fam, int((a & ~b).sum()), int((a & b).sum()), int((~a & b).sum())))
    ft = pd.DataFrame(fam_rows, columns=["Family", "FW only", "Both", "FC only"]).set_index("Family")
    ft = ft.loc[ft.sum(axis=1).sort_values().index]
    # LP mode is graded at FW only (no FC stage), so its "FW only" count is structural: check it at IW instead
    lp = s[s.fw_fam.apply(lambda x: "LP mode" in x)]
    lp_cuts = {sn: {k: v for k, v in c.items() if F.family(k) == "LP mode"} for sn, c in lp.fw.items()}
    lp_raw = _read_params(lp.index, lp_cuts, [IW]) if len(lp) else None
    lp_iw = [_fails_with_fw_range(lp_raw, sn, c, IW) for sn, c in lp_cuts.items()] if len(lp) else []
    NUM.update(lp_n=len(lp), lp_only=int(lp.fc_fam.apply(len).eq(0).sum() if len(lp) else 0),
               lp_iw_fail=sum(1 for nf, _, _ in lp_iw if nf), lp_iw_eval=sum(1 for _, ne, _ in lp_iw if ne))
    ft.to_csv(OUTPUT / "03_fw_fc_families.csv")
    t_same.to_csv(OUTPUT / "03_fw_fc_crosstab_same_versions.csv")
    NUM.update(fwfc_n=len(s), fwfc_all=len(d), fw_fail=int((~s.fwp).sum()), fw_only=int((~s.fwp & s.fcp).sum()),
               fc_only=int((s.fwp & ~s.fcp).sum()), both_fail=len(both), both_pass=int((s.fwp & s.fcp).sum()),
               share_fam=share, subset_fam=subset,
               fw_only_all=int(t_all.loc["Fail FW", "Pass FC"]), fw_fail_all=int(t_all.loc["Fail FW"].sum()),
               fw_only_diff=int(t_diff.loc["Fail FW", "Pass FC"]), n_diff=int(t_diff.values.sum()))
    fig, ax = plt.subplots(figsize=(9, 0.42 * len(ft) + 1.6))
    left = np.zeros(len(ft))
    for col, c in [("FW only", C_FW), ("Both", C_BOTH), ("FC only", C_FC)]:
        ax.barh(ft.index, ft[col], left=left, color=c, height=0.65, label=col, edgecolor="white", lw=1)
        left += ft[col].values
    for i, v in enumerate(left):
        ax.text(v + 2, i, f"FW only {ft['FW only'].iloc[i]}", va="center", fontsize=8, color="#555")
    ax.set_xlim(0, left.max() * 1.18)
    ax.set_xlabel("Modules failing a cut of this test family")
    ax.set_title(f"Failing test families at Final Warm vs Final Cold\n(same-version modules, n = {len(s):,}; "
                 "loosest electrical grading, missing data ignored)", loc="left", fontsize=11)
    ax.legend(loc="lower right", fontsize=9)
    ax.grid(axis="y", visible=False)
    fig_incl = save(fig, "03_fw_fc_families.png")
    ex = _exclusive_families(s)
    ex.to_csv(OUTPUT / "03_fw_fc_families_exclusive.csv")
    return {"same": t_same, "all": t_all, "diff": t_diff, "fam": ft, "fig": fig_incl, "ex": ex,
            "fig_ex": _exclusive_fig(ex, len(s)), "frame": d}


# ── 3b. Final Cold as the pixel failure analysis reference ───────────────────
PFA_CATS = [("PIXEL_FAILURE_FAILING_PIXELS", "Failing pixels", True),
            ("PIXEL_FAILURE_ELECTRICALLY_FAILED", "Electrically failed", True),
            ("PIXEL_FAILURE_DISCONNECTED_PIXELS", "Disconnected", True),
            ("PIXEL_FAILURE_TUNING_BAD", "Tuning-bad (not graded)", False)]
PFA_AGREE = 100                    # pixels per chip: "agrees" if |FC − FW| <= this
CC_PIXELS = 3072                   # one core column = 8 columns × 384 rows (PIXEL_FAILURE_COLUMN_DISABLED is in pixels)


def _pfa_fw_only_cause(r) -> str:
    """Automatic label for a chip failing the pixel failure analysis at FW but not at FC."""
    if r.PIXEL_FAILURE_FAILING_PIXELS >= 150000:
        return "Whole chip failed at FW"
    if r.PIXEL_FAILURE_TUNING_BAD > 5000 and r.PIXEL_FAILURE_TUNING_BAD_fc < r.PIXEL_FAILURE_TUNING_BAD / 3:
        return "Bad FW tune (tuning-bad pixels)"
    if r.PIXEL_FAILURE_DISCONNECTED_PIXELS > PFA_CUT and r.PIXEL_FAILURE_DISCONNECTED_PIXELS_fc <= PFA_CUT:
        return "Disconnected over-count at FW"
    if r.cc > r.cc_fc:
        return "More core columns disabled at FW"
    if max(r[f] for f, _, g in PFA_CATS if g) <= 1.5 * PFA_CUT:
        return "Marginal (within 1.5× the cut)"
    return "Other"


def sec_pfa_ref(q, same):
    """Per chip, FW vs FC pixel failure analysis counts for modules with the same software at both stages
    (`same` = section 3's same_versions mask). Writes 03b_pfa_fw_vs_fc_{2d.png,summary.csv,crosstab.csv,
    fw_only_chips.csv}."""
    fields = [f for f, _, _ in PFA_CATS] + ["PIXEL_FAILURE_ANALYSIS_YARR_VERSION", "PIXEL_FAILURE_COLUMN_DISABLED"]
    sns = list(same[same].index)
    cols = ["MODULE.serialNumber"] + [es(st, x) for st in (FW, FC) for x in ("date", "institution_code")] + \
           [es(st, f"{f}_{c}") for st in (FW, FC) for f in fields for c in F.CHIPS]
    sch = set(pq.read_schema(F.RAW).names)
    raw = pq.read_table(F.RAW, columns=[c for c in cols if c in sch],
                        filters=[("MODULE.serialNumber", "in", sns)]).to_pandas()
    raw = raw.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    k = F.chip_frame(raw, FW, fields).join(F.chip_frame(raw, FC, fields), rsuffix="_fc", how="inner")
    ok = np.ones(len(k), bool)
    for f, _, _ in PFA_CATS:
        ok &= (k[f] >= 0) & (k[f + "_fc"] >= 0)                # -1 / NaN = no result
    k = k[ok]
    sel("3 FW vs FC", "  + chips with a pixel failure analysis result at FW and FC (same-version modules)", len(k))
    days = (k.date_fc - k.date).dt.days.median()
    graded = [f for f, _, g in PFA_CATS if g]
    k["cc"] = (k.PIXEL_FAILURE_COLUMN_DISABLED.fillna(0) / CC_PIXELS).round().astype(int)       # disabled core columns
    k["cc_fc"] = (k.PIXEL_FAILURE_COLUMN_DISABLED_fc.fillna(0) / CC_PIXELS).round().astype(int)
    same_cc = k.cc == k.cc_fc
    fw_fail = (k[graded] > PFA_CUT).any(axis=1)
    fc_fail = (k[[f + "_fc" for f in graded]] > PFA_CUT).any(axis=1)

    rows = []
    cats = PFA_CATS + [("_samecc", "Failing pixels, chips with the same disabled core columns", False),
                       ("_verdict", "Pixel failure analysis verdict (3 graded counts)", True)]
    for f, lab, g in cats:
        if f == "_samecc":
            kk, f = k[same_cc], "PIXEL_FAILURE_FAILING_PIXELS"
            d = kk[f + "_fc"] - kk[f]
            rows.append({"Count": lab, "Chips": len(kk), "FW median": kk[f].median(), "FC median": kk[f + "_fc"].median(),
                         "Δ FC − FW median": d.median(), "Δ p10": d.quantile(.1), "Δ p90": d.quantile(.9),
                         f"Agree within ±{PFA_AGREE} (%)": 100 * (d.abs() <= PFA_AGREE).mean(),
                         "FC higher (%)": 100 * (d > PFA_AGREE).mean(), "FC lower (%)": 100 * (d < -PFA_AGREE).mean()})
            continue
        if f == "_verdict":
            a, b, d = fw_fail, fc_fail, None
        else:
            d = k[f + "_fc"] - k[f]
            a, b = k[f] > PFA_CUT, k[f + "_fc"] > PFA_CUT
        r = {"Count": lab, "Chips": len(k)}
        if d is not None:
            r.update({"FW median": k[f].median(), "FC median": k[f + "_fc"].median(),
                      "Δ FC − FW median": d.median(), "Δ p10": d.quantile(.1), "Δ p90": d.quantile(.9),
                      f"Agree within ±{PFA_AGREE} (%)": 100 * (d.abs() <= PFA_AGREE).mean(),
                      "FC higher (%)": 100 * (d > PFA_AGREE).mean(), "FC lower (%)": 100 * (d < -PFA_AGREE).mean()})
        if g:
            r.update({"Fail both": int((a & b).sum()), "Fail FW only": int((a & ~b).sum()),
                      "Fail FC only": int((~a & b).sum()),
                      "FC catches FW failures (%)": 100 * (a & b).sum() / a.sum() if a.sum() else np.nan})
        rows.append(r)
    summ = pd.DataFrame(rows).set_index("Count")
    summ.round(1).to_csv(OUTPUT / "03b_pfa_fw_vs_fc_summary.csv")

    ct = pd.crosstab(fw_fail.map({False: "Pass FW", True: "Fail FW"}), fc_fail.map({False: "Pass FC", True: "Fail FC"}))
    ct = ct.reindex(index=["Pass FW", "Fail FW"], columns=["Pass FC", "Fail FC"]).fillna(0).astype(int)
    ct.index.name, ct.columns.name = "Chips", None
    ct.to_csv(OUTPUT / "03b_pfa_fw_vs_fc_crosstab.csv")

    # chips failing at FW only: which count, by how much, and is the module rejected anyway?
    fo = k[fw_fail & ~fc_fail].copy()
    mod_fc_fail = (k[[f + "_fc" for f in graded]] > PFA_CUT).any(axis=1).groupby(level=0).any()
    lst = pd.DataFrame({
        "Serial": fo.index.get_level_values(0), "Chip": fo.index.get_level_values(1),
        "FW site": fo.inst.values, "FC site": fo.inst_fc.values,
        **{f"{lab.split(' (')[0]} FW → FC": [f"{int(x)} → {int(y)}" for x, y in zip(fo[f], fo[f + '_fc'])]
           for f, lab, _ in PFA_CATS},
        "Disabled core columns FW → FC": [f"{a} → {b}" for a, b in zip(fo.cc, fo.cc_fc)],
        "Days FW → FC": (fo.date_fc - fo.date).dt.days.values,
        "Likely cause": [_pfa_fw_only_cause(r) for _, r in fo.iterrows()],
        "Other chip fails PFA at FC": [bool(mod_fc_fail.get(s, False)) for s in fo.index.get_level_values(0)],
        "Now": q["stage_now"].reindex(fo.index.get_level_values(0)).astype(str).str.replace("MODULE/", "").values})
    lst.to_csv(OUTPUT / "03b_pfa_fw_only_chips.csv", index=False)

    fig, axs = plt.subplots(2, 2, figsize=(11, 10))
    lim = (0.8, 2e5)
    for ax, (f, lab, g) in zip(axs.flat, PFA_CATS):
        x, y = k[f] + 1, k[f + "_fc"] + 1
        hb = ax.hexbin(x, y, xscale="log", yscale="log", gridsize=40, bins="log", cmap="Blues", mincnt=1,
                       extent=(np.log10(lim[0]), np.log10(lim[1]), np.log10(lim[0]), np.log10(lim[1])))
        ax.plot(lim, lim, color="#333", lw=0.8, ls="--")
        if g:
            ax.axvline(PFA_CUT, color=C_FW, lw=1.2)
            ax.axhline(PFA_CUT, color=C_FC, lw=1.2)
            a, b = k[f] > PFA_CUT, k[f + "_fc"] > PFA_CUT
            ax.text(0.97, 0.03, f"fail FW only: {int((a & ~b).sum())}\nfail FC only: {int((~a & b).sum())}\n"
                    f"fail both: {int((a & b).sum())}", transform=ax.transAxes, ha="right", va="bottom",
                    fontsize=8.5, bbox=dict(fc="white", ec="#999", lw=0.5, alpha=0.9))
        d = k[f + "_fc"] - k[f]
        ax.text(0.03, 0.97, f"FC − FW: median {d.median():+.0f}, 10–90% {d.quantile(.1):+.0f} to "
                f"{d.quantile(.9):+.0f}\n{100 * (d.abs() <= PFA_AGREE).mean():.0f}% of chips within ±{PFA_AGREE} pixels",
                transform=ax.transAxes, va="top", fontsize=8.5, bbox=dict(fc="white", ec="none", alpha=0.8))
        ax.set_xlim(*lim)
        ax.set_ylim(*lim)
        ax.set_aspect("equal")
        ax.set_xlabel(f"Final Warm: {lab.split(' (')[0].lower()} per chip (+1)")
        ax.set_ylabel(f"Final Cold: {lab.split(' (')[0].lower()} per chip (+1)")
        ax.set_title(lab, loc="left", fontsize=11)
        fig.colorbar(hb, ax=ax, label="Chips", shrink=0.8)
    fig.suptitle(f"Pixel failure analysis, Final Warm vs Final Cold per chip ({len(k):,} chips, "
                 f"{k.index.get_level_values(0).nunique():,} same-version modules, median {days:.0f} days apart)\n"
                 f"dashed: FC = FW; lines: grading cut {PFA_CUT} at FW (orange) and FC (blue)",
                 x=0.01, ha="left", fontsize=11)
    fig.tight_layout()
    NUM.update(pfa_ref_chips=len(k), pfa_ref_mods=k.index.get_level_values(0).nunique(), pfa_ref_days=days,
               pfa_ref_ct=ct, pfa_ref_dfail=(k.PIXEL_FAILURE_FAILING_PIXELS_fc - k.PIXEL_FAILURE_FAILING_PIXELS).median(),
               pfa_ref_cc_more=int((k.cc_fc > k.cc).sum()), pfa_ref_cc_less=int((k.cc_fc < k.cc).sum()),
               pfa_ref_fwonly_cc=int((fo.cc > fo.cc_fc).sum()),
               pfa_ref_fwonly_mods=lst.Serial.nunique(), pfa_ref_causes=lst["Likely cause"].value_counts(),
               pfa_ref_fwonly_rejected=int(lst.drop_duplicates("Serial").apply(
                   lambda r: r["Other chip fails PFA at FC"] or r["Now"] in ("UNHAPPY", "GRAVEYARD"), axis=1).sum())
               if len(lst) else 0)
    return {"fig": save(fig, "03b_pfa_fw_vs_fc_2d.png"), "summary": summ, "crosstab": ct, "fw_only": lst}


# grading priority (itkprod.grading.FAILURE_PRIORITY) in this study's family names
PRIORITY = ["IV", "Analog readback", "SLDO", "Data transmission", "ADC calibration", "VCAL calibration",
            "Injection capacitance", "LP mode", "Minimum health", "Tuning", "Pixel failure analysis",
            "Disabled core columns", "Module bad pixels"]


def _exclusive_families(s):
    """Each failing module once, under the highest-priority family failing at FW or FC, split by whether that
    family fails at FW only, both, or FC only."""
    rank = {f: i for i, f in enumerate(PRIORITY)}
    rows = []
    for a, b in zip(s.fw_fam, s.fc_fam):
        u = a | b
        if not u:
            continue
        f = min(u, key=lambda x: rank.get(x, len(rank)))
        rows.append((f, "Both" if f in a and f in b else "FW only" if f in a else "FC only"))
    r = pd.DataFrame(rows, columns=["Family", "at"])
    t = pd.crosstab(r["Family"], r["at"]).reindex(columns=["FW only", "Both", "FC only"]).fillna(0).astype(int)
    order = [f for f in PRIORITY if f in t.index] + [f for f in t.index if f not in PRIORITY]
    return t.loc[order]


def _exclusive_fig(ex, n):
    ft = ex.iloc[::-1]
    fig, ax = plt.subplots(figsize=(9, 0.42 * len(ft) + 1.6))
    left = np.zeros(len(ft))
    for col, c in [("FW only", C_FW), ("Both", C_BOTH), ("FC only", C_FC)]:
        ax.barh(ft.index, ft[col], left=left, color=c, height=0.65, label=col, edgecolor="white", lw=1)
        left += ft[col].values
    for i, v in enumerate(left):
        ax.text(v + 2, i, f"{int(v)} (FW only {ft['FW only'].iloc[i]})", va="center", fontsize=8, color="#555")
    ax.set_xlim(0, left.max() * 1.25)
    ax.set_xlabel("Failing modules, each counted once under its highest-priority failing family")
    ax.set_title(f"Exclusive failures at Final Warm vs Final Cold, families in grading priority (top first)\n"
                 f"(same-version modules, n = {n:,}; {int(ex.values.sum())} fail FW or FC; loosest electrical grading, "
                 "missing data ignored)", loc="left", fontsize=11)
    ax.legend(loc="lower right", fontsize=9)
    ax.grid(axis="y", visible=False)
    return save(fig, "03_fw_fc_families_exclusive.png")


# ── 4. the FW-only failures, checked against IW ───────────────────────────────
def _param_cols(cut: str, stage: str, entry: dict) -> list[str]:
    par = cut.rpartition(".")[2]
    cands = [par, par.replace("_INDEPENDENT", "")]
    if "values" in entry:                                       # chip-level cut
        chips = entry.get("failed_chips") or [1, 2, 3, 4]
        return [es(stage, f"{p}_{c}") for p in cands[:1] for c in chips] + \
               [es(stage, f"{p}_{c}") for p in cands[1:] for c in chips]
    return [es(stage, p) for p in cands] + [es(stage, "GRADING." + p) for p in cands]


def _fails_with_fw_range(raw: pd.DataFrame, sn: str, cuts: dict, stage: str):
    """Apply the FW cut ranges to `stage` values. Returns (n failing, n evaluable, detail of first failure)."""
    nf = ne = 0
    det = ""
    for cut, e in cuts.items():
        if cut.startswith("IV_MEASURE"):
            c = pd.to_numeric(raw.at[sn, ivc(stage, "passed_QC2p10p5")], errors="coerce") \
                if ivc(stage, "passed_QC2p10p5") in raw else np.nan
            if c in (1, 15):
                ne += 1
                if c == 15:
                    nf += 1
                    det = det or "IV fail"
            continue
        rg = e.get("range")
        cols = [c for c in _param_cols(cut, stage, e) if c in raw]
        if not rg or not cols:
            continue
        v = pd.to_numeric(pd.Series([raw.at[sn, c] for c in cols]), errors="coerce").dropna()
        if v.empty:
            continue
        ne += 1
        bad = v[(v < rg[0]) | (v > rg[1])]
        if len(bad):
            nf += 1
            det = det or f"{cut.rpartition('.')[2]} {bad.iloc[0]:.4g} vs [{rg[0]:g}, {rg[1]:g}]"
    return nf, ne, det


def _read_params(sns, cuts_by_sn, stages):
    need = {"MODULE.serialNumber"}
    for sn, cuts in cuts_by_sn.items():
        for cut, e in cuts.items():
            for st in stages:
                if cut.startswith("IV_MEASURE"):
                    need.add(ivc(st, "passed_QC2p10p5"))
                else:
                    need.update(_param_cols(cut, st, {**e, "failed_chips": [1, 2, 3, 4]} if "values" in e else e))
    sch = set(pq.read_schema(F.RAW).names)
    raw = pq.read_table(F.RAW, columns=[c for c in need if c in sch],
                        filters=[("MODULE.serialNumber", "in", list(sns))]).to_pandas()
    return raw.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")


def sec_fw_only(r3):
    d = r3["frame"]
    o = d[d.same & ~d.fwp & d.fcp].copy()
    sel("4 FW-only failures", "Section 3 same-version modules failing FW and passing FC", len(o))
    raw = _read_params(o.index, o.fw.to_dict(), [IW, FW, FC])
    rows = []
    for sn, r in o.iterrows():
        nf_iw, ne_iw, det_iw = _fails_with_fw_range(raw, sn, r.fw, IW)
        nf_fc, ne_fc, _ = _fails_with_fw_range(raw, sn, r.fw, FC)
        fams = sorted(r.fw_fam)
        if F.missing_at(r[F.BLOB], FC):
            cls = "Chip data missing at Final Cold (graded as missing data)"
        elif nf_iw:
            cls = "Already failing at Initial Warm"
        elif fams == ["IV"]:
            cls = "New warm IV failure"
        elif ne_iw == 0:
            cls = "New at Final Warm, no Initial Warm data"
        else:
            cls = "New at Final Warm, normal at Initial Warm and Final Cold"
        _, _, det_fw = _fails_with_fw_range(raw, sn, r.fw, FW)
        rows.append({"Serial": sn, "FW site": r[es(FW, "institution_code")],
                     "Batch": short_batch_label(r.batch) if isinstance(r.batch, str) else "",
                     "Now": str(r.stage_now).replace("MODULE/", ""), "Families failed at FW": ", ".join(fams),
                     "FW cuts": len(r.fw), "First FW failure": det_fw,
                     "IW (FW cuts)": f"{nf_iw}/{ne_iw} fail" if ne_iw else "no data", "Class": cls})
    t = pd.DataFrame(rows).sort_values(["Class", "FW site"])
    t.to_csv(OUTPUT / "04_fw_only_failures.csv", index=False)
    c = t.Class.value_counts()
    NUM.update(fw_only_classes=c.to_dict())
    return {"table": t, "classes": c}


# ── 5. FW as the gate (no FC) ─────────────────────────────────────────────────
def sec_gate(q, denom):
    d = q[denom & (q[es(FW, "date")].notna() | F.iv_code(q, FW).notna())].copy()
    no_fc = d[es(FC, "date")].isna() & ~F.iv_code(d, FC).notna()
    sel("5 FW as gate", "S0 in the yield denominator with a FW E_SUMMARY or a real FW IV (a failed IV can stop FW "
        "before the electrical tests)", len(d))
    d["fw"] = d[F.BLOB].apply(lambda b: F.stage_cuts(b, FW))
    g = d[no_fc & (d.fw.apply(len) > 0)].copy()
    sel("5 FW as gate", "  + no FC record (E_SUMMARY or real IV) and failing FW", len(g))
    raw = _read_params(g.index, g.fw.to_dict(), [IW, PPW])
    def earlier(sn, cuts):
        res = [_fails_with_fw_range(raw, sn, cuts, st) for st in (IW, PPW)]
        if any(nf for nf, _, _ in res):
            return "yes"
        return "no data" if all(ne == 0 for _, ne, _ in res) else "no"
    g["earlier"] = [earlier(sn, c) for sn, c in g.fw.items()]
    g["fams"] = g.fw.apply(lambda c: ", ".join(sorted({F.family(k) for k in c})))
    g["outcome"] = np.where(g.stage_now.isin(REMOVED), "Removed (Unhappy / Graveyard)",
                            np.where(g[STUCK_COL], "Stuck", "Completed / loaded without FC"))
    t = pd.crosstab(g.outcome, g.earlier.rename("Failure already seen at IW / PPW (FW cuts)"), margins=True,
                    margins_name="Total")
    first = g[(g.outcome.str.startswith("Removed")) & (g.earlier != "yes")]
    iv_only = (first.fams == "IV").sum()
    cmp = g[g.outcome.str.startswith("Completed")]
    NUM.update(gate_n=len(g), gate_first=len(first), gate_first_iv=int(iv_only), gate_first_el=len(first) - int(iv_only),
               gate_tested=len(d), gate_complete=len(cmp),
               gate_complete_sites=cmp[es(FW, "institution_code")].value_counts().to_dict())
    out = g[["outcome", "earlier", "fams", es(FW, "institution_code"), "stage_now", "batch"]].rename(
        columns={es(FW, "institution_code"): "FW site"})
    out["batch"] = out.batch.map(lambda b: short_batch_label(b) if isinstance(b, str) else "")
    out.to_csv(OUTPUT / "05_fw_fail_no_fc.csv")
    ft = first[["fams", es(FW, "institution_code"), "stage_now", "batch"]].reset_index()
    ft.columns = ["Serial", "Families failed at FW", "FW site", "Now", "Batch"]
    ft["Now"] = ft.Now.str.replace("MODULE/", "")
    ft["Batch"] = ft.Batch.map(lambda b: short_batch_label(b) if isinstance(b, str) else "")
    return {"table": t, "first": first, "complete": cmp, "first_table": ft.sort_values(["Families failed at FW", "FW site"])}


# ── 6. tune holds from IW to FW ───────────────────────────────────────────────
TUNE_WIN, TUNE_SIG = (1350, 1650), 100     # grading cuts on the tuned threshold mean / spread (el_green_criteria)
MH_CUTS = {"MIN_HEALTH_BAD_ANALOG_INTEGRATED": ("Bad analog pixels", 7680),
           "MIN_HEALTH_THRESHOLD_FAILED_FITS_INDEPENDENT": ("Failed threshold fits", 7680),
           "MIN_HEALTH_HIGH_ENC_INDEPENDENT": ("High-ENC pixels", 1536)}
PFA_CUT = 7680
MHT_DEFAULT_SPLIT = 2000                   # default-trim minimum health: ~2250 e (no tune) vs ~1700 e (Bologna / OX / Udine)
MHT_MODES = ["On an earlier tune", "Default trims, threshold ~1700 e", "Default config (no tune)"]


def sec_tune(q):
    iw, fw, pp = F.chip_frame(q, IW), F.chip_frame(q, FW), F.chip_frame(q, PPW)
    mh = _read_mh_counts(q.index)
    iw = iw.join(F.chip_frame(mh, IW, list(MH_CUTS))[list(MH_CUTS)])
    fw = fw.join(F.chip_frame(mh, FW, list(MH_CUTS))[list(MH_CUTS)])
    pp_tuned = set(pp.index[pp.TUNING_TUNED_THRESHOLD_MEAN.notna()].get_level_values(0))
    modes, untuned = _fw_mht_modes(fw, iw)
    j = fw.join(iw, rsuffix="_iw", how="inner")
    base = j[j.MIN_HEALTH_THRESHOLD_MEAN.notna() & j.TUNING_TUNED_THRESHOLD_MEAN_iw.notna()]
    sel("6 Tune holds", "S0 chips with a FW minimum health and an IW tuning", len(base))
    j = _tune_cuts(base[base.inst == base.inst_iw], pp_tuned, "same site at IW and FW")
    days = (j.date - j.date_iw).dt.days
    k = j[j.TUNING_TUNED_THRESHOLD_MEAN.notna()]
    res = {
        "old_thr": dstats(j.MIN_HEALTH_THRESHOLD_MEAN - j.TUNING_TUNED_THRESHOLD_MEAN_iw),
        "old_sig": dstats(j.MIN_HEALTH_THRESHOLD_SIGMA - j.TUNING_TUNED_THRESHOLD_SIGMA_iw),
        "old_noise": dstats(j.MIN_HEALTH_NOISE_MEAN - j.TUNING_TUNED_NOISE_MEAN_iw),
        "new_thr": dstats(k.TUNING_TUNED_THRESHOLD_MEAN - k.TUNING_TUNED_THRESHOLD_MEAN_iw),
        "new_sig": dstats(k.TUNING_TUNED_THRESHOLD_SIGMA - k.TUNING_TUNED_THRESHOLD_SIGMA_iw),
    }
    NUM.update(tune_chips=len(j), tune_modules=j.index.get_level_values(0).nunique(), tune_days=days.median(),
               tune_sig_iw=j.TUNING_TUNED_THRESHOLD_SIGMA_iw.median(), tune_sig_fw=j.MIN_HEALTH_THRESHOLD_SIGMA.median(),
               tune_sites=j.inst.value_counts().head(6).to_dict(), **{f"tune_{a}": b for a, b in res.items()})
    pd.DataFrame({k_: {"median": v["median"], "10%": v["p10"], "90%": v["p90"], "chips": v["n"]} for k_, v in {
        "Threshold: IW tune at FW − IW tuned (e)": res["old_thr"],
        "Threshold spread: IW tune at FW − IW tuned (e)": res["old_sig"],
        "Noise: IW tune at FW − IW tuned (e)": res["old_noise"],
        "Threshold: FW retuned − IW tuned (e)": res["new_thr"],
        "Threshold spread: FW retuned − IW tuned (e)": res["new_sig"]}.items()}).T.round(1).to_csv(
        OUTPUT / "06_tune_holds.csv")
    impact = _tune_impact(q, j, k)
    g = _tune_groups(base, pp_tuned)
    _tune_group_table(g)                                     # full site × YARR breakdown, CSV only
    rob = _tune_robust(g, j, k, fw, pp)
    rob_all = _tune_robust_all(g, j, k, fw, pp, untuned)
    figs = {"2d": _tune_2d_fig(j, untuned), "same_cfg": _same_config_fig(untuned), "modes": _fw_mht_mode_fig(modes), "spread": _tune_evidence_fig(q, iw, fw)[0],
            "holds": _tune_holds_abs_fig(j, days), "robust": _tune_robust_fig(rob),
            "robust_all": _tune_robust_all_fig(rob_all)}
    _tune_holds_fig(j, k, days)                              # Δ histograms, kept as a file (06_tune_holds.png)
    return {"figs": figs, "impact": impact, "robust": rob, "robust_all": rob_all, "modes": modes}


def _read_mh_counts(sns):
    """Per-chip minimum health pixel counts (the three graded ones) at IW and FW, from the raw export."""
    cols = ["MODULE.serialNumber"] + [es(st, f"{f}_{c}") for st in (IW, FW) for f in MH_CUTS for c in F.CHIPS]
    sch = set(pq.read_schema(F.RAW).names)
    raw = pq.read_table(F.RAW, columns=[c for c in cols if c in sch],
                        filters=[("MODULE.serialNumber", "in", list(sns))]).to_pandas()
    return raw.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")


ROB_METRICS = [("THRESHOLD_MEAN", "Δ threshold mean (e)"), ("THRESHOLD_SIGMA", "Δ threshold spread (e)"),
               ("NOISE_MEAN", "Δ noise (e)")]


def _tune_robust_all(g, j, k, fw, pp, u):
    """Long table: per case and minimum health quantity, median and 10–90%. Threshold / spread / noise as Δ vs the
    earlier tune (or vs IW minimum health for the no-tune row); pixel counts as the FW value (the tune has none)."""
    p = fw.join(pp[["TUNING_TUNED_THRESHOLD_MEAN", "TUNING_TUNED_THRESHOLD_SIGMA", "TUNING_TUNED_NOISE_MEAN",
                    "TUNING_YARR_VERSION"]].add_suffix("_pp"), how="inner")
    p = p[p.TUNING_TUNED_THRESHOLD_MEAN_pp.notna() & (p.MIN_HEALTH_THRESHOLD_SIGMA > 0)
          & (p.MIN_HEALTH_THRESHOLD_SIGMA < MHT_TRIM_SIGMA) & p.MIN_HEALTH_TEST_YARR_VERSION.notna()
          & p.TUNING_YARR_VERSION_pp.notna() & (p.TUNING_YARR_VERSION_pp.astype(str) != "v1.5.2")]
    nr = g[~g.same_site & (g.yarr == TUNE_GROUPS[4])]
    route = (nr.inst_iw + " → " + nr.inst).value_counts().index[0] if len(nr) else ""
    late = nr.date >= pd.Timestamp("2026-10-01", tz=nr.date.dt.tz)
    b1 = u[(u.MIN_HEALTH_THRESHOLD_MEAN - u.MIN_HEALTH_THRESHOLD_MEAN_iw).abs() <= 150]
    cases = [("Reference", "A fresh FW retune vs the IW tune", k, "retune"),
             ("Reference", "No tune at IW or FW (default config, band 1)", b1, "mht_iw"),
             ("Holds", "Same site, same YARR (main sample)", j, "_iw"),
             ("Holds", "Same site, any YARR v1.5.3+", g[g.same_site & g.yarr_ok], "_iw"),
             ("Holds", "Different site, YARR v1.5.3+", g[~g.same_site & g.yarr_ok], "_iw"),
             ("Holds", "After a Post-Parylene tuning (vs that tune)", p, "_pp"),
             ("Exception", "IW tune from YARR v1.5.2, read with a later YARR", g[g.yarr == TUNE_GROUPS[3]], "_iw"),
             ("Exception", f"{route}, before Oct 2026 (YARR not recorded)", nr[~late], "_iw"),
             ("Holds", f"{route}, since Oct 2026 (YARR not recorded)", nr[late], "_iw")]
    rows = []
    for kind, lab, d, base in cases:
        if not len(d):
            continue
        for x, mlab in ROB_METRICS:
            if base == "retune":
                v = d[f"TUNING_TUNED_{x}"] - d[f"TUNING_TUNED_{x}_iw"]
            elif base == "mht_iw":
                v = d[f"MIN_HEALTH_{x}"] - d[f"MIN_HEALTH_{x}_iw"]
            else:
                v = d[f"MIN_HEALTH_{x}"] - d[f"TUNING_TUNED_{x}{base}"]
            rows.append({"Kind": kind, "Case": lab, "Quantity": mlab, **dstats(v)})
        for f, (flab, cut) in MH_CUTS.items():
            if base == "retune":                                    # a tuning has no pixel counts
                continue
            v = d[f]
            v = v[v >= 0]
            rows.append({"Kind": kind, "Case": lab, "Quantity": f"{flab} at FW", **dstats(v),
                         "pass": (v <= cut).mean() if len(v) else np.nan})
    t = pd.DataFrame(rows)
    t.round(2).to_csv(OUTPUT / "06_tune_robustness_all.csv", index=False)
    summ = []
    for kind, lab, d, base in cases:
        if not len(d):
            continue
        pre = "TUNING_TUNED_" if base == "retune" else "MIN_HEALTH_"
        thr, sig = d[f"{pre}THRESHOLD_MEAN"], d[f"{pre}THRESHOLD_SIGMA"]
        ref = {"retune": "TUNING_TUNED_{}_iw", "mht_iw": "MIN_HEALTH_{}_iw"}.get(base, "TUNING_TUNED_{}" + base)
        dt = (thr - d[ref.format("THRESHOLD_MEAN")]).dropna()
        ds = (sig - d[ref.format("THRESHOLD_SIGMA")]).dropna()
        ok = thr.between(*TUNE_WIN) & sig.between(0, TUNE_SIG)
        if base == "retune":
            mh = np.nan
        else:
            m = pd.concat([d[f].between(0, cut) for f, (_, cut) in MH_CUTS.items()], axis=1)
            have = d[list(MH_CUTS)].notna().all(axis=1)
            mh = 100 * m[have].all(axis=1).mean()
        summ.append({"Kind": kind, "Case": lab, "Chips": len(d), "Modules": d.index.get_level_values(0).nunique(),
                     "dthr_median_e": dt.median(), "dthr_p10_e": dt.quantile(.1), "dthr_p90_e": dt.quantile(.9),
                     "dspread_median_e": ds.median(), "dspread_p90_e": ds.quantile(.9),
                     "pass_tuning_cuts_pct": np.nan if base == "mht_iw" else 100 * ok[thr.notna()].mean(),
                     "pass_min_health_cuts_pct": mh})
    st = pd.DataFrame(summ)
    st.round(1).to_csv(OUTPUT / "06_tune_holds_summary.csv", index=False)
    pc = lambda v: "—" if pd.isna(v) else f"{v:.1f}%"
    NUM["tune_summary"] = pd.DataFrame({
        "Kind": st.Kind, "Case": st.Case, "Chips": st.Chips, "Modules": st.Modules,
        "Δ threshold, median [10–90%]": [f"{m:+.0f} [{a:+.0f}, {b:+.0f}] e" for m, a, b in
                                         zip(st.dthr_median_e, st.dthr_p10_e, st.dthr_p90_e)],
        "Δ spread, median [90%]": [f"{m:+.0f} [{b:+.0f}] e" for m, b in zip(st.dspread_median_e, st.dspread_p90_e)],
        "Pass the tuning cuts": st.pass_tuning_cuts_pct.map(pc),
        "Pass the 3 minimum health cuts": st.pass_min_health_cuts_pct.map(pc)})
    return t


def _tune_robust_all_fig(t):
    cases = list(dict.fromkeys(t.Case))
    quants = list(dict.fromkeys(t.Quantity))
    fig, axs = plt.subplots(2, 3, figsize=(17, 0.5 * len(cases) * 2 + 2.5), sharey=True)
    col = {"Reference": C_GREY, "Holds": C_FC, "Exception": C_FW}
    half = (TUNE_WIN[1] - TUNE_WIN[0]) / 2
    for ax, qn in zip(axs.flat, quants):
        d = t[t.Quantity == qn].set_index("Case")
        count = qn.endswith("at FW")
        for i, cs in enumerate(cases):
            if cs not in d.index or not d.loc[cs, "n"]:
                continue
            r = d.loc[cs]
            c = col[r.Kind]
            ax.plot([r.p10, r.p90], [i, i], color=c, lw=2.5, solid_capstyle="round")
            ax.plot(r["median"], i, "o", ms=8, color=c, mec="white", mew=1.5)
        if count:
            cut = [v for v in MH_CUTS.values() if v[0] == qn.replace(" at FW", "")][0][1]
            ax.set_xscale("symlog", linthresh=10)
            ax.set_xlim(0, 3 * cut)
            ax.axvspan(0, cut, color="#eef3e8", zorder=0)
            ax.axvline(cut, color=C_IW, lw=1.2)
            ax.text(cut, -0.6, f" cut {cut:,}", color=C_IW, fontsize=8, va="bottom")
            ax.set_xlabel(f"{qn.replace(' at FW', '')} per chip, FW minimum health", fontsize=8.5)
        else:
            ax.axvline(0, color="#333", lw=0.8)
            if "threshold mean" in qn:
                ax.axvspan(-half, half, color="#eef3e8", zorder=0)
                ax.set_xlim(-300, 160)
            ax.set_xlabel(f"{qn} per chip: FW minimum health − the earlier tune", fontsize=8.5)
        tl = qn.replace("Δ ", "").replace(" (e)", "").replace(" at FW", "")
        ax.set_title(tl[0].upper() + tl[1:], loc="left", fontsize=11)
        ax.grid(axis="y", visible=False)
    for ax in axs[:, 0]:
        ax.set_yticks(range(len(cases)))
        ax.set_yticklabels(cases, fontsize=8.5)
    axs[0, 0].invert_yaxis()
    for kind, c in col.items():
        axs[0, 0].plot([], [], "o", color=c, label={"Reference": "reference", "Holds": "the earlier tune holds",
                                                     "Exception": "exception: a common offset"}[kind])
    axs[0, 0].legend(fontsize=8, loc="lower left")
    fig.suptitle("FW minimum health on the earlier tune, all quantities (dot = median, bar = 10–90%; green = inside "
                 "the grading cut)", x=0.01, ha="left", fontsize=12)
    fig.tight_layout()
    return save(fig, "06_tune_robustness_all.png")


def _fw_mht_modes(fw, iw):
    """What FW minimum health runs on, per chip: an earlier tune (spread < MHT_TRIM_SIGMA), or default trims with
    the threshold near the default config (~2250 e, no tune) or at ~1700 e."""
    v = fw[(fw.MIN_HEALTH_THRESHOLD_SIGMA > 0) & (fw.MIN_HEALTH_THRESHOLD_MEAN > 0) & fw.inst.notna()].copy()
    v["mode"] = np.select([v.MIN_HEALTH_THRESHOLD_SIGMA < MHT_TRIM_SIGMA, v.MIN_HEALTH_THRESHOLD_MEAN < MHT_DEFAULT_SPLIT],
                          MHT_MODES[:2], MHT_MODES[2])
    share = v["mode"].value_counts(normalize=True)
    w = v.join(iw[["MIN_HEALTH_THRESHOLD_MEAN", "MIN_HEALTH_THRESHOLD_SIGMA", "MIN_HEALTH_NOISE_MEAN", "date", "inst"]]
               .add_suffix("_iw"), how="inner")
    w = w[w.MIN_HEALTH_THRESHOLD_SIGMA_iw >= MHT_TRIM_SIGMA]              # IW minimum health also on default trims
    d_def = (w.MIN_HEALTH_THRESHOLD_MEAN - w.MIN_HEALTH_THRESHOLD_MEAN_iw)[w["mode"] == MHT_MODES[2]]
    w17 = w[w["mode"] == MHT_MODES[1]]
    q_ = v.date.dt.tz_localize(None).dt.to_period("Q")
    by_q = (v["mode"] == MHT_MODES[2]).groupby(q_).mean()
    by_q = by_q[v.groupby(q_).size() >= 200]
    sites17 = v[v["mode"] == MHT_MODES[1]].inst.value_counts(normalize=True).head(3)
    NUM.update(mode_chips=len(v), mode_share=share.to_dict(),
               mode_modules={m: v[v["mode"] == m].index.get_level_values(0).nunique() for m in MHT_MODES},
               mode_def_vs_iw=dstats(d_def), mode17_fw=w17.MIN_HEALTH_THRESHOLD_MEAN.median(),
               mode17_iw=w17.MIN_HEALTH_THRESHOLD_MEAN_iw.median(), mode17_sites=sites17.to_dict(),
               mode_def_q=by_q.to_dict())
    t = pd.crosstab(v.inst, v["mode"]).reindex(columns=MHT_MODES, fill_value=0)
    t.to_csv(OUTPUT / "06_fw_mht_mode_by_site.csv")
    return t, w[w["mode"] != MHT_MODES[0]]


def _fw_mht_mode_fig(t):
    t = t[t.sum(axis=1) >= 50]
    f = t.div(t.sum(axis=1), axis=0).sort_values(MHT_MODES[0])
    tot = t.sum()
    f.loc["All sites"] = tot / tot.sum()
    n = t.sum(axis=1).reindex(f.index).fillna(tot.sum())
    f = pd.concat([f.loc[["All sites"]], f.drop("All sites")])
    n = n.reindex(f.index)
    fig, ax = plt.subplots(figsize=(7.5, 0.32 * len(f) + 1.6))
    left = np.zeros(len(f))
    for m, c in zip(MHT_MODES, (C_FC, C_BOTH, C_GREY)):
        ax.barh(range(len(f)), f[m] * 100, left=left, color=c, label=m, height=0.75, edgecolor="white", lw=1)
        left += f[m].values * 100
    ax.set_yticks(range(len(f)))
    ax.set_yticklabels([f"{s.replace('_PIXEL_MODULES', '')}  ({int(x):,})" for s, x in zip(f.index, n)], fontsize=8.5)
    ax.get_yticklabels()[0].set_fontweight("bold")
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xlabel("% of chips at the FW site")
    ax.legend(fontsize=8, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, frameon=False)
    ax.set_title("What Final Warm minimum health runs on, by FW site (chips)", loc="left", fontsize=11, pad=22)
    ax.grid(axis="y", visible=False)
    return save(fig, "06_fw_mht_mode_by_site.png")


def _tune_impact(q, j, k):
    """Do grading verdicts change when the IW tune is used at FW? Main sample j (k = j with a FW retune)."""
    sns = list(j.index.get_level_values(0).unique())
    cols = ["MODULE.serialNumber"] + [es(st, f"{f}_{c}") for st in (IW, FW) for f in MH_CUTS for c in F.CHIPS]
    sch = set(pq.read_schema(F.RAW).names)
    raw = pq.read_table(F.RAW, columns=[c for c in cols if c in sch],
                        filters=[("MODULE.serialNumber", "in", sns)]).to_pandas()
    raw = raw.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    a, b = F.chip_frame(raw, IW, list(MH_CUTS)), F.chip_frame(raw, FW, list(MH_CUTS))
    a, b = a.reindex(j.index), b.reindex(j.index)
    n = len(j)
    win = lambda x: f"{100 * x.between(*TUNE_WIN).mean():.1f}%"
    sig = lambda x: f"{100 * x.between(0, TUNE_SIG).mean():.1f}%"
    rows = [{"Check (grading cut)": f"Threshold mean inside {TUNE_WIN[0]}–{TUNE_WIN[1]} e",
             "At IW": win(j.TUNING_TUNED_THRESHOLD_MEAN_iw) + " (IW tuning)",
             "IW tune measured at FW": win(j.MIN_HEALTH_THRESHOLD_MEAN),
             "After the FW retune": win(k.TUNING_TUNED_THRESHOLD_MEAN)},
            {"Check (grading cut)": f"Threshold spread inside 0–{TUNE_SIG} e",
             "At IW": sig(j.TUNING_TUNED_THRESHOLD_SIGMA_iw) + " (IW tuning)",
             "IW tune measured at FW": sig(j.MIN_HEALTH_THRESHOLD_SIGMA),
             "After the FW retune": sig(k.TUNING_TUNED_THRESHOLD_SIGMA)}]
    flips = 0
    for f, (lab, cut) in MH_CUTS.items():
        x, y = a[f], b[f]
        m = x.notna() & y.notna() & (x >= 0) & (y >= 0)
        pf, fp = int(((x <= cut) & (y > cut))[m].sum()), int(((x > cut) & (y <= cut))[m].sum())
        flips += pf + fp
        rows.append({"Check (grading cut)": f"{lab} ≤ {cut} (minimum health)",
                     "At IW": f"{int((x[m] > cut).sum())} chips fail (default trims)",
                     "IW tune measured at FW": f"{int((y[m] > cut).sum())} fail; {pf} pass→fail, {fp} fail→pass",
                     "After the FW retune": "—"})
    x, y = j.PIXEL_FAILURE_FAILING_PIXELS_iw, k.PIXEL_FAILURE_FAILING_PIXELS
    d = (y - x.reindex(y.index)).dropna()
    rows.append({"Check (grading cut)": f"Failing pixels ≤ {PFA_CUT} (pixel failure analysis)",
                 "At IW": f"{int((x > PFA_CUT).sum())} chips fail (IW tune)",
                 "IW tune measured at FW": "— (runs after the retune)",
                 "After the FW retune": f"{int((y > PFA_CUT).sum())} fail; Δ vs IW median {d.median():+.0f}, "
                                        f"90% {d.quantile(.9):+.0f} pixels"})
    NUM.update(tune_win_old=j.MIN_HEALTH_THRESHOLD_MEAN.between(*TUNE_WIN).mean(),
               tune_sig_old_ok=j.MIN_HEALTH_THRESHOLD_SIGMA.between(0, TUNE_SIG).mean(), tune_flips=flips, tune_n=n)
    t = pd.DataFrame(rows)
    t.to_csv(OUTPUT / "06_tune_grading_impact.csv", index=False)
    return t


def _tune_robust(g, j, k, fw, pp):
    """One row per case: Δ (FW minimum health on an earlier tune − that tune), median and 10–90%."""
    p = fw.join(pp[["TUNING_TUNED_THRESHOLD_MEAN", "TUNING_TUNED_THRESHOLD_SIGMA", "TUNING_YARR_VERSION"]]
                .add_suffix("_pp"), how="inner")
    p = p[p.TUNING_TUNED_THRESHOLD_MEAN_pp.notna() & (p.MIN_HEALTH_THRESHOLD_SIGMA > 0)
          & (p.MIN_HEALTH_THRESHOLD_SIGMA < MHT_TRIM_SIGMA) & p.MIN_HEALTH_TEST_YARR_VERSION.notna()
          & p.TUNING_YARR_VERSION_pp.notna() & (p.TUNING_YARR_VERSION_pp.astype(str) != "v1.5.2")]
    nr = g[~g.same_site & (g.yarr == TUNE_GROUPS[4])]
    route = (nr.inst_iw + " → " + nr.inst).value_counts().index[0] if len(nr) else ""
    late = nr.date >= pd.Timestamp("2026-10-01", tz=nr.date.dt.tz)
    cases = [
        ("Reference", "A fresh FW retune vs the IW tune", k.TUNING_TUNED_THRESHOLD_MEAN - k.TUNING_TUNED_THRESHOLD_MEAN_iw,
         k.TUNING_TUNED_THRESHOLD_SIGMA - k.TUNING_TUNED_THRESHOLD_SIGMA_iw, k),
        ("Holds", "Same site, same YARR (main sample)", j.MIN_HEALTH_THRESHOLD_MEAN - j.TUNING_TUNED_THRESHOLD_MEAN_iw,
         j.MIN_HEALTH_THRESHOLD_SIGMA - j.TUNING_TUNED_THRESHOLD_SIGMA_iw, j),
        ("Holds", "Same site, any YARR v1.5.3+", *(lambda d: (d.dthr, d.dsig, d))(g[g.same_site & g.yarr_ok])),
        ("Holds", "Different site, YARR v1.5.3+", *(lambda d: (d.dthr, d.dsig, d))(g[~g.same_site & g.yarr_ok])),
        ("Holds", "After a Post-Parylene tuning (vs that tune)",
         p.MIN_HEALTH_THRESHOLD_MEAN - p.TUNING_TUNED_THRESHOLD_MEAN_pp,
         p.MIN_HEALTH_THRESHOLD_SIGMA - p.TUNING_TUNED_THRESHOLD_SIGMA_pp, p),
        ("Exception", "IW tune from YARR v1.5.2, read with a later YARR",
         *(lambda d: (d.dthr, d.dsig, d))(g[g.yarr == TUNE_GROUPS[3]])),
        ("Exception", f"{route}, before Oct 2026 (YARR not recorded)", nr.dthr[~late], nr.dsig[~late], nr[~late]),
        ("Holds", f"{route}, since Oct 2026 (YARR not recorded)", nr.dthr[late], nr.dsig[late], nr[late]),
    ]
    rows = []
    for kind, lab, dt, ds, d in cases:
        dt, ds = dt.dropna(), ds.dropna()
        if not len(dt):
            continue
        rows.append({"Kind": kind, "Case": lab, "Chips": len(dt), "Modules": d.index.get_level_values(0).nunique(),
                     "Δ threshold median (e)": dt.median(), "Δ threshold 10%": dt.quantile(.1),
                     "Δ threshold 90%": dt.quantile(.9), "Δ spread median (e)": ds.median(),
                     "Δ spread 90%": ds.quantile(.9),
                     f"Inside {TUNE_WIN[0]}–{TUNE_WIN[1]} e": (d.loc[dt.index, "MIN_HEALTH_THRESHOLD_MEAN"]
                                                              .between(*TUNE_WIN).mean() if kind != "Reference" else
                                                              d.loc[dt.index, "TUNING_TUNED_THRESHOLD_MEAN"]
                                                              .between(*TUNE_WIN).mean())})
    t = pd.DataFrame(rows)
    t.round(3).to_csv(OUTPUT / "06_tune_robustness.csv", index=False)
    NUM.update(tune_rob=t.set_index("Case").to_dict("index"), tune_route=route)
    return t


def _tune_robust_fig(t):
    fig, ax = plt.subplots(figsize=(10, 0.55 * len(t) + 1.5))
    half = (TUNE_WIN[1] - TUNE_WIN[0]) / 2
    ax.axvspan(-half, half, color="#eef3e8", zorder=0, label=f"± {half:.0f} e: width of the tuning cut "
               f"({TUNE_WIN[0]}–{TUNE_WIN[1]} e)")
    col = {"Reference": C_GREY, "Holds": C_FC, "Exception": C_FW}
    for i, r in enumerate(t.itertuples()):
        c = col[r.Kind]
        ax.plot([r[6], r[7]], [i, i], color=c, lw=2.5, solid_capstyle="round")
        ax.plot(r[5], i, "o", ms=9, color=c, mec="white", mew=1.5)
        ax.text(160, i, f"{r.Chips:,} chips · {100 * r[10]:.0f}% inside the cut", va="center", fontsize=8.5, color="#444")
    ax.axvline(0, color="#333", lw=0.8)
    ax.set_yticks(range(len(t)))
    ax.set_yticklabels(t.Case, fontsize=9)
    ax.invert_yaxis()
    ax.set_xlim(-300, 300)
    ax.set_xticks(range(-300, 175, 50))
    ax.set_xlabel("Δ threshold mean per chip (e): FW minimum health on the earlier tune − that tune "
                  "(dot = median, bar = 10–90%)")
    for kind, c in col.items():
        ax.plot([], [], "o", color=c, label={"Reference": "reference: a fresh retune",
                                             "Holds": "the earlier tune holds",
                                             "Exception": "exception: a common offset"}[kind])
    ax.legend(fontsize=8, loc="upper left")
    ax.grid(axis="y", visible=False)
    ax.set_title("The earlier tune holds at Final Warm in every case tested, except two common offsets",
                 loc="left", fontsize=11)
    return save(fig, "06_tune_robustness.png")


def _untuned_bands(u):
    """The three populations of FW vs IW minimum health on default trims (threshold mean)."""
    d = u.MIN_HEALTH_THRESHOLD_MEAN - u.MIN_HEALTH_THRESHOLD_MEAN_iw
    fw17 = u.MIN_HEALTH_THRESHOLD_MEAN.between(1550, 1850) & (d < -150)
    iw17 = u.MIN_HEALTH_THRESHOLD_MEAN_iw.between(1500, 1850) & (d > 150)
    out = {}
    for lab, m in (("Both on the default config: FW = IW", d.abs() <= 150),
                   ("FW at ~1700 e, IW on the default config", fw17), ("IW at ~1700 e, FW on the default config", iw17)):
        x = u[m]
        r = (x.inst_iw + " → " + x.inst).groupby(level=0).first().value_counts(normalize=True).head(3)
        r = r[r >= 0.05]
        out[lab] = {**dstats(d[m]), "routes": ", ".join(f"{k.replace('INFN_', '').replace('_PIXEL_MODULES', '')} {100 * v:.0f}%" for k, v in r.items())}
    out["_other"] = int((~(d.abs() <= 150) & ~fw17 & ~iw17).sum())
    x = u[d.abs() <= 150]
    out["_same"] = {"thr": dstats(x.MIN_HEALTH_THRESHOLD_MEAN - x.MIN_HEALTH_THRESHOLD_MEAN_iw),
                    "sig": dstats(x.MIN_HEALTH_THRESHOLD_SIGMA - x.MIN_HEALTH_THRESHOLD_SIGMA_iw),
                    "noise": dstats(x.MIN_HEALTH_NOISE_MEAN - x.MIN_HEALTH_NOISE_MEAN_iw),
                    "days": (x.date - x.date_iw).dt.days.median(),
                    "modules": x.index.get_level_values(0).nunique(),
                    "all_untuned": int(len(u))}
    return out


def _tune_2d_fig(j, u):
    """Per chip, IW (x) vs FW minimum health (y). Top: FW minimum health on a previous tune (main sample), x = the IW
    tuning. Bottom: FW minimum health on default trims, x = IW minimum health (also on default trims)."""
    fig, axs = plt.subplots(2, 2, figsize=(11, 9.6))
    rows = [(j, "TUNING_TUNED_THRESHOLD", "IW tuning", "FW minimum health on a previous tune",
             [(1250, 1750), (20, 120)]),
            (u, "MIN_HEALTH_THRESHOLD", "IW minimum health (default trims)", "FW minimum health without a tune",
             [(1200, 3000), (150, 500)])]
    stats = {}
    for r, (d, xc, xlab, title, rngs) in enumerate(rows):
        for c, (q_, lab, rng) in enumerate(zip(("MEAN", "SIGMA"), ("threshold mean", "threshold spread"), rngs)):
            ax = axs[r, c]
            x = d[f"{xc}_{q_}_iw"]
            y = d[f"MIN_HEALTH_THRESHOLD_{q_}"]
            m = x.notna() & y.notna()
            x, y = x[m].clip(*rng), y[m].clip(*rng)
            hb = ax.hexbin(x, y, gridsize=45, bins="log", cmap="Blues" if r == 0 else "Greys", mincnt=1,
                           extent=(*rng, *rng))
            ax.plot(rng, rng, color="#333", lw=0.8, ls="--")
            if r == 0:
                cut = TUNE_WIN if q_ == "MEAN" else (0, TUNE_SIG)
                ax.add_patch(plt.Rectangle((cut[0], cut[0]), cut[1] - cut[0], cut[1] - cut[0], fill=False,
                                           ec=C_IW, lw=1.5, ls="-"))
                ax.text(cut[1], max(cut[0], rng[0]), "grading cut ", color=C_IW, fontsize=8, va="bottom", ha="right")
            dy = d.loc[m, f"MIN_HEALTH_THRESHOLD_{q_}"] - d.loc[m, f"{xc}_{q_}_iw"]
            stats[(r, q_)] = dy
            if r == 1 and q_ == "MEAN":
                bands = _untuned_bands(d[m])
                bl = [kv for kv in bands.items() if not kv[0].startswith("_")]
                for (bx, by), sym in zip([(2450, 2750), (2300, 1540), (1420, 2600)], "123"):
                    ax.text(bx, by, sym, fontsize=11, fontweight="bold", color="#222", ha="center", va="center",
                            bbox=dict(boxstyle="circle,pad=0.25", fc="white", ec="#555", lw=0.8))
                ax.text(0.97, 0.03, "\n".join(f"{sym}  {lab.split(':')[0]}: {v['n']:,} chips, FW − IW {v['median']:+.0f} e"
                                              for sym, (lab, v) in zip("123", bl)),
                        transform=ax.transAxes, ha="right", va="bottom", ma="left", fontsize=7.5, color="#222",
                        bbox=dict(fc="white", ec="#999", lw=0.5, alpha=0.9))
                NUM["t2d_bands"] = bands
            else:
                ax.text(0.03, 0.97, f"{m.sum():,} chips\nFW − IW: median {dy.median():+.0f} e, "
                    f"10–90% {dy.quantile(.1):+.0f} to {dy.quantile(.9):+.0f} e", transform=ax.transAxes,
                    va="top", fontsize=8.5, color="#222", bbox=dict(fc="white", ec="none", alpha=0.8))
            ax.set_xlim(*rng)
            ax.set_ylim(*rng)
            ax.set_aspect("equal")
            ax.set_xlabel(f"{xlab}: {lab} (e)")
            ax.set_ylabel(f"FW minimum health: {lab} (e)")
            ax.set_title(f"{title}: {lab}", loc="left", fontsize=10)
            fig.colorbar(hb, ax=ax, label="Chips", shrink=0.8)
    NUM.update(t2d={f"{'tuned' if r == 0 else 'untuned'}_{q_}": dstats(v) for (r, q_), v in stats.items()},
               t2d_n_untuned=len(u))
    fig.suptitle("Initial Warm vs Final Warm minimum health, per chip (dashed: FW = IW; edges hold the overflow)",
                 x=0.01, ha="left", fontsize=12)
    fig.tight_layout()
    return save(fig, "06_tune_iw_vs_fw_2d.png")


def _same_config_fig(u):
    """Band 1 of the bottom row: FW and IW minimum health both on the default config. IW (x) vs FW (y) per chip."""
    x = u[(u.MIN_HEALTH_THRESHOLD_MEAN - u.MIN_HEALTH_THRESHOLD_MEAN_iw).abs() <= 150]
    days = (x.date - x.date_iw).dt.days.median()
    fig, axs = plt.subplots(1, 3, figsize=(15, 4.9))
    for ax, (f, lab) in zip(axs, [("MIN_HEALTH_THRESHOLD_MEAN", "threshold mean"),
                                  ("MIN_HEALTH_THRESHOLD_SIGMA", "threshold spread"),
                                  ("MIN_HEALTH_NOISE_MEAN", "noise")]):
        a, b = x[f + "_iw"], x[f]
        m = a.notna() & b.notna() & (a > 0) & (b > 0)
        lo, hi = np.nanpercentile(np.r_[a[m], b[m]], [0.5, 99.5])
        pad = 0.05 * (hi - lo)
        rng = (lo - pad, hi + pad)
        hb = ax.hexbin(a[m].clip(*rng), b[m].clip(*rng), gridsize=45, bins="log", cmap="Greys", mincnt=1,
                       extent=(*rng, *rng))
        ax.plot(rng, rng, color="#333", lw=0.8, ls="--")
        d = b[m] - a[m]
        ax.text(0.03, 0.97, f"{m.sum():,} chips\nFW − IW: median {d.median():+.1f} e,\n10–90% {d.quantile(.1):+.1f} "
                f"to {d.quantile(.9):+.1f} e", transform=ax.transAxes, va="top", fontsize=8.5, color="#222",
                bbox=dict(fc="white", ec="none", alpha=0.8))
        ax.set_xlim(*rng)
        ax.set_ylim(*rng)
        ax.set_aspect("equal")
        ax.set_xlabel(f"IW minimum health: {lab} (e)")
        ax.set_ylabel(f"FW minimum health: {lab} (e)")
        ax.set_title(lab.capitalize(), loc="left", fontsize=11)
        fig.colorbar(hb, ax=ax, label="Chips", shrink=0.8)
    fig.suptitle(f"The untuned chip is unchanged: IW and FW minimum health both on the default config "
                 f"({len(x):,} chips, {x.index.get_level_values(0).nunique()} modules, median {days:.0f} days apart; "
                 "dashed: FW = IW)", x=0.01, ha="left", fontsize=12)
    fig.tight_layout()
    return save(fig, "06_untuned_iw_vs_fw_2d.png")


def _tune_holds_abs_fig(j, days):
    """Headline: the IW tune, measured at FW, against the grading cuts (absolute values)."""
    fig, axs = plt.subplots(1, 2, figsize=(12, 4.2))
    for ax, (a, b, rng, cut, lab) in zip(axs, [
            ("MIN_HEALTH_THRESHOLD_MEAN", "TUNING_TUNED_THRESHOLD_MEAN_iw", (1200, 1800), TUNE_WIN, "Threshold mean (e)"),
            ("MIN_HEALTH_THRESHOLD_SIGMA", "TUNING_TUNED_THRESHOLD_SIGMA_iw", (0, 150), (0, TUNE_SIG),
             "Threshold spread (e)")]):
        bins = np.linspace(*rng, 61)
        ax.axvspan(*cut, color="#eef3e8", zorder=0, label=f"grading cut ({cut[0]}–{cut[1]} e)")
        ax.hist(j[b].clip(*rng), bins=bins, color=C_GREY, alpha=0.6,
                label=f"IW tuning, at IW: {100 * j[b].between(*cut).mean():.1f}% inside")
        ax.hist(j[a].clip(*rng), bins=bins, histtype="step", lw=2, color=C_FW,
                label=f"same tune at FW (minimum health): {100 * j[a].between(*cut).mean():.1f}% inside")
        ax.set_yscale("log")
        ax.set_xlabel(f"{lab} per chip; overflow in the edge bins")
        ax.set_ylabel("Chips")
        ax.legend(fontsize=8.5, loc="upper left" if "SIGMA" in a else "upper right")
        ax.set_ylim(top=ax.get_ylim()[1] * 8)
        ax.set_title(lab.split(" (")[0], loc="left", fontsize=11)
        ax.grid(axis="x", visible=False)
    fig.suptitle(f"The Initial Warm tune still passes the tuning cuts at Final Warm ({len(j):,} chips, median "
                 f"{days.median():.0f} days later, after parylene and thermal cycling)", x=0.01, ha="left", fontsize=12)
    fig.tight_layout()
    return save(fig, "06_tune_holds_cuts.png")


TUNE_GROUPS = ["Exact", "Same major.minor", "Different (IW v1.5.3 or later)", "IW tune v1.5.2, later FW YARR",
               "YARR not recorded"]


def _tune_groups(base, pp_tuned):
    """Chips with a FW minimum health on a tuned config and an IW tuning, no Post-Parylene tuning, both sites known,
    labelled by site (same / different) and by how the IW tuning and FW minimum health YARR versions compare."""
    g = base[~base.index.get_level_values(0).isin(pp_tuned) & (base.MIN_HEALTH_THRESHOLD_SIGMA < MHT_TRIM_SIGMA)
             & base.inst.notna() & base.inst_iw.notna()].copy()
    yi, yf = g.TUNING_YARR_VERSION_iw, g.MIN_HEALTH_TEST_YARR_VERSION
    mm = lambda v: v.astype(str).str.extract(r"(\d+\.\d+)")[0]
    g["yarr"] = np.select([yi.isna() | yf.isna(), yi == yf, yi.astype(str) == "v1.5.2", mm(yi) == mm(yf)],
                          [TUNE_GROUPS[4], TUNE_GROUPS[0], TUNE_GROUPS[3], TUNE_GROUPS[1]], TUNE_GROUPS[2])
    g["yarr_ok"] = g.yarr.isin(TUNE_GROUPS[:3])
    g["same_site"] = g.inst == g.inst_iw
    g["dthr"] = g.MIN_HEALTH_THRESHOLD_MEAN - g.TUNING_TUNED_THRESHOLD_MEAN_iw
    g["dsig"] = g.MIN_HEALTH_THRESHOLD_SIGMA - g.TUNING_TUNED_THRESHOLD_SIGMA_iw
    return g


def _tune_group_table(g):
    rows = []
    for site, gs in (("Same site", g[g.same_site]), ("Different sites", g[~g.same_site])):
        for grp in ["All usable (first three)", *TUNE_GROUPS]:
            d = gs[gs.yarr_ok] if grp.startswith("All") else gs[gs.yarr == grp]
            if not len(d):
                continue
            pr = (d.inst_iw + " → " + d.inst).groupby(level=0).first().value_counts()
            rows.append({"Site": site, "YARR, IW tuning vs FW minimum health": grp, "Chips": len(d),
                         "Modules": d.index.get_level_values(0).nunique(),
                         "Δ threshold median (e)": d.dthr.median(), "Δ threshold 10%": d.dthr.quantile(.1),
                         "Δ threshold 90%": d.dthr.quantile(.9), "Δ spread median (e)": d.dsig.median(),
                         "Δ spread 90%": d.dsig.quantile(.9),
                         "Main routes (modules)": ", ".join(f"{k} {v}" for k, v in pr.head(3).items())})
    t = pd.DataFrame(rows)
    t.round(1).to_csv(OUTPUT / "06_tune_by_site_yarr.csv", index=False)
    NUM.update(tune_g=t.set_index(["Site", "YARR, IW tuning vs FW minimum health"]).to_dict("index"))
    nr = g[~g.same_site & (g.yarr == TUNE_GROUPS[4])]
    late = nr.date >= pd.Timestamp("2026-10-01", tz=nr.date.dt.tz)
    NUM.update(tune_nr_early=nr.dthr[~late].median(), tune_nr_late=nr.dthr[late].median(),
               tune_nr_late_n=int(late.sum()))
    return t


def _tune_cuts(j, pp_tuned, site_label, tag="6 Tune holds"):
    """Section 6 cuts after the site choice: no Post-Parylene tuning, FW minimum health YARR = IW tuning YARR,
    FW minimum health on a tuned config."""
    sel(tag, f"  + {site_label}", len(j))
    j = j[~j.index.get_level_values(0).isin(pp_tuned)]
    sel(tag, "  + no Post-Parylene tuning in between", len(j))
    j = j[j.MIN_HEALTH_TEST_YARR_VERSION.notna() & (j.MIN_HEALTH_TEST_YARR_VERSION == j.TUNING_YARR_VERSION_iw)]
    sel(tag, "  + FW minimum health YARR = IW tuning YARR", len(j))
    j = j[j.MIN_HEALTH_THRESHOLD_SIGMA < MHT_TRIM_SIGMA]
    sel(tag, f"  + FW minimum health run on a tuned config (minimum health threshold spread < {MHT_TRIM_SIGMA} e)",
        len(j))
    return j


def _tune_evidence_fig(q, iw, fw):
    """Is FW minimum health run on trimmed (old-tune) or default configs? The threshold spread separates the two
    (~40 e trimmed, ~300 e default trims). Two figures: spread at IW / FW / FC, and FW mean vs spread."""
    fc = F.chip_frame(q, FC)
    ticks = [20, 40, 100, 200, 400, 800]
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    bins = np.geomspace(15, 800, 70)
    for st, d, c, lab in [(IW, iw, C_IW, "Initial Warm"), (FW, fw, C_FW, "Final Warm"), (FC, fc, C_FC, "Final Cold")]:
        v = d.MIN_HEALTH_THRESHOLD_SIGMA[d.MIN_HEALTH_THRESHOLD_SIGMA > 0]
        tr = (v < MHT_TRIM_SIGMA).mean()
        ax.hist(v.clip(15, 800), bins=bins, histtype="step", lw=2, color=c,
                label=f"{lab}: {100 * tr:.0f}% trimmed (n = {len(v):,} chips)")
        NUM[f"mht_trim_{st.split('/')[1].lower()}"] = tr
    ax.axvline(MHT_TRIM_SIGMA, color="#333", ls="--", lw=1, label=f"cut: spread < {MHT_TRIM_SIGMA} e")
    ax.set_xscale("log")
    ax.set_xticks(ticks)
    ax.set_xticklabels([str(t) for t in ticks])
    ax.set_xlim(15, 800)
    ax.set_ylim(0, ax.get_ylim()[1] * 1.3)
    ax.set_xlabel("Minimum health threshold spread per chip (e)")
    ax.set_ylabel("Chips")
    ax.legend(fontsize=8.5, loc="upper left")
    ax.text(40, ax.get_ylim()[1] * 0.45, "trimmed\n(an earlier\ntune loaded)", ha="center", fontsize=8.5, color="#444")
    ax.text(420, ax.get_ylim()[1] * 0.45, "default trims", ha="left", fontsize=8.5, color="#444")
    ax.set_title("Minimum health threshold spread by stage", loc="left", fontsize=11)
    ax.grid(axis="x", visible=False)
    f1 = save(fig, "06_mht_spread_by_stage.png")

    fig, bx = plt.subplots(figsize=(7.5, 4.6))
    v = fw[(fw.MIN_HEALTH_THRESHOLD_SIGMA > 0) & (fw.MIN_HEALTH_THRESHOLD_MEAN > 0)]
    x, y = v.MIN_HEALTH_THRESHOLD_SIGMA.clip(15, 800), v.MIN_HEALTH_THRESHOLD_MEAN.clip(800, 3500)
    hb = bx.hexbin(x, y, xscale="log", gridsize=55, bins="log", cmap="Oranges", mincnt=1,
                   extent=(np.log10(15), np.log10(800), 800, 3500))
    bx.set_xticks(ticks)
    bx.set_xticklabels([str(t) for t in ticks])
    bx.set_xlabel("Final Warm minimum health threshold spread per chip (e)")
    bx.set_ylabel("Final Warm minimum health threshold mean (e)")
    tr = (v.MIN_HEALTH_THRESHOLD_SIGMA < MHT_TRIM_SIGMA)
    bx.set_title(f"Final Warm minimum health: threshold mean vs spread\n({len(v):,} chips, {100 * tr.mean():.0f}% "
                 f"with spread < {MHT_TRIM_SIGMA} e)", loc="left", fontsize=11)
    fig.colorbar(hb, ax=bx, label="Chips")
    return [f1, save(fig, "06_mht_mean_vs_spread_fw.png")]


def _tune_holds_fig(j, k, days, what="same site and YARR", name="06_tune_holds.png"):
    """Plot 2: Δ vs the IW tuning, old tune measured at FW (minimum health) vs a fresh FW retune."""
    fig, axs = plt.subplots(1, 2, figsize=(12, 4.4))
    for ax, (a, b, lab, rng) in zip(axs, [
            ("MIN_HEALTH_THRESHOLD_MEAN", "TUNING_TUNED_THRESHOLD_MEAN", "threshold mean", (-150, 150)),
            ("MIN_HEALTH_THRESHOLD_SIGMA", "TUNING_TUNED_THRESHOLD_SIGMA", "threshold spread", (-40, 60))]):
        bins = np.linspace(*rng, 61)
        x_old, x_new = (j[a] - j[b + "_iw"]).dropna(), (k[b] - k[b + "_iw"]).dropna()
        ax.hist(x_new.clip(*rng), bins=bins, color=C_GREY, alpha=0.55,
                label=f"fresh FW retune: median {x_new.median():+.1f} e")
        ax.hist(x_old.clip(*rng), bins=bins, histtype="step", lw=2, color=C_FW,
                label=f"IW tune measured at FW: median {x_old.median():+.1f} e")
        ax.axvline(0, color="#333", lw=0.8)
        ax.set_xlabel(f"Δ {lab} vs the IW tuning (e), per chip; overflow in the edge bins")
        ax.set_ylabel("Chips")
        ax.legend(fontsize=8.5, loc="upper right")
        ax.set_title(f"Threshold {'mean' if 'MEAN' in a else 'spread'}", loc="left", fontsize=11)
        ax.grid(axis="x", visible=False)
    fig.suptitle(f"How the Initial Warm tune holds at Final Warm ({len(j):,} chips, median {days.median():.0f} days "
                 f"later; {what}, no Post-Parylene tuning)", x=0.01, ha="left", fontsize=12)
    fig.tight_layout()
    return save(fig, name)


# ── 7. loading sites ──────────────────────────────────────────────────────────
def sec_loading(x):
    """x = fw_data.load_loading(): every export quad with a loading-site record (mostly pre-production)."""
    rows, tr = [], []
    mod = {"warm": F.chip_frame(x, FW), "cold": F.chip_frame(x, FC)}
    prod = x["production"]
    for st in F.LOAD_STAGES:
        L = F.chip_frame(x, st)
        L = L[L.inst.notna() & (L.inst != "HR")]             # HR records under these stages are module-site tests
        mods = L.index.get_level_values(0).unique()
        sel("7 Loading", f"Export quads with a {st.split('/')[1]} record at a loading site (not HR): "
            f"production {int(prod.reindex(mods).sum())} / pre-production {int((~prod.reindex(mods)).sum())}", len(mods))
        has_mht = L.MIN_HEALTH_THRESHOLD_MEAN.notna()
        has_tun = L.TUNING_TUNED_THRESHOLD_MEAN.notna()
        mh = F._ts(L.MIN_HEALTH_TEST_MEASUREMENT_DATE)
        pf = F._ts(L.PIXEL_FAILURE_ANALYSIS_MEASUREMENT_DATE)
        gap = ((pf - mh).dt.total_seconds() / 60).where(lambda x: (x > 0) & (x < 600))
        def runs(m):
            r = x.loc[m]
            out = ["IV"] if (ivc(st, "date") in r and r[ivc(st, "date")].notna().mean() >= 0.5) else []
            for t in F.FW_TESTS[1:]:
                v = pd.to_numeric(r.get(es(st, f"MODULE_{t}")), errors="coerce")
                if v is not None and len(r) and (v.notna() & (v != -1)).mean() >= 0.5:
                    out.append(F.FAMILY.get(t, t).lower())
            return (" + ".join(out) or "–").replace("sldo", "SLDO").replace("adc", "ADC").replace("vcal", "VCAL") \
                .replace("lp mode", "LP mode")
        pm = [m for m in mods if prod.get(m, False)]
        pp = [m for m in mods if not prod.get(m, False)]
        rows.append((st.split("/")[1], len(mods), len(pm), runs(pm) if pm else "–", runs(pp) if pp else "–",
                     ", ".join(L.inst.dropna().unique()[:6]),
                     int(has_mht.sum()), int(has_tun.sum()), L.MIN_HEALTH_THRESHOLD_MEAN.median(), gap.median()))
        M = mod["cold" if st.endswith("COLD") else "warm"].add_suffix("_m")
        k = L.join(M, how="inner")
        g = k[k.MIN_HEALTH_TEST_YARR_VERSION.notna() & (k.MIN_HEALTH_TEST_YARR_VERSION == k.TUNING_YARR_VERSION_m)
              & k.MIN_HEALTH_THRESHOLD_MEAN.notna() & k.TUNING_TUNED_THRESHOLD_MEAN_m.notna()]
        p = k[k.PIXEL_FAILURE_ANALYSIS_YARR_VERSION.notna()
              & (k.PIXEL_FAILURE_ANALYSIS_YARR_VERSION == k.PIXEL_FAILURE_ANALYSIS_YARR_VERSION_m)
              & k.PIXEL_FAILURE_FAILING_PIXELS.notna() & k.PIXEL_FAILURE_FAILING_PIXELS_m.notna()]
        sel("7 Loading", f"  chips with min. health, same YARR as the module-site "
            f"{'FC' if st.endswith('COLD') else 'FW'} tuning", len(g))
        tr.append({"Loading stage": st.split("/")[1],
                   "Compared with": "module-site FC tuning" if st.endswith("COLD") else "module-site FW tuning",
                   "Chips": len(g), "Modules": g.index.get_level_values(0).nunique(),
                   "Δ threshold (e)": (g.MIN_HEALTH_THRESHOLD_MEAN - g.TUNING_TUNED_THRESHOLD_MEAN_m).median(),
                   "Δ spread (e)": (g.MIN_HEALTH_THRESHOLD_SIGMA - g.TUNING_TUNED_THRESHOLD_SIGMA_m).median(),
                   "Δ noise (e)": (g.MIN_HEALTH_NOISE_MEAN - g.TUNING_TUNED_NOISE_MEAN_m).median(),
                   "PFA chips": len(p),
                   "Δ failing pixels": (p.PIXEL_FAILURE_FAILING_PIXELS - p.PIXEL_FAILURE_FAILING_PIXELS_m).median()})
        if st.endswith("FINAL_WARM"):
            gw = g
    t1 = pd.DataFrame(rows, columns=["Loading stage", "Modules", "of which production", "Tests run: production",
                                     "Tests run: pre-production", "Sites", "Chips with min. health",
                                     "Chips with a tuning", "Median min. health threshold (e)",
                                     "Median min. health → PFA (min)"]).set_index("Loading stage")
    t2 = pd.DataFrame(tr).set_index("Loading stage")
    t1.to_csv(OUTPUT / "07_loading_no_retune.csv")
    t2.round(1).to_csv(OUTPUT / "07_loading_transfer.csv")
    NUM.update(load_tuned=int(t1["Chips with a tuning"].sum()), load_mht=int(t1["Chips with min. health"].sum()),
               load_prod_cold=int(t1.loc["FINAL_COLD", "of which production"]),
               load_prod_warm=int(t1.loc[["FINAL_WARM", "RECEPTION"], "of which production"].sum()),
               load_prod_runs=t1.loc["FINAL_COLD", "Tests run: production"],
               load_prod_sites=", ".join(x.loc[x.production & x[es(F.LOAD_STAGES[2], "date")].notna(),
                                               es(F.LOAD_STAGES[2], "institution_code")].value_counts().index))
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    x = (gw.MIN_HEALTH_THRESHOLD_MEAN - gw.TUNING_TUNED_THRESHOLD_MEAN_m).clip(-150, 150)
    ax.hist(x, bins=np.linspace(-150, 150, 41), color=C_FW, alpha=0.85)
    ax.axvline(0, color="#333", lw=0.8)
    ax.set_xlabel("Loading-site minimum health threshold − module-site FW tuned threshold (e), per chip")
    ax.set_ylabel("Chips")
    ax.set_title(f"Loading sites run on the module-site FW tune without retuning\n(FINAL_WARM at the loading "
                 f"site, same YARR; {len(gw)} chips, median Δ {x.median():+.1f} e)", loc="left", fontsize=11)
    return {"t1": t1, "t2": t2, "fig": save(fig, "07_loading_transfer.png")}


# ── 8. HR reduced FW ──────────────────────────────────────────────────────────
def sec_hr(q):
    iw, fw, fc = F.chip_frame(q, IW), F.chip_frame(q, FW), F.chip_frame(q, FC)
    red = (pd.to_numeric(q[es(FW, "MODULE_SLDO")], errors="coerce") == -1).rename("reduced")
    j = fw[fw.inst == "HR"].join(iw, rsuffix="_iw", how="inner").join(fc.add_suffix("_fc"), how="left")
    j = j.join(red, on="MODULE.serialNumber")
    j = j[j.TUNING_TUNED_THRESHOLD_MEAN.notna() & j.TUNING_TUNED_THRESHOLD_MEAN_iw.notna()]
    sel("8 HR reduced FW", "S0 chips tuned at HR FW and at IW", len(j))
    j = j[j.TUNING_YARR_VERSION.notna() & (j.TUNING_YARR_VERSION == j.TUNING_YARR_VERSION_iw)]
    sel("8 HR reduced FW", "  + same tuning YARR at IW and FW", len(j))
    j["d_thr"] = j.TUNING_TUNED_THRESHOLD_MEAN - j.TUNING_TUNED_THRESHOLD_MEAN_iw
    j["d_sig"] = j.TUNING_TUNED_THRESHOLD_SIGMA - j.TUNING_TUNED_THRESHOLD_SIGMA_iw
    j["d_fail"] = j.PIXEL_FAILURE_FAILING_PIXELS - j.PIXEL_FAILURE_FAILING_PIXELS_iw
    rows = {}
    for r, g in j.groupby("reduced"):
        lab = "reduced FW" if r else "full FW"
        rows[lab] = {"chips": len(g), "modules": g.index.get_level_values(0).nunique(),
                     "Δ threshold (e)": g.d_thr.median(), "Δ spread (e)": g.d_sig.median(),
                     "Δ failing pixels": g.d_fail.median(), "% chips with Δ failing beyond ±100": 100 * (g.d_fail.abs() > 100).mean()}
    t = pd.DataFrame(rows).T
    # C7: is the tail real? compare with the FC count of the same chip
    tail = j[j.reduced & (j.d_fail.abs() > 100) & j.PIXEL_FAILURE_FAILING_PIXELS_fc.notna()]
    real = ((tail.PIXEL_FAILURE_FAILING_PIXELS_fc - tail.PIXEL_FAILURE_FAILING_PIXELS).abs()
            < (tail.PIXEL_FAILURE_FAILING_PIXELS_fc - tail.PIXEL_FAILURE_FAILING_PIXELS_iw).abs())
    up = tail.d_fail > 0
    NUM.update(hr_tail_n=len(tail), hr_tail_fc_like_fw=int(real.sum()), hr_tail_up=int(up.sum()),
               hr_red_chips=int(rows.get("reduced FW", {}).get("chips", 0)))
    t.round(1).to_csv(OUTPUT / "08_hr_reduced_fw.csv")
    figs = []
    for name, col, xlab, bins, tr in [
            ("08_hr_threshold.png", "d_thr", "FW − IW tuned threshold (e), per chip; overflow in the edge bins",
             np.linspace(-20, 20, 41), lambda x: x.clip(-20, 20)),
            ("08_hr_failing_pixels.png", "d_fail", "FW − IW failing pixels, per chip (symmetric log scale)",
             np.linspace(-4, 4, 49), lambda x: np.sign(x) * np.log10(1 + x.abs()))]:
        fig, ax = plt.subplots(figsize=(7, 4.5))
        for r, c in [(False, C_GREY), (True, C_FW)]:
            g = j[j.reduced == r]
            ax.hist(tr(g[col]), bins=bins, density=True, histtype="step", lw=2, color=c,
                    label=f"{'reduced' if r else 'full'} FW ({len(g):,} chips)")
        if col == "d_fail":
            ax.set_xticks([-4, -2, 0, 2, 4])
            ax.set_xticklabels(["−10k", "−100", "0", "+100", "+10k"])
        ax.set_xlabel(xlab)
        ax.set_ylabel("Chips (normalized)")
        ax.legend(fontsize=8.5)
        ax.set_title("HR: reduced FW (IW calibration constants) vs full FW\nchange from Initial Warm, same tuning YARR",
                     loc="left", fontsize=11)
        figs.append(save(fig, name))
    return {"table": t, "figs": figs}


# ── 9. IV: FW vs FC ───────────────────────────────────────────────────────────
def sec_iv(q):
    fw, fc = F.iv_code(q, FW), F.iv_code(q, FC)
    m = fw.notna() & fc.notna()
    sel("9 IV FW vs FC", "S0 with a real IV (code 1 / 15) at FW and FC", m.sum())
    t = pd.crosstab(fw[m].map({"pass": "Pass FW IV", "fail": "Fail FW IV"}),
                    fc[m].map({"pass": "Pass FC IV", "fail": "Fail FC IV"}))
    t = t.reindex(index=["Pass FW IV", "Fail FW IV"], columns=["Pass FC IV", "Fail FC IV"]).fillna(0).astype(int)
    t.index.name, t.columns.name = "", None
    earlier = pd.concat([F.iv_code(q, s) == "fail" for s in (IW, PPW, UNM, TC)], axis=1).any(axis=1)

    warm_st = [IW, PPW, UNM, TC]
    short = {IW: "IW", PPW: "PPW", UNM: "UNM", TC: "TC", FW: "FW", FC: "FC"}

    def iv_at(sn, st):
        x = q.loc[[sn]]
        return {"code": F.iv_code(x, st).iloc[0], "leak": F.iv_num(x, st, "LEAK_PER_AREA").iloc[0],
                "bd": F.iv_num(x, st, "BREAKDOWN_VOLTAGE").iloc[0], "T": F.iv_num(x, st, "TEMP").iloc[0],
                "t": F.iv_time(x, st).iloc[0]}

    def fmt(v):
        leak = "–" if pd.isna(v["leak"]) else f"{v['leak']:.3g}"
        bd = "none" if pd.isna(v["bd"]) else f"{v['bd']:.0f} V"
        return f"{v['code']} (leak {leak}, breakdown {bd})"

    def describe(idx, label):
        out = []
        for sn in idx:
            r = q.loc[sn]
            w, c = iv_at(sn, FW), iv_at(sn, FC)
            prev = [(st, iv_at(sn, st)) for st in warm_st]
            prev = [(st, v) for st, v in prev if pd.notna(v["code"]) and (pd.isna(v["t"]) or pd.isna(w["t"]) or v["t"] < w["t"])]
            prev.sort(key=lambda sv: (sv[1]["t"] if pd.notna(sv[1]["t"]) else pd.Timestamp.min.tz_localize("UTC"),
                                      warm_st.index(sv[0])))
            last = prev[-1] if prev else (None, None)
            out.append({"Serial": sn, "Group": label, "FW site": r[ivc(FW, "institution_code")],
                        "Batch": short_batch_label(r.batch) if isinstance(r.batch, str) else "",
                        "Now": str(r.stage_now).replace("MODULE/", ""),
                        "Earlier warm IV fail": "yes" if earlier[sn] else "no",
                        "FW leak (µA/cm²)": w["leak"], "FW breakdown (V)": w["bd"],
                        "Previous warm IV stage": short.get(last[0], ""),
                        "Previous warm IV result": last[1]["code"] if last[1] else "",
                        "Previous warm leak (µA/cm²)": last[1]["leak"] if last[1] else np.nan,
                        "Previous warm breakdown (V)": last[1]["bd"] if last[1] else np.nan,
                        "Previous warm IV date": last[1]["t"].date() if last[1] and pd.notna(last[1]["t"]) else "",
                        "All earlier warm IVs": "; ".join(f"{short[st]} {fmt(v)}" for st, v in prev),
                        "FC IV result": c["code"] if pd.notna(c["code"]) else "no FC IV",
                        "FC leak, raw cold (µA/cm²)": c["leak"], "FC breakdown (V)": c["bd"],
                        "FC temperature (°C)": c["T"]})
        return out
    only = fw.index[(fw == "fail") & (fc == "pass")]
    nofc = fw.index[(fw == "fail") & fc.isna()]
    lst = pd.DataFrame(describe(only, "FW IV fail, FC IV pass") + describe(nofc, "FW IV fail, no FC IV"))
    lst.to_csv(OUTPUT / "09_fw_iv_failures.csv", index=False)
    NUM.update(iv_n=int(m.sum()), iv_fw_fail=int(t.loc["Fail FW IV"].sum()), iv_only=len(only),
               iv_only_earlier=int(earlier[only].sum()), iv_both=int(t.loc["Fail FW IV", "Fail FC IV"]),
               iv_fc_only=int(t.loc["Pass FW IV", "Fail FC IV"]), iv_nofc=len(nofc),
               iv_nofc_hr=int((q.loc[nofc, ivc(FW, "institution_code")] == "HR").sum()),
               iv_nofc_removed=int(q.loc[nofc, "stage_now"].isin(REMOVED).sum()))
    return {"table": t, "list": lst}


# ── 10. warm IV after parylene: coverage by site, IVs per module ──────────────
def sec_iv_coverage(q):
    d = q[(F.iv_time(q, FW) >= SINCE_IV) & F.iv_code(q, FW).notna()].copy()
    sel("10 IV coverage", f"S0 with a real FW IV since {SINCE_IV:%Y-%m-%d}", len(d))
    fwt = F.iv_time(d, FW)
    temp = lambda st: F.iv_num(d, st, "TEMP")
    tc_iv = F.iv_code(d, TC).notna() & (temp(TC).isna() | (temp(TC) > 10))
    pre = pd.concat([F.iv_code(d, st).notna() & (F.iv_time(d, st) < fwt) for st in (PPW, UNM)], axis=1).any(axis=1)
    d["cat"] = np.where(tc_iv, "warm IV at Thermal Cycles (after cycling)",
                        np.where(pre, "warm IV after parylene, before cycling", "no warm IV after parylene"))
    d["site"] = d[ivc(FW, "institution_code")]
    ct = pd.crosstab(d.site, d.cat)
    ct = ct[ct.sum(axis=1) >= MIN_SITE]
    cats = ["warm IV at Thermal Cycles (after cycling)", "warm IV after parylene, before cycling",
            "no warm IV after parylene"]
    ct = ct.reindex(columns=cats).fillna(0).astype(int)
    frac = ct.div(ct.sum(axis=1), axis=0) * 100
    frac = frac.sort_values(cats[2])
    ct.loc[frac.index].to_csv(OUTPUT / "10_post_parylene_iv_by_site.csv")
    NUM.update(cov_none=int((d.cat == cats[2]).sum()), cov_n=len(d), cov_tc=int((d.cat == cats[0]).sum()),
               cov_pre=int((d.cat == cats[1]).sum()))
    # IVs per module
    a = q[F._ts(q["MODULE.cts"].astype(str)) >= SINCE_IV] if "MODULE.cts" in q else q
    a = a[F.iv_code(a, FC).notna()]
    n_iv = pd.concat([F.iv_code(a, st).notna() for st in F.ALL_IV_STAGES], axis=1).sum(axis=1)
    sel("10 IV coverage", f"S0 assembled since {SINCE_IV:%Y-%m-%d} with a real FC IV (IVs per module)", len(a))
    ivn = n_iv.clip(upper=6).value_counts().sort_index()
    ivn.index = [f"{i}" if i < 6 else "6+" for i in ivn.index]
    ivn = pd.DataFrame({"Modules": ivn, "%": (100 * ivn / ivn.sum()).round(0)})
    ivn.index.name = "IV records per module"
    fig, ax = plt.subplots(figsize=(8.5, 0.36 * len(frac) + 1.8))
    y = np.arange(len(frac))
    left = np.zeros(len(frac))
    for c, col in zip(cats, [C_IW, "#9bd0b0", C_FW]):
        ax.barh(y, frac[c], left=left, color=col, height=0.7, label=c, edgecolor="white", lw=1)
        left += frac[c].values
    ax.set_yticks(y)
    ax.set_yticklabels([f"{s} ({ct.loc[s].sum()})" for s in frac.index], fontsize=8.5)
    ax.set_xlim(0, 100)
    ax.set_xlabel("% of the site's modules with a FW IV")
    ax.legend(ncol=1, fontsize=8.5, loc="upper left", bbox_to_anchor=(0, -0.09), frameon=False)
    ax.grid(axis="y", visible=False)
    ax.set_title(f"Which modules would still need the warm IV\n(modules with a FW IV since {SINCE_IV:%b %Y})",
                 loc="left", fontsize=11.5)
    return {"table": ct.loc[frac.index], "ivn": ivn, "fig": save(fig, "10_post_parylene_iv_by_site.png")}


# ── 11. damage in thermal cycling (C4) ────────────────────────────────────────
def sec_c4(q):
    d = q.copy()
    tc = F._ts(d["MODULE.MODULE/THERMAL_CYCLES.THERMAL_CYCLING.MEASUREMENT_DATE"])
    d["tc_t"] = tc.fillna(pd.to_datetime(d["MODULE.stages"].apply(lambda s: F.stage_signoff(s, TC)), utc=True))
    fw_t = F.iv_time(d, FW)
    pre_ok = {st: F.iv_code(d, st).notna() & (F.iv_time(d, st) < d.tc_t) & (F.iv_time(d, st) < fw_t) for st in (PPW, UNM)}
    d["pre"] = np.where(pre_ok[PPW], F.iv_code(d, PPW), np.where(pre_ok[UNM], F.iv_code(d, UNM), None))
    d["pre_leak"] = np.where(pre_ok[PPW], F.iv_num(d, PPW, "LEAK_PER_AREA"), F.iv_num(d, UNM, "LEAK_PER_AREA"))
    d["fw"], d["fc"] = F.iv_code(d, FW), F.iv_code(d, FC).fillna("no FC IV")
    d["fw_leak"] = F.iv_num(d, FW, "LEAK_PER_AREA")
    any_pp = (F.iv_code(d, PPW).notna() | F.iv_code(d, UNM).notna()) & d.fw.notna()
    s = d[d.pre.notna() & d.fw.notna()].copy()
    sel("11 Thermal cycling", "S0 with a warm IV after parylene (PPW / unmasking) and a FW IV", any_pp.sum())
    sel("11 Thermal cycling", "  + that IV dated before thermal cycling and before FW", len(s))
    t = pd.crosstab([s.pre.rename("Warm IV before cycling"), s.fw.rename("FW IV")], s.fc.rename("FC IV"))
    k = s[(s.pre == "pass") & (s.fw == "fail")]
    ratio = (s.fw_leak / pd.to_numeric(s.pre_leak).clip(lower=1e-3))[s.pre == "pass"].dropna()
    NUM.update(c4_n=len(s), c4_pass=int((s.pre == "pass").sum()), c4_new=len(k), c4_ratio=ratio.median(),
               c4_gt5=int((ratio > 5).sum()), c4_list=", ".join(f"{i} (now {str(r.stage_now).replace('MODULE/', '')}, "
                                                                f"FC IV {r.fc})" for i, r in k.iterrows()))
    fig, ax = plt.subplots(figsize=(6.6, 5.6))
    x = pd.to_numeric(s.pre_leak).clip(lower=1e-3)
    y = s.fw_leak.clip(lower=1e-3)
    for lab, m, c, z in [("FW IV pass", s.fw == "pass", C_GREY, 1), ("FW IV fail", s.fw == "fail", C_FW, 3)]:
        ax.scatter(x[m], y[m], s=14 if z == 1 else 40, color=c, alpha=0.6 if z == 1 else 1, label=f"{lab} ({m.sum()})",
                   zorder=z, edgecolor="white", lw=0.4)
    ax.plot([1e-3, 1e2], [1e-3, 1e2], color="#333", lw=0.8, ls=":")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("Warm leakage after parylene, before cycling (µA/cm²)")
    ax.set_ylabel("Warm leakage at Final Warm (µA/cm²)")
    ax.set_title(f"Sensor damage from thermal cycling is rare\n{len(s):,} modules, {len(k)} pass before cycling "
                 f"and fail at FW", loc="left", fontsize=11)
    ax.legend(fontsize=9, loc="upper left")
    return {"table": t, "fig": save(fig, "11_thermal_cycling_iv.png")}


# ── 12. what the grading does with FW ─────────────────────────────────────────
def sec_grading():
    crit = GRADING_REPO / "examples" / "criteria"
    rows = []
    for f in sorted(crit.glob("*.json")):
        d = json.load(open(f))
        for test, spec in d.items():
            if not isinstance(spec, dict) or "STAGE" not in spec:
                continue
            stages = spec["STAGE"]
            if FW not in stages:
                continue
            alt = spec.get("ALTERNATIVE_STAGE", {}).get(FW, "—")
            rows.append({"Criteria file": f.name, "Test": test, "Stages": ", ".join(s.replace("MODULE/", "") for s in stages),
                         "If FW missing": f"graded on {alt.replace('MODULE/', '')}" if alt != "—" else "fails (no fallback)"})
    t = pd.DataFrame(rows)
    cols = json.load(open(GRADING_REPO / "examples" / "analysis_columns.json"))
    text = " ".join(open(f).read() for f in crit.glob("*.json"))
    derived = [k for k in json.dumps(cols).replace('"', " ").split() if "WARM_COLD" in k]
    derived = sorted(set(x.strip(",:{}[]").rpartition("GRADING.")[2] for x in derived))
    used = {x: (x in text) for x in derived}
    t.to_csv(OUTPUT / "12_grading_fw_criteria.csv", index=False)
    NUM.update(grading_files=t["Criteria file"].nunique(), grading_tests=len(t),
               grading_nofallback=", ".join(sorted(set(t.loc[t["If FW missing"].str.startswith("fails"), "Test"]))),
               grading_fw_only=", ".join(sorted(set(t.loc[t.Stages == "FINAL_WARM", "Test"]))),
               derived_used=used)
    return {"table": t}


# ── 13. disabled core columns ─────────────────────────────────────────────────
def sec_cc(q, r3):
    d = r3["frame"]
    s = d[d.same].copy()
    sel("13 Core columns", "Section 3 same-version modules", len(s))
    s["fw"] = pd.to_numeric(s[es(FW, "GRADING.MODULE_DISABLED_COLUMNS_NUMBER")], errors="coerce") / F.CORE_COLUMN
    s["fc"] = pd.to_numeric(s[es(FC, "GRADING.MODULE_DISABLED_COLUMNS_NUMBER")], errors="coerce") / F.CORE_COLUMN
    s = s.dropna(subset=["fw", "fc"])
    mx = lambda st: pd.concat([pd.to_numeric(s[es(st, f"PIXEL_FAILURE_COLUMN_DISABLED_{c}")], errors="coerce")
                               for c in F.CHIPS], axis=1).max(axis=1) / F.CORE_COLUMN
    s["mfw"], s["mfc"] = mx(FW), mx(FC)
    diff = (s.fw - s.fc).round()
    res = {"n": len(s), "equal": int((diff == 0).sum()), "more_fc": int((diff < 0).sum()), "more_fw": int((diff > 0).sum()),
           "only_fw": int(((s.fw > 0) & (s.fc == 0)).sum()), "only_fc": int(((s.fc > 0) & (s.fw == 0)).sum()),
           "both": int(((s.fw > 0) & (s.fc > 0)).sum()),
           "gt8_fw": int(((s.fw > 8) & (s.fc <= 8)).sum()), "gt8_fc": int(((s.fc > 8) & (s.fw <= 8)).sum()),
           "gt8_both": int(((s.fw > 8) & (s.fc > 8)).sum()),
           "chip2_fw": int(((s.mfw > 2) & (s.mfc <= 2)).sum()), "chip2_fc": int(((s.mfc > 2) & (s.mfw <= 2)).sum()),
           "chip2_both": int(((s.mfw > 2) & (s.mfc > 2)).sum())}
    # IW fallback: same versions at IW, FW and FC
    iw_same = F.same_versions(s, IW, FC)
    w = s[iw_same].copy()
    w["iw"] = pd.to_numeric(w[es(IW, "MODULE_DISABLED_COLUMNS_NUMBER")], errors="coerce") / F.CORE_COLUMN
    w = w.dropna(subset=["iw"])
    sel("13 Core columns", "  + same versions at IW too (IW fallback check)", len(w))
    res.update(iw_n=len(w), iw_only=int(((w.iw > 0) & (w.fc == 0)).sum()), iw_fw_only=int(((w.fw > 0) & (w.fc == 0)).sum()))
    NUM.update({f"cc_{k}": v for k, v in res.items()})
    t = pd.DataFrame([
        ("Disabled-column count FW = FC", res["equal"]), ("More at FC", res["more_fc"]), ("More at FW", res["more_fw"]),
        ("CC at FW only (none at FC)", res["only_fw"]), ("CC at FC only", res["only_fc"]), ("CC at both", res["both"]),
        ("> 8 CC per module: FW only", res["gt8_fw"]), ("> 8 CC per module: FC only", res["gt8_fc"]),
        ("> 8 CC per module: both", res["gt8_both"]),
        ("> 2 CC on a chip: FW only", res["chip2_fw"]), ("> 2 CC on a chip: FC only", res["chip2_fc"]),
        ("> 2 CC on a chip: both", res["chip2_both"]),
        (f"IW fallback subset ({res['iw_n']}): CC at IW only (none at FC)", res["iw_only"]),
        (f"IW fallback subset ({res['iw_n']}): CC at FW only (none at FC)", res["iw_fw_only"])],
        columns=["Modules (same versions)", "n"]).set_index("Modules (same versions)")
    t.to_csv(OUTPUT / "13_core_columns.csv")
    fig = cc_heatmap(s, f"Core columns: Final Cold sees what Final Warm sees\n(same-version modules, n = {len(s):,})")
    ver = s[es(FW, "PIXEL_FAILURE_ANALYSIS_YARR_VERSION_1")].map(F.norm_version).map(
        lambda v: tuple(int(x) for x in re.findall(r"\d+", v.split("-")[0])) if v else ())
    s_new = s[ver >= CC_YARR_MIN]          # FW and FC versions are equal (same-version modules)
    sel("13 Core columns", f"  + YARR {'.'.join(map(str, CC_YARR_MIN))} or later (core-column fix)", len(s_new))
    d_new = (s_new.fw - s_new.fc).round()
    NUM.update(cc_new_n=len(s_new), cc_new_equal=int((d_new == 0).sum()),
               cc_new_only_fw=int(((s_new.fw > 0) & (s_new.fc == 0)).sum()),
               cc_new_only_fc=int(((s_new.fc > 0) & (s_new.fw == 0)).sum()),
               cc_new_both=int(((s_new.fw > 0) & (s_new.fc > 0)).sum()))
    fig_new = cc_heatmap(s_new, f"Core columns, YARR v{'.'.join(map(str, CC_YARR_MIN))} or later at both stages\n"
                                f"(same-version modules, n = {len(s_new):,})")
    s_new[["fw", "fc", "mfw", "mfc"]].assign(yarr=s_new[es(FW, "PIXEL_FAILURE_ANALYSIS_YARR_VERSION_1")]
                                              .map(F.norm_version)).to_csv(OUTPUT / "13_core_columns_yarr165.csv")
    # per chip: one entry per chip with a pixel failure analysis at both stages
    def chips(m):
        out = []
        for c in F.CHIPS:
            a_, b_ = (pd.to_numeric(m[es(st, f"PIXEL_FAILURE_COLUMN_DISABLED_{c}")], errors="coerce") / F.CORE_COLUMN
                      for st in (FW, FC))
            out.append(pd.DataFrame({"fw": a_, "fc": b_}))
        return pd.concat(out, ignore_index=True).dropna()
    ch_all, ch_new = chips(s), chips(s_new)
    for k, d in (("cc_chip", ch_all), ("cc_chip_new", ch_new)):
        NUM.update({f"{k}_n": len(d), f"{k}_equal": int(((d.fw - d.fc).round() == 0).sum()),
                    f"{k}_only_fw": int(((d.fw > 0) & (d.fc == 0)).sum()),
                    f"{k}_only_fc": int(((d.fc > 0) & (d.fw == 0)).sum()),
                    f"{k}_both": int(((d.fw > 0) & (d.fc > 0)).sum())})
    fig_chip = cc_heatmap(ch_all, f"Core columns per chip, same-version modules\n(n = {len(ch_all):,} chips)",
                          unit="chip")
    fig_chip_new = cc_heatmap(ch_new, f"Core columns per chip, YARR v{'.'.join(map(str, CC_YARR_MIN))} or later at "
                                      f"both stages\n(n = {len(ch_new):,} chips)", unit="chip")
    return {"table": t, "fig": save(fig, "13_core_columns.png"),
            "fig_new": save(fig_new, "13_core_columns_yarr165.png"),
            "fig_chip": save(fig_chip, "13_core_columns_chip.png"),
            "fig_chip_new": save(fig_chip_new, "13_core_columns_chip_yarr165.png")}


CC_YARR_MIN = (1, 6, 5)     # YARR version with the core-column (Crdp) fix (user, 2026-12-11)


def cc_heatmap(s, title, unit="module"):
    """FW vs FC disabled core columns per module (or chip), 0..9+ on both axes, log colour scale."""
    edges = list(range(0, 10))
    lab = [str(i) for i in edges[:-1]] + ["9+"]
    h = pd.crosstab(s.fc.round().clip(upper=9).astype(int), s.fw.round().clip(upper=9).astype(int)) \
        .reindex(index=edges, columns=edges).fillna(0)
    fig, ax = plt.subplots(figsize=(6.4, 5.4))
    im = ax.imshow(np.log10(1 + h.values), origin="lower", cmap="Blues")
    for i in range(len(edges)):
        for j in range(len(edges)):
            v = int(h.values[i, j])
            if v:
                ax.text(j, i, f"{v}", ha="center", va="center", fontsize=7.5,
                        color="white" if np.log10(1 + v) > 2 else "#222")
    ax.set_xticks(range(len(edges)))
    ax.set_xticklabels(lab)
    ax.set_yticks(range(len(edges)))
    ax.set_yticklabels(lab)
    ax.set_xlabel(f"Disabled core columns at Final Warm ({unit})")
    ax.set_ylabel(f"Disabled core columns at Final Cold ({unit})")
    ax.grid(False)
    ax.set_title(title, loc="left", fontsize=11)
    return fig



# ── 14. what-if regrade (from whatif_regrade.py outputs) ─────────────────────
def whatif_summary():
    """Read the what-if regrade outputs (run studies/final_warm/whatif_regrade.py first); None if absent."""
    f_sel, f_ch, f_y = (OUTPUT / f for f in ("whatif_selection.csv", "whatif_changed_modules.csv", "whatif_yield.csv"))
    if not all(f.exists() for f in (f_sel, f_ch, f_y)):
        return None
    sel = pd.read_csv(f_sel)
    ch, y = pd.read_csv(f_ch), pd.read_csv(f_y)
    sel_t = sel.copy()
    sel_t["Modules"] = sel_t["Modules"].map("{:,}".format)
    for c in ("Baseline", "A", "B"):
        sel_t[c] = sel_t[c].map("{:.1f}".format)
    for c in ("A net", "B net"):
        sel_t[c] = sel_t[c].map("{:+d}".format)
    order = ["FW-only failure, FC passes", "FC cold leakage > 0.2 (new cold cut)",
             "LP mode fails at IW (graded there instead of FW)",
             "IW IV failed (graded in place of the FW IV)",
             "IW run broken: chip not responding (> 20k failing pixels)", "IW run broken: data link 2-to-1 failing",
             "IW run broken: chip unpowered (most config tests off)", "IW tuned to another ToT target",
             "IW value just outside a narrow cut"]
    rows = []
    for chg, sign in (("gained", "+"), ("lost", "−")):
        for c in order:
            g = ch[(ch.Change == chg) & (ch.Cause == c)]
            if len(g):
                n = {s: int((g.Scenario == s).sum()) for s in "AB"}
                later = g[g["IW value normal at FW and FC"] == "yes"].Scenario.value_counts().to_dict()
                rows.append({"Change": f"{sign} {chg}", "Cause": c, "A": n["A"], "B": n["B"],
                             "Failing IW value normal at FW and FC": ", ".join(
                                 f"{s} {later[s]}/{n[s]}" for s in "AB" if later.get(s)) if c.startswith(("IW", "LP"))
                             else "—"})
    net = {s: int((ch[ch.Scenario == s].Change == "gained").sum() - (ch[ch.Scenario == s].Change == "lost").sum())
           for s in "AB"}
    rows.append({"Change": "**net**", "Cause": "", "A": f"**{net['A']:+d}**", "B": f"**{net['B']:+d}**",
                 "Failing IW value normal at FW and FC": ""})
    lo = lambda s, c: int(((ch.Scenario == s) & (ch.Change == "lost") & ch.Cause.str.startswith(c)).sum())
    yv = lambda s, tier: float(y[(y.Scenario == s) & (y.Tier == tier)]["Δ (pp)"].iloc[0])
    iin = re.search(r"([\d.]+) A", sel.Selection.iloc[1])
    return {"sel": sel_t, "causes": pd.DataFrame(rows), "iin": iin.group(1) if iin else "6.25",
            "A_net": net["A"], "B_net": net["B"], "A_dpp": yv("A", "loadable"), "B_dpp": yv("B", "loadable"),
            "A_green": yv("A", "green"), "A_lp": lo("A", "LP mode"), "B_iwiv": lo("B", "IW IV failed"),
            "B_broken": lo("B", "IW run broken"), "B_narrow": lo("B", "IW value just"), "B_tot": lo("B", "IW tuned"),
            "B_iw": lo("B", "IW"), "A_net_all": int(sel["A net"].iloc[0]), "B_net_all": int(sel["B net"].iloc[0]),
            "A_cold": lo("A", "FC cold leakage"), "B_cold": lo("B", "FC cold leakage"),
            "A_gain_iv": int(((ch.Scenario == "A") & (ch.Change == "gained")
                              & ch["Baseline FW failures"].fillna("").str.contains("IV")).sum()),
            "A_gain_iv_notest": _fw_iv_notest(ch[(ch.Scenario == "A") & (ch.Change == "gained")
                                                 & ch["Baseline FW failures"].fillna("").str.contains("IV")].Serial)}


def _fw_iv_notest(serials) -> int:
    """How many of these modules have no FW IV test (export code 0/2), from fw_iv_procedure's metrics."""
    f = OUTPUT / "iv_procedure" / "module_iv_metrics.csv"
    if not f.exists():
        return 0
    m = pd.read_csv(f, usecols=["sn", "FW_code"]).set_index("sn")["FW_code"]
    return int(m.reindex(list(serials)).isin([0, 2]).sum())


# ── note ──────────────────────────────────────────────────────────────────────
def write_note(R, counts, data_date):
    N = NUM
    s3, s4 = R[3], R[4]
    cls = s4["classes"]
    fam = s3["fam"].sort_values("FC only", ascending=False)
    fc_top = ", ".join(f"{i} ({v})" for i, v in fam["FC only"].head(4).items())
    L = []
    a = L.append
    a("# The case for dropping Final Warm\n")
    a(f"Data: export and graded parquet of {data_date}. Generated by `studies/final_warm/final_warm_case.py` "
      f"on {pd.Timestamp.now():%Y-%m-%d}; every number below is computed by that script. Tables and figures are in "
      f"`output/final_warm/`.\n")
    a("## Proposal\n")
    a("- **Drop every Final Warm (FW) test:** config tests (ADC, analog readback, SLDO, VCAL, injection capacitance, "
      "LP mode, data transmission), minimum health, tuning and pixel failure analysis.")
    a("- **Keep one shortened warm IV after thermal cycling**, only for modules with no warm IV after parylene.\n")
    a("## Summary\n")
    a(f"- **Cost.** A full FW is a median {N['cost_full']:.0f} min of measurement per module "
      f"(reduced FW {N['cost_reduced']:.0f} min), before setup. Three sites ({N['reduced_sites']}) already run a reduced FW.")
    a(f"- **Final Cold (FC) catches what FW catches.** Of {N['fwfc_n']:,} same-version modules, FW fails "
      f"{N['fw_fail']}; FC also fails {N['both_fail']} of them ({pct(N['both_fail'], N['fw_fail'])}) and "
      f"{N['fc_only']} more that FW passes. FW alone rejects {N['fw_only']} ({pct(N['fw_only'], N['fwfc_n'])}): "
      f"{cls.get('Already failing at Initial Warm', 0)} already failed at Initial Warm (IW), "
      f"{cls.get('Chip data missing at Final Cold (graded as missing data)', 0)} have a chip missing at FC (still graded "
      f"as failing), {cls.get('New warm IV failure', 0)} are new IV failures, and the rest are one-off problems "
      "at the FW run.")
    a(f"- **FC is a valid reference for the pixel failure analysis.** Per chip ({N['pfa_ref_chips']:,} chips), FC "
      f"fails {int(N['pfa_ref_ct'].loc['Fail FW', 'Fail FC'])} of the {int(N['pfa_ref_ct'].loc['Fail FW'].sum())} chips "
      f"that fail at FW and {int(N['pfa_ref_ct'].loc['Pass FW', 'Fail FC'])} more. FC reads "
      f"{N['pfa_ref_dfail']:+.0f} failing pixels per chip (median) above FW, so it is the stricter of the two; the "
      f"{int(N['pfa_ref_ct'].loc['Fail FW', 'Pass FC'])} FW-only chips are a bad or missing FW tune, a whole chip "
      "lost at FW, a disconnected over-count at FW, or a core column disabled at FW but not at FC.")
    a(f"- **FW as the only gate is rare.** {N['gate_first']} modules were removed with FW as the first failure and "
      f"no FC ({N['gate_first_iv']} IV, {N['gate_first_el']} electrical), out of {N['gate_tested']:,} tested at FW.")
    a(f"- **The FW tune is not needed.** FW minimum health runs before the retune, so on the "
      f"{100 * N['mode_share'].get(MHT_MODES[0], 0):.0f}% of chips that still carry an earlier tune it measures that "
      f"tune: {100 * N['tune_win_old']:.0f}% of chips are still inside the tuning cuts after a median "
      f"{N['tune_days']:.0f} days ({N['tune_chips']:,} chips, threshold {N['tune_old_thr']['median']:+.1f} e), and "
      f"minimum health verdicts change on {N['tune_flips']} chips. The same holds at a different site and after a "
      "Post-Parylene tuning; the two exceptions (IW tunes from YARR v1.5.2, and one site pair before Oct 2026) are "
      "common offsets of about −100 e. FC retunes from scratch.")
    a(f"- **The warm IV is the one FW test that acts as a gate.** Of {N['iv_n']:,} modules with a FW and an FC IV, "
      f"FW fails {N['iv_fw_fail']} and FC catches {N['iv_both']}; of the {N['iv_only']} FW-only, "
      f"{N['iv_only_earlier']} failed an earlier warm IV. Another {N['iv_nofc']} fail the FW IV with no FC IV, "
      f"{N['iv_nofc_hr']} of them at HR, which runs no warm IV after parylene. Hence the proposal keeps it "
      f"where no post-parylene IV exists ({pct(N['cov_none'], N['cov_n'])} of recent modules).")
    a(f"- **Grading must change with the procedure.** Without FW, the grading silently grades IW values in place of "
      f"FW, and a missing FW IV counts as an IV failure (section 12).")
    wi = whatif_summary()
    if wi:
        a(f"- **What-if regrade (section 14).** With FINAL_WARM removed from the criteria (FC the only electrical "
          f"gate, LP mode at IW), loadable yield changes by {wi['A_dpp']:+.1f} pp (net {wi['A_net']:+d} modules) on "
          f"modules with matched powering and trims. Grading IW in place of FW instead costs {-wi['B_net']} modules, "
          "all from IW runs that were repeated or fixed before FW.")
    a("")

    a("## Base sample and definitions\n")
    a(f"Base sample **S0 = production quads**: graded by module-grading (which keeps `MODULE.isProduction_all`), "
      f"quad module type, outer-system quads only (serial `20UPGM2`; the {N['n_thin_dropped']} thin L1 quads `20UPIM1` are left out), BM batch not in `metadata/excluded_bm_batches.json`, not NOTCONSIDEREDINYIELDS; all stages, "
      f"stuck included. This is `itkprod.grading.load_quads()[1]`. Each section adds only the cuts it needs; they are "
      "listed under the section heading (all of them also in `00_selections.csv`).\n")
    a(md_table(pd.DataFrame(list(counts.items()), columns=["Sample", "Modules"]), index=False) + "\n")
    a("Definitions:")
    a("- **Pass / fail at a stage:** no out-of-range cut at that stage in the loosest electrical grading path "
      "(`GRADING.FAILURE.electrical.yellow_electrical_and_modules_with_cc`). Missing data is ignored here "
      "(the grading fails it separately, see C3). IV export codes 0 / 2 mean no test.")
    a("- **Same versions:** pixel failure analysis and tuning YARR versions (git-describe, `-dirty` stripped), plus the "
      "E_SUMMARY and pixel failure analysis analysis versions, equal at both stages.")
    a("- **IW checks of FW failures:** the FW cut ranges applied to the raw IW values of the same chips. The grading "
      "has no IW cuts.\n")
    a("\\newpage\n")

    a("## 1. What Final Warm costs\n")
    a("\n".join(f"![]({f})" for f in R[1]["figs"]) + "\n")
    a(_test_table(R[1]["table"], N) + "\n")
    a(f"- The FW IV sweep takes a median {N['iv_median']:.0f} min, from {N['iv_fast']:.0f} min ({N['iv_fast_site']}) to "
      f"{N['iv_slow']:.0f} min ({N['iv_slow_site']}), mostly from the wait per point. ")
    a(f"- Total FW measurement time per module ranges from a median {N['tot_fast']:.0f} min ({N['tot_fast_site']}) to "
      f"{N['tot_slow']:.0f} min ({N['tot_slow_site']}). Among full-FW sites the spread comes mostly from the config tests: "
      f"SLDO alone takes a median {N['sldo_fast']:.0f} min at {N['sldo_fast_site']} and {N['sldo_slow']:.0f} min at "
      f"{N['sldo_slow_site']}. The YARR scans (minimum health, tuning, pixel failure analysis) take similar times everywhere.")
    for site, (m, n) in N["iv_est"].items():
        a(f"- {site} uploads no IV time points and a fixed 600 s IV duration, so its IV sweep is estimated from its "
          f"{n} timed IVs at any stage (median {m:.1f} min) and drawn hatched.")
    ss = N["sess"]
    a(f"- **Time on the stand** (last figure): the first-to-last-test span of a module's FW session, measurable at "
      f"{len(ss)} sites. The IV and config-test times are local wall time labelled UTC at "
      f"{', '.join(N['sess_local'])} (in some months only), while the YARR scans are true UTC; they are read as local "
      f"time in the site's zone wherever that lines them up with the YARR scans (median gap between the IV / "
      f"config-test block and the YARR block, in either order, within ±{CLOCK_TOL_MIN} min, per site and month; "
      f"`01_fw_clock_check_by_site_month.csv`). The median session runs from "
      f"{ss['session'].min():.0f} min ({ss['session'].idxmin()}) to {ss['session'].max():.0f} min "
      f"({ss['session'].idxmax()}); pauses between tests add "
      f"{(ss['session'] - ss['busy']).min():.0f}–{(ss['session'] - ss['busy']).max():.0f} min to the test time. "
      + (f"Not measurable: {', '.join(N['sess_excl'])} (neither reading lines the clocks up). " if N['sess_excl'] else "")
      + f"Mounting, cooling / warming and connecting "
      f"before the first test are not in the data at any site.")
    lt = N["loads"]
    multi = lt[lt["modules_per_load_median"] > 1]
    a(f"- **Shared stand loads** (last figure). At {len(multi)} of these {len(lt)} sites the FW sessions of several "
      f"modules overlap (multi-module box or parallel stands): median {multi['modules_per_load_median'].min():.0f}–"
      f"{multi['modules_per_load_median'].max():.0f} modules per load. Shared over the load, the stand time per "
      f"module is {lt['stand_min_per_module_median'].min():.0f}–{lt['stand_min_per_module_median'].max():.0f} min. "
      f"The changeover from the end of a load to the next test session at the site (any stage, within "
      f"{CHANGEOVER_MAX_H} h) is a median {lt['changeover_median_min'].min():.0f}–"
      f"{lt['changeover_median_min'].max():.0f} min (`01_fw_stand_loads_by_site.csv`). Most of these gaps "
      f"({N['co_cool']} of {N['co_n']}, median {N['co_cool_med']:.0f} min) are the same modules going straight on to "
      f"Final Cold, i.e. the cool-down, which is needed with or without Final Warm. A swap to another module "
      f"({N['co_n'] - N['co_cool']}, median {N['co_swap_med']:.0f} min) is common only at Siegen. Gaps are upper limits: "
      f"they also contain any idle time of the stand.\n")
    a("## 2. Three sites already run a reduced Final Warm\n")
    a(f"![Reduced Final Warm adoption]({R[2]['fig']})\n")
    a(md_table(R[2]["table"]) + "\n")
    a(f"- {N['reduced_total']:,} FW records since Jul 2025 skip SLDO and most config tests.\n")
    a("\\newpage\n")

    a("## 3. Electrical tests: Final Cold catches what Final Warm catches\n")
    a(f"![Failing families FW vs FC]({R[3]['fig']})\n")
    a(f"![Exclusive failures FW vs FC]({R[3]['fig_ex']})\n")
    a("- Left: every failing family of a module counts (a module can be in several bars). Right: each failing module "
      "counts once, under its highest-priority failing family at FW or FC (grading priority: IV, analog readback, "
      "SLDO, data transmission, ADC, VCAL, injection capacitance, LP mode, minimum health, tuning, pixel failure "
      "analysis, core columns, bad pixels); the colour says whether that family fails at FW only, both, or FC only. "
      "LP mode has no FC criterion, so it is always FW only.\n")
    a(f"Same-version modules (n = {N['fwfc_n']:,}):\n")
    a(md_table(s3["same"]) + "\n")
    a(f"- **FC is the stricter test.** It catches {N['both_fail']} of {N['fw_fail']} FW failures "
      f"({pct(N['both_fail'], N['fw_fail'])}) and finds {N['fc_only']} more, mostly {fc_top}.")
    a(f"- **Both stages fail on the same things.** Of the modules failing both, {100 * N['share_fam']:.0f}% share a "
      f"failing test family, and for {100 * N['subset_fam']:.0f}% every FW family also fails at FC.")
    a(f"- **LP mode is graded at FW only** (no FC criterion), so all its failures count as \"FW only\". "
      f"{N['lp_n']} modules fail LP mode at FW, but only {N['lp_only']} of them pass every FC cut; the others are "
      f"rejected at FC anyway. Applying the FW LP cuts to IW, {N['lp_iw_fail']} of the {N['lp_iw_eval']} with IW LP "
      "data also fail there, so the IW fallback would catch only part of them. LP mode at FC would close this (C6).")
    a(f"- **Robustness:** without the version cut ({N['fwfc_all']:,} modules) FW alone rejects "
      f"{N['fw_only_all']} of {N['fw_fail_all']} FW failures; with different versions at FW and FC, "
      f"{N['fw_only_diff']} of {N['n_diff']}. Version changes add warm/cold differences that are not real.\n")
    p3 = R["3b"]
    sm, ct, lst = p3["summary"], p3["crosstab"], p3["fw_only"]
    fp, sc = sm.loc["Failing pixels"], sm.loc["Failing pixels, chips with the same disabled core columns"]
    cz = N["pfa_ref_causes"]
    a("### 3b. Final Cold as the reference for the pixel failure analysis\n")
    a("Without FW, the pixel failure analysis (PFA) of a module is graded at FC only. This compares the two per chip, "
      f"on the same-version modules above ({N['pfa_ref_chips']:,} chips of {N['pfa_ref_mods']:,} modules with a PFA "
      f"result at both stages; FC typically runs the same day or the day after FW, median "
      f"{N['pfa_ref_days']:.0f} days). Both stages retune just before the PFA, so this compares a fresh warm tune with "
      "a fresh cold tune.\n")
    a(f"![PFA FW vs FC per chip]({p3['fig']})\n")
    a("Chip-level PFA verdict (fails if any of failing / electrically failed / disconnected pixels > "
      f"{PFA_CUT}):\n")
    a(md_table(ct) + "\n")
    f0 = lambda v, fmt="{:,.0f}": "" if pd.isna(v) else fmt.format(v)
    show = pd.DataFrame({
        "Chips": sm["Chips"].map(f0).values,
        "Median FW / FC": [f"{f0(x)} / {f0(y)}" if pd.notna(x) else "" for x, y in zip(sm["FW median"], sm["FC median"])],
        "FC − FW: median [10–90%]": [f"{f0(m, '{:+.0f}')} [{f0(lo, '{:+.0f}')}, {f0(hi, '{:+.0f}')}]" if pd.notna(m) else ""
                                     for m, lo, hi in zip(sm["Δ FC − FW median"], sm["Δ p10"], sm["Δ p90"])],
        f"Within ±{PFA_AGREE}": sm[f"Agree within ±{PFA_AGREE} (%)"].map(lambda v: f0(v, "{:.0f}%")).values,
        "Fail both / FW only / FC only": [f"{f0(x)} / {f0(y)} / {f0(z)}" if pd.notna(x) else ""
                                          for x, y, z in zip(sm["Fail both"], sm["Fail FW only"], sm["Fail FC only"])]},
        index=sm.index.str.replace("Failing pixels, chips with the same disabled core columns",
                                   "Failing pixels, same disabled core columns")
        .str.replace("Pixel failure analysis verdict (3 graded counts)", "PFA verdict (any of the 3 graded counts)"))
    show.index.name = "Per chip"
    a(md_table(show) + "\n")
    a(f"- **FC catches the PFA failures.** {int(ct.loc['Fail FW', 'Fail FC'])} of the "
      f"{int(ct.loc['Fail FW'].sum())} chips failing at FW also fail at FC "
      f"({pct(int(ct.loc['Fail FW', 'Fail FC']), int(ct.loc['Fail FW'].sum()))}), and FC fails "
      f"{int(ct.loc['Pass FW', 'Fail FC'])} chips that pass at FW.")
    a(f"- **FC is the stricter count, by a small and stable offset.** FC reads a median {fp['Δ FC − FW median']:+.0f} "
      f"failing pixels per chip more than FW (10–90% {fp['Δ p10']:+.0f} to {fp['Δ p90']:+.0f}), mostly electrically "
      f"failed and tuning-bad pixels; disconnected pixels agree (median {sm.loc['Disconnected', 'Δ FC − FW median']:+.0f}). "
      f"{fp[f'Agree within ±{PFA_AGREE} (%)']:.0f}% of chips agree within ±{PFA_AGREE} pixels "
      f"(out of {PFA_CUT} allowed), and only {fp['FC lower (%)']:.0f}% read more than {PFA_AGREE} lower at FC.")
    a(f"- **The horizontal band at ~3,000 pixels is core columns.** {N['pfa_ref_cc_more']} chips have more core columns "
      f"disabled at FC than at FW, {N['pfa_ref_cc_less']} fewer (one core column = {CC_PIXELS:,} pixels). On the "
      f"{int(sc['Chips']):,} chips with the same disabled core columns, the offset is {sc['Δ FC − FW median']:+.0f} "
      f"(10–90% {sc['Δ p10']:+.0f} to {sc['Δ p90']:+.0f}). Core columns are graded separately (section 13).")
    a(f"- **The {len(lst)} FW-only chips ({N['pfa_ref_fwonly_mods']} modules) are FW-run problems, not damage FC misses:** "
      + "; ".join(f"{v} {k[0].lower() + k[1:]}" for k, v in cz.items()) + ". The bad tunes and lost chips are "
      "set-up problems of the FW run (all at HR), the core-column cases are masks set differently in the two runs, "
      "and the marginal chip already failed at IW (section 4). List: `03b_pfa_fw_only_chips.csv`.\n")
    a("## 4. The FW-only failures, checked against Initial Warm\n")
    a(md_table(cls.rename("Modules").to_frame()) + "\n")
    a("<!-- table -->")
    a(md_table(s4["table"][["Serial", "FW site", "Batch", "Now", "Families failed at FW", "First FW failure",
                            "IW (FW cuts)", "Class"]], index=False) + "\n")
    a("- *Already failing at IW*: FW repeats an IW result that FC (cold) passes, e.g. a warm-only SLDO shunt current "
      "against one shared cut. Without FW, the IW value is still graded (section 12).")
    a("- *Chip data missing at FC*: the grading fails these at FC as missing data (C3), so they are not accepted.")
    a("- *New at FW*: normal at IW and FC. Typically a chip unread or unpowered, or a marginal value: setup problems "
      "of the FW run rather than module damage.\n")
    a("\\newpage\n")

    a("## 5. Final Warm as the only gate\n")
    a("Yield-denominator modules that fail FW and have no FC record:\n")
    a(md_table(R[5]["table"]) + "\n")
    a(f"- {N['gate_first']} modules ({pct(N['gate_first'], N['gate_tested'])} of {N['gate_tested']:,} tested at FW) "
      f"were removed with FW as the first failure: {N['gate_first_iv']} on the warm IV, {N['gate_first_el']} electrical. "
      "Without FW they would go to FC; given section 3 most would fail there, at the cost of one cold test each.")
    a("Removed with FW as the first failure (C2):\n")
    a(md_table(R[5]["first_table"], index=False) + "\n")
    a(f"- {N['gate_complete']} modules are Complete / loaded with a failed FW and no FC record "
      f"({', '.join(f'{k} {v}' for k, v in N['gate_complete_sites'].items())}): see C8. List: `05_fw_fail_no_fc.csv`.\n")
    a("## 6. Tuning at Final Warm is not needed\n")
    T6, rb, ms = R[6], N["tune_rob"], N["mode_share"]
    main = rb["Same site, same YARR (main sample)"]
    xs = rb.get("Different site, YARR v1.5.3+")
    ppw = rb.get("After a Post-Parylene tuning (vs that tune)")
    ref = rb["A fresh FW retune vs the IW tune"]
    a("**The question.** A warm and a cold tune are saved separately; warm tests use the warm tune. Without FW, a "
      "module's warm tune stays the last one made before FW (Initial Warm, or Post-Parylene Warm where the site tunes "
      "there); FC makes the cold tune from scratch. That warm tune is the one a warm loading test would use. Does it still hold after parylene, thermal cycling, about two months, and possibly a move to "
      "another site?\n")
    a("**The measurement.** FW minimum health runs *before* the FW retune (test order; its timestamp precedes the "
      "FW pixel failure analysis in 99% of chips). When the module's config still holds the earlier tune, minimum "
      "health therefore measures that tune as it is at FW. Not every site keeps the tune loaded, and the threshold "
      "spread tells which config was used (~40 e on a tune, ~300 e on default trims):\n")
    a(f"![]({T6['figs']['modes']})\n![]({T6['figs']['spread']})\n")
    md17 = ", ".join(f"{k} {100 * v:.0f}%" for k, v in N["mode17_sites"].items())
    dq = N["mode_def_q"]
    a(f"- **{100 * ms.get(MHT_MODES[0], 0):.0f}% of FW chips run minimum health on an earlier tune.** "
      "Only these measure how a tune holds, and only these are used below.")
    a(f"- **{100 * ms.get(MHT_MODES[2], 0):.0f}% run on the default config, with no tune at all.** They read "
      f"{N['mode_def_vs_iw']['median']:+.0f} e from the same chips' IW minimum health (which also runs on the "
      f"default config), so they repeat IW. This is recent and growing: "
      f"{', '.join(f'{k} {100 * v:.0f}%' for k, v in list(dq.items())[-4:])} of FW chips.")
    a(f"- **{100 * ms.get(MHT_MODES[1], 0):.0f}% run on default trims at ~{round(N['mode17_fw'], -2):.0f} e** ({md17}), on "
      f"modules that read ~{round(N['mode17_iw'], -1):.0f} e at IW: a site procedure, possibly the global threshold set from "
      "the tune with the pixel trims left at default (not established).\n")
    a("**Summary.** Each row is a set of chips whose FW minimum health ran on an earlier tune (or, for the "
      "references, a fresh retune and no tune at all). Δ = FW minimum health − the earlier tune, per chip. Tuning "
      f"cuts: threshold {TUNE_WIN[0]}–{TUNE_WIN[1]} e and spread ≤ {TUNE_SIG} e; minimum health cuts: bad analog and "
      "failed fits ≤ 7,680, high-ENC ≤ 1,536 pixels per chip (`06_tune_holds_summary.csv`):\n")
    a(md_table(N["tune_summary"].drop(columns="Kind"), index=False) + "\n")
    a(f"**Result: the tune still passes the grading's own tuning cuts.** Main sample: same site and YARR at IW and FW, "
      f"no Post-Parylene tuning, {main['Chips']:,} chips, median {N['tune_days']:.0f} days between IW and FW:\n")
    a(f"![]({T6['figs']['2d']})\n")
    t2 = N["t2d"]
    a(f"- **Top row, a previous tune:** each chip's FW minimum health lies on the diagonal of its IW tuning, inside "
      f"the grading cut: threshold {t2['tuned_MEAN']['median']:+.0f} e (10–90% {t2['tuned_MEAN']['p10']:+.0f} to "
      f"{t2['tuned_MEAN']['p90']:+.0f} e), spread {t2['tuned_SIGMA']['median']:+.0f} e. The tune carries over "
      "chip by chip.")
    bd = {k: v for k, v in N["t2d_bands"].items() if not k.startswith("_")}
    sm = N["t2d_bands"]["_same"]
    (l1, b1), (l2, b2), (l3, b3) = bd.items()
    a(f"- **Bottom row, no tune: the untuned chip has not changed either.** Where both stages ran minimum health on "
      f"the default config (band 1, |FW − IW| ≤ 150 e: {b1['n']:,} chips on {sm['modules']} modules, median "
      f"{sm['days']:.0f} days apart; "
      f"{b1['routes']}), FW repeats IW chip by chip: threshold {sm['thr']['median']:+.0f} e (10–90% "
      f"{sm['thr']['p10']:+.0f} to {sm['thr']['p90']:+.0f} e), spread {sm['sig']['median']:+.0f} e "
      f"({sm['sig']['p10']:+.0f} to {sm['sig']['p90']:+.0f} e), noise {sm['noise']['median']:+.1f} e "
      f"({sm['noise']['p10']:+.1f} to {sm['noise']['p90']:+.1f} e), well inside the band cut. Parylene, thermal "
      f"cycling, {sm['days']:.0f} days and, for some, a move to another site leave the bare chip's threshold response where it was, which is why a tune made at IW still applies at FW: "
      "independent of the top row, because no tune is involved.")
    a(f"\n![]({T6['figs']['same_cfg']})\n")
    a(f"- Bands 2 and 3 are a config difference, not a chip change: they are probably one procedure that puts the "
      f"default-trim threshold at ~1700 e, seen at FW (2; {b2['n']:,} chips: {b2['routes']}) or at IW (3; "
      f"{b3['n']:,} chips: {b3['routes']}); how it is done is not established. Their spread still repeats IW "
      f"({t2['untuned_SIGMA']['median']:+.0f} e over all {t2['untuned_MEAN']['n']:,} chips in the bottom row).")
    a(f"- The top row's x values all sit at the tuning target (~1500 e, by construction), so its information is "
      "the vertical spread: how far each chip has moved from its tune, which the next figure compares with the cut.\n")
    a(f"![]({T6['figs']['holds']})\n")
    a(f"- {100 * N['tune_win_old']:.1f}% of chips are still inside the {TUNE_WIN[0]}–{TUNE_WIN[1]} e threshold cut "
      f"and {100 * N['tune_sig_old_ok']:.1f}% inside the 0–{TUNE_SIG} e spread cut. The threshold moves by "
      f"{main['Δ threshold median (e)']:+.1f} e (10–90%: {main['Δ threshold 10%']:+.0f} to "
      f"{main['Δ threshold 90%']:+.0f} e), small against the ±{(TUNE_WIN[1] - TUNE_WIN[0]) / 2:.0f} e cut; the "
      f"spread grows by {main['Δ spread median (e)']:+.1f} e.")
    a(f"- **Grading verdicts barely change** ({N['tune_flips']} chip verdicts out of {N['tune_n']:,} chips × 3 "
      "minimum health cuts), and the FW retune does not change the pixel failure analysis:\n")
    a(md_table(T6["impact"], index=False) + "\n")
    rt = T6["robust"].copy()
    rt["Δ threshold (e), median [10–90%]"] = [f"{m:+.1f} [{l:+.0f}, {h:+.0f}]" for m, l, h in zip(
        rt["Δ threshold median (e)"], rt["Δ threshold 10%"], rt["Δ threshold 90%"])]
    rt["Δ spread (e), median [90%]"] = [f"{m:+.1f} [{h:+.0f}]" for m, h in zip(rt["Δ spread median (e)"],
                                                                               rt["Δ spread 90%"])]
    inside = f"Inside {TUNE_WIN[0]}–{TUNE_WIN[1]} e"
    rt[inside] = rt[inside].map(lambda v: f"{100 * v:.0f}%")
    a("**It holds in every case we can test.** Δ = FW minimum health on the earlier tune − that tune, per chip; "
      f"all rows with FW minimum health spread < {MHT_TRIM_SIGMA} e (site × YARR detail: `06_tune_by_site_yarr.csv`):\n")
    a(f"![]({T6['figs']['robust']})\n")
    a(md_table(rt[["Kind", "Case", "Chips", "Modules", "Δ threshold (e), median [10–90%]", "Δ spread (e), median [90%]",
                   inside]], index=False) + "\n")
    if xs:
        a(f"- **At a different site** the shift is the same as at the same site: {xs['Δ threshold median (e)']:+.1f} e "
          f"({xs['Chips']:,} chips). The exact YARR version does not matter from v1.5.3 on.")
    if ppw:
        a(f"- **After a Post-Parylene tuning**, minimum health reads {ppw['Δ threshold median (e)']:+.1f} e from that "
          f"tune ({ppw['Chips']:,} chips; 10–90% {ppw['Δ threshold 10%']:+.0f} to {ppw['Δ threshold 90%']:+.0f} e).")
    ra = T6["robust_all"]
    mr = ra[ra.Case == "Same site, same YARR (main sample)"].set_index("Quantity")
    nt = ra[ra.Case.str.startswith("No tune")].set_index("Quantity")
    cnt = [qn for qn in mr.index if qn.endswith("at FW")]
    a(f"\n![]({T6['figs']['robust_all']})\n")
    a(f"- **The other minimum health quantities agree** (figure above; `06_tune_robustness_all.csv`). On the earlier "
      f"tune the spread grows by {mr.loc['Δ threshold spread (e)', 'median']:+.1f} e and the noise changes by "
      f"{mr.loc['Δ noise (e)', 'median']:+.1f} e. The pixel counts stay far below their cuts: "
      + ", ".join(f"{(lambda x: x[0].lower() + x[1:])(qn.replace(' at FW', ''))} median {mr.loc[qn, 'median']:.0f} (pass "
                  f"{100 * mr.loc[qn, 'pass']:.1f}%)" for qn in cnt)
      + f", as low as or lower than without a tune (failed fits {nt.loc[cnt[1], 'median']:.0f} on the default "
      "config). The two exceptions also shift the noise (by about −4 to −5 e) and, for v1.5.2, the spread "
      f"(+{ra[(ra.Case.str.startswith('IW tune from')) & (ra.Quantity == 'Δ threshold spread (e)')]['median'].iloc[0]:.0f} e), "
      "but their pixel counts look like everyone else's.")
    a(f"- For scale, a fresh retune lands {ref['Δ threshold median (e)']:+.1f} e from the IW tune "
      f"({ref['Δ threshold 10%']:+.0f} to {ref['Δ threshold 90%']:+.0f} e): every tune hits the same target, so "
      "the threshold value cannot tell *which* earlier warm tune was loaded (IW, Post-Parylene Warm, or a previous FW "
      "attempt: the export keeps only the last FW record). That it was the saved warm tune from before this FW follows "
      "from the test order.")
    a("- **Two exceptions, both a common offset rather than a degraded tune:** IW tunes made with YARR v1.5.2 read "
      "about −100 e when measured with a later version, even at the same site (hypothesis: a tuning or calibration "
      f"change in v1.5.3); and {N['tune_route']} read about −90 e until Oct 2026 and about 0 e since (hypothesis: a "
      "change in the FW setup or procedure). Even so, "
      f"{100 * rb['IW tune from YARR v1.5.2, read with a later YARR']['Inside 1350–1650 e']:.0f}% and "
      f"{100 * [v for k_, v in rb.items() if k_.endswith('before Oct 2026 (YARR not recorded)')][0]['Inside 1350–1650 e']:.0f}% "
      "of these chips stay inside the threshold cut. Both are identifiable from the YARR version, site and date, and "
      "FC retunes in any case.\n")
    a("**Conclusion.** The FW retune repairs nothing that a test downstream needs: the earlier tune is still inside "
      "the tuning cuts at FW, at the same or at another site. FC retunes from scratch, and the FW tune is used only "
      "by the FW pixel failure analysis and by the loading sites (section 7). On the default config the untuned chip "
      "itself reads the same at FW as at IW, so there is no chip change for a retune to follow. FW minimum health itself adds little: "
      f"{100 * ms.get(MHT_MODES[2], 0):.0f}% of it ({100 * list(dq.values())[-1]:.0f}% in {list(dq)[-1]}) already runs "
      "without a tune and repeats IW.")
    a("")
    a("\\newpage\n")
    a("## 7. Loading sites already use an old tune\n")
    a(f"![Loading transfer]({R[7]['fig']})\n")
    a(md_table(R[7]["t1"].round(1)) + "\n")
    a(md_table(R[7]["t2"].round(1)) + "\n")
    a("**Sample change (documented):** every warm loading-site record in the export is on a pre-production module "
      "(`isProduction_all` False, outside S0), so this section uses all export quads with a loading-site record and "
      "splits them by production status. HR records under the loading stages are module-site tests and are dropped.\n")
    a(f"- **Production loading has no warm test yet.** The {N['load_prod_cold']} production modules tested at a "
      f"loading site ({N['load_prod_sites']}) have only a cold record ({N['load_prod_runs']}); {N['load_prod_warm']} "
      "have a warm one, so no production loading test is compared with a module-site warm result today.")
    a(f"- **No loading record has a tuning** ({N['load_tuned']} chips with a tuning vs {N['load_mht']:,} with minimum "
      "health). Minimum health already reads a tuned threshold (~1500 e) and pixel failure analysis follows within "
      "~9 min, so loading runs on the config shipped with the module: the warm tune for warm tests and the cold tune "
      "for cold tests (both are saved).")
    a("- With the same YARR, the module-site FW tune reproduces at the (pre-production) warm loading test: threshold "
      f"{R[7]['t2'].loc['FINAL_WARM', 'Δ threshold (e)']:+.1f} e, spread {R[7]['t2'].loc['FINAL_WARM', 'Δ spread (e)']:+.1f} e. "
      "The IW tune, which holds as well (section 6), would serve the same purpose.")
    a("- The cold loading minimum health differs from the module-site FC *tuning* by "
      f"{R[7]['t2'].loc['FINAL_COLD', 'Δ threshold (e)']:+.0f} e, consistent with running cold without a cold "
      "retune. Dropping FW does not change that.\n")
    a("## 8. HR's reduced Final Warm changed nothing\n")
    a("\n".join(f"![]({f})" for f in R[8]["figs"]) + "\n")
    a(md_table(R[8]["table"].round(1)) + "\n")
    a(f"- C7, the tail: of {N['hr_tail_n']} reduced-FW chips with |Δ failing pixels| > 100 and an FC record, "
      f"{N['hr_tail_fc_like_fw']} have an FC count closer to FW than to IW (a real change, seen again cold), and "
      f"{N['hr_tail_up']} increased at FW.\n")
    a("\\newpage\n")

    a("## 9. Final Warm IV vs Final Cold IV\n")
    a(md_table(R[9]["table"]) + "\n")
    a(f"- FW fails {N['iv_fw_fail']} IVs ({pct(N['iv_fw_fail'], N['iv_n'])}); FC also fails {N['iv_both']}. "
      f"{N['iv_only']} fail only at FW, {N['iv_only_earlier']} of which already failed an earlier warm IV.")
    a(f"- {N['iv_nofc']} fail the FW IV with no FC IV ({N['iv_nofc_hr']} at HR); {N['iv_nofc_removed']} are now "
      "Unhappy / Graveyard. Here the warm IV is the gate.")
    a("- List with leakage and breakdown: `09_fw_iv_failures.csv`.\n")
    a("## 10. Who still needs the warm IV\n")
    a(f"![Post-parylene IV coverage]({R[10]['fig']})\n")
    a(f"- Of {N['cov_n']:,} modules with a FW IV since {SINCE_IV:%b %Y}: {N['cov_tc']} already have a warm IV at "
      f"Thermal Cycles, {N['cov_pre']} have one after parylene but before cycling, and **{N['cov_none']} "
      f"({pct(N['cov_none'], N['cov_n'])}) have none**, so for them FW's IV is the only warm sensor check after parylene.")
    a("- IV records per module (assembled since Jan 2026, with an FC IV):\n")
    a(md_table(R[10]["ivn"]) + "\n")
    a("## 11. Damage from thermal cycling (C4)\n")
    a(f"![Thermal cycling IV]({R[11]['fig']})\n")
    a(md_table(R[11]["table"]) + "\n")
    a(f"- Of {N['c4_pass']:,} modules passing a warm IV before cycling, {N['c4_new']} fail the FW IV: {N['c4_list']}. "
      f"Warm leakage after / before cycling: median ratio {N['c4_ratio']:.2f}; > 5× for {N['c4_gt5']} modules, "
      "mostly from near zero.")
    a("- So a warm IV before cycling is almost as good as one after it. Keeping the short warm IV for every module "
      "would close even this gap.\n")
    a("\\newpage\n")
    a("## 12. What the grading does with Final Warm\n")
    a(f"From `../module-grading/examples/criteria` ({N['grading_files']} files with FW criteria):\n")
    a(md_table(R[12]["table"], index=False) + "\n")
    a(f"- With no FW record, every criterion with an `ALTERNATIVE_STAGE` is graded on IW instead; LP mode "
      f"({N['grading_fw_only'] or 'none'}) is graded at FW only, so it would rest on IW alone.")
    a(f"- No fallback: {N['grading_nofallback']}. A missing FW IV is export code 0, which the grading counts as a "
      "failure, so the IV criterion needs an alternative stage (Thermal Cycles / Post-Parylene Warm) or must become "
      "conditional.")
    a("- Derived warm–cold columns in `analysis_columns.json` used by a criterion: "
      + ", ".join(f"`{k}` {'yes' if v else 'no'}" for k, v in N["derived_used"].items()) + ".\n")
    a("## 13. Disabled core columns\n")
    a(f"![Core columns]({R[13]['fig']})\n")
    a(f"Only modules tested with YARR v1.6.5 or later at both FW and FC (the core-column fix), n = {N['cc_new_n']:,}: "
      f"same count at FW and FC for {N['cc_new_equal']:,}, CC at FW only {N['cc_new_only_fw']}, at FC only "
      f"{N['cc_new_only_fc']}, at both {N['cc_new_both']}.\n")
    a(f"![Core columns, YARR v1.6.5+]({R[13]['fig_new']})\n")
    a(f"Per chip (same-version modules, {N['cc_chip_n']:,} chips): same count for {N['cc_chip_equal']:,}, CC at FW only "
      f"{N['cc_chip_only_fw']}, at FC only {N['cc_chip_only_fc']}, at both {N['cc_chip_both']}; with YARR v1.6.5+ "
      f"({N['cc_chip_new_n']:,} chips): same count for {N['cc_chip_new_equal']:,}, FW only {N['cc_chip_new_only_fw']}, "
      f"FC only {N['cc_chip_new_only_fc']}, both {N['cc_chip_new_both']}.\n")
    a(f"![Core columns per chip]({R[13]['fig_chip']})\n![Core columns per chip, YARR v1.6.5+]({R[13]['fig_chip_new']})\n")
    a(md_table(R[13]["table"]) + "\n")
    a(f"- FC finds core columns FW does not {N['cc_only_fc'] / max(N['cc_only_fw'], 1):.0f}× as often as the "
      f"reverse. The {N['cc_only_fw']} FW-only CC modules are blocked from green today; without FW, the IW fallback "
      f"behaves like FW (IW only {N['cc_iw_only']} vs FW only {N['cc_iw_fw_only']} on the same subset).\n")
    a("\\newpage\n")

    wi = whatif_summary()
    if wi:
        a("## 14. What-if regrade: grading without Final Warm\n")
        a("Regrade of the same export with module-grading (`whatif_regrade.py`, full note `whatif_regrade.md`), as a "
          "regrade of modules already tested would run: all FW test data removed, the FW IV included, and the proposed "
          "cold-leakage cut added (an FC IV with raw leakage above 0.2 µA/cm² at Vop fails). Two ways to change the "
          "criteria:\n")
        a("- **A (proposal):** FINAL_WARM removed from every electrical criterion, so FC is the only electrical gate; "
          "LP mode (no FC criterion today) graded at IW; the IV is graded at FC only (no warm IV at all).")
        a("- **B:** every FW criterion graded on the IW values instead (what the grading does today if FW is simply "
          "missing), so the warm IV is the IW IV; FC IV with the cold cut as in A.\n")
        a(f"Sample: modules tested with the same powering and trims, i.e. every chip at {wi['iin']} A nominal input "
          "current and on the current IREF trim at IW (and at FW / FC where measured), with complete IW data. Loadable "
          "yield (%) and net change in loadable modules:\n")
        a(md_table(wi["sel"], index=False) + "\n")
        a("Every change of the loadable verdict in the selected sample, by cause:\n")
        a(md_table(wi["causes"], index=False) + "\n")
        a(f"- **The proposal (A) does not cost yield:** net {wi['A_net']:+d} loadable modules "
          f"({wi['A_dpp']:+.1f} pp; green {wi['A_green']:+.1f} pp). The gains are FW-only failures that FC does not "
          f"confirm (the one-off FW problems of section 4). The losses are {wi['A_cold']} modules failing the new "
          f"cold-leakage cut (all draw high current warm as well, at FW or an earlier warm IV) and {wi['A_lp']} failing "
          f"LP mode at IW (LP mode at FC would decide them). Dropping the warm IV accounts for {wi['A_gain_iv']} of the gains: "
          f"{wi['A_gain_iv_notest']} have no FW IV test (export code 0, graded as an IV failure or as missing today, "
          "see the IV no-test codes) and the rest failed the FW IV but pass the FC IV and the cold cut (for 20UPGM24810853 the FC sweep sits at the noise floor, section on "
          "the IV above).")
        a(f"- **Grading IW in place of FW (B) costs {-wi['B_net']} modules** ({wi['B_dpp']:+.1f} pp). In every one of "
          f"its {wi['B_iw'] - wi['B_iwiv']} IW electrical losses the failing IW value is in range at both FW and FC on the same chip: broken IW "
          f"runs ({wi['B_broken']}: chip not responding, data link failing, chip unpowered), values just outside a "
          f"narrow cut ({wi['B_narrow']}), and IW tuned to another ToT target ({wi['B_tot']}). The IW record is not a "
          "final verdict; sites repeat or fix these before FW. So FINAL_WARM must be removed from the criteria, not "
          f"left to fall back to IW. Grading the IW IV costs {wi['B_iwiv']} more: 20UPGM24210272 failed the IV at IW and "
          "after parylene, passed it at FW and FC (FC raw 0.07 µA/cm², under the cold cut), and failed it again at "
          "loading-site reception (BUW).")
        a(f"- **Without the selection** (full yield denominator) A changes by {wi['A_net_all']:+d} and B by "
          f"{wi['B_net_all']:+d} modules, almost all because IW data is missing (for A, LP mode not run at IW at many "
          "sites; for B, whole IW tests skipped) or was taken at another input current or trim: an artefact of grading "
          "IW, not real failures. LP mode therefore needs an FC criterion rather than the IW fallback.\n")
        a("\\newpage\n")
    a("## Caveats and likely objections\n")
    a("| # | Objection | What the data say | Open check / mitigation |")
    a("|---|---|---|---|")
    obj = [
        ("C1", "Loading sites use the module-site FW tune and FW as their warm reference.",
         f"Production loading has only cold tests so far ({N['load_prod_cold']} modules, {N['load_prod_sites']}), so no "
         "warm reference is in use. Without FW the shipped config carries the IW tune, which holds (section 6); the FW "
         "tune transfers without retuning (section 7).", "Agree with loading to compare with FC (cold) or IW (warm). "
         "Check if loading-site cuts read the module-site FW."),
        ("C2", "FW removes modules before they waste a cold test.",
         f"{N['gate_first']} removals had FW as the first failure ({N['gate_first_el']} electrical).",
         "Inspect the electrical cases (`05_fw_fail_no_fc.csv`): damage or setup? Cost = one cold test each."),
        ("C3", "Without FW, a chip missing at FC could pass.",
         "No: module-grading fails NaN chip values (`mandatory: true` by default); all modules with a chip missing at FC "
         "are non-loadable with `data_unavailable`.", "Resolved."),
        ("C4", "Thermal cycling can damage the sensor after the last warm IV.",
         f"{N['c4_new']} of {N['c4_pass']:,} (section 11).", "Keep the short warm IV for everyone if even this is "
         "unacceptable."),
        ("C5", "A shortened IV may not give the same verdict.",
         f"Sweep time ranges {N['iv_fast']:.0f}–{N['iv_slow']:.0f} min for the same voltage steps (section 1).",
         "Compare fail rates and leakage at fast vs slow sites, or run long and short IVs on ~20 modules at one site."),
        ("C6", "The grading uses FW.", f"Sections 12 and 13. Without FW, IW is graded in its place; the IV has no "
         f"fallback; LP mode is graded at FW only ({N['lp_only']} modules are rejected by LP mode alone).",
         "Edit the criteria: remove FW from the stage lists (do not fall back to IW, section 14), IV fallback, LP mode at FC."),
        ("C7", "HR's reduced FW shows a larger pixel-count tail.", f"Section 8: {N['hr_tail_fc_like_fw']} of "
         f"{N['hr_tail_n']} tail chips look the same at FC.", "If real, FC sees it; no FW needed."),
        ("C8", "Some modules are Complete with no FC.", f"{N['gate_complete']} with a failed FW "
         f"({', '.join(N['gate_complete_sites'])}).", "Ask the sites; if FC becomes the only electrical gate it must "
         "always be uploaded."),
        ("C9", "Warm vs cold comparisons help diagnose cold-only defects.", "FW adds little that IW + FC do not have.",
         "Keep a full FW for a sample (e.g. 1 in 20), or rerun FW only on FC failures."),
        ("C10", "FINAL_WARM is a PDB stage.", "—", "Needs QC coordination and a stage-flow change, or an "
         "'IV only' FW test type."),
        ("C11", "Same-version selection biases to recent, better-understood software.",
         f"Without it FW-only failures are {N['fw_only_all']} of {N['fwfc_all']:,} (section 3), larger but still small; "
         "the extra ones mostly come from version differences.", "—"),
        ("C12", "The export keeps one record per stage.",
         "Retests within a stage are not visible: a FW failure fixed by a retest shows only the retest.",
         "Numbers of FW-only failures are lower bounds on how often FW triggered action."),
        ("C13", "The comparison uses today's (relaxed) grading.",
         "A stricter criteria set could make FW-only failures more frequent.", "Not done here: repeat section 3 on "
         "`data/graded_v1.0.0.parquet` if needed."),
    ]
    for r in obj:
        a("| " + " | ".join(r) + " |")
    a("")
    # selections: under each section heading
    L2 = []
    for line in L:
        L2.append(line)
        m = re.match(r"## (\d+)\. ", line)
        if m:
            rows = [(t, n) for sec, t, n in SEL if sec.split()[0] == m.group(1)]
            if rows:
                L2.append("*Selection:*\n")
                L2 += [f"- {t.strip()}: **{n:,}**" if not t.startswith("  ") else f"  - {t.strip().lstrip('+ ')}: "
                       f"**{n:,}**" for t, n in rows]
                L2.append("")
    out = OUTPUT / "final_warm_case.md"
    out.write_text("\n".join(L2))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--pdf", action="store_true", help="also render the note to HTML + PDF")
    ap.add_argument("--cache", action="store_true",
                    help="reuse cache/final_warm.pkl if newer than both parquets (else rebuild it)")
    args = ap.parse_args()
    os.makedirs(OUTPUT, exist_ok=True)
    pkl = CACHE / "final_warm.pkl"
    fresh = pkl.exists() and pkl.stat().st_mtime > max(os.path.getmtime(F.RAW), os.path.getmtime(F.GRADED))
    D = pd.read_pickle(pkl) if args.cache and fresh else None
    if D is None or "loading" not in D or D.get("raw_cols_requested") != F.raw_columns():   # stale cache
        D = F.load()
        D["raw_cols_requested"] = F.raw_columns()
        if args.cache:
            os.makedirs(CACHE, exist_ok=True)
            pd.to_pickle(D, pkl)
    q, denom = D["q"], D["denom"]
    thick = q.index.str.startswith(OUTER_QUAD_PREFIX)          # drop the thin L1 quads (20UPIM1), keep outer-system
    NUM.update(n_thin_dropped=int((~thick).sum()))
    q, denom = q[thick], denom[thick]
    data_date = pd.Timestamp(os.path.getmtime(F.RAW), unit="s").strftime("%Y-%m-%d")
    global Q_ALL
    Q_ALL = q
    R = {1: sec_cost(q), 2: sec_adoption(q)}
    R[3] = sec_fwfc(q)
    R["3b"] = sec_pfa_ref(R[3]["frame"], R[3]["frame"]["same"])
    R[4] = sec_fw_only(R[3])
    R[5] = sec_gate(q, denom)
    R[6] = sec_tune(q)
    R[7] = sec_loading(D["loading"][D["loading"].index.str.startswith(OUTER_QUAD_PREFIX)])
    R[8] = sec_hr(q)
    R[9] = sec_iv(q)
    R[10] = sec_iv_coverage(q)
    R[11] = sec_c4(q)
    R[12] = sec_grading()
    R[13] = sec_cc(q, R[3])
    note = write_note(R, D["counts"], data_date)
    pd.DataFrame(SEL, columns=["Section", "Selection", "n"]).to_csv(OUTPUT / "00_selections.csv", index=False)
    print(f"Note: {note}")
    if args.pdf:
        subprocess.run([sys.executable, str(ROOT / "studies" / "cluster_report" / "md_to_pdf.py"), str(note)],
                       check=True, env={**os.environ, "PYTHONPATH": str(ROOT / "src")})


if __name__ == "__main__":
    main()
