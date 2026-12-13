"""Anonymised operator data: who ran a test or signed off a stage, as stable IDs (``OP-3fa29c``).

The only way analysis code (and the analysis agents) should touch operators. Names and user IDs are hashed as
soon as they're read and never returned. The ID is HMAC-SHA256(key, user identity) cut to 6 hex digits, so the same
person keeps the same ID across exports and runs. The key lives in ``~/.config/itkprod/operator_salt``, outside git,
on the backed-up /home, and is created on first use. Losing it changes every ID, so don't delete it.

    from itkprod.operators import test_operators, signoff_operators, home_sites
    t = test_operators()            # serial, component, stage, test, date, institution, instrument, operator
    s = signoff_operators()         # serial, component, stage, dateTime, operator
    h = home_sites(t)               # operator -> main institution, share of records there, n records
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from itkprod.paths import DATA

SALT_FILE = Path(os.environ.get("ITKPROD_OPERATOR_SALT", Path.home() / ".config/itkprod/operator_salt"))
EXPORT = DATA / "df_pixel_modules_expanded_with_qc.parquet"

# Columns that identify a person. Anything matching is dropped by drop_pii() and never returned.
# Case-sensitive on purpose: the export spells them exactly like this, and the helper's own lower-case "operator"
# column (anonymous IDs) must not match.
PII_PATTERN = re.compile(
    r"(user_(firstName|middleName|lastName|id|userIdentity)$|[Uu]serIdentity$|OPERATO[RP](_IDENTITY)?$"
    r"|_OPERATOR$)")

_key: bytes | None = None


def _salt() -> bytes:
    global _key
    if _key is None:
        if not SALT_FILE.exists():
            SALT_FILE.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(SALT_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_hex(32))
        _key = SALT_FILE.read_text().strip().encode()
    return _key


def anon_id(identity) -> str | None:
    """Stable anonymous operator ID for a user identity (None for missing values)."""
    if identity is None or (isinstance(identity, float) and pd.isna(identity)):
        return None
    s = str(identity).strip()
    if not s or s.lower() in ("none", "nan"):
        return None
    return "OP-" + hmac.new(_salt(), s.encode(), hashlib.sha256).hexdigest()[:6]


def drop_pii(df: pd.DataFrame) -> pd.DataFrame:
    """Drop every column that identifies a person."""
    return df.drop(columns=[c for c in df.columns if PII_PATTERN.search(c)])


def _test_bases(names: list[str]) -> list[str]:
    """Test-record column prefixes that carry an operator identity, e.g. 'MODULE.MODULE/FINAL_COLD.IV_MEASURE.'."""
    return [c[: -len("user_userIdentity")] for c in names if c.endswith(".user_userIdentity")]


def test_operators(parquet: str | Path = EXPORT, stages: list[str] | None = None) -> pd.DataFrame:
    """One row per test record with an operator.

    Columns: serial, component (MODULE, BARE_MODULE_0, PCB_0, ...), stage, test, date, institution, instrument,
    operator (anonymous ID). ``stages``: optional stage names to keep (e.g. ["FINAL_COLD", "FINAL_WARM"]).
    """
    names = pq.read_schema(parquet).names
    have = set(names)
    frames = []
    for base in _test_bases(names):
        comp, rest = base.split(".", 1)
        parts = [x for x in rest.rstrip(".").split(".") if x]
        if not parts:            # top-level component record: who registered the component
            stage, test = "REGISTRATION", "REGISTRATION"
        else:
            stage, test = parts[0].split("/", 1)[-1], parts[-1]
        if stages and stage not in stages:
            continue
        want = {"serial": "MODULE.serialNumber", "operator": base + "user_userIdentity",
                "date": base + "date", "institution": base + "institution_code", "instrument": base + "INSTRUMENT"}
        cols = {k: v for k, v in want.items() if v in have}
        d = pd.read_parquet(parquet, columns=list(dict.fromkeys(cols.values())))
        d = d.rename(columns={v: k for k, v in cols.items()}).dropna(subset=["operator"])
        if d.empty:
            continue
        d["operator"] = d["operator"].map(anon_id)
        d = d.dropna(subset=["operator"]).assign(component=comp, stage=stage, test=test)
        if comp != "MODULE" and "serial" not in cols:
            continue
        frames.append(d)
    out = pd.concat(frames, ignore_index=True)
    if "date" in out:
        out["date"] = pd.to_datetime(out["date"], utc=True, errors="coerce", format="mixed")
    for c in ("institution", "instrument"):
        if c not in out:
            out[c] = None
    return out[["serial", "component", "stage", "test", "date", "institution", "instrument", "operator"]]


def signoff_operators(parquet: str | Path = EXPORT, components: tuple[str, ...] = ("MODULE",)) -> pd.DataFrame:
    """One row per stage sign-off: serial, component, stage (code), dateTime, operator (anonymous ID)."""
    cols = ["MODULE.serialNumber"] + [f"{c}.stages" for c in components]
    d = pd.read_parquet(parquet, columns=cols)
    rows = []
    for comp in components:
        for sn, st in zip(d["MODULE.serialNumber"], d[f"{comp}.stages"]):
            if st is None or isinstance(st, float):
                continue
            for e in st:
                rows.append((sn, comp, e["code"], e["dateTime"], anon_id(e.get("userIdentity"))))
    out = pd.DataFrame(rows, columns=["serial", "component", "stage", "dateTime", "operator"])
    out["dateTime"] = pd.to_datetime(out["dateTime"], utc=True, errors="coerce", format="mixed")
    return out


def home_sites(test_ops: pd.DataFrame) -> pd.DataFrame:
    """Per operator: main institution, share of their test records there, number of records and institutions."""
    g = test_ops.dropna(subset=["institution"]).groupby("operator")["institution"]
    top = g.agg(lambda s: s.value_counts().index[0])
    share = g.agg(lambda s: s.value_counts(normalize=True).iloc[0])
    return pd.DataFrame({"home_site": top, "share_at_home": share.round(3),
                         "n_records": g.size(), "n_institutions": g.nunique()}).sort_values("n_records",
                                                                                            ascending=False)
