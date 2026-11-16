"""Предрег. 9: метрики и критерии C1–C7, DSR, вклад OI. Аргумент: pkl из s3_wf."""
import sys, pickle, numpy as np, pandas as pd
from scipy.stats import norm, skew, kurtosis
sys.path.insert(0, "/home/ubuntu/repos/natgas_bot")
M = "/home/ubuntu/research/model/"
R = pickle.load(open(sys.argv[1], "rb")); res, days = R["res"], pd.DatetimeIndex(R["days"])
P0, P1 = days.min(), days.max()
weeks = ((P1 - P0).days + 1) / 7
def daily(tr, net):
    return pd.Series(net, index=pd.DatetimeIndex(tr.d)).groupby(level=0).sum().reindex(days, fill_value=0.0)
def tclust(tr, net):
    s = pd.Series(net - net.mean(), index=tr.d.values).groupby(level=0).sum()
    return net.mean() * len(net) / np.sqrt((s ** 2).sum()) if len(net) > 1 else np.nan
def stats(tr, label):
    g = tr.gross.to_numpy(); net = g - tr.cost2.to_numpy(); net4 = g - 2 * tr.cost2.to_numpy()
    dly = daily(tr, net); sr = dly.mean() / dly.std() if dly.std() > 0 else 0.0
    yrs = {y: round(net[pd.DatetimeIndex(tr.d).year == y].mean(), 1) for y in sorted(set(pd.DatetimeIndex(tr.d).year))}
    k = int(np.ceil(len(net) * 0.05)); trim = np.sort(net)[:-k].mean() if k else net.mean()
    cum = dly.cumsum(); dd = (cum - cum.cummax()).min()
    return {"cfg": label, "n": len(net), "per_wk": round(len(net) / weeks, 2), "net": round(net.mean(), 2), "t": round(tclust(tr, net), 2),
            "net4": round(net4.mean(), 2), "trim5": round(trim, 2), "hit": round((net > 0).mean(), 3), "med": round(np.median(net), 1),
            "sr_d": sr, "sr_ann": round(sr * np.sqrt(252), 2), "maxdd": round(dd, 0), "years": yrs,
            "long_n": int((tr.side > 0).sum()), "long_net": round(net[tr.side.to_numpy() > 0].mean(), 1) if (tr.side > 0).any() else None,
            "short_net": round(net[tr.side.to_numpy() < 0].mean(), 1) if (tr.side < 0).any() else None,
            "_dly": dly}
rows = [stats(v["trades"], k) for k, v in res.items()]
# M0
done = pickle.load(open(M + "s1_engine.pkl", "rb"))["done"]
m0 = {}
for mod in ("ema_bounce_bear_oi_60m", "ema_bounce_bear_oi_240m"):
    x = [t for t in done if t["signal"].module == mod and t.get("net_bp") is not None]
    tr = pd.DataFrame({"d": pd.to_datetime([t["signal"].ts for t in x], unit="s", utc=True).tz_convert("America/New_York").normalize().tz_localize(None),
                       "side": -1, "gross": [t["gross_bp"] for t in x], "cost2": [t["gross_bp"] - t["net_bp"] for t in x]})
    m0[mod] = tr[(tr.d >= P0) & (tr.d <= P1)]
from paper_bot.strategy import us_market_closed
cal = pd.read_pickle("/home/ubuntu/research/cal/day.pkl"); cal.index = pd.DatetimeIndex(cal.index)
w = cal[cal.wd.isin([2, 3]) & ~pd.Series([us_market_closed(d.date()) for d in cal.index], index=cal.index) & cal.rth.notna()]
m0["wed_thu_short"] = pd.DataFrame({"d": w.index, "side": -1, "gross": -w.rth.values, "cost2": w.cost.values})
m0["wed_thu_short"] = m0["wed_thu_short"][(m0["wed_thu_short"].d >= P0) & (m0["wed_thu_short"].d <= P1)]
m0rows = [stats(v, "M0_" + k) for k, v in m0.items()]
best_m0 = max(m0rows, key=lambda r: r["sr_d"])
# DSR
srs = np.array([r["sr_d"] for r in rows]); V = srs.var(ddof=1) if len(srs) > 1 else 0.0
def dsr(r, N):
    g = 0.5772156649
    sr0 = np.sqrt(V) * ((1 - g) * norm.ppf(1 - 1 / N) + g * norm.ppf(1 - 1 / (N * np.e)))
    x = r["_dly"].to_numpy(); T = len(x); sk, ku = skew(x), kurtosis(x, fisher=False)
    return float(norm.cdf((r["sr_d"] - sr0) * np.sqrt(T - 1) / np.sqrt(1 - sk * r["sr_d"] + (ku - 1) / 4 * r["sr_d"] ** 2)))
for r in rows:
    r["dsr8"], r["dsr40"] = round(dsr(r, 8), 3), round(dsr(r, 40), 3)
    yv = [r["years"].get(y) for y in (2022, 2023, 2024, 2025)]
    r["C"] = {"C1": r["net"] > 0 and r["t"] >= 2.0, "C2": r["dsr8"] >= 0.95,
              "C3": sum(1 for v in yv if v is not None and v > 0) >= 3, "C4": r["net4"] > 0,
              "C5": r["trim5"] > 0, "C6": 1.5 <= r["per_wk"] <= 6, "C7": r["sr_d"] > best_m0["sr_d"]}
    r["pass"] = all(r["C"].values())
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
show = ["cfg", "n", "per_wk", "net", "t", "net4", "trim5", "hit", "med", "sr_ann", "maxdd", "long_n", "long_net", "short_net"]
print(f"OOS {P0.date()}..{P1.date()}, дней {len(days)}, недель {weeks:.1f}")
print(pd.DataFrame(m0rows)[show].to_string(index=False)); print("лучший M0:", best_m0["cfg"], "SR", best_m0["sr_ann"])
print(pd.DataFrame(rows)[show + ["dsr8", "dsr40"]].to_string(index=False))
for r in rows: print(r["cfg"], "годы", r["years"], "| критерии", {k: int(v) for k, v in r["C"].items()}, "PASS" if r["pass"] else "")
# вклад OI
for m in ("M1", "M2"):
    for H in (60, 240):
        a, c = f"{m}_H{H}_A-D", f"{m}_H{H}_A-C"
        ra = next((r for r in rows if r["cfg"] == a), None); rc = next((r for r in rows if r["cfg"] == c), None)
        if ra and rc:
            dif = ra["_dly"] - rc["_dly"]; print("вклад OI", m, H, "разница bp/день", round(dif.mean(), 2), "t", round(dif.mean() / dif.std() * np.sqrt(len(dif)), 2))
ok = [r for r in rows if r["pass"]]
if ok:
    top = max(ok, key=lambda r: r["dsr8"])
    near = [r for r in ok if top["dsr8"] - r["dsr8"] < 0.02]
    simp = sorted(near, key=lambda r: (r["cfg"].startswith("M2"), "A-D" in r["cfg"]))[0]
    print("ВЫБРАНА:", simp["cfg"])
else:
    print("НИ ОДНА конфигурация не прошла C1–C7")
pickle.dump({"rows": [{k: v for k, v in r.items() if k != "_dly"} for r in rows], "m0": [{k: v for k, v in r.items() if k != "_dly"} for r in m0rows]},
            open(sys.argv[1].replace(".pkl", "_eval.pkl"), "wb"))
