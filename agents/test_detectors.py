"""Unit tests for the statistics and event helpers of agents/detectors.py (synthetic data, no parquet access).

    PYTHONPATH=src python3 -m pytest agents/test_detectors.py -q     (or: python3 agents/test_detectors.py)
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import detectors as D  # noqa: E402


def test_bh_matches_definition():
    p = np.array([0.01, 0.04, 0.03, np.nan, 0.5])
    q = D.bh(p)
    assert np.isnan(q[3])
    # sorted p: .01 .03 .04 .5 (m = 4) -> q = .04, .0533, .0533, .5
    assert np.allclose(q[[0, 2, 1, 4]], [0.04, 0.04 * 4 / 3, 0.04 * 4 / 3, 0.5])


def test_day_dispersion_detects_batched_signoffs():
    # independent days: dispersion ~1
    rng = np.random.default_rng(1)
    ok = pd.Series(rng.random(400) < 0.6)
    day = pd.Series(np.repeat(np.arange(40), 10))
    assert D.day_dispersion(ok, day) < 1.6
    # whole days pass or fail together: large dispersion
    ok2 = pd.Series(np.repeat(rng.random(40) < 0.6, 10))
    assert D.day_dispersion(ok2, day) > 5


def test_prop_test_dispersion_widens_p():
    day_r = pd.Series(np.repeat(np.arange(4), 10))
    day_b = pd.Series(np.repeat(np.arange(10, 30), 10))
    rec = pd.Series([True] * 10 + [False] * 30)                      # 25%
    base_indep = pd.Series(([True] * 6 + [False] * 4) * 20)          # 60%, every day alike
    base_batched = pd.Series(([True] * 10) * 12 + ([False] * 10) * 8)  # 60%, whole days
    p1, z1, phi1 = D.prop_test(rec, day_r, base_indep, day_b)
    p2, z2, phi2 = D.prop_test(rec, day_r, base_batched, day_b)
    assert phi2 > phi1 >= 1
    assert p2 > p1


def _events(rows):
    ev = pd.DataFrame(rows, columns=["serial", "cluster", "code", "t"])
    ev["t"] = pd.to_datetime(ev["t"], utc=True)
    ev = ev.sort_values(["serial", "t"]).reset_index(drop=True)
    same = ev["serial"].shift(-1) == ev["serial"]
    ev["t_next"] = ev["t"].shift(-1).where(same)
    ev["code_next"] = ev["code"].shift(-1).where(same)
    return ev


def test_ug_moves_toggles_repeats_and_bulk():
    rows = [
        ("A", "X", "MODULE/FINAL_WARM", "2026-01-01T10:00Z"),
        ("A", "X", "MODULE/UNHAPPY", "2026-01-02T10:00Z"),      # toggle: back within hours
        ("A", "X", "MODULE/FINAL_WARM", "2026-01-02T12:00Z"),
        ("B", "X", "MODULE/UNHAPPY", "2026-01-03T10:00Z"),
        ("B", "X", "MODULE/UNHAPPY", "2026-01-04T10:00Z"),      # repeat of the same state: not a new move
        ("B", "X", "MODULE/GRAVEYARD", "2026-01-05T10:00Z"),
        ("C", "Y", "LLS/GRAVEYARD", "2026-01-05T11:00Z"),
    ]
    # 15 Unhappy moves by cluster Z on one day = bulk day
    rows += [(f"Z{i}", "Z", "MODULE/UNHAPPY", "2026-02-01T09:00Z") for i in range(15)]
    m = D.ug_moves(_events(rows))
    assert m.loc[m["serial"] == "A", "toggle"].all()
    assert (m["serial"] == "B").sum() == 2                       # Unhappy once + Graveyard
    assert set(m.loc[m["serial"] == "C", "kind"]) == {"GRAVEYARD"}
    b = D.bulk_days(m)
    assert list(zip(b["cluster"], b["day"], b["kind"], b["n"])) == [("Z", "2026-02-01", "UNHAPPY", 15)]
    assert D.mark_bulk(m, b).sum() == 15


def test_bm_flavour_keeps_micron150_apart():
    assert D.bm_flavour("Advafab Micron150 Quad Bare Module production batch 21 (September 26)") == "Advafab Micron150"
    assert D.bm_flavour("Advafab HPK Quad Bare Module production batch 13 (May 26)") == "Advafab HPK"
    assert D.bm_flavour("HPK-HPK in-kind Quad Bare Module production batch 47") == "HPK-HPK in-kind"
    assert D.bm_flavour(None) == "unknown"


def test_recorder_flags_need_effect_and_significance():
    R = D.Recorder()
    R.add("m", "big", "w", 1, 0, 100, -20, p=1e-6, level=2)           # strong
    R.add("m", "small-effect", "w", 1, 0, 100, -2, p=1e-6, level=0)   # significant, too small: none
    R.add("m", "noisy", "w", 1, 0, 100, -20, p=0.3, level=2)          # big, not significant: none
    R.add("m", "improve", "w", 1, 0, 100, 20, p=1e-6, level=2, cap="watch")
    R.add("m", "rule", "w", None, None, None, None, rule_flag="watch")
    R.finalize()
    f = {r["group"]: r["flag"] for r in R.records}
    assert f == {"big": "strong", "small-effect": "none", "noisy": "none", "improve": "watch", "rule": "watch"}


def test_suppress_all_driven():
    recs = [dict(metric="failure_mix", group="All | X", window="w", flag="strong", n=1000, n_baseline=1000, k=150,
                 k_baseline=50, note=""),
            dict(metric="failure_mix", group="cluster:A | X", window="w", flag="strong", n=200, n_baseline=200,
                 k=90, k_baseline=10, note="")]
    D.suppress_all_driven(recs)
    assert recs[0]["flag"] == "none" and recs[0]["suppressed"] == "cluster:A | X"
    assert recs[1]["flag"] == "strong"


def test_compare_previous():
    prev = {"meta": {"data_date": "d0"}, "records": [dict(metric="m", group="a", window="w", flag="watch"),
                                           dict(metric="m", group="b", window="w", flag="strong")]}
    cur = [dict(metric="m", group="a", window="w", flag="strong"), dict(metric="m", group="b", window="w", flag="none"),
           dict(metric="m", group="c", window="w", flag="watch")]
    c = D.compare(cur, prev)
    assert c["previous"] == "d0"
    assert c["escalated"] == ["m|a|w"] and c["cleared"] == ["m|b|w"] and c["new"] == ["m|c|w"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
