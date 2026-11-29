"""How long the QC tests themselves take, from the test-level timestamps (quad modules).

Stage timestamps (MODULE.stages) say when a module was signed off, which includes waiting
and bulk sign-off. The test records carry their own measurement times:

Electrical tests (INITIAL_WARM, FINAL_WARM, FINAL_COLD)
  E_SUMMARY.<TEST>_MEASUREMENT_DATE_<1-4> per front-end, IV_MEASURE.MEASUREMENT_DATE.
  The tests use two different clocks. The YARR scans (MIN_HEALTH_TEST, TUNING,
  PIXEL_FAILURE_ANALYSIS) are true UTC; IV and the chip-config tests (ADC_CALIBRATION,
  SLDO, VCAL, ...) are local time labelled +00:00 at some sites (Japan +9 h, USA -5..-7 h,
  Germany/UK +0..2 h). A first-to-last span across both groups is therefore wrong, so
  each group is spanned separately and the two are added:
      active test time = span(IV + config tests) + span(YARR scans)
  Medians use single-day runs (active time < 24 h); the multi-day share (retests spread
  over days) is reported separately.

Thermal cycling (THERMAL_CYCLES.THERMAL_CYCLING)
  MEASUREMENT_DATE = cycling start, date = cycling end at sites that fill both in. The
  recorded duration (date - MEASUREMENT_DATE) is compared with the nominal ramp time from
  the recorded parameters, NUM_CYCLES x 2 x (MAX_TEMP - MIN_TEMP) / CYCLING_SPEED
  (excludes dwell time at the extremes). Records whose start is exactly midnight
  (date-only entry) or whose end is < 5 min after the start carry no duration and are dropped.
  Grouped by the institution that uploaded the test, since conventions differ per site.

Waits between tests (days, test timestamps only)
  TC end -> first FINAL_WARM scan, last FINAL_WARM scan -> first FINAL_COLD scan.

Test capacity per site (last CAPACITY_DAYS days; sites with >= CAPACITY_MIN_RUNS runs)
  Grouped by the institution on the test record (E_SUMMARY / THERMAL_CYCLING institution_code).
  - modules per active day and the daily peak number of modules whose YARR-scan windows
    overlap (90th percentile over active days; runs >= 12 h dropped). Overlapping modules
    count slots, so a multi-module stand counts several times: a floor on parallel capacity.
  - people: distinct uploaders of the IV / E_SUMMARY results and distinct users signing off
    module stages performed at the site (site from MODULE.locations), each also as an
    effective number 1 / sum(share^2). Shared accounts make these a floor on headcount.
  - thermal cycling: modules with an identical start time = one chamber load, and the
    number of distinct MACHINE names (sites cycling in the test setup list one per setup).

Stand usage per site (same window). There is no stand ID on the electrical tests, so:
  - lanes: each run's window is [first YARR scan - span of IV + config tests, last scan]
    (IV and config tests run just before the scans). Runs are packed greedily into lanes,
    each going onto the free lane that finished most recently: exact for one-slot sites,
    a model elsewhere. Gap to the previous run on the lane < SESSION_H = changeover
    (unmount / mount / cool-down); longer gaps are idle time. back-to-back share = fraction
    of gaps that are changeovers.
  - named setups: sites that cycle each module inside its own test setup (median TC load 1,
    >= 3 MACHINE names) identify the stand. Per setup: occupancy = TC start -> last FINAL_WARM /
    FINAL_COLD scan, gap = next module's TC start - previous module's last activity.

Outputs (plots/etests/):
  etest_active_time.png        per cluster x stage: median IV+config and YARR-scan time
  tc_duration_by_institution.png  recorded vs. nominal thermal-cycling duration per site
  test_gaps.png                waits between TC, FINAL_WARM and FINAL_COLD per cluster
  test_capacity.png            per site: modules/day, modules at once, people, TC chamber load
  stand_usage.png              per site: changeover time, back-to-back share, idle gap
and output/etest_active_time.csv, output/tc_duration_by_institution.csv, output/test_gaps.csv,
output/test_capacity.csv, output/stand_lanes.csv, output/named_setups.csv.
"""
import os

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from analyze_stage_durations import BLUE, CLUSTERS, INK, INK_MUTED, ORANGE, _cluster_name
from itkprod.clusters import apply_cern_japan_cluster
from itkprod.components import filter_components, load_data
from itkprod.clusters import map_institution_to_group
from itkprod.plotting import add_data_timestamp
from itkprod.stages import get_stage_institution
from itkprod.paths import DATA, study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

