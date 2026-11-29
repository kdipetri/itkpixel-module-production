"""Capacity of the non-electrical production steps: wirebonding and parylene (quad modules).

Companion to analyze_etest_durations.py, from the test-level records.

Wirebonding (WIREBONDING.WIREBONDING, last CAPACITY_DAYS days, per institution)
  One timestamp per module plus MACHINE (the bonder), BONDING_JIG and OPERATOR_IDENTITY.
  The bonding time is MEASUREMENT_DATE, falling back to the record date when it is missing
  (ANL, OX, MPP) or stale (one value reused on modules whose record dates span > 7 days, e.g. CERN). There is no start/end, so no bonding duration. Per site:
  - bonders = distinct MACHINE names, modules per bonder per active day (mean, max),
  - working days used = share of weekdays in the window on which the bonder bonded anything,
  - operators (distinct and effective number 1 / sum(share^2)),
  - gap between consecutive modules on one bonder (same day, < 8 h) where the site records
    real times. Sites whose times repeat one value (date-only entry) are skipped, and a
    median gap < 10 min means bulk data entry rather than bonding time.
  Pull tests (WIREBOND_PULL_TEST): instrument and days from bonding to pull test.

Parylene (PARYLENE_COATING.PARYLENE, last PARYLENE_DAYS days, per coater)
  MEASUREMENT_DATE is the coating date (all modules of a batch share it), BATCH_NUMBER
  the coating batch and LOCATION the coater (free text, normalised via COATER_ALIASES).
  Per coater: batches, modules per batch, days between batches, modules per month, and
  per module days from masking (PARYLENE_MASKING.DE_MASKING) to coating and from coating
  to unmasking (PARYLENE_UNMASKING.DE_MASKING); these include shipping to the coater.
  Masking / unmasking per site: modules per active day and operators (OPERATOP_IDENTITY,
  sic).

Outputs (plots/process/):
  wirebonding_capacity.png    per site: modules per bonder-day, working days used, operators
  parylene_capacity.png       per coater: batch size, batches and modules per month, turnaround
  parylene_batches.png        coating batches over time per coater (marker area = modules)
and output/wirebonding_capacity.csv, output/parylene_coaters.csv, output/parylene_masking_sites.csv.
"""
import os

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from analyze_etest_durations import CAPACITY_DAYS, GREEN, PARQUET, _effective
from analyze_stage_durations import BLUE, CLUSTER_COLORS, CLUSTERS, INK, INK_MUTED, ORANGE, _cluster_name
from itkprod.clusters import apply_cern_japan_cluster
from itkprod.components import filter_components, load_data
from itkprod.clusters import map_institution_to_group
from itkprod.plotting import add_data_timestamp
from itkprod.paths import study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

OUT_DIR = f"{OUTPUT}/process"
PARYLENE_DAYS = 365   # coating batches are few; use a year
MIN_MODULES = 20
WB = 'MODULE.MODULE/WIREBONDING.'
COATER_ALIASES = {  # lower-case letters only -> coater
    'japanscs': 'Japan SCS', 'aps': 'APS', 'anl': 'ANL', 'argonne': 'ANL', 'liv': 'Liverpool',
    'liverpool': 'Liverpool', 'scsch': 'SCS CH', 'scs': 'SCS CH', 'sce': 'SCS CH', 'ijclab': 'IJCLab',
    'mpp': 'MPP', 'mppmunich': 'MPP', 'infnmilano': 'INFN Milano', 'infnmi': 'INFN Milano', 'irfu': 'IRFU',
}


def _ts(s):
    return pd.to_datetime(s, utc=True, errors='coerce', format='ISO8601')


def _read(modules, prefix, fields):
    t = pq.read_table(PARQUET, columns=['MODULE.serialNumber'] + [prefix + f for f in fields]).to_pandas()
    t.columns = ['serialNumber'] + fields
    return modules.merge(t, on='serialNumber')


