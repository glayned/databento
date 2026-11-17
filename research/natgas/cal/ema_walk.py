"""NG calendar short with fixed and quarterly EMA filters. See PREREG_EMA.md."""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd


NY = "America/New_York"
FIRST_EVAL = "2014-01-01"
LAST_DAY = "2026-11-13"
RULES = ("base", "ema", "adaptive")
FIXED_HOLIDAYS = {(1, 1), (6, 19), (7, 4), (12, 24), (12, 25)}


def calendar_day(day):
    thanksgiving = day.month == 11 and day.weekday() == 3 and 22 <= day.day <= 28
    return day.weekday() in (2, 3) and (day.month, day.day) not in FIXED_HOLIDAYS and not thanksgiving


def feature_table(prices):
    # Track consecutive segments even if an instrument reappears after a roll.
    contract = prices.instrument_id
    segments = contract.ne(contract.shift()).cumsum().rename("segment")
    bars = prices.groupby([prices.index.floor("30min"), segments]).agg(
        contract=("instrument_id", "first"), high=("high", "max"),
        low=("low", "min"), close=("close", "last"),
    ).reset_index(level="segment")
    bars = bars.loc[~bars.index.duplicated(keep=False)].copy()
    by_segment = bars.groupby("segment")
    prior = by_segment.close.shift()
    tr = pd.concat([bars.high - bars.low, (bars.high - prior).abs(), (bars.low - prior).abs()], axis=1)
    bars["tr"] = tr.max(axis=1)
    atr = by_segment.tr.transform(lambda x: x.ewm(alpha=1 / 14, adjust=False).mean())
    fast = by_segment.close.transform(lambda x: x.ewm(span=20, adjust=False).mean())
    slow = by_segment.close.transform(lambda x: x.ewm(span=60, adjust=False).mean())
    bars["ema_score"] = ((fast - slow) / atr).where((atr > 0) & (by_segment.cumcount() >= 59))
    bars.index += pd.Timedelta(minutes=30)
    return bars[["contract", "ema_score"]]


def window_fills(prices, days):
    local = prices.index.tz_convert(NY)
    minutes = local.hour * 60 + local.minute
    keep = ((minutes >= 540) & (minutes < 550)) | ((minutes >= 868) & (minutes < 878))
    keep &= local.weekday.isin([2, 3])
    selected = prices.loc[keep, ["contract", "open"]].copy()
    selected["fill_at"] = selected.index
    selected["day"] = local[keep].tz_localize(None).normalize()
    entry = selected.loc[minutes[keep] < 550].groupby("day").first()
    exit_ = selected.loc[minutes[keep] >= 868].groupby("day").first()
    calendar = pd.DatetimeIndex([day for day in days if calendar_day(day)], name="day")
    pairs = entry.join(exit_, how="outer", lsuffix="_in", rsuffix="_out").reindex(calendar)
    pairs["status"] = np.select(
        [pairs.open_in.isna() & pairs.open_out.isna(), pairs.open_in.isna(),
         pairs.open_out.isna(), pairs.contract_in.ne(pairs.contract_out)],
        ["no_pair", "no_entry", "no_exit", "roll"], default="closed",
    )
    pairs["gross_ticks"] = ((pairs.open_in - pairs.open_out) / 0.001).round(8).where(pairs.status.eq("closed"))
    return pairs


def read_nymex(path):
    prices = pd.read_parquet(path, columns=["open", "high", "low", "close", "volume", "instrument_id"])
    prices = prices.loc[(prices.volume > 0) & (prices.open > 0)].sort_index()
    if prices.index.has_duplicates:
        raise ValueError("NYMEX must have one front instrument per timestamp")
    prices = prices.loc[:pd.Timestamp(LAST_DAY, tz=NY) + pd.DateOffset(days=1) - pd.Timedelta(minutes=1)]
    first_day = prices.index.min().tz_convert(NY).date()
    days = pd.date_range(first_day, LAST_DAY)
    pairs = window_fills(prices.rename(columns={"instrument_id": "contract"}), days)
    bars = feature_table(prices)
    decision = (pairs.index + pd.Timedelta(hours=9)).tz_localize(NY)
    result = bars.reindex(decision)
    # Bind the feature to the exact instrument on the entry side of the replay.
    pairs["ema_score"] = result.ema_score.where(result.contract.to_numpy() == pairs.contract_in.to_numpy()).to_numpy()
    pairs["feature_due"] = decision
    return pairs


def quarter_models(nymex):
    out = []
    quarters = pd.period_range(FIRST_EVAL, LAST_DAY, freq="Q")
    for quarter in quarters:
        start = quarter.start_time
        lo = start - pd.DateOffset(months=36)
        train = nymex.loc[(nymex.index >= lo) & (nymex.index < start)].dropna(
            subset=["gross_ticks", "ema_score"]
        )
        x = train.ema_score
        sd = x.std(ddof=0)
        if len(train) >= 200 and sd > 0:
            z = (x - x.mean()) / sd
            net = train.gross_ticks - 3
            slope = (z * (net - net.mean())).sum() / ((z ** 2).sum() + 100)
            out.append({
                "quarter": str(quarter), "train_start": lo, "train_last": train.index.max(),
                "n": len(train), "feature_mean": x.mean(), "sd": sd,
                "intercept_ticks": net.mean(), "slope": slope,
            })
    columns = ["quarter", "train_start", "train_last", "n", "feature_mean", "sd", "intercept_ticks", "slope"]
    return pd.DataFrame(out, columns=columns).set_index("quarter")