PARQUET = f"{DATA}/df_pixel_modules.parquet"
OUT_DIR = f"{OUTPUT}/etests"
ETEST_STAGES = ['INITIAL_WARM', 'FINAL_WARM', 'FINAL_COLD']
STAGE_LABEL = {'INITIAL_WARM': 'INITIAL WARM', 'FINAL_WARM': 'FINAL WARM', 'FINAL_COLD': 'FINAL COLD'}
YARR_SCANS = ('MIN_HEALTH_TEST', 'TUNING', 'PIXEL_FAILURE_ANALYSIS')
TC = 'MODULE.MODULE/THERMAL_CYCLES.THERMAL_CYCLING.'
MIN_N = 20  # rows with fewer modules are not plotted
GREEN = '#1baf7a'
CAPACITY_DAYS = 180
CAPACITY_MIN_RUNS = 30
SESSION_H = 10  # gap on a lane below this = changeover within a working session


def _ts(frame):
    return frame.apply(pd.to_datetime, utc=True, errors='coerce', format='ISO8601')


def _hours(td):
    return td.dt.total_seconds() / 3600


def _test_columns(names, stage):
    """(IV + config test columns, YARR scan columns) for one electrical-test stage."""
    prefix = f'MODULE.MODULE/{stage}.'
    per_fe = [n for n in names if n.startswith(prefix + 'E_SUMMARY.') and '_MEASUREMENT_DATE_' in n]
    scans = [n for n in per_fe if n.split('.')[-1].startswith(YARR_SCANS)]
    config = [n for n in per_fe if n not in scans] + [n for n in names if n == prefix + 'IV_MEASURE.MEASUREMENT_DATE']
    return config, scans


def etest_times(modules, names):
    """One row per module x stage: active test time split by clock group, plus scan start/end."""
    rows = []
    for stage in ETEST_STAGES:
        config, scans = _test_columns(names, stage)
        prefix = f'MODULE.MODULE/{stage}.'
        meta = [prefix + 'E_SUMMARY.institution_code', prefix + 'E_SUMMARY.user_userIdentity',
                prefix + 'IV_MEASURE.user_userIdentity']
        t = pq.read_table(PARQUET, columns=['MODULE.serialNumber'] + config + scans + meta).to_pandas()
        t = modules.merge(t, on='MODULE.serialNumber')
        C, S = _ts(t[config]), _ts(t[scans])
        r = pd.DataFrame({
            'serialNumber': t['MODULE.serialNumber'], 'cluster': t['MODULE.cluster_code'], 'stage': stage,
            'n_config': C.notna().sum(axis=1), 'n_scan': S.notna().sum(axis=1),
            'config_h': _hours(C.max(axis=1) - C.min(axis=1)),
            'scan_h': _hours(S.max(axis=1) - S.min(axis=1)),
            'scan_start': S.min(axis=1), 'scan_end': S.max(axis=1),
            'institution': t[meta[0]], 'es_user': t[meta[1]], 'iv_user': t[meta[2]],
        })
        r['active_h'] = r['config_h'] + r['scan_h']
        rows.append(r[r['n_scan'] >= 3])  # active-time stats also need n_config >= 3 (see active_time_table)
    return pd.concat(rows, ignore_index=True)


def tc_records(modules):
    cols = ['MEASUREMENT_DATE', 'date', 'NUM_CYCLES', 'CYCLING_SPEED', 'MIN_TEMP', 'MAX_TEMP', 'institution_code',
            'MACHINE']
    t = pq.read_table(PARQUET, columns=['MODULE.serialNumber'] + [TC + c for c in cols]).to_pandas()
    t.columns = [c.replace(TC, '') for c in t.columns]
    t = modules.merge(t, on='MODULE.serialNumber').dropna(subset=['MEASUREMENT_DATE'])
    start, end = _ts(t[['MEASUREMENT_DATE']])['MEASUREMENT_DATE'], _ts(t[['date']])['date']
    t['tc_start'], t['tc_end'] = start, end
    t['machine'] = t['MACHINE'].str.strip().str.lower().replace({'none': np.nan, '': np.nan})
    dur = _hours(end - start)
    date_only = (start.dt.hour == 0) & (start.dt.minute == 0) & (start.dt.second == 0)
    t['recorded_h'] = dur.where(~date_only & (dur > 5 / 60))  # < 5 min: start/end are really one timestamp
    ok = (t['NUM_CYCLES'] > 0) & (t['CYCLING_SPEED'] > 0) & (t['MAX_TEMP'] > t['MIN_TEMP'])
    t['nominal_h'] = (t['NUM_CYCLES'] * 2 * (t['MAX_TEMP'] - t['MIN_TEMP']) / t['CYCLING_SPEED'] / 60).where(ok)
    return t


def _q(s):
    return pd.Series({'median': s.median(), 'p25': s.quantile(.25), 'p75': s.quantile(.75), 'n': s.size})


# ---------------------------------------------------------------- electrical tests

