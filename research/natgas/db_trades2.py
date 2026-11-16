import databento as db
c = db.Historical()
kw = dict(dataset="GLBX.MDP3", symbols=["NG.v.0"], stype_in="continuous", schema="trades", start="2023-01-01", end="2025-01-01")
cost = c.metadata.get_cost(**kw); print("cost", cost, flush=True)
assert cost <= 28.0, cost
c.timeseries.get_range(**kw, path="/home/ubuntu/data/databento2/ng_trades_v0_2023_2024.dbn.zst")
print("saved", flush=True)
