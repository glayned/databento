"""Предрег. 10: технические проверки и Q1–Q3 (PREREG_FLOW.md)."""
import json, numpy as np, pandas as pd
NY = "America/New_York"
b = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet", columns=["open", "close", "volume", "instrument_id"])
b = b[(b.volume > 0) & (b.index >= "2022-10-01")]
b["ts"] = b.index.astype("int64") // 10**9
et = b.index.tz_convert(NY)
b["d"] = et.normalize().tz_localize(None); b["hm"] = et.hour * 60 + et.minute
b["dt"] = (et + pd.Timedelta(hours=6)).normalize().tz_localize(None)   # торговый день (вечер ET -> следующий)
b = b.reset_index(drop=True)
ts, OP, IID = b.ts.to_numpy(), b.open.to_numpy(), b.instrument_id.to_numpy()
def at_or_after(x, tol):
    i = np.searchsorted(ts, x); ok = i < len(ts); i2 = np.where(ok, i, 0)
    return np.where(ok & (ts[i2] <= x + tol), i2, -1)
# дни: как в предрег. 9 (s2_table.py)
rth = b[(b.hm >= 540) & (b.hm < 870)]; g = rth.groupby("d")
day = pd.DataFrame({"last_hm": g.hm.max(), "iid": g.instrument_id.agg(lambda s: s.mode().iloc[0])})
day = day[day.index.dayofweek < 5]
day["good"] = day.last_hm >= 810
nxt = day.iid.shift(-1); chg = ((nxt != day.iid) & nxt.notna()).to_numpy()
nr = np.zeros(len(day), bool)
for p in np.arange(len(day))[chg]: nr[max(0, p - 3):p + 1] = True
day["near_roll"] = nr
bad = set(pd.to_datetime(json.load(open("degraded_2324.json"))))
day["ok"] = day.good & ~day.near_roll & ~day.index.isin(bad) & (day.index >= "2023-01-01") & (day.index <= "2024-12-31")
OKD = set(day.index[day.ok])
eia = {d: 630 for d in day.index if d.dayofweek == 3 and day.good[d]}
for d in day.index[day.index.dayofweek == 2]:
    thu = d + pd.Timedelta(days=1)
    if thu not in day.index or not day.good.get(thu, False): eia[d] = 720
sched = {"2025-01-03": 630, "2025-01-08": 720, "2025-06-18": 720, "2025-11-14": 630, "2025-11-26": 720,
         "2025-12-29": 720, "2025-12-31": 720, "2026-11-13": 630, "2026-11-25": 720}
for s, hm in sched.items():
    d = pd.Timestamp(s)
    for k in [k for k in list(eia) if abs((k - d).days) <= 3 and k.isocalendar()[1] == d.isocalendar()[1]]: eia.pop(k)
    eia[d] = hm
# поток по минутам
f = pd.read_parquet("min_flow_2324.parquet")
for s in "ABN":
    if f"sum_{s}" not in f: f[f"sum_{s}"] = 0
f = f.rename(columns={"iid": "instrument_id"})
m = b.merge(f, left_on=["ts", "instrument_id"], right_on=["t", "instrument_id"], how="left").fillna({"sum_A": 0, "sum_B": 0, "sum_N": 0})
m = m[m.dt.isin(OKD) | m.d.isin(OKD)]
out = []
def P(*a): s = " ".join(str(x) for x in a); print(s); out.append(s)
# --- технические проверки
tot = m.sum_A + m.sum_B + m.sum_N
P("ТЕХ1 минут", len(m), "объём совпал точно", round((tot == m.volume).mean(), 4), "в пределах 1%", round(((tot - m.volume).abs() <= 0.01 * m.volume).mean(), 4))
ab = m.sum_A + m.sum_B
dl = np.where(ab > 0, (m.sum_B - m.sum_A) / ab.where(ab > 0, 1), np.nan)
r1 = np.log(m.close / m.open)
P("ТЕХ2 corr(δ минуты, доходность минуты)", round(pd.Series(dl).corr(pd.Series(r1.to_numpy())), 4))
P("ТЕХ3 доля объёма side=N", round(m.sum_N.sum() / tot.sum(), 4))
key = dict(zip(zip(m.ts, m.instrument_id), zip(m.sum_B, m.sum_A)))
def delta_window(t0, t1, iid):  # бары с ts в [t0, t1)
    i0, i1 = np.searchsorted(ts, t0), np.searchsorted(ts, t1)
    B = A = 0
    for i in range(i0, i1):
        if IID[i] != iid: continue
        x = key.get((ts[i], iid))
        if x: B += x[0]; A += x[1]
    return (B - A) / (A + B) if A + B > 0 else np.nan
def ret(t_in, H, iid, tol=120):  # open входа -> open через H минут (или к моменту t_out), тот же instrument
    i = at_or_after(np.array([t_in]), tol)[0]
    if i < 0 or IID[i] != iid: return np.nan, np.nan
    j = at_or_after(np.array([ts[i] + 60 * H]), 300)[0]
    if j < 0 or IID[j] != iid: return np.nan, np.nan
    return np.log(OP[j] / OP[i]) * 1e4, OP[i]
def stats(r, cost_px, day_key):
    r = np.asarray(r, float); c2 = 0.002 / np.asarray(cost_px) * 1e4
    net = r - c2; net4 = r - 2 * c2
    dfr = pd.DataFrame({"net": net, "d": day_key}); dm = dfr.groupby("d").net.mean()
    t = dm.mean() / (dm.std(ddof=1) / np.sqrt(len(dm)))
    yr = dfr.groupby(pd.to_datetime(dfr.d).dt.year).net.mean()
    trim = np.sort(net)[: int(np.floor(len(net) * 0.95))].mean()
    return dict(n=len(r), days=len(dm), gross=round(r.mean(), 2), net=round(net.mean(), 2), t=round(t, 2),
                h2025=round(yr.get(2023, np.nan), 2), h2026=round(yr.get(2024, np.nan), 2), net4=round(net4.mean(), 2),
                trim5=round(trim, 2), hit=round((net > 0).mean(), 3))
