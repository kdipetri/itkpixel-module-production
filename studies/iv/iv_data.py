"""IV sweeps of production OS quads: extraction, normalisation, per-sweep features (step 0/1 of the IV study).

Population: graded production quads (itkprod.grading.load_quads, pre-production BM batches excluded) of type
OUTER_SYSTEM_QUAD_MODULE (planar 150 um, 20UPGM2*). Thin L1 quads and triplets have different Vdepl / area / Vop
rules and are left for later.

Stages: module-site IVs (IW, UNM, PPW, TC, FW, FC) and loading-site IVs (REC, Load REC / FW / FC). The export keeps
one IV per module and stage (the latest), so retests at the same stage are not here.

Per sweep (iv_sweeps.parquet, one row per module x stage):
- metadata: site, date, T, RH, analysis version, mqat 2.10.5 code / leakage / breakdown;
- normalised current: |I| per area (uA/cm2, area L2 15.92 cm2 as mqat); warm stages scaled point by point to 20 C
  with mqat's normalise_current; cold stages (FC, Load FC) kept raw in `i_*` and also scaled to 20 C in `i20_*`;
- grid: log10 of the normalised current at 10, 20, ..., 200 V (`g010` ... `g200`, NaN beyond the last point);
- features: I at Vdepl / Vop / 100 / 150 / 200 V, the knee log10 I(200 V) / I(Vdepl), Vmax, number of points, slopes d ln I / dV below depletion,
  depletion -> Vop and above Vop, a linear (ohmic) slope above depletion relative to I(Vop), the largest current
  jump between neighbouring points above depletion (per 10 V, 3-point running median), our own breakdown estimate (first V above
  depletion where I rises by > 20% within 10 V), noise (median sigma / I) and non-monotonic steps;
- i_ref / i20_ref: I(Vop), or for a sweep that stops before Vop the current at its last point (a lower bound);
  `compliance` = stops before Vop above 0.1 uA/cm2 (nearly all early stops: kept, the clearest cleavage / breakdown
  signature); `noisy` = warm sweep with >= 5 current drops of > 10% above depletion (a setup effect: UCSC, LPNHE,
  Genoa; flagged no more often than average);
- data-quality flags (dq_*): few points, stops before Vop at low current, current at the noise floor (not
  biased), mixed current signs, > 30% zero readings (mostly FC), temperature missing, repeated voltages;
  `dq` = any of the first five. These are kept as a category of their own, not treated as anomalies.

Per module (iv_modules.parquet): cluster, site, BM batch, Vdepl, flags
(SENSOR_CLEAVAGE / SENSOR_SOFT_BREAKDOWN / ANOMALOUS_IV ...), grade tier, current stage, stuck, Graveyard.

Long table of all points: iv_points.parquet (module, stage, k, V, I, sigma, T, RH, t).

Run: PYTHONPATH=src python3 studies/iv/iv_data.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from itkprod.grading import STUCK_COL, TIER_COLS, load_quads
from itkprod.paths import DATA, study_output

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "final_warm"))
from fw_iv_modules import normalise_factor  # noqa: E402

OUTPUT = study_output(__file__)
RAW = DATA / "df_pixel_modules_expanded_with_qc.parquet"
TYPE = "OUTER_SYSTEM_QUAD_MODULE"
AREA = 15.92                     # cm2, mqat L2 quad
VDEPL_DEFAULT = 50.0             # V, mqat default when SENSOR_TILE_0.V_FULLDEPL is missing
STAGES = {"MODULE/INITIAL_WARM": "IW", "MODULE/PARYLENE_UNMASKING": "UNM", "MODULE/POST_PARYLENE_WARM": "PPW",
          "MODULE/THERMAL_CYCLES": "TC", "MODULE/FINAL_WARM": "FW", "MODULE/FINAL_COLD": "FC",
          "MODULE/RECEPTION": "REC", "OB_LOADED_MODULE_CELL/RECEPTION": "Load REC",
          "OB_LOADED_MODULE_CELL/FINAL_WARM": "Load FW", "OB_LOADED_MODULE_CELL/FINAL_COLD": "Load FC"}
COLD = {"FC", "Load FC"}
ARRAYS = {"voltage": "V", "current": "I", "sigma_current": "sigma", "temperature": "T", "humidity": "RH",
          "time": "t"}
SCALARS = {"passed_QC2p10p5": "code", "QC2p10p5.LEAK_PER_AREA": "mqat_lpa", "QC2p10p5.BREAKDOWN_VOLTAGE": "mqat_vbd",
           "QC2p10p5.NO_BREAKDOWN_VOLTAGE_OBSERVED": "mqat_nobd", "TEMP": "T_meta", "HUM": "RH_meta",
           "MEASUREMENT_DATE": "date", "institution_code": "site", "ANALYSIS_VERSION": "analysis_version"}
GRID = np.arange(10, 201, 10)
GRID_COLS = [f"g{v:03d}" for v in GRID]
# uA/cm2 (raw) at Vop: below this the sensor is likely not biased / not connected. Typical: warm 5e-3, FC 2e-4
NOISE_FLOOR = {"warm": 5e-4, "cold": 1e-5}
ZERO = 1e-6                      # uA/cm2 (~16 pA): a reading at or below this is a zero / ADC floor
COMPLIANCE = 0.1                 # uA/cm2: a sweep stopping before Vop above this hit compliance (kept, an anomaly)
NOISY_DROPS = 5                  # warm sweeps with >= this many > 10% current drops above depletion are "noisy"
FLAGS = ["SENSOR_CLEAVAGE", "SENSOR_SOFT_BREAKDOWN", "ANOMALOUS_IV"]


def ivc(stage: str, field: str) -> str:
    return f"MODULE.{stage}.IV_MEASURE.{field}"


def arr(v) -> np.ndarray | None:
    try:
        a = np.asarray(v, dtype=float)
    except (TypeError, ValueError):
        return None
    return a if a.ndim == 1 and a.size > 0 else None


def interp(V: np.ndarray, y: np.ndarray, x: float) -> float:
    """y at voltage x (linear), NaN outside the sweep."""
    if not len(V) or x < V[0] - 1e-6 or x > V[-1] + 1e-6:
        return np.nan
    return float(np.interp(x, V, y))


def slope_lnI(V: np.ndarray, I: np.ndarray, lo: float, hi: float) -> float:
    """d ln I / dV (1/V) from a straight-line fit of ln I over lo <= V <= hi (>= 3 points)."""
    m = (V >= lo) & (V <= hi) & (I > 0)
    if m.sum() < 3:
        return np.nan
    return float(np.polyfit(V[m], np.log(I[m]), 1)[0])


def own_breakdown(V: np.ndarray, I: np.ndarray, vdepl: float) -> float:
    """First V above depletion where the current rises by more than 20% within <= 10 V (ITk sensor-like rule);
    NaN if none."""
    for k in range(1, len(V)):
        if V[k] <= vdepl:
            continue
        j = np.searchsorted(V, V[k] - 10 - 1e-6)
        j = min(j, k - 1)
        if I[j] > 0 and I[k] > 1.2 * I[j]:
            return float(V[k])
    return np.nan


def sweep_features(V, I, S, T, Tm, vdepl, cold) -> dict:
    """Normalised curve + features for one sweep (arrays as uploaded)."""
    n = min(len(V), len(I))
    V, I = V[:n], I[:n]
    sgn = np.sign(I[np.isfinite(I) & (I != 0)])
    o = {"npts": n, "dq_mixed_sign": bool(len(sgn) and min((sgn > 0).mean(), (sgn < 0).mean()) > 0.2)}
    T = T[:n] if T is not None and len(T) >= n and np.isfinite(T[:n]).all() else None
    o["dq_no_temperature"] = T is None and not np.isfinite(Tm)
    if T is None:
        T = np.full(n, Tm if np.isfinite(Tm) else (-15.0 if cold else 20.0))
    o["T_mean"] = float(np.nanmean(T)) if n else np.nan
    S = S[:n] if S is not None and len(S) >= n else np.full(n, np.nan)
    V, I, S = np.abs(V), np.abs(I) / AREA, np.abs(S) / AREA
    ok = np.isfinite(V) & np.isfinite(I)
    V, I, S, T = V[ok], I[ok], S[ok], T[ok]
    order = np.argsort(V, kind="stable")
    V, I, S, T = V[order], I[order], S[order], T[order]
    o["dq_repeated_v"] = bool(len(V) and len(np.unique(V)) < len(V))
    if len(V):                                  # keep the last point at each voltage
        _, last = np.unique(V[::-1], return_index=True)
        keep = np.sort(len(V) - 1 - last)
        V, I, S, T = V[keep], I[keep], S[keep], T[keep]
    f20 = normalise_factor(T)
    I20 = I * f20
    Iuse = I if cold else I20                    # cold: raw; warm: at 20 C
    vop = vdepl + 50
    o.update({"vmax": float(V[-1]) if len(V) else np.nan, "vop": vop, "vdepl": vdepl})
    for name, x in (("vdepl", vdepl), ("vop", vop), ("100", 100), ("150", 150), ("200", 200)):
        o[f"i_{name}"] = interp(V, Iuse, x)
        o[f"i20_{name}"] = interp(V, I20, x)
    with np.errstate(divide="ignore", invalid="ignore"):
        lg = np.log10(np.where(I20 > 0, I20, np.nan))
    for v, c in zip(GRID, GRID_COLS):
        o[c] = interp(V, lg, v) if len(V) > 1 else np.nan
    # knee: rise from depletion to 200 V (log10); ~0.1 typical, > 1 = a reproducible knee (~2% of FW sweeps)
    o["rise_vdepl_200"] = float(np.log10(o["i20_200"] / o["i20_vdepl"])) if o["i20_vdepl"] > 0 else np.nan
    o["slope_low"] = slope_lnI(V, I20, 5, vdepl)            # below depletion
    o["slope_mid"] = slope_lnI(V, I20, vdepl, vop)           # depletion -> Vop
    o["slope_high"] = slope_lnI(V, I20, vop, V[-1] if len(V) else 0)
    # ohmic: linear slope of I above depletion, relative to I(Vop), per 100 V
    m = V >= vdepl + 10
    if m.sum() >= 3 and np.isfinite(o["i20_vop"]) and o["i20_vop"] > 0:
        o["ohmic_rel"] = float(np.polyfit(V[m], I20[m], 1)[0] * 100 / o["i20_vop"])
    else:
        o["ohmic_rel"] = np.nan
    # largest jump between neighbouring points above depletion, per 10 V
    # (on the 3-point running median, so a single-point glitch is not a jump; drops on the raw curve)
    Im = np.array([np.median(I20[max(k - 1, 0):k + 2]) for k in range(len(I20))])
    jumps, drops = [], 0
    for k in range(1, len(V)):
        if V[k - 1] < vdepl or V[k] == V[k - 1]:
            continue
        drops += bool(I20[k - 1] > 0 and I20[k] / I20[k - 1] < 0.9)
        if Im[k - 1] > 0 and Im[k] > 0:
            jumps.append((Im[k] / Im[k - 1]) ** (10 / (V[k] - V[k - 1])))
    o["max_jump10"] = float(np.nanmax(jumps)) if jumps and np.isfinite(jumps).any() else np.nan
    o["n_drops"] = drops
    o["vbd_own"] = own_breakdown(V, I20, vdepl)
    with np.errstate(divide="ignore", invalid="ignore"):
        rel = S / I
    o["noise_rel"] = float(np.nanmedian(rel[V >= vdepl])) if (V >= vdepl).any() else np.nan
    # current at the last point; I(Vop), or the last point's current for a sweep that stops before Vop
    o["i_last"] = float(Iuse[-1]) if len(V) else np.nan
    o["i20_last"] = float(I20[-1]) if len(V) else np.nan
    reached = bool(len(V) and V[-1] >= vop - 1)
    o["i_ref"] = o["i_vop"] if reached else o["i_last"]
    o["i20_ref"] = o["i20_vop"] if reached else o["i20_last"]
    o["compliance"] = (not reached) and o["i_last"] >= COMPLIANCE
    o["noisy"] = (not cold) and drops >= NOISY_DROPS
    o["dq_few_points"] = len(V) < 5 and not o["compliance"]
    o["dq_below_vop"] = (not reached) and not o["compliance"]
    o["dq_noise_floor"] = bool(np.isfinite(o["i_vop"]) and interp(V, I, vop) < NOISE_FLOOR["cold" if cold else "warm"])
    o["dq_zeros"] = bool(len(V) and (I < ZERO).mean() > 0.3)
    o["dq"] = any(o[k] for k in ("dq_few_points", "dq_below_vop", "dq_noise_floor", "dq_mixed_sign", "dq_zeros"))
    return o, (V, I, S, T)


def module_table() -> pd.DataFrame:
    denom, allq = load_quads()
    raw = pq.read_table(RAW, columns=["MODULE.serialNumber", "MODULE.type_code", "MODULE.flags",
                                      "SENSOR_TILE_0.V_FULLDEPL"]).to_pandas()
    raw = raw.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    q = allq.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    q = q.drop(columns=[c for c in raw if c in q]).join(raw, how="left")
    q = q[q["MODULE.type_code"] == TYPE]
    flags = q["MODULE.flags"].apply(lambda v: {str(x) for x in v} if v is not None and not isinstance(v, float)
                                    else set())
    m = pd.DataFrame(index=q.index)
    m["cluster"] = q["MODULE.cluster_code"].str.replace("PIXEL_MODULE_", "")
    m["site"] = q["MODULE.institution_code"]
    m["batch"] = q["BARE_MODULE_0.batch_number"]
    vd = pd.to_numeric(q["SENSOR_TILE_0.V_FULLDEPL"], errors="coerce").abs()
    m["vdepl"] = vd.where((vd > 0) & (vd < 200), VDEPL_DEFAULT)
    m["vdepl_measured"] = (vd > 0) & (vd < 200)
    for f in FLAGS:
        m[f] = flags.apply(lambda s, f=f: f in s)
    m["any_sensor_flag"] = m[FLAGS].any(axis=1)
    m["flags"] = flags.apply(lambda s: "; ".join(sorted(s)))
    m["stage_now"] = q["MODULE.currentStage_code"]
    m["graveyard"] = m["stage_now"].str.endswith("GRAVEYARD", na=False)
    m["unhappy"] = m["stage_now"].str.endswith("UNHAPPY", na=False)
    m["stuck"] = q[STUCK_COL].fillna(False).astype(bool)
    m["in_denom"] = m.index.isin(set(denom["MODULE.serialNumber"]))
    m["loadable"] = q[TIER_COLS["loadable"]] == 1
    m["loadable_nonel"] = q[TIER_COLS["electrical_loadable_nonel_no_requirements"]] == 1
    m["assembled"] = pd.to_datetime(q["MODULE.cts"], utc=True, errors="coerce")
    return m


def main() -> None:
    mods = module_table()
    print(f"OS production quads: {len(mods)}; flagged {mods['any_sensor_flag'].sum()} "
          f"({', '.join(f'{f} {mods[f].sum()}' for f in FLAGS)})")
    sch = set(pq.read_schema(RAW).names)
    sweeps, points = [], []
    for st, short in STAGES.items():
        cols = [ivc(st, f"IV_ARRAY_{a}") for a in ARRAYS] + [ivc(st, s) for s in SCALARS]
        cols = [c for c in cols if c in sch]
        t = pq.read_table(RAW, columns=["MODULE.serialNumber"] + cols,
                          filters=[("MODULE.serialNumber", "in", list(mods.index))]).to_pandas()
        t = t.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
        n0 = len(sweeps)
        for sn, r in t.iterrows():
            V, I = arr(r.get(ivc(st, "IV_ARRAY_voltage"))), arr(r.get(ivc(st, "IV_ARRAY_current")))
            if V is None or I is None or min(len(V), len(I)) < 2:
                continue
            T = arr(r.get(ivc(st, "IV_ARRAY_temperature")))
            S = arr(r.get(ivc(st, "IV_ARRAY_sigma_current")))
            meta = {v: r.get(ivc(st, k)) for k, v in SCALARS.items()}
            Tm = pd.to_numeric(meta["T_meta"], errors="coerce")
            Tm = float(Tm) if Tm is not None and np.isfinite(Tm) else np.nan
            o, (Vn, In, Sn, Tn) = sweep_features(V, I, S, T, Tm, float(mods.at[sn, "vdepl"]), short in COLD)
            o.update({"sn": sn, "stage": short, **meta})
            sweeps.append(o)
            k = len(Vn)
            points.append(pd.DataFrame({"sn": [sn] * k, "stage": [short] * k, "k": np.arange(k), "V": Vn,
                                        "I_per_area": In, "sigma_per_area": Sn, "T": Tn}))
        print(f"{short:8s} {len(sweeps) - n0:5d} sweeps")
    s = pd.DataFrame(sweeps)
    for c in ("code", "mqat_lpa", "mqat_vbd", "T_meta", "RH_meta"):
        s[c] = pd.to_numeric(s[c], errors="coerce")
    s["date"] = pd.to_datetime(s["date"], utc=True, errors="coerce", format="ISO8601")
    s["mqat_nobd"] = s["mqat_nobd"].astype("boolean")
    s["analysis_version"] = s["analysis_version"].astype(str)
    s["site"] = s["site"].astype(str)
    s.to_parquet(OUTPUT / "iv_sweeps.parquet", index=False)
    pd.concat(points, ignore_index=True).to_parquet(OUTPUT / "iv_points.parquet", index=False)
    mods.to_parquet(OUTPUT / "iv_modules.parquet")
    print(f"\n{len(s)} sweeps of {s['sn'].nunique()} modules; data-quality flags:")
    print(s.groupby("stage")[[c for c in s if c.startswith("dq")]].mean().round(3).to_string())
    print(f"Saved: {OUTPUT}/iv_sweeps.parquet, iv_points.parquet, iv_modules.parquet")


if __name__ == "__main__":
    main()
