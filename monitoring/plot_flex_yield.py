"""Flex QC yield (website Flexes page, All QC Sites → Yield tab), from data/df_pixel_flex.parquet via pcb_parquet.

Population: production flexes delivered to a flex QC site (pcb_parquet.pcb_frame), without the bare Tecnomec
batches. Outcome = pcb_parquet.final_outcome (graveyard > cleared after the last Unhappy = Ready > Unhappy).
Yield = Ready / decided (Ready + Unhappy + Graveyard); flexes not decided yet are left out.

Failure cause of an Unhappy / Graveyard flex = the first of its failed test groups in CAUSES order (mechanical,
HV / LV, visual, module site; latest run of each test), else 'No failed test recorded'.

Outputs (web/plots/pcb/):
  07_yield_by_batch.png              top: Ready / decided and Assembled / decided per batch (oldest left);
                                     bottom: status of all delivered flexes (assembled / ready / unhappy /
                                     graveyard / open), as in the module yield-by-batch plots
  07_yield_by_site.png               same per QC site; dashed lines = all QC sites
  07_yield_by_site_quarter.png       yield per QC site vs. delivery quarter (cohorts >= 80% decided)
  07_yield_batch_x_site.png          yield heatmap, QC site (y) × batch (x), red→green, n per cell
  07_causes_pareto.png               failed flexes per cause, split Unhappy / Graveyard (not on the page)
  07_causes_by_batch.png             % of decided flexes failing per cause, per batch
  07_causes_by_site.png              same per QC site
  07_yield_table.csv                 batch × site counts
"""
import os

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from pcb_parquet import (OUTCOME_COLOR, OUTPUT_DIR, QC_TESTS, SITE_COLOR, SITE_LABEL, SITE_ORDER, VENDOR_COLOR,
                         build_pcb_data, data_timestamp, pcb_frame)
from itkprod.plotting import add_data_timestamp

plt.rcParams.update({'font.size': 11, 'axes.titlesize': 13, 'axes.labelsize': 11, 'savefig.dpi': 300,
                     'savefig.bbox': 'tight'})
plt.style.use('seaborn-v0_8-whitegrid')

FAILED = ['Unhappy', 'Graveyard']
DECIDED = ['Ready'] + FAILED
VENDORS = ['Norbit', 'GO', 'HR']
MIN_DECIDED_FRAC = 0.8   # delivery-quarter cohorts are shown once this share is decided
YIELD_VMIN = 0           # heatmap colour scale: 0-100%
MIN_N = 10            # heatmap cells / quarter points with fewer decided flexes are greyed out / dropped
# Failed tests grouped by what they check (user, 2026-12-08). The three visual inspections are one check that the
# QC sites file in different slots (PUC under PCB_POPULATION, Lecce under PCB_RECEPTION, Siegen / UK under the
# tab-cutting and gross-defect inspection); the bare-PCB reception tests and the post-population dowel check count
# as QC too.
CAUSE_LABEL = {
    'PCB_POPULATION.VISUAL_INSPECTION': 'QC: visual inspection',
    'PCB_RECEPTION.VISUAL_INSPECTION': 'QC: visual inspection',
    'PCB_QC.QUICK_TAB_CUTTING_INSPECTION': 'QC: visual inspection',
    'PCB_QC.HV_LV_TEST': 'QC: HV / LV test',
    'PCB_RECEPTION.LAYER_THICKNESS': 'QC: layer thickness',
    'PCB_RECEPTION.DOWEL_TOLERANCE_CHECK': 'QC: dowel tolerance',
    'PCB_QC.DOWEL_TOLERANCE_CHECK': 'QC: dowel tolerance',
    'PCB_RECEPTION.METROLOGY': 'QC: metrology',
    'PCB_RECEPTION_MODULE_SITE.VISUAL_INSPECTION': 'Module site: visual inspection',
    'PCB_RECEPTION_MODULE_SITE.METROLOGY': 'Module site: metrology',
    'PCB_RECEPTION_MODULE_SITE.MASS': 'Module site: mass',
}
NO_TEST = 'No failed test recorded'
# Test order (user, 2026-12-08): mechanical first, then HV / LV, then visual, then the module-site tests. It is the
# stacking / legend order and the priority for a flex with several failed tests (counted under the first group).
CAUSES = ['QC: dowel tolerance', 'QC: layer thickness', 'QC: metrology', 'QC: HV / LV test', 'QC: visual inspection',
          'Module site: visual inspection', 'Module site: metrology', 'Module site: mass', NO_TEST]
