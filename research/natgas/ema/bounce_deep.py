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
    Vn = (k >= 6) & (ts - ts[last_chg] >= 6 * sec) & (ts + 60 - bc[kk] <= 3 * sec) & (bc[kk] - bc[np.maximum(kk - 6, 0)] <= 12 * sec)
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
res = {}
for tf, rule, sec in (("15m", "15min", 900), ("30m", "30min", 1800), ("1h", "60min", 3600), ("2h", "120min", 7200), ("4h", "240min", 14400)):
    E, S, V, Vn = htf(rule, sec); side, slope, bnc, valid = feats(E, S, Vn)
    ev = np.nonzero(is_cloud & (bnc != 0))[0]; bn = bnc[ev]; y, d, tv = YR[ev], DAY[ev], ts[ev]
    print(f"\n===== EMA86 {tf}: отскоков-клаудов {len(ev)} (2024–26: {int((y >= 2024).sum())})")
    r = bnc * RR[60][0]; ct = (bnc != 0) & ~is_cloud & ~np.isnan(r)
    cm = pd.DataFrame({"y": YR[ct], "h": HR[ct], "p": bnc[ct], "r": r[ct]}).groupby(["y", "h", "p"]).r.mean(); base = cm.reindex(pd.MultiIndex.from_arrays([y, HR[ev], bn])).to_numpy()
    g60 = bn * RR[60][0][ev]; cost = COST[ev]
    print(line(g60, d, y, tv, "A. 60м gross")); print(line(g60 - cost, d, y, tv, "   60м net  ")); print(line(g60 - base, d, y, tv, "   сверх контроля"))
    m24 = y >= 2024; x = pd.Series(g60[m24]).dropna().sort_values(); print(f"       2024–26: ↑{100 * (x > 0).mean():.0f}%, медиана {x.median():+.1f}, без 5% лучших {x[:int(len(x) * .95)].mean():+.1f}; по годам 2018+: " + str({int(k): f"{v.mean():+.0f}/{len(v)}" for k, v in pd.Series(g60).groupby(y) if k >= 2018}))
    for h in (15, 30, 120, 240): print(line(bn * RR[h][0][ev] - cost, d, y, tv, f"B. {h}м net"))
    for Hm in (60, 240):
        for mode in (30, 60, 100, "ema"):
            o_, hit = stopped(ev, bn, E, Hm, mode); base_net = bn * RR[Hm][0][ev] - cost
            print(line(o_, d, y, tv, f"C. стоп {mode}, {Hm}м net") + f" | сраб. {100 * hit[m24].mean():.0f}% | худшая 2024–26 {np.nanmin(o_[m24]):.0f} (без стопа {np.nanmin(base_net[m24]):.0f})")
    yy = y >= 2020; tr = ((bn < 0) & BEAR[ev]) | ((bn > 0) & BULL[ev] & ~BEAR[ev]); ag = ((bn > 0) & BEAR[ev]) | ((bn < 0) & BULL[ev] & ~BEAR[ev]); no = ~BEAR[ev] & ~BULL[ev]
    for lab, m in (("по OI", tr), ("против OI", ag), ("вне эпизодов OI", no), ("шорт-отскок в медвежьем OI", (bn < 0) & BEAR[ev]), ("лонг-отскок в медвежьем OI", (bn > 0) & BEAR[ev])):
        mm = m & yy; print(f"    D. {lab}, 60м net: 2020–23 {st((g60 - cost)[mm & (y <= 2023)], d[mm & (y <= 2023)])} | 2024–26 {st((g60 - cost)[mm & m24], d[mm & m24])} || 240м net 2024–26 {st((bn * RR[240][0][ev] - cost)[mm & m24], d[mm & m24])}")
    wd = WD[ev]
    for s_, nm in ((1, "лонг"), (-1, "шорт")):
        print(f"    E. {nm}-отскок 60м net по дням (2018–23 | 2024–26): " + "; ".join(f"{'ПнВтСрЧтПт'[2 * k:2 * k + 2]} {np.nanmean((g60 - cost)[(bn == s_) & (wd == k) & (y >= 2018) & (y <= 2023)]):+.0f} | {np.nanmean((g60 - cost)[(bn == s_) & (wd == k) & m24]):+.0f} (n={int(((bn == s_) & (wd == k) & m24).sum())})" for k in range(5)))
    mk = ((bn < 0) & np.isin(wd, [2, 3])) | ((bn > 0) & ~np.isin(wd, [2, 3])); print(line((g60 - cost)[mk], d[mk], y[mk], tv[mk], "E. по календарю (шорт ср+чт, лонг остальные) 60м net")); print(line((g60 - cost)[~mk], d[~mk], y[~mk], tv[~mk], "E. против календаря 60м net"))
    res[tf] = pd.DataFrame({"i": ev, "bn": bn, "year": y, "day": d, "wd": wd, "g60": g60, "cost": cost, "bear": BEAR[ev], "bull": BULL[ev], **{f"g{h}": bn * RR[h][0][ev] for h in (15, 30, 120, 240)}})
pd.to_pickle(res, "/home/ubuntu/research/ema/bounce_deep.pkl")
