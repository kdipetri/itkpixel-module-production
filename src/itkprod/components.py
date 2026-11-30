"""Load and filter the component parquets (modules, bare modules, flexes) for production monitoring."""

from itkprod.clusters import (
    TRIPLET_FLEX_TYPE_TO_CLUSTER,
    apply_cern_japan_cluster,  # noqa: F401  (re-exported for convenience)
    assign_clusters_from_locations,
    map_institution_to_group,
    triplet_institution_lookup,
)
from itkprod.io import load_json, parquet_to_df
from itkprod.paths import DATA, METADATA

MODULE_COLS = [
    'MODULE.serialNumber', 'MODULE.IS_PREPRODUCTION_MODULE',
    'PCB_0.PCB_BOM_VERSION', 'PCB_0.PCB_DESIGN_VERSION', 'MODULE.institution_code', 'MODULE.type_code',
    'MODULE.stages', 'MODULE.cts', 'MODULE.locations', 'MODULE.currentStage_code',
    'MODULE.flags',
    'BARE_MODULE_0.serialNumber', 'BARE_MODULE_1.serialNumber', 'BARE_MODULE_2.serialNumber',
]
BM_COLS = [
    'BARE_MODULE.serialNumber', 'BARE_MODULE.type_code',
    'BARE_MODULE.hasParent_MODULE',
    'BARE_MODULE.locations', 'BARE_MODULE.currentLocation_code',
    'BARE_MODULE.stages', 'BARE_MODULE.batch_number', 'BARE_MODULE.cts',
    'SENSOR_TILE_0.type_code',
]
FLEX_COLS = [
    'PCB.serialNumber', 'PCB.type_code',
    'PCB.PCB_BOM_VERSION', 'PCB.PCB_DESIGN_VERSION',
    'PCB.locations', 'PCB.currentLocation_code',
    'PCB.stages', 'PCB.hasParent_MODULE',
]


def load_data():
    module_df, data_date = parquet_to_df(DATA / "df_pixel_modules.parquet", columns=MODULE_COLS)
    bm_df, _             = parquet_to_df(DATA / "df_pixel_baremodules.parquet", columns=BM_COLS)
    flex_df, _           = parquet_to_df(DATA / "df_pixel_flex.parquet", columns=FLEX_COLS)
    # Keep raw copies for downstream triplet filtering (filter_components drops non-quad types)
    return module_df, bm_df, flex_df, data_date


def filter_components(module_df, bm_df, flex_df):
    preprod_mods   = module_df[module_df['MODULE.IS_PREPRODUCTION_MODULE'] == True]
    preprod_bm_sns = set()
    for col in ['BARE_MODULE_0.serialNumber', 'BARE_MODULE_1.serialNumber', 'BARE_MODULE_2.serialNumber']:
        preprod_bm_sns.update(preprod_mods[col].dropna())
    preprod_module_sns = set(preprod_mods['MODULE.serialNumber'])

    sn_mask      = module_df['MODULE.serialNumber'].str.contains('20UP[IG]M[0125S][345]', na=False)
    preprod_mask = module_df['MODULE.IS_PREPRODUCTION_MODULE'].ne(True)
    # Production PCB design: OS (Outer System) quads are on design version 4,
    # IS (L1) quads and triplets are on design version 5. Earlier design versions
    # (1-3) are pre-production/prototype PCB revisions.
    design_mask  = module_df['PCB_0.PCB_DESIGN_VERSION'].isin(['4', '5'])
    module_df = module_df[sn_mask & preprod_mask & design_mask].copy()
    module_df['MODULE.cluster_code'] = module_df['MODULE.institution_code'].apply(map_institution_to_group)

    excluded_batches = {
        e['batch_number']
        for e in load_json(METADATA / "excluded_bm_batches.json")
    }
    excluded_batch_bm_sns = set(
        bm_df.loc[bm_df['BARE_MODULE.batch_number'].isin(excluded_batches), 'BARE_MODULE.serialNumber']
    )
    bm_df = bm_df[
        bm_df['BARE_MODULE.serialNumber'].str.contains('20UPGB[124]3', na=False) &
        (bm_df['BARE_MODULE.type_code'] == 'QUAD_BARE_MODULE') &
        ~bm_df['BARE_MODULE.batch_number'].isin(excluded_batches)
    ].copy()

    # Exclude modules that contain BMs from excluded batches; track their SNs to drop flexes too
    has_excluded_bm = (
        module_df['BARE_MODULE_0.serialNumber'].isin(excluded_batch_bm_sns) |
        module_df['BARE_MODULE_1.serialNumber'].isin(excluded_batch_bm_sns) |
        module_df['BARE_MODULE_2.serialNumber'].isin(excluded_batch_bm_sns)
    )
    excluded_module_sns = set(module_df.loc[has_excluded_bm, 'MODULE.serialNumber'])
    module_df = module_df[~has_excluded_bm].copy()
    bm_df['BARE_MODULE.cluster_code'] = assign_clusters_from_locations(
        bm_df['BARE_MODULE.locations'],
        ('BAREMODULERECEPTION', 'MODULE/INIT', 'MODULE/ASSEMBLY'),
        bm_df['BARE_MODULE.currentLocation_code'],
    )
    # A bare module that is already in a module belongs to that module's cluster. The
    # location rule above falls back to the current location, which for shipped modules is
    # e.g. the loading site (RAL), only listed in catch-all entries of cluster_maps_MODULE.json.
    parent_cluster = {}
    for col in ['BARE_MODULE_0.serialNumber', 'BARE_MODULE_1.serialNumber', 'BARE_MODULE_2.serialNumber']:
        parent_cluster.update(zip(module_df[col], module_df['MODULE.cluster_code']))
    from_parent = bm_df['BARE_MODULE.serialNumber'].map(parent_cluster)
    has_parent = from_parent.notna()
    bm_df.loc[has_parent, 'BARE_MODULE.cluster_code'] = from_parent[has_parent]
    # Parent module creation time: a BM cannot have been received after its module was made
    # (used to cap reception dates logged late; see plot_throughput._plot_cumulative_pipeline).
    parent_cts = {}
    for col in ['BARE_MODULE_0.serialNumber', 'BARE_MODULE_1.serialNumber', 'BARE_MODULE_2.serialNumber']:
        parent_cts.update(zip(module_df[col], module_df['MODULE.cts']))
    bm_df['BARE_MODULE.parent_cts'] = bm_df['BARE_MODULE.serialNumber'].map(parent_cts)

    flex_df = flex_df[
        (flex_df['PCB.type_code'] == 'QUAD_PCB') &
        flex_df['PCB.PCB_BOM_VERSION'].str.startswith('2', na=False) &
        flex_df['PCB.PCB_DESIGN_VERSION'].isin(['4', '5']) &
        ~flex_df['PCB.hasParent_MODULE'].isin(excluded_module_sns)
    ].copy()
    flex_df['PCB.cluster_code'] = assign_clusters_from_locations(
        flex_df['PCB.locations'],
        ('PCB_RECEPTION_MODULE_SITE', 'MODULE/INIT', 'MODULE/ASSEMBLY'),
        flex_df['PCB.currentLocation_code'],
    )
    # A flex already in a module belongs to that module's cluster (as for bare modules: the
    # location rule can fall back to catch-all entries such as PIXEL_MODULE_IS_TRIPLETS), and
    # cannot have been received after its module was made (caps late-logged reception dates).
    parent = flex_df['PCB.hasParent_MODULE']
    from_parent = parent.map(dict(zip(module_df['MODULE.serialNumber'], module_df['MODULE.cluster_code'])))
    flex_df.loc[from_parent.notna(), 'PCB.cluster_code'] = from_parent[from_parent.notna()]
    flex_df['PCB.parent_cts'] = parent.map(dict(zip(module_df['MODULE.serialNumber'], module_df['MODULE.cts'])))

    return module_df, bm_df, flex_df


