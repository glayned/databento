"""Reproduce PREREG_CLOUD_LEVEL.md with the alerts repository on PYTHONPATH."""

import argparse
from collections import deque
from contextlib import redirect_stdout
import os
from pathlib import Path

import numpy as np
import pandas as pd

import core
from gas import CONFIG


START = "2025-01-01"
END = "2026-11-13"
MOEX_START = "2026-07-01"
MIN = pd.Timedelta(minutes=1)
NY = "America/New_York"


def read_nymex(path):
    p = pd.read_parquet(path, columns=["instrument_id", "open", "high", "low", "close", "volume"])
    p = p.rename(columns={"instrument_id": "contract"}).sort_index().tz_convert(NY)
    p = p.loc["2024-12-01":END]
    p = p.loc[p.volume > 0]
    if p.index.has_duplicates:
        raise ValueError("NYMEX archive must have one front contract per minute")
    return p


def level_events(prices):
    minutes = prices.between_time("09:00", "14:29").copy()
    minutes["day"] = minutes.index.tz_localize(None).normalize()
    sessions = minutes.groupby("day").agg(
        session_high=("high", "max"), prior_contract=("contract", "first"),
        bars=("close", "size"), contract_count=("contract", "nunique"),
    )
    levels = sessions[["session_high", "prior_contract"]].where(
        sessions.bars.ge(300) & sessions.contract_count.eq(1), np.nan
    ).shift().rename(columns={"session_high": "level"})
    bars = minutes.resample("15min").agg(
        high=("high", "max"), close=("close", "last"), contract=("contract", "first"),
        n=("close", "size"), contract_count=("contract", "nunique"),
    )
    bars = bars.between_time("09:00", "13:00").loc[START:END].copy()
    bars["day"] = bars.index.tz_localize(None).normalize()
    bars = bars.join(levels, on="day")
    qualifies = (
        bars.n.ge(12) & bars.contract_count.eq(1) & bars.contract.eq(bars.prior_contract)
        & bars.high.gt(bars.level) & bars.close.lt(bars.level)
    )
    events = bars.loc[qualifies].drop_duplicates("day").copy()
    events["decision"] = events.index + 16 * MIN
    return events[["day", "level", "contract", "decision"]]


def cloud_filter(prices, events):
    touch_windows = {}
    for event in events.itertuples():
        for age in range(15, -1, -1):
            mark = event.decision - (age + 2) * MIN
            # Every setup has a unique day. Bind a window to that day's level.
            touch_windows[int(mark.timestamp())] = event.Index, event.level, event.contract
    confirmations = {}
    history = deque(maxlen=CONFIG.LOOKBACK_PERIOD)
    last_contract = None
    with open(os.devnull, "w") as quiet, redirect_stdout(quiet):
        for row in prices.itertuples():
            if row.contract != last_contract:
                history.clear()
                last_contract = row.contract
            stamp = int(row.Index.timestamp())
            session = core.get_session(stamp, CONFIG)[0]
            minimum = CONFIG.SESSION_MIN_VOLUME.get(session, CONFIG.MIN_VOLUME)
            if row.volume < minimum:
                continue
            bar = {"timestamp": stamp, "open": row.open, "high": row.high,
                   "low": row.low, "close": row.close, "volume": row.volume}
            match = touch_windows.get(stamp)
            if match is not None:
                key, level, contract = match
                if contract == row.contract and row.low <= level <= row.high:
                    cloud = core.check_cloud(bar, list(history), CONFIG, min_volume=minimum)
                    if cloud and (not CONFIG.SKIP_NEUTRAL or cloud["direction"] != "NEUTRAL"):
                        confirmations[key] = row.Index, cloud["spike"], cloud["direction"]
            history.append(bar)
    c = pd.DataFrame.from_dict(confirmations, orient="index", columns=["cloud_bar", "spike", "direction"])
    trace = events.join(c)
    trace["cloud"] = trace.cloud_bar.notna()
    return trace


