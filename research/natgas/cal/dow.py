"""Календарное ядро: лог-доходность по дням недели, NG.v.0 1m. Окна: RTH 09:00->14:28 ET и ночь 14:28(пред.)->09:00 ET."""
import numpy as np, pandas as pd
px = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet", columns=["open", "volume", "instrument_id"]); px = px[px.volume > 0]
et = px.index.tz_convert("America/New_York")
px["d"] = et.date; px["m"] = et.hour * 60 + et.minute
def first_at(lo, hi):   # первая минута в [lo, hi) по каждой дате
    s = px[(px.m >= lo) & (px.m < hi)].groupby("d").first()
    return s
a = first_at(540, 550); b = first_at(868, 878)          # 09:00..09:10, 14:28..14:38
day = a[["open", "instrument_id"]].join(b[["open", "instrument_id"]], lsuffix="_in", rsuffix="_out", how="inner")
day = day[day.instrument_id_in == day.instrument_id_out]
day["rth"] = np.log(day.open_out / day.open_in) * 1e4
day["prev_out"] = day.open_out.shift(1); day["prev_iid"] = day.instrument_id_out.shift(1)
day["night"] = np.where(day.prev_iid == day.instrument_id_in, np.log(day.open_in / day.prev_out) * 1e4, np.nan)
day.index = pd.to_datetime(day.index); day["wd"] = day.index.weekday
gap = day.index.to_series().diff().dt.days; day.loc[gap > 4, "night"] = np.nan
day["cost"] = 3 * 0.001 / day.open_in * 1e4
day.to_pickle("day.pkl")
P = [("2010–17", "2010", "2017"), ("2018–23", "2018", "2023"), ("2024–26", "2024", "2026"), ("посл. 12 мес", "2025-11-14", "2026-11-13"), ("все", "2010", "2026")]
N = ["Пн", "Вт", "Ср", "Чт", "Пт"]
def st(s):
    s = s.dropna(); n = len(s)
    return f"{s.mean():+6.1f} (t {s.mean() / (s.std(ddof=1) / np.sqrt(n)):+5.2f}, n={n:3d}, ↑{(s > 0).mean() * 100:.0f}%)"
for col, name in (("rth", "RTH 09:00→14:28 ET"), ("night", "ночь 14:28→09:00 ET (в понедельник — через выходные)")):
    print("\n==", name, "— средняя лог-доходность, bp (плюс = рост цены)")
    for wd in range(5):
        print(N[wd], " | ".join(f"{p[0]}: {st(day.loc[p[1]:p[2]][lambda x: x.wd == wd][col])}" for p in P))
print("\nсредняя стоимость 3 тиков, bp:", {p[0]: round(day.loc[p[1]:p[2]].cost.mean(), 1) for p in P})
print("RTH по годам, шорт ср+чт gross bp:", {y: round(-g[g.wd.isin([2, 3])].rth.mean(), 1) for y, g in day.groupby(day.index.year)})
