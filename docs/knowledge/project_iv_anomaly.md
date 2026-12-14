---
name: project_iv_anomaly
description: IV anomaly study (studies/iv, Dec 2026): what the sweeps look like, artefacts to exclude, scores vs sensor flags, the knee and IW-only classes
metadata:
  type: project
---

IV anomaly study on production OS quads (studies/iv/iv_data.py, iv_anomaly.py; export of ~7 Dec 2026, 18.8k sweeps
of 6.6k modules).

Data facts:
- Cold (FC) currents are ~2e-4 uA/cm2 (~3 nA total), at the instrument floor: the median FC sweep has 7 current
  drops > 10%. Use only FC magnitudes, not shapes. Median FC current differs ~15x between sites (LPNHE 1.2e-4,
  LBNL / UCSC 2e-3) and most sites record a nominal -15 C, so cold currents must be compared within a site.
- Sweeps stopping before Vop are almost all compliance stops (> 1 uA/cm2), the clearest cleavage signature: keep
  them (an early version dropped them as "data quality" and missed most cleavage-flagged modules).
- Noisy warm sweeps (>= 5 drops) are a setup effect (UCSC, LPNHE, Genoa), flagged no more often than average.
- ~3% of FC sweeps are mostly zero readings (LPNHE etc.).

Results (AUC of the module score vs any sensor flag 0.90; top 200 = 46% flagged vs 3.9% overall):
- "Degrades after IW" (later compliance / current growth): 62 anomalous modules, 51 flagged, 40 Graveyard.
- Knee class: current flat to ~60-100 V, then up 10-100x by 200 V, at the same voltage at IW / FW / FC
  (reproducible, not damage). ~2% of FW sweeps; 77 of 79 pass the FW IV (mqat reads at Vop = Vdepl + 50, below
  or at the knee), 49 loadable, 29 flagged. Spread over batches (<= ~10% per batch), many at HR / CERN.
  Whether it matters is a physics question (open, for the user).
  Likely cause = illumination during the test (user's hypothesis, Dec 2026, supported by the data): for the 46 strict-knee
  modules with an FC sweep, warm/cold current ratio below the knee is 24x (normal modules 25x, thermal), but at 200 V
  only 2.5x (normal 25x): the excess above the knee is nearly temperature-independent, so not generation current.
  The knee sits ~13 V above the sensor Vdepl (median Vknee 70 V vs Vdepl 58 V), as expected if light absorbed near the
  backside is only collected once the depletion reaches it. Concentrated at HR (20) and CERN (11) setups.
  But the knee follows the module, not a setup or a period (checked Dec 2026, per full warm sweep, knee = rise > 1):
  P(knee at FW | knee at IW) = 55% vs 0.5% without, ~2 months apart; every site has 1-7% knee sweeps, spread over
  months, operators and hours. Vendor sensor IV (dark probe station): no knee (44 of 48 knee modules look normal).
  BM reception IV: 49% of knee modules already have it (vs 5% of other modules).
  Site / vendor (Dec 2026, 6,520 modules, knee = majority of full warm sweeps, 2.2%): strong site effect for every
  bump-bonder: CERN 7.1% (Advafab, HPK, IZM all 5-8%), LPNHE 0/368, Siegen 0/212, Bonn 4/717. A sensor defect alone
  cannot give 0 at whole sites, so the test setup is needed (supports light) on top of a module-dependent sensitivity.
  BM reception knees also depend on the reception site (Bonn 16%, KEK 7%, others ~1-2%) and do not carry over (Bonn
  module IVs 0.6%); the IW/FW/FC persistence is at the same site, so it does not separate module from setup.
  Within sites: Micron150 sensors 11 knees vs 4.1 expected, Advafab-bonded 52 vs 35; no single batch stands out
  (1 of 59 at p<0.01). Decisive test: re-measure a known knee module with the box covered and lights off.
  Electrically the knee modules are normal (Dec 2026, 50 strict-knee vs 390 batch-matched unflagged loadable low-score
  controls): FC/FW noise (93.7 vs 93.0 e at FC), threshold, bad / electrically bad / disconnected pixels, high ENC,
  failed fits all in the control range; loadable 29/50 = same as their batches (59%); only 1 fails the IV. Other failures
  are the usual mix (SLDO, AR trim, data transmission, missing data). Expected: scans run at Vop, at or below the knee.
- IW only, normal after parylene: 28 anomalous modules (IW jump to ~0.2 uA/cm2 near 150-190 V, gone at
  PPW / FW), 1 flagged, 21 loadable: looks benign.
- Strict knee (> 10x at every full warm sweep, >= 2 sweeps): 50 modules, 16 flagged, 31 loadable (anomaly_knee.png).
- Cleavage is often found visually with no IV of the damaged sensor: of 110 SENSOR_CLEAVAGE OS quads, 12 have no
  usable IV and 29 only an IW sweep; most of the 57 cleavage modules that do not score as anomalous were removed
  at a stage after their last IV (parylene / WB protection / unmasking / QC_STATUS). Flags are not IV truth.
- Per-site AUC 0.79 (ANL) - 0.97 (Siegen), so the score is not just learning site flag rates.
- Sensor flag rates differ ~10x between sites (CERN 12%, LPNHE 10% ... HR 1.3%, GL 1.1%): weak labels.

Step 3 (classifier) not started: needs a label decision (hand labels vs flags / outcomes). scikit-learn is not
installed (pip install stalled on network, Dec 2026); the scores are numpy-only.
