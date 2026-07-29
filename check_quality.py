import pandas as pd
from pathlib import Path

FILES = {
    "NG":    "data/ng_1m_2010_2026.parquet",
    "SI":    "data/si_1m_2010_2026.parquet",
    "GC":    "data/gc_1m_2010_2026.parquet",
    "DX":    "data/dx_1m_2018_2026.parquet",
    "COCOA": "data/cocoa_london_1m_2018_2026.parquet",
}

# Пороги только для рабочих дней (пн–пт)
MIN_CANDLES_WEEKDAY = {
    "NG":    600,
    "SI":    50,
    "GC":    80,
    "DX":    600,
    "COCOA": 200,
}

DEGRADED_DAYS = {}

for symbol, path in FILES.items():
    if not Path(path).exists():
        print(f"\n⏳ {symbol}: файл не найден")
        continue

    df = pd.read_parquet(path)
    daily_counts = df.groupby(df.index.date).size()

    # Фильтруем только рабочие дни (пн=0 ... пт=4)
    weekday_counts = {
        d: c for d, c in daily_counts.items()
        if pd.Timestamp(d).weekday() <= 4   # только пн–пт
    }
    weekday_series = pd.Series(weekday_counts)
    threshold = MIN_CANDLES_WEEKDAY[symbol]
    bad_days = weekday_series[weekday_series < threshold]

    print(f"\n{'='*50}")
    print(f"📊 {symbol}")
    print(f"   Всего строк:             {len(df):,}")
    print(f"   Всего дней (вкл. выхн.): {len(daily_counts):,}")
    print(f"   Рабочих дней (пн–пт):    {len(weekday_series):,}")
    print(f"   Средн. свечей/раб.день:  {weekday_series.mean():.0f}")

    if len(bad_days) > 0:
        print(f"\n   ⚠️  Реально плохих рабочих дней: {len(bad_days)}")
        for date, count in bad_days.items():
            severity = "🔴 КРИТИЧНО" if count < threshold * 0.3 else "🟡 УМЕРЕННО"
            day_name = pd.Timestamp(date).strftime("%A")
            print(f"      {severity} {date} ({day_name}): {count} свечей")
        DEGRADED_DAYS[symbol] = [str(d) for d in bad_days.index]
    else:
        print(f"   ✅ Реально плохих рабочих дней не найдено")
        DEGRADED_DAYS[symbol] = []

print(f"\n{'='*50}")
print("📋 ИТОГОВЫЙ СЛОВАРЬ ДЛЯ backtest.py:")
print("DEGRADED_DAYS = {")
for symbol, days in DEGRADED_DAYS.items():
    print(f'    "{symbol}": {days},')
print("}")