def read_moex(path):
    bars = pd.read_parquet(path, columns=["begin", "open", "volume", "secid"])
    bars.index = pd.DatetimeIndex(pd.to_datetime(bars.pop("begin"))).tz_localize("Europe/Moscow")
    bars = bars.loc[(bars.volume > 0) & (bars.open > 0)].sort_index()
    bars["moex_day"] = bars.index.normalize()
    totals = bars.groupby(["moex_day", "secid"], as_index=False).volume.sum()
    leaders = totals.sort_values(["moex_day", "volume", "secid"], ascending=[True, False, True])
    prior_leader = leaders.drop_duplicates("moex_day").set_index("moex_day").secid.shift()
    front = bars.loc[bars.secid.eq(bars.moex_day.map(prior_leader))].rename(columns={"secid": "contract"})
    if front.index.has_duplicates:
        raise ValueError("MOEX archive must give a unique minute for the chosen contract")
    return front.tz_convert(NY)


def fill(prices, time):
    position = prices.index.searchsorted(time)
    if position >= len(prices) or prices.index[position] >= time + 3 * MIN:
        return None, None
    return prices.index[position], prices.iloc[position]


def outcomes(signals, prices, same_signal_contract):
    rows = []
    for s in signals.itertuples():
        opened, a = fill(prices, s.decision)
        closed, b = (None, None) if a is None else fill(prices, opened + 60 * MIN)
        gross = np.nan
        state = "no_entry"
        name = a.contract if a is not None else None
        if a is not None:
            state = "no_exit"
            if b is not None:
                state = "roll"
                if a.contract == b.contract and (not same_signal_contract or a.contract == s.contract):
                    gross = round((a.open - b.open) / 0.001, 8)
                    state = "closed"
        rows.append((opened, closed, name, state, gross))
    trace = pd.DataFrame(rows, index=signals.index, columns=[
        "entry_at", "exit_at", "execution_contract", "status", "gross_ticks",
    ])
    return signals.join(trace)


def summary(label, trace):
    closed = trace.loc[trace.status.eq("closed")].copy()
    net = closed.gross_ticks - 3
    delta = net.where(closed.cloud, 0) - net
    weekly = pd.DataFrame({"delta": delta, "n": 1}).groupby(
        closed.day.dt.to_period("W")
    ).sum()
    interval = np.array([np.nan, np.nan])
    if len(weekly) >= 2:
        rng = np.random.default_rng(20261118)
        take = rng.integers(len(weekly), size=(10_000, len(weekly)))
        sample_sum = weekly.delta.to_numpy()[take].sum(axis=1)
        sample_n = weekly.n.to_numpy()[take].sum(axis=1)
        interval = np.quantile(sample_sum / sample_n, [0.025, 0.975])
    return {
        "window": label, "signals": len(trace), "priced": len(closed),
        "cloud_fills": int(closed.cloud.sum()), "cloud_missing_fills": int(trace.cloud.sum() - closed.cloud.sum()),
        "base_net": net.sum(), "cloud_net": net.loc[closed.cloud].sum(),
        "base_per_event": net.mean(), "cloud_per_event": net.where(closed.cloud, 0).mean(),
        "base_at_6": (net - 3).sum(), "cloud_at_6": (net.loc[closed.cloud] - 3).sum(),
        "delta_per_event": delta.mean(), "delta_95_lo": interval[0], "delta_95_hi": interval[1],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nymex", type=Path, required=True)
    parser.add_argument("--moex", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    print(f"alerts: LOOKBACK_PERIOD={CONFIG.LOOKBACK_PERIOD}, CLOUD_THRESHOLD={CONFIG.CLOUD_THRESHOLD}")
    prices = read_nymex(args.nymex)
    signals = cloud_filter(prices, level_events(prices))
    ny = outcomes(signals, prices, same_signal_contract=True)
    mo = outcomes(signals.loc[MOEX_START:], read_moex(args.moex), same_signal_contract=False)
    stats = pd.DataFrame([
        summary("NYMEX 2025", ny.loc["2025"]), summary("NYMEX 2026", ny.loc["2026"]),
        summary("NYMEX all", ny), summary("NYMEX same dates as MOEX window", ny.loc[MOEX_START:]),
        summary("MOEX", mo),
    ])
    args.out.mkdir(exist_ok=True, parents=True)
    stats.to_csv(args.out / "cloud_level_summary.csv", index=False)
    ny.to_csv(args.out / "cloud_level_nymex.csv", index_label="signal_m15")
    mo.to_csv(args.out / "cloud_level_moex.csv", index_label="signal_m15")
    print(stats.to_string(index=False))


if __name__ == "__main__":
    main()
