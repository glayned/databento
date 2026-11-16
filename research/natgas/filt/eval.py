import numpy as np, pandas as pd, math
def ms(s): s = pd.Series(s).dropna(); n = len(s); return s.mean(), (s.mean() / (s.std(ddof=1) / math.sqrt(n)) if n > 2 else np.nan), n
def st(s): m, t, n = ms(s); return f"{m:+6.1f} (t {t:+4.1f}, n={n})"
def dt(a, b):
    a, b = pd.Series(a).dropna(), pd.Series(b).dropna(); return (a.mean() - b.mean()) / math.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
def dd(s): c = np.cumsum(np.asarray(s)); return float((c - np.maximum.accumulate(c)).min())
S = {"S1 шорт ср+чт": (pd.read_pickle("s1.pkl"), [("2010–17", 2010, 2017), ("2018–26", 2018, 2026), ("2024–26", 2024, 2026), ("всё", 2010, 2026)]),
     "S2 медвежий OI 4ч": (pd.read_pickle("s2.pkl"), [("2020–23", 2020, 2023), ("2024–26", 2024, 2026), ("всё", 2020, 2026)])}
print("=== A. осцилляторы (net bp шорта)")
for nm, (t, P) in S.items():
    for lab, hi, lo in (("RSI>=50 | <50", t.rsi >= 50, t.rsi < 50), ("%D>=50 | <50", t.D >= 50, t.D < 50), ("опис. RSI>70 | <30", t.rsi > 70, t.rsi < 30), ("опис. %D>80 | <20", t.D > 80, t.D < 20), ("опис. K>D | K<D", t.K > t.D, t.K < t.D)):
        print(f"{nm} {lab}: " + " || ".join(f"{p[0]}: {st(t.net[hi & t.year.between(p[1], p[2])])} | {st(t.net[lo & t.year.between(p[1], p[2])])} Δt {dt(t.net[hi & t.year.between(p[1], p[2])], t.net[lo & t.year.between(p[1], p[2])]):+.1f}" for p in P))
print("\n=== B. стопы: среднее net (t) | доля срабатываний | худшая | maxDD")
for nm, (t, P) in S.items():
    for col, lab in (("net", "без стопа"), ("p30", "30 п."), ("p60", "60 п."), ("p100", "100 п."), ("p150", "150 п."), ("c1", "1%"), ("c2", "2%"), ("c3", "3%")):
        hit = t["h" + col].mean() * 100 if col != "net" else 0
        print(f"{nm} {lab:9s}: " + " | ".join(f"{p[0]}: {ms(t[col][t.year.between(p[1], p[2])])[0]:+6.1f} (t {ms(t[col][t.year.between(p[1], p[2])])[1]:+.1f}), DD {dd(t[col][t.year.between(p[1], p[2])]):.0f}" for p in P) + f" | сраб. {hit:.0f}% | худшая {t[col].min():.0f}")
print("\n=== C1. календарь walk-forward (сессия 09:00→14:28, издержки 3 тика), вне выборки 2015–2026")
a = pd.read_pickle("alldays.pkl"); a["ret"] = -a.gross   # лог-доходность лонга
for Nyr in (3, 5):
    rows = []
    for y in range(2015, 2027):
        h = a[a.year.between(y - Nyr, y - 1)]
        for wd in range(5):
            m, tt, n = ms(h.ret[h.wd == wd])
            if abs(tt) >= 1.5:
                g = a[(a.year == y) & (a.wd == wd)]; rows.append(pd.DataFrame({"year": y, "wd": wd, "side": np.sign(m), "net": np.sign(m) * g.ret - g.cost}))
    w = pd.concat(rows); print(f"окно {Nyr} лет: {st(w.net)}, сумма {w.net.sum():.0f} bp; 2024–26: {st(w.net[w.year >= 2024])}; ячейки (день/сторона → лет): {w.groupby(['wd', 'side']).year.nunique().to_dict()}")
    print("   по годам сумма:", {y: round(g.net.sum()) for y, g in w.groupby("year")})
f = a[a.wd.isin([2, 3]) & (a.year >= 2015)]; print(f"фиксированный шорт ср+чт 2015–2026: {st(f.net)}, сумма {f.net.sum():.0f} bp; 2024–26: {st(f.net[f.year >= 2024])}")
print("   по годам сумма:", {y: round(g.net.sum()) for y, g in f.groupby("year")})
print("\n=== C2. выключатель: среднее net последних 60 сделок > 0")
for nm, (t, P) in S.items():
    r = t.net.shift(1).rolling(60).mean(); on, off = t.net[r > 0], t.net[r <= 0]
    print(f"{nm}: взятые {st(on)} | пропущенные {st(off)} | Δt {dt(on, off):+.1f} | без выключателя с 61-й сделки {st(t.net[r.notna()])}; 2024–26 взятые {st(t.net[(r > 0) & (t.year >= 2024)])} / пропущенные {st(t.net[(r <= 0) & (t.year >= 2024)])}")
