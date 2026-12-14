import matplotlib.pyplot as plt
from matplotlib.transforms import offset_copy
import pandas as pd

from itkprod.plotting import add_data_timestamp
from itkprod.stages import (
    fmt_stage,
    get_bm_reception_ts,
    get_earliest_stage_timestamp,
    get_latest_stage_timestamp,
    get_stage_institution,
)

STAGE_COLORS = {
    'MODULE/ASSEMBLY':           'C0',
    'MODULE/INITIAL_WARM':       'C1',
    'MODULE/PARYLENE_UNMASKING': 'C2',
    'MODULE/FINAL_COLD':         'C3',
}
BM_COLOR   = 'C4'
FLEX_COLOR = 'gray'

# Triplet pipeline uses Thermal Cycles in place of Parylene.
TRIPLET_STAGE_COLORS = {
    'MODULE/ASSEMBLY':        'C0',
    'MODULE/INITIAL_WARM':    'C1',
    'MODULE/THERMAL_CYCLES':  'C2',
    'MODULE/FINAL_COLD':      'C3',
}
TRIPLET_STAGES = [
    'MODULE/ASSEMBLY', 'MODULE/INITIAL_WARM',
    'MODULE/THERMAL_CYCLES', 'MODULE/FINAL_COLD',
]

_TRIPLET_SITE_STAGES = [
    ('MODULE/ASSEMBLY',        'Assembled',       TRIPLET_STAGE_COLORS['MODULE/ASSEMBLY']),
    ('MODULE/INITIAL_WARM',    'Initial Warm',    TRIPLET_STAGE_COLORS['MODULE/INITIAL_WARM']),
    ('MODULE/THERMAL_CYCLES',  'Thermal Cycles',  TRIPLET_STAGE_COLORS['MODULE/THERMAL_CYCLES']),
    ('MODULE/FINAL_COLD',      'Final Cold',      TRIPLET_STAGE_COLORS['MODULE/FINAL_COLD']),
]


_FIGURE_SPACE = '\u2007'       # same width as a digit
_PUNCTUATION_SPACE = '\u2008'  # same width as a comma


def _legend_with_counts(ax, counts, reverse=False, **kwargs):
    """Legend with stage names in one column and right-aligned counts (thousands
    separators) in a second column. counts follows the order of the plotted labels;
    reverse=True lists them last-plotted first (top of a stacked bar first)."""
    handles, names = ax.get_legend_handles_labels()
    if reverse:
        handles, names, counts = handles[::-1], names[::-1], counts[::-1]
    texts = [f'{n:,}' for n in counts]
    widest = max(texts, key=len)
    # Left-pad with digit/comma-width spaces so the left-aligned column reads right-aligned
    texts = [''.join(_PUNCTUATION_SPACE if c == ',' else _FIGURE_SPACE
                     for c in widest[:len(widest) - len(t)]) + t for t in texts]
    blank = [plt.Line2D([], [], linestyle='none') for _ in texts]
    kwargs.setdefault('columnspacing', -1.0)
    legend = ax.legend(handles + blank, names + texts, ncol=2, frameon=True, **kwargs)
    legend.get_frame().set(facecolor='white', edgecolor='none', alpha=1.0)  # opaque: target lines pass behind
    legend.set_zorder(5)
    return legend