# colours in test order (user, 2026-12-08): mechanical QC tests one red → orange family, HV / LV purple, visual blue,
# module-site tests one teal / green family; checked with the dataviz palette validator (CVD + normal vision)
CAUSE_COLOR = dict(zip(CAUSES, ['#a51d1d', '#e0531f', '#f5a03c', '#7b3fc4', '#2f8fe8',
                                '#00735c', '#1fb38f', '#86dcc6', '#c2c2c2']))


def cause(row):
    groups = {CAUSE_LABEL[t] for t in row['failed_tests'] if t in CAUSE_LABEL}
    return next((c for c in CAUSES if c in groups), NO_TEST)


def load():
    p = pcb_frame(build_pcb_data())
    p = p[p['family'] != 'Tecnomec'].copy()
    p['cause'] = p.apply(cause, axis=1).where(p['outcome'].isin(FAILED))
    return p


def batch_order(p):
    """Batches newest population date first (same order as the Batch Status grid)."""
    d = p.groupby('batch')['batch_date'].min().sort_values(ascending=False)
    return list(d.index)


def save(fig, name, date, stamp=True):
    if stamp:
        add_data_timestamp(fig, date)
    fig.savefig(os.path.join(OUTPUT_DIR, name))
    plt.close(fig)


def yield_pct(d):
    n = d['outcome'].isin(DECIDED).sum()
    return (100 * (d['outcome'] == 'Ready').sum() / n if n else np.nan), n


STATUS = [('Ready, assembled', OUTCOME_COLOR['Ready, assembled']), ('Ready, not assembled', OUTCOME_COLOR['Ready']),
          ('Unhappy', OUTCOME_COLOR['Unhappy']), ('Graveyard', OUTCOME_COLOR['Graveyard']),
          ('Open (not decided yet)', OUTCOME_COLOR['Not decided yet'])]
LINES = [('Ready / decided', OUTCOME_COLOR['Ready'], 'Ready, assembled|Ready, not assembled'),
         ('Assembled / decided', OUTCOME_COLOR['Ready, assembled'], 'Ready, assembled')]
RELIABLE_N = 20          # yield points are hollow below this many decided flexes ...
RELIABLE_DECIDED = 0.5   # ... or below this share of the group decided (as in the module yield plots)


def status(d):
    """Counts per STATUS segment. Assembled = Ready flexes that went into a module."""
    asm = d['assembled_ts'].notna()
    ready = d['outcome'] == 'Ready'
    return {'Ready, assembled': int((ready & asm).sum()), 'Ready, not assembled': int((ready & ~asm).sum()),
            'Unhappy': int((d['outcome'] == 'Unhappy').sum()), 'Graveyard': int((d['outcome'] == 'Graveyard').sum()),
            'Open (not decided yet)': int((~d['outcome'].isin(DECIDED)).sum())}