def active_time_table(et):
    """Per cluster (+ All) x stage: medians of each clock group and of the total, single-day runs."""
    rows = []
    for cluster in CLUSTERS + ['ALL']:
        sub = et if cluster == 'ALL' else et[et['cluster'] == cluster]
        sub = sub[sub['n_config'] >= 3]
        for stage in ETEST_STAGES:
            s = sub[sub['stage'] == stage]
            day = s[s['active_h'] < 24]
            if len(day) < MIN_N:
                continue
            rows.append({'cluster': cluster, 'stage': stage, 'n': len(s), 'n_single_day': len(day),
                         'multi_day_frac': 1 - len(day) / len(s),
                         'config_h': day['config_h'].median(), 'scan_h': day['scan_h'].median(),
                         'active_h': day['active_h'].median(),
                         'active_p25': day['active_h'].quantile(.25), 'active_p75': day['active_h'].quantile(.75)})
    return pd.DataFrame(rows)


def plot_active_time(tab, data_date):
    """One panel per stage; per cluster a stacked bar (IV+config, YARR scans) and total IQR."""
    clusters = [c for c in CLUSTERS + ['ALL'] if c in set(tab['cluster'])]
    fig, axes = plt.subplots(1, 3, figsize=(17, 0.55 * len(clusters) + 2.8), sharey=True, sharex=True)
    y = np.arange(len(clusters))[::-1]
    xmax = tab['active_p75'].max() * 1.45
    for ax, stage in zip(axes, ETEST_STAGES):
        s = tab[tab['stage'] == stage].set_index('cluster').reindex(clusters)
        ax.barh(y, s['config_h'], color=BLUE, height=0.62, edgecolor='white', linewidth=2,
                label='IV + chip-config tests')
        ax.barh(y, s['scan_h'], left=s['config_h'], color=ORANGE, height=0.62, edgecolor='white',
                linewidth=2, label='YARR scans')
        ax.errorbar(s['active_h'], y, xerr=[s['active_h'] - s['active_p25'], s['active_p75'] - s['active_h']],
                    fmt='none', ecolor=INK, elinewidth=1, capsize=3, label='total: IQR')
        for yi, (_, r) in zip(y, s.iterrows()):
            if pd.isna(r['active_h']):
                ax.text(0.05, yi, 'n < 20', va='center', fontsize=10, color=INK_MUTED)
                continue
            ax.text(max(r['active_p75'], r['config_h'] + r['scan_h']) + 0.08, yi,
                    f"{r['active_h']:.1f} h   ({r['multi_day_frac']:.0%} multi-day)",
                    va='center', fontsize=10.5, color=INK)
        ax.set_title(STAGE_LABEL[stage], fontsize=15, color=INK)
        ax.set_xlim(0, xmax)
        ax.set_xlabel('Hours (median, single-day runs)', fontsize=12)
        ax.grid(axis='y', visible=False)
        ax.tick_params(labelsize=12)
        for side in ('top', 'right'):
            ax.spines[side].set_visible(False)
    axes[0].set_yticks(y)
    axes[0].set_yticklabels([_cluster_name(c) for c in clusters], fontsize=12)
    axes[0].get_yticklabels()[-1].set_fontweight('bold')
    axes[1].legend(loc='upper center', bbox_to_anchor=(0.5, -0.13), ncol=3, fontsize=11, frameon=False)
    fig.suptitle('Active electrical-test time per module (quads)', fontsize=17, color=INK, y=1.01)
    fig.text(0.01, -0.09,
             "Active time = span of IV + chip-config tests + span of YARR scans (spanned separately: the two "
             "groups use different clocks at some sites).\nBars: medians of each part; whiskers: 25-75% of the "
             "total. 'multi-day' = runs spread over > 24 h (retests), excluded from the medians.",
             fontsize=10, color=INK_MUTED, va='top')
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/etest_active_time.png")
    plt.close(fig)


# ---------------------------------------------------------------- thermal cycling

def tc_table(tc):
    rows = []
    for inst, s in tc.groupby('institution_code'):
        if len(s) < MIN_N:
            continue
        rec, nom = s['recorded_h'].dropna(), s['nominal_h'].dropna()
        rows.append({
            'institution': inst, 'cluster': _cluster_name(s['cluster'].mode().iloc[0]), 'n': len(s),
            'n_with_duration': len(rec), 'num_cycles': s['NUM_CYCLES'].median(),
            'speed_K_per_min': s['CYCLING_SPEED'].median(),
            'range_C': f"{s['MIN_TEMP'].median():.0f}..{s['MAX_TEMP'].median():.0f}",
            'recorded_h': rec.median() if len(rec) >= 10 else np.nan,
            'recorded_p25': rec.quantile(.25) if len(rec) >= 10 else np.nan,
            'recorded_p75': rec.quantile(.75) if len(rec) >= 10 else np.nan,
            'nominal_h': nom.median() if len(nom) else np.nan,
        })
    return pd.DataFrame(rows).sort_values(['cluster', 'institution']).reset_index(drop=True)


