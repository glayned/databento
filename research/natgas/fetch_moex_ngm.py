"""Fetch full-lifetime NGM AlgoPack data and raw MOEX ISS 1-minute candles."""
from __future__ import annotations

import argparse
import csv
import math
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import requests


DATA_ROOT = Path("/home/ubuntu/data")
ALGOPACK_DIR = DATA_ROOT / "algopack"
MOEX_ISS_DIR = DATA_ROOT / "moex_iss"
CA_BUNDLE = ALGOPACK_DIR / "moex_ca_bundle.pem"
USER_CONTINUOUS = (
    DATA_ROOT / "MOEX_ISS" / "MOEX ISS" / "NG" / "moex_ng_1m_continuous.parquet"
)
ISS_BASE = "https://iss.moex.com/iss"
ISS_FUTURES_HISTORY = (
    f"{ISS_BASE}/history/engines/futures/markets/forts/securities"
)
ALGO_REPO = Path("/home/ubuntu/repos/algopack")
START_SCAN = date(2024, 11, 25)
KNOWN_LAUNCH = date(2024, 12, 2)
END_DATE = date(2026, 11, 13)
NG_WINDOW_START = date(2026, 7, 1)
NG_WINDOW_END = date(2026, 11, 13)
SAMPLE_STEP_DAYS = 14
MIN_AVAILABLE_KIB = 600 * 1024
CANDLE_PAGE_SIZE = 500

sys.path.insert(0, str(ALGO_REPO))
from research.futoi_history import COLUMNS as FUTOI_COLUMNS
from research.iss_client import APIM_BASE, IssClient
from research.obstats_history import COLUMNS as OBSTATS_COLUMNS
from research.tradestats_history import COLUMNS as TRADESTATS_COLUMNS


os.environ.setdefault("REQUESTS_CA_BUNDLE", str(CA_BUNDLE))
if not os.environ.get("MOEX_ALGOPACK_API_KEY"):
    token = os.environ.get("MOEX_ALGOPACK_TOKEN")
    if token:
        os.environ["MOEX_ALGOPACK_API_KEY"] = token

ISS_SESSION = requests.Session()
ISS_SESSION.verify = os.environ["REQUESTS_CA_BUNDLE"]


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
        print(
            f"PAUSE: {available_kib / 1024:.0f} MiB available; "
            f"waiting for {MIN_AVAILABLE_KIB / 1024:.0f} MiB",
            flush=True,
        )
        time.sleep(30)


def get_iss_json(url: str, params: dict) -> dict:
    last_error = "unknown"
    for attempt in range(5):
        wait_for_memory()
        try:
            response = ISS_SESSION.get(url, params=params, timeout=(10, 30))
            if response.status_code >= 500 or response.status_code == 429:
                raise requests.HTTPError(f"HTTP {response.status_code}")
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as exc:
            last_error = type(exc).__name__
            if attempt < 4:
                time.sleep(min(2**attempt, 16))
    raise RuntimeError(f"MOEX ISS request failed after retries ({last_error})")


def cursor_values(response: dict, block_name: str) -> tuple[int | None, int | None]:
    block = response.get(f"{block_name}.cursor") or {}
    columns = block.get("columns", [])
    rows = block.get("data", [])
    if not rows:
        return None, None
    row = dict(zip(columns, rows[0]))
    total = int(row["TOTAL"]) if row.get("TOTAL") is not None else None
    page_size = int(row["PAGESIZE"]) if row.get("PAGESIZE") is not None else None
    return total, page_size


def iter_iss_pages(url: str, block_name: str, params: dict):
    start = 0
    while True:
        response = get_iss_json(
            url, {**params, "iss.meta": "off", "start": start}
        )
        block = response.get(block_name) or {}
        columns = block.get("columns", [])
        rows = block.get("data", [])
        total, page_size = cursor_values(response, block_name)
        yield columns, rows
        if not rows:
            return
        if total is not None and start + len(rows) >= total:
            return
        if total is None and page_size is not None and len(rows) < page_size:
            return
        start += len(rows)


def iter_candle_pages(url: str, params: dict):
    start = 0
    while True:
        response = get_iss_json(
            url, {**params, "iss.meta": "off", "start": start}
        )
        block = response.get("candles") or {}
        columns = block.get("columns", [])
        rows = block.get("data", [])
        yield columns, rows
        if len(rows) < CANDLE_PAGE_SIZE:
            return
        start += CANDLE_PAGE_SIZE


