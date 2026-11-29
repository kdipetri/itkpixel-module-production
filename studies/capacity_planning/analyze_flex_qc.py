"""Flex (quad PCB) QC sites: flow, rates, time to completion and bottlenecks.

Flow of a production quad PCB (BOM 2x, design 4/5):
  bare PCB reception -> populator (NORBIT, GOC, ...) -> flex QC site -> module site.
The flex QC site is the institution of the PCB_QC HV_LV_TEST; PCBs not yet tested are
assigned to the last QC site in their location history (KEK PCBs never move: KEK).

Per PCB, at its QC site:
  arrive    first PCB.locations entry at the QC site (KEK: PCB_POPULATION sign-off, which KEK
            signs in bulk with READY, so KEK's time at site cannot be measured;
            PCB_POPULATION itself is signed by the populator at some sites, so it is not
            used as an arrival time elsewhere)
  qc_start  first test date at the site (PCB_POPULATION / PCB_QC tests)
  qc_end    last test date (GL and INFN_LECCE record dates without a time of day)
  release   first of: PCB_READY_FOR_MODULE sign-off, any module-site stage (PCB_RECEPTION_
            MODULE_SITE, COMPLETE, MODULE/*) or the first location entry at a module site
            (many PCBs leave without READY being signed)
  failed    the PCB's last PCB-level stage is UNHAPPY / PCB/GRAVEYARD and it was never used in a
            module: 'failed at QC site' if that happened before release or within
            AFTER_RELEASE_DAYS of it (PUC signs READY and then UNHAPPY minutes later for PCBs that
            failed its visual inspection, then ships them out), 'failed after release' if later
            (found downstream; these still count as released for the QC site's flow). UNHAPPY followed by READY (KEK uses UNHAPPY as a hold
            state) is a release, not a failure.
  delivered first location entry at a module site (stage PCB_READY_FOR_MODULE)
  received  PCB_RECEPTION_MODULE_SITE sign-off at the module site
Segments: queue = arrive -> qc_start, testing = qc_start -> qc_end, release wait = qc_end ->
release, shipping = release -> delivered, module-site reception = delivered -> received.
Negative segments (out-of-order entries) are dropped from that segment's median.

Bottlenecks per site, for two windows: 'recent' = last BOTTLENECK_MONTHS complete months (PCB
counts) / last WINDOW_DAYS days (times, test pace), and 'production' = since PRODUCTION_START
(May 2025) for everything. The backlog (WIP) is always the current one.
  inflow (arrivals / month) vs outflow (released + failed / month), current WIP (arrived,
  not released or failed) and its age, Little's-law wait = WIP / outflow, and which segment
  dominates the time at the site. HV/LV test pace: PUC, EDI, GL and INFN_LECCE stamp a whole
  upload batch with one test time ('batch-stamped': > 50% of times shared by >= 5 PCBs), so
  for them only the batch size and days between batches are meaningful, and their 'queue'
  runs to the upload date (it includes the testing). Sites with per-PCB times get tests per
  test day, a busy-day count (90th pct) and the median minutes between consecutive tests.

Outputs (plots/flexqc/):
  flexqc_monthly_flow.png     per site: arrivals, released and failed per month, plus WIP
  flexqc_cumulative.png       per site: cumulative arrived / released / failed since May 2025
  flexqc_time_trend.png       median time at site (arrival -> released) by quarter of release
  flexqc_time_breakdown[_production].png  per site: median days per segment (recent / since May 2025)
  flexqc_bottlenecks[_production].png     per site: inflow vs outflow, WIP and age, test pace
  flexqc_capacity.png         per site: PCBs per month per step in months the site was stocked
  flexqc_queue_location.png   daily: PCBs waiting for the first test / between tests / for release
and output/flexqc_pcbs.csv (one row per PCB), output/flexqc_sites.csv (both windows), output/flexqc_capacity.csv.

Capacity when stocked: a month counts as 'stocked' if on >= STOCKED_DAY_FRAC of its weekdays the
site held >= STOCK_MIN arrived PCBs without an HV/LV test, i.e. it was not waiting for components.
In those months the PCBs per month through each step (visual inspection = PCB_POPULATION.
VISUAL_INSPECTION or PCB_QC.QUICK_TAB_CUTTING_INSPECTION by the site, HV/LV test, finished)
estimate the site's capacity. The rate-limiting step is read from where PCBs wait on stocked
days (before the first test, between the two tests, or tested but not released) together with
the order of the two tests at that site.
"""
import os

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from analyze_etest_durations import GREEN, _effective
from analyze_stage_durations import BLUE, INK, INK_MUTED, ORANGE
from itkprod.io import parquet_to_df
from itkprod.plotting import add_data_timestamp
from itkprod.paths import DATA, study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

