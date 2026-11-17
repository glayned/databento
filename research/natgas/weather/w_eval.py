"""Предрег. 12: W0–W3 (PREREG_12.md). FEAT_ONLY=1 — только признаки, без цен."""
import os
from pathlib import Path
from zipfile import BadZipFile

import numpy as np
import pandas as pd

NY = "America/New_York"
W = Path.home() / "data" / "weather"
STEPS = np.arange(6, 361, 6)
GRID_SHAPE = (60, 26, 59)
pts = pd.read_csv(Path(__file__).with_name("gw_points.csv"))
LI = (pts.glat - 25).to_numpy()
LJ = (pts.glon + 125).to_numpy()
WT = pts.w.to_numpy()
def season(m): return "winter" if m in (11, 12, 1, 2, 3) else ("summer" if m in (6, 7, 8, 9) else None)
def gwdd(path, key):  # -> Series: день действия UTC -> GWDD (только полные сутки)
    run = pd.to_datetime(path.stem, format="%Y%m%d%H", utc=True)
    with np.load(path, allow_pickle=False) as data:
        grid = data[key]
        if not np.array_equal(data["steps"], STEPS) or grid.shape != GRID_SHAPE or not np.isfinite(grid).all():
            raise ValueError("неполная сетка прогноза")
        if key == "mean":
            std = data["std"]
            if (not np.array_equal(data["nmem"], np.full(60, 51))
                    or std.shape != GRID_SHAPE or not np.isfinite(std).all()
                    or ("missing_404" in data and data["missing_404"].any())):
                raise ValueError("неполный состав ENS")
        T = grid[:, LI, LJ]                                # [60, 55] K
    vt = run + pd.to_timedelta(STEPS, unit="h")
    day = (vt - pd.Timedelta(hours=1)).normalize()          # 06,12,18 -> d; 00:00(d+1) -> d
    F = (T - 273.15) * 9 / 5 + 32
    df = pd.DataFrame(F); df["day"] = day
    g = df.groupby("day"); cnt = g.size(); m = g.mean()
    m = m[(cnt == 4) & m.notna().all(axis=1)]
    dd = np.maximum(0, 65 - m.to_numpy()) + np.maximum(0, m.to_numpy() - 65)
    return run, pd.Series(dd @ WT, index=m.index)
def load(model, key):
    out = {}
    for p in sorted((W / model).glob("[0-9]" * 10 + ".npz")):
        try:
            run, values = gwdd(p, key)
        except (OSError, ValueError, KeyError, BadZipFile) as exc:
            print("пропуск", p.name, exc)
            continue
        out[run] = values
    return out

def require_ens_coverage(ens, months, boundary, check):
    # Последний день перед сезоном нужен для первого пересмотра.
    runs = pd.date_range("2023-01-18", "2026-11-15 12:00", freq="12h", tz="UTC")
    expected = runs[runs.month.isin(months) | ((runs.month == boundary[0]) & (runs.day == boundary[1]))]
    missing = expected.difference(ens.keys())
    if len(missing):
        examples = ", ".join(run.strftime("%Y%m%d%H") for run in missing[:5])
        raise SystemExit(
            f"{check}: полных прогонов ENS {len(expected) - len(missing)}/{len(expected)}. "
            f"Первые недостающие (UTC): {examples}"
        )

def rev(new, old, D, last=14):
    days = pd.date_range(D + pd.Timedelta(days=1), D + pd.Timedelta(days=last))
    c = [d for d in days if d in new.index and d in old.index]
    return (new[c].sum() - old[c].sum()) if c else np.nan, len(c)
