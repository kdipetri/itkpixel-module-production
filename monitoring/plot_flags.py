import re

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import PowerNorm
import pandas as pd

from plot_throughput import _legend_with_counts
from itkprod.plotting import add_data_timestamp

# BAD flag categories, matching the "BAD Flags for GRAVEYARD Modules" dashboard plot.
# Patterns are full-match regexes on MODULE.flags codes; a module can fall in several.
BAD_FLAG_CATEGORIES = {
    'Bad at Reception':       [r'BAD_DURING_RECEPTION'],
    'Bad at Assembly':        [r'BAD_DURING_ASSEMBLY'],
    'Bad at Wirebonding':     [r'BAD_DURING_WB', r'BAD_NOT_WIREBONDABLE'],
    'Bad at (Un)masking':     [r'BAD_DURING_MASKING_UNMASKING'],
    'Bad at Coating':         [r'BAD_DURING_COATING'],
    'Bad at WB Protection':   [r'BAD_DURING_OBWBP_ASSEMBLY'],
    'Bad at Thermal Cycling': [r'BAD_DURING_THERMAL_CYCLING'],
    'Bad at Metrology':       [r'BAD_DURING_METROLOGY'],
    'Bad at Testing/Other':   [r'BAD_DURING_TESTING', r'BAD_DURING_OTHER'],
    'Bad Electrical':         [r'BAD_FECHIP\d_.*', r'BAD_MODULE_POWER'],
    'Bad Cell Isolation':     [r'BAD_CELL_ISOLATION'],
}


def _flag_categories(flags):
    codes = set(flags) if flags is not None else set()
    return {cat for cat, pats in BAD_FLAG_CATEGORIES.items()
            if any(re.fullmatch(p, c) for c in codes for p in pats)}


def create_graveyard_flags_by_month(df, base_path, title='All Clusters — Quads', data_date=None):
    """Heatmap of BAD flag category vs. assembly month (MODULE.cts) for GRAVEYARD modules."""
    gy = df[df['MODULE.currentStage_code'].str.endswith('GRAVEYARD', na=False)]
    if gy.empty:
        return
    month = pd.to_datetime(gy['MODULE.cts'], utc=True).dt.tz_localize(None).dt.to_period('M')
    cats = gy['MODULE.flags'].apply(_flag_categories)
    months = pd.period_range(month.min(), month.max(), freq='M')
    rows = list(BAD_FLAG_CATEGORIES)
    counts = pd.DataFrame(0, index=rows, columns=months)
    for mo, cs in zip(month, cats):
        for c in cs:
            counts.loc[c, mo] += 1
    per_month = month.value_counts().reindex(months, fill_value=0)

    fig, ax = plt.subplots(figsize=(14, 6))
    data = counts.to_numpy().astype(float)
    # sqrt scale so a single bulk month (e.g. a cell-isolation batch) doesn't wash out the rest
    norm = PowerNorm(gamma=0.5, vmin=0, vmax=data.max() * 1.15)
    ax.imshow(np.where(data > 0, data, np.nan), cmap='Reds', aspect='auto', norm=norm)
    for i in range(len(rows)):
        for j in range(len(months)):
            v = int(data[i, j])
            if v:
                ax.text(j, i, v, ha='center', va='center', fontsize=9,
                        color='white' if norm(v) > 0.6 else 'black')
    # Row totals on the right, graveyard modules per assembly month on top
    for i, row in enumerate(rows):
        ax.text(len(months) - 0.3, i, f'{counts.loc[row].sum():,}', ha='left', va='center', fontsize=10)
    for j, n in enumerate(per_month):
        ax.text(j, -0.75, n, ha='center', va='bottom', fontsize=9, color='dimgray')
    ax.text(len(months) - 0.3, -0.75, f'{len(gy):,}', ha='left', va='bottom', fontsize=10, color='dimgray')

    ax.set_yticks(range(len(rows)), rows, fontsize=12)
    ax.set_xticks(range(len(months)), [f'{p.month}/{p.year}' for p in months], rotation=45, ha='right', fontsize=11)
    ax.set_xticks(np.arange(len(months) + 1) - 0.5, minor=True)
    ax.set_yticks(np.arange(len(rows) + 1) - 0.5, minor=True)
    ax.grid(False)
    ax.grid(which='minor', color='white', linewidth=2)
    ax.tick_params(which='minor', length=0)
    ax.set_ylim(len(rows) - 0.5, -1.4)
    ax.set_xlabel('Month Assembled')
    ax.set_title(f'BAD Flags for GRAVEYARD Modules ({title})', loc='left', fontsize=16, pad=12)
    ax.text(1.0, 1.01, 'top row: GRAVEYARD modules per month; right: row totals\n'
                       'a module with flags in several categories is counted in each',
            transform=ax.transAxes, ha='right', va='bottom', fontsize=9, color='dimgray')
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(base_path)
    plt.close(fig)


