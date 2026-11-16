import sys, pickle
sys.path.insert(0, "/home/ubuntu/repos/natgas_bot")
import pandas as pd, numpy as np
from paper_bot import live, replay
from paper_bot.store import Store
from paper_bot.features import oi as OI, clouds as C
from paper_bot.features.ema import EmaBounce
from paper_bot.vendor import algopack_signals as signals, algopack_flow as flow
S = Store("/home/ubuntu/research/live_fw/data")
# 1. OI: события по данным, скачанным живым кодом, против эталона
ref = pd.read_pickle("/home/ubuntu/research/oi/prod_events.pkl"); ref = ref[~ref.type.str.startswith("combo:")]
ref["d"] = pd.to_datetime(ref.entry_ts).dt.strftime("%Y-%m-%d")
days = S.days("futoi", "9")[-25:]
mine = set()
for d in days:
    base = live._baseline(S, d)
    evs = OI.day_events(signals.pair_slices(S.load_day("futoi", d)), base["futoi"], flow.rows_to_bars(S.load_day("tradestats", d) or []), base["flow"])
    mine |= {(OI.event_type(e), OI.msk_epoch(e.ts) + 300) for e in evs}
r = ref[ref.d.isin(days)]
rs = set(zip(r.type, pd.to_datetime(r.entry_ts).dt.tz_localize("Europe/Moscow").astype("int64") // 10**9))
print("OI за", days[0], "..", days[-1], ": живой код", len(mine), "эталон", len(rs), "общих", len(mine & rs))
print(" только живой", sorted(mine - rs)[:8]); print(" только эталон", sorted(rs - mine)[:8])
import os; os.remove("/home/ubuntu/research/live_fw/data/oi_baseline.json")
# 2. клауды и отскоки: Finam против Databento
fb = list(S.bars(0))
db = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet")
print("Databento до", db.index.max() if db.index.name else db.iloc[-1].to_dict())
print("Finam", len(fb), pd.to_datetime(fb[0].ts, unit="s"), pd.to_datetime(fb[-1].ts, unit="s"), {b.instrument for b in fb})
pickle.dump(fb, open("finam_bars.pkl", "wb"))
