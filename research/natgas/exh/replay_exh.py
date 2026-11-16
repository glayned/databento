"""Реплей продакшн-детектора alerts (gas) на NG.v.0 1m 2010-2026; сохраняет все клауды."""
import sys, contextlib, io, pickle, time
from collections import deque
sys.path.insert(0, "/home/ubuntu/repos/alerts")
import pandas as pd
import core, gas
cfg = gas.CONFIG
df = pd.read_parquet("/home/ubuntu/data/databento2/v0_all_prep.parquet")
df = df[df.volume > 0]
ts = (df.index.astype("int64") // 10**9).to_numpy()
O, H, L, C, V = (df[c].to_numpy() for c in ["open", "high", "low", "close", "volume"])
print("bars", len(df), "lookback", cfg.LOOKBACK_PERIOD, "thr", cfg.CLOUD_THRESHOLD, cfg.SESSION_MIN_VOLUME, flush=True)
history = deque(maxlen=cfg.LOOKBACK_PERIOD)
events, t0 = [], time.time()
sink = io.StringIO()
with contextlib.redirect_stdout(sink):
    for i in range(len(df)):
        candle = {"timestamp": int(ts[i]), "open": float(O[i]), "high": float(H[i]), "low": float(L[i]),
                  "close": float(C[i]), "volume": int(V[i])}
        sess, _ = core.get_session(candle["timestamp"], cfg)
        mv = cfg.SESSION_MIN_VOLUME.get(sess, cfg.MIN_VOLUME)
        cloud = core.check_cloud(candle, list(history), cfg, min_volume=mv)
        if cloud:
            cloud["index"], cloud["session"] = i, sess
            events.append(cloud)
        if candle["volume"] >= mv:      # как в core.handler / backtest.replay: история из ликвидных баров
            history.append(candle)
        if i % 200000 == 0:
            sink.seek(0); sink.truncate(0)
            print(i, len(events), round(time.time() - t0), file=sys.stderr, flush=True)
pickle.dump(events, open("events.pkl", "wb"))
print("events", len(events), "sec", round(time.time() - t0))
