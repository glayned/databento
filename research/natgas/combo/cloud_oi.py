import numpy as np, pandas as pd, math
px = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet", columns=["open", "volume", "instrument_id"]); px = px[px.volume > 0]
ts = (px.index.astype("int64") // 10**9).to_numpy(); O = px.open.to_numpy(); I = px.instrument_id.to_numpy(); N = len(ts)
cl = pd.read_pickle("/home/ubuntu/research/exh/ev_flow.pkl"); ci = cl["index"].to_numpy(); cclose = ts[ci] + 60
oi = pd.read_pickle("/home/ubuntu/research/oi/prod_events.pkl")
oi["u"] = pd.to_datetime(oi.entry_ts).dt.tz_localize("Europe/Moscow").astype("int64") // 10**9
def fwd(e, H=None, until=None):
    """лог-доходность bp от open[e] до первого open >= ts[e]+H (или >= until); nan если нельзя"""
    e = np.asarray(e); tgt = ts[e] + H if until is None else np.asarray(until)
    x = np.searchsorted(ts, tgt, side="left"); ok = (x < N); x = np.minimum(x, N - 1)
    ok &= (ts[x] - tgt <= 300) & (I[x] == I[e]) & (x > e)
    return np.where(ok, np.log(O[x] / O[e]) * 1e4, np.nan)
def episodes(types):
    s = np.sort(oi[oi.type.isin(types)].u.unique()); ep = []
    for t in s:
        if ep and t <= ep[-1][1]: ep[-1][1] = t + 14400
        else: ep.append([t, t + 14400])
    return np.array(ep)
def st(s):
    s = pd.Series(s).dropna(); n = len(s)
    return f"{s.mean():+6.1f} (t {s.mean() / (s.std(ddof=1) / math.sqrt(n)):+4.1f}, n={n}, ↑{(s > 0).mean() * 100:.0f}%)" if n > 2 else f"n={n}"
P = [("2020–23", 2020, 2023), ("2024–26", 2024, 2026), ("всё", 2020, 2026)]
def run(types, sign, name):
    ep = episodes(types); print(f"\n===== {name}: эпизодов {len(ep)}, сделка {'ШОРТ' if sign < 0 else 'ЛОНГ'}")
    yr = pd.to_datetime(ep[:, 0], unit="s").year.to_numpy()
    # профиль: 60м доходность в сторону сделки на сетке 5 мин от начала эпизода (для C2) и по всем минутам (C1)
    K = 48; prof = np.full((len(ep), K), np.nan); c1 = np.full(len(ep), np.nan); base = np.full(len(ep), np.nan)
    for q, (a, b) in enumerate(ep):
        lo, hi = np.searchsorted(ts, a, "left"), np.searchsorted(ts, b, "left")
        if hi <= lo: continue
        idx = np.arange(lo, hi); r = sign * fwd(idx, 3600); c1[q] = np.nanmean(r) if np.isfinite(r).any() else np.nan
        k = np.minimum(((ts[idx] - a) // 300).astype(int), K - 1)
        for kk in np.unique(k): prof[q, kk] = np.nanmean(r[k == kk]) if np.isfinite(r[k == kk]).any() else np.nan
        if ts[lo] - a <= 300: base[q] = sign * fwd([lo], 14400)[0]
    half = np.where(yr <= 2023, 0, 1); mu = np.vstack([np.nanmean(prof[half == h], axis=0) for h in (0, 1)])
    print("  вход в начале эпизода, 4ч (сам эффект OI):", " | ".join(f"{p[0]}: {st(base[(yr >= p[1]) & (yr <= p[2])])}" for p in P))
    print("  C2-профиль (60м доходность по смещению, часы 0-1/1-2/2-3/3-4), всё:", [round(float(np.nanmean(prof[:, h * 12:(h + 1) * 12])), 1) for h in range(4)])
    # клауды в эпизодах
    e_of = np.searchsorted(ep[:, 0], cclose, side="right") - 1; inside = (e_of >= 0) & (cclose <= ep[np.maximum(e_of, 0), 1])
    c = cl[inside].copy(); c["ep"] = e_of[inside]; c["e"] = c["index"].to_numpy() + 1; c = c[c.e < N]
    c["off"] = ts[c.e.to_numpy()] - ep[c.ep.to_numpy(), 0]; c["k"] = np.minimum(c.off // 300, K - 1).astype(int)
    c["yr"] = yr[c.ep.to_numpy()]; c["cost"] = 2 * 0.001 / O[c.e.to_numpy()] * 1e4
    for H, lab in ((3600, "60м"), (900, "15м")): c["r" + lab] = sign * fwd(c.e.to_numpy(), H)
    c["rend"] = sign * fwd(c.e.to_numpy(), until=ep[c.ep.to_numpy(), 1])
    c["x1"] = c["r60м"] - c1[c.ep.to_numpy()]; c["x2"] = c["r60м"] - mu[np.where(c.yr <= 2023, 0, 1), c.k.to_numpy()]
    first = c.sort_values("timestamp").groupby("ep").head(1)
    def line(d, col, net=False):
        return " | ".join(f"{p[0]}: {st((d[col] - (d.cost if net else 0))[(d.yr >= p[1]) & (d.yr <= p[2])])}" for p in P)
    print(f"  ОСНОВНОЕ первый клауд эпизода, 60м: медиана смещения {first.off.median() / 60:.0f} мин")
    print("    gross:", line(first, "r60м")); print("    net 2т:", line(first, "r60м", True)); print("    сверх C1:", line(first, "x1")); print("    сверх C2:", line(first, "x2"))
    fr = first[pd.to_datetime(first.timestamp, unit="s") >= "2026-08-19"]; print("    свежие 3 мес. gross:", st(fr["r60м"]), "| сверх C2:", st(fr["x2"]))
    print("  вторичное, первый клауд: 15м:", line(first, "r15м")); print("                           до конца окна:", line(first, "rend"))
    for nm, m in (("SELL", c.direction == "SELL"), ("BUY", c.direction == "BUY"), ("NEUTRAL", c.direction == "NEUTRAL"), ("💀", c.candle_label == "exhaustion"), ("все клауды", c.direction != "")):
        d = c[m]; g = d.groupby("ep").agg(r=("r60м", "mean"), x2=("x2", "mean"), yr=("yr", "first"), cost=("cost", "mean"))
        print(f"  все клауды типа {nm:10s} (среднее по эпизоду) 60м: " + " | ".join(f"{p[0]}: {st(g.r[(g.yr >= p[1]) & (g.yr <= p[2])])}" for p in P) + f" || сверх C2 всё: {st(g.x2)}")
    c.to_pickle(f"/home/ubuntu/research/combo/c_{name}.pkl")
run(["yur_big_sell", "fiz_short_liquidation", "oi_build_30m@price_down", "yur_pos_extreme_low"], -1, "bear")
run(["fiz_liquidation", "yur_big_buy"], +1, "bull")