def _site_label(inst):
    c = map_institution_to_group(inst)
    return f"{inst} ({_cluster_name(c)})" if c else inst


def _site_order(insts):
    order = {c: i for i, c in enumerate(CLUSTERS)}
    return sorted(insts, key=lambda i: (order.get(map_institution_to_group(i), 99), i))


def _style(ax):
    ax.grid(axis='y', visible=False)
    ax.tick_params(axis='x', labelsize=10)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)


# ---------------------------------------------------------------- wirebonding

def wirebonding_table(modules, data_date, days=CAPACITY_DAYS):
    since = pd.Timestamp(data_date, tz='UTC') - pd.Timedelta(days=days)
    wb = _read(modules, WB + 'WIREBONDING.', ['institution_code', 'MEASUREMENT_DATE', 'date', 'MACHINE',
                                              'BONDING_JIG', 'OPERATOR_IDENTITY'])
    meas, rec = _ts(wb['MEASUREMENT_DATE']), _ts(wb['date'])
    spread = rec.groupby([wb['institution_code'], meas]).transform(lambda x: (x.max() - x.min()).days)
    size = rec.groupby([wb['institution_code'], meas]).transform('size')
    stale = (spread > 7) & (size >= 3)
    wb['t'] = meas.where(meas.notna() & ~stale, rec)
    wb = wb[wb['t'] >= since].dropna(subset=['institution_code'])
    wb['machine'] = wb['MACHINE'].str.strip().str.lower().replace({'': np.nan, 'none': np.nan, 'n/a': np.nan})
    pull = _read(modules, WB + 'WIREBOND_PULL_TEST.', ['MEASUREMENT_DATE', 'INSTRUMENT'])
    pull['pull_t'] = _ts(pull['MEASUREMENT_DATE'])
    wb = wb.merge(pull[['serialNumber', 'pull_t', 'INSTRUMENT']], on='serialNumber', how='left')
    weekdays = np.busday_count(since.date(), pd.Timestamp(data_date).date())

    rows = []
    for inst, g in wb.groupby('institution_code'):
        if len(g) < MIN_MODULES:
            continue
        g = g.assign(machine=g['machine'].fillna('(unnamed)'))
        per_day = g.groupby(['machine', g['t'].dt.date]).size()
        days_used = per_day.groupby(level=0).size()
        tod = g['t'].dt.strftime('%H:%M')
        timed = tod.map(tod.value_counts()) / len(g) < 0.2  # a repeated time of day = date-only entry
        gaps = []
        for _, h in g[timed].sort_values('t').groupby('machine'):
            d = h['t'].diff().dt.total_seconds() / 3600
            gaps += d[(d > 0) & (d < 8)].tolist()
        gaps = pd.Series(gaps, dtype=float)
        gap = gaps.median() if timed.mean() >= 0.5 and len(gaps) >= 20 else np.nan
        lag = (g['pull_t'] - g['t']).dt.total_seconds() / 86400
        rows.append({
            'institution': inst, 'modules': len(g), 'bonders': g['machine'].nunique(),
            'bonder_names': '; '.join(f"{k} ({v})" for k, v in g['machine'].value_counts().head(4).items()),
            'jig': g['BONDING_JIG'].dropna().mode().iloc[0] if g['BONDING_JIG'].notna().any() else '',
            'per_bonder_day': per_day.mean(), 'per_bonder_day_max': per_day.max(),
            'working_days_used': (days_used / weekdays).max(),  # busiest bonder
            'operators': g['OPERATOR_IDENTITY'].nunique(), 'operators_eff': _effective(g['OPERATOR_IDENTITY']),
            'timed_frac': timed.mean(), 'consecutive_gap_h': gap,
            'entry': 'date only' if timed.mean() < 0.5 else ('bulk entry' if gap < 10 / 60 else
                                                              ('' if not np.isnan(gap) else 'too few gaps')),
            'pull_instrument': g['INSTRUMENT'].dropna().mode().iloc[0] if g['INSTRUMENT'].notna().any() else '',
            'bond_to_pull_d': lag[lag >= 0].median(),
        })
    return pd.DataFrame(rows)