def plot_tc(tab, data_date):
    tab = tab.iloc[::-1].reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(13, 0.5 * len(tab) + 2.6))
    y = np.arange(len(tab))
    r = tab.dropna(subset=['recorded_h'])
    ax.errorbar(r['recorded_h'], r.index, xerr=[r['recorded_h'] - r['recorded_p25'], r['recorded_p75'] - r['recorded_h']],
                fmt='o', color=BLUE, ms=9, mec='white', mew=1.5, elinewidth=2, capsize=3,
                label='recorded: end - start (median, 25-75%)')
    ax.plot(tab['nominal_h'], y, 'D', ms=8, mfc='none', mec=ORANGE, mew=2,
            label='nominal ramp time from recorded cycles x range / speed')
    lo, hi = 0.08, 400
    for yi, row in tab.iterrows():
        speed = 'speed n/a' if pd.isna(row['speed_K_per_min']) else f"{row['speed_K_per_min']:.3g} K/min"
        txt = f"{row['num_cycles']:.0f} cyc, {speed}, {row['range_C']} °C"
        if pd.isna(row['recorded_h']):
            txt += f"  | no usable start/end ({row['n_with_duration']}/{row['n']})"
        else:
            txt += f"  | {row['recorded_h']:.1f} h  (n={row['n_with_duration']})"
        ax.text(hi * 1.15, yi, txt, va='center', fontsize=10.5, color=INK)
    ax.set_xscale('log')
    ax.set_xlim(lo, hi)
    ax.set_xticks([0.1, 0.25, 0.5, 1, 2, 4, 8, 12, 24, 48, 96, 168, 336])
    ax.set_xticklabels(['0.1', '0.25', '0.5', '1', '2', '4', '8', '12', '24', '48', '96', '1 wk', '2 wk'])
    ax.set_yticks(y)
    ax.set_yticklabels([f"{row['institution']}  ({row['cluster']})" for _, row in tab.iterrows()], fontsize=12)
    ax.set_xlabel('Hours (log scale)', fontsize=13)
    ax.set_title('Thermal cycling duration per site (quads)', fontsize=16, color=INK)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.12), ncol=2, fontsize=10.5, frameon=False)
    ax.grid(axis='y', visible=False)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    fig.text(0.01, -0.06,
             "Start = THERMAL_CYCLING.MEASUREMENT_DATE, end = THERMAL_CYCLING.date. Records with a date-only start "
             "or end < 5 min after start are dropped.\nNominal ramp time ignores dwell at the extremes. NUM_CYCLES as recorded "
             "(many sites log 1). Grouped by uploading institution.",
             fontsize=10, color=INK_MUTED, va='top')
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/tc_duration_by_institution.png")
    plt.close(fig)


# ---------------------------------------------------------------- waits between tests

def gap_table(et, tc):
    fw = et[et['stage'] == 'FINAL_WARM'].set_index('serialNumber')
    fc = et[et['stage'] == 'FINAL_COLD'].set_index('serialNumber')
    tce = tc.drop_duplicates('MODULE.serialNumber').set_index('MODULE.serialNumber')['tc_end']
    gaps = pd.DataFrame({
        'cluster': fw['cluster'],
        'TC end → FINAL WARM': (fw['scan_start'] - tce.reindex(fw.index)).dt.total_seconds() / 86400,
        'FINAL WARM → FINAL COLD': (fc['scan_start'].reindex(fw.index) - fw['scan_end']).dt.total_seconds() / 86400,
    })
    rows = []
    for cluster in CLUSTERS + ['ALL']:
        sub = gaps if cluster == 'ALL' else gaps[gaps['cluster'] == cluster]
        for gap in ['TC end → FINAL WARM', 'FINAL WARM → FINAL COLD']:
            s = sub[gap].dropna()
            neg = (s < 0).mean() if len(s) else np.nan
            s = s[s >= 0]
            if len(s) >= MIN_N:
                rows.append({'cluster': cluster, 'gap': gap, **_q(s).to_dict(), 'negative_frac': neg})
    return pd.DataFrame(rows)