PARQUET = f"{DATA}/df_pixel_flex.parquet"
OUT_DIR = f"{OUTPUT}/flexqc"
QC_SITES = ['PUC', 'SIEGEN', 'INFN_LECCE', 'EDI', 'GL', 'OKLAHOMA', 'KEK']
WINDOW_DAYS = 180          # time-breakdown cohort: released in the last WINDOW_DAYS days
BOTTLENECK_MONTHS = 3
PRODUCTION_START = pd.Period('2025-05', 'M')
FIRST_MONTH = PRODUCTION_START
WINDOW_LABEL = {'recent': None, 'production': f"since {PRODUCTION_START.strftime('%b %Y')}"}
SITE_COLORS = dict(zip(QC_SITES, ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#6250d6']))
SITE_MARKERS = dict(zip(QC_SITES, ['o', 's', 'D', '^', 'v', 'P', 'X']))
RED = '#e34948'
TESTS = ['PCB_POPULATION.VISUAL_INSPECTION', 'PCB_POPULATION.COMPONENT_POSITION_CHECK',
         'PCB_QC.HV_LV_TEST', 'PCB_QC.DOWEL_TOLERANCE_CHECK', 'PCB_QC.QUICK_TAB_CUTTING_INSPECTION']
HV = 'PCB.PCB_QC.HV_LV_TEST.'
VI_TESTS = ['PCB_POPULATION.VISUAL_INSPECTION', 'PCB_QC.QUICK_TAB_CUTTING_INSPECTION']  # visual checks at the QC site
STOCK_MIN = 20          # a site is 'stocked' on a day with at least this many arrived, not yet HV/LV-tested PCBs
STOCKED_DAY_FRAC = 0.9  # ... and a month is stocked if that holds on this share of its weekdays
SEGMENTS = [('queue', 'arrive', 'qc_start', 'queue before first test', BLUE),
            ('testing', 'qc_start', 'qc_end', 'testing (first -> last test)', GREEN),
            ('release_wait', 'qc_end', 'release', 'last test -> released', ORANGE),
            ('shipping', 'release', 'delivered', 'shipping to module site', '#6250d6'),
            ('reception', 'delivered', 'received', 'module-site reception sign-off', '#e87ba4')]
SITE_SEGMENTS = SEGMENTS[:3]
FAILED = ('UNHAPPY', 'PCB/GRAVEYARD')
AFTER_RELEASE_DAYS = 2  # a failure flag within this of release was set by the QC site itself


def _ts(s):
    return pd.to_datetime(s, utc=True, errors='coerce', format='ISO8601')


def _first_stage(stages, codes):
    t = [s['dateTime'] for s in stages if s.get('code') in codes and s.get('dateTime')]
    return min(t) if t else None


def load_pcbs():
    cols = ['PCB.serialNumber', 'PCB.type_code', 'PCB.PCB_BOM_VERSION', 'PCB.PCB_DESIGN_VERSION', 'PCB.stages',
            'PCB.locations', 'PCB.institution_code', 'PCB.PCB_MANUFACTURER',
            HV + 'institution_code', HV + 'OPERATOR', HV + 'INSTRUMENT', HV + 'user_userIdentity']
    cols += [f'PCB.{t}.date' for t in TESTS] + [f'PCB.{t}.institution_code' for t in VI_TESTS]
    f, data_date = parquet_to_df(PARQUET, columns=cols)
    f = f[(f['PCB.type_code'] == 'QUAD_PCB') & f['PCB.PCB_BOM_VERSION'].astype(str).str.startswith('2')
          & f['PCB.PCB_DESIGN_VERSION'].astype(str).isin(['4', '5'])].copy()
    return f, data_date


def build_timeline(f):
    """One row per PCB that reached a QC site, with the timestamps listed in the docstring."""
    rows = []
    for (_, p), stages, locs in zip(f.iterrows(), f['PCB.stages'], f['PCB.locations']):
        stages = list(stages) if stages is not None else []
        locs = sorted([l for l in (locs if locs is not None else []) if l.get('dateTime')], key=lambda l: l['dateTime'])
        site = p[HV + 'institution_code']
        if site not in QC_SITES:
            site = next((l['institution'] for l in reversed(locs) if l['institution'] in QC_SITES
                         and l['stage'] in ('PCB_BEING_POPULATED', 'PCB_POPULATION', 'PCB_QC')), None)
        if site is None and p['PCB.institution_code'] == 'KEK':
            site = 'KEK'
        if site is None:
            continue
        arrive = next((l['dateTime'] for l in locs if l['institution'] == site), None)
        if arrive is None:
            arrive = _first_stage(stages, ('PCB_POPULATION',))
        ready = _first_stage(stages, ('PCB_READY_FOR_MODULE',))
        delivered = next((l['dateTime'] for l in locs if l['dateTime'] >= (arrive or '')
                          and l['institution'] != site and l['institution'] not in QC_SITES + ['CERN_TRANSIT']
                          and l['stage'] not in ('PCB_RECEPTION', 'PCB_BEING_POPULATED') + FAILED), None)
        module_side = min([s['dateTime'] for s in stages if s.get('dateTime') and (
            s.get('code') in ('PCB_RECEPTION_MODULE_SITE', 'COMPLETE') or str(s.get('code')).startswith('MODULE/'))],
            default=None)
        release = min([x for x in (ready, module_side, delivered) if x], default=None)
        pcb_stages = sorted([s for s in stages if s.get('dateTime') and not str(s.get('code')).startswith('MODULE/')],
                            key=lambda s: s['dateTime'])
        in_module = any(str(s.get('code')).startswith('MODULE/') for s in stages)
        failed = failed_after = None
        if pcb_stages and pcb_stages[-1]['code'] in FAILED and not in_module:
            fails = [s['dateTime'] for s in pcb_stages if s['code'] in FAILED]
            after = [t for t in fails if release and t > release]
            if after and pd.Timestamp(min(after)) - pd.Timestamp(release) > pd.Timedelta(days=AFTER_RELEASE_DAYS):
                failed_after = min(after)
            else:  # failed before release, or flagged right after READY (PUC signs READY, then UNHAPPY)
                failed, release = (min(after) if after else min(fails)), None
        rows.append({
            'serialNumber': p['PCB.serialNumber'], 'site': site, 'manufacturer': str(p['PCB.PCB_MANUFACTURER']).strip(),
            'arrive': arrive, 'ready': ready, 'release': release, 'failed': failed, 'failed_after': failed_after,
            'delivered': delivered,
            'release_source': ('' if not release else 'READY' if release == ready
                               else 'module stage' if release == module_side else 'location'),
            'received': _first_stage(stages, ('PCB_RECEPTION_MODULE_SITE',)),
            'hv_operator': p[HV + 'OPERATOR'] or p[HV + 'user_userIdentity'],
            'vi_test': min([p[f'PCB.{v}.date'] for v in VI_TESTS
                            if p[f'PCB.{v}.date'] and p[f'PCB.{v}.institution_code'] == site], default=None),
            **{t: p[f'PCB.{t}.date'] for t in TESTS},
        })
    t = pd.DataFrame(rows)
    for c in ['arrive', 'ready', 'release', 'failed', 'failed_after', 'delivered', 'received', 'vi_test'] + TESTS:
        t[c] = _ts(t[c])
    t['qc_start'], t['qc_end'] = t[TESTS].min(axis=1), t[TESTS].max(axis=1)
    t['hv_test'] = t['PCB_QC.HV_LV_TEST']
    t['done'] = t['release'].fillna(t['failed'])
    t['outcome'] = np.where(t['failed_after'].notna(), 'failed after release',
                            np.where(t['release'].notna(), 'released', np.where(t['failed'].notna(), 'failed',
                                     np.where(t['arrive'].notna(), 'in QC', 'not yet populated'))))
    for name, a, b, _, _ in SEGMENTS:
        t[f'{name}_d'] = (t[b] - t[a]).dt.total_seconds() / 86400
    t['site_total_d'] = (t['release'] - t['arrive']).dt.total_seconds() / 86400
    return t.drop(columns=TESTS)


# ---------------------------------------------------------------- tables

def monthly_flow(t, data_date):
    months = pd.period_range(FIRST_MONTH, pd.Period(data_date, 'M'), freq='M')
    m = lambda col, sub: sub[col].dt.tz_localize(None).dt.to_period('M')
    out = {}
    for site, s in t.groupby('site'):
        df = pd.DataFrame(index=months)
        df['arrived'] = m('arrive', s).value_counts()
        df['tested'] = m('hv_test', s).value_counts()
        df['released'] = m('release', s).value_counts()
        df['failed'] = m('failed', s).value_counts()
        df = df.fillna(0).astype(int)
        # WIP at each month end: arrived before, not yet done
        ends = [p.to_timestamp(how='end').tz_localize('UTC') for p in months]
        df['wip_end'] = [((s['arrive'] <= e) & ~(s['done'] <= e)).sum() for e in ends]
        out[site] = df
    return out


def site_table(t, flows, data_date, window_name='recent'):
    now = pd.Timestamp(data_date, tz='UTC')
    last_full = pd.Period(data_date, 'M') - 1
    if window_name == 'production':
        window = pd.period_range(PRODUCTION_START, last_full, freq='M')
        since = PRODUCTION_START.to_timestamp().tz_localize('UTC')
    else:
        window = pd.period_range(last_full - BOTTLENECK_MONTHS + 1, last_full, freq='M')
        since = now - pd.Timedelta(days=WINDOW_DAYS)
    weekdays = np.busday_count(since.date(), now.date())
    rows = []
    for site in QC_SITES:
        s = t[t['site'] == site]
        if s.empty:
            continue
        fl = flows[site].reindex(window).fillna(0)
        wip = s[(s['outcome'] == 'in QC') & s['arrive'].notna()]  # failed-after-release PCBs have left the site
        age = (now - wip['arrive']).dt.total_seconds() / 86400
        tested_untested = wip['hv_test'].notna()
        outflow = (fl['released'] + fl['failed']).mean()
        rec = s[s['release'] >= since]
        hv = s[s['hv_test'] >= since]
        per_day = hv.groupby(hv['hv_test'].dt.date).size()
        shared = hv['hv_test'].map(hv['hv_test'].value_counts())
        bulk = (shared >= 5).mean() > 0.5 if len(hv) else False
        gaps = hv['hv_test'].sort_values().diff().dt.total_seconds() / 60
        batches = hv.groupby('hv_test').size()
        batches = batches[batches >= 5]  # upload batches (single stamps are hand-entered tests)
        batch_gap = (pd.Series(sorted(batches.index)).diff().dt.total_seconds().div(86400) if len(batches) > 1
                     else pd.Series(dtype=float))
        done = s[s['done'] >= since]
        n_fail = (done['outcome'] == 'failed').sum()
        n_after = (done['outcome'] == 'failed after release').sum()
        n_rel = done['outcome'].isin(['released', 'failed after release']).sum()
        row = {
            'window': window_name, 'site': site, 'pcbs': len(s), 'released': n_rel,
            'failed': n_fail, 'fail_frac': n_fail / max(len(done), 1),
            'failed_after_release': n_after, 'fail_after_release_frac': n_after / max(n_rel, 1),
            'fail_total_frac': (n_fail + n_after) / max(len(done), 1),
            'inflow_pm': fl['arrived'].mean(), 'tested_pm': fl['tested'].mean(),
            'outflow_pm': outflow, 'net_pm': fl['arrived'].mean() - outflow,
            'wip': len(wip), 'wip_tested_not_released': int(tested_untested.sum()),
            'wip_age_median_d': age.median(), 'wip_older_90d': int((age > 90).sum()),
            'littles_wait_d': len(wip) / outflow * 30.4 if outflow > 0 else np.nan,
            'batch_stamped': bulk, 'upload_batch_median': batches.median() if bulk else np.nan,
            'days_between_uploads': batch_gap.median() if bulk else np.nan,
            'minutes_between_tests': np.nan if bulk else gaps[(gaps >= 1) & (gaps < 60)].median(),
            'test_days_frac': per_day.size / weekdays if weekdays else np.nan,
            'tests_per_active_day': per_day.mean() if per_day.size else np.nan,
            'tests_peak_day_p90': per_day.quantile(.9) if per_day.size else np.nan,
            'hv_operators': hv['hv_operator'].nunique(), 'hv_operators_eff': _effective(hv['hv_operator']),
            'n_released_window': len(rec),
        }
        for name, *_ in SEGMENTS:
            v = rec[f'{name}_d']
            row[f'{name}_n'] = int((v >= 0).sum())
            row[f'{name}_median_d'] = v[v >= 0].median() if (v >= 0).sum() >= 30 else np.nan
            row[f'{name}_neg_frac'] = (v < 0).mean() if v.notna().any() else np.nan
        tot = rec['site_total_d']
        row.update({'site_total_median_d': tot[tot >= 0].median(), 'site_total_p25_d': tot[tot >= 0].quantile(.25),
                    'site_total_p75_d': tot[tot >= 0].quantile(.75)})
        if site == 'KEK':  # arrival = PCB_POPULATION, signed in bulk together with READY: no site time
            for k in ('queue_median_d', 'release_wait_median_d', 'site_total_median_d', 'site_total_p25_d',
                      'site_total_p75_d', 'wip_age_median_d', 'littles_wait_d'):
                row[k] = np.nan
        seg = {name: row[f'{name}_median_d'] for name, *_ in SITE_SEGMENTS}
        row['dominant_segment'] = ('n/a' if site == 'KEK' else max(seg, key=lambda k: -1 if pd.isna(seg[k]) else seg[k]))
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- plots

def _style(ax):
    ax.grid(axis='y', visible=False)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)


def plot_monthly_flow(flows, sites, data_date):
    n = len(sites)
    ncol = 2
    nrow = int(np.ceil(n / ncol))
    fig, axes = plt.subplots(nrow, ncol, figsize=(16, 3.4 * nrow + 1), sharex=True)
    axes = axes.ravel()
    partial = pd.Timestamp(data_date).day < 28
    for ax, site in zip(axes, sites):
        df = flows[site]
        x = np.arange(len(df))
        ax.bar(x - 0.2, df['arrived'], width=0.4, color=INK_MUTED, alpha=0.45, label='arrived at QC site')
        ax.bar(x + 0.2, df['released'], width=0.4, color=BLUE, label='released')
        ax.bar(x + 0.2, df['failed'], bottom=df['released'], width=0.4, color=RED, label='failed (UNHAPPY / GRAVEYARD)')
        ax.plot(x, df['wip_end'], color=ORANGE, lw=2, marker='o', ms=4, label='in QC at month end')
        if partial:
            ax.axvspan(len(df) - 1.5, len(df) - 0.5, color='#f0f0f0', zorder=0)
        ax.set_title(site, fontsize=14, color=INK, loc='left')
        ax.set_ylim(0, max(df['arrived'].max(), (df['released'] + df['failed']).max(), df['wip_end'].max(), 1) * 1.15)
        ax.tick_params(labelsize=9)
        ax.set_xticks(x)
        ax.set_xticklabels([m.strftime('%b\n%Y') if m.month == 1 or i == 0 else (m.strftime('%b') if m.month % 3 == 1 else '')
                            for i, m in enumerate(df.index)], fontsize=9)
        _style(ax)
    for ax in axes[n:]:
        ax.set_visible(False)
    h1, l1 = axes[0].get_legend_handles_labels()
    fig.legend(h1, l1, loc='upper center', bbox_to_anchor=(0.5, 1.0), ncol=4, fontsize=11, frameon=False)
    fig.suptitle('Flex QC sites: PCBs per month (quad production PCBs)', fontsize=17, color=INK, y=1.03)
    fig.supylabel('PCBs per month', fontsize=12)
    add_data_timestamp(fig, data_date)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(f"{OUT_DIR}/flexqc_monthly_flow.png")
    plt.close(fig)


def plot_time_breakdown(tab, data_date, window_name='recent'):
    tab = tab.iloc[::-1].reset_index(drop=True)
    y = np.arange(len(tab))
    fig, ax = plt.subplots(figsize=(14, 0.75 * len(tab) + 2.6))
    left = np.zeros(len(tab))
    for name, _, _, label, color in SEGMENTS:
        v = tab[f'{name}_median_d'].fillna(0).values
        ax.barh(y, v, left=left, height=0.6, color=color, edgecolor='white', linewidth=2, label=label)
        for yi, l, w in zip(y, left, v):
            if w >= 3:
                ax.text(l + w / 2, yi, f"{w:.0f}", ha='center', va='center', fontsize=10, color='white', fontweight='bold')
        left += v
    ax.errorbar(tab['site_total_median_d'], y + 0.42, xerr=[tab['site_total_median_d'] - tab['site_total_p25_d'],
                                                            tab['site_total_p75_d'] - tab['site_total_median_d']],
                fmt='v', color=INK, ms=7, elinewidth=1.2, capsize=3, label='at QC site: arrival -> released (median, 25-75%)')
    for yi, (_, r), l in zip(y, tab.iterrows(), left):
        txt = (f"{r['site_total_median_d']:.0f} d at site" if not pd.isna(r['site_total_median_d'])
               else 'time at site not measurable (bulk sign-off)')
        ax.text(max(l, 0 if pd.isna(r['site_total_p75_d']) else r['site_total_p75_d']) + 2, yi,
                f"{txt}  (n={r['n_released_window']:.0f})", va='center', fontsize=10.5, color=INK)
    ax.set_yticks(y)
    ax.set_yticklabels([f"{r['site']}{' *' if r['batch_stamped'] else ''}" for _, r in tab.iterrows()], fontsize=13)
    ax.set_xlim(0, max(left.max(), tab['site_total_p75_d'].max()) * 1.3)
    ax.set_xlabel('Days (median of each segment; segments are medians, so they need not add up to the total)', fontsize=11)
    when = WINDOW_LABEL[window_name] or f'in the last {WINDOW_DAYS} days'
    ax.set_title(f'Where flex PCBs spend their time, PCBs released {when}', fontsize=16, color=INK)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.12), ncol=3, fontsize=10.5, frameon=False)
    _style(ax)
    fig.text(0.01, -0.1, "Arrival = first location entry at the QC site. Tests = PCB_POPULATION and PCB_QC test dates. "
             "* = test times are one stamp per upload batch, so 'queue' runs to the upload and includes testing.\n"
             "Released = READY sign-off, or the first module-site stage / location if READY was never signed. "
             "Segments with < 30 PCBs are not drawn.\nShipping ends at the first location entry at a module "
             "site; reception = PCB_RECEPTION_MODULE_SITE sign-off. KEK PCBs stay in Japan and have no location entries.",
             fontsize=10, color=INK_MUTED, va='top', linespacing=1.5)
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/flexqc_time_breakdown{'' if window_name == 'recent' else '_' + window_name}.png")
    plt.close(fig)


