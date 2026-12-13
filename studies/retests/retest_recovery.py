"""What happens to quad modules after they are moved to Unhappy: how many come back, where they
come back to, how long it takes, and whether they end up loadable.

The export keeps only the latest test per stage, so failed attempts are not visible directly.
Episodes are read from the stage history (MODULE.stages):
- an *episode* = a MODULE/UNHAPPY sign-off (consecutive duplicates merged);
- *origin* = the last stage before it; *next* = the first stage after it
  (returned to the pipeline / Graveyard / still Unhappy);
- *return type* = next vs origin in pipeline order: same stage (retest), earlier (rework, e.g.
  re-parylene, rebonding) or later (moved on).
Module outcome = the module's current state: completed (FC stages or loaded, as in the yield)
split by the current loadable grade, Graveyard, Unhappy, or still in the pipeline.

Population: all production quads from itkprod.grading.load_quads (same exclusions as the yield).
Loaded stages (OB_LOADED_MODULE_CELL/*, LLS/*) count as completed; their UNHAPPY / GRAVEYARD
count as such. The comparison group is quads never moved to Unhappy.

Outputs (output/retests/):
  retest_recovery.md                 summary tables
  retest_recovery_episodes.csv       one row per episode
  retest_recovery_outcomes.png       module outcome by origin stage and by return type
  retest_recovery_clusters.png       episode rate and outcome per cluster
  retest_recovery_time.png           time from Unhappy to return (KM, open episodes censored)
"""

from __future__ import annotations

import argparse

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from itkprod.grading import (
    FC_STAGES,
    LOADABLE_COL,
    PARQUET,
    SHORT,
    STUCK_COL,
    add_source_note,
    data_date_str,
    load_quads,
)
from itkprod.paths import study_output

OUTPUT = study_output(__file__)

PIPELINE = [
    "MODULE/INIT", "MODULE/ASSEMBLY", "MODULE/WIREBONDING", "MODULE/WIREBOND_PROTECTION",
    "MODULE/INITIAL_WARM", "MODULE/INITIAL_COLD", "MODULE/PARYLENE_MASKING", "MODULE/PARYLENE_COATING",
    "MODULE/PARYLENE_UNMASKING", "MODULE/POST_PARYLENE_WARM", "MODULE/POST_PARYLENE_COLD",
    "MODULE/THERMAL_CYCLES", "MODULE/FINAL_WARM", "MODULE/FINAL_COLD", "MODULE/FINAL_METROLOGY",
    "MODULE/LONG_TERM_STABILITY_TEST", "MODULE/QC_STATUS", "MODULE/QC_CROSSCHECK", "MODULE/COMPLETE",
    "MODULE/RECEPTION", "MODULE/TAB_CUTTING", "MODULE/DETECTOR_FINAL", "LOADED",
]
RANK = {c: i for i, c in enumerate(PIPELINE)}

ORIGIN_GROUP = {
    **dict.fromkeys(["MODULE/INIT", "MODULE/ASSEMBLY", "MODULE/WIREBONDING", "MODULE/WIREBOND_PROTECTION"],
                    "Assembly / WB"),
    **dict.fromkeys(["MODULE/INITIAL_WARM", "MODULE/INITIAL_COLD"], "Initial Warm/Cold"),
    **dict.fromkeys(["MODULE/PARYLENE_MASKING", "MODULE/PARYLENE_COATING", "MODULE/PARYLENE_UNMASKING",
                     "MODULE/POST_PARYLENE_WARM", "MODULE/POST_PARYLENE_COLD"], "Parylene"),
    **dict.fromkeys(["MODULE/THERMAL_CYCLES", "MODULE/FINAL_WARM"], "TC / Final Warm"),
    "MODULE/FINAL_COLD": "Final Cold",
    **dict.fromkeys(["MODULE/FINAL_METROLOGY", "MODULE/LONG_TERM_STABILITY_TEST", "MODULE/QC_STATUS",
                     "MODULE/QC_CROSSCHECK", "MODULE/COMPLETE", "MODULE/RECEPTION", "MODULE/TAB_CUTTING",
                     "MODULE/DETECTOR_FINAL", "LOADED"], "After Final Cold"),
    "GRAVEYARD": "Graveyard (revived)",
}
ORIGIN_ORDER = ["Assembly / WB", "Initial Warm/Cold", "Parylene", "TC / Final Warm", "Final Cold",
                "After Final Cold", "Graveyard (revived)"]