def yield_panels(groups, labels, title, xlabel, name, date, label_colors=None, dividers=(), bold=(), reference=None,
                 figsize=None, legend_below=False, total_last=False):
    """Module-yield-plot layout: top = Ready / decided and Assembled / decided per group (hollow = unreliable),
    bottom = status of all flexes in the group (share), labelled with the % decided."""
    st = pd.DataFrame([status(d) for _, d in groups])
    n_all = st.sum(axis=1).to_numpy(float)
    n_dec = (n_all - st['Open (not decided yet)']).to_numpy(float)
    x = np.arange(len(groups))
    fig, (ax, ax2) = plt.subplots(2, 1, sharex=True, figsize=figsize or (max(9, 0.42 * len(groups) + 4), 6.5),
                                  constrained_layout=True, gridspec_kw={'height_ratios': [2, 1]})
    ax.set_title(title, loc='left', fontsize=13)
    with np.errstate(invalid='ignore', divide='ignore'):
        reliable = (n_dec >= RELIABLE_N) & (n_dec / n_all >= RELIABLE_DECIDED)
        for lab, color, cols in LINES:
            y = 100 * st[cols.split('|')].sum(axis=1).to_numpy(float) / np.where(n_dec > 0, n_dec, np.nan)
            # total_last: the last group is the total, behind a dotted divider and not joined to the line
            nl = len(x) - 1 if total_last else len(x)
            ax.plot(x[:nl], y[:nl], color=color, linewidth=2, zorder=2)
            ax.scatter(x, y, s=60, facecolors=[color if r else 'white' for r in reliable], edgecolors=color,
                       linewidths=1.8, zorder=3)
            ax.plot([], [], marker='o', color=color, markersize=8, linewidth=2, label=lab)
            if reference is not None:      # dashed line: the same ratio over the reference population
                rs = status(reference)
                rd = sum(rs.values()) - rs['Open (not decided yet)']
                ry = 100 * sum(rs[c] for c in cols.split('|')) / rd
                ax.axhline(ry, color=color, linestyle='--', linewidth=1.3, zorder=1,
                           label=f'{lab}, all QC sites ({ry:.0f}%)')
    ax.set_ylim(0, 105)
    ax.set_ylabel('% of decided flexes')
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f'{v:.0f}%'))
    ax.grid(axis='x', visible=False)

    bottom = np.zeros(len(x))
    for lab, color in STATUS:
        v = np.where(n_all > 0, st[lab].to_numpy(float) / np.where(n_all > 0, n_all, 1), 0)
        ax2.bar(x, v, bottom=bottom, color=color, width=0.72, edgecolor='white', linewidth=0.6, label=lab, zorder=2)
        bottom += v
    rot = 90 if len(x) > 14 else 0
    for xi, nd, na in zip(x, n_dec, n_all):
        ax2.text(xi, 1.02, f'{100 * nd / na:.0f}% of {int(na):,}' if not rot else f' {100 * nd / na:.0f}%',
                 ha='center', va='bottom', fontsize=7.5, color='#333333', rotation=rot)
    ax2.set_ylim(0, 1.45 if rot else 1.25)
    ax2.set_yticks([0, 0.5, 1])
    ax2.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f'{v:.0%}'))
    ax2.set_ylabel('Status (share of\nall flexes delivered)')
    ax2.grid(axis='x', visible=False)
    ax2.set_xlim(-0.7, len(x) - 0.3)
    ax2.set_xticks(x)
    ax2.set_xticklabels(labels, rotation=90 if len(labels) > 8 else 0, fontsize=9 if len(labels) > 8 else 11)
    ax2.set_xlabel(xlabel)
    for t, lab in zip(ax2.get_xticklabels(), labels):
        if label_colors:
            t.set_color(label_colors.get(lab, '#191919'))
        if lab in bold:
            t.set_fontweight('bold')
    for a in (ax, ax2):
        for d in dividers:
            a.axvline(d, color='#999999', linewidth=0.8, linestyle='--', zorder=1)
        if total_last:
            a.axvline(len(x) - 1.5, color='#555555', linewidth=1.2, linestyle=':', zorder=1)

    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    hollow = plt.Line2D([], [], marker='o', linestyle='', markerfacecolor='white', markeredgecolor='#555555',
                        markersize=8)
    if legend_below:     # compact: no hollow note when every group is reliable
        note = [] if reliable.all() else [hollow]
        fig.legend(h1 + note + h2, l1 + [f'Hollow: < {RELIABLE_N} decided or < {RELIABLE_DECIDED:.0%} decided'][:len(note)]
                   + l2, loc='outside lower center', ncol=3, fontsize=9, frameon=False)
        ax.text(1, 1.01, f'Data: {date}', transform=ax.transAxes, ha='right', va='bottom', fontsize=9, color='gray')
    else:
        fig.legend(h1 + [hollow] + h2[::-1],
                   l1 + [f'Hollow: < {RELIABLE_N} decided\nor < {RELIABLE_DECIDED:.0%} decided'] + l2[::-1],
                   loc='outside right center', fontsize=9, frameon=True)
    save(fig, name, date, stamp=not legend_below)


