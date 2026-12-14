import re
from pathlib import Path
from datetime import datetime, timedelta, timezone

import matplotlib.pyplot as plt
import pandas as pd

from itkprod.clusters import apply_cern_japan_cluster
from itkprod.components import (
    filter_components,
    load_data,
    filter_triplet_bms,
    filter_triplet_flexes,
    split_quads_by_thickness,
)
from plot_flags import (
    create_graveyard_flags_by_month, create_graveyard_flags_cumulative,
    create_graveyard_flags_monthly,
)
from plot_duration import (
    STAGE_PAIRS,
    create_batch_duration_plot,
    create_stage_duration_histograms,
    create_stage_duration_summary,
)
from itkprod.clusters import target_lines
from itkprod.grading import loadable_dates
from plot_throughput import (
    set_loadable_dates,
    create_cumulative_all_clusters,
    create_cumulative_by_site,
    create_cumulative_pipeline_plot,
    create_monthly_by_site,
    create_monthly_production,
    create_weekly_throughput,
    create_triplet_monthly_production,
    create_triplet_cumulative_pipeline_plot,
    create_triplet_cumulative_all_clusters,
    _TRIPLET_SITE_STAGES,
)
from itkprod.clusters import TRIPLET_TYPE_TO_CLUSTER
from itkprod.stages import (
    get_earliest_stage_timestamp,
    get_latest_stage_timestamp,
    get_stage_institution,
)
from itkprod.paths import INDEX_HTML, PLOTS

plt.rcParams.update({
    "font.size": 14,
    "axes.titlesize": 16,
    "axes.labelsize": 16,
    "legend.fontsize": 14,
    "xtick.labelsize": 14,
    "ytick.labelsize": 14,
    "lines.linewidth": 5,
    "patch.linewidth": 2.0,
    "figure.figsize": (6, 4),
    "savefig.dpi": 300,
    "savefig.bbox": "tight",
})
plt.style.use("seaborn-v0_8-whitegrid")

CLUSTERS = [
    "PIXEL_MODULE_JAPAN",
    "PIXEL_MODULE_CERN_JAPAN",
    "PIXEL_MODULE_FRANCE",
    "PIXEL_MODULE_GERMANY_BMBF",
    "PIXEL_MODULE_UK",
    "PIXEL_MODULE_USA",
    "PIXEL_MODULE_ITALY",
    "PIXEL_MODULE_CERN",
    "PIXEL_MODULE_GERMANY_MPI",
]

# Thin (100um, L1) quads are only built in the USA cluster; it is the only
# cluster that gets per-cluster thin/thick plots.
THICKNESS_LABELS = {'thin': 'Thin Quads (100 µm)', 'thick': 'Thick Quads (150 µm)'}
THICKNESS_SPLIT_CLUSTERS = ["PIXEL_MODULE_USA"]
# All-cluster production targets drawn on the thin/thick cumulative plots
# Production targets (to build / deliver / install) come from metadata/module_targets.json
# (production plan sheet) via itkprod.clusters.target_lines.
THICKNESS_YMAX = {'thin': 400}
THICKNESS_XMIN = {'thin': '2026-05-01'}

CLUSTER_NAMES = {
    "PIXEL_MODULE_JAPAN": "Japan", "PIXEL_MODULE_CERN_JAPAN": "Japan-CERN", "PIXEL_MODULE_FRANCE": "France",
    "PIXEL_MODULE_GERMANY_BMBF": "Germany BMBF", "PIXEL_MODULE_UK": "UK", "PIXEL_MODULE_USA": "USA",
    "PIXEL_MODULE_ITALY": "Italy", "PIXEL_MODULE_CERN": "CERN", "PIXEL_MODULE_GERMANY_MPI": "Germany MPI",
}

TRIPLET_CLUSTERS = ["TRIPLET_RING0", "TRIPLET_RING0P5", "TRIPLET_STAVE"]

TRIPLET_CLUSTER_LABELS = {
    "TRIPLET_RING0":   "R0 (Norway)",
    "TRIPLET_RING0P5": "R0.5 (Italy)",
    "TRIPLET_STAVE":   "L0 Stave (Spain)",
}

