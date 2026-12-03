"""Fetch German public power data from Energy-Charts and store one Parquet file per day.

Files go to <DATA_ROOT>/public_power/YYYY-MM-DD.parquet, where DATA_ROOT is a local
path (default ./data) or a Cloud Storage bucket (gs://my-bucket).

Usage:
  python -m energy_pipeline.ingest                        # yesterday
  python -m energy_pipeline.ingest 2026-11-01 2026-11-27  # date range; existing days are skipped

Data: Energy-Charts (Fraunhofer ISE), https://api.energy-charts.info, licence CC BY 4.0.
"""

import os
import sys
from datetime import UTC, date, datetime, timedelta

import pyarrow as pa
import pyarrow.fs as pafs
import pyarrow.parquet as pq
import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

API_URL = "https://api.energy-charts.info/public_power"

SCHEMA = pa.schema(
    [
        ("timestamp", pa.timestamp("s", tz="UTC")),
        ("production_type", pa.string()),
        ("value", pa.float64()),  # MW, or % for the "share" series
    ]
)


def data_dir() -> tuple[pafs.FileSystem, str]:
    """Filesystem and directory of the Parquet files (local disk or gs://)."""
    root = os.environ.get("DATA_ROOT", "./data")
    if "://" not in root:
        root = os.path.abspath(root)
    fs, path = pafs.FileSystem.from_uri(root)
    return fs, f"{path.rstrip('/')}/public_power"


def fetch(day: date) -> dict:
    # The API is rate-limited: retry 429/5xx with backoff, honouring Retry-After.
    session = requests.Session()
    retry = Retry(total=5, backoff_factor=5, status_forcelist=[429, 500, 502, 503, 504])
    session.mount("https://", HTTPAdapter(max_retries=retry))
    params = {"country": "de", "start": day.isoformat(), "end": day.isoformat()}
    resp = session.get(API_URL, params=params, timeout=60)
    resp.raise_for_status()
    return resp.json()


def to_table(payload: dict) -> pa.Table:
    """Wide API response -> long table (timestamp, production_type, value)."""
    times = [datetime.fromtimestamp(s, tz=UTC) for s in payload["unix_seconds"]]
    cols = {"timestamp": [], "production_type": [], "value": []}
    for series in payload["production_types"]:
        if len(series["data"]) != len(times):
            raise ValueError(f"series {series['name']!r} has the wrong length")
        cols["timestamp"] += times
        cols["production_type"] += [series["name"]] * len(times)
        cols["value"] += series["data"]
    return pa.table(cols, schema=SCHEMA)


def ingest(day: date) -> None:
    fs, path = data_dir()
    fs.create_dir(path, recursive=True)
    table = to_table(fetch(day))
    pq.write_table(table, f"{path}/{day.isoformat()}.parquet", filesystem=fs)
    print(f"[{day}] wrote {table.num_rows} rows")


def main(argv: list[str]) -> None:
    if argv:
        start = date.fromisoformat(argv[0])
        end = date.fromisoformat(argv[-1])
    else:
        start = end = date.today() - timedelta(days=1)
    fs, path = data_dir()
    for i in range((end - start).days + 1):
        day = start + timedelta(days=i)
        if fs.get_file_info(f"{path}/{day.isoformat()}.parquet").type != pafs.FileType.NotFound:
            print(f"[{day}] already there, skipping")
            continue
        ingest(day)


if __name__ == "__main__":
    main(sys.argv[1:])
