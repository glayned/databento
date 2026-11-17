"""Download and sanity-check the 2010–2022 Databento NG BBO archive."""
from __future__ import annotations

import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import databento as db
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq


OUT = Path("/home/ubuntu/data/databento2")
BUDGET = 6.0
DATASET = "GLBX.MDP3"
NAME = "ng_bbo1m_v0_2010_2022"
SCHEMA = "bbo-1m"
SYMBOLS = ["NG.v.0"]
START = "2010-06-06"
END = "2023-01-01"
STYPE_IN = "continuous"
CHUNK_ROWS = 100_000
MIN_AVAILABLE_KIB = 600 * 1024
NAN_COLUMNS = (
    "bid_px_00",
    "ask_px_00",
    "bid_sz_00",
    "ask_sz_00",
    "bid_ct_00",
    "ask_ct_00",
)

DBN_PATH = OUT / f"{NAME}.dbn.zst"
PARQUET_PATH = OUT / f"{NAME}.parquet"
LOG_PATH = OUT / f"{NAME}.log"


def log(message: str) -> None:
    line = f"{datetime.now(timezone.utc).isoformat()} {message}"
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    print(line, flush=True)


def wait_for_memory() -> None:
    while True:
        available_kib = None
        with open("/proc/meminfo", encoding="ascii") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    available_kib = int(line.split()[1])
                    break
        if available_kib is None:
            raise RuntimeError("MemAvailable is unavailable; refusing to continue")
        if available_kib >= MIN_AVAILABLE_KIB:
            return
        log(
            "PAUSE low memory: "
            f"{available_kib / 1024:.0f} MiB available; "
            f"waiting for {MIN_AVAILABLE_KIB / 1024:.0f} MiB"
        )
        time.sleep(30)


def record_frame(frame: pd.DataFrame, stats: dict) -> None:
    rows = len(frame)
    if not rows:
        return
    timestamp_values = frame["ts_event"] if "ts_event" in frame.columns else frame.index
    timestamps = pd.DatetimeIndex(pd.to_datetime(timestamp_values, utc=True))
    min_ts = timestamps.min()
    max_ts = timestamps.max()
    stats["rows"] += rows
    stats["min_ts"] = min(min_ts, stats["min_ts"]) if stats["min_ts"] else min_ts
    stats["max_ts"] = max(max_ts, stats["max_ts"]) if stats["max_ts"] else max_ts
    missing_timestamps = timestamps.isna()
    stats["missing_timestamps"] += int(missing_timestamps.sum())
    stats["years"].update(timestamps[~missing_timestamps].year)

    missing = [column for column in NAN_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"Missing expected BBO columns: {', '.join(missing)}")
    for column in NAN_COLUMNS:
        stats["nan"][column] += int(frame[column].isna().sum())

    valid = frame["bid_px_00"].notna() & frame["ask_px_00"].notna()
    stats["valid_quotes"] += int(valid.sum())
    stats["bid_lt_ask"] += int(
        (frame.loc[valid, "bid_px_00"] < frame.loc[valid, "ask_px_00"]).sum()
    )


def write_parquet_and_stats() -> dict:
    store = db.DBNStore.from_file(DBN_PATH)
    frames = store.to_df(count=CHUNK_ROWS)
    stats = {
        "rows": 0,
        "min_ts": None,
        "max_ts": None,
        "years": Counter(),
        "missing_timestamps": 0,
        "nan": Counter(),
        "valid_quotes": 0,
        "bid_lt_ask": 0,
    }
    tmp_path = PARQUET_PATH.with_suffix(PARQUET_PATH.suffix + ".part")
    writer = None
    try:
        for frame in frames:
            wait_for_memory()
            table = pa.Table.from_pandas(frame, preserve_index=True)
            if writer is None:
                writer = pq.ParquetWriter(tmp_path, table.schema)
            writer.write_table(table)
            record_frame(frame, stats)
    finally:
        if writer is not None:
            writer.close()
    if stats["rows"] == 0:
        raise RuntimeError("Databento returned no BBO rows")
    os.replace(tmp_path, PARQUET_PATH)
    return stats


def read_parquet_stats() -> dict:
    parquet_file = pq.ParquetFile(PARQUET_PATH)
    stats = {
        "rows": 0,
        "min_ts": None,
        "max_ts": None,
        "years": Counter(),
        "missing_timestamps": 0,
        "nan": Counter(),
        "valid_quotes": 0,
        "bid_lt_ask": 0,
    }
    for batch in parquet_file.iter_batches(batch_size=CHUNK_ROWS):
        wait_for_memory()
        record_frame(batch.to_pandas(), stats)
    if stats["rows"] == 0:
        raise RuntimeError("Parquet file contains no BBO rows")
    return stats


