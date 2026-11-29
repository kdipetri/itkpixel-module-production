"""File loading helpers."""

import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import pyarrow.parquet as pq

from itkprod.paths import METADATA


@lru_cache(maxsize=None)
def load_json(json_filename):
    """Load a JSON file (cached). Relative paths are resolved against the repo root,
    so both 'metadata/foo.json' and absolute paths work."""
    path = Path(json_filename)
    if not path.is_absolute():
        path = METADATA.parent / path
    with path.open("r") as f:
        return json.load(f)


def parquet_to_df(pq_filename, columns=None):
    """Read a parquet export; return (DataFrame, export date from the schema 'timestamp')."""
    table = pq.read_table(Path(pq_filename), columns=columns)
    df_date = datetime.fromisoformat(
        table.schema.metadata[b'timestamp'].decode('utf-8')
    ).date()
    return table.to_pandas(), df_date