def plot_bottlenecks(tab, data_date, window_name='recent'):
    tab = tab.iloc[::-1].reset_index(drop=True)
    y = np.arange(len(tab))
    fig, axes = plt.subplots(1, 3, figsize=(19, 0.7 * len(tab) + 3), sharey=True)
    d = 0.18

    ax = axes[0]
    ax.barh(y + d, tab['inflow_pm'], height=0.34, color=INK_MUTED, alpha=0.6, edgecolor='white', label='inflow (arrived)')
    ax.barh(y - d, tab['outflow_pm'], height=0.34, color=BLUE, edgecolor='white', label='outflow (released + failed)')
    top = np.nanmax(tab[['inflow_pm', 'outflow_pm']].values)
    for yi, (_, r) in zip(y, tab.iterrows()):
        ax.text(r['inflow_pm'] + top * 0.02, yi + d, f"{r['inflow_pm']:.0f}", va='center', fontsize=9.5, color=INK)
        ax.text(r['outflow_pm'] + top * 0.02, yi - d, f"{r['outflow_pm']:.0f}", va='center', fontsize=9.5, color=INK)
        net = r['net_pm']
        ax.text(top * 1.32, yi, f"{'+' if net > 0 else ''}{net:.0f}/mo", va='center', ha='right', fontsize=10,
                color=RED if net > 5 else INK_MUTED, fontweight='bold' if net > 5 else 'normal')
    ax.set_xlim(0, top * 1.35)
    when = WINDOW_LABEL[window_name] or f'last {BOTTLENECK_MONTHS} full months'
    ax.set_title(f'PCBs per month, {when}\n(right: net backlog growth)', fontsize=14, color=INK)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.07), ncol=2, fontsize=10, frameon=False)

    ax = axes[1]
    ax.barh(y + d, tab['wip'] - tab['wip_tested_not_released'], height=0.34, color=ORANGE, edgecolor='white',
            label='not yet HV/LV tested')
    ax.barh(y + d, tab['wip_tested_not_released'], left=tab['wip'] - tab['wip_tested_not_released'], height=0.34,
            color='#f5c08a', edgecolor='white', label='tested, not released')
    ax.barh(y - d, tab['littles_wait_d'], height=0.34, color=INK_MUTED, alpha=0.6, edgecolor='white',
            label='WIP / outflow (days of work)')
    top = np.nanmax(tab[['wip', 'littles_wait_d']].values)
    for yi, (_, r) in zip(y, tab.iterrows()):
        age = f", median age {r['wip_age_median_d']:.0f} d" if not pd.isna(r['wip_age_median_d']) else \
            (' (arrival not recorded)' if r['site'] == 'KEK' else '')
        ax.text(r['wip'] + top * 0.02, yi + d, f"{r['wip']:.0f} in QC{age}", va='center', fontsize=9.5, color=INK)
        if not pd.isna(r['littles_wait_d']):
            ax.text(r['littles_wait_d'] + top * 0.02, yi - d, f"{r['littles_wait_d']:.0f} d", va='center', fontsize=9.5, color=INK)
    ax.set_xlim(0, top * 1.6)
    ax.set_title('Backlog now (PCBs) and how long\nit would take at the current outflow', fontsize=14, color=INK)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.07), ncol=2, fontsize=10, frameon=False)

    ax = axes[2]
    per = tab['tests_per_active_day'].where(~tab['batch_stamped'])
    busy = tab['tests_peak_day_p90'].where(~tab['batch_stamped'])
    ax.barh(y + d, per, height=0.34, color=GREEN, edgecolor='white', label='mean per test day')
    ax.barh(y - d, busy, height=0.34, color=GREEN, alpha=0.45, edgecolor='white', label='busy day (90th pct)')
    top = np.nanmax(busy.values)
    for yi, (_, r) in zip(y, tab.iterrows()):
        if r['batch_stamped']:
            ax.text(top * 0.02, yi, f"one time stamp per upload batch:\n~{r['upload_batch_median']:.0f} PCBs every "
                    f"{r['days_between_uploads']:.0f} d, so no per-day test rate", va='center', fontsize=9.5, color=INK_MUTED)
            continue
        ax.text(r['tests_per_active_day'] + top * 0.02, yi + d,
                f"{r['tests_per_active_day']:.0f}/day on {100 * r['test_days_frac']:.0f}% of weekdays, "
                f"{r['minutes_between_tests']:.0f} min apart", va='center', fontsize=9.5, color=INK)
        ax.text(r['tests_peak_day_p90'] + top * 0.02, yi - d, f"{r['tests_peak_day_p90']:.0f}", va='center',
                fontsize=9.5, color=INK)
    ax.set_xlim(0, top * 2.6)
    ax.set_title(f"HV/LV test pace, {WINDOW_LABEL[window_name] or f'last {WINDOW_DAYS} days'}", fontsize=14, color=INK)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.07), ncol=2, fontsize=10, frameon=False)

    for ax in axes:
        _style(ax)
        ax.tick_params(axis='x', labelsize=10)
    axes[0].set_yticks(y)
    axes[0].set_yticklabels(tab['site'], fontsize=13)
    fig.suptitle(f"Flex QC bottlenecks per site ({WINDOW_LABEL[window_name] or 'recent'}; backlog = now)",
                 fontsize=17, color=INK, y=1.03)
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/flexqc_bottlenecks{'' if window_name == 'recent' else '_' + window_name}.png")
    plt.close(fig)