def download_if_needed(client: db.Historical) -> float | None:
    if DBN_PATH.exists():
        log(f"raw archive already present: {DBN_PATH.name}")
        return None
    wait_for_memory()
    try:
        cost = client.metadata.get_cost(
            dataset=DATASET,
            symbols=SYMBOLS,
            schema=SCHEMA,
            stype_in=STYPE_IN,
            start=START,
            end=END,
        )
    except Exception as exc:
        raise RuntimeError(
            f"Databento cost check failed ({type(exc).__name__}); download aborted"
        ) from None
    log(f"cost check: ${cost:.2f}; hard budget: ${BUDGET:.2f}")
    if cost > BUDGET:
        raise RuntimeError(
            f"quoted cost ${cost:.2f} exceeds hard budget ${BUDGET:.2f}; download aborted"
        )
    tmp_path = DBN_PATH.with_suffix(DBN_PATH.suffix + ".part")
    try:
        client.timeseries.get_range(
            dataset=DATASET,
            symbols=SYMBOLS,
            schema=SCHEMA,
            stype_in=STYPE_IN,
            start=START,
            end=END,
            path=tmp_path,
        )
    except Exception as exc:
        raise RuntimeError(
            f"Databento download failed ({type(exc).__name__}); partial file retained"
        ) from None
    if not tmp_path.is_file() or tmp_path.stat().st_size == 0:
        raise RuntimeError("Databento produced an empty partial archive")
    os.replace(tmp_path, DBN_PATH)
    log(f"download complete: {DBN_PATH.name} ({DBN_PATH.stat().st_size} bytes)")
    return cost


def previous_request_cost() -> float | None:
    if not LOG_PATH.exists():
        return None
    for line in LOG_PATH.read_text(encoding="utf-8").splitlines():
        if "actual request cost:" in line:
            match = re.search(r"actual request cost: \$([0-9]+(?:\.[0-9]+)?)", line)
            if match:
                return float(match.group(1))
    return None


def main() -> int:
    if not os.environ.get("DATABENTO_API_KEY"):
        log("DATABENTO_API_KEY is missing; download aborted")
        return 2
    if not OUT.is_dir():
        raise FileNotFoundError(f"output directory does not exist: {OUT}")

    prior_cost = previous_request_cost()
    LOG_PATH.write_text("", encoding="utf-8")
    client = db.Historical(os.environ["DATABENTO_API_KEY"])
    try:
        cost = download_if_needed(client)
        if not PARQUET_PATH.exists():
            stats = write_parquet_and_stats()
            log(f"parquet complete: {PARQUET_PATH.name} ({PARQUET_PATH.stat().st_size} bytes)")
        else:
            stats = read_parquet_stats()
            log(f"parquet already present: {PARQUET_PATH.name}")
    except Exception as exc:
        log(f"ERROR {type(exc).__name__}: {exc}")
        return 1

    if cost is not None:
        log(f"actual request cost: ${cost:.2f}")
    elif prior_cost is not None:
        log(
            f"actual request cost: ${prior_cost:.2f} "
            "(original download; no new request on this run)"
        )
    log(f"rows: {stats['rows']:,}")
    log(f"timestamp range UTC: {stats['min_ts']} .. {stats['max_ts']}")
    log(
        f"missing ts_event: {stats['missing_timestamps']:,}/{stats['rows']:,} "
        f"({stats['missing_timestamps'] / stats['rows']:.6%})"
    )
    for year in sorted(stats["years"]):
        log(f"rows in {year}: {stats['years'][year]:,}")
    total = stats["rows"]
    valid = stats["valid_quotes"]
    log(
        "bid_px_00 < ask_px_00: "
        f"{stats['bid_lt_ask']:,}/{total:,} rows "
        f"({stats['bid_lt_ask'] / total:.6%}); "
        f"{stats['bid_lt_ask']:,}/{valid:,} non-NaN quote rows "
        f"({stats['bid_lt_ask'] / valid:.6%})"
        if valid
        else "bid_px_00 < ask_px_00: no non-NaN quote rows"
    )
    for column in NAN_COLUMNS:
        count = stats["nan"][column]
        log(f"NaN share {column}: {count:,}/{total:,} ({count / total:.6%})")
    log(f"sanity log: {LOG_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
