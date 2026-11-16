import sys, os, csv, math, numpy as np, pandas as pd
from collections import defaultdict
os.chdir("/home/ubuntu/repos/algopack"); sys.path.insert(0, "bot"); sys.path.insert(0, ".")
import flow, signals
from research import prod_replay as PR
D = "/home/ubuntu/data/algopack/"
px = PR.load_prices(D + "tradestats_NG.csv"); px_days = defaultdict(list)
for t in px: px_days[t[:10]].append(t)
for v in px_days.values(): v.sort()
# --- события боевым кодом (копия replay_futoi/replay_flow, но с возвратом событий)
with open(D + "futoi_NG.csv") as fh: slices = signals.pair_slices(list(csv.DictReader(fh)))
by = defaultdict(list)
for s in slices: by[s.ts[:10]].append(s)
days = sorted(by); ev = []
for i, d in enumerate(days):
    if i < PR.TRAILING_DAYS: continue
    hist = [s for dd in days[max(0, i - PR.EXTREME_DAYS):i] for s in by[dd]]
    ev.extend(signals.detect(by[d], signals.compute_baseline(hist, PR.TRAILING_DAYS, PR.EXTREME_DAYS, PR.SKIP_FIRST_BARS), PR.SKIP_FIRST_BARS))
with open(D + "tradestats_NG.csv") as fh: bars = flow.rows_to_bars(list(csv.DictReader(fh)))
byb = defaultdict(list)
for b in bars: byb[b.ts[:10]].append(b)
daysb = sorted(byb)
for i, d in enumerate(daysb):
    if i < PR.TRAILING_DAYS: continue
    hist = [b for dd in daysb[i - PR.TRAILING_DAYS:i] for b in byb[dd]]
    ev.extend(flow.detect(byb[d], flow.compute_baseline(hist, PR.TRAILING_DAYS, PR.SKIP_FIRST_BARS), PR.SKIP_FIRST_BARS))
ev = PR.decluster(ev)
print("событий:", len(ev), "| FUTOI", days[0], "..", days[-1], "| tradestats", daysb[0], "..", daysb[-1])
# --- NYMEX
nx = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet", columns=["open", "volume", "instrument_id"]); nx = nx[nx.volume > 0]
nts = (nx.index.astype("int64") // 10**9).to_numpy(); nO = nx.open.to_numpy(); nI = nx.instrument_id.to_numpy()
def utc(ts): return int(pd.Timestamp(ts).tz_localize("Europe/Moscow").timestamp())
rows = []
for e in ev:
    after = [t for t in px_days.get(e.ts[:10], []) if t > e.ts]
    if not after: continue
    key = e.type
    if e.type == "oi_build_30m": key = "oi_build_30m@price_down" if e.detail.get("price_down") else "oi_build_30m@no_pd"
    r = {"type": key, "raw": e.type, "ts": e.ts, "entry_ts": after[0]}
    for lab, nb in (("60м", 12), ("4ч", 48)):
        r["M" + lab] = math.log(px[after[min(len(after) - 1, nb)]] / px[after[0]]) * 1e4
        t0 = utc(after[0]); a = np.searchsorted(nts, t0, side="left"); H = nb * 300
        if a < len(nts) and nts[a] - t0 <= 300:
            b = np.searchsorted(nts, nts[a] + H, side="left")
            if b < len(nts) and nts[b] - nts[a] <= H + 300 and nI[a] == nI[b]: r["N" + lab] = math.log(nO[b] / nO[a]) * 1e4
    r["cM"] = 2 * 0.001 / px[after[0]] * 1e4
    rows.append(r)
df = pd.DataFrame(rows); df["t"] = pd.to_datetime(df.ts)
# --- COMBO: второе событие <=120 мин после первого в тот же день
import ast
src = open("bot/ng_oi.py").read()
PAIRS = {"fiz_short_liquidation>oi_build_30m": (-60, "4ч"), "yur_big_sell>oi_build_30m": (-49, "4ч"), "yur_pos_extreme_low>oi_build_30m": (-83, "4ч"), "yur_big_buy>fiz_liquidation": (32, "4ч")}
HIST = {"yur_big_buy": (20, "4ч"), "yur_big_sell": (-27, "4ч"), "super_fiz_long": (-20, "60м"), "super_fiz_short": (36, "4ч"), "fiz_liquidation": (8, "60м"),
        "fiz_short_liquidation": (-19, "4ч"), "yur_pos_extreme_high": (39, "4ч"), "yur_pos_extreme_low": (-83, "4ч"), "oi_build_30m@price_down": (-37, "4ч")}
comb = []
for k in PAIRS:
    a, b = k.split(">")
    A = df[df.raw == a]; B = df[df.raw == b]
    for _, r in B.iterrows():
        m = A[(A.t < r.t) & (A.t >= r.t - pd.Timedelta(minutes=120)) & (A.t.dt.date == r.t.date())]
        if len(m): q = r.copy(); q["type"] = "combo:" + k; comb.append(q)
df = pd.concat([df, pd.DataFrame(comb)], ignore_index=True); df.to_pickle("/home/ubuntu/research/oi/prod_events.pkl")
P = [("A 2020–23", "2020", "2023-12-31"), ("B 2024–08.26", "2024", "2026-08-18"), ("A+B", "2020", "2026-08-18"), ("2024–26", "2024", "2026-11-30"), ("C свежие", "2026-08-19", "2026-11-30")]
def st(s):
    s = s.dropna(); n = len(s)
    if n < 3: return f"n={n}"
    return f"{s.mean():+6.1f} (t {s.mean() / (s.std(ddof=1) / math.sqrt(n)):+4.1f}, n={n}, ↑{(s > 0).mean() * 100:.0f}%)"
for name, (bp, lab) in {**HIST, **{"combo:" + k: v for k, v in PAIRS.items()}}.items():
    g = df[df.type == name].set_index("t").sort_index()
    print(f"\n{name} | заявлено {bp:+d} bp за {lab}")
    for src_, nm in (("M", "MOEX "), ("N", "NYMEX")):
        print("  " + nm + " " + " | ".join(f"{p[0]}: {st(g.loc[p[1]:p[2]][src_ + lab])}" for p in P))
print("\nсредние 2 тика MOEX, bp:", round(df.cM.mean(), 1))
