"""Analyze actual Telegram publications without reading private media or contacting Telegram."""

import argparse
import gzip
import json
from pathlib import Path
import re
from zipfile import ZipFile

from bs4 import BeautifulSoup
import numpy as np
import pandas as pd

from cloud_risk import moex_ranges
from replay_levels import MIN, NY, fill, read_moex, read_nymex


MSK = "Europe/Moscow"
START, END = "2026-07-01", "2026-11-13"


def source_clock(posted, marker):
    if not marker:
        return pd.NaT
    hour, minute = (int(x) for x in marker.split(":"))
    stamp = posted.normalize() + pd.Timedelta(hours=hour, minutes=minute)
    difference = stamp - posted
    if difference > pd.Timedelta(hours=12):
        stamp -= 24 * 60 * MIN
    elif difference < -pd.Timedelta(hours=12):
        stamp += 24 * 60 * MIN
    return stamp


def read_export(path):
    rows = []
    with ZipFile(path) as z:
        pages = sorted(name for name in z.namelist() if re.fullmatch(r"messages[0-9]*\.html", name))
        for page in pages:
            for msg in BeautifulSoup(z.read(page), "html.parser").select(".message.default"):
                posted = pd.to_datetime(msg.select_one(".date[title]")["title"], format="%d.%m.%Y %H:%M:%S GMT%z").tz_convert(MSK)
                body = msg.select_one(".body > .text")
                text = body.get_text(" ", strip=True) if body else ""
                row = {"id": msg["id"], "posted": posted, "family": "other", "side": 0,
                       "source_stamp": pd.NaT, "confirmed": False, "technical": False, "horizon": 0}
                if "#NG1" in text and "Всплеск" in text:
                    header = text.split("Всплеск", 1)[0]
                    signs = re.findall("[🟢🔴⚪]", header)
                    clock = re.search(r"Время:\s*(\d\d:\d\d)", text)
                    trade = re.search(r"\$([\d.]+)\s*\[([\d,\s]+)\]", header)
                    emotion = re.search(r"([💀🪤🧱💥📊])\s*Свеча", text)
                    row.update(family="Cloud", horizon=15, side={"🟢": 1, "🔴": -1, "⚪": 0}.get(signs[0], 0) if signs else 0,
                               source_stamp=source_clock(posted, clock[1] if clock else None),
                               confirmed="💪" in header,
                               technical=any(tag in text for tag in ("#tas", "#settlement", "#event", "#open", "#roll") if tag in text.lower()),
                               cloud_price=float(trade[1]) if trade else np.nan,
                               cloud_volume=int(re.sub(r"\D", "", trade[2])) if trade else np.nan,
                               emotion=emotion[1] if emotion else "",
                               atr="ATR p" in text, vwap="VWAP" in text, series="Серия:" in text,
                               prior_break="Пробой:" in text, thin="Тонкий рынок" in text)
                elif "MOEX FORTS" in text and body.select_one("strong"):
                    name = re.sub(r"\s+", " ", body.select_one("strong").get_text(" ", strip=True))
                    clock = re.search(r"MOEX FORTS\s*·[^·]+·\s*(\d\d:\d\d)", text)
                    prediction = re.search(r"(?:^|\s)([▲▼])(?=\s)", text)
                    n = re.search(r"HIST\s*[^#]*?бп/(4ч|60м)", text)
                    row.update(family=name.removeprefix("NG · "), side={"▲": 1, "▼": -1}.get(prediction[1], 0) if prediction else 0,
                               source_stamp=source_clock(posted, clock[1] if clock else None), horizon={"4ч": 240, "60м": 60}.get(n[1], 0) if n else 0)
                elif re.search(r"#(?:BOIL|KOLD)", text):
                    row["family"] = "BOIL/KOLD"
                elif "NG" in text and ("finam недоступен" in text or "finam восстановлен" in text):
                    row["family"] = "Finam status"
                rows.append(row)
    data = pd.DataFrame(rows).sort_values(["posted", "id"])
    if data.id.duplicated().any():
        raise ValueError("Duplicate Telegram IDs")
    data["lag_sec"] = (data.posted - data.source_stamp).dt.total_seconds() - np.where(data.family.eq("Cloud"), 60, 0)
    return data


def select_clouds(feed):
    clouds = feed.loc[feed.family.eq("Cloud") & feed.side.ne(0) & ~feed.technical].copy()
    duplicates = clouds.source_stamp.notna() & clouds.duplicated(["source_stamp", "side"])
    clouds = clouds.loc[~duplicates].copy()
    local = clouds.posted.dt.tz_convert(NY)
    hours = local.dt.hour
    clouds = clouds.loc[hours.between(9, 12)].copy()
    clocks = clouds.posted.dt.tz_convert("UTC").dt.floor("h")
    return clouds.loc[~clocks.duplicated()].copy()