OUTCOMES = [  # (label, colour), stacking order
    ("Completed, loadable", "#2e7d32"),
    ("Completed, not loadable", "#f9a825"),
    ("In pipeline", "#90caf9"),
    ("Unhappy", "#ef6c00"),
    ("Graveyard", "#424242"),
]
OUT_COLOR = dict(OUTCOMES)
LOADED_PREFIXES = ("OB_LOADED_MODULE_CELL/", "LLS/")
LOADED_CODES = {"LOADINGCOMPLETE", "COMPLETE", "MODULERECEPTION"}


def norm_code(code: str) -> str:
    """Stage code in the vocabulary above; loaded stages -> LOADED / UNHAPPY / GRAVEYARD."""
    if code.startswith(LOADED_PREFIXES) or code in LOADED_CODES:
        suffix = code.rsplit("/", 1)[-1]
        return suffix if suffix in ("UNHAPPY", "GRAVEYARD") else "LOADED"
    if code in ("MODULE/UNHAPPY", "MODULE/GRAVEYARD", "MODULE/NOTCONSIDEREDINYIELDS"):
        return code.split("/", 1)[1]
    return code


def module_outcome(stage: str, loadable: bool, stuck: bool) -> str:
    if stage == "MODULE/GRAVEYARD":
        return "Graveyard"
    if stage == "MODULE/UNHAPPY":
        return "Unhappy"
    if stage in FC_STAGES and not stuck:
        return "Completed, loadable" if loadable else "Completed, not loadable"
    return "In pipeline"