def revisions(ens, gfs):
    rows = []
    for r, s in ens.items():
        D = r.normalize(); H = r.hour
        old = ens.get(r - pd.Timedelta(hours=12))
        if old is not None: x, n = rev(s, old, D); rows.append(("ens00" if H == 0 else "ens12", r, x, n))
        if H == 0 and (o24 := ens.get(r - pd.Timedelta(hours=24))) is not None: x, n = rev(s, o24, D); rows.append(("ens24", r, x, n))
    for r, s in gfs.items():
        if r.hour == 12 and (o := gfs.get(r - pd.Timedelta(hours=6))) is not None: x, n = rev(s, o, r.normalize()); rows.append(("gfs12", r, x, n))
    R = pd.DataFrame(rows, columns=["kind", "run", "dR", "ndays"]).dropna().sort_values("run")
    R["run"] = pd.to_datetime(R.run, utc=True)
    R["season"] = R.run.dt.month.map(season)
    R["D"] = R.run.dt.normalize()
    return R

def thr(dR):   # 67-й перцентиль |dR| строго прошлых прогонов того же вида, минимум 60
    a = dR.abs().to_numpy(); q = np.full(len(a), np.nan)
    for i in range(60, len(a)): q[i] = np.percentile(a[:i], 67)
    return q

def trade_features(ens):
    R = revisions(ens, load("gfs", "t"))
    R["thr"] = R.groupby("kind").dR.transform(thr)
    R["big"] = R.dR.abs() >= R.thr
    R.to_pickle("revisions.pkl")
    print(R.groupby(["kind", "season"]).agg(n=("dR", "size"), nd=("ndays", "median"), sd=("dR", "std"), big=("big", "sum")))
    return R

ens = load("ens", "mean")
if os.getenv("FEAT_ONLY"):
    trade_features(ens)
    raise SystemExit
