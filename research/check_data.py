import pandas as pd
import glob, os

for path in sorted(glob.glob('data/*.parquet')):
    print("="*70)
    print(path, f"({os.path.getsize(path)/1e6:.1f} MB)")
    df = pd.read_parquet(path)
    print("shape:", df.shape)
    print("index:", type(df.index).__name__, "| tz:", getattr(df.index, 'tz', None))
    print("cols:", list(df.columns))
    print("range:", df.index.min(), "->", df.index.max())
    print("dtypes:\n", df.dtypes)
    print("head:\n", df.head(2).to_string())
    # candles per day stats
    daily = df.groupby(df.index.date).size()
    wd = pd.Series({d:c for d,c in daily.items() if pd.Timestamp(d).weekday()<=4})
    print(f"weekday days: {len(wd)} | mean candles/day: {wd.mean():.0f} | min: {wd.min()} max: {wd.max()}")
    # yearly row counts
    print("rows/year:\n", df.groupby(df.index.year).size().to_string())