def plot_gaps(tab, data_date):
    clusters = [c for c in CLUSTERS + ['ALL'] if c in set(tab['cluster'])]
    gaps = ['TC end → FINAL WARM', 'FINAL WARM → FINAL COLD']
    fig, ax = plt.subplots(figsize=(12, 0.6 * len(clusters) + 2.4))
    y = np.arange(len(clusters))[::-1]
    for k, (gap, color, marker) in enumerate(zip(gaps, [BLUE, GREEN], ['o', 's'])):
        s = tab[tab['gap'] == gap].set_index('cluster').reindex(clusters)
        yy = y + (0.17 if k == 0 else -0.17)
        ax.errorbar(s['median'], yy, xerr=[s['median'] - s['p25'], s['p75'] - s['median']], fmt=marker,
                    color=color, ms=8, mec='white', mew=1.5, elinewidth=2, capsize=3, label=gap)
        for yi, (_, r) in zip(yy, s.iterrows()):
            if not pd.isna(r['median']):
                ax.text(r['p75'] * 1.12, yi, f"{r['median']:.1f} d", va='center', fontsize=10, color=INK)
    ax.set_xscale('log')
    ax.set_xlim(1 / 24, 60)
    ax.set_xticks([1 / 24, 6 / 24, 1, 3, 7, 14, 30, 60])
    ax.set_xticklabels(['1 h', '6 h', '1 d', '3 d', '1 wk', '2 wk', '1 mo', '2 mo'])
    ax.set_yticks(y)
    ax.set_yticklabels([_cluster_name(c) for c in clusters], fontsize=12)
    ax.get_yticklabels()[-1].set_fontweight('bold')
    ax.set_xlabel('Wait (log scale; median, 25-75%)', fontsize=13)
    ax.set_title('Waits between tests (quads), from test timestamps', fontsize=16, color=INK)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.1), ncol=2, fontsize=11, frameon=False)
    ax.grid(axis='y', visible=False)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    fig.text(0.01, -0.07,
             "TC end = THERMAL_CYCLING.date; FINAL WARM / COLD = first and last YARR scan (UTC). "
             "Negative waits (re-uploaded or reordered tests) are dropped.",
             fontsize=10, color=INK_MUTED, va='top')
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/test_gaps.png")
    plt.close(fig)


# ---------------------------------------------------------------- capacity per site

def _peak_overlap(starts, ends):
    """Largest number of [start, end] intervals open at the same moment."""
    events = sorted([(t, 1) for t in starts] + [(t, -1) for t in ends])  # ends sort before starts at ties
    cur = best = 0
    for _, d in events:
        cur += d
        best = max(best, cur)
    return best


def _effective(users):
    p = users.dropna().value_counts(normalize=True)
    return 1 / (p ** 2).sum() if len(p) else np.nan


def signoff_users(quads, since):
    """(institution, user) for every stage sign-off since `since`, at the site that did the stage."""
    rows = []
    for inst, locs, stages in zip(quads['MODULE.institution_code'], quads['MODULE.locations'], quads['MODULE.stages']):
        locs = list(locs) if locs is not None else []
        for s in stages:
            if s.get('userIdentity') and s.get('dateTime') and pd.Timestamp(s['dateTime']) >= since:
                rows.append((get_stage_institution(inst, locs, s['code']), s['userIdentity']))
    return pd.DataFrame(rows, columns=['institution', 'user'])


def capacity_table(et, tc, quads, data_date, days=CAPACITY_DAYS):
    since = pd.Timestamp(data_date, tz='UTC') - pd.Timedelta(days=days)
    runs = et[(et['scan_start'] >= since) & (et['scan_end'] - et['scan_start'] < pd.Timedelta(hours=12))
              & et['institution'].notna()]
    runs = runs.assign(kind=np.where(runs['stage'] == 'FINAL_COLD', 'cold', 'warm'))
    signoffs = signoff_users(quads, since)
    tc = tc[tc['tc_start'] >= since]
    rows = []
    for inst, r in runs.groupby('institution'):
        if len(r) < CAPACITY_MIN_RUNS:
            continue
        row = {'institution': inst, 'cluster': _cluster_name(map_institution_to_group(inst) or r['cluster'].mode().iloc[0]),
               'runs': len(r)}
        for kind in ('warm', 'cold'):
            k = r[r['kind'] == kind]
            daily = (k.groupby(k['scan_start'].dt.date)
                     .apply(lambda g: _peak_overlap(g['scan_start'], g['scan_end'])) if len(k) else pd.Series(dtype=float))
            row.update({f'{kind}_runs': len(k), f'{kind}_active_days': daily.size,
                        f'{kind}_per_active_day': len(k) / daily.size if daily.size else np.nan,
                        f'{kind}_at_once_p90': daily.quantile(.9) if daily.size >= 5 else np.nan,
                        f'{kind}_at_once_max': daily.max() if daily.size else np.nan})
        users = pd.concat([r['es_user'], r['iv_user']])
        so = signoffs.loc[signoffs['institution'] == inst, 'user']
        t = tc[tc['institution_code'] == inst]
        loads = t.groupby('tc_start').size()
        row.update({'uploaders': users.nunique(), 'uploaders_eff': _effective(users),
                    'signoff_users': so.nunique(), 'signoff_users_eff': _effective(so),
                    'tc_runs': loads.size, 'tc_load_median': loads.median() if loads.size else np.nan,
                    'tc_load_max': loads.max() if loads.size else np.nan,
                    'tc_machines': t['machine'].nunique()})
        rows.append(row)
    cl_order = {_cluster_name(c): i for i, c in enumerate(CLUSTERS)}
    out = pd.DataFrame(rows)
    return (out.assign(_o=out['cluster'].map(cl_order).fillna(99))
            .sort_values(['_o', 'institution']).drop(columns='_o').reset_index(drop=True))