def plot_wirebonding(tab, data_date, days=CAPACITY_DAYS):
    insts = _site_order(tab['institution'])[::-1]
    tab = tab.set_index('institution').reindex(insts)
    y = np.arange(len(insts))
    fig, axes = plt.subplots(1, 4, figsize=(20, 0.55 * len(insts) + 3), sharey=True)

    ax = axes[0]
    cap = 60  # date-only sites can log a whole batch on one day; clip so the rest stays readable
    ax.barh(y, tab['per_bonder_day'].clip(upper=cap), height=0.55, color=BLUE, edgecolor='white', linewidth=1.5,
            label='mean')
    ax.plot(tab['per_bonder_day_max'].clip(upper=cap), y, 'D', ms=7, mfc='white', mec=INK, mew=1.5, label='max')
    for yi, (_, r) in zip(y, tab.iterrows()):
        ax.text(min(r['per_bonder_day_max'], cap) + 2.5, yi,
                f"{r['per_bonder_day']:.1f} (max {r['per_bonder_day_max']:.0f})", va='center', fontsize=9.5, color=INK)
    ax.set_xlim(0, cap * 1.45)
    ax.set_title('Modules per bonder\nper active day', fontsize=14, color=INK)
    ax.legend(loc='lower right', fontsize=10)

    ax = axes[1]
    ax.barh(y, 100 * tab['working_days_used'], height=0.55, color=GREEN, edgecolor='white', linewidth=1.5)
    for yi, (_, r) in zip(y, tab.iterrows()):
        ax.text(100 * r['working_days_used'] + 1.5, yi, f"{100 * r['working_days_used']:.0f}%  ({r['bonders']:.0f} bonder"
                + ('s' if r['bonders'] != 1 else '') + ')', va='center', fontsize=9.5, color=INK)
    ax.set_xlim(0, 100)
    ax.set_title('Weekdays the busiest bonder\nwas used', fontsize=14, color=INK)

    ax = axes[2]
    ax.barh(y, tab['operators_eff'], height=0.55, color=ORANGE, edgecolor='white', linewidth=1.5)
    for yi, (_, r) in zip(y, tab.iterrows()):
        ax.text(r['operators_eff'] + 0.1, yi, f"{r['operators_eff']:.1f}  ({r['operators']:.0f} name{'s' if r['operators'] != 1 else ''})",
                va='center', fontsize=9.5, color=INK)
    ax.set_xlim(0, tab['operators_eff'].max() * 1.6)
    ax.set_title('Operators\n(effective number)', fontsize=14, color=INK)

    ax = axes[3]
    ax.barh(y, 60 * tab['consecutive_gap_h'].where(tab['entry'] == ''), height=0.55, color=BLUE,
            edgecolor='white', linewidth=1.5)
    for yi, (_, r) in zip(y, tab.iterrows()):
        txt = f"{60 * r['consecutive_gap_h']:.0f} min" if r['entry'] == '' else r['entry']
        x = 60 * r['consecutive_gap_h'] if r['entry'] == '' else 0
        ax.text(x + 2, yi, txt, va='center', fontsize=9.5, color=INK if r['entry'] == '' else INK_MUTED)
    ax.set_xlim(0, max(120, 60 * tab['consecutive_gap_h'].where(tab['entry'] == '').max() * 1.4))
    ax.set_title('Gap between consecutive\nmodules on one bonder', fontsize=14, color=INK)
    ax.set_xlabel('Minutes (median, same day)', fontsize=11)

    for ax in axes:
        _style(ax)
    axes[0].set_yticks(y)
    axes[0].set_yticklabels([_site_label(i) for i in insts], fontsize=11)
    fig.suptitle(f'Wirebonding capacity per site, quads, last {days} days', fontsize=17, color=INK, y=1.02)
    fig.text(0.01, -0.03,
             "From WIREBONDING.MEASUREMENT_DATE (or the record date) and MACHINE: one timestamp per module. 'date only': the site records "
             "no time of day; 'bulk entry': consecutive records < 10 min apart,\nso the gap is data entry, not bonding "
             f"time. Effective operators = 1 / sum(share^2). Sites with < {MIN_MODULES} modules in the window omitted.",
             fontsize=10, color=INK_MUTED, va='top')
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/wirebonding_capacity.png")
    plt.close(fig)


