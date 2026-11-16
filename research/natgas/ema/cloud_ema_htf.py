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
E15, S15, V15, V15n = htf("15min", 900); E60, S60, V60, V60n = htf("60min", 3600)
def feats(E, S, V):
    side = np.sign(C - E); dlt = pd.Series(C - E)
    mn = dlt.rolling(10).min().shift(1).to_numpy(); mx = dlt.rolling(10).max().shift(1).to_numpy(); cont = (ts - np.roll(ts, 10) <= 1800)
    bup = (mn > 0) & (L <= E) & (C > E) & cont & V; bdn = (mx < 0) & (H >= E) & (C < E) & cont & V
    return side, S, np.where(bup, 1, np.where(bdn, -1, 0)), V
cl = pd.read_pickle("/home/ubuntu/research/exh/ev_flow.pkl"); ci = cl["index"].to_numpy(); assert (ts[ci] == cl.timestamp.to_numpy()).all()
is_cloud = np.zeros(N, bool); is_cloud[ci] = True; cdir = np.zeros(N); cdir[ci] = cl.direction.map({"BUY": 1, "SELL": -1, "NEUTRAL": 0}).to_numpy()
def tcl(x, d):
    x = np.asarray(x, float); ok = ~np.isnan(x); x, d = x[ok], np.asarray(d)[ok]; n = len(x)
    if n < 5: return np.nan, np.nan, n
    m = x.mean(); s = pd.Series(x - m).groupby(d).sum(); return m, m / (math.sqrt((s ** 2).sum()) / n), n
def st(x, d): m, t, n = tcl(x, d); return f"{m:+6.1f} (t {t:+4.1f}, n={n})"
P = [("2010–17", 2010, 2017), ("2018–26", 2018, 2026), ("2024–26", 2024, 2026), ("всё", 2010, 2026)]
FRESH = pd.Timestamp("2026-08-13", tz="UTC").timestamp()
def report(name, mask, pos, Hh=60):
    """mask — условие (на всех минутах), pos — сторона сделки (+1/-1) на всех минутах"""
    r = pos * R[Hh]; ev = mask & is_cloud & ~np.isnan(r); ct = mask & ~is_cloud & ~np.isnan(r)
    cm = pd.DataFrame({"y": YR[ct], "h": HR[ct], "p": pos[ct], "r": r[ct]}).groupby(["y", "h", "p"]).r.mean()
    key = pd.MultiIndex.from_arrays([YR[ev], HR[ev], pos[ev]]); base = cm.reindex(key).to_numpy()
    g, net, ex, d, y = r[ev], r[ev] - COST[ev], r[ev] - base, DAY[ev], YR[ev]
    print(f"  {name}, {Hh}м:")
    print("    gross: " + " | ".join(f"{p[0]}: {st(g[(y >= p[1]) & (y <= p[2])], d[(y >= p[1]) & (y <= p[2])])}" for p in P) + f" | ↑{100 * np.mean(g > 0):.0f}%")
    print("    net 2т: " + " | ".join(f"{p[0]}: {tcl(net[(y >= p[1]) & (y <= p[2])], d[(y >= p[1]) & (y <= p[2])])[0]:+.1f}" for p in P) + f" | свежие 3 мес gross: {st(g[ts[ev] >= FRESH], d[ts[ev] >= FRESH])}")
    print("    сверх контроля: " + " | ".join(f"{p[0]}: {st(ex[(y >= p[1]) & (y <= p[2])], d[(y >= p[1]) & (y <= p[2])])}" for p in P) + f" | контроль без клауда gross: {st(r[ct], DAY[ct])}")
    return ev
