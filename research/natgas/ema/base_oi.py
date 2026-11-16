"""Предрег. 7: клауды + EMA 86 (1m и 5m), NG.v.0."""
import numpy as np, pandas as pd, math
px = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet", columns=["open", "high", "low", "close", "volume", "instrument_id"]); px = px[px.volume > 0]
ts = (px.index.astype("int64") // 10**9).to_numpy(); O, H, L, C = (px[c].to_numpy() for c in ("open", "high", "low", "close")); I = px.instrument_id.to_numpy(); N = len(ts)
et = px.index.tz_convert("America/New_York"); YR = et.year.to_numpy(); HR = et.hour.to_numpy(); DAY = (YR * 10000 + et.month.to_numpy() * 100 + et.day.to_numpy())
idx = np.arange(N)
def fwd(Hs):
    x = np.searchsorted(ts, ts + 60 + Hs, "left"); x = np.minimum(x, N - 1); e = np.minimum(idx + 1, N - 1)
    ok = (ts[x] - ts - 60 - Hs <= 300) & (ts[x] - ts - 60 - Hs >= 0) & (I[x] == I) & (I[e] == I) & (ts[e] - ts <= 360) & (x > e)
    return np.where(ok, np.log(O[x] / O[e]) * 1e4, np.nan)
R = {60: fwd(3600), 15: fwd(900)}; COST = 0.002 / O * 1e4
chg = np.r_[True, I[1:] != I[:-1]]; last_chg = np.maximum.accumulate(np.where(chg, idx, 0))
# EMA 1m
E1 = px.close.ewm(alpha=2 / 87, adjust=False).mean().to_numpy(); S1 = np.sign(E1 - np.roll(E1, 20)); V1 = (idx - last_chg >= 258) & (ts - np.roll(ts, 20) <= 3600)
def htf(rule, sec):
    b = px.close.resample(rule).last().dropna(); e = b.ewm(alpha=2 / 87, adjust=False).mean().to_numpy(); bc = (b.index.astype("int64") // 10**9).to_numpy() + sec
    k = np.searchsorted(bc, ts + 60, "right") - 1; kk = np.maximum(k, 0)
    V = (k >= 6) & (ts - ts[last_chg] >= 258 * sec) & (ts + 60 - bc[kk] <= 3 * sec) & (bc[kk] - bc[np.maximum(kk - 6, 0)] <= 12 * sec)
    Vn = (k >= 6) & (ts - ts[last_chg] >= 6 * sec) & (ts + 60 - bc[kk] <= 3 * 86400)
    return e[kk], np.sign(e[kk] - e[np.maximum(kk - 6, 0)]), V, Vn
def feats(E, S, V):
    side = np.sign(C - E); dlt = pd.Series(C - E)
    mn = dlt.rolling(10).min().shift(1).to_numpy(); mx = dlt.rolling(10).max().shift(1).to_numpy(); cont = (ts - np.roll(ts, 10) <= 1800)
    bup = (mn > 0) & (L <= E) & (C > E) & cont & V; bdn = (mx < 0) & (H >= E) & (C < E) & cont & V
    return side, S, np.where(bup, 1, np.where(bdn, -1, 0)), V
cl = pd.read_pickle("/home/ubuntu/research/exh/ev_flow.pkl"); ci = cl["index"].to_numpy()
is_cloud = np.zeros(N, bool); is_cloud[ci] = True
WD = et.weekday.to_numpy()
def fw(Hs):
    x = np.searchsorted(ts, ts + 60 + Hs, "left"); x = np.minimum(x, N - 1); e = np.minimum(idx + 1, N - 1)
    ok = (ts[x] - ts - 60 - Hs <= 300) & (ts[x] - ts - 60 - Hs >= 0) & (I[x] == I) & (I[e] == I) & (ts[e] - ts <= 360) & (x > e)
    return np.where(ok, np.log(O[x] / O[e]) * 1e4, np.nan), np.where(ok, x, -1)
RR = {h: fw(h * 60) for h in (15, 30, 60, 120, 240)}
def tcl(x, d):
    x = np.asarray(x, float); ok = ~np.isnan(x); x, d = x[ok], np.asarray(d)[ok]; n = len(x)
    if n < 5: return np.nan, np.nan, n
    m = x.mean(); s = pd.Series(x - m).groupby(d).sum(); return m, m / (math.sqrt((s ** 2).sum()) / n), n
def st(x, d): m, t, n = tcl(x, d); return f"{m:+6.1f} (t {t:+4.1f}, n={n})"
P = [("2010–17", 2010, 2017), ("2018–23", 2018, 2023), ("2024–26", 2024, 2026), ("всё", 2010, 2026)]
FRESH = pd.Timestamp("2026-08-13", tz="UTC").timestamp()
oi = pd.read_pickle("/home/ubuntu/research/oi/prod_events.pkl")
def eps(types):
    u = np.sort((pd.to_datetime(oi[oi.type.isin(types)].entry_ts).dt.tz_localize("Europe/Moscow").astype("int64") // 10**9).unique()); ep = []
    for t0 in u:
        if ep and t0 <= ep[-1][1]: ep[-1][1] = t0 + 14400
        else: ep.append([t0, t0 + 14400])
    ep = np.array(ep); k = np.searchsorted(ep[:, 0], ts + 60, "right") - 1
    return (k >= 0) & (ts + 60 <= ep[np.maximum(k, 0), 1])
BEAR = eps(["yur_big_sell", "fiz_short_liquidation", "oi_build_30m@price_down", "yur_pos_extreme_low"]); BULL = eps(["fiz_liquidation", "yur_big_buy"])
def line(g, d, y, tsv, lab):
    return f"    {lab}: " + " | ".join(f"{p[0]}: {st(g[(y >= p[1]) & (y <= p[2])], d[(y >= p[1]) & (y <= p[2])])}" for p in P) + f" | свежие: {st(g[tsv >= FRESH], d[tsv >= FRESH])}"
def stopped(ii, bn, E, Hm, mode):
    out = np.full(len(ii), np.nan); hit = np.zeros(len(ii), bool)
    for q, i in enumerate(ii):
        x = RR[Hm][1][i]
        if x < 0: continue
        e = i + 1; en = O[e]; s = bn[q]
        lvl = (E[i] - s * 0.010) if mode == "ema" else en - s * mode * 0.001
        if (s > 0 and lvl >= en) or (s < 0 and lvl <= en): lvl = en - s * 0.010
        if s > 0: w = np.nonzero(L[e:x] <= lvl + 1e-9)[0]
        else: w = np.nonzero(H[e:x] >= lvl - 1e-9)[0]
        if len(w): j = e + w[0]; fill = (min(O[j], lvl) - 0.001) if s > 0 else (max(O[j], lvl) + 0.001); hit[q] = True
        else: fill = O[x]
        out[q] = s * np.log(fill / en) * 1e4 - 0.002 / en * 1e4
    return out, hit

cdir = np.zeros(N); cdir[ci] = cl.direction.map({"BUY": 1, "SELL": -1, "NEUTRAL": 0}).to_numpy()
anyb = np.zeros(N)
for tf, rule, sec in (("15m", "15min", 900), ("30m", "30min", 1800), ("1h", "60min", 3600), ("2h", "120min", 7200), ("4h", "240min", 14400)):
    E, S, V, Vn = htf(rule, sec); side, slope, bnc, valid = feats(E, S, Vn); anyb = np.where(anyb == 0, bnc, anyb)
sh60 = -RR[60][0] - COST; sh240 = -RR[240][0] - COST
def two(lab, m, r=sh60):
    a = m & (YR >= 2020) & (YR <= 2023); b = m & (YR >= 2024)
    print(f"{lab}: 2020–23 {st(r[a], DAY[a])} | 2024–26 {st(r[b], DAY[b])}")
two("шорт после ЛЮБОГО клауда в медвежьем OI, 60м net", is_cloud & BEAR)
two("шорт после клауда БЕЗ отскока вниз в медвежьем OI, 60м net", is_cloud & BEAR & (anyb >= 0))
two("шорт после SELL-клауда в медвежьем OI, 60м net", is_cloud & BEAR & (cdir < 0))
two("шорт после BUY-клауда в медвежьем OI, 60м net", is_cloud & BEAR & (cdir > 0))
two("шорт-отскок БЕЗ клауда в медвежьем OI (03–15 ET), 60м net", ~is_cloud & BEAR & (anyb < 0) & (HR >= 3) & (HR < 15))
two("шорт-отскок с клаудом в медвежьем OI, 60м net", is_cloud & BEAR & (anyb < 0))
two("шорт-отскок с клаудом в медвежьем OI, 240м net", is_cloud & BEAR & (anyb < 0), sh240)
two("шорт после любого клауда в медвежьем OI, 240м net", is_cloud & BEAR, sh240)
two("шорт любая минута медвежьего OI (03–15 ET), 60м net", BEAR & (HR >= 3) & (HR < 15))
m = is_cloud & BEAR & (anyb < 0) & (YR >= 2024)
print("направление клауда при шорт-отскоке в медв. OI 2024–26:", {k: f"{np.nanmean(sh60[m & (cdir == v)]):+.0f}/{int((m & (cdir == v)).sum())}" for k, v in (("BUY", 1), ("SELL", -1), ("NEUTRAL", 0))})
print("по часу ET:", {int(h): f"{np.nanmean(sh60[m & (HR == h)]):+.0f}/{int((m & (HR == h)).sum())}" for h in np.unique(HR[m])})