# ---------------------------------------------------------------- parylene

def parylene_records(modules):
    pa = _read(modules, 'MODULE.MODULE/PARYLENE_COATING.PARYLENE.',
               ['institution_code', 'MEASUREMENT_DATE', 'BATCH_NUMBER', 'LOCATION'])
    pa['coat'] = _ts(pa['MEASUREMENT_DATE'])
    pa = pa.dropna(subset=['coat'])
    key = pa['LOCATION'].fillna('').str.lower().str.replace(r'[^a-z]', '', regex=True)
    pa['coater'] = key.map(COATER_ALIASES)
    pa['batch'] = pa['BATCH_NUMBER'].astype(str).str.strip().str.lower()
    for stage, col in (('PARYLENE_MASKING', 'mask'), ('PARYLENE_UNMASKING', 'unmask')):
        dm = _read(modules, f'MODULE.MODULE/{stage}.DE_MASKING.', ['MEASUREMENT_DATE', 'institution_code',
                                                                   'OPERATOP_IDENTITY'])
        dm = dm.rename(columns={'MEASUREMENT_DATE': f'{col}_raw', 'institution_code': f'{col}_site',
                                'OPERATOP_IDENTITY': f'{col}_operator'})
        pa = pa.merge(dm.drop(columns='cluster'), on='serialNumber', how='left')
        pa[col] = _ts(pa[f'{col}_raw'])
    pa['mask_to_coat_d'] = (pa['coat'] - pa['mask']).dt.total_seconds() / 86400
    pa['coat_to_unmask_d'] = (pa['unmask'] - pa['coat']).dt.total_seconds() / 86400
    return pa


def coater_table(pa, data_date, days=PARYLENE_DAYS):
    since = pd.Timestamp(data_date, tz='UTC') - pd.Timedelta(days=days)
    r = pa[(pa['coat'] >= since) & pa['coater'].notna()]
    batches = r.groupby(['coater', 'batch']).agg(n=('serialNumber', 'size'), t=('coat', 'min'))
    rows = []
    for coater, b in batches.groupby(level=0):
        m = r[r['coater'] == coater]
        if len(m) < MIN_MODULES:
            continue
        cadence = b['t'].sort_values().diff().dt.total_seconds().div(86400)
        mc, cu = m['mask_to_coat_d'], m['coat_to_unmask_d']
        rows.append({
            'coater': coater, 'batches': len(b), 'modules': len(m),
            'batch_median': b['n'].median(), 'batch_max': b['n'].max(),
            'days_between_batches': cadence.median(),
            'batches_per_month': len(b) / days * 365.25 / 12, 'modules_per_month': len(m) / days * 365.25 / 12,
            'mask_to_coat_d': mc[mc >= 0].median(), 'mask_to_coat_p75': mc[mc >= 0].quantile(.75),
            'coat_to_unmask_d': cu[cu >= 0].median(), 'coat_to_unmask_p75': cu[cu >= 0].quantile(.75),
            'clients': ', '.join(sorted(m['institution_code'].dropna().unique())),
        })
    return pd.DataFrame(rows).sort_values('modules', ascending=False).reset_index(drop=True), r