def create_monthly_production(df, base_path, cluster='All Clusters', data_date=None):
    stages = ['MODULE/ASSEMBLY', 'MODULE/INITIAL_WARM', 'MODULE/PARYLENE_UNMASKING', 'MODULE/FINAL_COLD']
    fig = plt.figure(figsize=(8, 5))
    stage_times = []
    min_month = None
    max_month = None
    for stage in stages:
        if stage == 'MODULE/ASSEMBLY':
            times = pd.to_datetime(df['MODULE.cts'].dropna().sort_values())
        elif stage == 'MODULE/PARYLENE_UNMASKING':
            is_japan = df['MODULE.cluster_code'] == 'PIXEL_MODULE_JAPAN'
            parylene_ts = df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/PARYLENE_UNMASKING')
            final_warm_ts = df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/FINAL_WARM')
            times = pd.to_datetime(parylene_ts.where(~is_japan, final_warm_ts).fillna(final_warm_ts)[lambda s: s.notna()].sort_values())
        else:
            times = df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name=stage)
            times = pd.to_datetime(times[times.notna()].sort_values())
        norm_month = times.dt.month + 12 * (times.dt.year - 2024)
        if len(norm_month) > 0:
            if min_month is None or norm_month.min() < min_month:
                min_month = norm_month.min()
            if max_month is None or norm_month.max() > max_month:
                max_month = norm_month.max()
        stage_times.append(norm_month)
    if min_month is None:
        plt.close(fig)
        return
    bin_names = [f'{(mo - 1) % 12 + 1:2}/{2024 + (mo - 1) // 12}' for mo in range(min_month, max_month + 1)]
    plt.hist(stage_times, bins=len(bin_names), range=(min_month, max_month + 1),
             histtype='bar', label=[fmt_stage(s) for s in stages],
             color=[STAGE_COLORS[s] for s in stages], stacked=False)
    plt.xticks(ticks=range(min_month, max_month + 1), labels=bin_names, rotation=45)
    _legend_with_counts(plt.gca(), [len(t) for t in stage_times], columnspacing=-2.0)
    plt.xlabel('Sign-Off Month')
    plt.ylabel('# Modules / Month')
    fig.tight_layout()
    plt.text(0.05, 1.02, cluster.replace('PIXEL_MODULE_', ''), transform=plt.gca().transAxes, fontsize=16)
    add_data_timestamp(fig, data_date)
    plt.savefig(base_path)
    plt.close(fig)


def create_weekly_throughput(df, base_path, cluster='All Clusters', data_date=None):
    stages = ['MODULE/ASSEMBLY', 'MODULE/INITIAL_WARM', 'MODULE/FINAL_WARM', 'MODULE/FINAL_COLD']
    fig = plt.figure()
    for stage in stages:
        times = pd.to_datetime(
            df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name=stage).dropna()
        )
        if len(times) == 0:
            continue
        weekly_counts = pd.Series(1, index=times).resample('W').sum()
        plt.plot(weekly_counts.index, weekly_counts.values, linewidth=2.0, label=fmt_stage(stage))
    plt.legend()
    plt.xlabel('Week')
    plt.ylabel('# Modules/Week')
    plt.xticks(rotation=45)
    label = cluster.replace('PIXEL_MODULE_', '')
    if cluster.startswith('TRIPLET_'):
        label = cluster.replace('TRIPLET_', 'Triplet ').replace('RING0P5', 'R0.5').replace('RING0', 'R0').replace('STAVE', 'L0 Stave')
    plt.text(0.05, 1.02, label, transform=plt.gca().transAxes, fontsize=16)
    plt.tight_layout()
    add_data_timestamp(fig, data_date)
    plt.savefig(base_path)
    plt.close(fig)


def _flex_last_stage(stages):
    for s in reversed(stages):
        c = s.get('code') or s.get('stage', '')
        if c:
            return c
    return None


# Serial number -> date the module became Loadable (module-grading v1.0.0), set by
# moduleProductionPlots via set_loadable_dates(); drawn as a solid black line when set.
LOADABLE_DATES = None
LOADABLE_LABEL = 'Loadable v1.0.0'


def set_loadable_dates(dates):
    global LOADABLE_DATES
    LOADABLE_DATES = dates if dates is not None and len(dates) else None


