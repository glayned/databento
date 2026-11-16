"""Предрег. 11 N: лонг вт 14:28 -> ср 09:00 ET, NG.v.0; контроль — другие ночи."""
import numpy as np, pandas as pd
day = pd.read_pickle("/home/ubuntu/research/cal/day.pkl")      # dow.py: open_in 09:00, open_out 14:28, night
b = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet", columns=["volume", "instrument_id"]); b = b[b.volume > 0]
et = b.index.tz_convert("America/New_York"); b["d"] = et.normalize().tz_localize(None); b["hm"] = et.hour * 60 + et.minute
rth = b[(b.hm >= 540) & (b.hm < 870)]; g = rth.groupby("d")
dd = pd.DataFrame({"last_hm": g.hm.max(), "iid": g.instrument_id.agg(lambda s: s.mode().iloc[0])}); dd = dd[dd.index.dayofweek < 5]
dd["good"] = dd.last_hm >= 810
nxt = dd.iid.shift(-1); chg = ((nxt != dd.iid) & nxt.notna()).to_numpy(); nr = np.zeros(len(dd), bool)
for p in np.arange(len(dd))[chg]: nr[max(0, p - 3):p + 1] = True
dd["near_roll"] = nr; dd["ok"] = dd.good & ~dd.near_roll
okp = dd.ok.shift(1)                                   # предыдущий торговый день
day = day.join(dd[["ok"]]).join(okp.rename("ok_prev"))
day = day[day.ok.fillna(False) & day.ok_prev.fillna(False) & day.night.notna()].copy()
day["prev_px"] = day.prev_out
day["c2"] = 0.002 / day.prev_px * 1e4
day["net"] = day.night - day.c2; day["net4"] = day.night - 2 * day.c2
def st(s, name):
    s = s.dropna(); n = len(s); t = s.mean() / (s.std(ddof=1) / np.sqrt(n))
    return f"{name}: n {n}, net {s.mean():+.1f} bp, t {t:+.2f}, медиана {s.median():+.1f}, ↑{(s > 0).mean()*100:.0f}%"
W = day[day.wd == 2]
print(st(W.net, "ночь на ср 2010–2026"))
for a, z in (("2010", "2017"), ("2018", "2023"), ("2024", "2026"), ("2025-11-14", "2026-11-13")):
    print(" ", st(W.loc[a:z].net, f"{a}–{z}"))
print("  4 тика:", round(W.net4.mean(), 1), "| без 5% лучших:", round(np.sort(W.net.to_numpy())[:int(len(W) * 0.95)].mean(), 1))
print("  по годам:", {y: round(v, 1) for y, v in W.groupby(W.index.year).net.mean().items()})
O = day[day.wd.isin([1, 3, 4])]
for wd, nm in ((1, "пн→вт"), (3, "ср→чт"), (4, "чт→пт")): print(" контроль", st(day[day.wd == wd].net, nm))
diff = W.net.mean() - O.net.mean(); tw = diff / np.sqrt(W.net.var() / len(W) + O.net.var() / len(O))
print(f"  разница ночь на ср − остальные (вт,чт,пт): {diff:+.1f} bp, t Уэлча {tw:+.2f}")
W[["night", "net", "prev_px"]].to_pickle("wed_night.pkl")
