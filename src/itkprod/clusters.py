"""Institution → cluster mapping, triplet clusters, CERN-Japan reclassification, targets."""

from functools import lru_cache

from itkprod.io import load_json
from itkprod.paths import METADATA


@lru_cache(maxsize=None)
def institution_lookup():
    cluster_map = load_json(METADATA / "cluster_maps_MODULE.json")
    return {inst: cluster
            for cluster, insts in cluster_map.items() if insts
            for inst in insts}


def map_institution_to_group(institution):
    return institution_lookup().get(institution)


@lru_cache(maxsize=None)
def triplet_institution_lookup():
    """Institution → triplet cluster map (for BM location-based assignment)."""
    cluster_map = load_json(METADATA / "cluster_maps_TRIPLET.json")
    return {inst: cluster
            for cluster, insts in cluster_map.items() if insts
            for inst in insts}


def map_institution_to_triplet(institution):
    return triplet_institution_lookup().get(institution)


# Triplet module type_code → cluster code (flavor is authoritative for assembled modules).
TRIPLET_TYPE_TO_CLUSTER = {
    'TRIPLET_L0_RING0_MODULE':   'TRIPLET_RING0',
    'TRIPLET_L0_RING0.5_MODULE': 'TRIPLET_RING0P5',
    'TRIPLET_L0_STAVE_MODULE':   'TRIPLET_STAVE',
}

# Triplet PCB type_code → cluster code.
TRIPLET_FLEX_TYPE_TO_CLUSTER = {
    'TRIPLET_L0_R0_PCB':    'TRIPLET_RING0',
    'TRIPLET_L0_R0.5_PCB':  'TRIPLET_RING0P5',
    'TRIPLET_L0_STAVE_PCB': 'TRIPLET_STAVE',
}


def assign_clusters_from_locations(locations_series, target_stages, fallback_series,
                                   lookup=None):
    if lookup is None:
        lookup = institution_lookup()
    result = []
    for locs, fallback in zip(locations_series, fallback_series):
        cluster = None
        for target_stage in target_stages:
            if cluster:
                break
            for loc in locs:
                if loc.get('stage') == target_stage:
                    cluster = lookup.get(loc['institution'])
                    if cluster:
                        break
        result.append(cluster if cluster else lookup.get(fallback))
    return result


# ── CERN-Japan virtual cluster (metadata/cern_japan_config.json) ─────────────
# Japan-assembled modules shipped to CERN mid-pipeline (before completing QC) are
# their own production/QC flow. Modules shipped to CERN only after reaching a
# completion stage stay classified as Japan (a final delivery, not a QC handoff).

def _cern_japan_config():
    cfg = load_json(METADATA / "cern_japan_config.json")
    cern_insts = frozenset(load_json(METADATA / "cluster_maps_MODULE.json")[cfg["cern_cluster"]])
    completion = frozenset(cfg.get("completion_stages", ["MODULE/COMPLETE", "MODULE/FINAL_COLD"]))
    return cfg, cern_insts, completion


def cern_japan_module_mask(module_df):
    """Boolean Series: Japan modules (by MODULE.cluster_code) shipped to CERN before completion."""
    cfg, cern_insts, completion = _cern_japan_config()

    def _shipped_to_cern_before_completion(locations):
        if locations is None or isinstance(locations, float):
            return False
        cern_entries = [loc for loc in locations if loc.get('institution', '') in cern_insts]
        return any(loc.get('stage', '') not in completion for loc in cern_entries)

    is_source = module_df['MODULE.cluster_code'] == cfg["source_cluster"]
    mask = is_source.copy()
    mask[is_source] = module_df.loc[is_source, 'MODULE.locations'].apply(_shipped_to_cern_before_completion)
    return mask.astype(bool)


def apply_cern_japan_cluster(module_df, bm_df):
    """Reclassify CERN-Japan modules, and the bare modules inside them, into the
    PIXEL_MODULE_CERN_JAPAN cluster. Returns (module_df, bm_df)."""
    cfg, _, _ = _cern_japan_config()
    target, source = cfg["cluster_code"], cfg["source_cluster"]

    module_df = module_df.copy()
    mod_mask = cern_japan_module_mask(module_df)
    module_df.loc[mod_mask, 'MODULE.cluster_code'] = target

    reclassified_bm_sns = set()
    for col in ['BARE_MODULE_0.serialNumber', 'BARE_MODULE_1.serialNumber', 'BARE_MODULE_2.serialNumber']:
        reclassified_bm_sns.update(module_df.loc[mod_mask, col].dropna())
    bm_df = bm_df.copy()
    bm_mask = (
        (bm_df['BARE_MODULE.cluster_code'] == source) &
        (bm_df['BARE_MODULE.serialNumber'].isin(reclassified_bm_sns))
    )
    bm_df.loc[bm_mask, 'BARE_MODULE.cluster_code'] = target
    return module_df, bm_df


# ── Per-cluster module targets (metadata/module_targets.json) ────────────────

def load_module_targets(level="build", prefix="PIXEL_MODULE_"):
    """{cluster_code: n} for level in {'install', 'deliver', 'build'} (build = deliver with yield).
    Quad clusters by default; prefix='TRIPLET_' for the triplet clusters."""
    return {k: v[level] for k, v in load_json(METADATA / "module_targets.json").items()
            if k.startswith(prefix)}


def target_lines(key, part=None):
    """[(build, 'to build'), (deliver, 'to deliver'), (install, 'to install')] for a cluster code,
    a total ('quads', 'thick', 'thin', 'triplets'), or a cluster's part (e.g. USA 'thin');
    None if not in metadata/module_targets.json."""
    data = load_json(METADATA / "module_targets.json")
    t = data.get("_totals", {}).get(key) or data.get(key)
    if t is not None and part is not None:
        t = t.get("parts", {}).get(part)
    if not t:
        return None
    return [(t["build"], "to build"), (t["deliver"], "to deliver"), (t["install"], "to install")]
