"""Yield analysis for quad modules after grading: text reports plus plots.

Text sections (printed to stdout):
  1. Overall yield by grading category
  2. Yield by hybridisation vendor
  3. Yield by cluster
  4. Yield by current location
  5. Yield by month of module creation
  6. Yield by bare module batch
  7. Yield by IREF_TRIM version
  8. Per-cluster yield + exclusive failure-category / BAD-flag breakdown by
     FC (not UG) / Unhappy / Graveyard. Each failing module is assigned to
     exactly one failure category in priority order (IV, AR, SLDO, ...);
     modules with only missing data are grouped as "Missing data only".

Plots:
  web/plots/quad_cluster_yield.png
    Grouped bars: yield for each of the three grade definitions per cluster.
    Denominator: modules that reached FC or beyond (FC + Unhappy + Graveyard).

  web/plots/site_yield_<CLUSTER>.png
    Same grouped-bar yield plot, but per site within a cluster. Site = where
    the module's QC outcome was decided: the site of its first Final Cold
    (retests at a later site don't count), else the site holding it when it
    was moved to Unhappy/Graveyard; never a parylene / loading / transit site
    (metadata/service_sites.json). See the comment above SITE_COL.

  web/plots/failure_categories_exclusive_<CLUSTER>.png / _all_clusters.png
    Horizontal bar chart of the exclusive failure-category breakdown (same
    classification as the section 8 text report): each failing module counted
    in exactly one category, its highest-priority real failure.

  web/plots/failure_categories_inclusive_<CLUSTER>.png / _all_clusters.png
    Same, but inclusive: a module failing multiple test types is counted in
    every matching category, so bar counts can sum to more than the number
    of failing modules.
"""

from __future__ import annotations

import json
import re

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd
import seaborn as sns

from itkprod.clusters import load_module_targets
from itkprod.grading import (
    ALL_CATEGORY_LABELS,
    FC_DATE_COL,
    FC_STAGES,
    FC_UG_COLORS,
    FAILURE_PRIORITY,
    FAILURE_PRIORITY_FILTER,
    FAILURE_TYPE_CATEGORIES,
    FAILURE_TYPE_LABELS,
    TIER_COLS,
    MODULE_CATEGORY_COL,
    MODULE_CATEGORY_ORDER,
    CRITERIA_NOTE,
    LEGEND_FONTSIZE,
    SHORT,
    STUCK_COL,
    V100_COL,
    add_v100_loadable,
    UG_STAGES,
    _key_matches_prefix,
    add_module_category,
    add_source_note,
    data_date_str,
    classify_failure_type,
    classify_module,
    classify_module_all,
    format_failure_label,
    load_quads,
    short_batch_label,
    vendor,
)
from itkprod.paths import METADATA, PLOTS


# Failure analysis is measured against GRADING.GRADE.loadable. A module "fails"
# when it is not loadable; the reasons come from upstream's group failure
# analysis (GRADING.FAILURE.electrical / .non_electrical), which reports what
# blocks each bitmap group from reaching its best ("target") path.
RELAXED_TIER_LABEL = "Loadable"
RELAXED_GRADE_COL    = "GRADING.GRADE.loadable"
RELAXED_EL_FAIL_COL  = "GRADING.FAILURE.electrical"
RELAXED_NON_EL_FAIL_COL = "GRADING.FAILURE.non_electrical"

# Per-module computed column: a synthetic JSON blob merging the electrical and
# non-electrical group failure blobs, giving classify_module a complete
# picture of why the module is not loadable.
YELLOW_BLOB_COL = "_yellow_blob"

_GROUP_BLOB_KEYS = {"target", "out_of_range", "missing", "target_extra", "_status", "path"}


def _flatten_group_blob(d: dict) -> dict:
    """Convert a group failure blob to the flat {"<stage>.<cut>": details} format.

    Group blobs nest entries as {bucket: {cut: {stage: entry}}}; the flat
    format (used by classify_module / format_failure_label) keys each entry by
    "<stage>.<test_type>.<param>" with "reason" and "stage" fields. Every
    entry in the "missing" bucket becomes reason "data_unavailable" (the
    original reason is kept as "orig_reason").
    """
    status = d.get("_status")
    if status == "not_approved":
        return {"NOT_APPROVED_COMBINATION": {"reason": "not_approved", "path": d.get("path")}}
    if status is not None:  # loadable / passes / unevaluated: nothing blocking here
        return {}
    flat: dict = {}
    for bucket in ("out_of_range", "target_extra", "missing"):
        for cut, stages in d.get(bucket, {}).items():
            for stage, entry in stages.items():
                e = {**entry, "stage": stage}
                if bucket == "missing":
                    e["orig_reason"] = entry.get("reason")
                    e["reason"] = "data_unavailable"
                else:
                    e.setdefault("reason", "out_of_range")
                flat[f"{stage}.{cut}"] = e
    for k, v in d.items():  # e.g. MODULE.FORBIDDEN
        if k not in _GROUP_BLOB_KEYS:
            flat[k] = v if isinstance(v, dict) else {"reason": "out_of_range", "actual": v}
    return flat


def _parse_blob(blob: str | None, is_ug: bool) -> dict:
    """Parse a group failure blob; strip data_unavailable entries for UG modules."""
    if not blob:
        return {}
    try:
        d = _flatten_group_blob(json.loads(blob))
    except (TypeError, json.JSONDecodeError):
        return {}
    if is_ug:
        return {k: v for k, v in d.items() if v.get("reason") != "data_unavailable"}
    return d


def _apply_failure_filter(d: dict) -> dict:
    """Strip entries that match a FAILURE_PRIORITY prefix but fail its value filter.

    Example: Disabled Columns (E_SUMMARY.MODULE_DISABLED_COLUMNS_NUMBER) is only a
    real blocker when actual > 6144; entries below that threshold are stripped here
    because they are within UpTo2CC tolerance and should not prevent other real
    failures from being classified.

    This function intentionally does NOT strip data_unavailable entries — that
    distinction is handled separately in _intersect_yellow_blob so the two failure
    modes (missing data vs. below-threshold) can be treated differently.
    """
    excluded: set[str] = set()
    for _, prefix in FAILURE_PRIORITY:
        filt = FAILURE_PRIORITY_FILTER.get(prefix)
        if filt is None:
            continue
        for k in d:
            if _key_matches_prefix(k, prefix) and not filt(d[k]):
                excluded.add(k)
    return {k: d[k] for k in d if k not in excluded}