def masking_site_table(pa, data_date, days=CAPACITY_DAYS):
    since = pd.Timestamp(data_date, tz='UTC') - pd.Timedelta(days=days)
    rows = []
    for step in ('mask', 'unmask'):
        d = pa[pa[step] >= since].dropna(subset=[f'{step}_site'])
        for site, g in d.groupby(f'{step}_site'):
            if len(g) < MIN_MODULES:
                continue
            per_day = g.groupby(g[step].dt.date).size()
            rows.append({'site': site, 'step': step, 'modules': len(g), 'active_days': per_day.size,
                         'per_active_day': per_day.mean(), 'max_day': per_day.max(),
                         'operators': g[f'{step}_operator'].nunique(),
                         'operators_eff': _effective(g[f'{step}_operator'])})
    return pd.DataFrame(rows)


def plot_parylene(tab, data_date, days=PARYLENE_DAYS):
    tab = tab.iloc[::-1].reset_index(drop=True)
    y = np.arange(len(tab))
    fig, axes = plt.subplots(1, 4, figsize=(20, 0.6 * len(tab) + 3), sharey=True)

    ax = axes[0]
    ax.barh(y, tab['batch_median'], height=0.55, color=BLUE, edgecolor='white', linewidth=1.5, label='median')
    ax.plot(tab['batch_max'], y, 'D', ms=7, mfc='white', mec=INK, mew=1.5, label='max')
    for yi, (_, r) in zip(y, tab.iterrows()):
        ax.text(r['batch_max'] + 1.5, yi, f"{r['batch_median']:.0f} (max {r['batch_max']:.0f})", va='center',
                fontsize=9.5, color=INK)
    ax.set_xlim(0, tab['batch_max'].max() * 1.4)
    ax.set_title('Modules per coating batch', fontsize=14, color=INK)
    ax.legend(loc='lower right', fontsize=10)

    ax = axes[1]
    ax.barh(y, tab['batches_per_month'], height=0.55, color=GREEN, edgecolor='white', linewidth=1.5)
    for yi, (_, r) in zip(y, tab.iterrows()):
        ax.text(r['batches_per_month'] + 0.08, yi, f"{r['batches_per_month']:.1f}  (every {r['days_between_batches']:.0f} d)",
                va='center', fontsize=9.5, color=INK)
    ax.set_xlim(0, tab['batches_per_month'].max() * 1.7)
    ax.set_title('Batches per month\n(median days between batches)', fontsize=14, color=INK)

    ax = axes[2]
    ax.barh(y, tab['modules_per_month'], height=0.55, color=ORANGE, edgecolor='white', linewidth=1.5)
    for yi, (_, r) in zip(y, tab.iterrows()):
        ax.text(r['modules_per_month'] + 2, yi, f"{r['modules_per_month']:.0f}", va='center', fontsize=9.5, color=INK)
    ax.set_xlim(0, tab['modules_per_month'].max() * 1.25)
    ax.set_title('Modules coated per month', fontsize=14, color=INK)

    ax = axes[3]
    d = 0.17
    for col, color, marker, off, label in (('mask_to_coat', BLUE, 'o', d, 'masking → coating'),
                                           ('coat_to_unmask', GREEN, 's', -d, 'coating → unmasking')):
        ax.barh(y + off, tab[f'{col}_d'], height=0.32, color=color, edgecolor='white', linewidth=1.5, label=label)
        for yi, v in zip(y + off, tab[f'{col}_d']):
            if not pd.isna(v):
                ax.text(v + 0.5, yi, f"{v:.0f} d" if v >= 1 else f"{24 * v:.0f} h", va='center', fontsize=9, color=INK)
    ax.set_xlim(0, np.nanmax(tab[['mask_to_coat_d', 'coat_to_unmask_d']].values) * 1.25)
    ax.set_title('Turnaround per module\n(median, incl. shipping)', fontsize=14, color=INK)
    ax.set_xlabel('Days', fontsize=11)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.1), ncol=2, fontsize=10, frameon=False)

    for ax in axes:
        _style(ax)
    axes[0].set_yticks(y)
    axes[0].set_yticklabels([f"{r['coater']}\n{r['clients']}" if len(r['clients']) < 30 else
                             f"{r['coater']}\n{r['clients'][:28]}…" for _, r in tab.iterrows()], fontsize=10.5)
    fig.suptitle(f'Parylene coating per coater, quads, last {days} days', fontsize=17, color=INK, y=1.02)
    fig.text(0.01, -0.06,
             "Coater = PARYLENE.LOCATION (normalised), batch = BATCH_NUMBER, coating date = PARYLENE.MEASUREMENT_DATE. "
             "Second line: institutions sending modules.\nMasking / unmasking dates from DE_MASKING at the PARYLENE_MASKING / "
             "_UNMASKING stages; turnaround includes shipping to and from the coater.",
             fontsize=10, color=INK_MUTED, va='top')
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/parylene_capacity.png")
    plt.close(fig)