def price(prices, signals):
    results = []
    for row in signals.itertuples():
        start = row.posted.floor("min") + MIN
        entry_at, entry = fill(prices, start)
        exit_at, exit_ = (None, None) if entry is None else fill(prices, entry_at + row.horizon * MIN)
        status, gross = "no_entry", np.nan
        if entry is not None:
            status = "no_exit"
            if exit_ is not None:
                status = "roll"
                if entry.contract == exit_.contract:
                    status = "priced"
                    gross = round(row.side * (exit_.open - entry.open) / 0.001, 8)
        results.append((entry_at, exit_at, entry.contract if entry is not None else "", status, gross))
    return signals.join(pd.DataFrame(results, index=signals.index, columns=["entry", "exit", "contract", "status", "gross_ticks"]))


def get_ci(ticks, days):
    by_day = pd.DataFrame({"pnl": ticks.to_numpy(), "day": days.to_numpy()}).groupby("day").pnl.agg(["sum", "size"])
    rng = np.random.default_rng(20261118)
    selections = rng.integers(len(by_day), size=(10_000, len(by_day)))
    means = by_day["sum"].to_numpy()[selections].sum(axis=1) / by_day["size"].to_numpy()[selections].sum(axis=1)
    return np.quantile(means, [0.025, .975])


def summarize_cloud(priced):
    p = priced.loc[priced.status.eq("priced")]
    value = p.gross_ticks - 3
    subsets = {
        "all": p.id.notna(), "same YUR": p.yur_side.eq(p.side), "opposite YUR": p.yur_side.eq(-p.side),
        "5m": p.confirmed, "without 5m": ~p.confirmed,
        "lag <= 2m": p.lag_sec.between(0, 120), "lag > 2m": p.lag_sec.gt(120),
    }
    rows = []
    for label, keep in subsets.items():
        pnl = value.where(keep, 0)
        rows.append((label, len(p), keep.sum(), p.loc[keep].posted.dt.date.nunique(),
                     pnl.sum(), pnl.mean(), value.loc[keep].mean(), pnl.sum()-3*keep.sum()))
    out = pd.DataFrame(rows, columns=["rule", "opportunities", "executed", "days", "total_3_ticks",
                                      "per_opportunity", "per_trade", "total_6_ticks"])
    base = get_ci(value, p.posted.dt.date)
    diff = get_ci(value.where(subsets["same YUR"], 0)-value, p.posted.dt.date)
    return out, base, diff


def cloud_range(ranges, selected, cloud_posts):
    posts = pd.DatetimeIndex(cloud_posts.sort_values())
    pairs = []
    for row in selected.itertuples():
        event = row.posted.floor("min") + MIN
        hour = row.posted.tz_convert("UTC").floor("h")
        slots = pd.date_range(hour, periods=60, freq=MIN).tz_convert(MSK)
        actual = ranges.reindex([event]).iloc[0]
        if actual.isna().any():
            continue
        # A control must contain no already-published Cloud in [minute-15m, minute).
        count = posts.searchsorted(slots) - posts.searchsorted(slots - 15 * MIN)
        distance = abs(slots - event)
        candidates = ranges.reindex(slots).assign(distance=distance, difference=lambda x: (x.before - actual.before).abs())
        eligible = (count == 0) & (distance >= 15 * MIN) & candidates.difference.le(max(1, .2 * actual.before))
        control = candidates.loc[eligible].dropna().sort_values(["difference", "distance"], kind="stable")
        if not control.empty:
            match = control.iloc[0]
            pairs.append((row.id, event, match.name, actual.before, match.before, actual.after, match.after))
    return pd.DataFrame(pairs, columns=["id", "event", "control", "pre_cloud", "pre_control", "post_cloud", "post_control"])