def plot_by_batch(p, date):
    order = batch_order(p)[::-1]                    # oldest left, as in the module yield-by-batch plots
    when = p.groupby('batch')['batch_date'].min()
    labels = [f'{b} ({when[b]:%b %y})' for b in order]
    yield_panels([(b, p[p['batch'] == b]) for b in order], labels, 'Flex QC yield by batch',
                 'Flex batch (in order of population date)', '07_yield_by_batch.png', date)


def plot_by_site(p, date):
    """Integrated yield per QC site, plus an All QC sites column. Site × batch detail is on 07_yield_batch_x_site."""
    sites = [s for s in SITE_ORDER if (p['site'] == s).any()]
    yield_panels([(s, p[p['site'] == s]) for s in sites] + [('all', p)],
                 [SITE_LABEL[s] for s in sites] + ['All QC sites'], 'Flex QC yield by QC site', 'QC site',
                 '07_yield_by_site.png', date, bold=('All QC sites',), figsize=(8, 7), legend_below=True,
                 total_last=True)


def plot_site_quarter(p, date):
    """Yield of each delivery-quarter cohort per QC site. A quarter is shown once >= MIN_DECIDED_FRAC of its
    flexes are decided (failures are often signed off later than passes, so young cohorts look too good/bad)."""
    d = p.copy()
    d['q'] = d['delivered_ts'].dt.to_period('Q')
    quarters = pd.period_range(d['q'].min(), d['q'].max(), freq='Q')
    x = np.arange(len(quarters))

    def cohort(g):
        s = g.groupby('q')['outcome'].agg(n='size', dec=lambda o: o.isin(DECIDED).sum(),
                                          ready=lambda o: (o == 'Ready').sum()).reindex(quarters)
        return s[(s['dec'] >= MIN_N) & (s['dec'] >= MIN_DECIDED_FRAC * s['n'])]

    fig, ax = plt.subplots(figsize=(8, 5))
    for site in SITE_ORDER:
        s = cohort(d[d['site'] == site])
        if s.empty:
            continue
        xi = [quarters.get_loc(q) for q in s.index]
        ax.plot(xi, 100 * s['ready'] / s['dec'], marker='o', markersize=6, linewidth=2, color=SITE_COLOR[site],
                label=f'{SITE_LABEL[site]} ({int(s["dec"].sum()):,} decided)')
    s = cohort(d)
    ax.plot([quarters.get_loc(q) for q in s.index], 100 * s['ready'] / s['dec'], color='#191919', linewidth=1.5,
            linestyle='--', marker='s', markersize=5, label=f'All QC sites ({int(s["dec"].sum()):,})')
    ax.set_xticks(x)
    ax.set_xticklabels([f'{q.year} Q{q.quarter}' for q in quarters])
    ax.set_ylim(0, 100)
    ax.set_ylabel('QC yield (% Ready of decided)')
    ax.set_xlabel('Quarter delivered to the QC site')
    ax.set_title(f'Flex QC yield by site and delivery quarter\n(cohorts with ≥ {MIN_N} decided and '
                 f'≥ {MIN_DECIDED_FRAC:.0%} of flexes decided)', loc='left', fontsize=12)
    ax.legend(loc='lower left', fontsize=9, frameon=True)
    save(fig, '07_yield_by_site_quarter.png', date)


