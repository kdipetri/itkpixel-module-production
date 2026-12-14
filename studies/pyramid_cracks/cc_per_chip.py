"""Disabled core columns (CC) per FE chip: chips on modules with a crack / dent comment vs all other chips, and where
chips with many disabled CCs come from (bare-module batch, vendor, module site, chip position).

Context: "pyramid cracks" are mechanical damage on the FE chip (an indent with 2-3 crack lines), thought to come
with several consecutive disabled CCs. The export has only the number of disabled CCs per chip, not which ones
(docs/knowledge/project_pyramid_cracks.md), so this uses counts.

Population: production quads from the raw export, as itkprod.components.filter_components (SN 20UPGM2[345],
not IS_PREPRODUCTION_MODULE, flex design 4 / 5, no pre-production BM batch from metadata/excluded_bm_batches.json). Disabled CCs per chip = MODULE_DISABLED_COLUMNS_NUMBER_FE_n / 3072 at the
the warm test (Final Warm, else Initial Warm; Final Cold not used); a whole disabled chip (153600) and negative codes are left out.

Crack comments: MODULE.<STAGE>.VISUAL_INSPECTION.OBSERVATION matching CRACK_RE (cracks / dents / backside marks on
the FE chip, not sensor chipping). The comments name chips GA1-4 / FE chip 1-4 / C_x, whose mapping to the
E_SUMMARY chip index is not known, so all four chips of a commented module are in the crack group.

Outputs (output/pyramid_cracks/): cc_per_chip_cracks.png, chips.parquet (one row per chip),
cc3_by_batch.csv, cc3_by_site.csv, cc3_by_site_vendor.csv; tables printed.

Run: PYTHONPATH=src python3 studies/pyramid_cracks/cc_per_chip.py
"""
import re

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from scipy.stats import binom

from itkprod.clusters import institution_lookup
from itkprod.grading import SHORT, vendor
from itkprod.io import load_json
from itkprod.paths import DATA, METADATA, study_output

OUTPUT = study_output(__file__)
RAW = DATA / "df_pixel_modules_expanded_with_qc.parquet"
ST = {"IW": "INITIAL_WARM", "FW": "FINAL_WARM", "FC": "FINAL_COLD"}
CRACK_RE = (r"crack|\bdent\b|pattern sur|whitish mark|tool mark.*chip|vacuum grabber|chipped surface at the back"
            r"|chipped area at the back")