out = {}
for tf, (E, S, V) in (("EMA86 15m", (E15, S15, V15)), ("EMA86 1h", (E60, S60, V60)), ("EMA86 1h без исключения роллов (опис.)", (E60, S60, V60n))):
    side, slope, bnc, valid = feats(E, S, V)
    print(f"\n===== {tf}: клаудов с валидной EMA {int((is_cloud & valid).sum())}; выше EMA {100 * np.mean(side[is_cloud & valid] > 0):.0f}%; отскоков-клаудов {int((is_cloud & (bnc != 0)).sum())}, отскоков без клауда {int((~is_cloud & (bnc != 0)).sum())}")
    report("H1 сторона (любой клауд)", valid & (side != 0), side); report("H1 сторона (любой клауд)", valid & (side != 0), side, 15)
    m2 = valid & (side != 0) & (side == slope)
    report("H2 сторона+наклон", m2, side); report("H2 сторона+наклон", m2, side, 15)
    report("H3 клауд по тренду (напр. = сторона = наклон)", m2 & (cdir == side), side); report("H3 клауд по тренду", m2 & (cdir == side), side, 15)
    report("опис. клауд ПРОТИВ тренда, сделка по тренду EMA", m2 & (cdir == -side), side); report("опис. клауд против тренда, сделка ПО КЛАУДУ, сторона≠наклон не требуется", valid & (cdir != 0) & (cdir == -side), cdir)
    ev = report("H4 отскок от EMA (клауд-бар)", bnc != 0, bnc); report("H4 отскок от EMA (клауд-бар)", bnc != 0, bnc, 15)
    report("H4 отскок, наклон совпадает", (bnc != 0) & (slope == bnc), bnc); report("H4 отскок, наклон совпадает", (bnc != 0) & (slope == bnc), bnc, 15)
    report("опис. отскок, наклон против", (bnc != 0) & (slope == -bnc), bnc)
    for d_, nm in ((1, "BUY"), (-1, "SELL"), (0, "NEUTRAL")): report(f"опис. отскок по направлению клауда: {nm} (знак к отскоку)", (bnc != 0) & (cdir * bnc == d_) if d_ else (bnc != 0) & (cdir == 0), bnc)
    # MFE/MAE отскоков: клауд vs без клауда (подвыборка контроля)
    rng = np.random.default_rng(1)
    def mfe(ii, Hm):
        f, a, away = [], [], []
        for i in ii:
            e = i + 1; x = np.searchsorted(ts, ts[e] + Hm * 60, "left")
            if x >= N or x <= e or I[x] != I[e] or ts[x] - ts[e] > Hm * 60 + 300: continue
            s = bnc[i]; hi, lo = H[e:x].max(), L[e:x].min(); up, dn = np.log(hi / O[e]) * 1e4, np.log(O[e] / lo) * 1e4
            f.append(up if s > 0 else dn); a.append(dn if s > 0 else up); away.append(s * (O[x] - O[e]) > 0)
        return np.median(f), np.median(a), 100 * np.mean(away), len(f)
    ie = np.nonzero(is_cloud & (bnc != 0) & (YR >= 2018))[0]; ic = np.nonzero(~is_cloud & (bnc != 0) & (YR >= 2018) & (HR >= 3) & (HR < 15))[0]; ic = rng.choice(ic, min(len(ic), 20000), replace=False)
    for Hm in (15, 60):
        a_, b_ = mfe(ie, Hm), mfe(ic, Hm)
        print(f"  отскоки 2018–26, {Hm}м: с клаудом MFE {a_[0]:.0f} / MAE {a_[1]:.0f} bp, цена ушла в сторону отскока {a_[2]:.0f}% (n={a_[3]}) | без клауда (03–15 ET) MFE {b_[0]:.0f} / MAE {b_[1]:.0f}, {b_[2]:.0f}% (n={b_[3]})")
    out[tf] = pd.DataFrame({"i": np.nonzero(is_cloud & valid)[0]}).assign(side=lambda d: side[d.i], slope=lambda d: slope[d.i], bnc=lambda d: bnc[d.i], cdir=lambda d: cdir[d.i], r60=lambda d: R[60][d.i], r15=lambda d: R[15][d.i], year=lambda d: YR[d.i], day=lambda d: DAY[d.i], ts=lambda d: ts[d.i])
pd.to_pickle(out, "/home/ubuntu/research/ema/cloud_ema_htf.pkl")