# Thin quads are the L1 (inner system) quads: 100um planar sensors on PCB design v5.
# Thick quads are the outer system quads: 150um sensors on PCB design v4.
THIN_QUAD_MODULE_TYPE = 'L1_QUAD_MODULE'
THIN_QUAD_SENSOR_TYPE = 'L1_INNER_PIXEL_QUAD_SENSOR_TILE'
THIN_QUAD_PCB_DESIGN  = '5'


def split_quads_by_thickness(quad_df, bm_df, flex_df):
    """Return {'thin': (modules, bms, flexes), 'thick': (...)} for quad components."""
    thin_mod  = quad_df['MODULE.type_code'] == THIN_QUAD_MODULE_TYPE
    thin_bm   = bm_df['SENSOR_TILE_0.type_code'] == THIN_QUAD_SENSOR_TYPE
    thin_flex = flex_df['PCB.PCB_DESIGN_VERSION'] == THIN_QUAD_PCB_DESIGN
    return {
        'thin':  (quad_df[thin_mod],  bm_df[thin_bm],  flex_df[thin_flex]),
        'thick': (quad_df[~thin_mod], bm_df[~thin_bm], flex_df[~thin_flex]),
    }


# ── Triplet component filters ────────────────────────────────────────────────

def filter_triplet_bms(bm_df):
    """Return SINGLE_BARE_MODULE rows (IS-system triplet BMs) with cluster assigned
    from currentLocation_code via the triplet institution map."""
    lookup = triplet_institution_lookup()
    filtered = bm_df[
        (bm_df['BARE_MODULE.type_code'] == 'SINGLE_BARE_MODULE') &
        bm_df['BARE_MODULE.serialNumber'].str.contains('20UPGB1[23]', na=False)
    ].copy()
    filtered['BARE_MODULE.cluster_code'] = (
        filtered['BARE_MODULE.currentLocation_code'].map(lookup)
    )
    return filtered


def filter_triplet_flexes(flex_df):
    """Return triplet PCB rows with cluster assigned from type_code (each PCB flavor
    maps 1:1 to a ring/layer, so type_code is authoritative for cluster assignment)."""
    filtered = flex_df[
        flex_df['PCB.type_code'].isin(TRIPLET_FLEX_TYPE_TO_CLUSTER) &
        flex_df['PCB.PCB_BOM_VERSION'].str.startswith('20', na=False) &
        (flex_df['PCB.PCB_DESIGN_VERSION'] == '5')
    ].copy()
    filtered['PCB.cluster_code'] = filtered['PCB.type_code'].map(TRIPLET_FLEX_TYPE_TO_CLUSTER)
    return filtered