require_ens_coverage(ens, (11, 12, 1, 2, 3), (10, 31), "W0")
R = revisions(ens, {})
# ---- цены
b = pd.read_parquet(Path.home() / "data/databento2/v0_all_prep.parquet", columns=["open", "volume", "instrument_id"])
b = b[(b.volume > 0) & (b.index >= "2022-12-01")]
ts = (b.index.astype("int64") // 10**9).to_numpy(); OP = b.open.to_numpy(); IID = b.instrument_id.to_numpy()
et = b.index.tz_convert(NY); bd = et.normalize().tz_localize(None); hm = et.hour * 60 + et.minute
rth = pd.DataFrame({"d": bd, "hm": hm, "iid": IID})[(hm >= 540) & (hm < 870)]; g = rth.groupby("d")
day = pd.DataFrame({"last_hm": g.hm.max(), "iid": g.iid.agg(lambda s: s.mode().iloc[0])}); day = day[day.index.dayofweek < 5]
day["good"] = day.last_hm >= 810
nxt = day.iid.shift(-1); chg = ((nxt != day.iid) & nxt.notna()).to_numpy(); nr = np.zeros(len(day), bool)
for p in np.arange(len(day))[chg]: nr[max(0, p - 3):p + 1] = True
OK = set(day.index[day.good & ~nr])
def at(x, tol):
    i = np.searchsorted(ts, x); return i if i < len(ts) and ts[i] <= x + tol else -1
def ret(t0, t1):   # open первой минуты >= t0 -> open >= t1, тот же контракт; (bp, цена входа)
    i, j = at(t0, 120), at(t1, 300)
    if i < 0 or j < 0 or IID[i] != IID[j]: return np.nan, np.nan
    return np.log(OP[j] / OP[i]) * 1e4, OP[i]
def utc(D, hhmm): return int((D + pd.Timedelta(hours=hhmm // 100, minutes=hhmm % 100)).timestamp())
def etx(D, hm_): return int((pd.Timestamp(D.date()).tz_localize(NY) + pd.Timedelta(minutes=hm_)).timestamp())
def etday(t): return pd.Timestamp(t, unit="s", tz="UTC").tz_convert(NY).normalize().tz_localize(None)
# W0
w0 = []
for k, (a, z) in (("ens00", (635, 745)), ("ens12", (1835, 1945))):
    for _, x in R[(R.kind == k) & (R.season == "winter")].iterrows():
        t0, t1 = utc(x.D, a), utc(x.D, z)
        if etday(t0) not in OK: continue
        r, _ = ret(t0, t1)
        if not np.isnan(r): w0.append((x.D, k, x.dR, r))
w0 = pd.DataFrame(w0, columns=["D", "kind", "dR", "r"])
X = np.c_[np.ones(len(w0)), w0.dR]
if w0.D.nunique() < 2 or np.linalg.matrix_rank(X) < 2:
    raise SystemExit("W0: недостаточно данных для оценки")
beta = np.linalg.lstsq(X, w0.r, rcond=None)[0]; e = w0.r - X @ beta
XtXi = np.linalg.inv(X.T @ X); meat = sum(np.outer(X[g_].T @ e[g_], X[g_].T @ e[g_]) for g_ in w0.groupby("D").indices.values())
se = np.sqrt(np.diag(XtXi @ meat @ XtXi))
t_w0 = beta[1] / se[1] if se[1] > 0 else np.nan
print(f"W0 зима: n {len(w0)}, наклон {beta[1]:.3f} bp на 1 GWDD, t (кластер по дням) {t_w0:.2f}, corr {w0.dR.corr(w0.r):.3f}")
for k in ("ens00", "ens12"):
    s = w0[w0.kind == k]; print(f"  {k}: n {len(s)}, corr {s.dR.corr(s.r):.3f}")
if not (beta[1] > 0 and np.isfinite(t_w0) and t_w0 >= 3):
    print("  W0 НЕ ПРОШЛО — СТОП по предрегистрации")
    raise SystemExit
print("  ПРОШЛО")
# W1–W3
require_ens_coverage(ens, (6, 7, 8, 9), (5, 31), "W1–W3")
R = trade_features(ens)
def trades(kind, t_in, t_out, seas):
    o = []
    for _, x in R[(R.kind == kind) & (R.season == seas) & R.big].iterrows():
        a, z = t_in(x.D), t_out(x.D)
        if z < a + 1800 or etday(a) not in OK: continue
        r, px = ret(a, z)
        if not np.isnan(r): o.append((x.D, np.sign(x.dR) * r, px))
    return pd.DataFrame(o, columns=["D", "r", "px"])
def st(t):
    c = 0.002 / t.px * 1e4; net = t.r - c; n4 = t.r - 2 * c
    tt = net.mean() / (net.std(ddof=1) / np.sqrt(len(net)))
    a = net[t.D < pd.Timestamp("2025-01-01", tz="UTC")]; z = net[t.D >= pd.Timestamp("2025-01-01", tz="UTC")]
    tr = np.sort(net.to_numpy())[: int(len(net) * 0.95)].mean()
    ok = tt >= 2.5 and a.mean() > 0 and z.mean() > 0 and n4.mean() > 0 and tr > 0
    return f"n {len(t)}, gross {t.r.mean():+.1f}, net {net.mean():+.1f}, t {tt:+.2f}, поиск {a.mean():+.1f} (n {len(a)}), подтв. {z.mean():+.1f} (n {len(z)}), 4 тика {n4.mean():+.1f}, без 5% {tr:+.1f} -> {'ПРОШЛО' if ok else 'не прошло'}"
T = {"W1a": ("ens00", lambda D: utc(D, 806), lambda D: utc(D, 906)),
     "W1b": ("ens00", lambda D: utc(D, 806), lambda D: utc(D, 1206)),
     "W2": ("ens24", lambda D: etx(D, 540), lambda D: etx(D, 868)),
     "W3": ("gfs12", lambda D: utc(D, 1735), lambda D: etx(D, 868))}
for seas in ("winter", "summer"):
    for nm, (k, a, z) in T.items():
        t = trades(k, a, z, seas)
        print(seas, nm, st(t) if len(t) > 5 else f"мало сделок ({len(t)})")
