import os
import databento as db
import pandas as pd
from dotenv import load_dotenv
from pathlib import Path

load_dotenv()
API_KEY = os.getenv("DATABENTO_API_KEY")

client = db.Historical(API_KEY)

DATASET = "GLBX.MDP3"
SYMBOLS = ["NG.c.0"]
SCHEMA  = "ohlcv-1m"
START   = "2010-06-06"
END     = "2018-01-01"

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

# ШАГ 3: Конвертация и сохранение
df = data.to_df()
print(f"✅ Получено {len(df):,} строк")
print(df.head())

output_path = Path("data") / "ng_1m_2010_2018.parquet"  # ← исправлено с 2018_2025
output_path.parent.mkdir(exist_ok=True)
df.to_parquet(output_path)
print(f"💾 Сохранено в: {output_path}")
