#!/usr/bin/env python3
"""Download selected 2 m temperature fields from public ECMWF and NOAA S3 archives."""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import json
import logging
import math
import multiprocessing
import os
import random
import re
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import eccodes
import numpy as np
import requests


ENS_BUCKET = "ecmwf-forecasts"
GFS_BUCKET = "noaa-gfs-bdp-pds"
ENS_URL = f"https://{ENS_BUCKET}.s3.amazonaws.com/"
GFS_URL = f"https://{GFS_BUCKET}.s3.amazonaws.com/"
AZURE_ECMWF_URL = "https://ai4edataeuwest.blob.core.windows.net/ecmwf/"
PC_ECMWF_SAS_URL = "https://planetarycomputer.microsoft.com/api/sas/v1/token/ecmwf-forecast"
START_DATE = dt.date(2023, 1, 18)
END_DATE = dt.date(2026, 11, 15)
GFS_START_DATE = dt.date(2021, 1, 1)
LATITUDES = np.arange(25.0, 51.0, 1.0, dtype=np.float64)
LONGITUDES = np.arange(-125.0, -66.0, 1.0, dtype=np.float64)
STEPS = np.arange(6, 361, 6, dtype=np.int16)
S3_NS = {"s": "http://s3.amazonaws.com/doc/2006-03-01/"}
SOURCE_AWS = 0
SOURCE_AZURE = 1
SOURCE_MIXED = 2
SOURCE_UNKNOWN = -1
SOURCE_MISSING = -2
THREAD_LOCAL = threading.local()
GRID_INDEX_CACHE: dict[tuple[Any, ...], np.ndarray] = {}
GRID_INDEX_LOCK = threading.Lock()
AZURE_SAS_TOKEN: str | None = None
AZURE_SAS_EXPIRY = 0.0
AZURE_SAS_LOCK = threading.Lock()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
LOGGER = logging.getLogger("weather_archive")