def select(nymex, models):
    stage = nymex.loc[FIRST_EVAL:LAST_DAY].copy()
    q = stage.index.to_period("Q").astype(str)
    model = models.reindex(q).set_axis(stage.index)
    stage["prediction_ticks"] = model.intercept_ticks + model.slope * (
        (stage.ema_score - model.feature_mean) / model.sd
    )
    stage["base"] = True
    stage["ema"] = stage.ema_score < 0
    stage["adaptive"] = stage.prediction_ticks > 0
    return stage


def read_moex(path, days):
    prices = pd.read_parquet(path, columns=["begin", "open", "volume", "secid"])
    prices.index = pd.to_datetime(prices.pop("begin")).dt.tz_localize("Europe/Moscow")
    prices = prices.loc[(prices.volume > 0) & (prices.open > 0)].sort_index()
    prices["day"] = prices.index.normalize()
    daily = prices.groupby(["day", "secid"], as_index=False).volume.sum()
    leader = daily.sort_values(["day", "volume", "secid"], ascending=[True, False, True])
    front = leader.drop_duplicates("day").set_index("day").secid.shift()
    selected = prices.loc[prices.secid.eq(prices.day.map(front))]
    return window_fills(selected.rename(columns={"secid": "contract"}), days)


def paired_interval(diff):
    weeks = diff.groupby(diff.index.to_period("W")).agg(["sum", "size"])
    totals = weeks.reindex(pd.period_range(weeks.index.min(), weeks.index.max(), freq="W"), fill_value=0)
    blocks = 4
    count = len(totals)
    rng = np.random.default_rng(20261118)
    starts = rng.integers(count - blocks + 1, size=(10_000, (count + blocks - 1) // blocks))
    samples = (starts[:, :, None] + np.arange(blocks)).reshape(10_000, -1)[:, :count]
    draw_sum = totals["sum"].to_numpy()[samples].sum(axis=1)
    draw_n = totals["size"].to_numpy()[samples].sum(axis=1)
    return np.quantile(draw_sum / draw_n, [0.0125, 0.9875])


def summaries(venue, trace):
    subsets = {"all": trace}
    if venue == "NYMEX":
        subsets.update({"2014–2023": trace.loc[:"2023"], "2024–2026": trace.loc["2024":]})
    subsets.update({str(year): x for year, x in trace.groupby(trace.index.year)})
    stats = []
    for period, stage in subsets.items():
        priced = stage.loc[stage.status.eq("closed")]
        for rule in RULES:
            kept = priced[rule].astype(bool)
            pnl = priced.loc[kept, "gross_ticks"] - 3
            net_by_day = (priced.gross_ticks - 3).where(kept, 0)
            equity = np.r_[0, net_by_day.cumsum()]
            stats.append({
                "venue": venue, "period": period, "rule": rule,
                "opportunities": len(priced), "unpriced": len(stage) - len(priced),
                "fills": len(pnl), "net_ticks": pnl.sum(), "net_per_opportunity": net_by_day.mean(),
                "net_per_fill": pnl.mean(), "net_at_6_ticks": pnl.sum() - 3 * len(pnl),
                "trim_top5": pnl.nsmallest(len(pnl) - int(np.ceil(len(pnl) * 0.05))).sum(),
                "max_drawdown": (np.maximum.accumulate(equity) - equity).max(),
            })
    return pd.DataFrame(stats)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nymex", type=Path, required=True)
    parser.add_argument("--moex", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    nymex = read_nymex(args.nymex)
    models = quarter_models(nymex)
    trades = select(nymex, models)
    moex_rules = trades.loc["2026-07-01":, ["base", "ema", "adaptive", "ema_score", "prediction_ticks"]]
    moex = moex_rules.join(read_moex(args.moex, moex_rules.index), how="left")
    results = pd.concat([summaries("NYMEX", trades), summaries("MOEX", moex)], ignore_index=True)
    recent = trades.loc["2024":].query("status == 'closed'")
    pnl = recent.gross_ticks - 3
    comparisons = []
    for against in ("base", "ema"):
        delta = pnl * (recent.adaptive.astype(int) - recent[against].astype(int))
        low, high = paired_interval(delta)
        comparisons.append({"against": against, "mean_delta": delta.mean(), "ci_low": low, "ci_high": high})
    pairs = pd.DataFrame(comparisons)
    adapt = results.loc[(results.venue == "NYMEX") & results.rule.eq("adaptive")].set_index("period")
    passed = (pairs.ci_low.gt(0).all() and adapt.loc["2014–2023", "net_at_6_ticks"] > 0
              and adapt.loc["2024–2026", "net_at_6_ticks"] > 0 and adapt.loc["2024–2026", "trim_top5"] > 0)
    args.out.mkdir(exist_ok=True, parents=True)
    for name, df in [("nymex_trades", trades), ("moex_trades", moex), ("quarter_models", models),
                     ("summary", results), ("paired", pairs)]:
        df.to_csv(args.out / f"{name}.csv", index=name not in {"summary", "paired"})
    print(results.loc[(results.venue == "MOEX") | results.period.isin(["2014–2023", "2024–2026", "2026"])].to_string(index=False))
    print(pairs.to_string(index=False))
    print(f"Adaptive filter passed: {passed}")


if __name__ == "__main__":
    main()