def _intersect_yellow_blob(row: pd.Series) -> str | None:
    """Return a merged failure JSON blob for a non-loadable module.

    Merges the electrical and non-electrical group failure blobs
    (RELAXED_EL_FAIL_COL, RELAXED_NON_EL_FAIL_COL) to give classify_module a
    complete picture of why the module is not loadable.

    Returns None when no applicable failures are found (module excluded from plots).
    """
    is_ug = row.get("_is_ug", False)

    el_blob    = _parse_blob(row.get(RELAXED_EL_FAIL_COL),     is_ug)
    nonel_blob = _parse_blob(row.get(RELAXED_NON_EL_FAIL_COL), is_ug)

    # Merge blobs; electrical entries take precedence on key collision.
    merged = {**nonel_blob, **el_blob}

    if not merged:
        return None

    # Separate real failures from missing-data entries.
    real_entries = {k: v for k, v in merged.items()
                    if v.get("reason") != "data_unavailable"}

    if not real_entries:
        return json.dumps({"_missing": {"reason": "data_unavailable"}})

    # Strip below-threshold entries (FAILURE_PRIORITY_FILTER; currently none).
    filtered = _apply_failure_filter(real_entries)
    if not filtered:
        # Real failures are all below threshold — return unfiltered so
        # classify_module can apply its own filter and return None (exclude).
        return json.dumps(real_entries)

    return json.dumps(filtered)


def add_yellow_failure_blob(df: pd.DataFrame) -> pd.DataFrame:
    """Add YELLOW_BLOB_COL: synthetic intersection blob of universal yellow failures.

    Stuck modules (no outcome yet, counted as failed) get no blob, so they are
    excluded from the failure-category rows and shown as the "Stuck" summary row.
    """
    df[YELLOW_BLOB_COL] = df.apply(_intersect_yellow_blob, axis=1)
    df.loc[df[STUCK_COL], YELLOW_BLOB_COL] = None
    return df

# Footnote on the cluster / site yield bar plots, defining the GRADE_DEFS labels.
YIELD_BAR_FOOTNOTE = (
    "Loadable v1.0.0: upstream module-grading v1.0.0 criteria (<= 1.2% bad pixels per module, "
    "<= 2 core columns per module, OB backside flatness).\n"
    "Loadable Up to 5%: <= 5% bad pixels per chip (including disconnected and core-column pixels); "
    "core columns only via the CC category (<= 2 per chip); no OB flatness cut.\n"
    "Loadable Up to 5% & No Non-el: as Up to 5%, with no non-electrical requirements.\n"
    "Denominator: quads at Final Cold or later, Unhappy, Graveyard, or stuck (assembled > 165 d ago and "
    "no stage change for > 90 d; counted as failed)."
)

GRADE_DEFS: list[tuple[str, str, str]] = [
    (V100_COL,                                                  "Loadable v1.0.0",                     "#bdbdbd"),
    ("GRADING.GRADE.loadable",                                  "Loadable Up to 5%",                   "tab:green"),
    ("GRADING.GRADE.electrical_loadable_nonel_no_requirements", "Loadable Up to 5% & No Non-el", "#fdd835"),
]

CLUSTER_COL = "MODULE.cluster_code"

# Site = the institution where the module's QC outcome was decided, not the assembly site.
#   1. Reached Final Cold: the institution of the FINAL_COLD E_SUMMARY. The export keeps only the
#      *latest* E_SUMMARY, so a retest at a later site (e.g. UK modules retested at the RAL loading
#      site, Japan modules retested in Italy after software updates) would take the module away from
#      the site that did its Final Cold. If the module only arrived at the E_SUMMARY site after its
#      first FINAL_COLD sign-off, the site is instead where it was at that first sign-off.
#   2. Never reached Final Cold (mostly Unhappy/Graveyard): where the shipment history
#      (MODULE.locations) puts it at its first move to Unhappy/Graveyard. Deliberately NOT
#      MODULE.currentLocation_code, which drifts when failed modules are shipped on.
#   Both look-ups allow LOCATION_GRACE: sites often register a module's arrival minutes to hours
#   after bulk-signing its stages (e.g. a France module failed at LPNHE was registered back from
#   APS 7 min after the GRAVEYARD sign-off).
#   3. Service sites (metadata/service_sites.json: parylene, loading, transit) are never credited:
#      the module goes to the last other site it was at before arriving there.
#   4. Fallback: assembly site (MODULE.institution_code) — no shipment history before that time.
ASSEMBLY_COL = "MODULE.institution_code"
FC_SITE_COL  = "MODULE.MODULE/FINAL_COLD.E_SUMMARY.institution_code"
SITE_COL     = "_site"
LOCATION_GRACE = pd.Timedelta(days=1)


def _load_service_sites() -> dict[str, set[str]]:
    """{cluster code or 'all': set of service-site codes} from metadata/service_sites.json."""
    raw = json.loads((METADATA / "service_sites.json").read_text())
    return {k: set(v) for k, v in raw.items() if not k.startswith("_")}


SERVICE_SITES = _load_service_sites()

# A few institution/location codes read awkwardly as raw plot/table labels.
INSTITUTION_LABEL_OVERRIDES: dict[str, str] = {
    "LBNL_PIXEL_MODULES": "LBNL",
}


def institution_label(code: str) -> str:
    return INSTITUTION_LABEL_OVERRIDES.get(code, code)

# Fixed per-bin width (inches) so bar width stays consistent regardless of how
# many sites/clusters are in a given plot, rather than a fixed total figure width.
BIN_WIDTH  = 1.1
MIN_WIDTH  = 8
FIG_HEIGHT = 7


def _figsize(n_groups: int) -> tuple[float, float]:
    return (max(MIN_WIDTH, BIN_WIDTH * n_groups), FIG_HEIGHT)


def _apply_style(ax: plt.Axes, labels: list[str], rotation: int = 90) -> None:
    ax.set_xticks(np.arange(len(labels)))
    ax.set_xticklabels(labels, rotation=rotation, ha="right")
    ax.grid(axis="y", linestyle="--", linewidth=0.6, alpha=0.5)
    ax.xaxis.grid(False)
    ax.set_axisbelow(True)
    for midpoint in np.arange(len(labels) - 1) + 0.5:
        ax.axvline(midpoint, color="grey", linewidth=0.8, alpha=0.4, zorder=0)


# ---------------------------------------------------------------------------
# Text yield tables (sections 1-7)
# ---------------------------------------------------------------------------


def yield_stats(series: pd.Series) -> str:
    n      = len(series)
    passes = (series == 1).sum()
    pct    = 100 * passes / n if n > 0 else 0
    return f"{passes}/{n} ({pct:.1f}%)"


def yield_table(df: pd.DataFrame, group_col: str, min_count: int = 5) -> pd.DataFrame:
    """Build a yield table grouped by group_col, sorted by green yield descending."""
    has_ug_col = "_is_uh_complete" in df.columns
    rows = []
    for group, grp in df.groupby(group_col, sort=False):
        if len(grp) < min_count:
            continue
        row = {"group": group, "n": len(grp)}
        if has_ug_col:
            row["n_fc"]  = int((~grp["_is_ug"] & ~grp[STUCK_COL]).sum())
            row["n_st"]  = int(grp[STUCK_COL].sum())
            row["n_uh_c"] = int(grp["_is_uh_complete"].sum())
            row["n_uh_i"] = int(grp["_is_uh_incomplete"].sum())
            row["n_gr"]   = int(grp["_is_gr"].sum())
        for cat, col in TIER_COLS.items():
            passes = (grp[col] == 1).sum()
            row[f"{cat}_pass"] = passes
            row[f"{cat}_pct"]  = 100 * passes / len(grp)
        rows.append(row)
    return (
        pd.DataFrame(rows)
        .sort_values("green_pct", ascending=False)
        .reset_index(drop=True)
    )