class TransferStats:
    def __init__(self, azure_request_limit: int = 24) -> None:
        self.lock = threading.Lock()
        self.azure_condition = threading.Condition(self.lock)
        self.bytes_received = 0
        self.failures = 0
        self.aws_requests = 0
        self.aws_errors = 0
        self.aws_429 = 0
        self.aws_503 = 0
        self.azure_requests = 0
        self.azure_errors = 0
        self.azure_429 = 0
        self.azure_503 = 0
        self.azure_throttle_errors = 0
        self.azure_request_limit = azure_request_limit
        self.azure_active_requests = 0
        self.last_azure_adjustment = 0
        self.fallback_requests = 0

    def add_bytes(self, amount: int) -> None:
        with self.lock:
            self.bytes_received += amount

    def acquire_azure_request(self) -> None:
        with self.azure_condition:
            self.azure_condition.wait_for(
                lambda: self.azure_active_requests < self.azure_request_limit
            )
            self.azure_active_requests += 1

    def release_azure_request(self) -> None:
        with self.azure_condition:
            self.azure_active_requests -= 1
            self.azure_condition.notify_all()

    def record_http_result(
        self,
        url: str,
        status: int | None = None,
        *,
        exception: Exception | None = None,
    ) -> None:
        source = source_for_url(url)
        if source is None:
            return
        reduce_to: int | None = None
        with self.azure_condition:
            if source == "azure":
                self.azure_requests += 1
                if exception is not None or (status is not None and status >= 400):
                    self.azure_errors += 1
                if status == 429:
                    self.azure_429 += 1
                    self.azure_throttle_errors += 1
                elif status == 503:
                    self.azure_503 += 1
                    self.azure_throttle_errors += 1
                elif status in (408, 504) or isinstance(exception, requests.Timeout):
                    self.azure_throttle_errors += 1
                throttle_share = self.azure_throttle_errors / self.azure_requests
                if (
                    self.azure_requests >= 20
                    and self.azure_requests - self.last_azure_adjustment >= 20
                    and throttle_share > 0.05
                    and self.azure_request_limit > 2
                ):
                    reduce_to = max(2, self.azure_request_limit // 2)
                    self.azure_request_limit = reduce_to
                    self.last_azure_adjustment = self.azure_requests
                    self.azure_condition.notify_all()
            else:
                self.aws_requests += 1
                if exception is not None or (status is not None and status >= 400):
                    self.aws_errors += 1
                if status == 429:
                    self.aws_429 += 1
                elif status == 503:
                    self.aws_503 += 1
        if reduce_to is not None:
            LOGGER.warning(
                "Azure throttle rate exceeded 5%%; reducing concurrent Azure requests to %d",
                reduce_to,
            )

    def record_protocol_error(self, url: str) -> None:
        source = source_for_url(url)
        if source is None:
            return
        with self.lock:
            if source == "azure":
                self.azure_errors += 1
            else:
                self.aws_errors += 1

    def add_fallback(self) -> None:
        with self.lock:
            self.fallback_requests += 1

    def add_failure(self) -> None:
        with self.lock:
            self.failures += 1

    def snapshot(self) -> tuple[int, int]:
        with self.lock:
            return self.bytes_received, self.failures

    def source_snapshot(self) -> dict[str, int]:
        with self.azure_condition:
            return {
                "aws_requests": self.aws_requests,
                "aws_errors": self.aws_errors,
                "aws_429": self.aws_429,
                "aws_503": self.aws_503,
                "azure_requests": self.azure_requests,
                "azure_errors": self.azure_errors,
                "azure_429": self.azure_429,
                "azure_503": self.azure_503,
                "azure_throttle_errors": self.azure_throttle_errors,
                "azure_request_limit": self.azure_request_limit,
                "fallback_requests": self.fallback_requests,
            }


def source_for_url(url: str) -> str | None:
    if url.startswith(AZURE_ECMWF_URL):
        return "azure"
    if url.startswith(PC_ECMWF_SAS_URL):
        return "azure"
    if url.startswith(ENS_URL):
        return "aws"
    return None


def source_code_for_url(url: str) -> int:
    source = source_for_url(url)
    if source == "azure":
        return SOURCE_AZURE
    if source == "aws":
        return SOURCE_AWS
    return SOURCE_UNKNOWN


def http_session() -> requests.Session:
    session = getattr(THREAD_LOCAL, "session", None)
    if session is None:
        session = requests.Session()
        session.headers.update({"User-Agent": "weather-research-archive/1.0"})
        THREAD_LOCAL.session = session
    return session


def safe_http_url(url: str) -> str:
    if url.startswith(AZURE_ECMWF_URL.rstrip("/")):
        return f"{AZURE_ECMWF_URL}<SAS-redacted>"
    return url


def safe_error_message(error: Exception) -> str:
    return re.sub(
        r"https://ai4edataeuwest\.blob\.core\.windows\.net/ecmwf[^\s\"'<>]*",
        f"{AZURE_ECMWF_URL}<SAS-redacted>",
        str(error),
    )


def tracked_http_get(
    url: str,
    *,
    params: dict[str, str] | None,
    headers: dict[str, str] | None,
    stats: TransferStats | None,
) -> requests.Response:
    is_azure = source_for_url(url) == "azure"
    if stats is not None and is_azure:
        stats.acquire_azure_request()
    try:
        try:
            response = http_session().get(
                url,
                params=params,
                headers=headers,
                timeout=(15, 120),
            )
        except requests.RequestException as exc:
            if stats is not None:
                stats.record_http_result(url, exception=exc)
            raise
        if stats is not None:
            stats.record_http_result(url, response.status_code)
        return response
    finally:
        if stats is not None and is_azure:
            stats.release_azure_request()


def http_get(
    url: str,
    *,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    allow_range: bool = False,
    stats: TransferStats | None = None,
    fallback_url: str | None = None,
    retry_attempts: int | None = None,
) -> requests.Response:
    def range_is_valid(response: requests.Response) -> bool:
        if not allow_range:
            return True
        requested = (headers or {}).get("Range", "")
        match = re.fullmatch(r"bytes=(\d+)-(\d+)", requested)
        valid = bool(
            response.status_code == 206
            and match
            and response.headers.get("Content-Range", "").startswith(
                f"bytes {match.group(1)}-{match.group(2)}/"
            )
        )
        if not valid and stats is not None:
            stats.record_protocol_error(response.url)
        return valid

    last_error: Exception | None = None
    attempts = 0
    backoff_attempts = 0
    max_attempts = retry_attempts or 6
    while attempts < max_attempts:
        attempts += 1
        response: requests.Response | None = None
        primary_error: Exception | None = None
        try:
            response = tracked_http_get(
                url,
                params=params,
                headers=headers,
                stats=stats,
            )
        except requests.RequestException as exc:
            primary_error = exc
            last_error = exc

        primary_status = response.status_code if response is not None else None
        if response is not None and response.status_code in (200, 206):
            range_valid = range_is_valid(response)
            if range_valid:
                if stats is not None:
                    stats.add_bytes(len(response.content))
                return response
            primary_error = RuntimeError(
                f"Range request was not honored ({response.status_code}): "
                f"{safe_http_url(response.url)}"
            )
            last_error = primary_error
        elif response is not None and response.status_code != 404:
            primary_error = requests.HTTPError(
                f"HTTP {response.status_code} for {safe_http_url(response.url)}"
            )
            last_error = primary_error

        if primary_status == 404 and fallback_url is None:
            raise FileNotFoundError(f"404 {safe_http_url(response.url)}")

        if fallback_url is not None and (
            primary_error is not None or primary_status == 404
        ):
            fallback_response: requests.Response | None = None
            fallback_error: Exception | None = None
            try:
                fallback_response = tracked_http_get(
                    fallback_url,
                    params=params,
                    headers=headers,
                    stats=stats,
                )
            except requests.RequestException as exc:
                fallback_error = exc
                last_error = exc

            if fallback_response is not None and fallback_response.status_code in (200, 206):
                range_valid = range_is_valid(fallback_response)
                if range_valid:
                    if stats is not None:
                        stats.add_bytes(len(fallback_response.content))
                        stats.add_fallback()
                    return fallback_response
                last_error = RuntimeError(
                    f"Range request was not honored ({fallback_response.status_code}): "
                    f"{safe_http_url(fallback_response.url)}"
                )
            elif (
                primary_status == 404
                and fallback_response is not None
                and fallback_response.status_code == 404
            ):
                raise FileNotFoundError(
                    f"404 {safe_http_url(response.url)}; "
                    f"404 {safe_http_url(fallback_response.url)}"
                )
            elif fallback_response is not None:
                last_error = requests.HTTPError(
                    f"HTTP {fallback_response.status_code} for "
                    f"{safe_http_url(fallback_response.url)}"
                )

            retryable_statuses = (408, 429, 503, 504)
            if (
                primary_status in retryable_statuses
                or (
                    fallback_response is not None
                    and fallback_response.status_code in retryable_statuses
                )
                or isinstance(primary_error, (requests.Timeout, requests.ConnectionError))
                or isinstance(fallback_error, (requests.Timeout, requests.ConnectionError))
            ):
                if retry_attempts is None:
                    max_attempts = 10
        elif primary_error is not None:
            if (
                primary_status in (408, 429, 503, 504)
                or isinstance(primary_error, (requests.Timeout, requests.ConnectionError))
            ):
                if retry_attempts is None:
                    max_attempts = 10

        if attempts < max_attempts:
            if max_attempts == 10:
                backoff_attempts += 1
                delay = min(2 * (2 ** (backoff_attempts - 1)), 120)
                jittered_delay = (
                    random.uniform(delay, min(delay * 1.5, 120))
                    if delay < 120
                    else random.uniform(96, 120)
                )
                time.sleep(jittered_delay)
            else:
                time.sleep(min(2 ** (attempts - 1), 30))
    if stats is not None:
        stats.add_failure()
    raise RuntimeError(
        f"request failed after {attempts} attempts: {safe_http_url(url)}: "
        f"{safe_error_message(last_error) if last_error else 'unknown error'}"
    ) from None


def azure_blob_url(key: str, stats: TransferStats) -> str:
    global AZURE_SAS_TOKEN, AZURE_SAS_EXPIRY
    with AZURE_SAS_LOCK:
        if AZURE_SAS_TOKEN is None or time.time() >= AZURE_SAS_EXPIRY - 60:
            response = http_get(PC_ECMWF_SAS_URL, stats=stats)
            token_data = response.json()
            token = str(token_data["token"]).lstrip("?")
            expiry = str(token_data.get("msft:expiry", ""))
            try:
                AZURE_SAS_EXPIRY = dt.datetime.fromisoformat(
                    expiry.replace("Z", "+00:00")
                ).timestamp()
            except ValueError:
                AZURE_SAS_EXPIRY = time.time() + 300
            AZURE_SAS_TOKEN = token
        return f"{AZURE_ECMWF_URL}{key}?{AZURE_SAS_TOKEN}"


def s3_list(
    base_url: str,
    prefix: str,
    *,
    delimiter: str | None = None,
    stats: TransferStats | None = None,
    retry_attempts: int | None = None,
) -> tuple[list[dict[str, str]], list[str]]:
    objects: list[dict[str, str]] = []
    common_prefixes: list[str] = []
    token: str | None = None
    while True:
        params = {"list-type": "2", "prefix": prefix, "max-keys": "1000"}
        if delimiter is not None:
            params["delimiter"] = delimiter
        if token:
            params["continuation-token"] = token
        response = http_get(
            base_url,
            params=params,
            stats=stats,
            retry_attempts=retry_attempts,
        )
        root = ET.fromstring(response.content)
        objects.extend(
            {
                "key": item.findtext("s:Key", namespaces=S3_NS) or "",
                "last_modified": item.findtext("s:LastModified", namespaces=S3_NS) or "",
                "size": item.findtext("s:Size", namespaces=S3_NS) or "",
            }
            for item in root.findall("s:Contents", S3_NS)
        )
        common_prefixes.extend(
            item.text or "" for item in root.findall("s:CommonPrefixes/s:Prefix", S3_NS)
        )
        if root.findtext("s:IsTruncated", namespaces=S3_NS) != "true":
            break
        token = root.findtext("s:NextContinuationToken", namespaces=S3_NS)
        if not token:
            raise RuntimeError(f"S3 listing is truncated without a continuation token: {prefix}")
    return objects, common_prefixes


def nearest_grid_indices(gid: int) -> np.ndarray:
    key_names = (
        "gridType",
        "Ni",
        "Nj",
        "latitudeOfFirstGridPointInDegrees",
        "longitudeOfFirstGridPointInDegrees",
        "iDirectionIncrementInDegrees",
        "jDirectionIncrementInDegrees",
        "iScansNegatively",
        "jScansPositively",
        "jPointsAreConsecutive",
        "alternativeRowScanning",
    )
    key: list[Any] = []
    for name in key_names:
        try:
            value = eccodes.codes_get(gid, name)
        except Exception:
            value = None
        key.append(value)
    cache_key = tuple(key)
    with GRID_INDEX_LOCK:
        if cache_key in GRID_INDEX_CACHE:
            return GRID_INDEX_CACHE[cache_key]

        latitudes = np.asarray(eccodes.codes_get_array(gid, "latitudes"), dtype=np.float64)
        longitudes = np.asarray(eccodes.codes_get_array(gid, "longitudes"), dtype=np.float64)
        if latitudes.size != longitudes.size:
            raise ValueError("GRIB latitude and longitude arrays have different lengths")
        unique_lats, lat_ids = np.unique(latitudes, return_inverse=True)
        unique_lons, lon_ids = np.unique(longitudes % 360.0, return_inverse=True)
        flat_lookup = np.full((unique_lats.size, unique_lons.size), -1, dtype=np.int64)
        flat_lookup[lat_ids, lon_ids] = np.arange(latitudes.size, dtype=np.int64)

        lat_ids_target = np.abs(unique_lats[:, None] - LATITUDES[None, :]).argmin(axis=0)
        target_lon_360 = LONGITUDES % 360.0
        lon_delta = np.abs(
            (unique_lons[:, None] - target_lon_360[None, :] + 180.0) % 360.0 - 180.0
        )
        lon_ids_target = lon_delta.argmin(axis=0)
        target_grid = flat_lookup[np.ix_(lat_ids_target, lon_ids_target)]
        if np.any(target_grid < 0):
            raise ValueError("Could not map all target coordinates onto the GRIB grid")
        indices = target_grid.ravel()
        if indices.size != LATITUDES.size * LONGITUDES.size:
            raise ValueError(f"Unexpected target grid size: {indices.size}")
        GRID_INDEX_CACHE[cache_key] = indices
        return indices


def decode_grib_range(payload: bytes) -> np.ndarray:
    gid = eccodes.codes_new_from_message(payload)
    try:
        values = np.asarray(eccodes.codes_get_values(gid), dtype=np.float32)
        indices = nearest_grid_indices(gid)
        if indices.max(initial=0) >= values.size:
            raise ValueError("GRIB grid indices exceed the decoded values")
        selected = values[indices]
        return selected.reshape(LATITUDES.size, LONGITUDES.size)
    finally:
        eccodes.codes_release(gid)


def fetch_range(url: str, offset: int, length: int, stats: TransferStats) -> np.ndarray:
    return decode_grib_range(fetch_range_payload(url, offset, length, stats))


def fetch_range_payload(
    url: str,
    offset: int,
    length: int,
    stats: TransferStats,
    fallback_url: str | None = None,
) -> bytes:
    payload, _ = fetch_range_payload_with_source(
        url,
        offset,
        length,
        stats,
        fallback_url,
    )
    return payload


def fetch_range_payload_with_source(
    url: str,
    offset: int,
    length: int,
    stats: TransferStats,
    fallback_url: str | None = None,
) -> tuple[bytes, int]:
    end = offset + length - 1
    response = http_get(
        url,
        headers={"Range": f"bytes={offset}-{end}"},
        allow_range=True,
        stats=stats,
        fallback_url=fallback_url,
    )
    content_range = response.headers.get("Content-Range", "")
    if not content_range.startswith(f"bytes {offset}-{end}/"):
        raise RuntimeError(
            f"Unexpected Content-Range {content_range!r} for {safe_http_url(url)} "
            f"bytes {offset}-{end}"
        )
    return response.content, source_code_for_url(response.url)


def decode_grib_batch(payload: bytes, lengths: tuple[int, ...]) -> list[np.ndarray]:
    values: list[np.ndarray] = []
    offset = 0
    for length in lengths:
        message = payload[offset : offset + length]
        if len(message) != length:
            raise ValueError(
                f"Coalesced GRIB range is truncated: expected {length} bytes at {offset}"
            )
        values.append(decode_grib_range(message))
        offset += length
    if offset != len(payload):
        raise ValueError(f"Coalesced GRIB range has {len(payload) - offset} trailing bytes")
    return values


def coalesce_adjacent_ranges(
    records: list[tuple[int, dict[str, Any]]],
) -> list[dict[str, Any]]:
    ordered = sorted(
        records,
        key=lambda item: (item[1]["url"], item[1]["offset"]),
    )
    groups: list[dict[str, Any]] = []
    for index, record in ordered:
        if (
            groups
            and groups[-1]["url"] == record["url"]
            and groups[-1].get("fallback_url") == record.get("fallback_url")
            and groups[-1]["offset"] + groups[-1]["length"] == record["offset"]
        ):
            groups[-1]["length"] += record["length"]
            groups[-1]["members"].append((index, record))
        else:
            groups.append(
                {
                    "url": record["url"],
                    "fallback_url": record.get("fallback_url"),
                    "offset": record["offset"],
                    "length": record["length"],
                    "members": [(index, record)],
                }
            )
    return groups


def decode_pipeline(
    records: list[tuple[int, dict[str, Any]]],
    download_executor: concurrent.futures.Executor,
    decode_executor: concurrent.futures.Executor,
    stats: TransferStats,
    max_in_flight: int,
) -> Iterator[tuple[int, dict[str, Any], np.ndarray | None, Exception | None]]:
    pending_groups = iter(coalesce_adjacent_ranges(records))
    futures: dict[concurrent.futures.Future[Any], tuple[str, dict[str, Any]]] = {}
    exhausted = False
    while futures or not exhausted:
        while not exhausted and len(futures) < max_in_flight:
            try:
                group = next(pending_groups)
            except StopIteration:
                exhausted = True
                break
            future = download_executor.submit(
                fetch_range_payload_with_source,
                group["url"],
                group["offset"],
                group["length"],
                stats,
                group.get("fallback_url"),
            )
            futures[future] = ("download", group)
        if not futures:
            break
        completed, _ = concurrent.futures.wait(
            futures,
            return_when=concurrent.futures.FIRST_COMPLETED,
        )
        for future in completed:
            kind, group = futures.pop(future)
            if kind == "download":
                try:
                    payload, source = future.result()
                    for _, record in group["members"]:
                        record["download_source"] = source
                    lengths = tuple(record["length"] for _, record in group["members"])
                    decoded = decode_executor.submit(
                        decode_grib_batch,
                        payload,
                        lengths,
                    )
                    futures[decoded] = ("decode", group)
                except Exception as exc:
                    for index, record in group["members"]:
                        yield index, record, None, exc
            else:
                try:
                    decoded_values = future.result()
                    if len(decoded_values) != len(group["members"]):
                        raise ValueError(
                            f"Decoded {len(decoded_values)} messages, expected {len(group['members'])}"
                        )
                    for (index, record), values in zip(group["members"], decoded_values):
                        yield index, record, values, None
                except Exception as exc:
                    for index, record in group["members"]:
                        yield index, record, None, exc


def ens_run_prefix(run: dt.datetime) -> str:
    return f"{run:%Y%m%d}/{run:%H}z/"


def choose_ens_prefix(objects: list[dict[str, str]]) -> tuple[str | None, list[dict[str, str]]]:
    keys = [item["key"] for item in objects]
    prefixes: set[str] = set()
    for key in keys:
        marker = "/enfo/"
        if marker not in key:
            continue
        path = key.split(marker, 1)[0] + marker
        if "/aifs" in path.lower() or "aifs-" in path.lower():
            continue
        prefixes.add(path)
    if not prefixes:
        return None, objects

    def score(prefix: str) -> tuple[int, int, str]:
        p = prefix.lower()
        return (
            1 if "/ifs/" in p else 0,
            2 if "/0p25/" in p else 1 if "/0p4-beta/" in p else 0,
            prefix,
        )

    selected = sorted(prefixes, key=score, reverse=True)[0]
    return selected, [item for item in objects if item["key"].startswith(selected)]


def ens_step_records(
    prefix: str,
    run: dt.datetime,
    step: int,
    listed_keys: set[str],
    stats: TransferStats,
) -> tuple[list[dict[str, Any]], list[str], bool, int]:
    stem = f"{prefix}{run:%Y%m%d%H}0000-{step}h-enfo-"
    candidate_indexes = sorted(
        key for key in listed_keys if key.startswith(stem) and key.endswith(".index")
    )
    ef_key = stem + "ef.index"
    if ef_key not in candidate_indexes:
        candidate_indexes.insert(0, ef_key)
    else:
        candidate_indexes.remove(ef_key)
        candidate_indexes.insert(0, ef_key)

    records_by_source: dict[int, list[dict[str, Any]]] = {
        SOURCE_AWS: [],
        SOURCE_AZURE: [],
    }
    seen_by_source: dict[int, set[tuple[str, str]]] = {
        SOURCE_AWS: set(),
        SOURCE_AZURE: set(),
    }
    fetched_indexes: dict[int, set[str]] = {
        SOURCE_AWS: set(),
        SOURCE_AZURE: set(),
    }
    used_indexes: list[str] = []
    index_present = False
    had_index_error = False
    data_urls: dict[str, str] = {}

    def parse_index(
        index_key: str,
        text: str,
        source: int,
    ) -> None:
        data_key = index_key[: -len(".index")] + ".grib2"
        aws_data_url = f"{ENS_URL}{data_key}"
        if data_key not in data_urls:
            try:
                data_urls[data_key] = azure_blob_url(data_key, stats)
            except Exception as exc:
                data_urls[data_key] = ""
                LOGGER.warning(
                    "Azure data URL unavailable run=%s step=%03dh key=%s: %s",
                    run,
                    step,
                    Path(data_key).name,
                    safe_error_message(exc),
                )
        azure_data_url = data_urls[data_key]
        primary_url = (
            azure_data_url
            if source == SOURCE_AZURE and azure_data_url
            else aws_data_url
        )
        fallback_url = (
            aws_data_url
            if source == SOURCE_AZURE and azure_data_url
            else azure_data_url or None
        )
        for line in text.splitlines():
            try:
                item = json.loads(line)
                if (
                    item.get("param") != "2t"
                    or item.get("type") not in ("cf", "pf")
                    or "_offset" not in item
                    or "_length" not in item
                ):
                    continue
                identity = (str(item["type"]), str(item.get("number", "")))
                if identity in seen_by_source[source]:
                    continue
                record = dict(item)
                record["member"] = identity
                record["url"] = primary_url
                record["fallback_url"] = fallback_url
                record["source"] = source
                record["offset"] = int(item["_offset"])
                record["length"] = int(item["_length"])
                records_by_source[source].append(record)
                seen_by_source[source].add(identity)
            except (ValueError, TypeError, json.JSONDecodeError):
                continue

    for index_key in candidate_indexes:
        aws_index_url = f"{ENS_URL}{index_key}"
        try:
            try:
                azure_index_url = azure_blob_url(index_key, stats)
            except Exception as exc:
                had_index_error = True
                LOGGER.warning(
                    "Azure SAS unavailable for index run=%s step=%03dh key=%s: %s; "
                    "trying AWS",
                    run,
                    step,
                    Path(index_key).name,
                    safe_error_message(exc),
                )
                response = http_get(aws_index_url, stats=stats)
            else:
                response = http_get(
                    azure_index_url,
                    stats=stats,
                    fallback_url=aws_index_url,
                )
        except FileNotFoundError:
            continue
        except Exception as exc:
            had_index_error = True
            LOGGER.warning("ENS index failed run=%s step=%03dh key=%s: %s", run, step, index_key, exc)
            continue
        source = source_code_for_url(response.url)
        if source not in records_by_source:
            had_index_error = True
            continue
        index_present = True
        fetched_indexes[source].add(index_key)
        used_indexes.append(index_key)
        parse_index(index_key, response.text, source)

    azure_records = records_by_source[SOURCE_AZURE]
    aws_records = records_by_source[SOURCE_AWS]
    if len(azure_records) == 51 and sum(item["type"] == "pf" for item in azure_records) == 50 and sum(
        item["type"] == "cf" for item in azure_records
    ) == 1:
        return azure_records, used_indexes, False, SOURCE_AZURE

    for index_key in candidate_indexes:
        if index_key in fetched_indexes[SOURCE_AWS]:
            continue
        try:
            response = http_get(f"{ENS_URL}{index_key}", stats=stats)
        except FileNotFoundError:
            continue
        except Exception as exc:
            had_index_error = True
            LOGGER.warning(
                "AWS fallback index failed run=%s step=%03dh key=%s: %s",
                run,
                step,
                index_key,
                exc,
            )
            continue
        index_present = True
        fetched_indexes[SOURCE_AWS].add(index_key)
        used_indexes.append(index_key)
        parse_index(index_key, response.text, SOURCE_AWS)

    aws_records = records_by_source[SOURCE_AWS]
    if len(aws_records) == 51 and sum(item["type"] == "pf" for item in aws_records) == 50 and sum(
        item["type"] == "cf" for item in aws_records
    ) == 1:
        return aws_records, used_indexes, False, SOURCE_AWS

    records = azure_records if len(azure_records) >= len(aws_records) else aws_records
    if used_indexes and not had_index_error and not any(
        item["type"] == "cf" for item in records
    ):
        LOGGER.warning(
            "ENS control member missing run=%s step=%03dh; checked indexes=%s",
            run,
            step,
            ",".join(Path(key).name for key in used_indexes) or "none",
        )
    all_indexes_missing = not index_present and not had_index_error
    return records, used_indexes, all_indexes_missing, SOURCE_UNKNOWN


def ens_is_complete(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        with np.load(path, allow_pickle=False) as data:
            mean = data["mean"]
            std = data["std"]
            nmem = data["nmem"]
            missing_404 = (
                data["missing_404"]
                if "missing_404" in data.files
                else np.zeros(60, dtype=bool)
            )
            if (
                mean.shape != (60, 26, 59)
                or std.shape != (60, 26, 59)
                or nmem.shape != (60,)
                or missing_404.shape != (60,)
            ):
                return False
            return ens_arrays_complete(mean, std, nmem, missing_404)
    except Exception:
        return False


def ens_arrays_complete(
    mean: np.ndarray,
    std: np.ndarray,
    nmem: np.ndarray,
    missing_404: np.ndarray,
) -> bool:
    if (
        mean.shape != (60, 26, 59)
        or std.shape != (60, 26, 59)
        or nmem.shape != (60,)
        or missing_404.shape != (60,)
    ):
        return False
    complete_steps = (
        (nmem == 51)
        & ~missing_404
        & np.all(np.isfinite(mean), axis=(1, 2))
        & np.all(np.isfinite(std), axis=(1, 2))
    )
    confirmed_missing = (
        missing_404
        & (nmem == 0)
        & np.all(np.isnan(mean), axis=(1, 2))
        & np.all(np.isnan(std), axis=(1, 2))
    )
    return bool(np.all(complete_steps | confirmed_missing))


def gfs_is_complete(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        with np.load(path, allow_pickle=False) as data:
            return data["t"].shape == (60, 26, 59) and np.all(np.isfinite(data["t"]))
    except Exception:
        return False


def atomic_save_npz(path: Path, **arrays: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(path.stem + ".tmp.npz")
    np.savez_compressed(temp_path, **arrays)
    os.replace(temp_path, path)


def load_ens_arrays(
    path: Path,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    if path.exists():
        try:
            with np.load(path, allow_pickle=False) as data:
                mean = data["mean"].astype(np.float32, copy=True)
                std = data["std"].astype(np.float32, copy=True)
                nmem = data["nmem"].astype(np.int16, copy=True)
                missing_404 = (
                    data["missing_404"].astype(bool, copy=True)
                    if "missing_404" in data.files
                    else np.zeros(60, dtype=bool)
                )
                src = (
                    data["src"].astype(np.int8, copy=True)
                    if "src" in data.files
                    else np.full(60, SOURCE_UNKNOWN, dtype=np.int8)
                )
                if (
                    mean.shape == (60, 26, 59)
                    and std.shape == (60, 26, 59)
                    and nmem.shape == (60,)
                    and missing_404.shape == (60,)
                    and src.shape == (60,)
                ):
                    valid_404 = (
                        missing_404
                        & (nmem == 0)
                        & np.all(np.isnan(mean), axis=(1, 2))
                        & np.all(np.isnan(std), axis=(1, 2))
                    )
                    valid_51 = (
                        (nmem == 51)
                        & ~missing_404
                        & np.all(np.isfinite(mean), axis=(1, 2))
                        & np.all(np.isfinite(std), axis=(1, 2))
                    )
                    invalid = ~(valid_404 | valid_51)
                    mean[invalid] = np.nan
                    std[invalid] = np.nan
                    nmem[invalid] = 0
                    missing_404[invalid] = False
                    src[invalid] = SOURCE_UNKNOWN
                    return mean, std, nmem, missing_404, src
        except Exception:
            LOGGER.warning("Ignoring unreadable partial ENS file %s", path)
    return (
        np.full((60, 26, 59), np.nan, dtype=np.float32),
        np.full((60, 26, 59), np.nan, dtype=np.float32),
        np.zeros(60, dtype=np.int16),
        np.zeros(60, dtype=bool),
        np.full(60, SOURCE_UNKNOWN, dtype=np.int8),
    )


def load_gfs_array(path: Path) -> np.ndarray:
    if path.exists():
        try:
            with np.load(path, allow_pickle=False) as data:
                values = data["t"].astype(np.float32, copy=True)
                if values.shape == (60, 26, 59):
                    return values
        except Exception:
            LOGGER.warning("Ignoring unreadable partial GFS file %s", path)
    return np.full((60, 26, 59), np.nan, dtype=np.float32)


def update_csv(path: Path, key_field: str, row: dict[str, str], fields: list[str]) -> None:
    existing: dict[str, dict[str, str]] = {}
    if path.exists():
        try:
            with path.open(newline="") as source:
                for old in csv.DictReader(source):
                    if old.get(key_field):
                        existing[old[key_field]] = old
        except Exception:
            LOGGER.warning("Could not read existing metadata CSV %s; rewriting it", path)
    existing[row[key_field]] = {**existing.get(row[key_field], {}), **row}
    fieldnames = list(fields)
    for old_row in existing.values():
        for field in old_row:
            if field not in fieldnames:
                fieldnames.append(field)
    temp_path = path.with_name(path.name + ".tmp")
    with temp_path.open("w", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(existing[key] for key in sorted(existing))
    os.replace(temp_path, path)


def format_eta(seconds: float) -> str:
    if not math.isfinite(seconds):
        return "unknown"
    seconds = max(0, int(seconds))
    days, remainder = divmod(seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, secs = divmod(remainder, 60)
    if days:
        return f"{days}d{hours:02d}h"
    if hours:
        return f"{hours}h{minutes:02d}m"
    if minutes:
        return f"{minutes}m{secs:02d}s"
    return f"{secs}s"


def runs_in_range(
    start: dt.date,
    end: dt.date,
    cycles: tuple[int, ...],
) -> list[dt.datetime]:
    runs: list[dt.datetime] = []
    current = start
    while current <= end:
        runs.extend(dt.datetime.combine(current, dt.time(hour=cycle)) for cycle in cycles)
        current += dt.timedelta(days=1)
    return runs


def seasonal_runs(
    start: dt.date,
    end: dt.date,
    cycles: tuple[int, ...],
) -> tuple[list[tuple[dt.datetime, str]], int, int]:
    winter_dates: list[dt.date] = []
    summer_dates: list[dt.date] = []
    current = start
    while current <= end:
        if current.month in (11, 12, 1, 2, 3) or (current.month == 10 and current.day == 31):
            winter_dates.append(current)
        elif current.month in (6, 7, 8, 9) or (current.month == 5 and current.day == 31):
            summer_dates.append(current)
        current += dt.timedelta(days=1)
    winter_runs = [
        (dt.datetime.combine(day, dt.time(hour=cycle)), "WINTER")
        for day in winter_dates
        for cycle in cycles
    ]
    summer_runs = [
        (dt.datetime.combine(day, dt.time(hour=cycle)), "SUMMER")
        for day in summer_dates
        for cycle in cycles
    ]
    return winter_runs + summer_runs, len(winter_runs), len(summer_runs)


def save_ens(
    path: Path,
    mean: np.ndarray,
    std: np.ndarray,
    nmem: np.ndarray,
    missing_404: np.ndarray,
    src: np.ndarray,
) -> None:
    atomic_save_npz(
        path,
        mean=mean,
        std=std,
        nmem=nmem,
        missing_404=missing_404,
        src=src,
        steps=STEPS,
    )


def ens_source_steps(
    src: np.ndarray,
    nmem: np.ndarray,
    missing_404: np.ndarray,
) -> tuple[list[int], list[int], list[int]]:
    valid_data = (nmem == 51) & ~missing_404
    azure_steps = [
        int(STEPS[index])
        for index in np.flatnonzero(valid_data & np.isin(src, (SOURCE_AZURE, SOURCE_MIXED)))
    ]
    aws_steps = [
        int(STEPS[index])
        for index in np.flatnonzero(valid_data & np.isin(src, (SOURCE_AWS, SOURCE_MIXED)))
    ]
    unknown_steps = [
        int(STEPS[index])
        for index in np.flatnonzero(valid_data & (src == SOURCE_UNKNOWN))
    ]
    return azure_steps, aws_steps, unknown_steps


def update_ens_provenance_csv(
    path: Path,
    run: dt.datetime,
    source_steps: tuple[list[int], list[int], list[int]],
) -> None:
    azure_steps, aws_steps, unknown_steps = source_steps
    update_csv(
        path,
        "run",
        {
            "run": f"{run:%Y%m%d%H}",
            "azure_steps": ",".join(f"{step:03d}" for step in azure_steps),
            "aws_steps": ",".join(f"{step:03d}" for step in aws_steps),
            "unknown_steps": ",".join(f"{step:03d}" for step in unknown_steps),
        },
        [
            "run",
            "lastmodified_144h",
            "lastmodified_360h",
            "layout",
            "azure_steps",
            "aws_steps",
            "unknown_steps",
            "listing_source",
            "lastmod_source",
        ],
    )


def write_ens_run_status(
    path: Path,
    run: dt.datetime,
    status: str,
    missing_404_steps: list[int],
    failed_steps: list[int],
    source_steps: tuple[list[int], list[int], list[int]],
) -> None:
    azure_steps, aws_steps, unknown_steps = source_steps
    update_csv(
        path,
        "run",
        {
            "run": f"{run:%Y%m%d%H}",
            "status": status,
            "missing_404_steps": ",".join(f"{step:03d}" for step in sorted(missing_404_steps)),
            "failed_steps": ",".join(f"{step:03d}" for step in sorted(failed_steps)),
            "azure_steps": ",".join(f"{step:03d}" for step in azure_steps),
            "aws_steps": ",".join(f"{step:03d}" for step in aws_steps),
            "unknown_steps": ",".join(f"{step:03d}" for step in unknown_steps),
            "updated_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        },
        [
            "run",
            "status",
            "missing_404_steps",
            "failed_steps",
            "azure_steps",
            "aws_steps",
            "unknown_steps",
            "updated_utc",
        ],
    )


def missing_404_forecast_steps(missing_404: np.ndarray) -> list[int]:
    return [int(STEPS[index]) for index in np.flatnonzero(missing_404)]


def migrate_legacy_ens_provenance(
    output_dir: Path,
    lastmod_csv: Path,
    run_status_csv: Path,
) -> int:
    unknown_count = 0
    for path in output_dir.glob("*.npz"):
        if path.name.endswith((".partial.npz", ".tmp.npz")) or not ens_is_complete(path):
            continue
        try:
            with np.load(path, allow_pickle=False) as data:
                if "src" not in data.files or data["src"].shape != (60,):
                    nmem = data["nmem"].astype(np.int16, copy=True)
                    missing_404 = (
                        data["missing_404"].astype(bool, copy=True)
                        if "missing_404" in data.files
                        else np.zeros(60, dtype=bool)
                    )
                    src = np.full(60, SOURCE_UNKNOWN, dtype=np.int8)
                else:
                    continue
        except Exception:
            continue
        run = dt.datetime.strptime(path.stem, "%Y%m%d%H")
        source_steps = ens_source_steps(src, nmem, missing_404)
        update_ens_provenance_csv(lastmod_csv, run, source_steps)
        write_ens_run_status(
            run_status_csv,
            run,
            "complete_with_404" if np.any(missing_404) else "complete",
            missing_404_forecast_steps(missing_404),
            [],
            source_steps,
        )
        unknown_count += 1
    return unknown_count


def quarantine_incomplete_ens_npz(output_dir: Path) -> int:
    renamed = 0
    for path in sorted(output_dir.glob("*.npz")):
        if path.name.endswith(".partial.npz") or path.name.endswith(".tmp.npz"):
            continue
        if ens_is_complete(path):
            continue
        target = path.with_name(path.stem + ".partial.npz")
        if target.exists():
            raise FileExistsError(
                f"Refusing to overwrite existing partial ENS archive {target}"
            )
        os.replace(path, target)
        renamed += 1
        LOGGER.warning("ENS quarantined incomplete archive %s -> %s", path.name, target.name)
    LOGGER.info("ENS incomplete NPZ migration renamed=%d", renamed)
    return renamed


def process_ens_run(
    run: dt.datetime,
    output_dir: Path,
    lastmod_csv: Path,
    run_status_csv: Path,
    executor: concurrent.futures.Executor,
    decode_executor: concurrent.futures.Executor,
    stats: TransferStats,
) -> tuple[bool, str]:
    output_path = output_dir / f"{run:%Y%m%d%H}.npz"
    partial_path = output_dir / f"{run:%Y%m%d%H}.partial.npz"
    if ens_is_complete(output_path):
        with np.load(output_path, allow_pickle=False) as data:
            missing_404 = (
                data["missing_404"]
                if "missing_404" in data.files
                else np.zeros(60, dtype=bool)
            )
            nmem = data["nmem"]
            src = (
                data["src"]
                if "src" in data.files and data["src"].shape == (60,)
                else np.full(60, SOURCE_UNKNOWN, dtype=np.int8)
            )
        source_steps = ens_source_steps(src, nmem, missing_404)
        update_ens_provenance_csv(lastmod_csv, run, source_steps)
        write_ens_run_status(
            run_status_csv,
            run,
            "complete_with_404" if np.any(missing_404) else "complete",
            missing_404_forecast_steps(missing_404),
            [],
            source_steps,
        )
        return True, ""

    if output_path.exists():
        if partial_path.exists():
            raise FileExistsError(f"Both ENS output and partial archive exist for run={run}")
        os.replace(output_path, partial_path)
        LOGGER.warning("ENS moved invalid output to partial archive run=%s", run)
    mean, std, nmem, missing_404, src = load_ens_arrays(partial_path)
    source_steps = ens_source_steps(src, nmem, missing_404)

    try:
        listing, _ = s3_list(ENS_URL, ens_run_prefix(run), stats=stats)
    except Exception as exc:
        update_ens_provenance_csv(lastmod_csv, run, source_steps)
        write_ens_run_status(
            run_status_csv,
            run,
            "failed_retry",
            [],
            [int(step) for step in STEPS],
            source_steps,
        )
        LOGGER.warning("ENS run listing failed run=%s: %s", run, exc)
        return False, ""
    listing_source = "aws"
    prefix, selected_objects = choose_ens_prefix(listing)
    if prefix is None:
        LOGGER.warning("No IFS ENS prefix listed for run=%s", run)
        update_ens_provenance_csv(lastmod_csv, run, source_steps)
        write_ens_run_status(
            run_status_csv,
            run,
            "failed_retry",
            [],
            [int(step) for step in STEPS],
            source_steps,
        )
        return False, ""
    object_meta = {item["key"]: item["last_modified"] for item in selected_objects}
    lastmod_meta = object_meta
    lastmod_source = "aws"
    selected_keys = set(object_meta)
    step144 = f"{prefix}{run:%Y%m%d%H}0000-144h-enfo-ef.grib2"
    step360 = f"{prefix}{run:%Y%m%d%H}0000-360h-enfo-ef.grib2"
    update_csv(
        lastmod_csv,
        "run",
        {
            "run": f"{run:%Y%m%d%H}",
            "lastmodified_144h": lastmod_meta.get(step144, ""),
            "lastmodified_360h": lastmod_meta.get(step360, ""),
            "layout": prefix.removeprefix(ens_run_prefix(run)),
            "listing_source": listing_source,
            "lastmod_source": lastmod_source,
        },
        [
            "run",
            "lastmodified_144h",
            "lastmodified_360h",
            "layout",
            "azure_steps",
            "aws_steps",
            "unknown_steps",
            "listing_source",
            "lastmod_source",
        ],
    )

    complete_steps = (
        (nmem == 51)
        & ~missing_404
        & np.all(np.isfinite(mean), axis=(1, 2))
        & np.all(np.isfinite(std), axis=(1, 2))
    )
    confirmed_missing = (
        missing_404
        & (nmem == 0)
        & np.all(np.isnan(mean), axis=(1, 2))
        & np.all(np.isnan(std), axis=(1, 2))
    )
    incomplete = np.flatnonzero(~(complete_steps | confirmed_missing)).tolist()
    if not incomplete:
        if ens_arrays_complete(mean, std, nmem, missing_404):
            save_ens(output_path, mean, std, nmem, missing_404, src)
            source_steps = ens_source_steps(src, nmem, missing_404)
            update_ens_provenance_csv(lastmod_csv, run, source_steps)
            write_ens_run_status(
                run_status_csv,
                run,
                "complete_with_404" if np.any(missing_404) else "complete",
                missing_404_forecast_steps(missing_404),
                [],
                source_steps,
            )
            return True, prefix

    index_futures = {
        executor.submit(
            ens_step_records,
            prefix,
            run,
            int(STEPS[index]),
            selected_keys,
            stats,
        ): index
        for index in incomplete
    }
    needed: dict[int, list[dict[str, Any]]] = {}
    failed_steps: set[int] = set()
    for future in concurrent.futures.as_completed(index_futures):
        index = index_futures[future]
        try:
            records, _, index_missing_404, _index_source = future.result()
        except Exception as exc:
            failed_steps.add(int(STEPS[index]))
            LOGGER.warning(
                "ENS index failed run=%s step=%03dh: %s",
                run,
                int(STEPS[index]),
                exc,
            )
            continue
        if not records:
            if index_missing_404:
                missing_404[index] = True
                mean[index] = np.nan
                std[index] = np.nan
                nmem[index] = 0
                src[index] = SOURCE_MISSING
                LOGGER.warning(
                    "ENS archive absent (all index sources returned 404) run=%s step=%03dh",
                    run,
                    int(STEPS[index]),
                )
            else:
                failed_steps.add(int(STEPS[index]))
                LOGGER.warning(
                    "ENS index yielded no 2t records; marked for retry run=%s step=%03dh",
                    run,
                    int(STEPS[index]),
                )
            continue
        pf_count = sum(record["type"] == "pf" for record in records)
        cf_count = sum(record["type"] == "cf" for record in records)
        if len(records) != 51 or pf_count != 50 or cf_count != 1:
            failed_steps.add(int(STEPS[index]))
            LOGGER.warning(
                "ENS index member count run=%s step=%03dh members=%d pf=%d cf=%d expected=50+1; marked for retry",
                run,
                int(STEPS[index]),
                len(records),
                pf_count,
                cf_count,
            )
            continue
        needed[index] = records

    sums = {index: np.zeros((26, 59), dtype=np.float64) for index in needed}
    sums_sq = {index: np.zeros((26, 59), dtype=np.float64) for index in needed}
    successes = {index: 0 for index in needed}
    remaining = {index: len(records) for index, records in needed.items()}
    step_sources: dict[int, set[int]] = {index: set() for index in needed}
    field_records = [
        (index, record)
        for index, records in needed.items()
        for record in records
    ]
    for index, record, decoded, error in decode_pipeline(
        field_records,
        executor,
        decode_executor,
        stats,
        max_in_flight=max(8, executor._max_workers * 2),
    ):
        if error is None:
            values = decoded.astype(np.float64, copy=False)
            sums[index] += values
            sums_sq[index] += values * values
            successes[index] += 1
            source = record.get("download_source", SOURCE_UNKNOWN)
            if source in (SOURCE_AWS, SOURCE_AZURE):
                step_sources[index].add(source)
        else:
            stats.add_failure()
            LOGGER.warning(
                "ENS field failed run=%s step=%03dh member=%s/%s: %s",
                run,
                int(STEPS[index]),
                record["type"],
                record.get("number"),
                error,
            )
        remaining[index] -= 1
        if remaining[index] == 0:
            count = successes[index]
            if count == 51:
                mean64 = sums[index] / count
                variance = np.maximum(sums_sq[index] / count - mean64 * mean64, 0.0)
                mean[index] = mean64.astype(np.float32)
                std[index] = np.sqrt(variance).astype(np.float32)
                nmem[index] = count
                missing_404[index] = False
                if len(step_sources[index]) == 1:
                    src[index] = next(iter(step_sources[index]))
                elif len(step_sources[index]) > 1:
                    src[index] = SOURCE_MIXED
                else:
                    src[index] = SOURCE_UNKNOWN
            else:
                mean[index] = np.nan
                std[index] = np.nan
                nmem[index] = 0
                missing_404[index] = False
                src[index] = SOURCE_UNKNOWN
                failed_steps.add(int(STEPS[index]))
                LOGGER.warning(
                    "ENS incomplete step run=%s step=%03dh nmem=%d; marked for retry",
                    run,
                    int(STEPS[index]),
                    count,
                )
            if np.any(nmem == 51) or np.any(missing_404):
                save_ens(partial_path, mean, std, nmem, missing_404, src)
    if ens_arrays_complete(mean, std, nmem, missing_404):
        save_ens(output_path, mean, std, nmem, missing_404, src)
        status = "complete_with_404" if np.any(missing_404) else "complete"
        source_steps = ens_source_steps(src, nmem, missing_404)
        update_ens_provenance_csv(lastmod_csv, run, source_steps)
        write_ens_run_status(
            run_status_csv,
            run,
            status,
            missing_404_forecast_steps(missing_404),
            [],
            source_steps,
        )
        return True, prefix

    if np.any(nmem == 51) or np.any(missing_404):
        save_ens(partial_path, mean, std, nmem, missing_404, src)
    source_steps = ens_source_steps(src, nmem, missing_404)
    update_ens_provenance_csv(lastmod_csv, run, source_steps)
    write_ens_run_status(
        run_status_csv,
        run,
        "failed_retry",
        missing_404_forecast_steps(missing_404),
        sorted(failed_steps),
        source_steps,
    )
    LOGGER.warning(
        "ENS run incomplete; saved only resumable partial run=%s failed_steps=%s",
        run,
        ",".join(f"{step:03d}" for step in sorted(failed_steps)),
    )
    return False, prefix


def gfs_run_prefix(run: dt.datetime) -> str:
    return f"gfs.{run:%Y%m%d}/{run:%H}/"


def discover_gfs_base(run: dt.datetime, stats: TransferStats) -> tuple[str, list[dict[str, str]]]:
    root = gfs_run_prefix(run)
    objects, common = s3_list(GFS_URL, root, delimiter="/", stats=stats)
    atmos = root + "atmos/"
    if atmos in common:
        return atmos, objects
    return root, objects


def gfs_idx_ranges(index_text: str, content_length: int | None) -> list[tuple[int, int]]:
    rows: list[tuple[int, str, str] | None] = []
    for line in index_text.splitlines():
        parts = line.rstrip().split(":")
        if len(parts) < 5:
            rows.append(None)
            continue
        try:
            offset = int(parts[1])
        except ValueError:
            rows.append(None)
            continue
        rows.append((offset, parts[3], parts[4]))
    valid_offsets = [row[0] if row is not None else None for row in rows]
    selected: list[tuple[int, int]] = []
    for index, row in enumerate(rows):
        if row is None or row[1] != "TMP" or not row[2].startswith("2 m above ground"):
            continue
        next_offset = next(
            (offset for offset in valid_offsets[index + 1 :] if offset is not None and offset > row[0]),
            None,
        )
        if next_offset is None and content_length is not None:
            next_offset = content_length
        if next_offset is not None and next_offset > row[0]:
            selected.append((row[0], next_offset - row[0]))
    return selected


def head_content_length(url: str) -> int:
    last_error: Exception | None = None
    for attempt in range(6):
        try:
            response = http_session().head(url, timeout=(15, 60))
            if response.status_code == 404:
                raise FileNotFoundError(f"404 {url}")
            if response.status_code == 200:
                return int(response.headers["Content-Length"])
            if response.status_code not in (408, 429, 500, 502, 503, 504):
                response.raise_for_status()
            last_error = requests.HTTPError(f"HTTP {response.status_code} for {url}")
        except FileNotFoundError:
            raise
        except (requests.RequestException, KeyError, ValueError) as exc:
            last_error = exc
        if attempt < 5:
            time.sleep(min(2**attempt, 30))
    raise RuntimeError(f"HEAD failed after 6 attempts: {url}: {last_error}") from last_error


def s3_last_modified(
    base_url: str,
    candidate_keys: tuple[str, ...],
    stats: TransferStats,
) -> tuple[str, str]:
    for key in candidate_keys:
        objects, _ = s3_list(base_url, key, stats=stats)
        found = next((item for item in objects if item["key"] == key), None)
        if found and found["last_modified"]:
            return found["last_modified"], key
    return "", ""


def gfs_step_descriptor(
    base: str,
    run: dt.datetime,
    step: int,
    stats: TransferStats,
) -> tuple[str, list[tuple[int, int]]]:
    grib_key = f"{base}gfs.t{run:%H}z.pgrb2.0p25.f{step:03d}"
    index_response = http_get(f"{GFS_URL}{grib_key}.idx", stats=stats)
    ranges = gfs_idx_ranges(index_response.text, None)
    if not ranges and ":TMP:2 m above ground:" in index_response.text:
        length = head_content_length(f"{GFS_URL}{grib_key}")
        ranges = gfs_idx_ranges(index_response.text, length)
    return f"{GFS_URL}{grib_key}", ranges


def process_gfs_run(
    run: dt.datetime,
    output_dir: Path,
    lastmod_csv: Path,
    executor: concurrent.futures.Executor,
    decode_executor: concurrent.futures.Executor,
    stats: TransferStats,
) -> tuple[bool, str]:
    output_path = output_dir / f"{run:%Y%m%d%H}.npz"
    base, _ = discover_gfs_base(run, stats)
    fallback = base + f"gfs.t{run:%H}z.pgrb2.0p25.f360"
    preferred = base + f"gfs.t{run:%H}z.pgrb2.0p25.f384"
    last_modified, selected_key = s3_last_modified(
        GFS_URL,
        (preferred, fallback),
        stats,
    )
    update_csv(
        lastmod_csv,
        "run",
        {
            "run": f"{run:%Y%m%d%H}",
            "lastmodified": last_modified,
            "lead": selected_key.rsplit("f", 1)[-1] if selected_key else "",
            "layout": base.removeprefix(gfs_run_prefix(run)),
        },
        ["run", "lastmodified", "lead", "layout"],
    )
    if gfs_is_complete(output_path):
        return True, base

    values = load_gfs_array(output_path)
    descriptor_futures: dict[concurrent.futures.Future[tuple[str, list[tuple[int, int]]]], int] = {}
    for index, step in enumerate(STEPS.tolist()):
        if np.all(np.isfinite(values[index])):
            continue
        descriptor_futures[
            executor.submit(gfs_step_descriptor, base, run, step, stats)
        ] = index

    needed: dict[int, tuple[str, list[tuple[int, int]]]] = {}
    for future in concurrent.futures.as_completed(descriptor_futures):
        index = descriptor_futures[future]
        try:
            url, ranges = future.result()
            if not ranges:
                LOGGER.warning(
                    "GFS TMP:2 m above ground missing run=%s step=f%03d",
                    run,
                    int(STEPS[index]),
                )
                continue
            if len(ranges) != 1:
                LOGGER.warning(
                    "GFS has %d TMP:2 m fields run=%s step=f%03d; using the first",
                    len(ranges),
                    run,
                    int(STEPS[index]),
                )
            needed[index] = (url, ranges[:1])
        except FileNotFoundError:
            LOGGER.warning("GFS file/index missing run=%s step=f%03d", run, int(STEPS[index]))
        except Exception as exc:
            LOGGER.warning("GFS index failed run=%s step=f%03d: %s", run, int(STEPS[index]), exc)

    field_records = [
        (
            index,
            {"url": url, "offset": ranges[0][0], "length": ranges[0][1]},
        )
        for index, (url, ranges) in needed.items()
    ]
    for index, _record, decoded, error in decode_pipeline(
        field_records,
        executor,
        decode_executor,
        stats,
        max_in_flight=max(8, executor._max_workers * 2),
    ):
        if error is None:
            values[index] = decoded
            atomic_save_npz(output_path, t=values, steps=STEPS)
        else:
            stats.add_failure()
            LOGGER.warning(
                "GFS field failed run=%s step=f%03d: %s",
                run,
                int(STEPS[index]),
                error,
            )
    if np.any(np.isfinite(values)):
        atomic_save_npz(output_path, t=values, steps=STEPS)
    return gfs_is_complete(output_path), base


def run_downloader(
    dataset: str,
    start: dt.date,
    end: dt.date,
    output_root: Path,
    workers: int,
    decode_workers: int,
) -> None:
    if start > end:
        raise ValueError("start date must not be after end date")
    if dataset == "ens":
        cycles = (0, 12)
        output_dir = output_root / "ens"
        lastmod_csv = output_root / "ens_lastmod.csv"
        run_status_csv: Path | None = output_root / "ens_run_status.csv"
        run_function = process_ens_run
    else:
        cycles = (6, 12)
        output_dir = output_root / "gfs"
        lastmod_csv = output_root / "gfs_lastmod.csv"
        run_status_csv = None
        run_function = process_gfs_run
    output_dir.mkdir(parents=True, exist_ok=True)
    lastmod_csv.parent.mkdir(parents=True, exist_ok=True)
    if dataset == "ens":
        quarantine_incomplete_ens_npz(output_dir)
        assert run_status_csv is not None
        unknown_provenance = migrate_legacy_ens_provenance(
            output_dir,
            lastmod_csv,
            run_status_csv,
        )
        LOGGER.info(
            "ENS provenance src encoding: 0=AWS,1=Azure,2=mixed,-1=unknown,-2=confirmed_404; "
            "complete NPZs without src=%d (NPZs left unchanged; CSV source marked unknown)",
            unknown_provenance,
        )
    runs, winter_total, summer_total = seasonal_runs(start, end, cycles)
    started = time.monotonic()
    stats = TransferStats()
    completed = 0
    winter_completed = 0
    summer_completed = 0
    LOGGER.info(
        "START dataset=%s seasonal_runs=%d winter_runs=%d summer_runs=%d dates=%s..%s cycles=%s download_workers=%d decode_workers=%d output=%s",
        dataset.upper(),
        len(runs),
        winter_total,
        summer_total,
        start,
        end,
        ",".join(f"{cycle:02d}z" for cycle in cycles),
        workers,
        decode_workers,
        output_dir,
    )
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=decode_workers,
        mp_context=multiprocessing.get_context("spawn"),
    ) as decode_executor, concurrent.futures.ThreadPoolExecutor(
        max_workers=workers,
        thread_name_prefix=f"{dataset}-range",
    ) as executor:
        for run, season in runs:
            try:
                complete, layout = run_function(
                    *(
                        (
                            run,
                            output_dir,
                            lastmod_csv,
                            run_status_csv,
                            executor,
                            decode_executor,
                            stats,
                        )
                        if dataset == "ens"
                        else (
                            run,
                            output_dir,
                            lastmod_csv,
                            executor,
                            decode_executor,
                            stats,
                        )
                    )
                )
                state = "complete" if complete else "partial-or-missing"
                if layout:
                    layout = layout.removeprefix(ens_run_prefix(run)) if dataset == "ens" else layout.removeprefix(gfs_run_prefix(run))
                LOGGER.info("RUN dataset=%s run=%s state=%s layout=%s", dataset.upper(), run, state, layout)
            except Exception as exc:
                stats.add_failure()
                LOGGER.exception("RUN failed dataset=%s run=%s: %s", dataset.upper(), run, exc)
            completed += 1
            if season == "WINTER":
                winter_completed += 1
            else:
                summer_completed += 1
            elapsed = time.monotonic() - started
            rate = completed / elapsed if elapsed else 0.0
            eta = (len(runs) - completed) / rate if rate else float("inf")
            winter_rate = winter_completed / elapsed if elapsed else 0.0
            winter_eta = (winter_total - winter_completed) / winter_rate if winter_rate else float("inf")
            season_completed = winter_completed if season == "WINTER" else summer_completed
            season_total = winter_total if season == "WINTER" else summer_total
            season_rate = season_completed / elapsed if elapsed else 0.0
            season_eta = (season_total - season_completed) / season_rate if season_rate else float("inf")
            transferred, failures = stats.snapshot()
            speed = transferred / max(elapsed, 1.0) / 1_000_000
            source_stats = stats.source_snapshot()
            aws_error_share = (
                source_stats["aws_errors"] / source_stats["aws_requests"]
                if source_stats["aws_requests"]
                else 0.0
            )
            azure_error_share = (
                source_stats["azure_errors"] / source_stats["azure_requests"]
                if source_stats["azure_requests"]
                else 0.0
            )
            azure_throttle_share = (
                source_stats["azure_throttle_errors"] / source_stats["azure_requests"]
                if source_stats["azure_requests"]
                else 0.0
            )
            LOGGER.info(
                "PROGRESS dataset=%s season=%s season_runs=%d/%d season_eta=%s winter_runs=%d/%d winter_eta=%s summer_runs=%d/%d runs=%d/%d elapsed=%s eta=%s throughput=%.2f MB/s bytes=%.2f GB failures=%d aws_http=%d aws_errors=%d aws_error_share=%.3f aws_429=%d aws_503=%d azure_http=%d azure_errors=%d azure_error_share=%.3f azure_throttle_share=%.3f azure_429=%d azure_503=%d azure_request_limit=%d fallback_requests=%d",
                dataset.upper(),
                season,
                season_completed,
                season_total,
                format_eta(season_eta),
                winter_completed,
                winter_total,
                format_eta(winter_eta),
                summer_completed,
                summer_total,
                completed,
                len(runs),
                format_eta(elapsed),
                format_eta(eta),
                speed,
                transferred / 1_000_000_000,
                failures,
                source_stats["aws_requests"],
                source_stats["aws_errors"],
                aws_error_share,
                source_stats["aws_429"],
                source_stats["aws_503"],
                source_stats["azure_requests"],
                source_stats["azure_errors"],
                azure_error_share,
                azure_throttle_share,
                source_stats["azure_429"],
                source_stats["azure_503"],
                source_stats["azure_request_limit"],
                source_stats["fallback_requests"],
            )
    LOGGER.info("FINISH dataset=%s", dataset.upper())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", choices=("ens", "gfs"))
    parser.add_argument("--start", type=dt.date.fromisoformat)
    parser.add_argument("--end", type=dt.date.fromisoformat)
    parser.add_argument("--workers", type=int, default=24)
    parser.add_argument("--decode-workers", type=int, default=2)
    parser.add_argument("--output-root", type=Path, default=Path.home() / "data" / "weather")
    args = parser.parse_args()
    default_start = START_DATE if args.dataset == "ens" else GFS_START_DATE
    start = args.start or default_start
    end = args.end or END_DATE
    run_downloader(
        args.dataset,
        start,
        end,
        args.output_root,
        args.workers,
        args.decode_workers,
    )


if __name__ == "__main__":
    main()