def plot_cumulative(t, sites, data_date):
    """Cumulative arrivals, releases and failures since PRODUCTION_START; the gap is the backlog."""
    start = PRODUCTION_START.to_timestamp().tz_localize('UTC')
    days = pd.date_range(start, pd.Timestamp(data_date, tz='UTC'), freq='D')
    ncol = 2
    nrow = int(np.ceil(len(sites) / ncol))
    fig, axes = plt.subplots(nrow, ncol, figsize=(16, 3.3 * nrow + 1), sharex=True)
    axes = axes.ravel()
    for ax, site in zip(axes, sites):
        s = t[t['site'] == site]
        cum = lambda col: np.searchsorted(np.sort(s[col].dropna().clip(lower=start).values), days.values, side='right')
        arr, rel, fail = cum('arrive'), cum('release'), cum('failed')
        x = days.tz_localize(None)
        if site != 'KEK':
            ax.fill_between(x, rel + fail, arr, where=arr >= rel + fail, color=ORANGE, alpha=0.15, lw=0,
                            label='backlog (arrived, not done)')
            ax.plot(x, arr, color=INK_MUTED, lw=2, label='arrived')
        ax.plot(x, rel + fail, color=BLUE, lw=2, label='released + failed')
        ax.plot(x, fail, color=RED, lw=1.5, ls='--', label='failed')
        ax.text(x[-1], (rel + fail)[-1], f"  {(rel + fail)[-1]}", va='center', fontsize=9, color=BLUE)
        if site != 'KEK':
            ax.text(x[-1], arr[-1], f"  {arr[-1]}", va='bottom', fontsize=9, color=INK_MUTED)
        ax.set_title(site + (' (arrival not recorded)' if site == 'KEK' else ''), fontsize=14, color=INK, loc='left')
        ax.set_ylim(0, max(arr.max(), (rel + fail).max(), 1) * 1.12)
        ax.tick_params(labelsize=9)
        _style(ax)
    for ax in axes[len(sites):]:
        ax.set_visible(False)
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc='upper center', bbox_to_anchor=(0.5, 1.0), ncol=4, fontsize=11, frameon=False)
    fig.suptitle(f"Flex QC sites: cumulative PCBs since {PRODUCTION_START.strftime('%b %Y')}", fontsize=17,
                 color=INK, y=1.03)
    fig.supylabel('PCBs (cumulative)', fontsize=12)
    add_data_timestamp(fig, data_date)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(f"{OUT_DIR}/flexqc_cumulative.png")
    plt.close(fig)


