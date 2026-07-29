import os
import databento as db
import pandas as pd
from dotenv import load_dotenv
from pathlib import Path

load_dotenv()
API_KEY = os.getenv("DATABENTO_API_KEY")

client = db.Historical(API_KEY)

DATASET = "IFEU.IMPACT"    # ← ICE Europe, не IFUS!
SYMBOLS = ["BRN.c.0"]
SCHEMA  = "ohlcv-1m"
START   = "2018-12-23"     # ← начало истории IFEU.IMPACT
END     = "2026-02-20"

# ШАГ 1: Проверка стоимости — кредиты НЕ списываются
cost = client.metadata.get_cost(
    dataset=DATASET,
    symbols=SYMBOLS,
    stype_in="continuous",
    schema=SCHEMA,
    start=START,
    end=END,
)
print(f"\n💰 Стоимость запроса: ${cost:.4f}")
print("Продолжить загрузку? (yes/no): ", end="")
confirm = input().strip().lower()

if confirm != "yes":
    print("Загрузка отменена.")
    exit()

# ШАГ 2: Загрузка данных
print("⏳ Скачиваем данные...")
data = client.timeseries.get_range(
    dataset=DATASET,
    symbols=SYMBOLS,
    schema=SCHEMA,
    stype_in="continuous",
    start=START,
    end=END,
)

# ШАГ 3: Фильтрация UNDEF_PRICE + сохранение
df = data.to_df()
UNDEF_PRICE = 9223372036854775808   # ← обязательно для ICE датасетов
before = len(df)
df = df[(df["open"] != UNDEF_PRICE) & (df["close"] != UNDEF_PRICE)]
removed = before - len(df)
if removed > 0:
    print(f"⚠️  Удалено {removed} баров с UNDEF_PRICE")

print(f"✅ Получено {len(df):,} строк")
print(df.head())

output_path = Path("data") / "brn_1m_2018_2026.parquet"  # ← BRN, с 2018
output_path.parent.mkdir(exist_ok=True)
df.to_parquet(output_path)
print(f"💾 Сохранено в: {output_path}")