def create_graveyard_flags_cumulative(df, base_path, title='All Clusters — Quads', data_date=None,
                                      fraction=False, ref=None):
    """Cumulative GRAVEYARD modules vs. module creation date (MODULE.cts), one line per
    BAD flag category plus a black total line. Empty categories are left out.
    fraction=True divides by all modules in df created up to that date.
    ref: frame whose categories fix the line colours (pass all quads so per-cluster plots
    use the same colour for a category as the all-cluster plot)."""
    gy = _graveyard(df)
    if gy.empty:
        return
    created = pd.to_datetime(gy['MODULE.cts'], utc=True)
    cats = gy['MODULE.flags'].apply(_flag_categories)

    fig, ax = plt.subplots(figsize=(10, 5.5))
    counts = []
    series = [('Total GRAVEYARD', created, 'black', 2.5)]
    color_of = _category_colors(df if ref is None else ref)
    series += [(cat, created[cats.apply(lambda cs, c=cat: c in cs)], color_of[cat], 1.8)
               for cat in BAD_FLAG_CATEGORIES if cats.apply(lambda cs, c=cat: c in cs).any()]
    # Common weekly range so every line runs to the end of the data
    all_created = (pd.Series(1, index=pd.to_datetime(df['MODULE.cts'], utc=True).dropna().sort_values())
                   .resample('W').sum())
    all_created = all_created[all_created.index >= created.min().floor('D')].cumsum() + \
        (pd.to_datetime(df['MODULE.cts'], utc=True) < created.min().floor('D')).sum()
    weeks = all_created.index
    for label, times, color, lw in series:
        weekly = (pd.Series(1, index=times.sort_values()).resample('W').sum()
                  .reindex(weeks, fill_value=0).cumsum())
        if fraction:
            weekly = weekly / all_created
        ax.step(weekly.index, weekly.values, where='post', label=label, color=color, linewidth=lw)
        counts.append(len(times))
    ax.set_xlabel('Module Creation Date')
    ax.tick_params(axis='x', rotation=45)
    legend_kw = dict(fontsize=11, loc='upper left', bbox_to_anchor=(1.01, 1.0))
    if fraction:
        n_all = int(all_created.iloc[-1])
        ax.set_ylabel('Fraction of Modules Created')
        ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f'{v:.0%}'))
        ax.set_ylim(bottom=0)
        # Legend values: final fraction of all modules created
        legend = _legend_with_counts(ax, counts, **legend_kw)
        for t, n in zip(legend.get_texts()[len(counts):], counts):
            t.set_text(f'{n / n_all:.1%}')
        ax.text(1.03, 0.0, f'Denominator: all {n_all:,} modules\ncreated up to each date.\n'
                           'Recent modules have had\nless time to fail.',
                transform=ax.transAxes, ha='left', va='bottom', fontsize=10, color='dimgray')
    else:
        ax.set_ylabel('# Modules')
        _legend_with_counts(ax, counts, **legend_kw)
    ax.text(0.0, 1.02, f'BAD Flags for GRAVEYARD Modules ({title})', transform=ax.transAxes, fontsize=16)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(base_path)
    plt.close(fig)


def _graveyard(df):
    return df[df['MODULE.currentStage_code'].str.endswith('GRAVEYARD', na=False)]


def _category_colors(ref):
    """Line colour per fine category: C0, C1, ... over the categories present in ref."""
    cats = _graveyard(ref)['MODULE.flags'].apply(_flag_categories)
    present = [c for c in BAD_FLAG_CATEGORIES if cats.apply(lambda cs, c=c: c in cs).any()]
    colors = {c: f'C{i}' for i, c in enumerate(present)}
    for c in BAD_FLAG_CATEGORIES:  # categories absent from ref but present in a subset
        colors.setdefault(c, f'C{len(colors) % 10}')
    return colors


# Coarser groups for the stacked monthly bars: merged group -> member categories.
# Unlisted categories keep their own segment.
STACKED_GROUPS = {
    'Bad at Assembly/Wirebonding':  ['Bad at Assembly', 'Bad at Wirebonding'],
    'Bad at Coating/(Un)masking':   ['Bad at (Un)masking', 'Bad at Coating'],
    'Bad at Testing/TC/WBP/Other':  ['Bad at Testing/Other', 'Bad at Thermal Cycling', 'Bad at WB Protection'],
}
_TO_GROUP = {m: g for g, ms in STACKED_GROUPS.items() for m in ms}

# Categorical palette for the stacked bars, assigned in stacking order (validated for
# colour-blind separation between adjacent segments); neutrals for the catch-all segments.
STACKED_PALETTE = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#6250d6', '#008300', '#e34948']
MULTIPLE_COLOR = '#3d3d3a'
NO_CATEGORY_COLOR = '#c3c2b7'