def time_trend(t, min_n=20):
    r = t[(t['release'] >= PRODUCTION_START.to_timestamp().tz_localize('UTC')) & (t['site_total_d'] >= 0)
          & (t['site'] != 'KEK')]
    r = r.assign(quarter=r['release'].dt.tz_localize(None).dt.to_period('Q'))
    g = r.groupby(['site', 'quarter'])['site_total_d']
    out = pd.DataFrame({'median': g.median(), 'p25': g.quantile(.25), 'p75': g.quantile(.75), 'n': g.size()})
    return out[out['n'] >= min_n].reset_index()


def plot_time_trend(trend, data_date):
    quarters = sorted(trend['quarter'].unique())
    qi = {q: i for i, q in enumerate(quarters)}
    sites = [s for s in QC_SITES if s in set(trend['site'])]
    fig, ax = plt.subplots(figsize=(13, 6.5))
    width = 0.5
    ends = []
    for k, site in enumerate(sites):
        d = trend[trend['site'] == site]
        x = d['quarter'].map(qi).values + (k - (len(sites) - 1) / 2) * width / len(sites)
        c = SITE_COLORS[site]
        ax.errorbar(x, d['median'], yerr=[d['median'] - d['p25'], d['p75'] - d['median']], fmt='none', ecolor=c,
                    elinewidth=1, alpha=0.5, capsize=0)
        ax.plot(x, d['median'], color=c, lw=2, marker=SITE_MARKERS[site], ms=7, mec='white', mew=1, label=site)
        ends.append([d['median'].iloc[-1], d['median'].iloc[-1], site, x[-1], c])
    top = trend['p75'].max() * 1.05
    ends.sort()
    for i in range(1, len(ends)):
        ends[i][1] = max(ends[i][1], ends[i - 1][1] + 0.045 * top)
    for y, ly, site, x, c in ends:
        ax.annotate(site, (x, y), xytext=(len(quarters) - 0.45, ly), va='center', fontsize=11, color=INK,
                    arrowprops=dict(arrowstyle='-', color=INK_MUTED, lw=0.6, ls=':'))
    cur = pd.Period(data_date, 'Q')
    ax.set_xticks(range(len(quarters)))
    ax.set_xticklabels([f"{q}\n(so far)" if q == cur else str(q) for q in quarters], fontsize=11)
    ax.set_xlim(-0.6, len(quarters) + 0.6)
    ax.set_ylim(0, max(top, ends[-1][1] * 1.05))
    ax.set_ylabel('Days at QC site, arrival -> released (median, 25-75%)', fontsize=12)
    ax.set_xlabel('Quarter the PCB was released', fontsize=12)
    ax.set_title(f"Time at flex QC site, by quarter of release (since {PRODUCTION_START.strftime('%b %Y')})",
                 fontsize=15, color=INK)
    ax.legend(loc='upper left', fontsize=10, ncol=2, frameon=False)
    ax.grid(axis='x', visible=False)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    fig.text(0.01, 0.0, "KEK omitted (arrival not recorded). Points with < 20 PCBs omitted. Sites with one test stamp per "
             "upload batch (PUC, EDI, GL, INFN_LECCE) count the queue to the upload.", fontsize=9.5, color=INK_MUTED)
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/flexqc_time_trend.png")
    plt.close(fig)