PRINT_CATS: list[tuple[str, str, int]] = [
    ("green",                                     "green",                    14),
    ("loadable",                                  "Loadable",                 18),
    ("electrical_loadable_nonel_no_requirements", "Loadable, no non-el req.", 24),
]


def print_yield_table(tbl: pd.DataFrame, title: str) -> None:
    has_ug   = "n_uh_c" in tbl.columns
    base     = 25 + 1 + 5 + (20 if has_ug else 0)  # Group + N (+ FC + UH+ + UH- + GV + ST)
    cat_span = sum(w + 2 for _, _, w in PRINT_CATS)
    width    = base + cat_span
    print(f"\n{'='*width}\n  {title}\n{'='*width}")
    cat_header = "  ".join(f"{label:>{w}}" for _, label, w in PRINT_CATS)
    if has_ug:
        header = f"{'Group':<25} {'N':>5} {'FC':>5} {'UH+':>4} {'UH-':>4} {'GV':>3} {'ST':>3}  {cat_header}"
    else:
        header = f"{'Group':<25} {'N':>5}  {cat_header}"
    print(header)
    print("-" * width)
    for _, row in tbl.iterrows():
        group = institution_label(str(row['group']))
        cell_strs = []
        for cat, _, w in PRINT_CATS:
            cell = f"{int(row[cat + '_pass'])}/{int(row['n'])} ({row[cat + '_pct']:.0f}%)"
            cell_strs.append(f"{cell:>{w}}")
        cat_values = "  ".join(cell_strs)
        if has_ug:
            print(f"{group:<25} {int(row['n']):>5} {int(row['n_fc']):>5} "
                  f"{int(row['n_uh_c']):>4} {int(row['n_uh_i']):>4} {int(row['n_gr']):>3} {int(row['n_st']):>3}  {cat_values}")
        else:
            print(f"{group:<25} {int(row['n']):>5}  {cat_values}")


# ---------------------------------------------------------------------------
# Cluster / site yield plots
# ---------------------------------------------------------------------------


def _stage_transition_date(stages, target_codes: frozenset[str]) -> pd.Timestamp:
    """Datetime of the first stage-history entry whose code is in `target_codes`."""
    if stages is None:
        return pd.NaT
    try:
        for entry in stages:
            if entry.get("code") in target_codes:
                return pd.to_datetime(entry["dateTime"], utc=True)
    except Exception:
        pass
    return pd.NaT


def _location_entries(locations) -> list[tuple[pd.Timestamp, str]]:
    """Shipment history as a time-sorted list of (arrival datetime, institution)."""
    if locations is None:
        return []
    out = []
    try:
        for loc in locations:
            if loc.get("institution"):
                out.append((pd.to_datetime(loc["dateTime"], utc=True), loc["institution"]))
    except Exception:
        return []
    return sorted(out)


def _location_at(locations, cutoff: pd.Timestamp) -> str | None:
    """Institution from the shipment history (MODULE.locations) at or before `cutoff`."""
    if pd.isna(cutoff):
        return None
    before = [inst for dt, inst in _location_entries(locations) if dt <= cutoff]
    return before[-1] if before else None


def _resolve_site(fc_site, assembly, cluster, stages, locations) -> str | None:
    """Yield site for one module; see the rules above SITE_COL."""
    service = SERVICE_SITES.get("all", set()) | SERVICE_SITES.get(cluster, set())
    entries = _location_entries(locations)
    first_fc = _stage_transition_date(stages, frozenset({"MODULE/FINAL_COLD"}))

    def located_at(t):
        """(site, arrival time) at time t (+ grace), assembly site if no shipment before t."""
        before = [(dt, inst) for dt, inst in entries if dt <= t + LOCATION_GRACE]
        return (before[-1][1], before[-1][0]) if before else (assembly, None)

    if isinstance(fc_site, str) and fc_site:
        site, since = fc_site, None
        arrivals = [dt for dt, inst in entries if inst == fc_site]
        if pd.notna(first_fc) and arrivals and arrivals[0] > first_fc + LOCATION_GRACE:
            site, since = located_at(first_fc)              # latest E_SUMMARY is a retest
        elif arrivals:
            since = arrivals[0]
    else:
        ug_dt = _stage_transition_date(stages, UG_STAGES)
        if pd.isna(ug_dt):
            return assembly
        site, since = located_at(ug_dt)

    if site in service:
        # last non-service site before the module first went to this service site
        cutoff = since if since is not None else next((dt for dt, inst in entries if inst == site), None)
        prior = [inst for dt, inst in entries if (cutoff is None or dt < cutoff) and inst not in service]
        site = prior[-1] if prior else assembly
    return site


def prepare_cluster_yield_data(
    quads: pd.DataFrame, raw_targets: dict[str, int] | None = None
) -> tuple[list[str], list[str], np.ndarray, pd.DataFrame]:
    """Return (clusters, labels, denom, quads) for the cross-cluster comparison plots.

    `quads` should be all quad modules (e.g. the `all_quads` from itkprod.grading.load_quads());
    reused here rather than re-reading the parquet file.
    Cluster order sorted by assembly target descending
    (default: 'build' targets from metadata/module_targets.json).
    """
    if raw_targets is None:
        raw_targets = load_module_targets("build")

    quads = quads.copy()
    at_fc = quads["MODULE.currentStage_code"].isin(FC_STAGES)
    is_ug = quads["MODULE.currentStage_code"].isin(UG_STAGES)
    quads["_fc"]        = at_fc & ~is_ug
    quads["_unhappy"]   = quads["MODULE.currentStage_code"] == "MODULE/UNHAPPY"
    quads["_graveyard"] = quads["MODULE.currentStage_code"] == "MODULE/GRAVEYARD"
    quads["_stuck"]     = quads[STUCK_COL]

    quads[SITE_COL] = [
        _resolve_site(fc, asm, cl, st, loc)
        for fc, asm, cl, st, loc in zip(quads[FC_SITE_COL], quads[ASSEMBLY_COL], quads[CLUSTER_COL],
                                        quads["MODULE.stages"], quads["MODULE.locations"])
    ]

    clusters = sorted(raw_targets.keys(), key=lambda k: raw_targets[k], reverse=True)
    labels   = [SHORT.get(c, c) for c in clusters]

    # Denominator: FC + Unhappy + Graveyard + Stuck (stuck counted as failed)
    denom = np.array([
        quads.loc[quads[CLUSTER_COL] == c, ["_fc", "_unhappy", "_graveyard", "_stuck"]].any(axis=1).sum()
        for c in clusters
    ], dtype=float)
    return clusters, labels, denom, quads