MULTIPLE_CATEGORIES = 'Multiple categories'
NO_CATEGORY = 'No BAD category flag'


def _exclusive_category(cats):
    if len(cats) == 1:
        return next(iter(cats))
    return MULTIPLE_CATEGORIES if cats else NO_CATEGORY


def _group_order():
    order = []   # stacking order: category order, merged groups at their first member's position
    for c in BAD_FLAG_CATEGORIES:
        g = _TO_GROUP.get(c, c)
        if g not in order:
            order.append(g)
    return order


def _segments(gy):
    """(groups, seg): each module's set of merged flag groups and its single stacked segment."""
    groups = gy['MODULE.flags'].apply(lambda f: {_TO_GROUP.get(c, c) for c in _flag_categories(f)})
    return groups, groups.apply(_exclusive_category)


def _segment_colors(ref):
    """Colour per stacked segment, assigned over the groups present in ref (all quads), so
    every cluster/site plot uses the same colours as the all-cluster plot."""
    _, seg = _segments(_graveyard(ref))
    present = [c for c in _group_order() if (seg == c).any()]
    colors = dict(zip(present, STACKED_PALETTE))
    for c in _group_order():
        colors.setdefault(c, STACKED_PALETTE[len(colors) % len(STACKED_PALETTE)])
    colors[MULTIPLE_CATEGORIES] = MULTIPLE_COLOR
    colors[NO_CATEGORY] = NO_CATEGORY_COLOR
    return colors


def _stack_segments(seg, colors):
    segs = [c for c in _group_order() if (seg == c).any()]
    return segs + [c for c in (MULTIPLE_CATEGORIES, NO_CATEGORY) if (seg == c).any()]


def _legend_counts(groups, seg, segments):
    """Legend count per segment: every module with a flag in that group (incl. 'Multiple')."""
    return [int((seg == c).sum()) if c in (MULTIPLE_CATEGORIES, NO_CATEGORY)
            else int(groups.apply(lambda gs, c=c: c in gs).sum()) for c in segments]


def _footnote_under_legend(fig, ax, legend, lines, max_fontsize=11):
    """Footnote at the bottom right of the axes, left-aligned with the legend and scaled so its
    widest line spans the legend's width. One line per point."""
    fig.canvas.draw()
    to_axes = ax.transAxes.inverted()
    box = legend.get_window_extent()
    (x0, _), (x1, _) = to_axes.transform([(box.x0, box.y0), (box.x1, box.y1)])
    pad = 0.02 * (x1 - x0)
    text = ax.text(x0 + pad, 0.0, '\n'.join(lines), transform=ax.transAxes, ha='left', va='bottom',
                   fontsize=10, color='dimgray', linespacing=1.4)
    width = text.get_window_extent().width
    target = box.width * (1 - 0.04)
    text.set_fontsize(min(max_fontsize, 10 * target / width))
    return text


def create_graveyard_flags_monthly(df, base_path, title='All Clusters — Quads', data_date=None,
                                   fraction=False, freq='M', ref=None):
    """Stacked bars of GRAVEYARD modules per assembly month (MODULE.cts), or per quarter
    with freq='Q'. Each module sits in
    one segment: its BAD flag category, 'Multiple categories', or 'No BAD category flag', so a
    stack's height is that month's GRAVEYARD total. fraction=True divides by all modules in df
    assembled that month. ref: frame that fixes the segment colours (default: df)."""
    gy = _graveyard(df)
    if gy.empty:
        return
    all_month = pd.to_datetime(df['MODULE.cts'], utc=True).dropna().dt.tz_localize(None).dt.to_period(freq)
    month = pd.to_datetime(gy['MODULE.cts'], utc=True).dt.tz_localize(None).dt.to_period(freq)
    groups, seg = _segments(gy)
    months = pd.period_range(all_month.min(), all_month.max(), freq=freq)
    quarterly = freq == 'Q'
    unit = 'quarter' if quarterly else 'month'
    assembled = all_month.value_counts().reindex(months, fill_value=0)

    colors = _segment_colors(df if ref is None else ref)
    segments = _stack_segments(seg, colors)

    fig, ax = plt.subplots(figsize=(10, 5.5))
    x = np.arange(len(months))
    bottom = np.zeros(len(months))
    for c in segments:
        per_month = month[seg == c].value_counts().reindex(months, fill_value=0)
        y = (per_month / assembled.where(assembled > 0)).fillna(0) if fraction else per_month
        y = y.to_numpy(dtype=float)
        ax.bar(x, y, bottom=bottom, width=0.8, color=colors[c], edgecolor='white', linewidth=0.5, label=c)
        bottom += y
    # Legend: every module with a flag in this group, including those stacked in 'Multiple'
    counts = _legend_counts(groups, seg, segments)
    if quarterly:
        ax.set_xticks(x, [f'Q{p.quarter}\n{p.year}' for p in months], fontsize=12)
        ax.set_xlabel('Quarter Assembled')
    else:
        ax.set_xticks(x, [f'{p.month}/{p.year}' for p in months], rotation=45, ha='right',
                      rotation_mode='anchor', fontsize=11)
        ax.set_xlabel('Month Assembled')
    ax.grid(axis='x', visible=False)
    ax.set_ylim(0, max(bottom.max(), 1e-9) * 1.05)
    # Legend lists the top of the stack first
    legend_kw = dict(fontsize=11, loc='upper left', bbox_to_anchor=(1.01, 1.0), reverse=True)
    legend = _legend_with_counts(ax, counts, **legend_kw)
    notes = [f'Stack = GRAVEYARD total ({len(gy):,} modules)',
             'Flags in several categories → "Multiple categories"',
             'Legend: all modules with flags in that category']
    if fraction:
        ax.set_ylabel('Fraction of Modules Assembled')
        ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f'{v:.0%}'))
        notes += [f'Fraction of modules assembled that {unit}',
                  f'Recent {unit}s have had less time to fail']
    else:
        ax.set_ylabel(f'# Modules / {unit.capitalize()}')
    if quarterly:
        notes.append(f'Last quarter is partial (data to {data_date})' if data_date else 'Last quarter is partial')
    ax.text(0.0, 1.02, f'BAD Flags for GRAVEYARD Modules ({title})', transform=ax.transAxes, fontsize=16)
    fig.tight_layout()
    _footnote_under_legend(fig, ax, legend, notes)
    add_data_timestamp(fig, data_date)
    fig.savefig(base_path)
    plt.close(fig)


