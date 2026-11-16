"""Предрег. 9, шаг 1: прогон движка paper_bot по истории; на каждой 15-минутной
отметке t (закрытие бара ts+60 == t) пишем признаки C и состояние OI из движка."""
import sys, csv, time, pickle, collections
sys.path.insert(0, "/home/ubuntu/repos/natgas_bot")
from paper_bot import replay
from paper_bot.features.oi import BEAR_TYPES
D = "/home/ubuntu/data/algopack/"
t0 = time.time()
with open(D + "futoi_NG.csv") as f1, open(D + "tradestats_NG.csv") as f2:
    evs = replay.history_oi_events(list(csv.DictReader(f1)), list(csv.DictReader(f2)))
pickle.dump(evs, open("/home/ubuntu/research/model/oi_events.pkl", "wb"))
print("OI events", len(evs), round(time.time() - t0), "s", flush=True)
rows = []
clouds = collections.deque()   # (close_ts, direction, spike)
bounces = collections.deque()  # (close_ts, side)
oi_hist = collections.deque()  # (ts, is_bear)
class Probe(replay.Engine):
    def on_oi_event(self, e):
        oi_hist.append((e.ts, e.type in BEAR_TYPES))
        return super().on_oi_event(e)
    def on_bar(self, bar):
        s = super().on_bar(bar)
        t = bar.ts + 60
        c = self.ctx.cloud
        if c: clouds.append((t, c["direction"], c["spike"]))
        f = next((x for _, x in self.ctx.ema.values() if x), 0)
        if f: bounces.append((t, f))
        if t % 900 == 0:
            while clouds and clouds[0][0] <= t - 900: clouds.popleft()
            while bounces and bounces[0][0] <= t - 3600: bounces.popleft()
            while oi_hist and oi_hist[0][0] <= t - 4 * 3600: oi_hist.popleft()
            r = {"t": t, "close": bar.close, "instrument": bar.instrument,
                 "cloud_n": len(clouds),
                 "cloud_dir": ({"BUY": 1, "SELL": -1}.get(clouds[-1][1], 0) if clouds else 0),
                 "cloud_spike": max((x[2] for x in clouds), default=0.0),
                 "bounce_60m": (bounces[-1][1] if bounces else 0),
                 "bear_active": int(self.ctx.bear.active(t)),
                 "oi_bear_4h": sum(1 for x in oi_hist if x[1]),
                 "oi_other_4h": sum(1 for x in oi_hist if not x[1])}
            for name, (ema, b) in self.ctx.ema.items():
                r[f"ema_{name}"] = ema
            rows.append(r)
        return s
replay.Engine = Probe
t0 = time.time()
book, eng = replay.run(replay.parquet_bars("/home/ubuntu/data/databento2/v0_all_prep.parquet"), evs)
print("replay", round(time.time() - t0), "s; rows", len(rows), "; сделок", len(book.done), flush=True)
pickle.dump({"rows": rows, "done": book.done}, open("/home/ubuntu/research/model/s1_engine.pkl", "wb"))