def prepare_site_data(
    cluster: str, quads: pd.DataFrame
) -> tuple[list[str], np.ndarray, pd.DataFrame] | None:
    """Return (sites, denom, grp) for the sites within one cluster, or None if the
    cluster has no FC+UG data (i.e. hasn't done final cold testing yet).

    `quads` must already carry the `_fc` / `_unhappy` / `_graveyard` columns added
    by `prepare_cluster_yield_data`. Sites are ordered by denom descending.
    """
    grp = quads[quads[CLUSTER_COL] == cluster]
    sites = sorted(grp[SITE_COL].dropna().unique())
    if not sites:
        return None

    denom = np.array([
        grp.loc[grp[SITE_COL] == s, ["_fc", "_unhappy", "_graveyard", "_stuck"]].any(axis=1).sum()
        for s in sites
    ], dtype=float)
    if denom.sum() == 0:
        return None

    order = np.argsort(-denom)
    sites = [sites[i] for i in order]
    denom = denom[order]
    return sites, denom, grp


def build_yield_fig(
    groups: list[str],
    labels: list[str],
    quads: pd.DataFrame,
    denom: np.ndarray,
    group_col: str = CLUSTER_COL,
    title: str = "All Clusters - Quads",
    all_label: str | None = "All clusters",
) -> plt.Figure:
    """Grouped bars of yield per GRADE_DEFS tier for each group, x labels
    'name\n(n=denominator)', plus (if all_label) a separate combined bin."""
    # Restrict the numerator to denominator-eligible rows (_fc | _unhappy | _graveyard | _stuck).
    # A module's GRADING.GRADE.* columns can stay set to a stale pass/fail from an
    # earlier FINAL_COLD pass even after currentStage_code has since moved elsewhere
    # (e.g. sent back for rework) — counting those un-restricted would let the
    # numerator exceed the denominator and produce yields over 100%.
    in_denom = quads[["_fc", "_unhappy", "_graveyard", "_stuck"]].any(axis=1)
    masks = [(quads[group_col] == g) & in_denom for g in groups]
    labels = list(labels)
    denom = np.asarray(denom, dtype=float)
    if all_label:
        in_groups = quads[group_col].isin(groups) & in_denom
        masks.append(in_groups)
        labels.append(all_label)
        denom = np.append(denom, in_groups.sum())

    n_groups = len(masks)
    n_grades = len(GRADE_DEFS)
    group_width = 0.8
    sub_width = group_width / n_grades
    offsets = np.linspace(-(group_width - sub_width) / 2,
                           (group_width - sub_width) / 2, n_grades)
    x = np.arange(n_groups)

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=(max(12, 1.4 * n_groups + 3), 8), constrained_layout=True)
    fig.suptitle(title)

    for offset, (col, label, color) in zip(offsets, GRADE_DEFS):
        yields = np.array([(quads.loc[m, col] == 1).sum() for m in masks], dtype=float)
        fracs = np.where(denom > 0, yields / np.where(denom > 0, denom, 1), np.nan)
        ax.bar(x + offset, fracs * 100, width=sub_width, color=color, label=label, lw=0)
        for i, (frac, d) in enumerate(zip(fracs, denom)):
            if d > 0 and not np.isnan(frac):
                ax.text(x[i] + offset, frac * 100 + 0.8, f"{frac*100:.0f}%",
                        ha="center", va="bottom", fontsize=11, color="#333333")

    ax.set_ylabel("Yield (%)")
    ax.set_ylim(0, 105)
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    ax.set_xticks(x)
    ax.set_xticklabels([f"{l.replace('_', ' ')}\n(n={int(d)})" for l, d in zip(labels, denom)],
                       rotation=0, fontsize=17)
    ax.grid(axis="y", linestyle="--", linewidth=0.6, alpha=0.5)
    ax.xaxis.grid(False)
    ax.set_axisbelow(True)
    if all_label:
        ax.axvline(n_groups - 1.5, color="#888888", linestyle=":", linewidth=1.5)
    ax.text(0.99, 0.97, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right",
            va="top", fontsize=11, color="gray")
    ax.legend(loc="upper left", fontsize=15, framealpha=0.9)
    fig.text(0.01, -0.06, YIELD_BAR_FOOTNOTE, ha="left", va="top", fontsize=11, color="#444444",
             linespacing=1.4)
    return fig


# For the cross-cluster yield plot only: count these clusters under another one
# (user request, Nov 2026: CERN_JAPAN modules shown as Japan for now).
YIELD_PLOT_CLUSTER_MERGE = {"PIXEL_MODULE_CERN_JAPAN": "PIXEL_MODULE_JAPAN"}


def plot_yield(clusters: list[str], labels: list[str], quads: pd.DataFrame, denom: np.ndarray) -> None:
    quads = quads.assign(**{CLUSTER_COL: quads[CLUSTER_COL].replace(YIELD_PLOT_CLUSTER_MERGE)})
    keep = [i for i, c in enumerate(clusters) if c not in YIELD_PLOT_CLUSTER_MERGE]
    clusters = [clusters[i] for i in keep]
    labels = [labels[i] for i in keep]
    denom = np.array([
        quads.loc[quads[CLUSTER_COL] == c, ["_fc", "_unhappy", "_graveyard", "_stuck"]].any(axis=1).sum()
        for c in clusters
    ], dtype=float)
    fig = build_yield_fig(clusters, labels, quads, denom)
    out = f"{PLOTS}/quad_cluster_yield.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def plot_site_yield(cluster: str, short: str, sites: list[str], grp: pd.DataFrame, denom: np.ndarray) -> None:
    labels = [institution_label(s) for s in sites]
    fig = build_yield_fig(sites, labels, grp, denom, group_col=SITE_COL,
                           title=short.replace("_", " "), all_label="All sites")
    out = f"{PLOTS}/site_yield_{short.replace(' ', '_')}.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


# ---------------------------------------------------------------------------
# Exclusive failure-category breakdown (section 8 + failure_categories plots)
# ---------------------------------------------------------------------------


def _tally_bad_flags(grp: pd.DataFrame) -> list[tuple[str, int]]:
    # Narrowing to one column before iterating avoids pandas materializing
    # every column of a wide DataFrame (iterrows() over the full frame does that).
    counter: dict[str, int] = {}
    for v in grp["MODULE.flags"].dropna():
        try:
            for flag in v:
                if "BAD" in flag:
                    counter[flag] = counter.get(flag, 0) + 1
        except TypeError:
            pass
    return sorted(counter.items(), key=lambda kv: kv[1], reverse=True)


