import asyncio
import os
from datetime import datetime, timezone, timedelta

# ── Подставь свои значения ────────────────────────────────────
os.environ['TELEGRAM_BOT_TOKEN'] = 'ВАШ_ТОКЕН'
os.environ['TELEGRAM_CHAT_ID']   = 'ВАШ_CHAT_ID'
os.environ['S3_ACCESS_KEY']      = 'КЛЮЧ'
os.environ['S3_SECRET_KEY']      = 'СЕКРЕТ'
os.environ['S3_BUCKET']          = 'ng-cloud-monitor'

# Импортируем хендлер из файла бота (назови его orb_bot.py)
from orb_bot import handler

# Yandex Cloud Function передаёт event и context — заглушки
class FakeContext:
    function_name    = 'test'
    function_version = '1'
    memory_limit_in_mb = 128

async def main():
    result = await handler({}, FakeContext())
    print(f"\n{'='*40}")
    print(f"Результат: {result}")

asyncio.run(main())