NOT_FE_RE = r"sensor (chipped|broke)|^sensor"
# stages the disabled-CC count is taken from, first available wins: warm tests only (Final Warm, else Initial
# Warm); Final Cold left out
CC_STAGES = ["FW", "IW"]
CC_DESC = "warm test: Final Warm, else Initial Warm"
NO_BATCH = "(no BM batch in export)"
# flex design 4 / 5: codes in df_pixel_modules, labels in the expanded export
PCB_PRODUCTION = {"4", "5", "Production_OS", "Production_IS"}
MANY = 3                     # "many" disabled CCs on one chip
MIN_CHIPS = 80                # smallest group shown in the batch / site tables
BINS = [0, 1, 2, 3, 4, 5]     # last bin = 5 or more
COLORS = {"crack": "#f47230", "other_liv": "#257de0", "other": "#8a8f98"}


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per-chip table and the crack observations."""
    names = pq.read_schema(RAW).names
    obs_cols = [c for c in names if re.match(r"MODULE\.MODULE/[A-Z_]+\.VISUAL_INSPECTION\.OBSERVATION$", c)]
    cc_cols = {(sh, i): f"MODULE.MODULE/{st}.E_SUMMARY.MODULE_DISABLED_COLUMNS_NUMBER_FE_{i}"
               for sh, st in ST.items() for i in range(1, 5)}
    cc_cols = {k: v for k, v in cc_cols.items() if v in names}
    base = ["MODULE.serialNumber", "MODULE.institution_code", "MODULE.currentStage_code",
            "BARE_MODULE_0.batch_number", "MODULE.cts", "MODULE.IS_PREPRODUCTION_MODULE", "PCB_0.PCB_DESIGN_VERSION"]
    t = pq.read_table(RAW, columns=base + obs_cols + list(cc_cols.values())).to_pandas()
    t = t.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    # production quads, as itkprod.components.filter_components: SN 20UPGM2[345], not flagged pre-production,
    # flex design 4 / 5, no pre-production BM batch
    excluded = {e["batch_number"] for e in load_json(METADATA / "excluded_bm_batches.json")}
    t = t[t.index.str.match(r"20UPGM2[345]") & t["MODULE.IS_PREPRODUCTION_MODULE"].ne(True)
          & t["PCB_0.PCB_DESIGN_VERSION"].astype(str).isin(PCB_PRODUCTION)
          & ~t["BARE_MODULE_0.batch_number"].str.strip().isin(excluded)]

    obs = t[obs_cols].stack().astype(str).rename("text").reset_index()
    obs.columns = ["sn", "col", "text"]
    obs["stage"] = obs["col"].str.extract(r"MODULE/([A-Z_]+)\.")[0]
    obs = obs[obs["text"].str.contains(CRACK_RE, case=False, regex=True)
              & ~obs["text"].str.contains(NOT_FE_RE, case=False, regex=True)]
    cracked = set(obs["sn"])

    parts = []
    for i in range(1, 5):
        d = pd.DataFrame({"sn": t.index, "fe": i, "site": t["MODULE.institution_code"].values,
                          "stage_now": t["MODULE.currentStage_code"].values,
                          "batch": t["BARE_MODULE_0.batch_number"].values,
                          "assembled": pd.to_datetime(t["MODULE.cts"], utc=True, errors="coerce").values})
        for sh in ST:
            if (sh, i) in cc_cols:
                v = pd.to_numeric(t[cc_cols[(sh, i)]], errors="coerce").values
                d["cc_" + sh] = np.where((v >= 0) & (v < 150000), v / 3072, np.nan)
        parts.append(d)
    chips = pd.concat(parts, ignore_index=True)
    chips["cc"] = chips[["cc_" + st for st in CC_STAGES]].bfill(axis=1).iloc[:, 0]
    chips = chips.dropna(subset=["cc"])
    # one batch name has a leading space; ~100 early quads (20UPGM221/222/226) have no BM batch in the export
    chips["batch"] = chips["batch"].str.strip().fillna(NO_BATCH)
    chips["vendor"] = chips["batch"].map(vendor).where(chips["batch"] != NO_BATCH, NO_BATCH)
    chips["sensor"] = np.where(chips["batch"].str.contains("Micron150", na=False), "Micron150", "other")
    chips["cluster"] = chips["site"].map(institution_lookup()).map(SHORT)
    chips["cracked"] = chips["sn"].isin(cracked)
    chips["many"] = chips["cc"] >= MANY
    return chips, obs[["sn", "stage", "text"]]


def fractions(cc: pd.Series) -> np.ndarray:
    b = np.clip(cc.round().astype(int), 0, BINS[-1])
    return np.array([(b == k).mean() for k in BINS])


def plot(chips: pd.DataFrame) -> None:
    groups = [("crack", chips[chips["cracked"]],
               "chips on modules with a crack / dent comment"),
              ("other_liv", chips[~chips["cracked"] & (chips["site"] == "LIV")], "other chips, LIV only"),
              ("other", chips[~chips["cracked"]], "all other chips")]
    fig, ax = plt.subplots(figsize=(8, 5))
    w = 0.26
    x = np.arange(len(BINS))
    for j, (key, g, label) in enumerate(groups):
        f = fractions(g["cc"])
        n_mod = g["sn"].nunique()
        ax.bar(x + (j - 1) * w, 100 * f, w * 0.92, color=COLORS[key],
               label=f"{label} ({len(g)} chips, {n_mod} modules)")
    ax.set_yscale("log")
    ax.set_ylim(0.01, 150)
    ax.set_xticks(x, [str(k) for k in BINS[:-1]] + [f"{BINS[-1]}+"])
    ax.set_xlabel(f"disabled core columns per chip ({CC_DESC})")
    ax.set_ylabel("% of chips")
    ax.set_title("Disabled core columns per FE chip: modules with FE crack comments vs the rest", fontsize=11)
    ax.legend(frameon=False, fontsize=9)
    ax.grid(axis="x", visible=False)
    ax.text(0.99, 0.62, "All 4 chips of a commented module are counted\n(comment chip names do not map to the "
            "E_SUMMARY chip index).\nCrack comments come mostly from LIV assembly.", transform=ax.transAxes,
            ha="right", va="top", fontsize=8, color="#555")
    fig.savefig(OUTPUT / "cc_per_chip_cracks.png")
    plt.close(fig)


def excess(chips: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Chips with >= MANY CCs per group, rate, and the one-sided binomial p-value of an excess vs the overall rate."""
    p0 = chips["many"].mean()
    t = chips.groupby(by).agg(chips=("many", "size"), many=("many", "sum"), modules=("sn", "nunique"))
    t["rate_%"] = (100 * t["many"] / t["chips"]).round(2)
    t["p_excess"] = binom.sf(t["many"] - 1, t["chips"], p0)
    return t.sort_values("rate_%", ascending=False)