def _count_categories(grp: pd.DataFrame) -> dict[str, int]:
    """Return {category: count} for all failing modules in grp, exclusive — each
    failing module counted once, in its single highest-priority real category.

    Failing modules are those that fail the inclusive yellow grade (RELAXED_GRADE_COL).
    Failure details come from YELLOW_BLOB_COL — the closest-miss yellow profile blob
    per module, which captures the minimum set of failures blocking a yellow grade.
    """
    failed = grp.loc[
        grp[RELAXED_GRADE_COL] == 0,
        YELLOW_BLOB_COL,
    ]
    cats: dict[str, int] = {}
    for cat in failed.apply(classify_module):
        if cat is None:
            continue  # no categorizable failure — exclude from plot
        cats[cat] = cats.get(cat, 0) + 1
    return cats


_EMPTY_STAGE_COUNTS: dict[str, int] = {
    "fc": 0, "unhappy_complete": 0, "unhappy_incomplete": 0, "graveyard": 0, "stuck": 0,
}


def _count_categories_by_stage(grp: pd.DataFrame, classify) -> dict[str, dict[str, int]]:
    """Return {category: {"fc": n, "unhappy_complete": n, "unhappy_incomplete": n,
    "graveyard": n}} for failing modules in grp.

    `classify(failure_json)` must return a list of categories for one module —
    pass `lambda j: [classify_module(j)]` for exclusive counting, or
    `classify_module_all` for inclusive counting (a module can land in more than
    one category).

    Failing modules are those that fail the inclusive yellow grade (RELAXED_GRADE_COL).
    Failure details come from YELLOW_BLOB_COL — the closest-miss yellow profile blob.
    """
    failed = grp[grp[RELAXED_GRADE_COL] == 0]
    stage  = failed["MODULE.currentStage_code"]
    is_fc  = stage.isin(FC_STAGES) & ~stage.isin(UG_STAGES)
    is_uhc = failed["_is_uh_complete"]
    is_uhi = failed["_is_uh_incomplete"]
    is_gr  = stage == "MODULE/GRAVEYARD"

    counts: dict[str, dict[str, int]] = {}
    for failure_json, fc, uhc, uhi, gr in zip(
        failed[YELLOW_BLOB_COL], is_fc, is_uhc, is_uhi, is_gr
    ):
        stage_key = ("fc" if fc else
                     "unhappy_complete" if uhc else
                     "unhappy_incomplete" if uhi else
                     "graveyard" if gr else None)
        if stage_key is None:
            continue
        for cat in classify(failure_json):
            if cat is None:
                continue  # no categorizable failure — exclude from plot
            counts.setdefault(cat, dict(_EMPTY_STAGE_COUNTS))
            counts[cat][stage_key] += 1
    return counts


def _stage_summary_counts(grp: pd.DataFrame) -> dict[str, dict[str, int]]:
    """Return Graveyard / Unhappy Complete / Unhappy Incomplete total counts for
    yellow-failing modules in grp.  Added as the first three rows in failure-category
    charts so the reader can immediately see the pipeline-status breakdown.
    """
    failing = grp[grp[RELAXED_GRADE_COL] == 0]
    stage   = failing["MODULE.currentStage_code"]
    n_gr  = int((stage == "MODULE/GRAVEYARD").sum())
    n_uhc = int(failing["_is_uh_complete"].sum())
    n_uhi = int(failing["_is_uh_incomplete"].sum())
    n_st  = int(failing[STUCK_COL].sum())
    return {
        "Graveyard":          {**_EMPTY_STAGE_COUNTS, "graveyard": n_gr},
        "Unhappy Complete":   {**_EMPTY_STAGE_COUNTS, "unhappy_complete": n_uhc},
        "Unhappy Incomplete": {**_EMPTY_STAGE_COUNTS, "unhappy_incomplete": n_uhi},
        "Stuck":              {**_EMPTY_STAGE_COUNTS, "stuck": n_st},
    }


def _build_failure_category_fig(
    counts: dict[str, dict[str, int]], n: int, title: str,
    labels: list[str] | None = None,
    n_summary_rows: int = 0,
) -> plt.Figure:
    """Horizontal bar chart of failure categories, each bar stacked by Final Cold
    (not UG) / Unhappy / Graveyard.

    `labels` controls which categories appear and in what order.  Defaults to
    ALL_CATEGORY_LABELS (test-priority order for exclusive/inclusive plots).
    Pass a custom list for other breakdowns (e.g. elec/non-elec type).

    `n_summary_rows`: if > 0, draw a horizontal separator line after the first
    n_summary_rows bars to visually divide summary rows (Graveyard, Unhappy)
    from detail rows (failure categories).

    Each bar is annotated with its total count and % of the full denominator.
    """
    if labels is None:
        labels = ALL_CATEGORY_LABELS
    fc  = np.array([counts.get(lbl, {}).get("fc", 0)                 for lbl in labels], dtype=float)
    uhc = np.array([counts.get(lbl, {}).get("unhappy_complete", 0)   for lbl in labels], dtype=float)
    uhi = np.array([counts.get(lbl, {}).get("unhappy_incomplete", 0) for lbl in labels], dtype=float)
    gr  = np.array([counts.get(lbl, {}).get("graveyard", 0)          for lbl in labels], dtype=float)
    st  = np.array([counts.get(lbl, {}).get("stuck", 0)              for lbl in labels], dtype=float)
    totals = fc + uhc + uhi + gr + st

    sns.set_theme(style="whitegrid", context="talk")
    fig_h  = max(3, 0.5 * len(labels) + 1.5)
    fig, ax = plt.subplots(figsize=(9, fig_h), constrained_layout=True)

    fig.suptitle(title)

    bars_fc = ax.barh(labels, fc,  color=FC_UG_COLORS["fc"],                 alpha=0.85, height=0.6, label="Final Cold")
    ax.barh(labels, uhc, left=fc,             color=FC_UG_COLORS["unhappy_complete"],   alpha=0.85, height=0.6, label="Unhappy Complete")
    ax.barh(labels, uhi, left=fc + uhc,       color=FC_UG_COLORS["unhappy_incomplete"], alpha=0.85, height=0.6, label="Unhappy Incomplete")
    ax.barh(labels, gr,  left=fc + uhc + uhi, color=FC_UG_COLORS["graveyard"],          alpha=0.85, height=0.6, label="Graveyard")
    ax.barh(labels, st,  left=fc + uhc + uhi + gr, color=FC_UG_COLORS["stuck"],         alpha=0.85, height=0.6, label="Stuck")

    max_total = float(totals.max()) if len(totals) else 0.0
    pad = max_total * 0.02 if max_total else 0.1
    for bar, total in zip(bars_fc, totals):
        pct = 100 * total / n
        ax.text(
            total + pad, bar.get_y() + bar.get_height() / 2,
            f"{int(total)}  ({pct:.1f}%)",
            va="center", ha="left", fontsize=10,
        )

    # Separator line between summary rows and detail failure-category rows
    if n_summary_rows > 0 and len(labels) > n_summary_rows:
        # y=0 is the first bar; bars are rendered bottom-to-top after invert_yaxis,
        # but matplotlib y-coords before inversion: index 0 = top.
        # After invert_yaxis the separator sits between index n_summary_rows-1
        # and n_summary_rows (0-indexed from top), i.e. at data-y = n_summary_rows - 0.5.
        sep_y = n_summary_rows - 0.5
        ax.axhline(sep_y, color="black", linewidth=1.2, linestyle="--", alpha=0.5, zorder=4)

    ax.set_xlabel("Number of modules")
    ax.xaxis.set_major_locator(mticker.MaxNLocator(integer=True))
    ax.set_xlim(right=max_total * 1.4 if max_total else 1)
    ax.invert_yaxis()
    ax.grid(axis="x", linestyle="--", linewidth=0.6, alpha=0.5)
    ax.yaxis.grid(False)
    ax.set_axisbelow(True)
    ax.legend(loc="upper right", framealpha=0.85)
    return fig


