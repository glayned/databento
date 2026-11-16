"""Предрег. 9, шаг 3: walk-forward 8 конфигураций на OOS 2022-01-01..2025-11-15 + M0, критерии C1–C7."""
import sys, pickle, warnings, numpy as np, pandas as pd
from scipy.stats import norm, skew, kurtosis
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import log_loss
warnings.filterwarnings("ignore")
M = "/home/ubuntu/research/model/"
A = ["wd_0", "wd_1", "wd_2", "wd_3", "wd_4", "min_0900", "eia_day", "min_eia", "winter", "dte"]
B = ["r15", "r60", "r240", "night", "prev_rth", "rv60", "atr_pct", "atr_rank"]
C = [f"dist_{t}" for t in ("15m", "30m", "1h", "2h", "4h")] + [f"slope_{t}" for t in ("15m", "30m", "1h", "2h", "4h")] \
    + ["cloud_n", "cloud_dir", "cloud_spike", "bounce_60m"]
D = ["yur_net_z", "d_yur_30m_z", "d_yur_4h_z", "d_fiz_nl_4h_z", "d_fiz_ns_4h_z", "disb30_z", "doi30_z", "d_missing",
     "bear_active", "oi_bear_4h", "oi_other_4h"]
FS = {"A-D": A + B + C + D, "A-C": A + B + C}
T0 = pd.Timestamp(sys.argv[1]) if len(sys.argv) > 1 else pd.Timestamp("2020-05-01")
OOS0 = pd.Timestamp(sys.argv[2]) if len(sys.argv) > 2 else pd.Timestamp("2022-01-01")
OOS1 = pd.Timestamp("2025-11-16")
ONLY = sys.argv[3].split(",") if len(sys.argv) > 3 else None
G = pd.read_pickle(M + "table.pkl")
G = G.dropna(subset=["atr", "atr_rank"] + [f"dist_{t}" for t in ("15m", "30m", "1h", "2h", "4h")])
G[["prev_rth", "night"]] = G[["prev_rth", "night"]].fillna(0)
G[[c for c in C if c.startswith("slope")]] = G[[c for c in C if c.startswith("slope")]].fillna(0)
G = G[(G.d >= T0) & G.moex_day].sort_values("t")
blocks = []
s = OOS0
while s < OOS1:
    e = min(s + pd.DateOffset(months=6), OOS1); blocks.append((s, e)); s = e

def simulate(t, sc, thr, H):
    out, end = [], -1
    for i in np.flatnonzero(np.abs(sc) > thr):
        if t[i] >= end:
            out.append(i); end = t[i] + 60 + H * 60
    return np.array(out, int)

def pick_thr(t, sc, H, weeks, target=3.0):
    lo, hi = 0.0, float(np.abs(sc).max())
    for _ in range(40):
        mid = (lo + hi) / 2
        if len(simulate(t, sc, mid, H)) / weeks > target: lo = mid
        else: hi = mid
    return hi

def fit(model, X, y):
    n = len(X); cut = int(n * 0.8)
    if model == "M1":
        best = None
        for c in (0.01, 0.1, 1.0):
            sc = StandardScaler().fit(X[:cut]); m = LogisticRegression(C=c, max_iter=2000).fit(sc.transform(X[:cut]), y[:cut])
            ll = log_loss(y[cut:], m.predict_proba(sc.transform(X[cut:]))[:, 1])
            if best is None or ll < best[0]: best = (ll, c)
        sc = StandardScaler().fit(X); m = LogisticRegression(C=best[1], max_iter=2000).fit(sc.transform(X), y)
        return (lambda Z: m.predict_proba(sc.transform(Z))[:, 1]), {"C": best[1]}
    m = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, min_samples_leaf=200, early_stopping=False, warm_start=True, max_iter=10)
    best = None
    for it in range(10, 301, 10):
        m.set_params(max_iter=it); m.fit(X[:cut], y[:cut])
        ll = log_loss(y[cut:], m.predict_proba(X[cut:])[:, 1])
        if best is None or ll < best[0]: best = (ll, it)
    m = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, min_samples_leaf=200, early_stopping=False, max_iter=best[1]).fit(X, y)
    return (lambda Z: m.predict_proba(Z)[:, 1]), {"iter": best[1]}

res = {}
for model in ("M1", "M2"):
    for H in (60, 240):
        for fs, cols in FS.items():
            key = f"{model}_H{H}_{fs}"
            if ONLY and key not in ONLY: continue
            U = G[G[f"in{H}"] & G[f"y{H}"].notna()]
            trades, meta = [], []
            for s, e in blocks:
                tr = U[U.d < s - pd.offsets.BDay(1)]
                # внутренняя валидация: разрыв 1 день между 80% и 20%
                cutd = tr.d.iloc[int(len(tr) * 0.8)]
                tr = pd.concat([tr[tr.d < cutd - pd.offsets.BDay(1)], tr[tr.d >= cutd]])
                X, y = tr[cols].to_numpy(float), (tr[f"y{H}"] > 0).to_numpy(int)
                pf, hp = fit(model, X, y)
                weeks = tr.d.nunique() / 5
                thr = pick_thr(tr.t.to_numpy(), pf(X) - 0.5, H, weeks)
                te = U[(U.d >= s) & (U.d < e)]
                sc = pf(te[cols].to_numpy(float)) - 0.5
                idx = simulate(te.t.to_numpy(), sc, thr, H)
                x = te.iloc[idx]
                side = np.sign(sc[idx])
                trades.append(pd.DataFrame({"t": x.t.values, "d": x.d.values, "side": side,
                                            "gross": side * x[f"y{H}"].values, "cost2": x.cost2.values}))
                meta.append({"block": str(s.date()), "thr": thr, **hp, "n": len(idx)})
                print(key, s.date(), hp, "thr", round(thr, 4), "n", len(idx), flush=True)
            res[key] = {"trades": pd.concat(trades, ignore_index=True), "meta": meta}
pickle.dump({"res": res, "blocks": blocks, "days": sorted(G[(G.d >= OOS0) & (G.d < OOS1)].d.unique())},
            open(M + f"s3_wf_{T0.year}_{OOS0.year}.pkl", "wb"))