def plot_capacity(tab, data_date, days=CAPACITY_DAYS):
    """Four panels sharing the site axis: throughput, parallel slots, people, chamber load."""
    tab = tab.iloc[::-1].reset_index(drop=True)
    y = np.arange(len(tab))
    fig, axes = plt.subplots(1, 4, figsize=(20, 0.45 * len(tab) + 3), sharey=True)
    d = 0.18

    def pair(ax, a, b, la, lb, fmt='{:.1f}'):
        ax.barh(y + d, tab[a], height=0.34, color=BLUE, edgecolor='white', linewidth=1.5, label=la)
        ax.barh(y - d, tab[b], height=0.34, color=GREEN, edgecolor='white', linewidth=1.5, label=lb)
        top = np.nanmax(tab[[a, b]].values)
        for col, off in ((a, d), (b, -d)):
            for yi, v in zip(y, tab[col]):
                if not pd.isna(v):
                    ax.text(v + top * 0.02, yi + off, fmt.format(v), va='center', fontsize=9, color=INK)
        ax.set_xlim(0, top * 1.2)
        ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.06), ncol=2, fontsize=10, frameon=False)

    pair(axes[0], 'warm_per_active_day', 'cold_per_active_day', 'warm (IW + FW)', 'cold (FC)')
    axes[0].set_title('Modules tested\nper active day', fontsize=14, color=INK)
    pair(axes[1], 'warm_at_once_p90', 'cold_at_once_p90', 'warm', 'cold', fmt='{:.0f}')
    axes[1].set_title('Modules under test at once\n(daily peak, 90th pct)', fontsize=14, color=INK)
    pair(axes[2], 'uploaders_eff', 'signoff_users_eff', 'test uploaders', 'stage sign-off users')
    axes[2].set_xlim(0, axes[2].get_xlim()[1] * 1.3)  # room for the grey raw counts
    for yi, (_, r) in zip(y, tab.iterrows()):  # raw distinct counts next to the effective ones
        axes[2].text(axes[2].get_xlim()[1], yi, f"{r['uploaders']:.0f} / {r['signoff_users']:.0f}",
                     va='center', ha='right', fontsize=9, color=INK_MUTED)
    axes[2].set_title('People (effective number)\ngrey: distinct uploaders / sign-off users', fontsize=14, color=INK)
    ax = axes[3]
    ax.barh(y, tab['tc_load_median'], height=0.5, color=ORANGE, edgecolor='white', linewidth=1.5)
    for yi, (_, r) in zip(y, tab.iterrows()):
        if not pd.isna(r['tc_load_median']):
            ax.text(r['tc_load_median'] + 0.15, yi,
                    f"{r['tc_load_median']:.3g} (max {r['tc_load_max']:.0f}), {r['tc_machines']:.0f} machine"
                    + ('s' if r['tc_machines'] != 1 else ''), va='center', fontsize=9, color=INK)
    ax.set_xlim(0, tab['tc_load_median'].max() * 2.1)
    ax.set_title('Thermal cycling: modules per\nchamber load (median)', fontsize=14, color=INK)
    for ax in axes:
        ax.grid(axis='y', visible=False)
        ax.tick_params(axis='x', labelsize=10)
        for side in ('top', 'right'):
            ax.spines[side].set_visible(False)
    axes[0].set_yticks(y)
    axes[0].set_yticklabels([f"{r['institution']} ({r['cluster']})" for _, r in tab.iterrows()], fontsize=11)
    fig.suptitle(f'Test capacity per site, quads, last {days} days', fontsize=17, color=INK, y=1.02)
    fig.text(0.01, -0.04,
             "Modules at once = modules whose YARR-scan windows overlap (multi-module stands count once per module). "
             "Effective people = 1 / sum(share^2); shared accounts make all people counts a floor.\n"
             "Chamber load = modules with an identical TC start time; sites cycling inside the test setup "
             "(1 per load) list one MACHINE per setup. Sites with < 30 test runs in the window are omitted.",
             fontsize=10, color=INK_MUTED, va='top')
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/test_capacity.png")
    plt.close(fig)


# ---------------------------------------------------------------- stand usage

def _capacity_runs(et, data_date, days=CAPACITY_DAYS):
    since = pd.Timestamp(data_date, tz='UTC') - pd.Timedelta(days=days)
    r = et[(et['scan_start'] >= since) & (et['scan_end'] - et['scan_start'] < pd.Timedelta(hours=12))
           & et['institution'].notna()].copy()
    lead = r['config_h'].where(r['config_h'] < 6).fillna(0)  # IV + config tests run before the scans
    r['run_start'] = r['scan_start'] - pd.to_timedelta(lead, unit='h')
    r['kind'] = np.where(r['stage'] == 'FINAL_COLD', 'cold', 'warm')
    return r


