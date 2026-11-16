#!/usr/bin/env python3
"""Run small-sample technical checks before starting the full archive download."""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import logging
from collections import Counter
from pathlib import Path
from typing import Any

import eccodes
import numpy as np

import download_archives as archive


def read_ens_sample(
    run: dt.datetime,
    step: int,
    expected_layout: str,
    executor: concurrent.futures.Executor,
    stats: archive.TransferStats,
) -> tuple[np.ndarray, int, str, list[dict[str, Any]], list[str], dict[str, Any]]:
    objects, _ = archive.s3_list(archive.ENS_URL, archive.ens_run_prefix(run), stats=stats)
    prefix, selected_objects = archive.choose_ens_prefix(objects)
    if prefix is None:
        raise RuntimeError(f"No IFS ENS archive prefix listed for {run}")
    if expected_layout not in prefix:
        raise RuntimeError(f"Expected ENS layout {expected_layout!r}, found {prefix!r}")
    records, index_keys = archive.ens_step_records(
        prefix,
        run,
        step,
        {item["key"] for item in selected_objects},
        stats,
    )
    if not records:
        raise RuntimeError(f"No 2t cf/pf index records for {run} +{step}h")
    counts = Counter(record["type"] for record in records)
    samples: list[np.ndarray] = []
    futures = {
        executor.submit(
            archive.fetch_range,
            record["url"],
            record["offset"],
            record["length"],
            stats,
        ): record
        for record in records
    }
    failed: list[str] = []
    first_record = records[0]
    for future in concurrent.futures.as_completed(futures):
        record = futures[future]
        try:
            samples.append(future.result())
        except Exception as exc:
            failed.append(f'{record["type"]}/{record.get("number")}: {exc}')
    if failed:
        raise RuntimeError(f"ENS sample field errors for {run}: " + "; ".join(failed[:3]))
    if len(samples) != 51:
        raise RuntimeError(f"ENS sample had {len(samples)} decoded members, expected 51")
    field_mean = np.mean(np.stack(samples), axis=0, dtype=np.float64).astype(np.float32)
    return field_mean, len(samples), prefix, records, index_keys, {
        "pf_count": counts.get("pf", 0),
        "cf_count": counts.get("cf", 0),
        "first_record": first_record,
    }


def grid_metadata(record: dict[str, Any], stats: archive.TransferStats) -> dict[str, Any]:
    payload_response = archive.http_get(
        record["url"],
        headers={
            "Range": f'bytes={record["offset"]}-{record["offset"] + record["length"] - 1}'
        },
        allow_range=True,
        stats=stats,
    )
    gid = eccodes.codes_new_from_message(payload_response.content)
    try:
        keys = (
            "gridType",
            "Ni",
            "Nj",
            "latitudeOfFirstGridPointInDegrees",
            "longitudeOfFirstGridPointInDegrees",
            "latitudeOfLastGridPointInDegrees",
            "longitudeOfLastGridPointInDegrees",
            "iDirectionIncrementInDegrees",
            "jDirectionIncrementInDegrees",
            "iScansNegatively",
            "jScansPositively",
            "jPointsAreConsecutive",
            "alternativeRowScanning",
        )
        result = {}
        for key in keys:
            try:
                result[key] = eccodes.codes_get(gid, key)
            except Exception:
                result[key] = None
        lats = np.asarray(eccodes.codes_get_array(gid, "latitudes"), dtype=np.float64)
        lons = np.asarray(eccodes.codes_get_array(gid, "longitudes"), dtype=np.float64)
        result["decoded_points"] = int(lats.size)
        result["latitude_range"] = [float(lats.min()), float(lats.max())]
        result["longitude_range_as_encoded"] = [float(lons.min()), float(lons.max())]
        result["longitude_range_0_360"] = [
            float((lons % 360.0).min()),
            float((lons % 360.0).max()),
        ]
        result["target_grid_points"] = int(archive.nearest_grid_indices(gid).size)
        return result
    finally:
        eccodes.codes_release(gid)


def read_gfs_sample(
    run: dt.datetime,
    step: int,
    executor: concurrent.futures.Executor,
    stats: archive.TransferStats,
) -> tuple[np.ndarray, str, dict[str, Any], dict[str, Any]]:
    base, _ = archive.discover_gfs_base(run, stats)
    url, ranges = archive.gfs_step_descriptor(base, run, step, stats)
    if not ranges:
        raise RuntimeError(f"GFS TMP:2 m above ground missing for {run} f{step:03d}")
    offset, length = ranges[0]
    field = executor.submit(archive.fetch_range, url, offset, length, stats).result()
    record = {
        "url": url,
        "offset": offset,
        "length": length,
    }
    return field, base, record, {"range_count": len(ranges), "selected_range": [offset, length]}


