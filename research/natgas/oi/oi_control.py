import numpy as np, pandas as pd, re
src = open("oi_events.py").read().split("def st(a):")[0]
exec(src)
r, cost = out["4ч"]; idx = ev.index
hour = idx.hour.to_numpy(); ab = per != "C"
base = pd.Series(r[ab]).groupby(hour[ab]).mean()             # дрейф 4ч по часу МСК, все срезы A+B
print("базовый дрейф 4ч, все срезы A+B: %.1f bp | по часам МСК:" % np.nanmean(r[ab]), {int(h): round(v, 1) for h, v in base.items()})
def t(a):
    a = a[~np.isnan(a)]; return f"n={len(a)} {a.mean():+.1f} (t {a.mean() / (a.std(ddof=1) / np.sqrt(len(a))):+.2f})"
for col in ("yur_big_sell", "fiz_short_liquidation"):
    m = ev[col].to_numpy() & ab
    exc = -(r[m] - base.reindex(hour[m]).to_numpy())          # по заявленному знаку (вниз), сверх дрейфа часа
    print(col, "4ч сверх дрейфа часа:", t(exc), "| A:", t(-(r[m & (per == 'A')] - base.reindex(hour[m & (per == 'A')]).to_numpy())),
          "| B:", t(-(r[m & (per == 'B')] - base.reindex(hour[m & (per == 'B')]).to_numpy())))
a, b = ev["yur_big_sell"].to_numpy(), ev["fiz_short_liquidation"].to_numpy()
near = pd.Series(a.astype(float), index=idx).rolling("4h").max().to_numpy() > 0
print("доля fiz_short_liquidation, у которых yur_big_sell был в предыдущие 4ч:", round((b & near).sum() / b.sum(), 2))
wd = idx.tz_localize("Europe/Moscow").tz_convert("America/New_York").weekday.to_numpy()
m = a & ab
print("yur_big_sell 4ч: ср+чт", t(-r[m & np.isin(wd, [2, 3])]), "| остальные дни", t(-r[m & ~np.isin(wd, [2, 3])]))
print("событий yur_big_sell в год:", pd.Series(a, index=idx).groupby(idx.year).sum().to_dict())