# ---------------------------------------------------------------- capacity when stocked

def _step_order(s):
    """'VI -> HV', 'HV -> VI' or 'same batch' from the median gap between the two tests of a PCB."""
    gap = ((s['hv_test'] - s['vi_test']).dt.total_seconds() / 86400).dropna()
    if len(gap) < 20 or s['vi_test'].notna().mean() < 0.5:
        return 'HV only'
    m = gap.median()
    return 'VI -> HV' if m > 0.5 else ('HV -> VI' if m < -0.5 else 'same batch')


def daily_queues(s, start, end):
    """Per day: PCBs at the site waiting for the first test, between the two tests, tested but not released."""
    days = pd.date_range(start, end, freq='D')
    D = days.values[None, :]
    has = lambda col: (s[col].values[:, None] <= D) & s[col].notna().values[:, None]
    arrived, done, hv = has('arrive'), has('done'), has('hv_test')
    use_vi = s['vi_test'].notna().mean() >= 0.5
    vi = has('vi_test') if use_vi else hv
    open_ = arrived & ~done
    q = pd.DataFrame({
        'waiting_first_test': (open_ & ~vi & ~hv).sum(axis=0),
        'between_tests': (open_ & (vi ^ hv)).sum(axis=0),
        'tested_not_released': (open_ & vi & hv).sum(axis=0),
        'untested': (open_ & ~hv).sum(axis=0),
    }, index=days.tz_localize(None))
    return q


