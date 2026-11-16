"""Предрегистрация 2: реакция после 💀 и направление по потоку (F1 MOEX nav30, F2 ΔYUR 30м, F3 тренд NYMEX 30м)."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, "/home/ubuntu/repos/algopack")
from research import events as E
px = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet"); px = px[px.volume > 0]
ts = (px.index.astype("int64") // 10**9).to_numpy(); O, Hh, L, C = (px[c].to_numpy() for c in ["open", "high", "low", "close"]); iid = px.instrument_id.to_numpy()
ev = pd.read_pickle("ev_eval.pkl")
i = ev["index"].to_numpy(); tclose = ts[i] + 60
# --- F3: тренд NYMEX за 30 мин
j = np.searchsorted(ts, ts[i] - 1800, side="right") - 1; okj = (j >= 0) & (ts[i] - ts[np.maximum(j, 0)] <= 2400) & (iid[np.maximum(j, 0)] == iid[i])
ev["F3"] = np.where(okj, np.sign(np.log(C[i] / C[np.maximum(j, 0)])), 0)
# --- F1: MOEX nav30
tr = pd.read_csv("/home/ubuntu/data/algopack/tradestats_NG.csv", usecols=["tradedate", "tradetime", "secid", "vol", "vol_b", "vol_s"])
tr["ts"] = pd.to_datetime(tr.tradedate + " " + tr.tradetime); tr = tr.drop_duplicates("ts").sort_values("ts").set_index("ts")
g = tr.groupby([tr.index.date, tr.secid])
nb = g.vol_b.transform(lambda s: s.rolling(6).sum()); ns = g.vol_s.transform(lambda s: s.rolling(6).sum()); nv = g.vol.transform(lambda s: s.rolling(6).sum())
span = g.vol.transform(lambda s: pd.Series((s.index - s.index.to_series().shift(5)).dt.total_seconds().to_numpy(), index=s.index))
nav = ((nb - ns) / nv).where((nv > 0) & (span <= 3600))
tr_utc = (tr.index.tz_localize("Europe/Moscow").tz_convert("UTC").astype("int64") // 10**9).to_numpy()
k = np.searchsorted(tr_utc, tclose - 60, side="right") - 1; okk = (k >= 0) & (tclose - tr_utc[np.maximum(k, 0)] <= 900)
navv = nav.to_numpy()[np.maximum(k, 0)]; ev["F1"] = np.where(okk & ~np.isnan(navv), np.sign(navv), 0)
# --- F2: ΔYUR 30м
f = E.build_features(E.load_futoi("/home/ubuntu/data/algopack/futoi_NG.csv"))
fu = (f.index.tz_localize("Europe/Moscow").tz_convert("UTC").astype("int64") // 10**9).to_numpy()
d = f["d_pos_yur_30m"].where(f["bar_in_day"] >= 6).to_numpy()
k = np.searchsorted(fu, tclose - 300, side="right") - 1; okk = (k >= 0) & (tclose - fu[np.maximum(k, 0)] <= 1200)
dv = d[np.maximum(k, 0)]; ev["F2"] = np.where(okk & ~np.isnan(dv), np.sign(dv), 0)
ev.to_pickle("ev_flow.pkl")
def st(s):
    s = s.dropna(); n = len(s)
    return f"n={n:5d} {s.mean():+6.2f} (t {s.mean() / (s.std(ddof=1) / np.sqrt(n)):+5.2f}) ↑{(s > 0).mean() * 100:2.0f}%" if n > 5 else f"n={n}"
SPL = {"F1": [("2020–23", 2020, 2023), ("2024–26", 2024, 2026)], "F2": [("2020–23", 2020, 2023), ("2024–26", 2024, 2026)],
       "F3": [("2010–17", 2010, 2017), ("2018–26", 2018, 2026), ("2024–26", 2024, 2026)]}
for grp, mask in (("💀 истощение", ev.candle_label == "exhaustion"), ("все клауды", ev.candle_label != "")):
    print("\n==", grp)
    for F in ("F1", "F2", "F3"):
        for Hm in (15, 60):
            raw = ev[f"g{Hm}"] * ev.D                         # ev.g = D*r  => r = g*D (D=±1)
            r = raw.where(ev.D != 0)
            if grp == "все клауды":                           # для NEUTRAL D=0: пересчитать r напрямую
                e = i + 1; e = np.where(e < len(ts), e, 0); x = np.searchsorted(ts, ts[e] + Hm * 60, side="left"); x = np.where(x < len(ts), x, 0)
                r = pd.Series(np.log(O[x] / O[e]) * 1e4, index=ev.index)
            m = mask & ev[f"ok{Hm}"] & (ev[F] != 0)
            gF = (ev[F] * r)[m]; cost = (ev[f"g{Hm}"] - ev[f"n{Hm}"])[m]
            lo = SPL[F][0][1]
            parts = [f"{nm}: {st(gF[(ev.year[m] >= a) & (ev.year[m] <= b)])} net {(gF - cost)[(ev.year[m] >= a) & (ev.year[m] <= b)].mean():+6.2f}" for nm, a, b in SPL[F]]
            print(f"{F} H={Hm:2d} | " + " | ".join(parts) + f" | всё: {st(gF[ev.year[m] >= lo])}")
# --- Часть R: размах после события
def rng(idx, Hm):
    e = idx + 1; e = np.where(e < len(ts), e, len(ts) - 1); x = np.searchsorted(ts, ts[e] + Hm * 60, side="left"); x = np.minimum(x, len(ts) - 1)
    out = np.full(len(idx), np.nan)
    for q in range(len(idx)):
        if x[q] > e[q] and ts[x[q]] - ts[e[q]] <= (Hm + 5) * 60:
            out[q] = (Hh[e[q]:x[q]].max() - L[e[q]:x[q]].min()) / O[e[q]] * 1e4
    return out
et = px.index.tz_convert("America/New_York"); hr = et.hour.to_numpy(); yr = et.year.to_numpy()
rs = np.random.RandomState(0)
ex = ev[ev.candle_label == "exhaustion"]; oth = ev[ev.candle_label != "exhaustion"]
key = pd.Series(np.arange(len(ts))).groupby([yr, hr]).apply(lambda s: s.to_numpy())
ctrl = np.array([rs.choice(key[(yr[q], hr[q])]) for q in ex["index"].to_numpy()])
print("\n== Часть R: размах (high−low) после события, bp: медиана / среднее")
for Hm in (15, 60):
    a, b, c = rng(ex["index"].to_numpy(), Hm), rng(oth["index"].to_numpy(), Hm), rng(ctrl, Hm)
    print(f"H={Hm}: 💀 {np.nanmedian(a):.0f}/{np.nanmean(a):.0f} | прочие клауды {np.nanmedian(b):.0f}/{np.nanmean(b):.0f} | обычные минуты того же часа и года {np.nanmedian(c):.0f}/{np.nanmean(c):.0f}")
    y = ex.year.to_numpy()
    print(f"      2024–26: 💀 {np.nanmedian(a[y >= 2024]):.0f} | обычные {np.nanmedian(c[y >= 2024]):.0f}")