_SUMMARY_LABELS = ["Graveyard", "Unhappy Complete", "Unhappy Incomplete", "Stuck"]


def _make_failure_counts(grp: pd.DataFrame, classify) -> tuple[dict, list[str]]:
    """Return (counts, labels) merging stage-summary rows + per-category rows."""
    counts = {**_stage_summary_counts(grp), **_count_categories_by_stage(grp, classify)}
    labels = _SUMMARY_LABELS + ALL_CATEGORY_LABELS
    return counts, labels


def plot_failure_categories_exclusive(grp: pd.DataFrame, title: str = "") -> plt.Figure:
    """Exclusive failure-category breakdown: each failing module counted once
    in its single highest-priority real category."""
    n      = len(grp)
    counts, labels = _make_failure_counts(grp, lambda j: [classify_module(j)])
    heading = (title or "Failure category breakdown (exclusive)") + f"\nfailing: {RELAXED_TIER_LABEL}"
    return _build_failure_category_fig(counts, n, heading, labels=labels,
                                       n_summary_rows=len(_SUMMARY_LABELS))


def plot_failure_categories_inclusive(grp: pd.DataFrame, title: str = "") -> plt.Figure:
    """Inclusive failure-category breakdown: a module failing multiple test
    types is counted in every matching category."""
    n      = len(grp)
    counts, labels = _make_failure_counts(grp, classify_module_all)
    heading = (title or "Failure category breakdown (inclusive)") + f"\nfailing: {RELAXED_TIER_LABEL}"
    return _build_failure_category_fig(counts, n, heading, labels=labels,
                                       n_summary_rows=len(_SUMMARY_LABELS))


# ---------------------------------------------------------------------------
# Electrical vs non-electrical failure-type breakdown (Steps 1-3)
# ---------------------------------------------------------------------------

def _count_failure_types_by_stage(grp: pd.DataFrame) -> dict[str, dict[str, int]]:
    """Return {human_label: {"fc": n, "unhappy_complete": n, "unhappy_incomplete": n,
    "graveyard": n}} for every module in `grp` that fails the yellow grade, classified
    by whether their failure reason is electrical, non-electrical, both, or missing-data.

    Uses YELLOW_BLOB_COL — the closest-miss yellow profile blob per module.
    """
    failing = grp[grp[RELAXED_GRADE_COL] == 0]
    stage   = failing["MODULE.currentStage_code"]
    is_fc   = stage.isin(FC_STAGES) & ~stage.isin(UG_STAGES)
    is_uhc  = failing["_is_uh_complete"]
    is_uhi  = failing["_is_uh_incomplete"]
    is_gr   = stage == "MODULE/GRAVEYARD"

    counts: dict[str, dict[str, int]] = {}
    for failure_json, fc, uhc, uhi, gr in zip(
        failing[YELLOW_BLOB_COL], is_fc, is_uhc, is_uhi, is_gr
    ):
        stage_key = ("fc" if fc else
                     "unhappy_complete" if uhc else
                     "unhappy_incomplete" if uhi else
                     "graveyard" if gr else None)
        if stage_key is None:
            continue
        type_key = classify_failure_type(failure_json)
        if type_key == "none":
            continue  # shouldn't happen for yellow==0, but guard anyway
        label = FAILURE_TYPE_LABELS[type_key]
        counts.setdefault(label, dict(_EMPTY_STAGE_COUNTS))
        counts[label][stage_key] += 1
    return counts


def _elec_nonelec_summary_line(grp: pd.DataFrame) -> str:
    """One-line elec/non-elec failure-type summary for all yellow-failing modules in grp."""
    n_total = len(grp)
    failing = grp[grp[RELAXED_GRADE_COL] == 0]
    if failing.empty:
        return "  Failure type: none"
    raw: dict[str, int] = {k: 0 for k in FAILURE_TYPE_CATEGORIES}
    for failure_json in failing[YELLOW_BLOB_COL]:
        t = classify_failure_type(failure_json)
        if t in raw:
            raw[t] += 1
    parts = [
        f"{FAILURE_TYPE_LABELS[k]}: {raw[k]} ({100 * raw[k] / n_total:.1f}%)"
        for k in FAILURE_TYPE_CATEGORIES
        if raw[k]
    ]
    return "  Failure type: " + "  |  ".join(parts)


def plot_failure_type_breakdown(grp: pd.DataFrame, title: str = "") -> plt.Figure:
    """Electrical vs non-electrical failure-type breakdown, stacked by Final Cold
    (not UG) / Unhappy / Graveyard.

    Four bars: Electrical only / Non-electrical only / Elec & non-elec /
    Missing data only.  Denominator is the full len(grp) (same as the
    exclusive/inclusive category plots) so percentages are directly comparable.
    """
    n      = len(grp)
    counts = {**_stage_summary_counts(grp), **_count_failure_types_by_stage(grp)}
    heading = (title or "Failure type breakdown (electrical vs non-electrical)") + f"\nfailing: {RELAXED_TIER_LABEL}"
    labels = _SUMMARY_LABELS + [FAILURE_TYPE_LABELS[k] for k in FAILURE_TYPE_CATEGORIES]
    return _build_failure_category_fig(counts, n, heading, labels=labels,
                                       n_summary_rows=len(_SUMMARY_LABELS))


