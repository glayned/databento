import sys, csv, time, pickle
sys.path.insert(0, "/home/ubuntu/repos/natgas_bot")
import pandas as pd, numpy as np
from paper_bot import replay
from paper_bot.features import oi as OI
from paper_bot.events import Bar
D = "/home/ubuntu/data/algopack/"
t0 = time.time()
with open(D + "futoi_NG.csv") as f1, open(D + "tradestats_NG.csv") as f2:
    evs = replay.history_oi_events(list(csv.DictReader(f1)), list(csv.DictReader(f2)))
print("OI events", len(evs), round(time.time() - t0), "s", flush=True)
ref = pd.read_pickle("/home/ubuntu/research/oi/prod_events.pkl"); ref = ref[~ref.type.str.startswith("combo:")]
a = set((e.type, e.ts) for e in evs)
b = set(zip(ref.type, (pd.to_datetime(ref.entry_ts).dt.tz_localize("Europe/Moscow").astype("int64") // 10**9)))
print("OI: движок", len(a), "эталон", len(b), "общих", len(a & b), "только движок", len(a - b), "только эталон", len(b - a))
clouds, bounces = [], []
class Probe(replay.Engine):
    def on_bar(self, bar):
        s = super().on_bar(bar)
        if self.ctx.cloud: clouds.append(bar.ts)
        f = next((x for _, x in self.ctx.ema.values() if x), 0)
        if f: bounces.append((bar.ts, f))
        return s
replay.Engine = Probe
t0 = time.time()
book, eng = replay.run(replay.parquet_bars("/home/ubuntu/data/databento2/v0_all_prep.parquet"), evs)
print("replay", round(time.time() - t0), "s; сделок", len(book.done), flush=True)
pickle.dump({"done": book.done, "clouds": clouds, "bounces": bounces}, open("engine_out.pkl", "wb"))
rc = set(pd.read_pickle("ref_clouds.pkl").ts); c = set(clouds)
print("клауды: движок", len(c), "эталон", len(rc), "общих", len(c & rc))
rb = pd.read_pickle("ref_bounce.pkl"); rb = set(zip(rb.ts, rb.b.astype(int))); bb = set(bounces)
print("отскоки: движок", len(bb), "эталон", len(rb), "общих", len(bb & rb))
re_ = pd.read_pickle("ref_ema.pkl")
mine = pd.DataFrame([{"ts": t["signal"].ts, "net": t.get("net_bp"), "g": t.get("gross_bp")} for t in book.done if t["signal"].module == "ema_bounce_bear_oi_60m"])
j = re_.merge(mine, on="ts", how="outer", indicator=True)
print("сигналы EMA: ", j._merge.value_counts().to_dict())
both = j[j._merge == "both"]; print("макс. расхождение gross, bp:", (both.g60 - both.g).abs().max(), "| NaN эталон/движок:", both.g60.isna().sum(), both.g.isna().sum())
for lab, lo, hi in (("2020–23", 2020, 2023), ("2024–26", 2024, 2026)):
    y = pd.to_datetime(mine.ts, unit="s").dt.year; x = mine.net[(y >= lo) & (y <= hi)].dropna()
    print(lab, "движок net", round(x.mean(), 1), "n", len(x), "| эталон", round((re_.g60 - re_.cost)[(re_.yr >= lo) & (re_.yr <= hi)].mean(), 1))
for mod, years in replay.summary(book.done).items():
    print(mod, {k: (v[0], round(v[1], 1), round(v[2], 1)) for k, v in years.items()})
