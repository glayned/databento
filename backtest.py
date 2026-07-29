# backtest.py

import pandas as pd

# ─────────────────────────────────────────────
# Стартовые даты — обрезаем некачественный период MDP2
# SI и GC до 2017-05-21 имеют 1–33 свечи/день (протокол MDP2)
# ─────────────────────────────────────────────
DATA_START = {
    "NG":    "2010-06-06",  # MDP2 норм. для минутного бота
    "SI":    "2017-05-21",  # до этой даты — мусор (90% дней плохих)
    "GC":    "2017-05-21",  # до этой даты — мусор (99% дней плохих)
    "DX":    "2019-02-08",  # начало IFUS.IMPACT
    "COCOA": "2020-01-01",  # 2019 — нестабильный старт фида
}

# ─────────────────────────────────────────────
# Пути к мастер-файлам
# ─────────────────────────────────────────────
DATA_FILES = {
    "NG":    "data/ng_1m_2010_2026.parquet",
    "SI":    "data/si_1m_2010_2026.parquet",
    "GC":    "data/gc_1m_2010_2026.parquet",
    "DX":    "data/dx_1m_2018_2026.parquet",
    "COCOA": "data/cocoa_london_1m_2018_2026.parquet",
}

# ─────────────────────────────────────────────
# Реально деградированные дни (не праздники, а сбои данных)
# Праздники и короткие сессии исключать НЕ нужно —
# бот должен уметь работать в таких условиях
# ─────────────────────────────────────────────
DEGRADED_DAYS = {
    "NG":    ["2018-10-21"],            # 98 свечей в рабочий день (сбой)
    "SI":    ["2014-06-11",             # системный сбой CME 3 дня подряд
              "2014-06-12",
              "2014-06-13"],
    "GC":    ["2014-06-11",             # тот же системный сбой CME
              "2014-06-12",
              "2014-06-13"],
    "DX":    ["2019-01-16",             # деградированные дни ICE
              "2019-01-18",
              "2019-02-01"],
    "COCOA": [],
}


def load_clean_data(symbol: str) -> pd.DataFrame:
    """
    Загружает данные из Parquet, обрезает некачественный
    ранний период и исключает деградированные дни.
    """
    path = DATA_FILES.get(symbol)
    if path is None:
        raise ValueError(f"Неизвестный символ: {symbol}")

    df = pd.read_parquet(path)

    # Шаг 1: Обрезаем некачественный ранний период
    start = pd.Timestamp(DATA_START[symbol], tz="UTC")
    before = len(df)
    df = df[df.index >= start]
    trimmed = before - len(df)
    if trimmed > 0:
        print(f"   ✂️  Обрезано {trimmed:,} строк до {DATA_START[symbol]}")

    # Шаг 2: Исключаем деградированные дни (сбои данных)
    for bad_date in DEGRADED_DAYS.get(symbol, []):
        mask = df.index.date != pd.Timestamp(bad_date).date()
        df = df[mask]

    print(f"✅ {symbol}: {len(df):,} строк | с {DATA_START[symbol]}")
    return df


# ─────────────────────────────────────────────
# Загрузка всех инструментов
# ─────────────────────────────────────────────
if __name__ == "__main__":
    ng    = load_clean_data("NG")
    si    = load_clean_data("SI")
    gc    = load_clean_data("GC")
    dx    = load_clean_data("DX")
    cocoa = load_clean_data("COCOA")

    print("\n📊 Итоговые диапазоны данных:")
    for name, df in [("NG", ng), ("SI", si), ("GC", gc),
                     ("DX", dx), ("COCOA", cocoa)]:
        print(f"   {name}: {df.index.min().date()} → {df.index.max().date()}"
              f" | {len(df):,} строк")