def plot_parylene_batches(recent, tab, data_date, days=PARYLENE_DAYS):
    coaters = list(tab['coater'])[::-1]
    b = recent[recent['coater'].isin(coaters)].groupby(['coater', 'batch']).agg(n=('serialNumber', 'size'),
                                                                                t=('coat', 'min')).reset_index()
    fig, ax = plt.subplots(figsize=(14, 0.55 * len(coaters) + 2.2))
    for i, c in enumerate(coaters):
        s = b[b['coater'] == c]
        color = CLUSTER_COLORS[(len(coaters) - 1 - i) % len(CLUSTER_COLORS)]
        ax.scatter(s['t'].dt.tz_localize(None), [i] * len(s), s=12 * s['n'], color=color, alpha=0.75,
                   edgecolor='white', linewidth=1)
    for n in (5, 20, 50):
        ax.scatter([], [], s=12 * n, color=INK_MUTED, alpha=0.5, edgecolor='white', label=f'{n} modules')
    ax.set_yticks(range(len(coaters)))
    ax.set_yticklabels(coaters, fontsize=12)
    ax.set_ylim(-0.7, len(coaters) - 0.3)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.08), ncol=3, fontsize=10, frameon=False,
              labelspacing=1.5, borderpad=1)
    ax.set_title(f'Parylene coating batches, last {days} days (marker area = modules in the batch)',
                 fontsize=15, color=INK)
    ax.grid(axis='y', visible=False)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/parylene_batches.png")
    plt.close(fig)


def main():
    module_df, bm_df, flex_df, data_date = load_data()
    module_df, bm_df, flex_df = filter_components(module_df, bm_df, flex_df)
    module_df, bm_df = apply_cern_japan_cluster(module_df, bm_df)
    quads = module_df[module_df['MODULE.type_code'].str.contains('QUAD', na=False)]
    modules = quads[['MODULE.serialNumber', 'MODULE.cluster_code']].rename(
        columns={'MODULE.serialNumber': 'serialNumber', 'MODULE.cluster_code': 'cluster'})

    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(OUTPUT, exist_ok=True)
    pd.set_option('display.width', 250)
    pd.set_option('display.max_colwidth', 60)

    wb = wirebonding_table(modules, data_date)
    plot_wirebonding(wb, data_date)
    wb.round(3).to_csv(f"{OUTPUT}/wirebonding_capacity.csv", index=False)
    print(f"Wirebonding per site, last {CAPACITY_DAYS} days:")
    print(wb.round(2).to_string(index=False))

    pa = parylene_records(modules)
    coaters, recent = coater_table(pa, data_date)
    plot_parylene(coaters, data_date)
    plot_parylene_batches(recent, coaters, data_date)
    coaters.round(2).to_csv(f"{OUTPUT}/parylene_coaters.csv", index=False)
    print(f"\nParylene coaters, last {PARYLENE_DAYS} days:")
    print(coaters.round(1).to_string(index=False))

    ms = masking_site_table(pa, data_date)
    ms.round(2).to_csv(f"{OUTPUT}/parylene_masking_sites.csv", index=False)
    print(f"\nMasking / unmasking per site, last {CAPACITY_DAYS} days:")
    print(ms.round(1).to_string(index=False))


if __name__ == "__main__":
    main()