def catalog_on_date(day: date) -> tuple[set[str], int]:
    ids: set[str] = set()
    rows_seen = 0
    for columns, rows in iter_iss_pages(
        f"{ISS_FUTURES_HISTORY}.json",
        "history",
        {"date": day.isoformat()},
    ):
        rows_seen += len(rows)
        if "SECID" not in columns:
            continue
        secid_index = columns.index("SECID")
        for row in rows:
            secid = str(row[secid_index])
            if len(secid) == 4 and secid.startswith(("NR", "NG")):
                ids.add(secid)
    return ids, rows_seen


def catalog_near(day: date) -> tuple[set[str], date, int]:
    ids, count = catalog_on_date(day)
    if count:
        return ids, day, count
    for offset in range(1, 4):
        for candidate in (day - timedelta(days=offset), day + timedelta(days=offset)):
            if candidate.weekday() >= 5:
                continue
            ids, count = catalog_on_date(candidate)
            if count:
                return ids, candidate, count
    return set(), day, 0


def history_range(secid: str, start_date: date, end_date: date) -> dict:
    first = None
    last = None
    rows_seen = 0
    url = f"{ISS_FUTURES_HISTORY}/{secid}.json"
    for columns, rows in iter_iss_pages(
        url,
        "history",
        {"from": start_date.isoformat(), "till": end_date.isoformat()},
    ):
        rows_seen += len(rows)
        if "TRADEDATE" not in columns:
            continue
        date_index = columns.index("TRADEDATE")
        for row in rows:
            trade_date = date.fromisoformat(str(row[date_index]))
            first = trade_date if first is None else min(first, trade_date)
            last = trade_date if last is None else max(last, trade_date)
    return {
        "first": first,
        "last": last,
        "rows": rows_seen,
    }


def discover_nr_contracts() -> tuple[date, dict[str, dict]]:
    sampled_ids: set[str] = set()
    positive_sample = None
    negative_sample = None
    day = END_DATE
    while day >= START_SCAN:
        ids, resolved_day, count = catalog_near(day)
        nr_ids = {secid for secid in ids if secid.startswith("NR")}
        print(
            f"ISS sample {resolved_day}: rows={count}, NR={','.join(sorted(nr_ids)) or '-'}",
            flush=True,
        )
        if nr_ids:
            sampled_ids.update(nr_ids)
            positive_sample = resolved_day
        elif positive_sample is not None:
            negative_sample = resolved_day
            break
        day -= timedelta(days=SAMPLE_STEP_DAYS)

    launch = None
    if negative_sample and positive_sample:
        current = negative_sample + timedelta(days=1)
        while current <= positive_sample:
            if current.weekday() < 5:
                ids, _ = catalog_on_date(current)
                nr_ids = {secid for secid in ids if secid.startswith("NR")}
                if nr_ids:
                    launch = current
                    sampled_ids.update(nr_ids)
                    break
            current += timedelta(days=1)
    if launch is None:
        launch = KNOWN_LAUNCH
        ids, _ = catalog_on_date(launch)
        sampled_ids.update(secid for secid in ids if secid.startswith("NR"))

    if launch != KNOWN_LAUNCH:
        print(
            f"NOTE catalog launch {launch.isoformat()} differs from "
            f"known reference {KNOWN_LAUNCH.isoformat()}",
            flush=True,
        )
    print(f"NR launch date: {launch.isoformat()}", flush=True)

    lifetimes = {}
    for secid in sorted(sampled_ids):
        wait_for_memory()
        lifetime = history_range(secid, START_SCAN, END_DATE)
        lifetimes[secid] = lifetime
        first = lifetime["first"].isoformat() if lifetime["first"] else "NONE"
        last = lifetime["last"].isoformat() if lifetime["last"] else "NONE"
        print(
            f"NR range {secid}: {first}..{last}; history rows={lifetime['rows']}",
            flush=True,
        )
    return launch, lifetimes