def episodes(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for sn, st in zip(df["MODULE.serialNumber"], df["MODULE.stages"]):
        if st is None or isinstance(st, float):
            continue
        h = sorted(((norm_code(e["code"]), pd.Timestamp(e["dateTime"])) for e in st), key=lambda x: x[1])
        h = [x for i, x in enumerate(h) if i == 0 or h[i - 1][0] != x[0]]
        k = 0
        for i, (code, t) in enumerate(h):
            if code != "UNHAPPY":
                continue
            origin = h[i - 1][0] if i > 0 else None
            nxt, t_next = h[i + 1] if i + 1 < len(h) else (None, pd.NaT)
            if nxt is None:
                result = "Still Unhappy"
            elif nxt == "GRAVEYARD":
                result = "Graveyard"
            elif nxt == "NOTCONSIDEREDINYIELDS":
                result = "Not considered"
            else:
                result = "Returned"
            ret = None
            if result == "Returned" and origin in RANK and nxt in RANK:
                d = RANK[nxt] - RANK[origin]
                ret = "Same stage (retest)" if d == 0 else ("Earlier stage (rework)" if d < 0 else "Later stage")
            rows.append(dict(serial=sn, episode=k, t_unhappy=t, origin=origin,
                             origin_group=ORIGIN_GROUP.get(origin, "Other"), next=nxt, t_next=t_next,
                             result=result, return_type=ret))
            k += 1
    return pd.DataFrame(rows)


def km_curve(days: np.ndarray, event: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Kaplan-Meier fraction still Unhappy vs days."""
    order = np.argsort(days)
    days, event = days[order], event[order]
    t_u = np.unique(days[event])
    s, surv = 1.0, []
    for t in t_u:
        at_risk = (days >= t).sum()
        d = ((days == t) & event).sum()
        s *= 1 - d / at_risk
        surv.append(s)
    return np.concatenate([[0], t_u]), np.concatenate([[1.0], surv])


def pct(a, b) -> str:
    return f"{100 * a / b:.0f}% ({a}/{b})" if b else "–"


def stacked(ax, table: pd.DataFrame, title: str) -> None:
    frac = table.div(table.sum(axis=1), axis=0)
    left = np.zeros(len(frac))
    for lab, col in OUTCOMES:
        v = frac.get(lab, pd.Series(0, index=frac.index)).to_numpy()
        ax.barh(range(len(frac)), v, left=left, color=col, label=lab, edgecolor="white")
        for i, (x, w) in enumerate(zip(left, v)):
            if w > 0.06:
                ax.text(x + w / 2, i, f"{100 * w:.0f}", ha="center", va="center", fontsize=9,
                        color="white" if lab in ("Completed, loadable", "Graveyard") else "black")
        left += v
    ax.set_yticks(range(len(frac)), [f"{i} (n={n})" for i, n in table.sum(axis=1).items()])
    ax.invert_yaxis()
    ax.set_xlim(0, 1)
    ax.set_xlabel("Fraction of modules (current outcome)")
    ax.set_title(title)


POST_FC_GROUPS = {"Final Cold", "After Final Cold"}
BULK_MIN = 15          # Unhappy entries by one cluster on one day = bulk move
TOGGLE_DAYS = 1        # returns within a day = bookkeeping toggles
E_STAGES = ["INITIAL_WARM", "POST_PARYLENE_WARM", "FINAL_WARM", "FINAL_COLD"]
LATE_DAYS = 90


def return_cif(ep: pd.DataFrame, T: float) -> tuple[float, int]:
    """P(episode eventually returns | still open T days after the Unhappy), Aalen-Johansen:
    returned = event, Graveyard / not considered = competing event, still Unhappy = censored."""
    g = ep[ep["days_to_next"] >= T]
    if len(g) < 10:
        return np.nan, len(g)
    t = g["days_to_next"].to_numpy()
    kind = np.where(g["result"] == "Returned", 1, np.where(g["result"] == "Still Unhappy", 0, 2))
    surv, cif = 1.0, 0.0
    for u in np.unique(t[kind > 0]):
        n = (t >= u).sum()
        d1 = ((t == u) & (kind == 1)).sum()
        d2 = ((t == u) & (kind == 2)).sum()
        cif += surv * d1 / n
        surv *= 1 - (d1 + d2) / n
    return cif, len(g)


def loadable_share(outcomes: pd.Series) -> tuple[float, int]:
    comp = outcomes[outcomes.str.startswith("Completed")]
    return ((comp == "Completed, loadable").mean() if len(comp) else np.nan), len(comp)


def follow_up(quads, denom, ep, first, data_date) -> list[str]:
    """Round-2 checks after the first validation (2026-12-13)."""
    L = ["# Follow-up checks", ""]
    first = first.copy()
    first["when"] = np.where(first["origin_group"].isin(POST_FC_GROUPS), "At / after Final Cold",
                             "Before Final Cold")

    # 1. two populations
    rows = {}
    for w, g in first.groupby("when"):
        sh, nc = loadable_share(g["outcome"])
        rows[w] = {"modules": len(g), "returned": f"{(g['result'] == 'Returned').mean():.0%}",
                   "still Unhappy": int((g["result"] == "Still Unhappy").sum()),
                   "loadable / completed": f"{sh:.0%} (n={nc})"}
    sh, nc = loadable_share(quads.loc[~quads["had_unhappy"], "outcome"])
    rows["Never Unhappy"] = {"modules": int((~quads["had_unhappy"]).sum()), "loadable / completed": f"{sh:.0%} (n={nc})"}
    L += ["## Before vs at/after Final Cold (first episode)", "", pd.DataFrame(rows).T.fillna("").to_markdown(), ""]

    # 2. within-cluster comparison of completed modules
    q = quads[quads["outcome"].str.startswith("Completed")].copy()
    q["loadable"] = q["outcome"] == "Completed, loadable"
    t = q.groupby(["cluster", "had_unhappy"])["loadable"].agg(["mean", "size"]).unstack()
    t = t[(t[("size", True)] >= 10)]
    tab = pd.DataFrame({"never Unhappy": t[("mean", False)].map("{:.0%}".format),
                        "ever Unhappy": t[("mean", True)].map("{:.0%}".format),
                        "n ever (completed)": t[("size", True)].astype(int)})
    w = q[q["had_unhappy"]]["cluster"].value_counts(normalize=True)
    never_rate = q[~q["had_unhappy"]].groupby("cluster")["loadable"].mean()
    rew = (w * never_rate.reindex(w.index)).sum() / w[never_rate.reindex(w.index).notna()].sum()
    L += ["## Loadable share of completed quads, within cluster (clusters with >= 10 ever-Unhappy completed)", "",
          tab.to_markdown(), "",
          f"- Never-Unhappy rate reweighted to the ever-Unhappy cluster mix: {rew:.0%}, vs ever-Unhappy "
          f"{q[q['had_unhappy']]['loadable'].mean():.0%}.",
          f"- Over the whole yield denominator (incl. Unhappy / Graveyard / stuck as failed): ever-Unhappy "
          f"{denom[denom['MODULE.serialNumber'].isin(first.index)][LOADABLE_COL].eq(1).mean():.0%}, never "
          f"{denom[~denom['MODULE.serialNumber'].isin(first.index)][LOADABLE_COL].eq(1).mean():.0%}.", ""]

    # 3. bulk days and toggles
    day = ep["t_unhappy"].dt.strftime("%Y-%m-%d")
    per = ep.groupby([day, "cluster"]).size()
    bulk = per[per >= BULK_MIN]
    ep_bulk = pd.Series(list(zip(day, ep["cluster"]))).isin(bulk.index).to_numpy()
    first_bulk = set(ep.loc[ep_bulk & (ep["episode"] == 0), "serial"])
    L += [f"## Bulk moves (>= {BULK_MIN} Unhappy entries by one cluster on one day)", "",
          bulk.rename("entries").to_frame().to_markdown(), ""]
    nb = first[~first.index.isin(first_bulk)]
    tog = (first["result"] == "Returned") & (first["days_to_next"] < TOGGLE_DAYS)
    L += [f"- Without bulk-move first episodes ({len(first_bulk)} modules): returned "
          f"{(nb['result'] == 'Returned').mean():.0%}, loadable / completed {loadable_share(nb['outcome'])[0]:.0%}.",
          f"- First episodes returned within {TOGGLE_DAYS} d (bookkeeping toggles): {int(tog.sum())} "
          f"({tog.sum() / (first['result'] == 'Returned').sum():.0%} of returns).", ""]
    rt = first[(first["result"] == "Returned") & ~tog]
    rows = {k: dict(zip(["loadable / completed", "n completed"], loadable_share(g["outcome"]))) | {"n": len(g)}
            for k, g in rt.groupby("return_type")}
    L += ["## Return type, toggles removed", "", pd.DataFrame(rows).T.to_markdown(floatfmt=".2f"), ""]
    rt = rt.assign(when=first.loc[rt.index, "when"])
    wt = rt.groupby(["when", "return_type"])["outcome"].apply(
        lambda g: "{:.0%} (n={})".format(*loadable_share(g)) if loadable_share(g)[1] else "–").unstack()
    L += ["Loadable / completed by return type within each population (toggles removed):", "", wt.to_markdown(), ""]

    # 4. chance of return given still open, and expected yield effect
    Ts = [0, 30, 60, 90, 120, 180, 270, 365]
    cif = {T: return_cif(ep, T) for T in Ts}
    L += ["## P(episode eventually returns | still open after T days)  (all episodes, Aalen-Johansen)", "",
          pd.DataFrame({"P(return)": {T: f"{c:.0%}" if pd.notna(c) else "–" for T, (c, n) in cif.items()},
                        "episodes open at T": {T: n for T, (c, n) in cif.items()}}).T.to_markdown(), ""]
    ep = ep.assign(when=np.where(ep["origin_group"].isin(POST_FC_GROUPS), "post", "pre"), bulk=ep_bulk)
    ret_ep = ep[(ep["result"] == "Returned")]
    resolved = ret_ep[ret_ep["outcome"] != "In pipeline"]
    share = {}
    for w in ("pre", "post"):
        g = resolved[(resolved["when"] == w) & (resolved["days_to_next"] >= LATE_DAYS)]
        share[w] = ((g["outcome"] == "Completed, loadable").mean(), len(g))
    cur = ep[ep["result"] == "Still Unhappy"]
    nb = ep[~ep["bulk"]]
    p_model = np.nan_to_num(np.array([return_cif(nb, a)[0] for a in cur["days_to_next"]]), nan=0.0)
    p_floor = np.array([((ep["days_to_next"] >= a) & (ep["result"] == "Returned")).sum()
                        / max((ep["days_to_next"] >= a).sum(), 1) for a in cur["days_to_next"]])
    sh = cur["when"].map(lambda w: share[w][0]).to_numpy()
    lo, hi = (p_floor * sh).sum(), (p_model * sh).sum()
    y0 = denom[LOADABLE_COL].eq(1).mean()
    bulk = ep[ep["bulk"]]
    L += [f"- Bulk-move episodes: {len(bulk)}, returned so far {(bulk['result'] == 'Returned').mean():.0%}, "
          f"still Unhappy {(bulk['result'] == 'Still Unhappy').sum()}.",
          f"- Loadable share of returns after >= {LATE_DAYS} d with a known outcome (Unhappy / Graveyard again "
          f"count as failed; still in the pipeline excluded): before Final Cold {share['pre'][0]:.0%} "
          f"(n={share['pre'][1]}), at/after Final Cold {share['post'][0]:.0%} (n={share['post'][1]}).",
          f"- Current Unhappy episodes: {len(cur)} ({(cur['when'] == 'pre').mean():.0%} before Final Cold).",
          f"- Expected eventually loadable among them, each weighted by its population's share: "
          f"{lo:.0f} quads (floor: only returns seen so far) to {hi:.0f} quads (Aalen-Johansen fitted on "
          f"non-bulk episodes, so the bulk move does not predict itself), i.e. +{100 * lo / len(denom):.1f} to "
          f"+{100 * hi / len(denom):.1f} points on the current loadable yield {100 * y0:.1f}% "
          f"(denominator {len(denom)}).",
          "- Returned modules leave the yield denominator until they complete again, so the yield can rise "
          "temporarily before settling.", ""]

    # 4b. cluster practice
    q = quads.groupby("cluster").agg(quads=("had_unhappy", "size"), ever=("had_unhappy", "sum"))
    f = first[~first.index.isin(first_bulk)]
    old = first[(data_date - first["t_unhappy"]).dt.days >= 270]
    prac = pd.DataFrame({
        "quads": q["quads"],
        "ever Unhappy": (q["ever"] / q["quads"]).map("{:.1%}".format),
        "returned within 90 d (non-bulk 1st ep.)": f.groupby("cluster").apply(
            lambda g: ((g["result"] == "Returned") & (g["days_to_next"] < 90)).mean(), include_groups=False),
        "1st ep. >= 270 d old": old.groupby("cluster").size(),
        "of those returned": old.groupby("cluster")["result"].apply(lambda s: (s == "Returned").mean()),
        "of those to Graveyard": old.groupby("cluster")["result"].apply(lambda s: (s == "Graveyard").mean()),
    }).fillna(0)
    for c in ["returned within 90 d (non-bulk 1st ep.)", "of those returned", "of those to Graveyard"]:
        prac[c] = prac[c].map("{:.0%}".format)
    L += ["## Cluster practice", "", prac.to_markdown(), "",
          "- Sites differ in how often they use Unhappy at all and how fast modules leave it, also for episodes "
          "old enough to be resolved: these are differences in practice, not only censoring.", ""]

    # 5. retested at the same electrical stage or not
    cols = ["MODULE.serialNumber"] + [f"MODULE.MODULE/{s}.E_SUMMARY.date" for s in E_STAGES]
    d = pd.read_parquet(PARQUET, columns=cols).drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    r = first[(first["result"] == "Returned") & first["origin"].str.replace("MODULE/", "").isin(E_STAGES)].copy()
    def retested(sn, origin, t):
        if sn not in d.index:
            return False
        x = pd.to_datetime(d.at[sn, f"MODULE.MODULE/{origin.split('/')[1]}.E_SUMMARY.date"], utc=True,
                           errors="coerce")
        return bool(pd.notna(x) and x > t + pd.Timedelta(hours=12))
    r["new_test"] = [retested(sn, o, t) for sn, o, t in zip(r.index, r["origin"], r["t_unhappy"])]
    rows = {("New test at that stage" if k else "No new test at that stage"):
            dict(zip(["loadable / completed", "n completed"], loadable_share(g["outcome"]))) | {"n": len(g)}
            for k, g in r.groupby("new_test")}
    L += ["## First episodes from an electrical test stage that returned: new test at that stage or not", "",
          pd.DataFrame(rows).T.to_markdown(floatfmt=".2f"), "",
          "- Not causal: a test at a stage is only recorded once the module is back at that stage (failed "
          "retests leave no record), and without a new test the stored result is the one that triggered the "
          "Unhappy. This shows that the grade follows the latest test, not that retests cause recovery.",
          "- Software attribution: the failed attempt is not stored. A time-matched control (round-2 "
          "validator: recovered FC retests vs same-site modules with FW and FC within +-30 d) saw a changed "
          "YARR version 16 times vs 5.0 expected and a changed analysis version 14 vs 13.6: suggestive for YARR "
          "only, to follow up as backlog item C6b.", ""]

    fig, ax = plt.subplots(figsize=(8, 5), constrained_layout=True)
    T2 = np.arange(0, 400, 10)
    vals = [return_cif(ep, T)[0] for T in T2]
    ax.plot(T2, vals, marker="o", ms=3)
    ax.set_ylim(0, 1)
    ax.set_xlabel("Days already in Unhappy")
    ax.set_ylabel("P(eventually returns to the pipeline)")
    ax.set_title("Chance an open Unhappy episode still returns (Aalen-Johansen, Graveyard competing)")
    add_source_note(fig)
    fig.savefig(OUTPUT / "retest_recovery_conditional_return.png", dpi=200, bbox_inches="tight")
    plt.close(fig)
    return L


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-age-days", type=int, default=180,
                    help="'mature' cohort: first Unhappy at least this many days before the data date")
    args = ap.parse_args()

    denom, quads = load_quads()
    quads = quads.copy()
    quads["cluster"] = quads["MODULE.cluster_code"].map(lambda c: SHORT.get(c, c))
    quads["outcome"] = [module_outcome(s, bool(l == 1), bool(k)) for s, l, k in
                        zip(quads["MODULE.currentStage_code"], quads[LOADABLE_COL], quads[STUCK_COL])]
    ep = episodes(quads)
    data_date = pd.Timestamp(max(t for st in quads["MODULE.stages"] if st is not None
                                 and not isinstance(st, float) for t in [st[-1]["dateTime"]]))
    ep["days_to_next"] = (ep["t_next"].fillna(data_date) - ep["t_unhappy"]).dt.total_seconds() / 86400
    ep = ep.merge(quads[["MODULE.serialNumber", "cluster", "outcome"]],
                  left_on="serial", right_on="MODULE.serialNumber", how="left").drop(columns="MODULE.serialNumber")
    ep.to_csv(OUTPUT / "retest_recovery_episodes.csv", index=False)

    first = ep[ep["episode"] == 0].set_index("serial")
    n_ep = ep.groupby("serial").size()
    quads["had_unhappy"] = quads["MODULE.serialNumber"].isin(first.index)
    mature = first[first["t_unhappy"] < data_date - pd.Timedelta(days=args.min_age_days)]

    lines = [f"# What happens after Unhappy (production quads, data {data_date_str(PARQUET)})", ""]
    N = len(quads)
    U = quads["had_unhappy"].sum()
    lines += [f"- Quads: {N}; ever moved to Unhappy: {pct(U, N)}; episodes: {len(ep)}, "
              f"modules with 2+ episodes: {(n_ep > 1).sum()}.",
              f"- Episode results: " + ", ".join(f"{k} {v}" for k, v in ep['result'].value_counts().items()),
              f"- Return type of returned episodes: "
              + ", ".join(f"{k} {v}" for k, v in ep['return_type'].value_counts().items()),
              ""]

    # outcome comparison: modules with / without an Unhappy episode
    def outcome_row(s: pd.Series) -> dict:
        c = s.value_counts()
        comp = c.get("Completed, loadable", 0) + c.get("Completed, not loadable", 0)
        return {**{lab: c.get(lab, 0) for lab, _ in OUTCOMES}, "n": len(s),
                "loadable / completed": pct(c.get("Completed, loadable", 0), comp)}
    tab = pd.DataFrame({
        "Never Unhappy": outcome_row(quads.loc[~quads["had_unhappy"], "outcome"]),
        "Ever Unhappy": outcome_row(quads.loc[quads["had_unhappy"], "outcome"]),
        f"Ever Unhappy, first episode > {args.min_age_days} d ago": outcome_row(mature["outcome"]),
    }).T
    lines += ["## Current outcome", "", tab.to_markdown(), ""]

    loadable_via_u = ((quads["outcome"] == "Completed, loadable") & quads["had_unhappy"]).sum()
    loadable_all = (quads["outcome"] == "Completed, loadable").sum()
    lines += [f"- Loadable modules that went through Unhappy at least once: {pct(loadable_via_u, loadable_all)}.",
              ""]

    by_origin = pd.crosstab(first["origin_group"], first["outcome"]).reindex(
        [o for o in ORIGIN_ORDER if o in set(first["origin_group"])] + (["Other"] if "Other" in set(first["origin_group"]) else []))
    by_ret = pd.crosstab(first["return_type"].fillna(first["result"]), first["outcome"])
    lines += ["## By origin of the first Unhappy (module counts)", "", by_origin.to_markdown(), "",
              "## By what happened next (first episode)", "", by_ret.to_markdown(), ""]

    # clusters
    cl = quads.groupby("cluster").agg(quads=("had_unhappy", "size"), ever_unhappy=("had_unhappy", "sum"))
    fc = first.groupby("cluster")
    cl["episode rate"] = (cl["ever_unhappy"] / cl["quads"]).map("{:.1%}".format)
    cl["returned (1st ep.)"] = fc["result"].apply(lambda s: (s == "Returned").mean()).map("{:.0%}".format)
    left = first[first["result"] != "Still Unhappy"]
    cl["median days to leave Unhappy"] = left.groupby("cluster")["days_to_next"].median().round(0)
    cl["still Unhappy (1st ep.)"] = (first["result"] == "Still Unhappy").groupby(first["cluster"]).sum()
    cl["median age of those (d)"] = first.loc[first["result"] == "Still Unhappy"] \
        .groupby("cluster")["days_to_next"].median().round(0)
    oc = pd.crosstab(first["cluster"], first["outcome"])
    cl = cl.join(oc).fillna(0)
    lines += ["## By cluster (first episode; outcome = module's current outcome)", "", cl.to_markdown(), ""]

    # repeat episodes
    rep = ep.groupby(ep["episode"].clip(upper=2).map({0: "1st", 1: "2nd", 2: "3rd+"}))["result"] \
        .value_counts().unstack(fill_value=0)
    lines += ["## Result by episode number", "", rep.to_markdown(), ""]

    # time
    ret = ep["result"] != "Still Unhappy"
    q = ep.loc[ret, "days_to_next"].quantile([.25, .5, .75]).round(0).tolist()
    lines += [f"- Days from Unhappy to leaving it (left episodes): quartiles {q}.", ""]
    lines += follow_up(quads, denom, ep, first, data_date)
    (OUTPUT / "retest_recovery.md").write_text("\n".join(lines))
    print("\n".join(lines))

    # ---- figures
    plt.rcParams.update({"font.size": 11})
    fig, axes = plt.subplots(1, 2, figsize=(16, 6), constrained_layout=True)
    stacked(axes[0], by_origin, "Outcome by stage before the first Unhappy")
    order = ["Same stage (retest)", "Earlier stage (rework)", "Later stage", "Still Unhappy", "Graveyard"]
    stacked(axes[1], by_ret.reindex([o for o in order if o in by_ret.index]
                                    + [o for o in by_ret.index if o not in order]),
            "Outcome by what happened after the first Unhappy")
    axes[1].legend(loc="lower center", bbox_to_anchor=(-0.15, -0.28), ncol=5, frameon=False)
    fig.suptitle(f"Production quads moved to Unhappy at least once (n={len(first)}): current outcome",
                 fontsize=14)
    add_source_note(fig)
    fig.savefig(OUTPUT / "retest_recovery_outcomes.png", dpi=200, bbox_inches="tight")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(11, 6), constrained_layout=True)
    oc_all = pd.crosstab(first["cluster"], first["outcome"])
    oc_all = oc_all.loc[oc_all.sum(axis=1) >= 10]
    rate = (cl.loc[oc_all.index, "ever_unhappy"] / cl.loc[oc_all.index, "quads"])
    oc_all = oc_all.loc[rate.sort_values(ascending=False).index]
    oc_all.index = [f"{c}  ({100 * rate[c]:.0f}% of {int(cl.loc[c, 'quads'])} quads ever Unhappy)"
                    for c in oc_all.index]
    stacked(ax, oc_all, "Per cluster: current outcome of quads moved to Unhappy (clusters with >= 10)")
    ax.legend(loc="lower center", bbox_to_anchor=(0.4, -0.25), ncol=5, frameon=False)
    add_source_note(fig)
    fig.savefig(OUTPUT / "retest_recovery_clusters.png", dpi=200, bbox_inches="tight")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 5.5), constrained_layout=True)
    for grp in ORIGIN_ORDER[:-1]:
        g = ep[ep["origin_group"] == grp]
        if len(g) < 20:
            continue
        t, s = km_curve(g["days_to_next"].to_numpy(), (g["result"] != "Still Unhappy").to_numpy())
        ax.step(t, s, where="post", label=f"{grp} (n={len(g)})")
    ax.set_xlim(0, 365)
    ax.set_ylim(0, 1)
    ax.set_xlabel("Days since moved to Unhappy")
    ax.set_ylabel("Fraction still Unhappy (Kaplan-Meier)")
    ax.set_title("Time in Unhappy, all episodes, by stage before Unhappy")
    ax.legend(frameon=False)
    add_source_note(fig)
    fig.savefig(OUTPUT / "retest_recovery_time.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    main()
