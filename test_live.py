# test_live.py — просто запускает handler() каждые 60 секунд
import asyncio, os
from datetime import datetime, timedelta, timezone

os.environ['TELEGRAM_BOT_TOKEN'] = 'ВАШ_ТОКЕН'
os.environ['TELEGRAM_CHAT_ID']   = 'ВАШ_CHAT_ID'
os.environ['S3_ACCESS_KEY']      = 'КЛЮЧ'
os.environ['S3_SECRET_KEY']      = 'СЕКРЕТ'

from orb_bot import handler

class FakeContext: pass

async def main():
    MSK = timezone(timedelta(hours=3))
    print("▶️ Live тест запущен (Ctrl+C для остановки)")
    while True:
        print(f"\n⏱ {datetime.now(tz=MSK).strftime('%H:%M:%S')}")
        await handler({}, FakeContext())
        print("💤 Жду 60 секунд...")
        await asyncio.sleep(60)

asyncio.run(main())