def verdict(s):
    c = [abs(s["t"]) >= 2.7, s["t"] > 0, s["h2025"] > 0 and s["h2026"] > 0, s["net4"] > 0 and s["trim5"] > 0]
    return "ПРОШЛО" if all(c) else f"не прошло {c}"
# --- Q1 клауды
cl = pd.read_pickle("/home/ubuntu/research/exh/ev_flow.pkl")[["timestamp", "D"]]
pos = np.searchsorted(ts, cl.timestamp.to_numpy()); pos = np.minimum(pos, len(ts) - 1)
cl = cl[ts[pos] == cl.timestamp.to_numpy()].copy(); cl["i"] = pos[ts[pos] == ts[pos]][:len(cl)] if False else np.searchsorted(ts, cl.timestamp.to_numpy())
cl["dt"] = b.dt.to_numpy()[cl.i]; cl["iid"] = IID[cl.i]
cl = cl[cl.dt.isin(OKD)]
cl["dl"] = [(lambda x: (x[0] - x[1]) / (x[0] + x[1]) if x and x[0] + x[1] > 0 else np.nan)(key.get((t, k))) for t, k in zip(cl.timestamp, cl.iid)]
P("клаудов в выборке", len(cl), "с дельтой", int(cl.dl.notna().sum()))
for name, sub, dirn in [("Q1a поток", cl[cl.dl.notna() & (cl.dl != 0)], lambda s: np.sign(s.dl)),
                        ("Q1b поглощение", cl[(cl.D != 0) & cl.dl.notna() & (np.sign(cl.dl) == -cl.D)], lambda s: s.D.astype(float))]:
    for H in (15, 60):
        rr = [ret(t + 60, H, k) for t, k in zip(sub.timestamp, sub.iid)]
        r = np.array([x[0] for x in rr]) * dirn(sub).to_numpy(); px = np.array([x[1] for x in rr])
        ok = ~np.isnan(r); s = stats(r[ok], px[ok], sub.dt.to_numpy()[ok])
        P(name, f"H{H}", s, verdict(s))
# --- Q2 утро EIA 10:30
q2 = []
for d in sorted(OKD):
    if eia.get(d) != 630: continue
    t0 = int((d.tz_localize(NY) + pd.Timedelta(minutes=540)).timestamp())
    iid = day.iid[d]
    dl2 = delta_window(t0, t0 + 85 * 60, iid)
    e = int((d.tz_localize(NY) + pd.Timedelta(minutes=626)).timestamp())
    r60, px = ret(e, 60, iid)
    x = int((d.tz_localize(NY) + pd.Timedelta(minutes=868)).timestamp())
    r2, _ = ret(e, (x - e) // 60, iid)
    q2.append((d, dl2, r60, r2, px))
q2 = pd.DataFrame(q2, columns=["d", "dl", "r60", "r1428", "px"]).dropna()
q2 = q2[q2.dl != 0]
P("Q2 дней", len(q2))
for col in ("r60", "r1428"):
    s = stats(q2[col] * np.sign(q2.dl), q2.px, q2.d); P("Q2", col, s, verdict(s))
# --- Q3 фильтр шорта ср/чт
q3 = []
for d in sorted(OKD):
    if d.dayofweek not in (2, 3): continue
    iid = day.iid[d]
    t8 = int((d.tz_localize(NY) + pd.Timedelta(minutes=480)).timestamp())
    dl3 = delta_window(t8, t8 + 59 * 60, iid)
    e = int((d.tz_localize(NY) + pd.Timedelta(minutes=541)).timestamp())
    x = int((d.tz_localize(NY) + pd.Timedelta(minutes=868)).timestamp())
    r, px = ret(e, (x - e) // 60, iid)
    q3.append((d, dl3, -r, px))
q3 = pd.DataFrame(q3, columns=["d", "dl", "short", "px"]).dropna()
q3["net"] = q3.short - 0.002 / q3.px * 1e4
q3["y"] = q3.d.dt.year
neg, posg = q3[q3.dl < 0], q3[q3.dl >= 0]
diff = neg.net.mean() - posg.net.mean()
tw = diff / np.sqrt(neg.net.var(ddof=1) / len(neg) + posg.net.var(ddof=1) / len(posg))
P("Q3 дней", len(q3), "δ<0:", len(neg), "δ≥0:", len(posg), "net шорт все", round(q3.net.mean(), 2))
P("Q3 net δ<0", round(neg.net.mean(), 2), "δ≥0", round(posg.net.mean(), 2), "разница", round(diff, 2), "t Уэлча", round(tw, 2))
good = neg if diff > 0 else posg
rows = []
for y in (2023, 2024):
    a = q3[q3.y == y]; gn, gp = a[a.dl < 0].net.mean(), a[a.dl >= 0].net.mean()
    rows.append((y, round(gn - gp, 2), round(good[good.y == y].net.mean(), 2), round(a.net.mean(), 2)))
P("Q3 по годам (год, разница, хорошая группа, все):", rows)
c3 = [abs(tw) >= 2.7, all(np.sign(r[1]) == np.sign(diff) for r in rows), all(r[2] > r[3] for r in rows)]
P("Q3", "ПРОШЛО" if all(c3) else f"не прошло {c3}")
open("f2_out_2324.txt", "w").write("\n".join(out) + "\n")
