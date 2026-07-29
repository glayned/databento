import pandas as pd

df_early = pd.read_parquet("data/ng_1m_2010_2018.parquet")
df_late  = pd.read_parquet("data/ng_1m_2018_2026.parquet")

df_full = pd.concat([df_early, df_late]).sort_index().drop_duplicates()
df_full.to_parquet("data/ng_1m_2010_2026.parquet")

print(f"Ранний период:  {len(df_early):,} строк")
print(f"Поздний период: {len(df_late):,} строк")
print(f"Итого:          {len(df_full):,} строк")
