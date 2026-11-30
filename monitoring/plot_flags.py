import re

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import PowerNorm
import pandas as pd

from plot_throughput import _legend_with_counts
from itkprod.plotting import HEATMAP_CMAP, add_data_timestamp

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


def _graveyard_date(stages):
    """Latest move to GRAVEYARD (MODULE/GRAVEYARD or a post-loading .../GRAVEYARD) in the history."""
    try:
        return max((e['dateTime'] for e in stages if e['code'].endswith('GRAVEYARD')), default=None)
    except TypeError:
        return None


def create_graveyard_flags_by_month(df, base_path, title='All Clusters — Quads', data_date=None,
                                    when='assembly', fraction=False, denom_dates=None):
    """Heatmap of BAD flag category vs. month for GRAVEYARD modules.
    when='assembly': month assembled (MODULE.cts).
    when='graveyard': month moved to GRAVEYARD (latest GRAVEYARD sign-off); adds a
    'No BAD category flag' row so the column totals add up.
    fraction=True: cell = % of the modules *completed* that month (the yield denominator: Final
    Cold, Unhappy, Graveyard or stuck, dated as in the cumulative yield plots) that went to
    GRAVEYARD with a flag in the category. denom_dates: Series serial number -> completion date."""
    gy = df[df['MODULE.currentStage_code'].str.endswith('GRAVEYARD', na=False)]
    if gy.empty:
        return
    by_gy = when == 'graveyard'
    dates = gy['MODULE.stages'].apply(_graveyard_date) if by_gy else gy['MODULE.cts']
    month = pd.to_datetime(dates, utc=True, format='ISO8601').dt.tz_localize(None).dt.to_period('M')
    gy, month = gy[month.notna()], month[month.notna()]
    cats = gy['MODULE.flags'].apply(_flag_categories)
    if by_gy:
        cats = cats.apply(lambda cs: cs or {NO_CATEGORY})
    months = pd.period_range(month.min(), month.max(), freq='M')
    rows = list(BAD_FLAG_CATEGORIES) + ([NO_CATEGORY] if by_gy else [])
    counts = pd.DataFrame(0, index=rows, columns=months)
    for mo, cs in zip(month, cats):
        for c in cs:
            counts.loc[c, mo] += 1
    per_month = month.value_counts().reindex(months, fill_value=0)
    if fraction:
        if denom_dates is None:
            return
        d = denom_dates[denom_dates.index.isin(df['MODULE.serialNumber'])]
        d = pd.to_datetime(d, utc=True).dt.tz_localize(None).dt.to_period('M')
        n_done = d.value_counts().reindex(months, fill_value=0)

    # The GRAVEYARD-month version sits in the website's Bad Flags grid next to 10x5.5 plots,
    # so it uses the same size (and smaller fonts); the assembly-month version keeps 14x6.
    compact = by_gy
    fs = (lambda big, small: small if compact else big)
    fig, ax = plt.subplots(figsize=(10, 5.5) if compact else (14, 6))
    data = counts.to_numpy().astype(float)
    if fraction:
        data = 100 * data / np.where(n_done.to_numpy() > 0, n_done.to_numpy(), np.nan)
        data = np.nan_to_num(data)
    # sqrt scale so a single bulk month (e.g. a cell-isolation batch) doesn't wash out the rest
    norm = PowerNorm(gamma=0.5, vmin=0, vmax=data.max() * 1.15)
    ax.imshow(np.where(data > 0, data, np.nan), cmap=HEATMAP_CMAP, aspect='auto', norm=norm)
    for i in range(len(rows)):
        for j in range(len(months)):
            v = data[i, j]
            if v:
                txt = (f'{v:.0f}' if v >= 0.5 else '<1') if fraction else f'{int(v)}'
                ax.text(j, i, txt, ha='center', va='center', fontsize=fs(9, 7.5),
                        color='white' if norm(v) > 0.6 else 'black')
    # Row totals on the right, graveyard modules per assembly month on top
    for i, row in enumerate(rows):
        tot = counts.loc[row].sum()
        txt = f'{100 * tot / max(n_done.sum(), 1):.1f}%' if fraction else f'{tot:,}'
        ax.text(len(months) - 0.3, i, txt, ha='left', va='center', fontsize=fs(10, 8.5))
    for j, n in enumerate(per_month):
        top = (f'{100 * n / n_done.iloc[j]:.0f}%' if n_done.iloc[j] else '') if fraction else n
        ax.text(j, -0.75, top, ha='center', va='bottom', fontsize=fs(9, 7.5), color='dimgray')
    top_all = f'{100 * len(gy) / max(n_done.sum(), 1):.0f}%' if fraction else f'{len(gy):,}'
    ax.text(len(months) - 0.3, -0.75, top_all, ha='left', va='bottom', fontsize=fs(10, 8.5), color='dimgray')

    ax.set_yticks(range(len(rows)), rows, fontsize=fs(12, 10))
    ax.set_xticks(range(len(months)), [f'{p.month}/{p.year}' for p in months], rotation=45, ha='right', fontsize=fs(11, 9))
    ax.set_xticks(np.arange(len(months) + 1) - 0.5, minor=True)
    ax.set_yticks(np.arange(len(rows) + 1) - 0.5, minor=True)
    ax.grid(False)
    ax.grid(which='minor', color='white', linewidth=2)
    ax.tick_params(which='minor', length=0)
    ax.set_ylim(len(rows) - 0.5, -1.4)
    ax.set_xlabel('Month Moved to GRAVEYARD' if by_gy else 'Month Assembled')
    ax.set_title(f'BAD Flags for GRAVEYARD Modules ({title})' + (' — % of completed' if fraction else ''),
                 loc='left', fontsize=16, pad=12)
    note = (('cell / top row = % of the modules completed that month (Final Cold, Unhappy, Graveyard or stuck)\n'
             'that went to GRAVEYARD (with that flag); right: % of all completed; ') if fraction else
            'top row: GRAVEYARD modules per month; right: row totals\n') + \
        'a module with flags in several categories is counted in each'

    if compact:  # no room beside the title: note at the bottom left, opposite the data stamp
        fig.text(0.01, 0.01, note, ha='left', va='bottom', fontsize=8, color='dimgray')
    else:
        ax.text(1.0, 1.01, note, transform=ax.transAxes, ha='right', va='bottom', fontsize=9, color='dimgray')
    fig.tight_layout(rect=(0, 0.06, 1, 1) if compact else None)  # room for the footnote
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
    ax.set_ylim(0, 1.0 if fraction else max(bottom.max(), 1e-9) * 1.05)  # fractions: fixed 0-100%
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

