"""Compare the two preselected COMBO pairs with their second event alone."""

import argparse
from pathlib import Path
import re
from zipfile import ZipFile

from bs4 import BeautifulSoup
import numpy as np
import pandas as pd

from ng_board import MSK, price, quote_spreads, read_moex, source_clock


PAIRS = {
    "BIG SELL → BUILD-UP": ("YUR · BIG SELL", "OI · BUILD-UP", -1),
    "BIG BUY → LONG LIQ": ("YUR · BIG BUY", "FIZ · LONG LIQ", 1),
}
SINGLE = {kind for pair in PAIRS.values() for kind in pair[:2]}


def publications(path):
    rows = []
    with ZipFile(path) as archive:
        for page in sorted(name for name in archive.namelist() if re.fullmatch(r"messages[0-9]*\.html", name)):
            for node in BeautifulSoup(archive.read(page), "html.parser").select(".message.default"):
                body = node.select_one(".body > .text")
                if body is None:
                    continue
                text = body.get_text(" ", strip=True)
                if "MOEX FORTS" not in text and ("#NG1" not in text or "Всплеск" not in text):
                    continue
                stamp = node.select_one(".date[title]")["title"]
                posted = pd.to_datetime(stamp, format="%d.%m.%Y %H:%M:%S GMT%z").tz_convert(MSK)
                row = {"id": node["id"], "posted": posted}
                if "MOEX FORTS" in text:
                    title = body.select_one("strong")
                    if title is None:
                        continue
                    kind = title.get_text(" ", strip=True).removeprefix("NG · ")
                    if kind not in SINGLE | {"COMBO"}:
                        continue
                    clock = re.search(r"MOEX FORTS\s*·[^·]+·\s*(\d\d:\d\d)", text)
                    if clock is None:
                        raise ValueError(f"No source time for {row['id']}")
                    row.update(kind=kind, source_at=source_clock(posted, clock[1]),
                               price_down="PRICE DOWN" in text)
                    if kind == "COMBO":
                        parts = re.search(r"\d\d:\d\d (.+?) (\d\d:\d\d) → (.+?) (\d\d:\d\d)", text)
                        if parts is None:
                            raise ValueError(f"No COMBO pair for {row['id']}")
                        row.update(first_kind=parts[1], first_source=source_clock(posted, parts[2]),
                                   second_kind=parts[3])
                        if parts[4] != clock[1]:
                            raise ValueError(f"Inconsistent clock for {row['id']}")
                else:
                    row.update(kind="Cloud")
                rows.append(row)
    feed = pd.DataFrame(rows).sort_values(["posted", "id"])
    if feed.id.duplicated().any():
        raise ValueError("Duplicate Telegram IDs")
    return feed


def group_pair(feed, first_kind, second_kind, side):
    first = feed.loc[feed.kind.eq(first_kind)].drop_duplicates("source_at")
    second = feed.loc[feed.kind.eq(second_kind)].drop_duplicates("source_at").copy()
    exact = feed.loc[feed.kind.eq("COMBO") & feed.first_kind.eq(first_kind) & feed.second_kind.eq(second_kind)]
    cloud_posts = pd.DatetimeIndex(feed.loc[feed.kind.eq("Cloud"), "posted"])
    matches = []
    for event in second.itertuples():
        age = event.source_at - first.source_at
        known = first.loc[first.posted.lt(event.posted) &
                          (first.source_at.dt.date == event.source_at.date()) &
                          age.gt(pd.Timedelta(0)) & age.le(pd.Timedelta(minutes=120))]
        recent = known.sort_values("source_at").iloc[-1] if len(known) else None
        source_at = recent.source_at if recent is not None else pd.NaT
        link = exact.loc[exact.source_at.eq(event.source_at) & exact.first_source.eq(source_at)]
        published = link.posted.min()
        cloud_count = cloud_posts.searchsorted(event.posted) - cloud_posts.searchsorted(event.posted - pd.Timedelta(minutes=15))
        matches.append({"first_id": recent.id if recent is not None else None,
                        "first_published": recent.posted if recent is not None else pd.NaT,
                        "first_source_at": source_at, "combo": recent is not None,
                        "exact_combo_published": published, "recent_cloud": cloud_count > 0})
    return second.join(pd.DataFrame(matches, index=second.index)).assign(side=side, horizon=240), exact


