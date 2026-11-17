"""Replay all five Cloud candle labels on recent NYMEX and MOEX data."""

import argparse
from collections import deque
from contextlib import redirect_stdout
import os
from pathlib import Path

import numpy as np
import pandas as pd

import core
from gas import CONFIG
from replay_levels import MIN, MOEX_START, NY, fill, read_moex, read_nymex
from cloud_risk import match, moex_ranges


LABELS = ("exhaustion", "rejection", "absorption", "breakout", "default")


def predicted_side(label, bar, direction):
    trend = int(bar.close > bar.open) - int(bar.close < bar.open)
    if label == "exhaustion":
        return -trend
    if label == "breakout":
        return trend
    if label == "rejection":
        upper = bar.high - max(bar.open, bar.close)
        lower = min(bar.open, bar.close) - bar.low
        return int(round(lower / 0.001)) - int(round(upper / 0.001))
    return {"BUY": 1, "SELL": -1, "NEUTRAL": 0}[direction]


def detect(prices):
    history = deque(maxlen=CONFIG.LOOKBACK_PERIOD)
    last_contract = None
    signals = []
    with open(os.devnull, "w") as quiet, redirect_stdout(quiet):
        for bar in prices.itertuples():
            if bar.contract != last_contract:
                history.clear()
                last_contract = bar.contract
            stamp = int(bar.Index.timestamp())
            session = core.get_session(stamp, CONFIG)[0]
            min_volume = CONFIG.SESSION_MIN_VOLUME.get(session, CONFIG.MIN_VOLUME)
            if bar.volume < min_volume:
                continue
            time = bar.Index + 2 * MIN
            minute = time.hour * 60 + time.minute
            if 525 <= minute < 780 and len(history) == CONFIG.LOOKBACK_PERIOD:
                fields = {"timestamp": stamp, **{name: getattr(bar, name)
                          for name in ("open", "high", "low", "close", "volume")}}
                event = core.check_cloud(fields, list(history), CONFIG, min_volume=min_volume)
                if event and (not CONFIG.SKIP_NEUTRAL or event["direction"] != "NEUTRAL"):
                    label = event["candle_label"]
                    side = int(np.sign(predicted_side(label, bar, event["direction"])))
                    signals.append((time, label, side, bar.contract, event["direction"]))
            history.append({"volume": bar.volume})
    c = pd.DataFrame(signals, columns=["time", "label", "side", "contract", "alert_direction"])
    return c.set_index("time").loc["2025":].sort_index()


def trades(prices, setups, same_signal_contract):
    stats = []
    for s in setups.itertuples():
        if s.side == 0:
            continue
        opened, a = fill(prices, s.Index)
        if a is None:
            continue
        closed, b = fill(prices, opened + 15 * MIN)
        if b is None or a.contract != b.contract:
            continue
        if same_signal_contract and a.contract != s.contract:
            continue
        gross = round(s.side * (b.open - a.open) / 0.001, 8)
        stats.append((s.Index, s.label, s.side, opened, closed, a.contract, gross))
    return pd.DataFrame(stats, columns=["signal", "label", "side", "opened", "closed", "contract", "gross"])


def interval(returns, dates):
    data = pd.DataFrame({"value": returns.to_numpy(), "n": 1, "day": dates})
    days = data.groupby("day")[["value", "n"]].sum()
    if len(days) < 20:
        return len(days), np.nan, np.nan
    rng = np.random.default_rng(20261118)
    draws = rng.integers(len(days), size=(10_000, len(days)))
    estimates = days.value.to_numpy()[draws].sum(axis=1) / days.n.to_numpy()[draws].sum(axis=1)
    return len(days), *np.quantile(estimates, [0.0025, 0.9975])


def direction_summary(window, setup, filled):
    rows = []
    for label in LABELS:
        n = setup.label.eq(label).sum()
        eligible = (setup.label.eq(label) & setup.side.ne(0)).sum()
        g = filled.loc[filled.label.eq(label)]
        net = g.gross - 3
        days, low, high = interval(net, pd.to_datetime(g.signal, utc=True).dt.tz_convert(NY).dt.date.to_numpy())
        rows.append((window, label, n, eligible, len(g), days, net.mean(), net.sum(),
                     (g.gross - 6).mean(), low, high))
    return pd.DataFrame(rows, columns=["window", "label", "signals", "eligible", "fills", "days",
                                       "net_mean", "net_total", "net_mean_at_6", "ci_low", "ci_high"])


def range_summary(label, paired):
    g = paired.dropna()
    diff = g.cloud_post - g.control_post
    days, low, high = interval(diff, pd.to_datetime(g.cloud_at, utc=True).dt.tz_convert(NY).dt.date.to_numpy())
    return (label, len(paired), len(g), days, g.cloud_pre.median(), g.control_pre.median(),
            g.cloud_post.median(), g.control_post.median(), diff.mean(), low, high)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nymex", type=Path, required=True)
    parser.add_argument("--moex", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)

    ny = read_nymex(args.nymex)
    mo = read_moex(args.moex)
    all_clouds = detect(ny)
    decisions = all_clouds.between_time("09:00", "12:59").copy()
    decisions["hour"] = decisions.index.floor("h")
    decisions = decisions.drop_duplicates(["hour", "label"])
    moex_decisions = decisions.loc[MOEX_START:]
    ny_trades = trades(ny, decisions, same_signal_contract=True)
    mo_trades = trades(mo, moex_decisions, same_signal_contract=False)
    years = pd.to_datetime(ny_trades.signal, utc=True).dt.year
    directional = pd.concat([
        direction_summary("NYMEX 2025", decisions.loc["2025"], ny_trades.loc[years.eq(2025)]),
        direction_summary("NYMEX 2026", decisions.loc["2026"], ny_trades.loc[years.eq(2026)]),
        direction_summary("MOEX", moex_decisions, mo_trades),
    ], ignore_index=True)

    moex_range = moex_ranges(args.moex)
    ranged = []
    traces = []
    for label in LABELS:
        clocks = moex_decisions.loc[moex_decisions.label.eq(label)].index
        paired = match(moex_range, clocks, all_clouds=all_clouds.index)
        ranged.append(range_summary(label, paired))
        paired["label"] = label
        traces.append(paired)
    ranges = pd.DataFrame(ranged, columns=[
        "label", "signals", "pairs", "days", "pre_cloud", "pre_control",
        "post_cloud", "post_control", "mean_added_range", "ci_low", "ci_high",
    ])
    for name, df in [("direction", directional), ("ranges", ranges),
                     ("range_trace", pd.concat(traces)), ("nymex_trace", ny_trades), ("moex_trace", mo_trades)]:
        df.to_csv(args.out / f"{name}.csv", index=False)
    print(directional.to_string(index=False))
    print(ranges.to_string(index=False))


if __name__ == "__main__":
    main()