def _plot_cumulative_pipeline(ax, module_df, bm_df, flex_df):
    flex_last = flex_df['PCB.stages'].apply(_flex_last_stage)
    flex_df = flex_df[~flex_last.isin({'UNHAPPY', 'PCB/GRAVEYARD'})]

    bm_times = pd.to_datetime(
        bm_df.apply(
            lambda r: get_bm_reception_ts(
                r['BARE_MODULE.stages'], r['BARE_MODULE.locations'], r['BARE_MODULE.cluster_code']
            ),
            axis=1,
        ),
        utc=True,
    )
    if 'BARE_MODULE.parent_cts' in bm_df:  # received no later than its module was created
        bm_times = bm_times.where(bm_times.isna(), pd.concat(
            [bm_times, pd.to_datetime(bm_df['BARE_MODULE.parent_cts'], utc=True)], axis=1).min(axis=1))
    bm_times = bm_times.dropna()
    flex_times = pd.to_datetime(
        flex_df['PCB.stages'].apply(
            get_earliest_stage_timestamp,
            stage_name=['PCB_RECEPTION_MODULE_SITE', 'PCB_READY_FOR_MODULE', 'COMPLETE', 'MODULE/ASSEMBLY'],
        ),
        utc=True,
    )
    if 'PCB.parent_cts' in flex_df:  # received no later than its module was created
        flex_times = flex_times.where(flex_times.isna(), pd.concat(
            [flex_times, pd.to_datetime(flex_df['PCB.parent_cts'], utc=True)], axis=1).min(axis=1))
    flex_times = flex_times.dropna()
    assembly_times = pd.to_datetime(module_df['MODULE.cts'].dropna(), utc=True)
    pipeline = [
        ('Bare Module Reception', bm_times,   BM_COLOR,                                ':'),
        ('Flex Reception',    flex_times,     FLEX_COLOR,                              ':'),
        ('Assembled',         assembly_times, STAGE_COLORS['MODULE/ASSEMBLY'],         '-'),
        ('Initial Warm',      pd.to_datetime(module_df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/INITIAL_WARM').dropna(),        utc=True), STAGE_COLORS['MODULE/INITIAL_WARM'],       '-'),
        ('Parylene Unmasked', pd.to_datetime(
            module_df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/PARYLENE_UNMASKING')
                .where(module_df['MODULE.cluster_code'] != 'PIXEL_MODULE_JAPAN',
                       module_df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/FINAL_WARM'))
                .fillna(module_df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/FINAL_WARM'))
                .dropna(),
            utc=True), STAGE_COLORS['MODULE/PARYLENE_UNMASKING'], '-'),
        ('Final Cold',        pd.to_datetime(module_df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/FINAL_COLD').dropna(),         utc=True), STAGE_COLORS['MODULE/FINAL_COLD'],         '-'),
    ]
    if LOADABLE_DATES is not None:  # modules of this plot (cluster / thickness) that are loadable
        serials = module_df["MODULE.serialNumber"]
        pipeline.append((LOADABLE_LABEL, pd.to_datetime(LOADABLE_DATES[LOADABLE_DATES.index.isin(serials)], utc=True),
                         'black', '-'))
    counts = []
    for label, times, color, ls in pipeline:
        if len(times) == 0:
            continue
        weekly = pd.Series(1, index=times).resample('W').sum().cumsum()
        ax.plot(weekly.index, weekly.values, label=label, color=color, linestyle=ls, linewidth=2)
        counts.append(len(times))
    ax.set_xlabel('Month')
    ax.set_ylabel('# Modules')
    _legend_with_counts(ax, counts, fontsize=11, loc='upper left')
    ax.tick_params(axis='x', rotation=45)


def _plot_targets(ax, targets):
    """Grey dotted horizontal lines for production targets, e.g. [(11600, 'to build'), ...]."""
    # Extend the x-axis past the data (>= 2 months, wide enough for the labels on long
    # time spans) and put the labels in that empty space
    left, right = ax.get_xlim()
    right += max(61, 0.17 * (right - left))
    ax.set_xlim(left, right)
    for value, text in targets:
        ax.axhline(value, color='black', linestyle=':', linewidth=1, zorder=0)
        ax.text(right - 0.01 * (right - left), value, f'{text} ({value:,})',
                transform=offset_copy(ax.transData, fig=ax.figure, y=-2, units='points'),
                ha='right', va='top', fontsize=9, color='dimgray')
    ax.set_ylim(top=max(ax.get_ylim()[1], max(v for v, _ in targets) * 1.05))


def create_cumulative_pipeline_plot(module_df, bm_df, flex_df, cluster, base_path, data_date=None,
                                    label=None, suffix='', targets=None):
    fig, ax = plt.subplots(figsize=(8, 5))
    _plot_cumulative_pipeline(
        ax,
        module_df[module_df['MODULE.cluster_code'] == cluster],
        bm_df[bm_df['BARE_MODULE.cluster_code'] == cluster],
        flex_df[flex_df['PCB.cluster_code'] == cluster],
    )
    if targets:
        _plot_targets(ax, targets)
    ax.text(0.05, 1.02, label or cluster.replace('PIXEL_MODULE_', ''), transform=ax.transAxes, fontsize=16)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{base_path}/cumulative_pipeline_{cluster}{suffix}.png")
    plt.close(fig)


_SITE_STAGES = [
    ('MODULE/ASSEMBLY',           'Assembled',         STAGE_COLORS['MODULE/ASSEMBLY']),
    ('MODULE/INITIAL_WARM',       'Initial Warm',      STAGE_COLORS['MODULE/INITIAL_WARM']),
    ('MODULE/PARYLENE_UNMASKING', 'Parylene Unmasked', STAGE_COLORS['MODULE/PARYLENE_UNMASKING']),
    ('MODULE/FINAL_COLD',         'Final Cold',        STAGE_COLORS['MODULE/FINAL_COLD']),
]


def _stage_institution_series(df, stage):
    """Series mapping each module to the institution where stage was signed off."""
    if stage == 'MODULE/ASSEMBLY':
        return df['MODULE.institution_code']
    return pd.Series(
        [get_stage_institution(inst, locs, stage)
         for inst, locs in zip(df['MODULE.institution_code'], df['MODULE.locations'])],
        index=df.index,
    )


def _site_stage_times(df, stage, site):
    """Timestamps for modules where stage was signed off at site."""
    mask = _stage_institution_series(df, stage) == site
    site_df = df[mask]
    if stage == 'MODULE/ASSEMBLY':
        return pd.to_datetime(site_df['MODULE.cts'].dropna())
    if stage == 'MODULE/PARYLENE_UNMASKING':
        is_japan = site_df['MODULE.cluster_code'] == 'PIXEL_MODULE_JAPAN'
        parylene_ts = site_df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/PARYLENE_UNMASKING')
        final_warm_ts = site_df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/FINAL_WARM')
        return pd.to_datetime(parylene_ts.where(~is_japan, final_warm_ts).fillna(final_warm_ts).dropna())
    return pd.to_datetime(site_df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name=stage).dropna())


def _all_sites(df):
    """Union of institutions that appear at any of the four pipeline stages."""
    sites = set()
    for stage, _, _ in _SITE_STAGES:
        sites.update(_stage_institution_series(df, stage).dropna().unique())
    return sorted(sites)


def create_monthly_by_site(df, base_path, cluster='', data_date=None, site_stages=None):
    if site_stages is None:
        site_stages = _SITE_STAGES
    for site in _all_sites(df):
        stage_times, min_month, max_month = [], None, None
        for stage, _, _ in site_stages:
            times = _site_stage_times(df, stage, site)
            norm = times.dt.month + 12 * (times.dt.year - 2024)
            if len(norm):
                min_month = norm.min() if min_month is None else min(min_month, norm.min())
                max_month = norm.max() if max_month is None else max(max_month, norm.max())
            stage_times.append(norm)
        if min_month is None:
            continue
        fig = plt.figure(figsize=(8, 5))
        bin_names = [f'{(mo - 1) % 12 + 1:2}/{2024 + (mo - 1) // 12}' for mo in range(min_month, max_month + 1)]
        plt.hist(stage_times, bins=len(bin_names), range=(min_month, max_month + 1),
                 histtype='bar', label=[lbl for _, lbl, _ in site_stages],
                 color=[c for _, _, c in site_stages], stacked=False)
        plt.xticks(ticks=range(min_month, max_month + 1), labels=bin_names, rotation=45)
        plt.legend()
        plt.xlabel('Sign-Off Month')
        plt.ylabel('# Modules / Month')
        fig.tight_layout()
        plt.text(0.05, 1.02, f'{cluster.replace("PIXEL_MODULE_", "").replace("TRIPLET_", "")} — {site}',
                 transform=plt.gca().transAxes, fontsize=16)
        add_data_timestamp(fig, data_date)
        plt.savefig(f'{base_path}/monthly_by_site_{cluster}_{site}.png')
        plt.close(fig)


def create_cumulative_by_site(df, base_path, cluster='', data_date=None, site_stages=None):
    if site_stages is None:
        site_stages = _SITE_STAGES
    for site in _all_sites(df):
        fig, ax = plt.subplots(figsize=(8, 5))
        any_data = False
        for stage, label, color in site_stages:
            times = pd.to_datetime(_site_stage_times(df, stage, site), utc=True)
            if len(times) == 0:
                continue
            any_data = True
            weekly = pd.Series(1, index=times).resample('W').sum().cumsum()
            ax.plot(weekly.index, weekly.values, label=label, color=color, linewidth=2)
        if not any_data:
            plt.close(fig)
            continue
        ax.set_xlabel('Week')
        ax.set_ylabel('# Modules')
        ax.legend(fontsize=11, loc='upper left')
        ax.tick_params(axis='x', rotation=45)
        ax.text(0.05, 1.02, f'{cluster.replace("PIXEL_MODULE_", "").replace("TRIPLET_", "")} — {site}',
                transform=ax.transAxes, fontsize=16)
        fig.tight_layout()
        add_data_timestamp(fig, data_date)
        fig.savefig(f'{base_path}/cumulative_by_site_{cluster}_{site}.png')
        plt.close(fig)


def create_cumulative_all_clusters(module_df, bm_df, flex_df, base_path, data_date=None,
                                   label='All Clusters', suffix='', targets=None, ymax=None, xmin=None):
    fig, ax = plt.subplots(figsize=(8, 5))
    _plot_cumulative_pipeline(ax, module_df, bm_df, flex_df)
    if targets:
        _plot_targets(ax, targets)
    if ymax is not None:
        ax.set_ylim(top=ymax)
    if xmin is not None:
        ax.set_xlim(left=pd.Timestamp(xmin))
    ax.text(0.05, 1.02, label, transform=ax.transAxes, fontsize=16)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{base_path}/cumulative_pipeline{suffix}.png")
    plt.close(fig)


# ── Triplet-specific plots ───────────────────────────────────────────────────
# Triplets do not do parylene coating; THERMAL_CYCLES replaces it in the
# monthly bar chart and the cumulative pipeline.

def create_triplet_monthly_production(df, base_path, cluster='All Triplets', data_date=None):
    """Monthly bar chart for triplet modules: Assembly / Initial Warm / Thermal Cycles / Final Cold."""
    stages = TRIPLET_STAGES
    fig = plt.figure(figsize=(8, 5))
    stage_times = []
    min_month = max_month = None
    for stage in stages:
        if stage == 'MODULE/ASSEMBLY':
            times = pd.to_datetime(df['MODULE.cts'].dropna().sort_values())
        else:
            times = pd.to_datetime(
                df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name=stage)
                .pipe(lambda s: s[s.notna()]).sort_values()
            )
        norm_month = times.dt.month + 12 * (times.dt.year - 2024)
        if len(norm_month):
            min_month = norm_month.min() if min_month is None else min(min_month, norm_month.min())
            max_month = norm_month.max() if max_month is None else max(max_month, norm_month.max())
        stage_times.append(norm_month)
    if min_month is None:
        plt.close(fig)
        return
    bin_names = [f'{(mo - 1) % 12 + 1:2}/{2024 + (mo - 1) // 12}' for mo in range(min_month, max_month + 1)]
    plt.hist(stage_times, bins=len(bin_names), range=(min_month, max_month + 1),
             histtype='bar', label=[fmt_stage(s) for s in stages],
             color=[TRIPLET_STAGE_COLORS[s] for s in stages], stacked=False)
    plt.xticks(ticks=range(min_month, max_month + 1), labels=bin_names, rotation=45)
    plt.legend()
    plt.xlabel('Sign-Off Month')
    plt.ylabel('# Modules / Month')
    fig.tight_layout()
    label = cluster.replace('TRIPLET_', 'Triplet ').replace('RING0P5', 'R0.5').replace('RING0', 'R0').replace('STAVE', 'L0 Stave')
    plt.text(0.05, 1.02, label, transform=plt.gca().transAxes, fontsize=16)
    add_data_timestamp(fig, data_date)
    plt.savefig(base_path)
    plt.close(fig)


def _cap_at_parent_cts(times, parent_cts):
    """Reception dates capped at the parent module's creation time (MODULE.cts), where known.
    A component that is in a module counts as received even without a reception sign-off
    (date = the module's creation)."""
    if parent_cts is None:
        return times
    parent_cts = pd.to_datetime(parent_cts, utc=True)
    return pd.concat([times, parent_cts], axis=1).min(axis=1).where(times.notna() | parent_cts.notna())


def _plot_cumulative_triplet_pipeline(ax, module_df, bm_df, flex_df):
    """Cumulative pipeline for triplets: BM+Flex reception then Assembly/InitWarm/ThermalCycles/FinalCold."""
    flex_last = flex_df['PCB.stages'].apply(_flex_last_stage)
    flex_df = flex_df[~flex_last.isin({'UNHAPPY', 'PCB/GRAVEYARD'})]

    bm_times = pd.to_datetime(
        bm_df.apply(
            lambda r: get_bm_reception_ts(
                r['BARE_MODULE.stages'], r['BARE_MODULE.locations'], r['BARE_MODULE.cluster_code']
            ),
            axis=1,
        ),
        utc=True,
    )
    flex_times = pd.to_datetime(
        flex_df['PCB.stages'].apply(
            get_earliest_stage_timestamp,
            stage_name=['PCB_RECEPTION_MODULE_SITE', 'PCB_READY_FOR_MODULE', 'COMPLETE', 'MODULE/ASSEMBLY'],
        ),
        utc=True,
    )
    # as for quads: a component cannot have been received after its module was created
    bm_times = _cap_at_parent_cts(bm_times, bm_df.get('BARE_MODULE.parent_cts')).dropna()
    flex_times = _cap_at_parent_cts(flex_times, flex_df.get('PCB.parent_cts')).dropna()
    assembly_times = pd.to_datetime(module_df['MODULE.cts'].dropna(), utc=True)

    pipeline = [
        ('Bare Module Reception (÷3)', bm_times,   BM_COLOR,                                           ':'),
        ('Flex Reception',             flex_times,  FLEX_COLOR,                                         ':'),
        ('Assembled',             assembly_times, TRIPLET_STAGE_COLORS['MODULE/ASSEMBLY'],         '-'),
        ('Initial Warm',  pd.to_datetime(module_df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/INITIAL_WARM').dropna(),   utc=True), TRIPLET_STAGE_COLORS['MODULE/INITIAL_WARM'],   '-'),
        ('Thermal Cycles', pd.to_datetime(module_df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/THERMAL_CYCLES').dropna(), utc=True), TRIPLET_STAGE_COLORS['MODULE/THERMAL_CYCLES'], '-'),
        ('Final Cold',    pd.to_datetime(module_df['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/FINAL_COLD').dropna(),      utc=True), TRIPLET_STAGE_COLORS['MODULE/FINAL_COLD'],     '-'),
    ]
    counts = []
    for label, times, color, ls in pipeline:
        if len(times) == 0:
            continue
        weekly = pd.Series(1, index=times).resample('W').sum().cumsum()
        n = len(times)
        if label.startswith('Bare Module'):  # 3 BMs per triplet
            weekly, n = weekly / 3, n // 3
        ax.plot(weekly.index, weekly.values, label=label, color=color, linestyle=ls, linewidth=2)
        counts.append(n)
    ax.set_xlabel('Month')
    ax.set_ylabel('# Modules')
    _legend_with_counts(ax, counts, fontsize=11, loc='upper left')
    ax.tick_params(axis='x', rotation=45)


TRIPLET_XMIN = '2025-01-01'  # a few early BM receptions (2023-24) would otherwise squash the production


def create_triplet_cumulative_pipeline_plot(module_df, bm_df, flex_df, cluster, base_path, data_date=None,
                                            targets=None):
    fig, ax = plt.subplots(figsize=(8, 5))
    _plot_cumulative_triplet_pipeline(
        ax,
        module_df[module_df['MODULE.cluster_code'] == cluster],
        bm_df[bm_df['BARE_MODULE.cluster_code'] == cluster],
        flex_df[flex_df['PCB.cluster_code'] == cluster],
    )
    ax.set_xlim(left=pd.Timestamp(TRIPLET_XMIN))
    if targets:
        _plot_targets(ax, targets)
    label = cluster.replace('TRIPLET_', 'Triplet ').replace('RING0P5', 'R0.5').replace('RING0', 'R0').replace('STAVE', 'L0 Stave')
    ax.text(0.05, 1.02, label, transform=ax.transAxes, fontsize=16)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{base_path}/cumulative_pipeline_{cluster}.png")
    plt.close(fig)


def create_triplet_cumulative_all_clusters(module_df, bm_df, flex_df, base_path, data_date=None, targets=None):
    fig, ax = plt.subplots(figsize=(8, 5))
    _plot_cumulative_triplet_pipeline(ax, module_df, bm_df, flex_df)
    ax.set_xlim(left=pd.Timestamp(TRIPLET_XMIN))
    if targets:
        _plot_targets(ax, targets)
    ax.text(0.05, 1.02, 'All Clusters — Triplets', transform=ax.transAxes, fontsize=16)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{base_path}/cumulative_pipeline.png")
    plt.close(fig)
