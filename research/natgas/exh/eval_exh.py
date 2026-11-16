import pickle, numpy as np, pandas as pd
df = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet"); df = df[df.volume > 0]
ts = (df.index.astype("int64") // 10**9).to_numpy(); O = df.open.to_numpy(); iid = df.instrument_id.to_numpy()
ev = pd.DataFrame(pickle.load(open("events.pkl", "rb")))
ev["dt"] = pd.to_datetime(ev.timestamp, unit="s", utc=True); ev["year"] = ev.dt.dt.year
ev["half"] = np.where(ev.year <= 2017, "2010-17", "2018-26")
bp_ = ev.body_position
ev["D"] = np.where(ev.candle_label == "exhaustion", np.where(bp_ > 0.7, 1, -1),
                   np.where(ev.direction == "BUY", 1, np.where(ev.direction == "SELL", -1, 0)))
TICK = 0.001
for Hm in (15, 60):
    i = ev["index"].to_numpy(); e = i + 1
    ok = e < len(ts); e = np.where(ok, e, 0)
    ok &= (ts[e] - ts[i]) <= 120
    x = np.searchsorted(ts, ts[e] + Hm * 60, side="left"); okx = x < len(ts); x = np.where(okx, x, 0)
    ok &= okx & ((ts[x] - ts[e]) <= (Hm + 5) * 60) & (iid[x] == iid[e])
    r = np.log(O[x] / O[e]) * 1e4
    ev[f"ok{Hm}"] = ok; ev[f"g{Hm}"] = ev.D * r
    ev[f"n{Hm}"] = ev[f"g{Hm}"] - 2 * TICK / O[e] * 1e4      # 2 тика за круг
def stat(s):
    s = s.dropna(); n = len(s)
    return (n, s.mean(), s.mean() / (s.std(ddof=1) / np.sqrt(n)) if n > 2 else np.nan, (s > 0).mean() * 100) if n else (0,)*4
print("клаудов всего", len(ev), "| по типам:", ev.candle_label.value_counts().to_dict())
for lab in ["exhaustion", "rejection", "absorption", "breakout", "default"]:
    for Hm in (15, 60):
        row = []
        for half in ["2010-17", "2018-26", None]:
            m = (ev.candle_label == lab) & ev[f"ok{Hm}"] & (ev.D != 0)
            if half: m &= ev.half == half
            n, g, t, hit = stat(ev.loc[m, f"g{Hm}"]); _, net, tn, _ = stat(ev.loc[m, f"n{Hm}"])
            row.append(f"{half or 'все':8s} n={n:6d} gross {g:+6.2f} (t {t:+5.2f}) hit {hit:4.1f}% net {net:+6.2f}")
        print(f"{lab:11s} H={Hm:2d} | " + " | ".join(row))
ex = ev[(ev.candle_label == "exhaustion")]
print("exhaustion: bp>0.7 (D=+1):", (ex.D == 1).sum(), " bp<0.3 (D=-1):", (ex.D == -1).sum(), "| в год:", ex.groupby("year").size().to_dict())
print("exhaustion по сессиям H=15:", {k: tuple(round(v, 2) for v in stat(g.loc[g.ok15, 'g15'])) for k, g in ex.groupby("session")})
print("exhaustion по годам H=15 gross:", {k: round(g.loc[g.ok15, 'g15'].mean(), 1) for k, g in ex.groupby("year")})
print("exhaustion медианы: range_pct", ex.range_pct.median(), "delta_pct", ex.delta_pct.abs().median(), "spike", ex.spike.median())
ev.to_pickle("ev_eval.pkl")