def _lane_gaps(starts, ends):
    """Greedy best-fit lane packing; returns (gaps in hours to the previous run on the lane, lane count)."""
    lane_end, gaps = [], []
    for s, e in zip(starts, ends):
        free = [i for i, x in enumerate(lane_end) if x <= s]
        if free:
            i = max(free, key=lambda i: lane_end[i])
            gaps.append((s - lane_end[i]).total_seconds() / 3600)
            lane_end[i] = e
        else:
            lane_end.append(e)
    return pd.Series(gaps, dtype=float), len(lane_end)


def lane_table(et, data_date):
    runs = _capacity_runs(et, data_date)
    rows = []
    for (inst, kind), g in runs.sort_values('run_start').groupby(['institution', 'kind']):
        if len(g) < 40:
            continue
        gaps, n = _lane_gaps(g['run_start'], g['scan_end'])
        ch, idle = gaps[gaps < SESSION_H], gaps[gaps >= SESSION_H]
        rows.append({'institution': inst, 'kind': kind, 'runs': len(g), 'lanes': n,
                     'run_h': _hours(g['scan_end'] - g['run_start']).median(),
                     'back_to_back_frac': len(ch) / len(gaps) if len(gaps) else np.nan,
                     'changeover_h': ch.median(), 'changeover_p25': ch.quantile(.25), 'changeover_p75': ch.quantile(.75),
                     'idle_d': idle.median() / 24})
    return pd.DataFrame(rows)


def named_setup_table(et, tc, data_date, days=CAPACITY_DAYS):
    since = pd.Timestamp(data_date, tz='UTC') - pd.Timedelta(days=days)
    tc = tc[tc['tc_start'] >= since]
    last = et[et['stage'].isin(['FINAL_WARM', 'FINAL_COLD'])].groupby('serialNumber')['scan_end'].max()
    rows = []
    for inst, t in tc.groupby('institution_code'):
        t = t.dropna(subset=['machine'])
        if len(t) < CAPACITY_MIN_RUNS or t['machine'].nunique() < 3 or t.groupby('tc_start').size().median() != 1:
            continue
        t = t.assign(busy_end=pd.concat([t['tc_end'], t['MODULE.serialNumber'].map(last)], axis=1).max(axis=1))
        occ, gaps = [], []
        for _, g in t.sort_values('tc_start').groupby('machine'):
            occ += _hours(g['busy_end'] - g['tc_start']).tolist()
            gaps += _hours(g['tc_start'].shift(-1) - g['busy_end']).dropna().tolist()
        occ, gaps = pd.Series(occ), pd.Series(gaps)
        ok = gaps[gaps >= 0]
        rows.append({'institution': inst, 'setups': t['machine'].nunique(), 'modules': len(t),
                     'occupancy_h': occ.median(), 'gap_h': ok.median(), 'gap_p25_h': ok.quantile(.25),
                     'overlap_frac': (gaps < 0).mean(),
                     'in_use_frac': occ.median() / (occ.median() + ok.median())})
    return pd.DataFrame(rows)


def plot_stand_usage(lanes, data_date, days=CAPACITY_DAYS):
    insts = list(lanes.groupby('institution')['runs'].sum().index)
    cl_order = {c: i for i, c in enumerate(CLUSTERS)}
    insts.sort(key=lambda i: (cl_order.get(map_institution_to_group(i), 99), i))
    insts = insts[::-1]
    y = np.arange(len(insts))
    fig, axes = plt.subplots(1, 3, figsize=(17, 0.5 * len(insts) + 2.8), sharey=True)
    d = 0.17
    for kind, color, marker, off in (('warm', BLUE, 'o', d), ('cold', GREEN, 's', -d)):
        k = lanes[lanes['kind'] == kind].set_index('institution').reindex(insts)
        yy = y + off
        axes[0].errorbar(k['changeover_h'], yy, xerr=[k['changeover_h'] - k['changeover_p25'],
                                                      k['changeover_p75'] - k['changeover_h']],
                         fmt=marker, color=color, ms=8, mec='white', mew=1.5, elinewidth=2, capsize=3,
                         label=f'{kind} ({"IW + FW" if kind == "warm" else "FC"})')
        axes[1].barh(yy, 100 * k['back_to_back_frac'], height=0.32, color=color, edgecolor='white', linewidth=1.5,
                     label=kind)
        axes[2].barh(yy, k['idle_d'], height=0.32, color=color, edgecolor='white', linewidth=1.5, label=kind)
        for yi, (_, r) in zip(yy, k.iterrows()):
            if pd.isna(r['runs']):
                continue
            axes[0].text(8.3, yi, f"{r['changeover_h']:.1f} h", va='center', ha='right', fontsize=9, color=INK)
            axes[1].text(100 * r['back_to_back_frac'] + 1.5, yi, f"{100 * r['back_to_back_frac']:.0f}%",
                         va='center', fontsize=9, color=INK)
            axes[2].text(r['idle_d'] + 0.08, yi, f"{r['idle_d']:.1f} d", va='center', fontsize=9, color=INK)
    axes[0].set_xlim(0, 8.5)
    axes[0].set_xlabel('Hours (median, 25-75%)', fontsize=12)
    axes[0].set_title(f'Changeover between modules\non the same lane (gap < {SESSION_H} h)', fontsize=14, color=INK)
    axes[1].set_xlim(0, 100)
    axes[1].set_xlabel('% of runs', fontsize=12)
    axes[1].set_title('Back-to-back: next run follows\nin the same session', fontsize=14, color=INK)
    axes[2].set_xlim(0, lanes['idle_d'].max() * 1.25)
    axes[2].set_xlabel('Days (median)', fontsize=12)
    axes[2].set_title(f'Otherwise: idle gap before\nthe lane is used again', fontsize=14, color=INK)
    for ax in axes:
        ax.grid(axis='y', visible=False)
        ax.tick_params(axis='x', labelsize=10)
        for side in ('top', 'right'):
            ax.spines[side].set_visible(False)
    axes[0].set_yticks(y)
    lane_n = lanes.groupby('institution')['lanes'].max()
    axes[0].set_yticklabels([f"{i} ({_cluster_name(map_institution_to_group(i) or '')}, {lane_n[i]} lane{'s' if lane_n[i] != 1 else ''})"
                             for i in insts], fontsize=11)
    axes[1].legend(loc='upper center', bbox_to_anchor=(0.5, -0.08), ncol=2, fontsize=11, frameon=False,
                   handles=axes[0].get_legend_handles_labels()[0], labels=axes[0].get_legend_handles_labels()[1])
    fig.suptitle(f'Test-stand usage per site, quads, last {days} days', fontsize=17, color=INK, y=1.01)
    fig.text(0.01, -0.03,
             "No stand ID is recorded: runs (IV + config tests, then YARR scans) are packed into lanes, each run going "
             "on the free lane that finished most recently.\nExact for one-lane sites, a model elsewhere. "
             "Changeover = unmount / mount / cool-down between modules. Sites / kinds with < 40 runs omitted.",
             fontsize=10, color=INK_MUTED, va='top')
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/stand_usage.png")
    plt.close(fig)