def stocked_months(q):
    wd = q[q.index.dayofweek < 5]
    frac = (wd['untested'] >= STOCK_MIN).groupby(wd.index.to_period('M')).mean()
    return set(frac[frac >= STOCKED_DAY_FRAC].index)


def capacity_table(t, data_date):
    start = PRODUCTION_START.to_timestamp().tz_localize('UTC')
    now = pd.Timestamp(data_date, tz='UTC')
    last_full = pd.Period(data_date, 'M') - 1
    rows, queues, monthly = [], {}, {}
    for site in QC_SITES:
        s = t[(t['site'] == site) & t['arrive'].notna()]
        if site == 'KEK' or len(s) < 50:
            continue  # KEK: arrival not recorded, so stocking cannot be judged
        q = daily_queues(s, start, now)
        queues[site] = q
        months = pd.period_range(PRODUCTION_START, last_full, freq='M')
        per = lambda col, sub=s: sub[col].dt.tz_localize(None).dt.to_period('M').value_counts().reindex(months, fill_value=0)
        done_qc = s[s['outcome'] != 'in QC']
        m = pd.DataFrame({'vi': per('vi_test'), 'hv': per('hv_test'), 'done': per('done', done_qc)})
        if s['vi_test'].notna().mean() < 0.5:
            m['vi'] = np.nan
        stocked = sorted(stocked_months(q) & set(months))
        m['stocked'] = m.index.isin(stocked)
        monthly[site] = m
        ms = m[m['stocked']]
        wd = q[q.index.dayofweek < 5]
        wd = wd[wd.index.to_period('M').isin(stocked)]
        row = {'site': site, 'order': _step_order(s), 'stocked_months': len(ms),
               'stocked_list': ', '.join(str(x) for x in stocked)}
        for step in ('vi', 'hv', 'done'):
            row[f'{step}_stocked_median'] = ms[step].median() if len(ms) else np.nan
            row[f'{step}_stocked_max'] = ms[step].max() if len(ms) else np.nan
            row[f'{step}_any_month_max'] = m[step].max()
            # sustained: best 3-month mean over 3 consecutive stocked months (smooths batch uploads)
            roll = m[step].rolling(3).mean().where(m['stocked'].astype(int).rolling(3).sum() == 3)
            row[f'{step}_sustained_3mo'] = roll.max()
        for k in ('waiting_first_test', 'between_tests', 'tested_not_released'):
            row[f'q_{k}'] = wd[k].mean() if len(wd) else np.nan
        rows.append(row)
    tab = pd.DataFrame(rows)
    tab['limiting_step'] = tab.apply(_limiting_step, axis=1)
    return tab, queues, monthly


def _limiting_step(r):
    """Where PCBs wait while the site is stocked, read against the order of the two tests."""
    if r['stocked_months'] == 0:
        return 'never stocked: component-limited'
    q = {'first': r['q_waiting_first_test'], 'between': r['q_between_tests'], 'release': r['q_tested_not_released']}
    where = max(q, key=q.get)
    if r['order'] in ('VI -> HV', 'HV -> VI') and where == 'first' and q['between'] >= 0.5 * q['first']:
        return 'both tests (similar queues before and between)'
    first, second = {'VI -> HV': ('visual inspection', 'HV/LV test'), 'HV -> VI': ('HV/LV test', 'visual inspection')
                     }.get(r['order'], ('first test batch', 'second test'))
    if r['order'] in ('HV only', 'same batch'):
        return {'first': 'testing (VI + HV/LV in one batch)', 'between': 'testing',
                'release': 'release sign-off'}[where]
    return {'first': first, 'between': second, 'release': 'release sign-off'}[where]


def plot_capacity(tab, monthly, data_date):
    tab = tab.iloc[::-1].reset_index(drop=True)
    y = np.arange(len(tab))
    fig, ax = plt.subplots(figsize=(15, 0.9 * len(tab) + 2.8))
    steps = [('vi', 'visual inspection', BLUE, 'o', 0.22), ('hv', 'HV/LV test', GREEN, 's', 0.0),
             ('done', 'finished QC (released or failed)', ORANGE, 'D', -0.22)]
    for step, label, color, marker, off in steps:
        for yi, (_, r) in zip(y, tab.iterrows()):
            m = monthly[r['site']]
            v = m.loc[m['stocked'], step].dropna()
            if v.empty:
                continue
            ax.scatter(v, np.full(len(v), yi + off), s=28, color=color, alpha=0.45, marker=marker, edgecolor='none')
            ax.plot([v.median()] * 2, [yi + off - 0.09, yi + off + 0.09], color=color, lw=3)
            sus = r[f'{step}_sustained_3mo']
            if not pd.isna(sus):
                ax.scatter([sus], [yi + off], s=70, marker='|', color=INK, linewidths=2, zorder=5)
            ax.text(v.max() + 8, yi + off, f"{v.median():.0f} / {'-' if pd.isna(sus) else f'{sus:.0f}'} / {v.max():.0f}",
                    va='center', fontsize=9, color=INK)
        ax.scatter([], [], color=color, marker=marker, s=28, label=label)
    ax.scatter([], [], marker='|', color=INK, s=70, linewidths=2, label='best 3-month mean (3 stocked months in a row)')
    for yi, (_, r) in zip(y, tab.iterrows()):
        ax.text(1.0, yi, f"limit: {r['limiting_step']}   ({r['order']}, {r['stocked_months']} stocked months)",
                transform=ax.get_yaxis_transform(), ha='left', va='center', fontsize=10, color=INK)
    ax.set_yticks(y)
    ax.set_yticklabels(tab['site'], fontsize=13)
    ax.set_xlabel('PCBs per month in stocked months (dots = months, bar = median; labels: median / best 3-month mean / max)',
                  fontsize=11)
    ax.set_xlim(0, ax.get_xlim()[1] * 1.08)
    ax.set_title(f"Flex QC capacity when stocked (≥ {STOCK_MIN} untested PCBs waiting on ≥ {STOCKED_DAY_FRAC:.0%} of "
                 f"weekdays), since {PRODUCTION_START.strftime('%b %Y')}", fontsize=14, color=INK)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.1), ncol=4, fontsize=10.5, frameon=False)
    _style(ax)
    fig.text(0.01, -0.1, "Visual inspection = PCB_POPULATION.VISUAL_INSPECTION or PCB_QC.QUICK_TAB_CUTTING_INSPECTION by "
             "the QC site. 'limit' = where PCBs wait on stocked days: before the first test, between the tests or "
             "tested but not released.\nKEK omitted (arrival not recorded). Sites with one test stamp per upload batch "
             "count tests in the month they were uploaded.", fontsize=9.5, color=INK_MUTED, va='top')
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/flexqc_capacity.png")
    plt.close(fig)


