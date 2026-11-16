"""Предрег. 13: сюрприз EIA vs консенсус (PREREG_13.md)."""
import numpy as np, pandas as pd
NY = "America/New_York"
d = pd.read_csv("consensus_investing.csv")
for c in ("actual", "forecast"): d[c] = pd.to_numeric(d[c].astype(str).str.replace("B", "").str.replace(",", ""), errors="coerce")
d = d.dropna(subset=["actual", "forecast"]).reset_index(drop=True)
d["t"] = (pd.to_datetime(d.ts_gmt).dt.tz_localize("UTC").astype("int64") // 10**9)
d["et"] = pd.to_datetime(d.t, unit="s", utc=True).dt.tz_convert(NY); d["D"] = d.et.dt.tz_localize(None).dt.normalize()
d["S"] = d.actual - d.forecast
a = d.S.abs().to_numpy(); d["thr"] = [np.percentile(a[:i], 67) if i >= 52 else np.nan for i in range(len(a))]
d["big"] = d.S.abs() >= d.thr
b = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet", columns=["open", "volume", "instrument_id"])
b = b[(b.volume > 0) & (b.index >= "2010-06-01")]
ts = (b.index.astype("int64") // 10**9).to_numpy(); OP = b.open.to_numpy(); IID = b.instrument_id.to_numpy()
et = b.index.tz_convert(NY); bd = et.normalize().tz_localize(None); hm = et.hour * 60 + et.minute
rth = pd.DataFrame({"d": bd, "hm": hm, "iid": IID})[(hm >= 540) & (hm < 870)]; g = rth.groupby("d")
day = pd.DataFrame({"last_hm": g.hm.max(), "iid": g.iid.agg(lambda s: s.mode().iloc[0])}); day = day[day.index.dayofweek < 5]
day["good"] = day.last_hm >= 810
nxt = day.iid.shift(-1); chg = ((nxt != day.iid) & nxt.notna()).to_numpy(); nr = np.zeros(len(day), bool)
for p in np.arange(len(day))[chg]: nr[max(0, p - 3):p + 1] = True
OK = set(day.index[day.good & ~nr]); DAYS = day.index
def at(x, tol):
    i = np.searchsorted(ts, x); return i if i < len(ts) and ts[i] <= x + tol else -1
def ret(t0, t1, tol0=120):
    i, j = at(t0, tol0), at(t1, 300)
    if i < 0 or j < 0 or IID[i] != IID[j]: return np.nan, np.nan
    return np.log(OP[j] / OP[i]) * 1e4, OP[i]
def etx(D, m): return int((pd.Timestamp(D).tz_localize(NY) + pd.Timedelta(minutes=m)).timestamp())
d = d[d.D.isin(OK)].reset_index(drop=True)
print("отчётов с консенсусом и полным днём:", len(d), "крупных:", int(d.big.sum()), "порог |S| сейчас:", round(d.thr.iloc[-1], 1))
# E0: строго бар t_rel-1 мин (до выхода), выход open t_rel+5
e0 = [(x.S, ret(x.t - 60, x.t + 300, tol0=0)[0]) for x in d.itertuples()]
e0 = pd.DataFrame(e0, columns=["S", "r"]).dropna()
X = np.c_[np.ones(len(e0)), e0.S]; be = np.linalg.lstsq(X, e0.r, rcond=None)[0]; e = (e0.r - X @ be).to_numpy()
XtXi = np.linalg.inv(X.T @ X); se = np.sqrt(np.diag(XtXi @ (X.T * e**2) @ X @ XtXi))
print(f"E0: n {len(e0)}, наклон {be[1]:.2f} bp/Bcf, t(HC0) {be[1] / se[1]:.2f}, corr {e0.S.corr(e0.r):.3f}", "-> ПРОШЛО" if be[1] / se[1] <= -3 else "-> СТОП")
if be[1] / se[1] > -3: raise SystemExit
def nextday(D):
    i = DAYS.searchsorted(D, side="right"); return DAYS[i] if i < len(DAYS) else None
rows = []
for x in d[d.big].itertuples():
    m_rel = x.et.hour * 60 + x.et.minute; s = -np.sign(x.S)   # s: направление продолжения
    o = {"D": x.D, "S": x.S, "dow": x.et.dayofweek}
    o["E1a"] = ret(x.t + 300, x.t + 3600)
    o["E1b"] = ret(x.t + 300, etx(x.D, 868)) if m_rel < 840 else (np.nan, np.nan)
    n = nextday(x.D); o["E1c"] = ret(etx(n, 540), etx(n, 868)) if n is not None and n in OK else (np.nan, np.nan)
    for k in ("E1a", "E1b", "E1c"): o[k + "_r"], o[k + "_px"] = s * o[k][0], o[k][1]; del o[k]
    rows.append(o)
T = pd.DataFrame(rows)
def line(r, px, D, lab):
    c = 0.002 / px * 1e4; net = r - c; tt = net.mean() / (net.std(ddof=1) / np.sqrt(len(net)))
    return net, f"{lab}: n {len(r)}, gross {r.mean():+.1f}, net {net.mean():+.1f}, t {tt:+.2f}"
for k in ("E1a", "E1b", "E1c"):
    t = T.dropna(subset=[k + "_r"]); srch = t[t.D < "2018-01-01"]; conf = t[t.D >= "2018-01-01"]
    dr = 1 if srch[k + "_r"].mean() > 0 else -1
    print(f"\n{k}: поиск 2010–2017 gross продолжения {srch[k + '_r'].mean():+.1f} bp (n {len(srch)}) -> направление {'продолжение' if dr > 0 else 'разворот'}")
    r = dr * conf[k + "_r"]; px = conf[k + "_px"]; c = 0.002 / px * 1e4
    net, s = line(r, px, conf.D, "  подтв. 2018–2026"); print(s)
    tt = net.mean() / (net.std(ddof=1) / np.sqrt(len(net)))
    h1 = net[conf.D < "2022-01-01"].mean(); h2 = net[conf.D >= "2022-01-01"].mean(); n4 = (r - 2 * c).mean()
    tr = np.sort(net.to_numpy())[: int(len(net) * 0.95)].mean()
    print(f"  2018–21 {h1:+.1f}, 2022–26 {h2:+.1f}, 4 тика {n4:+.1f}, без 5% {tr:+.1f}, медиана {net.median():+.1f}")
    print("  ->", "ПРОШЛО" if (tt >= 2.4 and h1 > 0 and h2 > 0 and n4 > 0 and tr > 0) else "не прошло")
    w = conf.D.dt.month.isin([11, 12, 1, 2, 3]); print("  справочно зима:", line(r[w], px[w], None, "")[1], "| лето:", line(r[~w], px[~w], None, "")[1])
    print("  справочно по годам:", (dr * t.set_index("D")[k + "_r"] - 0.002 / t.set_index("D")[k + "_px"] * 1e4).groupby(level=0).first().groupby(lambda z: z.year).mean().round(0).to_dict())