def discover_ng_contracts() -> dict[str, dict]:
    sampled_ids: set[str] = set()
    day = NG_WINDOW_START
    while day <= NG_WINDOW_END:
        ids, resolved_day, count = catalog_near(day)
        ng_ids = {secid for secid in ids if secid.startswith("NG")}
        sampled_ids.update(ng_ids)
        print(
            f"NG ISS sample {resolved_day}: rows={count}, "
            f"NG={','.join(sorted(ng_ids)) or '-'}",
            flush=True,
        )
        day += timedelta(days=7)

    lifetimes = {}
    for secid in sorted(sampled_ids):
        wait_for_memory()
        lifetime = history_range(secid, NG_WINDOW_START, NG_WINDOW_END)
        if lifetime["rows"]:
            lifetimes[secid] = lifetime
            print(
                f"NG range {secid}: {lifetime['first']}..{lifetime['last']}; "
                f"history rows={lifetime['rows']}",
                flush=True,
            )
    return lifetimes


def iter_apim_pages(client: IssClient, url: str, block_name: str, params: dict):
    start = 0
    previous_boundary = None
    while True:
        wait_for_memory()
        response = client.get_json(
            url, {**params, "iss.meta": "off", "start": start}
        )
        block = response.get(block_name) or {}
        columns = block.get("columns", [])
        rows = block.get("data", [])
        total, page_size = cursor_values(response, f"{block_name}")
        if rows:
            boundary = (tuple(rows[0]), tuple(rows[-1]))
            if boundary == previous_boundary:
                raise RuntimeError(f"AlgoPack pagination repeated at start={start}")
            previous_boundary = boundary
        yield columns, rows
        if not rows:
            return
        if total is not None and start + len(rows) >= total:
            return
        if total is None and page_size is not None and len(rows) < page_size:
            return
        start += len(rows)


def fetch_algopack_kind(
    client: IssClient,
    kind: str,
    columns: list[str],
    secids: list[str],
    lifetimes: dict[str, dict],
    launch: date,
) -> tuple[int, Path, Path]:
    output_path = ALGOPACK_DIR / f"{kind}_NGM.csv"
    log_path = ALGOPACK_DIR / f"{kind}_NGM.log"
    output_tmp = output_path.with_suffix(output_path.suffix + ".part")
    log_tmp = log_path.with_suffix(log_path.suffix + ".part")
    total_rows = 0
    block_name = "data"
    bars_path = f"{APIM_BASE}/datashop/algopack/fo/{kind}"
    with (
        output_tmp.open("w", newline="", encoding="utf-8") as csv_file,
        log_tmp.open("w", encoding="utf-8") as log_file,
    ):
        writer = csv.DictWriter(
            csv_file, fieldnames=columns, extrasaction="ignore"
        )
        writer.writeheader()
        log_file.write(
            f"asset_code=NGM; contracts={len(secids)}; "
            f"ISS launch={launch.isoformat()}\n"
        )
        for secid in secids:
            lifetime = lifetimes[secid]
            first, last = lifetime["first"], lifetime["last"]
            if first is None or last is None:
                log_file.write(
                    f"{secid}: ISS range unavailable; bars=0; skipped\n"
                )
                continue
            url = f"{bars_path}/{secid}.json"
            params = {"from": first.isoformat(), "till": last.isoformat()}
            bars = 0
            first_bar = None
            last_bar = None
            assets = set()
            for page_columns, rows in iter_apim_pages(
                client, url, block_name, params
            ):
                if rows and "asset_code" not in page_columns:
                    raise RuntimeError(
                        f"{kind}/{secid}: response has no asset_code column"
                    )
                for raw_row in rows:
                    row = {
                        str(key).lower(): value
                        for key, value in zip(page_columns, raw_row)
                    }
                    asset = str(row.get("asset_code", "")).upper()
                    assets.add(asset)
                    if asset != "NGM":
                        continue
                    tradedate = str(row.get("tradedate", ""))
                    if tradedate:
                        first_bar = tradedate if first_bar is None else min(first_bar, tradedate)
                        last_bar = tradedate if last_bar is None else max(last_bar, tradedate)
                    writer.writerow(row)
                    bars += 1
            total_rows += bars
            assets_text = ",".join(sorted(assets)) or "-"
            if first_bar is None:
                log_file.write(
                    f"{secid} {first}..{last}: bars=0; "
                    f"asset_code={assets_text}\n"
                )
            else:
                log_file.write(
                    f"{secid} {first}..{last}: bars={bars}; "
                    f"returned={first_bar}..{last_bar}; "
                    f"asset_code={assets_text}\n"
                )
            log_file.flush()
            print(
                f"{kind} {secid} {first}..{last}: {bars} bars "
                f"(asset_code={assets_text})",
                flush=True,
            )
    os.replace(output_tmp, output_path)
    os.replace(log_tmp, log_path)
    return total_rows, output_path, log_path