SHORT_STAGE_PAIRS = [
    ('MODULE/INIT',              'MODULE/WIREBONDING'),
    ('MODULE/WIREBONDING',       'MODULE/INITIAL_WARM'),
    ('MODULE/INITIAL_WARM',      'MODULE/PARYLENE_UNMASKING'),
    ('MODULE/PARYLENE_UNMASKING','MODULE/FINAL_COLD'),
]


def modules_last_month(df, clusters):
    stages    = ['MODULE/INIT', 'MODULE/INITIAL_WARM', 'MODULE/PARYLENE_UNMASKING', 'MODULE/FINAL_COLD']
    col_names = ['ASSEMBLY',    'INITIAL_WARM',         'PARYLENE',                  'FINAL_COLD']
    now      = datetime.now(timezone.utc)
    min_date = now - timedelta(days=30)
    rows = {}
    for cluster in clusters:
        df_cluster = df[df["MODULE.cluster_code"] == cluster]
        counts = []
        for stage in stages:
            times = pd.to_datetime(
                df_cluster['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name=stage).dropna(),
                utc=True,
            )
            if cluster == 'PIXEL_MODULE_JAPAN' and stage == 'MODULE/PARYLENE_UNMASKING':
                times = pd.to_datetime(
                    df_cluster['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/FINAL_WARM').dropna(),
                    utc=True,
                )
            counts.append(len(times[(min_date <= times) & (times <= now)]))
        rows[cluster] = counts
    result = pd.DataFrame.from_dict(rows, orient='index', columns=col_names)
    print('cluster', *col_names)
    for cluster, row in result.iterrows():
        print(cluster, *row.tolist())
    return result


def modules_last_month_by_site(df_cluster):
    """Like modules_last_month, but rows = the site (institution) where each stage was signed off."""
    stages    = ['MODULE/INIT', 'MODULE/INITIAL_WARM', 'MODULE/PARYLENE_UNMASKING', 'MODULE/FINAL_COLD']
    col_names = ['ASSEMBLY',    'INITIAL_WARM',         'PARYLENE',                  'FINAL_COLD']
    now      = datetime.now(timezone.utc)
    min_date = now - timedelta(days=30)
    is_japan = df_cluster['MODULE.cluster_code'] == 'PIXEL_MODULE_JAPAN'

    rows = {}
    for stage, col in zip(stages, col_names):
        ts        = df_cluster['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name=stage)
        eff_stage = pd.Series(stage, index=df_cluster.index)
        if stage == 'MODULE/PARYLENE_UNMASKING':
            final_warm_ts = df_cluster['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name='MODULE/FINAL_WARM')
            ts        = ts.where(~is_japan, final_warm_ts)
            eff_stage = eff_stage.where(~is_japan, 'MODULE/FINAL_WARM')
        times  = pd.to_datetime(ts, utc=True)
        recent = times.notna() & (min_date <= times) & (times <= now)
        sites  = [
            get_stage_institution(inst, locs, st)
            for inst, locs, st in zip(
                df_cluster.loc[recent, 'MODULE.institution_code'],
                df_cluster.loc[recent, 'MODULE.locations'],
                eff_stage[recent],
            )
        ]
        for site, cnt in pd.Series(sites).value_counts().items():
            rows.setdefault(site, {})[col] = cnt

    result = pd.DataFrame.from_dict(rows, orient='index').reindex(columns=col_names, fill_value=0)
    return result.fillna(0).astype(int).sort_index()


TRIPLET_SHORT_STAGE_PAIRS = [
    ('MODULE/INIT',            'MODULE/WIREBONDING'),
    ('MODULE/WIREBONDING',     'MODULE/INITIAL_WARM'),
    ('MODULE/INITIAL_WARM',    'MODULE/THERMAL_CYCLES'),
    ('MODULE/THERMAL_CYCLES',  'MODULE/FINAL_COLD'),
]


def triplet_modules_last_month(df, clusters):
    stages    = ['MODULE/INIT', 'MODULE/INITIAL_WARM', 'MODULE/THERMAL_CYCLES', 'MODULE/FINAL_COLD']
    col_names = ['ASSEMBLY',    'INITIAL_WARM',         'THERMAL_CYCLES',         'FINAL_COLD']
    now      = datetime.now(timezone.utc)
    min_date = now - timedelta(days=30)
    rows = {}
    for cluster in clusters:
        df_cluster = df[df["MODULE.cluster_code"] == cluster]
        counts = []
        for stage in stages:
            times = pd.to_datetime(
                df_cluster['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name=stage).dropna(),
                utc=True,
            )
            counts.append(len(times[(min_date <= times) & (times <= now)]))
        rows[cluster] = counts
    result = pd.DataFrame.from_dict(rows, orient='index', columns=col_names)
    print('cluster', *col_names)
    for cluster, row in result.iterrows():
        print(cluster, *row.tolist())
    return result


def triplet_modules_last_month_by_site(df_cluster):
    """Like modules_last_month_by_site but for triplets (no parylene)."""
    stages    = ['MODULE/INIT', 'MODULE/INITIAL_WARM', 'MODULE/THERMAL_CYCLES', 'MODULE/FINAL_COLD']
    col_names = ['ASSEMBLY',    'INITIAL_WARM',         'THERMAL_CYCLES',         'FINAL_COLD']
    now      = datetime.now(timezone.utc)
    min_date = now - timedelta(days=30)

    rows = {}
    for stage, col in zip(stages, col_names):
        ts    = df_cluster['MODULE.stages'].apply(get_earliest_stage_timestamp, stage_name=stage)
        times = pd.to_datetime(ts, utc=True)
        recent = times.notna() & (min_date <= times) & (times <= now)
        sites  = [
            get_stage_institution(inst, locs, stage)
            for inst, locs in zip(
                df_cluster.loc[recent, 'MODULE.institution_code'],
                df_cluster.loc[recent, 'MODULE.locations'],
            )
        ]
        for site, cnt in pd.Series(sites).value_counts().items():
            rows.setdefault(site, {})[col] = cnt

    result = pd.DataFrame.from_dict(rows, orient='index').reindex(columns=col_names, fill_value=0)
    return result.fillna(0).astype(int).sort_index()


def _completion_dates():
    """Serial number -> completion date of every quad in the yield denominator (Final Cold /
    Unhappy / Graveyard / stuck), dated as in the cumulative yield plots; None without the
    graded parquet."""
    from itkprod.grading import PARQUET, load_quads
    if not Path(PARQUET).exists():
        return None
    from plot_yield_evolution import prepare_denom
    denom = prepare_denom(load_quads()[0])
    return pd.Series(denom["_date"].to_numpy(), index=denom["MODULE.serialNumber"].to_numpy()).dropna()


def main():
    module_df, bm_df_raw, flex_df_raw, data_date = load_data()
    module_df, bm_df, flex_df = filter_components(module_df, bm_df_raw, flex_df_raw)
    module_df, bm_df          = apply_cern_japan_cluster(module_df, bm_df)

    quad_df = module_df[module_df['MODULE.type_code'].str.contains('QUAD', na=False)]
    set_loadable_dates(loadable_dates())  # black "Loadable v1.0.0" line in the cumulative pipelines

    create_monthly_production(quad_df, f"{PLOTS}/monthly_modules.png", cluster="All Clusters — Quads", data_date=data_date)
    create_cumulative_all_clusters(quad_df, bm_df, flex_df, str(PLOTS), data_date=data_date, label="All Clusters — Quads",
                                   targets=target_lines("quads"))

    for thickness, (t_quad_df, t_bm_df, t_flex_df) in split_quads_by_thickness(quad_df, bm_df, flex_df).items():
        label = THICKNESS_LABELS[thickness]
        create_monthly_production(t_quad_df, f"{PLOTS}/monthly_modules_{thickness}.png",
                                  cluster=f"All Clusters — {label}", data_date=data_date)
        create_cumulative_all_clusters(t_quad_df, t_bm_df, t_flex_df, str(PLOTS), data_date=data_date,
                                       label=f"All Clusters — {label}", suffix=f"_{thickness}",
                                       targets=target_lines(thickness),
                                       ymax=THICKNESS_YMAX.get(thickness),
                                       xmin=THICKNESS_XMIN.get(thickness))
        for cluster in THICKNESS_SPLIT_CLUSTERS:
            name = f"{cluster.replace('PIXEL_MODULE_', '')} — {label}"
            create_monthly_production(t_quad_df[t_quad_df['MODULE.cluster_code'] == cluster],
                                      f"{PLOTS}/monthly_modules_{cluster}_{thickness}.png",
                                      cluster=name, data_date=data_date)
            create_cumulative_pipeline_plot(t_quad_df, t_bm_df, t_flex_df, cluster, str(PLOTS), data_date=data_date,
                                            targets=target_lines(cluster, thickness),
                                            label=name, suffix=f"_{thickness}")

    for cluster in CLUSTERS:
        print(cluster)
        df_cluster = quad_df[quad_df['MODULE.cluster_code'] == cluster]
        create_monthly_production(df_cluster, f"{PLOTS}/monthly_modules_{cluster}.png", cluster=cluster, data_date=data_date)
        create_weekly_throughput(df_cluster, f"{PLOTS}/weekly_modules_{cluster}.png", cluster=cluster, data_date=data_date)
        create_cumulative_pipeline_plot(quad_df, bm_df, flex_df, cluster, str(PLOTS), data_date=data_date,
                                        targets=target_lines(cluster))
        create_monthly_by_site(df_cluster, str(PLOTS), cluster=cluster, data_date=data_date)
        create_cumulative_by_site(df_cluster, str(PLOTS), cluster=cluster, data_date=data_date)

    create_graveyard_flags_by_month(quad_df, f"{PLOTS}/graveyard_bad_flags_by_month.png",
                                    title="All Clusters — Quads", data_date=data_date)
    create_graveyard_flags_cumulative(quad_df, f"{PLOTS}/graveyard_bad_flags_cumulative.png",
                                      title="All Clusters — Quads", data_date=data_date)
    create_graveyard_flags_cumulative(quad_df, f"{PLOTS}/graveyard_bad_flags_cumulative_fraction.png",
                                      title="All Clusters — Quads", data_date=data_date, fraction=True)
    create_graveyard_flags_monthly(quad_df, f"{PLOTS}/graveyard_bad_flags_monthly.png",
                                   title="All Clusters — Quads", data_date=data_date)
    create_graveyard_flags_monthly(quad_df, f"{PLOTS}/graveyard_bad_flags_monthly_fraction.png",
                                   title="All Clusters — Quads", data_date=data_date, fraction=True)
    create_graveyard_flags_monthly(quad_df, f"{PLOTS}/graveyard_bad_flags_quarterly.png",
                                   title="All Clusters — Quads", data_date=data_date, freq='Q')
    create_graveyard_flags_monthly(quad_df, f"{PLOTS}/graveyard_bad_flags_quarterly_fraction.png",
                                   title="All Clusters — Quads", data_date=data_date, fraction=True, freq='Q')
    create_graveyard_flags_by_month(quad_df, f"{PLOTS}/graveyard_bad_flags_by_graveyard_month.png",
                                    title="All Clusters — Quads", data_date=data_date, when='graveyard')
    denom_dates = _completion_dates()  # yield denominator, dated by completion (for "% of completed")
    create_graveyard_flags_by_month(quad_df, f"{PLOTS}/graveyard_bad_flags_by_graveyard_month_fraction.png",
                                    title="All Clusters — Quads", data_date=data_date, when='graveyard', fraction=True,
                                    denom_dates=denom_dates)
    # Per cluster (colours fixed by the all-cluster data via ref=quad_df)
    for cluster in CLUSTERS:
        df_cluster = quad_df[quad_df['MODULE.cluster_code'] == cluster]
        title = f"{CLUSTER_NAMES[cluster]} — Quads"
        kw = dict(title=title, data_date=data_date, ref=quad_df)
        create_graveyard_flags_monthly(df_cluster, f"{PLOTS}/graveyard_bad_flags_quarterly_fraction_{cluster}.png",
                                       fraction=True, freq='Q', **kw)
        create_graveyard_flags_monthly(df_cluster, f"{PLOTS}/graveyard_bad_flags_monthly_fraction_{cluster}.png",
                                       fraction=True, **kw)
        create_graveyard_flags_cumulative(df_cluster, f"{PLOTS}/graveyard_bad_flags_cumulative_fraction_{cluster}.png",
                                          fraction=True, **kw)
        create_graveyard_flags_by_month(df_cluster, f"{PLOTS}/graveyard_bad_flags_by_graveyard_month_{cluster}.png",
                                        title=title, data_date=data_date, when='graveyard')
        create_graveyard_flags_by_month(df_cluster, f"{PLOTS}/graveyard_bad_flags_by_graveyard_month_fraction_{cluster}.png",
                                        title=title, data_date=data_date, when='graveyard', fraction=True,
                                        denom_dates=denom_dates)
        create_graveyard_flags_monthly(df_cluster, f"{PLOTS}/graveyard_bad_flags_monthly_{cluster}.png", **kw)
        create_graveyard_flags_monthly(df_cluster, f"{PLOTS}/graveyard_bad_flags_quarterly_{cluster}.png", freq='Q', **kw)
    create_batch_duration_plot(quad_df, CLUSTERS, str(PLOTS), data_date=data_date)
    create_batch_duration_plot(quad_df, ['ALL'], str(PLOTS), data_date=data_date)
    modules_last_month(quad_df, CLUSTERS)
    create_stage_duration_histograms(quad_df, CLUSTERS, str(PLOTS), data_date=data_date)
    create_stage_duration_summary(quad_df, CLUSTERS, str(PLOTS), data_date=data_date)
    create_stage_duration_summary(quad_df, CLUSTERS, str(PLOTS), pairs=SHORT_STAGE_PAIRS, suffix='_short', data_date=data_date)
    create_stage_duration_summary(quad_df, ['ALL'], str(PLOTS), pairs=SHORT_STAGE_PAIRS, suffix='_short', data_date=data_date)

    # ── Triplet plots ─────────────────────────────────────────────────────────
    import os
    os.makedirs(f"{PLOTS}/triplets", exist_ok=True)

    triplet_bm_df   = filter_triplet_bms(bm_df_raw)
    triplet_flex_df = filter_triplet_flexes(flex_df_raw)
    triplet_df = module_df[module_df['MODULE.type_code'].str.contains('TRIPLET', na=False)].copy()
    triplet_df['MODULE.cluster_code'] = triplet_df['MODULE.type_code'].map(TRIPLET_TYPE_TO_CLUSTER)
    # parent module creation time, to cap late-logged BM / flex reception dates (as for quads)
    parent_cts = {}
    for col in ['BARE_MODULE_0.serialNumber', 'BARE_MODULE_1.serialNumber', 'BARE_MODULE_2.serialNumber']:
        if col in triplet_df:
            parent_cts.update(zip(triplet_df[col], triplet_df['MODULE.cts']))
    triplet_bm_df['BARE_MODULE.parent_cts'] = triplet_bm_df['BARE_MODULE.serialNumber'].map(parent_cts)
    # A flex in a triplet counts as received even if filter_triplet_flexes drops it (BOM
    # version not set on ~80 of them) or it has no reception sign-off (date = module creation)
    in_module = flex_df_raw[flex_df_raw['PCB.hasParent_MODULE'].isin(triplet_df['MODULE.serialNumber'])
                            & ~flex_df_raw.index.isin(triplet_flex_df.index)].copy()
    in_module['PCB.cluster_code'] = in_module['PCB.hasParent_MODULE'].map(
        dict(zip(triplet_df['MODULE.serialNumber'], triplet_df['MODULE.cluster_code'])))
    triplet_flex_df = pd.concat([triplet_flex_df, in_module])
    triplet_flex_df['PCB.parent_cts'] = triplet_flex_df['PCB.hasParent_MODULE'].map(
        dict(zip(triplet_df['MODULE.serialNumber'], triplet_df['MODULE.cts'])))

    create_triplet_monthly_production(triplet_df, f"{PLOTS}/triplets/monthly_modules.png", data_date=data_date)
    create_triplet_cumulative_all_clusters(triplet_df, triplet_bm_df, triplet_flex_df, f"{PLOTS}/triplets", data_date=data_date,
                                           targets=target_lines("triplets"))

    # per-site plots: delete last run's files so a site that no longer builds a flavour drops out
    for stale in [*(PLOTS / "triplets").glob("*_by_site_TRIPLET_*.png"), *(PLOTS / "triplets").glob("weekly_modules_TRIPLET_*.png")]:
        stale.unlink()
    for cluster in TRIPLET_CLUSTERS:
        print(cluster)
        df_cluster = triplet_df[triplet_df['MODULE.cluster_code'] == cluster]
        create_triplet_monthly_production(df_cluster, f"{PLOTS}/triplets/monthly_modules_{cluster}.png", cluster=cluster, data_date=data_date)
        create_triplet_cumulative_pipeline_plot(triplet_df, triplet_bm_df, triplet_flex_df, cluster, f"{PLOTS}/triplets",
                                                data_date=data_date, targets=target_lines(cluster))
        create_monthly_by_site(df_cluster, f"{PLOTS}/triplets", cluster=cluster, data_date=data_date, site_stages=_TRIPLET_SITE_STAGES)
        create_cumulative_by_site(df_cluster, f"{PLOTS}/triplets", cluster=cluster, data_date=data_date, site_stages=_TRIPLET_SITE_STAGES)
    write_triplet_site_grids()

    triplet_modules_last_month(triplet_df, TRIPLET_CLUSTERS)
    create_stage_duration_summary(triplet_df, TRIPLET_CLUSTERS, f"{PLOTS}/triplets",
                                  pairs=TRIPLET_SHORT_STAGE_PAIRS, suffix='_short', data_date=data_date)
    create_stage_duration_summary(triplet_df, ['ALL'], f"{PLOTS}/triplets",
                                  pairs=TRIPLET_SHORT_STAGE_PAIRS, suffix='_short', data_date=data_date)


TRIPLET_LABEL = {"TRIPLET_RING0": "R0", "TRIPLET_RING0P5": "R0.5", "TRIPLET_STAVE": "L0 Stave"}


def write_triplet_site_grids():
    """Rewrite the Triplets page per-flavour site grids in web/index.html (between
    <!-- TRIPLET-SITE-GRID-<cluster>-START/END -->): one monthly | cumulative row per site that
    has a plot this run, so sites that start building a flavour appear without editing the page."""
    html = INDEX_HTML.read_text()
    for cluster in TRIPLET_CLUSTERS:
        prefix = f"monthly_by_site_{cluster}_"
        sites = sorted(f.name[len(prefix):-4] for f in (PLOTS / "triplets").glob(f"{prefix}*.png"))
        label = TRIPLET_LABEL.get(cluster, cluster)
        rows = "".join(
            f'    <div class="panel"><img src="plots/triplets/{kind}_by_site_{cluster}_{s}.png" '
            f'alt="{title} by site — {label} {s}"></div>\n'
            for s in sites for kind, title in (("monthly", "Monthly"), ("cumulative", "Cumulative")))
        start, end = f"<!-- TRIPLET-SITE-GRID-{cluster}-START -->", f"<!-- TRIPLET-SITE-GRID-{cluster}-END -->"
        pat = re.compile(re.escape(start) + ".*?" + re.escape(end), re.S)
        if not pat.search(html):
            print(f"warning: {start} not found in {INDEX_HTML}")
            continue
        html = pat.sub(lambda _: f"{start}\n{rows}    {end}", html)
        print(f"Triplet site grid {label}: {', '.join(sites) or 'none'}")
    INDEX_HTML.write_text(html)


if __name__ == "__main__":
    main()