def run_validation() -> str:
    report: list[str] = []
    stats = archive.TransferStats()
    beta_run = dt.datetime(2023, 1, 18, 0)
    p25_run = dt.datetime(2025, 1, 18, 0)
    step = 24
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=32,
        thread_name_prefix="weather-validation",
    ) as executor:
        beta_mean, beta_n, beta_prefix, beta_records, beta_indexes, beta_counts = read_ens_sample(
            beta_run, step, "0p4-beta", executor, stats
        )
        p25_mean, p25_n, p25_prefix, p25_records, p25_indexes, p25_counts = read_ens_sample(
            p25_run, step, "0p25", executor, stats
        )
        gfs_mean, gfs_base, gfs_record, gfs_range_info = read_gfs_sample(
            beta_run, step, executor, stats
        )
        beta_grid = grid_metadata(beta_counts["first_record"], stats)
        p25_grid = grid_metadata(p25_counts["first_record"], stats)
        gfs_grid = grid_metadata(gfs_record, stats)

        early_gfs_run = dt.datetime(2021, 1, 1, 0)
        modern_gfs_run = dt.datetime(2025, 1, 18, 0)
        early_gfs_base, _ = archive.discover_gfs_base(early_gfs_run, stats)
        modern_gfs_base, _ = archive.discover_gfs_base(modern_gfs_run, stats)

    chicago = float(beta_mean[42 - 25, -88 - (-125)])
    houston = float(beta_mean[30 - 25, -95 - (-125)])
    chicago_c = chicago - 273.15
    houston_c = houston - 273.15
    flat_ens = beta_mean.ravel().astype(np.float64)
    flat_gfs = gfs_mean.ravel().astype(np.float64)
    correlation = float(np.corrcoef(flat_ens, flat_gfs)[0, 1])
    signed_difference = float(np.mean(flat_ens - flat_gfs))
    mean_absolute_difference = float(np.mean(np.abs(flat_ens - flat_gfs)))
    points = int(flat_ens.size)

    report.extend(
        [
            "Public AWS 2 m temperature archive validation (no market data or NG prices used)",
            f"target grid: latitudes {archive.LATITUDES[0]:g}..{archive.LATITUDES[-1]:g} "
            f"({archive.LATITUDES.size}), longitudes {archive.LONGITUDES[0]:g}.."
            f"{archive.LONGITUDES[-1]:g} ({archive.LONGITUDES.size}), "
            f"{points} points",
            "",
            "ENS layout and member validation:",
            f"2023-01-18 00z step24: prefix={beta_prefix}",
            f"  decoded members={beta_n} (pf={beta_counts['pf_count']}, cf={beta_counts['cf_count']}); "
            f"index files={','.join(Path(k).name for k in beta_indexes)}",
            f"  42N,-88E Chicago={chicago:.2f} K ({chicago_c:.2f} C); "
            f"30N,-95E Houston={houston:.2f} K ({houston_c:.2f} C)",
            f"2025-01-18 00z step24: prefix={p25_prefix}",
            f"  decoded members={p25_n} (pf={p25_counts['pf_count']}, cf={p25_counts['cf_count']}); "
            f"index files={','.join(Path(k).name for k in p25_indexes)}",
            "  cf GRIB file(s)="
            + ",".join(
                sorted(
                    {
                        Path(record["url"]).name
                        for record in p25_records
                        if record["type"] == "cf"
                    }
                )
            ),
            "",
            "GFS layout checks from S3 listing:",
            f"2021-01-01 00z base={early_gfs_base}",
            f"2025-01-18 00z base={modern_gfs_base}",
            f"2023-01-18 00z f024 base={gfs_base}; TMP ranges={gfs_range_info['range_count']}, "
            f"selected bytes={gfs_range_info['selected_range'][1]}",
            "",
            "Grid metadata read from GRIB messages (target nodes mapped from actual encoded coordinates):",
            "ENS 0p4-beta: " + json.dumps(beta_grid, sort_keys=True),
            "ENS 0p25: " + json.dumps(p25_grid, sort_keys=True),
            "GFS: " + json.dumps(gfs_grid, sort_keys=True),
            "",
            "Same 2023-01-18 00z run, +24h valid time:",
            f"ENS-mean vs GFS over {points} target points: correlation={correlation:.6f}, "
            f"mean signed difference={signed_difference:.3f} K, "
            f"mean absolute difference={mean_absolute_difference:.3f} K",
            "",
            f"validation transfer total={stats.snapshot()[0] / 1_000_000:.1f} MB",
        ]
    )
    checks = {
        "target size": points == 1534,
        "ENS 0p4-beta member count": beta_n == 51
        and beta_counts["pf_count"] == 50
        and beta_counts["cf_count"] == 1,
        "ENS 0p25 member count": p25_n == 51
        and p25_counts["pf_count"] == 50
        and p25_counts["cf_count"] == 1,
        "winter Chicago plausible": -35.0 <= chicago_c <= 12.0,
        "Houston warmer than Chicago": houston_c > chicago_c,
        "Houston winter plausible": -10.0 <= houston_c <= 25.0,
        "ENS/GFS correlation": correlation > 0.95,
        "ENS/GFS mean absolute difference": mean_absolute_difference < 2.0,
    }
    report.extend(["", "Acceptance checks:"])
    report.extend(f"{'PASS' if passed else 'FAIL'} {name}" for name, passed in checks.items())
    return "\n".join(report)


if __name__ == "__main__":
    result = run_validation()
    print(result)
    report_path = Path(__file__).with_name("validation_report.txt")
    report_path.write_text(result + "\n")
    print(f"\nreport saved to {report_path}")
    if "\nFAIL " in result:
        raise SystemExit(1)
