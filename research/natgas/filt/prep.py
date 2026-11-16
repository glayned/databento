"""Сделки S1/S2 с путём цены: вход, выход, max high по минутам (для стопов), осцилляторы 15m."""
import numpy as np, pandas as pd
px = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet", columns=["open", "high", "low", "close", "volume", "instrument_id"]); px = px[px.volume > 0]
ts = (px.index.astype("int64") // 10**9).to_numpy(); O, H, C = px.open.to_numpy(), px.high.to_numpy(), px.close.to_numpy(); I = px.instrument_id.to_numpy(); N = len(ts)
# --- 15m осцилляторы
b = px.resample("15min").agg({"high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna(subset=["close"])
d = b.close.diff(); up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean(); dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
b["rsi"] = 100 - 100 / (1 + up / dn)
ll, hh = b.low.rolling(8).min(), b.high.rolling(8).max(); raw = ((b.close - ll) / (hh - ll) * 100).fillna(50)
b["K"] = raw.ewm(alpha=1 / 3, adjust=False).mean(); b["D"] = b.K.ewm(alpha=1 / 3, adjust=False).mean()
bclose = (b.index.astype("int64") // 10**9).to_numpy() + 900
def osc(t):
    k = np.searchsorted(bclose, t, side="right") - 1; ok = (k >= 0) & (t - bclose[np.maximum(k, 0)] <= 3600)
    return {c: np.where(ok, b[c].to_numpy()[np.maximum(k, 0)], np.nan) for c in ("rsi", "K", "D")}
def trades(e, x, cost_ticks):
    """шорт: вход open[e], выход open[x]"""
    rows = []
    for a, z in zip(e, x):
        rows.append({"ts": ts[a], "entry": O[a], "exit": O[z], "e": a, "x": z})
    t = pd.DataFrame(rows); t["gross"] = -np.log(t.exit / t.entry) * 1e4; t["cost"] = cost_ticks * 0.001 / t.entry * 1e4; t["net"] = t.gross - t.cost
    for k, v in osc(t.ts.to_numpy()).items(): t[k] = v
    t["dt"] = pd.to_datetime(t.ts, unit="s", utc=True); t["year"] = t.dt.dt.tz_convert("America/New_York").dt.year
    return t
def stop_net(t, X=None, pct=None, cost_ticks=3):
    out = np.empty(len(t)); hit = np.zeros(len(t), bool)
    for q, (a, z, en) in enumerate(zip(t.e, t.x, t.entry)):
        lvl = en + (X * 0.001 if X else en * pct / 100); hs = H[a:z]; w = np.nonzero(hs >= lvl - 1e-9)[0]
        if len(w):
            j = a + w[0]; fill = max(O[j], lvl) + 0.001; hit[q] = True
        else: fill = O[z]
        out[q] = -np.log(fill / en) * 1e4 - cost_ticks * 0.001 / en * 1e4
    return out, hit
# --- S1
et = px.index.tz_convert("America/New_York"); m = (et.hour * 60 + et.minute).to_numpy(); dte = np.array(et.date); wd = et.weekday.to_numpy()
idx = np.arange(N); s = pd.DataFrame({"i": idx, "d": dte, "m": m, "wd": wd})
a = s[(s.m >= 540) & (s.m < 550)].groupby("d").i.first(); z = s[(s.m >= 868) & (s.m < 878)].groupby("d").i.first()
j = pd.concat([a.rename("e"), z.rename("x")], axis=1).dropna().astype(int); j = j[I[j.e] == I[j.x]]
j["wd"] = [pd.Timestamp(x).weekday() for x in j.index]
allday = trades(j.e.to_numpy(), j.x.to_numpy(), 3); allday["wd"] = j.wd.to_numpy(); allday.to_pickle("alldays.pkl")
s1 = allday[allday.wd.isin([2, 3])].reset_index(drop=True)
# --- S2
oi = pd.read_pickle("/home/ubuntu/research/oi/prod_events.pkl")
u = np.sort((pd.to_datetime(oi[oi.type.isin(["yur_big_sell", "fiz_short_liquidation", "oi_build_30m@price_down", "yur_pos_extreme_low"])].entry_ts).dt.tz_localize("Europe/Moscow").astype("int64") // 10**9).unique())
ep = []
for t0 in u:
    if ep and t0 <= ep[-1][1]: ep[-1][1] = t0 + 14400
    else: ep.append([t0, t0 + 14400])
e, x = [], []
for t0, _ in ep:
    a_ = np.searchsorted(ts, t0, "left")
    if a_ >= N or ts[a_] - t0 > 300: continue
    z_ = np.searchsorted(ts, ts[a_] + 14400, "left")
    if z_ < N and ts[z_] - ts[a_] <= 14700 and I[a_] == I[z_]: e.append(a_); x.append(z_)
s2 = trades(e, x, 2)
for nm, t, ct in (("s1", s1, 3), ("s2", s2, 2)):
    for X in (30, 60, 100, 150): t[f"p{X}"], t[f"hp{X}"] = stop_net(t, X=X, cost_ticks=ct)
    for p in (1, 2, 3): t[f"c{p}"], t[f"hc{p}"] = stop_net(t, pct=p, cost_ticks=ct)
    t.to_pickle(nm + ".pkl"); print(nm, len(t), round(t.net.mean(), 1))
