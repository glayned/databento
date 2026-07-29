import pandas as pd

df = pd.read_parquet('data/ng_1m_2010_2026.parquet')

# Проверяем реальные значения цен и объёмов
print("=== Цены и объёмы (первые 5 строк полностью) ===")
print(df[['open', 'high', 'low', 'close', 'volume']].head(5).to_string())

print("\n=== Статистика по close ===")
print(df['close'].describe())

print("\n=== Срез 2018+ ===")
df18 = df['2018-01-01':]
print(f"Строк с 2018: {len(df18):,}")
print(f"Диапазон: {df18.index.min()} → {df18.index.max()}")
print(df18[['open', 'high', 'low', 'close', 'volume']].head(3).to_string())
