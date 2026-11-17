"""Test whether a NYMEX Cloud adds information about MOEX's next 15-minute range."""

import argparse
from collections import deque
from contextlib import redirect_stdout
import os
from pathlib import Path

import numpy as np
import pandas as pd

from gas import CONFIG
import core
from replay_levels import END, MIN, MOEX_START, NY, read_moex


def detect_clouds(path):
    bars = pd.read_parquet(path, columns=["instrument_id", "volume", "open", "high", "low", "close"])
    bars = bars.sort_index().tz_convert(NY).loc["2026-06-01":END]
    if bars.index.has_duplicates:
        raise ValueError("NYMEX must have a unique front contract per minute")
    matching_hours = set(range(9 * 60 - 15, 13 * 60))
    history = deque(maxlen=CONFIG.LOOKBACK_PERIOD)
    last_contract = None
    signals = []
    with open(os.devnull, "w") as quiet, redirect_stdout(quiet):
        for bar in bars.itertuples():
            if last_contract != bar.instrument_id:
                last_contract = bar.instrument_id
                history.clear()
            stamp = int(bar.Index.timestamp())
            floor = CONFIG.SESSION_MIN_VOLUME.get(core.get_session(stamp, CONFIG)[0], CONFIG.MIN_VOLUME)
            if bar.volume < floor or bar.volume <= 0:
                continue
            candle = {"timestamp": stamp, "volume": bar.volume, "open": bar.open,
                      "high": bar.high, "low": bar.low, "close": bar.close}
            decision = bar.Index + 2 * MIN
            if len(history) == CONFIG.LOOKBACK_PERIOD and decision.hour * 60 + decision.minute in matching_hours:
                cloud = core.check_cloud(candle, list(history), CONFIG, min_volume=floor)
                if cloud and (not CONFIG.SKIP_NEUTRAL or cloud["direction"] != "NEUTRAL"):
                    signals.append(decision)
            history.append(candle)
    return pd.DatetimeIndex(signals, tz=NY)


def moex_ranges(path):
    # Keep the same previous-day contract selector as the Cloud/level replay.
    front = read_moex(path)
    tape = pd.read_parquet(path, columns=["begin", "secid", "volume", "open", "high", "low"])
    tape["time"] = pd.to_datetime(tape.pop("begin")).dt.tz_localize("Europe/Moscow").dt.tz_convert(NY)
    tape = tape.loc[(tape.volume > 0) & (tape.open > 0)].set_index(["time", "secid"])
    bars = tape.reindex(pd.MultiIndex.from_arrays([front.index, front.contract]))[["high", "low"]]
    bars = bars.set_axis(front.index)
    results = []
    for _, contract_bars in bars.groupby(front.index.tz_convert("Europe/Moscow").normalize()):
        # Emit missing minutes explicitly so each window spans real clock time.
        contract_bars = contract_bars.asfreq("min")
        highs = contract_bars.high.rolling(15, min_periods=13).max()
        lows = contract_bars.low.rolling(15, min_periods=13).min()
        ranges = ((highs - lows) / 0.001).round()
        result = pd.DataFrame({"before": ranges.shift(1), "after": ranges.shift(-14)})
        results.append(result)
    return pd.concat(results).sort_index()


def match(ranges, clouds, all_clouds=None):
    if all_clouds is None:
        all_clouds = clouds
    days = pd.date_range(MOEX_START, END, freq="D")
    hours = pd.DatetimeIndex([day + pd.Timedelta(hours=hour) for day in days for hour in range(9, 13)])
    rows = []
    for hour in hours.tz_localize(NY):
        cloud_at = clouds.searchsorted(hour)
        if cloud_at >= len(clouds) or clouds[cloud_at] >= hour + 60 * MIN:
            continue
        event = clouds[cloud_at]
        slots = pd.date_range(hour, periods=60, freq=MIN)
        historical_cloud = all_clouds.searchsorted(slots, side="right") - all_clouds.searchsorted(slots - 15 * MIN)
        available = ranges.reindex(slots)
        before = available.loc[event, "before"]
        diffs = (available.before - before).abs()
        distance = np.abs(slots - event)
        eligible = (historical_cloud == 0) & (distance >= 15 * MIN) & diffs.le(max(1, before * 0.2))
        candidates = pd.DataFrame({"difference": diffs, "distance": distance, "minute": slots})
        ranked = candidates.loc[eligible].sort_values(["difference", "distance", "minute"])
        if ranked.empty:
            rows.append((event, pd.NaT, before, np.nan, available.loc[event, "after"], np.nan))
            continue
        control = ranked.index[0]
        rows.append((event, control, before, available.loc[control, "before"],
                     available.loc[event, "after"], available.loc[control, "after"]))
    return pd.DataFrame(rows, columns=["cloud_at", "control_at", "cloud_pre", "control_pre",
                                       "cloud_post", "control_post"])


def summarize(label, events):
    paired = events.dropna()
    change = paired.cloud_post - paired.control_post
    daily = pd.DataFrame({"delta": change, "n": 1}).groupby(paired.cloud_at.dt.date).sum()
    rng = np.random.default_rng(20261118)
    picks = rng.integers(len(daily), size=(10_000, len(daily)))
    means = daily.delta.to_numpy()[picks].sum(axis=1) / daily.n.to_numpy()[picks].sum(axis=1)
    lo, hi = np.quantile(means, [0.025, 0.975])
    return {
        "window": label, "cloud_hours": len(events), "matched": events.control_at.notna().sum(),
        "scored": len(paired), "sessions": len(daily), "pre_cloud": paired.cloud_pre.median(),
        "pre_control": paired.control_pre.median(), "post_cloud": paired.cloud_post.median(),
        "post_control": paired.control_post.median(), "extra_range_mean": change.mean(),
        "ci_low": lo, "ci_high": hi,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nymex", type=Path, required=True)
    parser.add_argument("--moex", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    events = match(moex_ranges(args.moex), detect_clouds(args.nymex))
    pre_oct = events.cloud_at.dt.month.lt(10)
    results = pd.DataFrame([
        summarize("all", events), summarize("Jul–Sep", events.loc[pre_oct]),
        summarize("Oct–Nov", events.loc[~pre_oct]),
    ])
    events.to_csv(args.out / "cloud_risk_pairs.csv", index=False)
    results.to_csv(args.out / "cloud_risk_summary.csv", index=False)
    print(results.to_string(index=False))


if __name__ == "__main__":
    main()
