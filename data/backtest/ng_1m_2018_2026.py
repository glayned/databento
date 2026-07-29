df = pd.read_parquet("data/ng_1m_2018_2026.parquet")

# Исключаем сильно деградированный день
df = df[df.index.date != pd.Timestamp("2018-10-21").date()]

print(f"Строк после очистки: {len(df):,}")
