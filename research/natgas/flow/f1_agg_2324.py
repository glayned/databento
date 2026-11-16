import databento as db, pandas as pd, numpy as np, time
t0 = time.time()
st = db.DBNStore.from_file("/home/ubuntu/data/databento2/ng_trades_v0_2023_2024.dbn.zst")
parts = []
n = 0
for df in st.to_df(count=5_000_000, map_symbols=False):
    df = df.reset_index()
    n += len(df)
    m = (df["ts_event"].astype("int64") // 60_000_000_000) * 60
    g = pd.DataFrame({"t": m.values, "iid": df["instrument_id"].values, "side": df["side"].values, "size": df["size"].values.astype("int64")})
    parts.append(g.groupby(["t", "iid", "side"])["size"].agg(["sum", "count"]))
    print(n, round(time.time() - t0), flush=True)
a = pd.concat(parts).groupby(level=[0, 1, 2]).sum().unstack("side", fill_value=0)
a.columns = [f"{x}_{s}" for x, s in a.columns]
a = a.reset_index()
a.to_parquet("min_flow_2324.parquet")
print("rows", len(a), "trades", n, "sec", round(time.time() - t0))