def quote_spreads(path, clouds):
    snapshots = []
    with gzip.open(path, "rt") as f:
        for line in f:
            row = json.loads(line)
            received = pd.Timestamp(row["recv_ns"], unit="ns", tz="UTC")
            for quote in row["quote"]:
                if quote.get("is_data_snapshot") or not quote.get("timestamp"):
                    continue
                stamp = pd.Timestamp(quote["timestamp"])
                age = (received - stamp).total_seconds()
                ask, bid = (float(quote.get(k, {}).get("value", 0)) for k in ("ask", "bid"))
                if 0 <= age <= 5 and 0 < bid < ask and all(float(quote.get(key, {}).get("value", 0)) >= 1 for key in ("bid_size", "ask_size")):
                    snapshots.append((received, (ask-bid)/.001))
    quotes = pd.DataFrame(snapshots, columns=["received", "spread_ticks"]).set_index("received").sort_index()
    out = []
    for row in clouds.itertuples():
        post = row.posted.tz_convert("UTC")
        recent = quotes.loc[post:post + pd.Timedelta(seconds=5)]
        out.append((row.id, row.posted, recent.spread_ticks.iloc[0] if len(recent) else np.nan))
    return pd.DataFrame(out, columns=["id", "posted", "spread_ticks"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, required=True)
    parser.add_argument("--moex", type=Path, required=True)
    parser.add_argument("--nymex", type=Path, required=True)
    parser.add_argument("--quotes", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    feed = read_export(args.export)
    print("Total messages", len(feed), "period", feed.posted.min(), feed.posted.max())
    inventory = feed.groupby("family").agg(posts=("id", "size"), timed=("source_stamp", "count")).sort_values("posts", ascending=False)
    print(inventory.to_string())
    latency = []
    for family, section in [("Cloud", feed.loc[feed.family.eq("Cloud")]), ("AlgoPack", feed.loc[~feed.family.isin(
            ["Cloud","BOIL/KOLD","Finam status","other"])])]:
        usable = section.lag_sec.loc[section.lag_sec.ge(0)]
        latency.append((family, len(section),len(usable),usable.median(),usable.quantile(.9),
                        usable.quantile(.95), (usable > 120).sum(), (usable > 600).sum()))
    lag_table = pd.DataFrame(latency, columns=["source","posts","valid","median_sec","p90_sec","p95_sec","gt120","gt600"])
    print(lag_table.to_string(index=False))
    cloud_posts = feed.loc[feed.family.eq("Cloud")].copy()
    ny_bars = read_nymex(args.nymex)
    archive_end = ny_bars.index.max()
    overlap = cloud_posts.loc[cloud_posts.source_stamp.le(archive_end)]
    bars = ny_bars.reindex(overlap.source_stamp)
    exact_close = np.isclose(overlap.cloud_price.to_numpy(), bars.close.to_numpy(), atol=1e-8, rtol=0)
    exact_vol = overlap.cloud_volume.to_numpy() == bars.volume.to_numpy()
    print("NYMEX:", len(overlap), "priced", bars.close.notna().sum(), "close", exact_close.sum(),
          "close+volume", (exact_close & exact_vol).sum(), "archive end", archive_end)
    for field in ("emotion", "confirmed", "technical", "atr", "vwap", "series", "prior_break", "thin"):
        print(field, cloud_posts[field].value_counts().to_dict())

    moex = read_moex(args.moex)
    covered = feed.set_index("posted", drop=False).loc[START:END].reset_index(drop=True)
    yurs = covered.loc[covered.family.isin(["YUR · BIG BUY", "YUR · BIG SELL"]) & covered.side.ne(0),
                       ["posted", "side"]].rename(columns={"posted":"yur_at", "side":"yur_side"})
    cloud = pd.merge_asof(select_clouds(covered), yurs, left_on="posted", right_on="yur_at",
                          direction="backward", allow_exact_matches=False, tolerance=60*MIN)
    cloud_trace = price(moex, cloud)
    cloud_stats, cloud_ci, diff_ci = summarize_cloud(cloud_trace)
    print(f"Cloud chosen={len(cloud_trace)}, base CI={cloud_ci}, same YUR delta CI={diff_ci}")
    print(cloud_stats.to_string(index=False))
    algo = covered.loc[~covered.family.eq("Cloud") & covered.side.ne(0) & covered.horizon.gt(0)].copy()
    algo["day"] = algo.posted.dt.date
    algo = algo.drop_duplicates(["family","day"])
    algo_trace = price(moex, algo)
    algo_trace["net"] = algo_trace.gross_ticks - 3
    algo_trace["net_at_6"] = algo_trace.gross_ticks - 6
    algo_stats = algo_trace.groupby("family").agg(signals=("id","size"), fills=("net","count"),
                                                   net=("net","sum"), net_per_trade=("net","mean"),
                                                   net_at_6=("net_at_6","sum"))
    print(algo_stats.to_string())
    pairs = cloud_range(moex_ranges(args.moex), cloud, cloud_posts.posted)
    range_rows = []
    for label, subset in [("all", pairs), ("Jul–Sep", pairs.loc[pairs.event.dt.month.lt(10)]),
                          ("Oct–Nov", pairs.loc[pairs.event.dt.month.ge(10)])]:
        delta = subset.post_cloud - subset.post_control
        lo, hi = get_ci(delta, subset.event.dt.date)
        range_rows.append((label, len(subset), delta.mean(), lo, hi))
    range_stats = pd.DataFrame(range_rows, columns=["window", "pairs", "mean_added_range", "ci_low", "ci_high"])
    print(range_stats.to_string(index=False))
    on_day = feed.set_index("posted",drop=False).loc["2026-11-17"].reset_index(drop=True)
    quote_stats = quote_spreads(args.quotes, select_clouds(on_day))
    print("Nov 17 quotes:", len(quote_stats), quote_stats.spread_ticks.describe().to_dict())

    args.out.mkdir(exist_ok=True, parents=True)
    for name, table in [("inventory",inventory.reset_index()),("latency",lag_table),("cloud",cloud_stats),
                        ("cloud_events",cloud_trace),("algo",algo_stats.reset_index()),("algo_events",algo_trace),
                        ("range", range_stats), ("nov17_quotes",quote_stats)]:
        table.to_csv(args.out / f"{name}.csv", index=False)


if __name__ == "__main__":
    main()