def _top_failure_reasons(
    grp: pd.DataFrame, top_n: int = 15
) -> list[tuple[str, int, float]]:
    """Return the top-N inclusive failure reasons for yellow-failing modules in grp.

    Inclusive: each module can contribute to multiple reasons.
    Missing-data failures are included for FC modules but suppressed for
    Unhappy/Graveyard modules (where incomplete data is expected).

    Returns a list of (label, n_modules, pct_of_total_grp) tuples, ranked by count.
    """
    n_total = len(grp)
    failing = grp[grp[RELAXED_GRADE_COL] == 0]
    hits: dict[str, set] = {}

    for _, row in failing.iterrows():
        sn        = row.get("MODULE.serialNumber", "")
        is_ug     = row.get("MODULE.currentStage_code") in UG_STAGES
        fail_json = row.get(YELLOW_BLOB_COL)
        if row.get(STUCK_COL, False):
            hits.setdefault("Stuck in flow", set()).add(sn)
            continue
        if not fail_json:
            hits.setdefault("Incomplete testing", set()).add(sn)
            continue
        try:
            failures = json.loads(fail_json)
        except (TypeError, json.JSONDecodeError):
            continue
        for key, details in failures.items():
            if is_ug and details.get("reason") == "data_unavailable":
                continue
            hits.setdefault(format_failure_label(key, details), set()).add(sn)

    ranked = sorted(hits.items(), key=lambda kv: len(kv[1]), reverse=True)
    return [(lbl, len(sns), 100 * len(sns) / n_total) for lbl, sns in ranked[:top_n]]


def _print_top_failure_reasons(
    grp: pd.DataFrame, title: str, top_n: int = 15
) -> None:
    """Print a ranked table of top failure reasons for yellow-failing modules."""
    n_total  = len(grp)
    n_fail   = int((grp[RELAXED_GRADE_COL] == 0).sum())
    reasons  = _top_failure_reasons(grp, top_n=top_n)

    print(f"\n  {title}  (total={n_total}, failing={n_fail})")
    print(f"  {'Rank':<5} {'Modules affected':>17}   Failure reason")
    print(f"  {'-'*4} {'-'*17}   {'-'*50}")
    for rank, (label, n, pct) in enumerate(reasons, 1):
        print(f"  {rank:<5} {n:>8} ({pct:>5.1f}%)   {label}")


def _subgroup_lines(label: str, grp: pd.DataFrame) -> list[str]:
    n = len(grp)
    if n == 0:
        return []
    n_pass = int((grp[RELAXED_GRADE_COL] == 1).sum())
    n_fail = n - n_pass
    lines = [f"  {label}: {n} total  pass={n_pass}  fail={n_fail}  yield={100*n_pass/n:.1f}%"]
    if n_fail == 0:
        return lines

    cats = _count_categories(grp)
    lines.append(f"    {'Category':<25} {'Count':>5}  {'% of total':>10}  {'% of failing':>12}")
    lines.append(f"    {'-'*24} {'-'*5}  {'-'*10}  {'-'*12}")
    for lbl in ALL_CATEGORY_LABELS:
        cnt = cats.get(lbl, 0)
        if cnt == 0:
            continue
        lines.append(f"    {lbl:<25} {cnt:>5}  {100*cnt/n:>9.1f}%  {100*cnt/n_fail:>11.1f}%")
    return lines


def cluster_report_lines(cluster: str, grp: pd.DataFrame) -> list[str]:
    """Text report for one cluster: yield + category/BAD-flag breakdown by FC/Unhappy/Graveyard.

    `grp` must be non-empty.
    """
    n = len(grp)
    n_pass = int((grp[RELAXED_GRADE_COL] == 1).sum())

    grp_fc      = grp[grp["MODULE.currentStage_code"].isin(FC_STAGES)]
    grp_uh_c    = grp[grp["_is_uh_complete"]]
    grp_uh_i    = grp[grp["_is_uh_incomplete"]]
    grp_grave   = grp[grp["MODULE.currentStage_code"] == "MODULE/GRAVEYARD"]

    short = SHORT.get(cluster, cluster)
    lines = [f"{short}  —  Total: {n}  Pass ({RELAXED_TIER_LABEL}): {n_pass}  Yield: {100*n_pass/n:.1f}%"]
    lines.append(_elec_nonelec_summary_line(grp))
    lines += _subgroup_lines("FC (not UG)",          grp_fc)
    lines += _subgroup_lines("Unhappy (complete FC)", grp_uh_c)
    lines += _subgroup_lines("Unhappy (incomplete)",  grp_uh_i)
    lines += _subgroup_lines("Graveyard",             grp_grave)

    n_grave = len(grp_grave)
    if n_grave:
        grave_flags = _tally_bad_flags(grp_grave)
        if grave_flags:
            lines.append(f"  BAD flags (Graveyard, {n_grave} modules):")
            lines += [f"    {cnt:>5} ({100*cnt/n_grave:>4.1f}%)  {flag}" for flag, cnt in grave_flags]
        else:
            lines.append(f"  BAD flags (Graveyard, {n_grave} modules): none")

    all_flags = _tally_bad_flags(grp)
    if all_flags:
        lines.append(f"  BAD flags (all {n} modules):")
        lines += [f"    {cnt:>5} ({100*cnt/n:>4.1f}%)  {flag}" for flag, cnt in all_flags]

    return lines