def main() -> None:
    chips, obs = load()
    chips.to_parquet(OUTPUT / "chips.parquet", index=False)
    plot(chips)

    p0 = chips["many"].mean()
    print(f"{len(chips)} chips on {chips.sn.nunique()} production quads with a disabled-CC count; "
          f">= {MANY} CCs: {chips.many.sum()} chips ({100 * p0:.2f}%) on {chips[chips.many].sn.nunique()} modules")
    for key, g in [("crack-comment modules", chips[chips.cracked]),
                   ("other LIV", chips[~chips.cracked & (chips.site == "LIV")]),
                   ("all other", chips[~chips.cracked])]:
        print(f"  {key:22s}: {len(g):5d} chips, >=1 CC {100 * (g.cc >= 1).mean():5.1f}%, "
              f">=2 {100 * (g.cc >= 2).mean():4.1f}%, >={MANY} {100 * g.many.mean():4.1f}%")

    pd.set_option("display.width", 220)
    pd.set_option("display.max_colwidth", 80)
    nb = chips.groupby("batch").size()
    tb = excess(chips, ["batch"])
    tb = tb[tb["chips"] >= MIN_CHIPS]
    tb.to_csv(OUTPUT / "cc3_by_batch.csv")
    print(f"\nby BM batch (>= {MIN_CHIPS} chips; {len(tb)} of {len(nb)} batches); "
          f"p < 0.01 expected by chance in ~{0.01 * len(tb):.1f}:")
    print(tb.head(15).round(4).to_string())
    print(f"batches with p < 0.01: {(tb.p_excess < 0.01).sum()}, p < 0.001: {(tb.p_excess < 0.001).sum()}")

    for col, name in [("vendor", "bump-bonding vendor"), ("sensor", "sensor"), ("fe", "chip position (E_SUMMARY index)")]:
        print(f"\nby {name}:")
        print(excess(chips, [col]).round(4).to_string())

    ts = excess(chips, ["site"])
    ts = ts[ts["chips"] >= MIN_CHIPS]
    ts.to_csv(OUTPUT / "cc3_by_site.csv")
    print("\nby module site:")
    print(ts.round(4).to_string())

    tsv = excess(chips, ["site", "vendor"])
    tsv = tsv[tsv["chips"] >= MIN_CHIPS]
    tsv.to_csv(OUTPUT / "cc3_by_site_vendor.csv")
    print("\nsite x vendor (>= 80 chips):")
    print(tsv.round(4).to_string())

    # within-site: is a batch high at every site that built it (batch effect) or only at one (site effect)?
    top = tb[tb.p_excess < 0.01].index
    if len(top):
        print("\nflagged batches split by site:")
        for b in top:
            g = chips[chips.batch == b].groupby("site").agg(chips=("many", "size"), many=("many", "sum"))
            print(f"  {b}: " + " | ".join(f"{s} {r.many}/{r.chips}" for s, r in g.iterrows()))

    # when do the CCs appear: already at IW, or added later
    m = chips[chips.many & chips.cc_IW.notna()]
    print(f"\n>= {MANY}-CC chips with an IW result: {len(m)}; >= {MANY} already at IW: {(m.cc_IW >= MANY).sum()}, "
          f"more CCs later than at IW: {(m.cc > m.cc_IW).sum()}")


if __name__ == "__main__":
    main()
