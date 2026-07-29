# test_telegram.py — разовая проверка связи
import asyncio, os, aiohttp

os.environ['TELEGRAM_BOT_TOKEN'] = 'ВАШ_ТОКЕН'
os.environ['TELEGRAM_CHAT_ID']   = 'ВАШ_CHAT_ID'

async def ping():
    url     = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage"
    payload = {
        'chat_id':    os.environ['TELEGRAM_CHAT_ID'],
        'text':       '✅ ORB Bot подключён и готов к работе!\n\nЖду 16:00 MSK...',
        'parse_mode': 'HTML'
    }
    async with aiohttp.ClientSession() as s:
        async with s.post(url, json=payload) as r:
            print(f"Статус: {r.status}")
            print(f"Ответ:  {await r.json()}")

asyncio.run(ping())