def _save_failure_categories_figs(slug: str, display_name: str, grp: pd.DataFrame) -> None:
    """Save the exclusive, inclusive, and elec/non-elec failure plots for one group."""
    for kind, plot_fn in (
        ("exclusive", plot_failure_categories_exclusive),
        ("inclusive", plot_failure_categories_inclusive),
    ):
        fig = plot_fn(grp, title=f"{display_name} — failure categories ({kind})")
        out = f"{PLOTS}/failure_categories_{kind}_{slug}.png"
        add_source_note(fig)
        fig.savefig(out, dpi=150, bbox_inches="tight")
        plt.close(fig)
        print(f"Saved: {out}")

    fig = plot_failure_type_breakdown(grp, title=f"{display_name} — failure type (elec vs non-elec)")
    out = f"{PLOTS}/failure_type_{slug}.png"
    add_source_note(fig)
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def main() -> None:
    denom, all_quads = load_quads()
    if not add_v100_loadable(denom, all_quads):
        GRADE_DEFS[:] = [g for g in GRADE_DEFS if g[0] != V100_COL]
    # Compute stage flags and closest-miss yellow blob on denom in place so that
    # ddf (a copy) inherits both columns automatically.
    denom["_is_ug"] = denom["MODULE.currentStage_code"].isin(UG_STAGES)
    fc_dates = pd.to_datetime(denom[FC_DATE_COL], utc=True, errors="coerce")
    denom["_is_uh_complete"]   = (denom["MODULE.currentStage_code"] == "MODULE/UNHAPPY") & fc_dates.notna()
    denom["_is_uh_incomplete"] = (denom["MODULE.currentStage_code"] == "MODULE/UNHAPPY") & fc_dates.isna()
    denom["_is_gr"]            = denom["MODULE.currentStage_code"] == "MODULE/GRAVEYARD"
    add_yellow_failure_blob(denom)   # compute per-module closest-miss yellow blob
    ddf = denom.copy()

    n_fc  = int((~ddf["_is_ug"] & ~ddf[STUCK_COL]).sum())
    n_uhc = int(ddf["_is_uh_complete"].sum())
    n_uhi = int(ddf["_is_uh_incomplete"].sum())
    n_gr  = int(ddf["_is_gr"].sum())
    print(f"Quad module denominator: {len(ddf)} modules")
    print(f"  FC stages:              {n_fc}")
    print(f"  Unhappy (complete FC):  {n_uhc}")
    print(f"  Unhappy (incomplete):   {n_uhi}")
    print(f"  Graveyard:              {n_gr}")
    print(f"  Stuck (counted failed): {int(ddf[STUCK_COL].sum())}")
    print(f"Module types: {ddf['GRADING.MODULE.module_type'].value_counts().to_dict()}")

    # 1. Overall
    print(f"\n{'='*70}\n  1. Overall yield\n{'='*70}")
    for cat, col in TIER_COLS.items():
        print(f"  {cat:<30} {yield_stats(ddf[col])}")

    # 2. By vendor
    ddf["_vendor"] = ddf["BARE_MODULE_0.batch_number"].apply(vendor)
    print_yield_table(yield_table(ddf, "_vendor", min_count=1), "2. Yield by hybridisation vendor")

    # 3. By cluster
    print_yield_table(yield_table(ddf, "MODULE.cluster_code"), "3. Yield by cluster (min 5)")

    # 4. By current location
    print_yield_table(
        yield_table(ddf, "MODULE.currentLocation_code"), "4. Yield by current location (min 5)"
    )

    # 5. By month
    ddf["_month"] = (
        pd.to_datetime(ddf["MODULE.cts"], utc=True, errors="coerce")
        .dt.to_period("M")
        .astype(str)
    )
    tbl = yield_table(ddf, "_month", min_count=1).sort_values("group").reset_index(drop=True)
    print_yield_table(tbl, "5. Yield by month of module creation")

    # 6. By bare module batch
    ddf["_batch"] = ddf["BARE_MODULE_0.batch_number"].apply(short_batch_label)

    def _batch_sort_key(label: str) -> tuple:
        v_order = {"HPK": 0, "Advafab": 1, "IZM": 2}
        v = label.split()[0]
        num = re.search(r"#(\d+)", label)
        return (v_order.get(v, 99), int(num.group(1)) if num else 0)

    tbl = yield_table(ddf, "_batch", min_count=1)
    tbl["_sort"] = tbl["group"].apply(_batch_sort_key)
    tbl = tbl.sort_values("_sort").drop(columns="_sort").reset_index(drop=True)
    print_yield_table(tbl, "6. Yield by bare module batch")

    # 7. By IREF_TRIM version
    iref_col = "FE_CHIP_0.TARGET_IREF_TRIM_VERSION"
    if iref_col in ddf.columns:
        has_iref = ddf[iref_col].astype(str).isin(["1"])
        ddf["_iref"] = has_iref.map(
            {True: "IREF_TRIM v1 applied", False: "No IREF_TRIM version"}
        )
        print_yield_table(
            yield_table(ddf, "_iref", min_count=1),
            "7. Yield by IREF_TRIM version",
        )

    # 8. Per-cluster failure category / BAD-flag breakdown, text + plot
    print(f"\n{'='*70}\n  8. Per-cluster failure category breakdown\n{'='*70}")
    for cluster in sorted(denom["MODULE.cluster_code"].dropna().unique()):
        grp = denom[denom["MODULE.cluster_code"] == cluster]
        print(f"\n{'='*60}")
        for line in cluster_report_lines(cluster, grp):
            print(line)

        short = SHORT.get(cluster, cluster.replace("PIXEL_MODULE_", ""))
        _save_failure_categories_figs(short, short.replace("_", " "), grp)

    _save_failure_categories_figs("all_clusters", "All clusters", denom)

    # 9. Yield by module category (OB / OE / IS thick / IS thin)
    print(f"\n{'='*70}\n  9. Yield by module category\n{'='*70}")
    ddf_cat = add_module_category(ddf)
    cat_tbl = yield_table(ddf_cat, MODULE_CATEGORY_COL, min_count=1)
    order_map = {cat: i for i, cat in enumerate(MODULE_CATEGORY_ORDER)}
    cat_tbl["_sort"] = cat_tbl["group"].map(order_map).fillna(99)
    cat_tbl = cat_tbl.sort_values("_sort").drop(columns="_sort").reset_index(drop=True)
    print_yield_table(cat_tbl, "Yield by module category (OB + OB-CF combined)")

    # Cluster / site yield plots
    clusters, labels, cluster_denom, quads = prepare_cluster_yield_data(all_quads)
    plot_yield(clusters, labels, quads, cluster_denom)

    for cluster in clusters:
        site_data = prepare_site_data(cluster, quads)
        if site_data is None:
            continue
        sites, site_denom, grp = site_data
        short = SHORT.get(cluster, cluster.replace("PIXEL_MODULE_", ""))
        plot_site_yield(cluster, short, sites, grp, site_denom)

    # 10. Per-category failure analysis (elec/non-elec + detailed breakdown)
    print(f"\n{'='*70}\n  10. Failure analysis by module category\n{'='*70}")
    for cat in MODULE_CATEGORY_ORDER:
        grp_cat = ddf_cat[ddf_cat[MODULE_CATEGORY_COL] == cat]
        if len(grp_cat) == 0:
            continue
        print(f"\n{'='*60}")
        for line in cluster_report_lines(cat, grp_cat):
            print(line)
        slug = cat.replace(" ", "_")
        _save_failure_categories_figs(f"category_{slug}", cat, grp_cat)

    # Module category yield plot
    quads_cat = add_module_category(quads)  # quads already has _fc/_unhappy/_graveyard
    cats_present = [c for c in MODULE_CATEGORY_ORDER
                    if c in quads_cat[MODULE_CATEGORY_COL].values]
    cat_denom = np.array([
        quads_cat.loc[quads_cat[MODULE_CATEGORY_COL] == c,
                      ["_fc", "_unhappy", "_graveyard", "_stuck"]].any(axis=1).sum()
        for c in cats_present
    ], dtype=float)
    fig = build_yield_fig(
        cats_present, cats_present, quads_cat, cat_denom,
        group_col=MODULE_CATEGORY_COL,
        title="Quad Module Yield by Category (OB + OB-CF combined)",
    )
    out = f"{PLOTS}/quad_yield_by_category.png"
    add_source_note(fig)
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


    # 11. Detailed top failure reasons per category (OB, OE, IS thick)
    detail_cats = ["OB", "OE", "IS thick"]
    print(f"\n{'='*70}\n  11. Top failure reasons by module category\n{'='*70}")
    for cat in detail_cats:
        grp_cat = ddf_cat[ddf_cat[MODULE_CATEGORY_COL] == cat]
        if len(grp_cat) == 0:
            print(f"\n  [{cat}] — no data")
            continue
        _print_top_failure_reasons(grp_cat, title=cat)


if __name__ == "__main__":
    main()