def main():
    module_df, bm_df, flex_df, data_date = load_data()
    module_df, bm_df, flex_df = filter_components(module_df, bm_df, flex_df)
    module_df, bm_df = apply_cern_japan_cluster(module_df, bm_df)
    quads = module_df[module_df['MODULE.type_code'].str.contains('QUAD', na=False)]
    modules = quads[['MODULE.serialNumber', 'MODULE.cluster_code']].rename(columns={'MODULE.cluster_code': 'cluster'})
    names = pq.read_schema(PARQUET).names

    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(OUTPUT, exist_ok=True)
    pd.set_option('display.width', 250)

    et = etest_times(modules.rename(columns={'cluster': 'MODULE.cluster_code'}), names)
    act = active_time_table(et)
    plot_active_time(act, data_date)
    act.assign(cluster=act['cluster'].map(_cluster_name)).round(3).to_csv(f"{OUTPUT}/etest_active_time.csv", index=False)
    print("Active electrical-test time (h, median of single-day runs):")
    print(act.assign(cluster=act['cluster'].map(_cluster_name))
          .pivot(index='cluster', columns='stage', values='active_h').reindex(columns=ETEST_STAGES).round(2).to_string())

    tc = tc_records(modules)
    tct = tc_table(tc)
    plot_tc(tct, data_date)
    tct.round(3).to_csv(f"{OUTPUT}/tc_duration_by_institution.csv", index=False)
    print("\nThermal cycling per uploading institution:")
    print(tct.round(2).to_string(index=False))

    gaps = gap_table(et, tc)
    plot_gaps(gaps, data_date)
    gaps.assign(cluster=gaps['cluster'].map(_cluster_name)).round(3).to_csv(f"{OUTPUT}/test_gaps.csv", index=False)
    print("\nWaits between tests (days, median):")
    print(gaps.assign(cluster=gaps['cluster'].map(_cluster_name))
          .pivot(index='cluster', columns='gap', values='median').round(2).to_string())

    cap = capacity_table(et, tc, quads, data_date)
    plot_capacity(cap, data_date)
    cap.round(2).to_csv(f"{OUTPUT}/test_capacity.csv", index=False)
    print(f"\nTest capacity per site, last {CAPACITY_DAYS} days:")
    print(cap.round(1).to_string(index=False))

    lanes = lane_table(et, data_date)
    plot_stand_usage(lanes, data_date)
    lanes.round(3).to_csv(f"{OUTPUT}/stand_lanes.csv", index=False)
    print(f"\nReconstructed lanes per site, last {CAPACITY_DAYS} days:")
    print(lanes.round(2).to_string(index=False))
    setups = named_setup_table(et, tc, data_date)
    setups.round(3).to_csv(f"{OUTPUT}/named_setups.csv", index=False)
    print("\nSites cycling inside named test setups (TC MACHINE = stand):")
    print(setups.round(2).to_string(index=False))


if __name__ == "__main__":
    main()