def futoi_probe(client: IssClient) -> tuple[str | None, dict[str, int]]:
    counts = {}
    for ticker in ("NGM", "NR"):
        url = f"{APIM_BASE}/analyticalproducts/futoi/securities/{ticker}.json"
        response = client.get_json(
            url,
            {
                "from": "2026-10-01",
                "till": END_DATE.isoformat(),
                "iss.meta": "off",
            },
        )
        block = response.get("futoi") or {}
        counts[ticker] = len(block.get("data", []))
        print(
            f"FUTOI probe ticker={ticker}: {counts[ticker]} rows "
            f"for 2026-10-01..{END_DATE}",
            flush=True,
        )
    selected = next((ticker for ticker in ("NGM", "NR") if counts[ticker]), None)
    return selected, counts


def fetch_futoi(
    client: IssClient,
    ticker: str,
    start_date: date,
    end_date: date,
    probe_counts: dict[str, int],
) -> tuple[int, Path, Path]:
    output_path = ALGOPACK_DIR / "futoi_NGM.csv"
    log_path = ALGOPACK_DIR / "futoi_NGM.log"
    output_tmp = output_path.with_suffix(output_path.suffix + ".part")
    log_tmp = log_path.with_suffix(log_path.suffix + ".part")
    total = 0
    first_day = None
    last_day = None
    url = f"{APIM_BASE}/analyticalproducts/futoi/securities/{ticker}.json"
    with (
        output_tmp.open("w", newline="", encoding="utf-8") as csv_file,
        log_tmp.open("w", encoding="utf-8") as log_file,
    ):
        writer = csv.DictWriter(
            csv_file, fieldnames=FUTOI_COLUMNS, extrasaction="ignore"
        )
        writer.writeheader()
        log_file.write(
            f"ticker={ticker}; period={start_date}..{end_date}; "
            f"probe_NGM={probe_counts['NGM']}; probe_NR={probe_counts['NR']}\n"
        )
        day = start_date
        while day <= end_date:
            if day.weekday() < 5:
                wait_for_memory()
                day_text = day.isoformat()
                response = client.get_json(
                    url,
                    {
                        "from": day_text,
                        "till": day_text,
                        "iss.meta": "off",
                    },
                )
                block = response.get("futoi") or {}
                rows = [
                    dict(zip(block.get("columns", []), raw_row))
                    for raw_row in block.get("data", [])
                ]
                rows.sort(
                    key=lambda row: (
                        str(row.get("tradetime", "")),
                        str(row.get("clgroup", "")),
                    )
                )
                if len(rows) >= 1000:
                    log_file.write(f"WARN {day_text}: {len(rows)} rows (limit hit)\n")
                if rows:
                    writer.writerows(rows)
                    total += len(rows)
                    first_day = day_text if first_day is None else first_day
                    last_day = day_text
                if day.day == 1 or not rows:
                    print(
                        f"FUTOI {day_text}: {len(rows)} rows; total={total}",
                        flush=True,
                    )
            day += timedelta(days=1)
        log_file.write(
            f"rows={total}; returned_dates={first_day or 'NONE'}..{last_day or 'NONE'}\n"
        )
    os.replace(output_tmp, output_path)
    os.replace(log_tmp, log_path)
    return total, output_path, log_path


def run_stats(
    launch: date,
    lifetimes: dict[str, dict],
    client: IssClient,
) -> None:
    secids = sorted(lifetimes)
    for kind, columns in (
        ("obstats", OBSTATS_COLUMNS),
        ("tradestats", TRADESTATS_COLUMNS),
    ):
        total, output_path, log_path = fetch_algopack_kind(
            client, kind, columns, secids, lifetimes, launch
        )
        print(
            f"{kind} total={total} rows; output={output_path}; log={log_path}",
            flush=True,
        )

    ticker, counts = futoi_probe(client)
    if ticker is None:
        print("FUTOI unavailable for ticker NGM and NR", flush=True)
        return
    total, output_path, log_path = fetch_futoi(
        client, ticker, launch, END_DATE, counts
    )
    print(
        f"FUTOI ticker={ticker}: total={total} rows; "
        f"output={output_path}; log={log_path}",
        flush=True,
    )


