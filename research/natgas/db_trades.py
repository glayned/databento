import databento as db
c = db.Historical()
kw = dict(dataset="GLBX.MDP3", symbols=["NG.v.0"], stype_in="continuous", schema="trades", start="2025-01-01", end="2026-11-14")
cost = c.metadata.get_cost(**kw)
print("cost", cost, flush=True)
assert cost <= 30.0, cost
c.timeseries.get_range(**kw, path="/home/ubuntu/data/databento2/ng_trades_v0_2025_2026.dbn.zst")
print("saved", flush=True)
