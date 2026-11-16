"""Предрег. 6: RSI(14) + стохастик ДиНаполи (8,3,3) на 1m как самостоятельный вход, NG.v.0 2018–2026."""
import numpy as np, pandas as pd, math
from numba import njit
px = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet", columns=["open", "high", "low", "close", "volume", "instrument_id"])
px = px[(px.volume > 0) & (px.index >= "2017-12-01")]
ts = (px.index.astype("int64") // 10**9).to_numpy(); O, H, L, C = (px[c].to_numpy() for c in ("open", "high", "low", "close")); I = px.instrument_id.to_numpy(); N = len(ts)
d = px.close.diff(); up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean(); dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
rsi = (100 - 100 / (1 + up / dn)).to_numpy()
ll, hh = px.low.rolling(8).min(), px.high.rolling(8).max(); raw = ((px.close - ll) / (hh - ll) * 100).fillna(50)
Ks = raw.ewm(alpha=1 / 3, adjust=False).mean(); K = Ks.to_numpy(); D = Ks.ewm(alpha=1 / 3, adjust=False).mean().to_numpy()
et = px.index.tz_convert("America/New_York"); mod = (et.hour * 60 + et.minute).to_numpy(); day = (et.year * 10000 + et.month * 100 + et.day).to_numpy()
ok = np.zeros(N, np.bool_); ok[1:] = (ts[1:] - ts[:-1] <= 300) & (I[1:] == I[:-1])        # бар i непрерывен с i-1
r0, k0, d0 = np.roll(rsi, 1), np.roll(K, 1), np.roll(D, 1)
xu = lambda a, a0, lv: (a0 <= lv) & (a > lv)
xd = lambda a, a0, lv: (a0 >= lv) & (a < lv)
ku, kd = (k0 <= d0) & (K > D), (k0 >= d0) & (K < D)
RULES = {
    "R1 разворот RSI": (xu(rsi, r0, 30) & (K > D), xu(rsi, r0, 50), xd(rsi, r0, 70) & (K < D), xd(rsi, r0, 50)),
    "R2 крест ДиНаполи": (ku & (D < 20) & (rsi < 50), kd & (D > 80), kd & (D > 80) & (rsi > 50), ku & (D < 20)),
    "R3 импульс RSI": (xu(rsi, r0, 50) & (K > D), xd(rsi, r0, 50), xd(rsi, r0, 50) & (K < D), xu(rsi, r0, 50)),
}
@njit(cache=True)
def sim(side, ent, ext, stop, ts, O, H, L, C, I, mod, day, ok):
    N = len(ts); out = []
    i = 1
    while i < N - 2:
        if not (ent[i] and ok[i] and ok[i + 1] and 180 <= mod[i + 1] < 840): i += 1; continue
        a = i + 1; en = O[a]; dd = day[a]; j = a; fill = np.nan; why = 0
        while True:
            if stop > 0:                                   # стоп внутри бара j
                if side == 1 and L[j] <= en - stop + 1e-9: fill = min(O[j], en - stop) - 0.001; why = 1; break
                if side == -1 and H[j] >= en + stop - 1e-9: fill = max(O[j], en + stop) + 0.001; why = 1; break
            nx = j + 1
            if nx >= N or I[nx] != I[a] or day[nx] != dd or ts[nx] - ts[j] > 1800:   # торгов дальше нет — выход по close
                fill = C[j]; why = 3; break
            if mod[nx] >= 868: fill = O[nx]; why = 2; j = nx; break                 # 14:28 ET
            if ext[j] and ok[j]: fill = O[nx]; why = 0; j = nx; break               # сигнальный выход
            j = nx
        out.append((a, j, en, fill, why))
        i = max(j, a)
    return out
def stats(t):
    if len(t) < 3: return f"n={len(t)}"
    n = len(t); m = t.net.mean(); tt = m / (t.net.std(ddof=1) / math.sqrt(n)); g = t.groupby("d").net.sum(); td = g.mean() / (g.std(ddof=1) / math.sqrt(len(g)))
    months = (t.dt.max() - t.dt.min()).days / 30.44 or 1; w, l = t.pts[t.pts > 0].sum(), -t.pts[t.pts < 0].sum(); wn, ln = t.npts[t.npts > 0].sum(), -t.npts[t.npts < 0].sum()
    return (f"n={n} ({n / months:.0f}/мес) | gross {t.pts.mean():+.2f} п. = {t.gross.mean():+.2f} bp | net {m:+.2f} bp (t {tt:+.1f}; по дням t {td:+.1f}) | win {100 * (t.pts > 0).mean():.0f}% "
            f"PF {w / l:.2f} → после 2т {wn / ln:.2f} | удерж. мед. {t.hold.median():.0f} мин | стоп {100 * (t.why == 1).mean():.0f}% | сумма net {t.npts.sum():+.0f} п.")
res = {}
for nm, (le, lx, se, sx) in RULES.items():
    for side, ent, ext, sl in ((1, le, lx, "лонг"), (-1, se, sx, "шорт")):
        for stop in (0.060, 0.0):
            o = sim(side, ent, ext, stop, ts, O, H, L, C, I, mod, day, ok)
            t = pd.DataFrame(o, columns=["a", "x", "en", "ex", "why"]); t = t[ts[t.a.to_numpy()] >= pd.Timestamp("2018-01-01", tz="America/New_York").timestamp()].reset_index(drop=True)
            t["pts"] = side * (t.ex - t.en) * 1000; t["npts"] = t.pts - 2; t["gross"] = side * np.log(t.ex / t.en) * 1e4; t["net"] = t.gross - 0.002 / t.en * 1e4
            t["dt"] = pd.to_datetime(ts[t.a.to_numpy()], unit="s", utc=True).tz_convert("America/New_York"); t["d"] = t.dt.dt.date; t["year"] = t.dt.dt.year
            t["hold"] = (ts[t.x.to_numpy()] - ts[t.a.to_numpy()]) / 60
            res[(nm, sl, stop)] = t
            print(f"\n== {nm}, {sl}, " + ("стоп 60 п." if stop else "без стопа"))
            for lab, m in (("2018–23", t.year <= 2023), ("2024–26", t.year >= 2024), ("всё", t.year > 0)): print(f"  {lab}: {stats(t[m])}")
            if stop: print("  по годам net bp/сделку:", {y: round(g.net.mean(), 2) for y, g in t.groupby("year")})
pd.to_pickle(res, "osc1m.pkl")