class CandleParquetWriter:
    def __init__(self, output_path: Path) -> None:
        self.output_path = output_path
        self.tmp_path = output_path.with_suffix(output_path.suffix + ".part")
        self.writer = None
        self.schema = None
        self.columns = None
        self.rows = 0

    def write_page(self, secid: str, columns: list[str], rows: list[list]) -> None:
        if not rows:
            return
        if self.columns is None:
            self.columns = list(columns)
        elif columns != self.columns:
            raise RuntimeError(
                f"ISS candle columns changed: {columns} != {self.columns}"
            )
        records = [
            {"secid": secid, **dict(zip(columns, raw_row))}
            for raw_row in rows
        ]
        if self.schema is None:
            table = pa.Table.from_pylist(records)
            self.schema = table.schema
            self.writer = pq.ParquetWriter(
                self.tmp_path, self.schema, compression="zstd"
            )
        else:
            table = pa.Table.from_pylist(records, schema=self.schema)
        self.writer.write_table(table)
        self.rows += len(rows)

    def finish(self) -> None:
        if self.writer is not None:
            self.writer.close()
            os.replace(self.tmp_path, self.output_path)

    def abort(self) -> None:
        if self.writer is not None:
            self.writer.close()


def fetch_candles(
    secids: dict[str, dict],
    output_path: Path,
    start_date: date,
    end_date: date,
) -> int:
    sink = CandleParquetWriter(output_path)
    try:
        for secid in sorted(secids):
            lifetime = secids[secid]
            first = max(start_date, lifetime["first"])
            last = min(end_date, lifetime["last"])
            if first > last:
                print(f"candles {secid}: empty requested range", flush=True)
                continue
            url = (
                f"{ISS_BASE}/engines/futures/markets/forts/"
                f"securities/{secid}/candles.json"
            )
            params = {
                "from": first.isoformat(),
                "till": last.isoformat(),
                "interval": 1,
            }
            bars = 0
            first_begin = None
            last_begin = None
            for columns, rows in iter_candle_pages(url, params):
                if not rows:
                    continue
                if len(rows) > CANDLE_PAGE_SIZE:
                    raise RuntimeError(
                        f"ISS returned {len(rows)} candle rows in one page "
                        f"for {secid} (maximum {CANDLE_PAGE_SIZE})"
                    )
                wait_for_memory()
                sink.write_page(secid, columns, rows)
                begin_index = columns.index("begin") if "begin" in columns else None
                if begin_index is None:
                    raise RuntimeError(
                        f"ISS candles for {secid} have no begin column"
                    )
                begins = [str(row[begin_index]) for row in rows]
                first_begin = min(begins) if first_begin is None else min(first_begin, min(begins))
                last_begin = max(begins) if last_begin is None else max(last_begin, max(begins))
                bars += len(rows)
            print(
                f"candles {secid} {first}..{last}: {bars} bars; "
                f"begin={first_begin or 'NONE'}..{last_begin or 'NONE'}",
                flush=True,
            )
        sink.finish()
    except Exception:
        sink.abort()
        raise
    if sink.rows == 0:
        raise RuntimeError(f"No ISS candles returned for {output_path.name}")
    print(
        f"saved {sink.rows} rows to {output_path} "
        f"({output_path.stat().st_size} bytes)",
        flush=True,
    )
    return sink.rows


def load_user_overlap(secids: set[str]) -> tuple[dict, str | None]:
    if not USER_CONTINUOUS.is_file():
        raise FileNotFoundError(f"existing continuous file not found: {USER_CONTINUOUS}")
    parquet_file = pq.ParquetFile(USER_CONTINUOUS)
    required = {"secid", "begin", "close"}
    if not required.issubset(parquet_file.schema_arrow.names):
        raise RuntimeError("existing continuous parquet lacks secid/begin/close")
    lookup = {}
    latest_begin = None
    for batch in parquet_file.iter_batches(
        batch_size=50_000, columns=["secid", "begin", "close"]
    ):
        wait_for_memory()
        for secid, begin, close in zip(
            batch.column("secid").to_pylist(),
            batch.column("begin").to_pylist(),
            batch.column("close").to_pylist(),
        ):
            if not secid or not begin:
                continue
            begin = str(begin)
            if begin[:10] < NG_WINDOW_START.isoformat():
                continue
            latest_begin = begin if latest_begin is None else max(latest_begin, begin)
            if secid in secids and begin[:10] <= NG_WINDOW_END.isoformat():
                lookup[(str(secid), begin)] = float(close) if close is not None else None
    return lookup, latest_begin