def plot_queue_location(queues, data_date):
    sites = list(queues)
    ncol = 2
    nrow = int(np.ceil(len(sites) / ncol))
    fig, axes = plt.subplots(nrow, ncol, figsize=(16, 3.2 * nrow + 1), sharex=True)
    axes = axes.ravel()
    parts = [('waiting_first_test', 'waiting for first test', INK_MUTED),
             ('between_tests', 'between the two tests', BLUE), ('tested_not_released', 'tested, not released', ORANGE)]
    for ax, site in zip(axes, sites):
        q = queues[site]
        ax.stackplot(q.index, *[q[k] for k, _, _ in parts], colors=[c for *_, c in parts], alpha=0.85,
                     labels=[l for _, l, _ in parts], edgecolor='white', linewidth=0.3)
        ax.axhline(STOCK_MIN, color=INK, lw=0.8, ls=':')
        ax.set_title(site, fontsize=14, color=INK, loc='left')
        ax.tick_params(labelsize=9)
        _style(ax)
    for ax in axes[len(sites):]:
        ax.set_visible(False)
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc='upper center', bbox_to_anchor=(0.5, 1.0), ncol=3, fontsize=11, frameon=False)
    fig.suptitle(f"Where PCBs wait at each flex QC site (daily, since {PRODUCTION_START.strftime('%b %Y')}); "
                 f"dotted line = {STOCK_MIN} untested", fontsize=16, color=INK, y=1.03)
    fig.supylabel('PCBs at the site', fontsize=12)
    add_data_timestamp(fig, data_date)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(f"{OUT_DIR}/flexqc_queue_location.png")
    plt.close(fig)


def main():
    f, data_date = load_pcbs()
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(OUTPUT, exist_ok=True)
    pd.set_option('display.width', 250)
    pd.set_option('display.max_columns', 60)

    t = build_timeline(f)
    t.to_csv(f"{OUTPUT}/flexqc_pcbs.csv", index=False)
    flows = monthly_flow(t, data_date)
    tabs = {w: site_table(t, flows, data_date, w) for w in ('recent', 'production')}
    pd.concat(tabs.values()).round(3).to_csv(f"{OUTPUT}/flexqc_sites.csv", index=False)
    sites = list(tabs['recent']['site'])
    plot_monthly_flow(flows, sites, data_date)
    plot_cumulative(t, sites, data_date)
    trend = time_trend(t)
    plot_time_trend(trend, data_date)
    for w, tab in tabs.items():
        plot_time_breakdown(tab, data_date, w)
        plot_bottlenecks(tab, data_date, w)

    print(f"PCBs per QC site and outcome:\n{pd.crosstab(t['site'], t['outcome'])}\n")
    flow = ['site', 'inflow_pm', 'outflow_pm', 'net_pm', 'released', 'failed', 'fail_frac', 'failed_after_release',
            'fail_after_release_frac', 'fail_total_frac']
    times = ['site', 'n_released_window'] + [f'{s[0]}_median_d' for s in SEGMENTS] + \
            ['site_total_median_d', 'site_total_p75_d', 'dominant_segment']
    pace = ['site', 'batch_stamped', 'upload_batch_median', 'days_between_uploads', 'minutes_between_tests',
            'test_days_frac', 'tests_per_active_day', 'tests_peak_day_p90', 'hv_operators', 'hv_operators_eff']
    for w, tab in tabs.items():
        label = WINDOW_LABEL[w] or f'last {BOTTLENECK_MONTHS} full months / {WINDOW_DAYS} days'
        print(f"===== {label} =====")
        print("Flow per month:")
        print(tab[flow].round(2).to_string(index=False))
        print("Median days per segment (PCBs released in the window):")
        print(tab[times].round(1).to_string(index=False))
        print("HV/LV test pace:")
        print(tab[pace].round(2).to_string(index=False))
        print()
    print("Backlog now:")
    print(tabs['recent'][['site', 'wip', 'wip_tested_not_released', 'wip_age_median_d', 'wip_older_90d',
                          'littles_wait_d']].round(1).to_string(index=False))
    cap, queues, monthly = capacity_table(t, data_date)
    cap.round(2).to_csv(f"{OUTPUT}/flexqc_capacity.csv", index=False)
    plot_capacity(cap, monthly, data_date)
    plot_queue_location(queues, data_date)
    print(f"\nCapacity when stocked (PCBs / month, since {PRODUCTION_START}):")
    print(cap.drop(columns='stocked_list').round(1).to_string(index=False))
    for site, m in monthly.items():
        print(f"\n{site} monthly (stocked months marked):")
        print(m.assign(month=m.index.astype(str)).set_index('month').T.to_string())
    print("\nMedian days at site by quarter of release:")
    print(trend.pivot(index='quarter', columns='site', values='median').round(0).to_string())

if __name__ == "__main__":
    main()