def plot_batch_site(p, date):
    order = batch_order(p)[::-1]                    # oldest left
    sites = [s for s in SITE_ORDER if (p['site'] == s).any()]
    d = p[p['outcome'].isin(DECIDED)]
    n = d.groupby(['site', 'batch']).size().unstack().reindex(index=sites, columns=order)
    ready = d[d['outcome'] == 'Ready'].groupby(['site', 'batch']).size().unstack().reindex(index=sites,
                                                                                             columns=order)
    y = 100 * ready.fillna(0) / n
    table = pd.concat({'decided': n.T.fillna(0).astype(int), 'ready': ready.T.fillna(0).astype(int),
                       'yield_pct': y.T.round(1)}, axis=1)
    table.to_csv(os.path.join(OUTPUT_DIR, '07_yield_table.csv'))

    shown = y.where(n >= MIN_N)
    fig, ax = plt.subplots(figsize=(0.8 * len(order) + 3, 0.85 * len(sites) + 2.4))
    cmap = plt.get_cmap('RdYlGn').copy()
    cmap.set_bad((0, 0, 0, 0))                      # empty / n < MIN_N bins stay unfilled
    im = ax.imshow(shown.values.astype(float), cmap=cmap, vmin=YIELD_VMIN, vmax=100, aspect='auto')
    for i in range(len(sites)):
        for j in range(len(order)):
            nn = n.iat[i, j]
            if pd.isna(nn):
                continue
            v = y.iat[i, j]
            ok = nn >= MIN_N
            dark = ok and (v < 20 or v > 88)
            ax.text(j, i, f'{v:.0f}%\n{int(nn)}', ha='center', va='center', fontsize=10, linespacing=1.1,
                    color='white' if dark else ('#191919' if ok else '#999999'))
    ax.set_xticks(range(len(order)))
    ax.set_xticklabels(order, rotation=90, fontsize=12)
    ax.set_yticks(range(len(sites)))
    ax.set_yticklabels([SITE_LABEL[s] for s in sites], fontsize=12)
    ax.set_xlabel('Flex batch (in order of population date)', fontsize=12)
    ax.grid(False)
    ax.set_xticks(np.arange(-0.5, len(order)), minor=True)
    ax.set_yticks(np.arange(-0.5, len(sites)), minor=True)
    ax.grid(which='minor', color='#dddddd', linewidth=1)
    ax.tick_params(which='both', length=0)
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.01)
    cb.set_label('QC yield (% Ready of decided)', fontsize=12)
    cb.ax.tick_params(labelsize=11)
    ax.set_title(f'Flex QC yield, QC site × batch (cell: yield, n decided; unfilled: n < {MIN_N})', loc='left',
                 fontsize=14)
    save(fig, '07_yield_batch_x_site.png', date)


def plot_pareto(p, date):
    f = p[p['outcome'].isin(FAILED)]
    counts = f.groupby(['cause', 'outcome']).size().unstack(fill_value=0).reindex(columns=FAILED, fill_value=0)
    counts = counts.loc[counts.sum(axis=1).sort_values().index]
    fig, ax = plt.subplots(figsize=(8, 0.4 * len(counts) + 1.4))
    left = np.zeros(len(counts))
    for o in FAILED:
        ax.barh(counts.index, counts[o], left=left, color=OUTCOME_COLOR[o], label=o, height=0.7,
                edgecolor='white', linewidth=1)
        left += counts[o].values
    total = len(f)
    for i, v in enumerate(left):
        ax.text(v + total * 0.005, i, f'{int(v):,} ({100 * v / total:.0f}%)' if v >= total / 200 else f'{int(v):,} (<1%)', va='center', fontsize=8,
                color='#666666')
    ax.set_xlim(0, left.max() * 1.18)
    ax.set_xlabel('Failed flexes (Unhappy or Graveyard)')
    ax.grid(axis='y', visible=False)
    ax.set_title(f'Flex QC failures by first failed test ({total:,} failed flexes)', loc='left')
    ax.legend(loc='lower right', frameon=True, fontsize=9)
    save(fig, '07_causes_pareto.png', date)


