"""Предрег. 9, шаг 2: таблица решений. Признаки A, B, D + C из движка (s1), исходы H60/H240."""
import pickle, numpy as np, pandas as pd
M = "/home/ubuntu/research/model/"; AP = "/home/ubuntu/data/algopack/"
NY, MSK = "America/New_York", "Europe/Moscow"
b = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet",
                    columns=["open", "high", "low", "close", "volume", "instrument_id"])
b = b[b.volume > 0]
import os
CUT = int(os.getenv("CUT", "0"))  # тест утечек: всё после CUT удалено
if CUT: b = b[b.index.astype("int64") // 10**9 + 60 <= CUT]
b["ts"] = b.index.astype("int64") // 10**9
et = b.index.tz_convert(NY)
b["d"] = et.normalize().tz_localize(None); b["hm"] = et.hour * 60 + et.minute
b = b.reset_index(drop=True)
ts = b.ts.to_numpy()
def at_or_after(x, tol=300):  # индекс первого бара с ts >= x (не позже x+tol), иначе -1
    i = np.searchsorted(ts, x); ok = (i < len(ts)); i2 = np.where(ok, i, 0)
    return np.where(ok & (ts[i2] <= x + tol), i2, -1)
def at_or_before(x):
    i = np.searchsorted(ts, x, side="right") - 1; return i
# --- дни: праздники/укороченные (по данным), ролл, дневные H/L/C, 09:00 и 14:28
rth = b[(b.hm >= 540) & (b.hm < 870)]
g = rth.groupby("d")
day = pd.DataFrame({"last_hm": g.hm.max(), "iid": g.instrument_id.agg(lambda s: s.mode().iloc[0])})
full = b.groupby("d").agg(H=("high", "max"), L=("low", "min"), C=("close", "last"))
day = day.join(full, how="left")
day = day[day.index.dayofweek < 5]
day["good"] = day.last_hm >= 810
nxt = day.iid.shift(-1); chg = (nxt != day.iid) & nxt.notna()
pos = np.arange(len(day)); roll_pos = pos[chg.to_numpy()]
near_roll = np.zeros(len(day), bool)
for p in roll_pos: near_roll[max(0, p - 3):p + 1] = True
day["near_roll"] = near_roll
def px_at(dd, hm):
    x = (dd.tz_localize(NY) + pd.Timedelta(minutes=hm)).astype("int64") // 10**9
    i = at_or_after(x.to_numpy(), 120); return np.where(i >= 0, b.open.to_numpy()[np.maximum(i, 0)], np.nan)
day["p0900"] = px_at(day.index, 540); day["p1428"] = px_at(day.index, 868)
day["prev_rth"] = np.log(day.p1428 / day.p0900).shift(1) * 1e4
day["night"] = np.log(day.p0900 / day.p1428.shift(1)) * 1e4
tr = pd.concat([day.H - day.L, (day.H - day.C.shift(1)).abs(), (day.L - day.C.shift(1)).abs()], axis=1).max(axis=1)
day["atr"] = tr.rolling(14).mean().shift(1)                      # только прошлые дни
day["atr_pct"] = day.atr / day.C.shift(1)
day["atr_rank"] = day.atr_pct.rolling(250, min_periods=60).apply(lambda s: (s[:-1] < s[-1]).mean(), raw=True)
# --- EIA: четверг 10:30; если четверг не торгуется NYMEX -> среда 12:00; 2025–26 по расписанию EIA
eia = {}
for d in day.index:
    if d.dayofweek == 3 and day.good.get(d, False): eia[d] = 630
for d in day.index[day.index.dayofweek == 2]:
    thu = d + pd.Timedelta(days=1)
    if thu not in day.index or not day.good.get(thu, False): eia[d] = 720
sched = {"2025-01-03": 630, "2025-01-08": 720, "2025-06-18": 720, "2025-11-14": 630, "2025-11-26": 720,
         "2025-12-29": 720, "2025-12-31": 720, "2026-11-13": 630, "2026-11-25": 720}
for s, hm in sched.items():
    d = pd.Timestamp(s)
    wk = [k for k in list(eia) if abs((k - d).days) <= 3 and k.isocalendar()[1] == d.isocalendar()[1]]
    for k in wk: eia.pop(k)
    eia[d] = hm
# --- экспирация NG: 3 рабочих дня до 1-го числа месяца поставки
def expiry(y, m):
    d = pd.Timestamp(y, m, 1) - pd.offsets.BDay(3); return d
exps = sorted(expiry(y, m) for y in range(2010, 2028) for m in range(1, 13))
exps = pd.DatetimeIndex(exps)
# --- сетка из s1
s1 = pickle.load(open(M + "s1_engine.pkl", "rb"))
G = pd.DataFrame(s1["rows"])
if CUT: G = G[G.t <= CUT]; s1["rows"] = [r for r in s1["rows"] if r["t"] <= CUT]
tt = pd.to_datetime(G.t, unit="s", utc=True)
e = tt.dt.tz_convert(NY); G["d"] = e.dt.normalize().dt.tz_localize(None); G["hm"] = e.dt.hour * 60 + e.dt.minute
G = G[(G.hm >= 120) & (G.hm <= 868 - 60)].copy()
G = G.join(day[["good", "near_roll", "prev_rth", "night", "atr", "atr_pct", "atr_rank"]], on="d")
if not CUT: G = G[G.good.fillna(False) & ~G.near_roll.fillna(True)]  # фильтр выборки, не признак
m = (tt.loc[G.index].dt.tz_convert(MSK) + pd.Timedelta(minutes=1)); mm = m.dt.hour * 60 + m.dt.minute
G = G[~(((mm >= 840) & (mm < 845)) | ((mm >= 1130) & (mm < 1145)))]
# --- A
for k in range(5): G[f"wd_{k}"] = (G.d.dt.dayofweek == k).astype(int)
G["min_0900"] = G.hm - 540
eh = G.d.map(eia)
G["eia_day"] = eh.notna().astype(int); G["min_eia"] = (G.hm - eh).fillna(0)
G["winter"] = G.d.dt.month.isin([11, 12, 1, 2, 3]).astype(int)
nx = exps[np.searchsorted(exps.values, G.d.values)]
G["dte"] = np.busday_count(G.d.values.astype("M8[D]"), nx.values.astype("M8[D]"))
# --- B
cl = b.close.to_numpy()
for k in (15, 60, 240):
    i = at_or_before(G.t.to_numpy() - 60 - k * 60)
    G[f"r{k}"] = np.log(G.close.to_numpy() / cl[i]) * 1e4
G["night"] = np.where(G.hm >= 540, G.night, 0.0)
lr = np.r_[0, np.diff(np.log(cl))]; lr[np.r_[False, np.diff(ts) > 600]] = 0
c2 = np.cumsum(lr ** 2); i1 = at_or_before(G.t.to_numpy() - 60); i0 = at_or_before(G.t.to_numpy() - 3660)
G["rv60"] = np.sqrt(c2[i1] - c2[i0]) * 1e4
# --- C
for tf, sec in (("15m", 900), ("30m", 1800), ("1h", 3600), ("2h", 7200), ("4h", 14400)):
    G[f"dist_{tf}"] = (G.close - G[f"ema_{tf}"]) / G.atr
    full_e = pd.DataFrame(s1["rows"]).set_index("t")[f"ema_{tf}"]   # EMA меняется только на закрытии бара ТФ
    gid = full_e.ne(full_e.shift()).cumsum()
    first = full_e.groupby(gid).first()
    prev = gid.reindex(G.t).map(lambda k: first.get(k - 10, np.nan)).to_numpy()
    G[f"slope_{tf}"] = np.sign(G[f"ema_{tf}"].to_numpy() - prev)
# --- D: FUTOI (YUR; FIZ нетто = −YUR нетто тождественно), tradestats
f = pd.read_csv(AP + "futoi_NG.csv")
f["k"] = (pd.to_datetime(f.tradedate + " " + f.tradetime).dt.tz_localize(MSK).astype("int64") // 10**9) + 60
if CUT: f = f[f.k <= CUT]
y = f[f.clgroup == "YUR"].set_index("k")[["pos", "tradedate"]]
z = f[f.clgroup == "FIZ"].set_index("k")[["pos_long_num", "pos_short_num"]]
F = y.join(z, how="inner").sort_index()
F["day"] = pd.to_datetime(F.tradedate)
def zcol(s, days, base_ms):
    return s / np.sqrt(F.day.map(base_ms))
dn = F.groupby("day")
eod = dn.pos.last(); mu = eod.rolling(250, min_periods=60).mean().shift(1); sd = eod.rolling(250, min_periods=60).std().shift(1)
F["yur_net_z"] = (F.pos - F.day.map(mu)) / F.day.map(sd)
def dz(series, lag, name):
    d = series - series.shift(lag)
    ms = (d ** 2).groupby(F.day).mean().rolling(250, min_periods=60).mean().shift(1)
    F[name] = d / np.sqrt(F.day.map(ms))
dz(F.pos, 6, "d_yur_30m_z"); dz(F.pos, 48, "d_yur_4h_z")
dz(F.pos_long_num, 48, "d_fiz_nl_4h_z"); dz(F.pos_short_num, 48, "d_fiz_ns_4h_z")
T = pd.read_csv(AP + "tradestats_NG.csv")
T["k"] = (pd.to_datetime(T.tradedate + " " + T.tradetime).dt.tz_localize(MSK).astype("int64") // 10**9) + 300 + 60
if CUT: T = T[T.k <= CUT]
T = T.groupby("k").agg(vb=("vol_b", "sum"), vs=("vol_s", "sum"), oi=("oi_close", "sum"), day=("tradedate", "first")).sort_index()
T["day"] = pd.to_datetime(T.day)
def dzT(d, name):
    ms = (d ** 2).groupby(T.day).mean().rolling(250, min_periods=60).mean().shift(1)
    T[name] = d / np.sqrt(T.day.map(ms))
dzT((T.vb - T.vs).rolling(6).sum(), "disb30_z"); dzT(T.oi - T.oi.shift(6), "doi30_z")
G = G.sort_values("t")
Fd = F[["yur_net_z", "d_yur_30m_z", "d_yur_4h_z", "d_fiz_nl_4h_z", "d_fiz_ns_4h_z"]].reset_index().rename(columns={"k": "kf"})
G = pd.merge_asof(G, Fd, left_on="t", right_on="kf", direction="backward", tolerance=1800)
Td = T[["disb30_z", "doi30_z"]].reset_index().rename(columns={"k": "kt"})
G = pd.merge_asof(G, Td, left_on="t", right_on="kt", direction="backward", tolerance=1800)
G["moex_day"] = G.d.isin(pd.to_datetime(f.tradedate).dt.normalize().unique()) | (G.d < "2020-02-03")
DCOL = ["yur_net_z", "d_yur_30m_z", "d_yur_4h_z", "d_fiz_nl_4h_z", "d_fiz_ns_4h_z", "disb30_z", "doi30_z"]
G["d_missing"] = G[DCOL].isna().any(axis=1).astype(int)
G[DCOL] = G[DCOL].replace([np.inf, -np.inf], np.nan).fillna(0).clip(-10, 10)
# --- исходы
op = b.open.to_numpy(); iid = b.instrument_id.to_numpy()
ie = at_or_after(G.t.to_numpy() + 60, 240)
for H in (60, 240):
    ix = at_or_after(G.t.to_numpy() + 60 + H * 60, 240)
    ok = (ie >= 0) & (ix >= 0) & (iid[np.maximum(ie, 0)] == iid[np.maximum(ix, 0)])
    pe, px = op[np.maximum(ie, 0)], op[np.maximum(ix, 0)]
    G[f"y{H}"] = np.where(ok, np.log(px / pe) * 1e4, np.nan)
    G[f"in{H}"] = ok & (G.hm <= 868 - 60 - H)
G["cost2"] = 0.002 / op[np.maximum(ie, 0)] * 1e4
G.to_pickle(M + (f"table_cut{CUT}.pkl" if CUT else "table.pkl"))
print(len(G), G.d.min(), G.d.max(), "in60", int(G.in60.sum()), "in240", int(G.in240.sum()), "moex_day", int(G.moex_day.sum()))
print("NaN по признакам:", G.isna().sum()[G.isna().sum() > 0].to_dict())