def compare_overlap(
    new_path: Path,
    secids: set[str],
) -> tuple[int, int, int, str | None]:
    old_values, old_latest_begin = load_user_overlap(secids)
    parquet_file = pq.ParquetFile(new_path)
    compared = 0
    matched = 0
    no_old_pair = 0
    old_latest_date = old_latest_begin[:10] if old_latest_begin else None
    for batch in parquet_file.iter_batches(
        batch_size=50_000, columns=["secid", "begin", "close"]
    ):
        wait_for_memory()
        for secid, begin, close in zip(
            batch.column("secid").to_pylist(),
            batch.column("begin").to_pylist(),
            batch.column("close").to_pylist(),
        ):
            if not secid or not begin:
                continue
            begin = str(begin)
            if begin[:10] < NG_WINDOW_START.isoformat():
                continue
            if old_latest_date and begin[:10] > old_latest_date:
                continue
            key = (str(secid), begin)
            if key not in old_values:
                no_old_pair += 1
                continue
            compared += 1
            old_close = old_values[key]
            if close is not None and old_close is not None:
                if math.isclose(float(close), old_close, rel_tol=0.0, abs_tol=1e-9):
                    matched += 1
    share = f"{matched / compared:.6%}" if compared else None
    print(
        f"close overlap: matches={matched}/{compared}; "
        f"share={share or 'N/A'}; new_rows_without_old_pair={no_old_pair}; "
        f"old_file_end={old_latest_date or 'NONE'}",
        flush=True,
    )
    return matched, compared, no_old_pair, share


def run_candles(
    nr_lifetimes: dict[str, dict],
    public_launch: date,
) -> None:
    MOEX_ISS_DIR.mkdir(parents=True, exist_ok=True)
    ng_lifetimes = discover_ng_contracts()
    if not ng_lifetimes:
        raise RuntimeError("No NG outright contracts found in the requested window")
    nr_for_candles = {
        secid: lifetime
        for secid, lifetime in nr_lifetimes.items()
        if lifetime["first"] is not None and lifetime["last"] is not None
    }
    print(
        "NR contracts for candles: "
        + ", ".join(
            f"{secid}={life['first']}..{life['last']}"
            for secid, life in sorted(nr_for_candles.items())
        ),
        flush=True,
    )
    print(
        f"NG contracts for candles: "
        + ", ".join(
            f"{secid}={life['first']}..{life['last']}"
            for secid, life in sorted(ng_lifetimes.items())
        ),
        flush=True,
    )
    ngm_path = MOEX_ISS_DIR / "moex_iss_1m_NGM.parquet"
    ng_path = MOEX_ISS_DIR / "moex_iss_1m_NG_2026-07_2026-11.parquet"
    fetch_candles(
        nr_for_candles,
        ngm_path,
        public_launch,
        END_DATE,
    )
    fetch_candles(
        ng_lifetimes,
        ng_path,
        NG_WINDOW_START,
        NG_WINDOW_END,
    )
    compare_overlap(ng_path, set(ng_lifetimes))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode", choices=("stats", "candles", "all"), default="all"
    )
    args = parser.parse_args()
    if not DATA_ROOT.is_dir():
        raise FileNotFoundError(f"data directory does not exist: {DATA_ROOT}")
    if not CA_BUNDLE.is_file():
        raise FileNotFoundError(f"CA bundle not found: {CA_BUNDLE}")

    launch, nr_lifetimes = discover_nr_contracts()
    if args.mode in ("stats", "all"):
        if not os.environ.get("MOEX_ALGOPACK_API_KEY"):
            raise RuntimeError("MOEX_ALGOPACK_TOKEN is missing")
        ALGOPACK_DIR.mkdir(parents=True, exist_ok=True)
        run_stats(launch, nr_lifetimes, IssClient())
    if args.mode in ("candles", "all"):
        run_candles(nr_lifetimes, launch)
    return 0


if __name__ == "__main__":
    sys.exit(main())