def cause_stack(p, groups, labels, title, name, date, vertical=False):
    """% of decided flexes failing, stacked by cause, one bar per group (horizontal; vertical = groups on x)."""
    present = [c for c in CAUSES if (p['cause'] == c).any()]
    if vertical:
        fig, ax = plt.subplots(figsize=(max(8, 0.42 * len(groups) + 1.5), 5.5))
        pos = np.arange(len(groups))
    else:
        fig, ax = plt.subplots(figsize=(8, 0.34 * len(groups) + 2.2))
        pos = np.arange(len(groups))[::-1]
    for i, ((key, d), xx) in enumerate(zip(groups, pos)):
        n = d['outcome'].isin(DECIDED).sum()
        base = 0
        for c in present:
            w = 100 * (d['cause'] == c).sum() / n if n else 0
            if vertical:
                ax.bar(xx, w, bottom=base, color=CAUSE_COLOR[c], width=0.72, edgecolor='white', linewidth=0.8)
            else:
                ax.barh(xx, w, left=base, color=CAUSE_COLOR[c], height=0.72, edgecolor='white', linewidth=0.8)
            base += w
        if vertical:
            ax.text(xx, base + 0.8, f'{base:.0f}% of {n:,}', ha='center', va='bottom', rotation=90, fontsize=8,
                    color='#666666')
        else:
            ax.text(base + 0.5, xx, f'{base:.0f}% of {n:,}', va='center', fontsize=8, color='#666666')
    axis = 'x' if vertical else 'y'
    getattr(ax, f'set_{axis}ticks')(pos)
    getattr(ax, f'set_{axis}ticklabels')(labels, fontsize=9, rotation=90 if vertical else 0)
    getattr(ax, f'set_{"y" if vertical else "x"}label')('% of decided flexes that failed, by first failed test')
    ax.grid(axis=axis, visible=False)
    ax.set_title(title, loc='left', pad=8 + 13 * ((len(present) + 2) // 3))
    # legend for all causes, including those absent from the first bar
    handles = [plt.Rectangle((0, 0), 1, 1, color=CAUSE_COLOR[c]) for c in present]
    ax.legend(handles, present, ncol=3, loc='lower left', bbox_to_anchor=(0, 1.0), frameon=False, fontsize=8,
              borderaxespad=0.2)
    if vertical:
        ax.set_xlim(-0.6, len(groups) - 0.4)
        ax.set_ylim(0, ax.get_ylim()[1] * 1.22)   # room for the rotated labels
    else:
        ax.set_xlim(0, ax.get_xlim()[1] * 1.12)
    save(fig, name, date)


def main():
    p = load()
    date = data_timestamp()
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    plot_by_batch(p, date)
    plot_by_site(p, date)
    plot_site_quarter(p, date)
    plot_batch_site(p, date)
    plot_pareto(p, date)
    decided = p[p['outcome'].isin(DECIDED)].groupby('batch').size()
    order = [b for b in batch_order(p) if decided.get(b, 0) >= MIN_N]
    fam = p.groupby('batch')['family'].first()
    order = order[::-1]   # oldest batch on the left, as in the yield-by-batch plot
    cause_stack(p, [(b, p[p['batch'] == b]) for b in order], [f'{b} ({fam[b]})' for b in order],
                'Flex QC failures by cause and batch', '07_causes_by_batch.png', date, vertical=True)
    sites = [s for s in SITE_ORDER if (p['site'] == s).any()]
    cause_stack(p, [(s, p[p['site'] == s]) for s in sites] + [('all', p)],
                [SITE_LABEL[s] for s in sites] + ['All QC sites'],
                'Flex QC failures by cause and QC site', '07_causes_by_site.png', date)
    y, n = yield_pct(p)
    print(f'Flex QC yield {y:.1f}% of {n:,} decided; plots in {OUTPUT_DIR}/07_*.png')


if __name__ == '__main__':
    main()
