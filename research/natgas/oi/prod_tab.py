import pandas as pd, numpy as np, math
df = pd.read_pickle("prod_events.pkl"); print(len(df), df.t.min(), df.t.max()); print(df.type.value_counts().to_dict())
def st(s):
    s = s.dropna(); n = len(s)
    return f"{s.mean():+6.1f} (t {s.mean() / (s.std(ddof=1) / math.sqrt(n)):+4.1f}, n={n}, ↑{(s > 0).mean() * 100:.0f}%)" if n > 2 else f"n={n}"
P = [("A", "2020", "2023-12-31"), ("B", "2024", "2026-08-18"), ("A+B", "2020", "2026-08-18"), ("2024–26", "2024", "2026-11-30"), ("C", "2026-08-19", "2026-11-30")]
for name in ("yur_big_buy", "oi_build_30m@no_pd"):
    g = df[df.type == name].set_index("t").sort_index()
    for c in ("M4ч", "N4ч", "M60м"):
        print(name, c, " | ".join(f"{p[0]}: {st(g.loc[p[1]:p[2]][c])}" for p in P))
# по годам для ключевых, MOEX 4ч, в сторону заявленного знака
S = {"yur_big_sell": -1, "fiz_short_liquidation": -1, "oi_build_30m@price_down": -1, "yur_pos_extreme_low": -1, "fiz_liquidation": 1, "yur_big_buy": 1}
print("\nпо годам, bp в сторону заявленного знака (NYMEX; fiz_liquidation 60м, остальные 4ч):")
for k, s in S.items():
    g = df[df.type == k]; c = "N60м" if k == "fiz_liquidation" else "N4ч"
    print(k, {y: f"{(s * x[c]).mean():+.0f}/{x[c].notna().sum()}" for y, x in g.groupby(g.t.dt.year)})
# пересечение медвежьих событий: объединённый «медвежий OI» (любое из 4) с декластером 240 мин, NYMEX 4ч
b = df[df.type.isin(["yur_big_sell", "fiz_short_liquidation", "oi_build_30m@price_down", "yur_pos_extreme_low"])].sort_values("t")
keep = []; last = None
for t in b.t:
    k = last is None or t.date() != last.date() or (t - last).total_seconds() >= 240 * 60
    keep.append(k); last = t if k else last
u = b[keep].set_index("t")
print("\nобъединённый медвежий OI (первое из 4 событий, декластер 240м):")
for c in ("M4ч", "N4ч"): print(c, " | ".join(f"{p[0]}: {st(u.loc[p[1]:p[2]][c])}" for p in P))
wd = u.index.weekday
print("N4ч ср+чт:", st(u[np.isin(wd, [2, 3])]["N4ч"]), "| прочие дни:", st(u[~np.isin(wd, [2, 3])]["N4ч"]))