def ci_by_week(frame, delta):
    week = frame.posted.dt.tz_localize(None).dt.to_period("W-SUN")
    totals = delta.groupby(week).agg(["sum", "size"])
    random = np.random.default_rng(20261118)
    draws = random.integers(len(totals), size=(10_000, len(totals)))
    reps = totals["sum"].to_numpy()[draws].sum(axis=1) / totals["size"].to_numpy()[draws].sum(axis=1)
    return np.quantile(reps, [.025, .975])


def summarize(part, name, period):
    done = part.loc[part.status.eq("priced")]
    rows = []
    for cost in (3, 6):
        base = done.gross_ticks - cost
        filtered = base.where(done.combo, 0)
        taken = base.loc[done.combo]
        increase = filtered - base
        lo, hi = ci_by_week(done, increase) if len(done) else (np.nan, np.nan)
        rows.append({"pair": name, "period": period, "cost": cost, "opportunities": len(part),
                     "n_priced": len(done), "combo_opportunities": int(part.combo.sum()), "n_combo": len(taken),
                     "combo_weeks": done.loc[done.combo, "posted"].dt.tz_localize(None).dt.to_period("W-SUN").nunique(),
                     "base_total": base.sum(), "combo_total": taken.sum(), "base_per_opportunity": base.mean(),
                     "combo_per_opportunity": filtered.mean(), "delta_per_opportunity": increase.mean(),
                     "delta_ci_low": lo, "delta_ci_high": hi,
                     "combo_without_best": taken.sum()-taken.max() if len(taken) > 1 else np.nan})
    return rows


def run(args):
    feed = publications(args.export)
    moex = read_moex(args.moex)
    rows, traces, checks, quotes = [], [], [], []
    for name, (first_kind, second_kind, side) in PAIRS.items():
        pairs, exact = group_pair(feed, first_kind, second_kind, side)
        archive = pairs.loc[pairs.posted.dt.strftime("%Y-%m-%d").between("2026-07-01", "2026-11-13")].copy()
        trace = price(moex, archive)
        same_date = trace.exit.dt.tz_convert(MSK).dt.date.eq(trace.entry.dt.tz_convert(MSK).dt.date)
        late = trace.status.eq("priced") & ~same_date
        trace.loc[late, ["status", "gross_ticks"]] = ["different_day", np.nan]
        trace["pair"] = name
        traces.append(trace)
        rows.extend(summarize(trace, name, "all"))
        rows.extend(summarize(trace.loc[trace.posted.dt.month.ge(10)], name, "Oct-Nov"))
        if side < 0:
            rows.extend(summarize(trace.loc[trace.price_down], name, "PRICE DOWN"))
        source_days = exact.posted.dt.strftime("%Y-%m-%d")
        published = exact.loc[source_days.between("2026-07-01", "2026-11-13")]
        audit = trace.merge(published[["source_at", "first_source", "id", "posted"]],
                            left_on=["source_at", "first_source_at"], right_on=["source_at", "first_source"],
                            how="right", suffixes=("_second", "_combo"), validate="one_to_many")
        print(name, "archive exact COMBO posts", len(published), "reconstructed matches", audit.id_second.notna().sum(),
              "eligible COMBO in next minute", (audit.posted_combo < (audit.posted_second.dt.floor("min") +
                                                                      pd.Timedelta(minutes=1))).sum(),
              "recent Cloud among reconstructed", int(trace.loc[trace.combo, "recent_cloud"].sum()),
              "/", int(trace.combo.sum()))
        checks.append(audit.assign(rule=name))
        live = pairs.loc[pairs.posted.dt.strftime("%Y-%m-%d").eq("2026-11-17")].copy()
        print(name, "17 Nov standalone baseline", len(live), "reconstructed COMBO", int(live.combo.sum()),
              "actual COMBO", int(source_days.eq("2026-11-17").sum()))
        if not live.empty:
            quotes.append(quote_spreads(args.quotes, live).assign(pair=name))
    summary = pd.DataFrame(rows)
    print(summary.round(3).to_string(index=False))
    args.out.mkdir(parents=True, exist_ok=True)
    quote_table = pd.concat(quotes) if quotes else pd.DataFrame(columns=["id", "posted", "spread_ticks", "pair"])
    for name, table in [("combo_comparison", summary), ("combo_opportunities", pd.concat(traces)),
                        ("combo_delivery_audit", pd.concat(checks)), ("combo_quote_coverage", quote_table)]:
        table.to_csv(args.out / f"{name}.csv", index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for input_name in ("export", "moex", "quotes", "out"):
        parser.add_argument(f"--{input_name}", type=Path, required=True)
    run(parser.parse_args())