def create_graveyard_flags_by_group(df, base_path, group_col, title='All Clusters — Quads', data_date=None,
                                    label_fn=str, ref=None, group_name='Cluster'):
    """Stacked bars per cluster or site: GRAVEYARD modules by BAD flag segment, as a fraction
    of all quads in df in that group (same segments and colours as the monthly bars), plus an
    'All' bar. Groups sorted by number of quads, largest first."""
    df = df[df[group_col].notna()]
    gy = _graveyard(df)
    if gy.empty:
        return
    groups, seg = _segments(gy)
    colors = _segment_colors(df if ref is None else ref)
    segments = _stack_segments(seg, colors)
    n_all = df[group_col].value_counts()
    keys = list(n_all.index)
    labels = [f'{label_fn(k)}\n(n={n_all[k]:,})' for k in keys] + [f'All\n(n={len(df):,})']

    fig, ax = plt.subplots(figsize=(max(10, 1.15 * len(keys) + 4.5), 5.5))
    x = np.append(np.arange(len(keys)), len(keys) + 0.6)
    bottom = np.zeros(len(x))
    for c in segments:
        per = gy.loc[seg == c, group_col].value_counts().reindex(keys, fill_value=0)
        y = np.append((per / n_all.reindex(keys)).to_numpy(dtype=float), (seg == c).sum() / len(df))
        ax.bar(x, y, bottom=bottom, width=0.75, color=colors[c], edgecolor='white', linewidth=0.5, label=c)
        bottom += y
    for xi, tot in zip(x, bottom):
        ax.text(xi, tot, f'{tot:.1%}', ha='center', va='bottom', fontsize=10)
    ax.axvline(len(keys) - 0.2, color='#888888', linestyle=':', linewidth=1.2)
    ax.set_xticks(x, labels, fontsize=10 if len(keys) > 6 else 11)
    ax.set_xlabel(group_name)
    ax.grid(axis='x', visible=False)
    ax.set_ylim(0, max(bottom.max(), 1e-9) * 1.12)
    ax.set_ylabel('Fraction of Modules Assembled')
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f'{v:.0%}'))
    legend = _legend_with_counts(ax, _legend_counts(groups, seg, segments),
                                 fontsize=11, loc='upper left', bbox_to_anchor=(1.01, 1.0), reverse=True)
    notes = [f'Stack = GRAVEYARD total ({len(gy):,} modules)',
             'Flags in several categories → "Multiple categories"',
             'Legend: all modules with flags in that category',
             f'Fraction of all quads assembled in the {group_name.lower()}']
    if group_name == 'Site':
        notes.append('Site = assembly site (MODULE.institution_code)')
    ax.text(0.0, 1.02, f'BAD Flags for GRAVEYARD Modules ({title})', transform=ax.transAxes, fontsize=16)
    fig.tight_layout()
    _footnote_under_legend(fig, ax, legend, notes)
    add_data_timestamp(fig, data_date)
    fig.savefig(base_path)
    plt.close(fig)
