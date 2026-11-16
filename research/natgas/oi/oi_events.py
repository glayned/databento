import sys, numpy as np, pandas as pd
sys.path.insert(0, "/home/ubuntu/repos/algopack")
from research import events as E
wide = E.load_futoi("/home/ubuntu/data/algopack/futoi_NG.csv")
ev = E.detect_events(E.build_features(wide))
for col in ev.columns:                      # декластеризация 4ч (48 срезов), как в research/backtest.py
    recent = ev[col].shift(1).rolling(48, min_periods=1).max()
    ev[col] = ev[col] & (recent < 1)
print("срезов", len(ev), ev.index.min(), ev.index.max())
px = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet"); px = px[px.volume > 0]
ts = (px.index.astype("int64") // 10**9).to_numpy(); O = px.open.to_numpy(); iid = px.instrument_id.to_numpy()
ev_utc = (ev.index.tz_localize("Europe/Moscow").tz_convert("UTC").astype("int64") // 10**9).to_numpy()
SIGN = {"yur_big_buy": 1, "yur_big_sell": -1, "super_fiz_long": -1, "fiz_liquidation": 1,
        "fiz_short_liquidation": -1, "yur_pos_extreme_high": 1, "yur_pos_extreme_low": -1}
CLAIM = {"yur_big_buy": "60м", "yur_big_sell": "4ч", "super_fiz_long": "60м", "fiz_liquidation": "60м",
         "fiz_short_liquidation": "4ч", "yur_pos_extreme_high": "4ч", "yur_pos_extreme_low": "4ч"}
per = np.where(ev.index < "2024-01-01", "A", np.where(ev.index < "2026-08-19", "B", "C"))
out = {}
for name, Hm in (("60м", 60), ("4ч", 240)):
    e = np.searchsorted(ts, ev_utc + 300, side="left"); ok = e < len(ts); e = np.where(ok, e, 0)
    ok &= (ts[e] - (ev_utc + 300)) <= 180
    x = np.searchsorted(ts, ts[e] + Hm * 60, side="left"); okx = x < len(ts); x = np.where(okx, x, 0)
    ok &= okx & ((ts[x] - ts[e]) <= (Hm + 10) * 60) & (iid[x] == iid[e])
    out[name] = (np.where(ok, np.log(O[x] / O[e]) * 1e4, np.nan), np.where(ok, 2 * 0.001 / O[e] * 1e4, np.nan))
def st(a):
    a = a[~np.isnan(a)]; n = len(a)
    return f"n={n:4d} {a.mean():+6.1f} (t {a.mean() / (a.std(ddof=1) / np.sqrt(n)):+5.2f})" if n > 2 else f"n={n}"
for col, s in SIGN.items():
    m = ev[col].to_numpy()
    for name in ("60м", "4ч"):
        r, cost = out[name]; g = s * r
        parts = [f"{p}: {st(g[m & (per == p)])} net {np.nanmean((g - cost)[m & (per == p)]):+6.1f}" for p in "ABC"]
        ab = m & (per != "C")
        print(f"{col:22s} {name:3s}{'*' if CLAIM[col] == name else ' '}| " + " | ".join(parts) + f" | A+B: {st(g[ab])} hit {np.nanmean(g[ab][~np.isnan(g[ab])] > 0) * 100:.0f}%")
