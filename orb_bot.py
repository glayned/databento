import json
import os
from datetime import datetime, timezone, timedelta
import aiohttp
import asyncio
import boto3
from botocore.exceptions import ClientError

# ── Конфигурация ──────────────────────────────────────────────
MSK = timezone(timedelta(hours=3))

TELEGRAM_BOT_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN')
TELEGRAM_CHAT_ID   = os.environ.get('TELEGRAM_CHAT_ID')
S3_ACCESS_KEY      = os.environ.get('S3_ACCESS_KEY')
S3_SECRET_KEY      = os.environ.get('S3_SECRET_KEY')
S3_BUCKET          = os.environ.get('S3_BUCKET', 'ng-cloud-monitor')
STATE_KEY          = 'orb_state.json'

# ORB параметры (доказаны бэктестом 2018–2025)
OR_START    = (16, 0)
OR_END      = (16, 30)
OR_MIN      = 0.010
OR_MAX      = 0.040
SESSION_END = 22
MIN_VOL     = 50

WD_RU = {
    'Monday': 'Понедельник', 'Tuesday': 'Вторник',
    'Wednesday': 'Среда',    'Thursday': 'Четверг',
    'Friday': 'Пятница',     'Saturday': 'Суббота',
    'Sunday': 'Воскресенье'
}

# ── S3 клиент ─────────────────────────────────────────────────
s3_client = None
if S3_ACCESS_KEY and S3_SECRET_KEY:
    s3_client = boto3.client(
        's3',
        endpoint_url='https://storage.yandexcloud.net',
        aws_access_key_id=S3_ACCESS_KEY,
        aws_secret_access_key=S3_SECRET_KEY,
        region_name='ru-central1'
    )

# ── Состояние дня ─────────────────────────────────────────────
def empty_state(date: str) -> dict:
    return {
        'date': date,
        'or_high': None, 'or_low': None, 'or_size': None,
        'or_built': False,
        'or_alert_sent': False,
        'signal_sent': False,
        'entry_price': None,
        'exit_alert_sent': False,
        'close_sent': False,
    }

def load_state(today: str) -> dict:
    if not s3_client:
        return empty_state(today)
    try:
        resp  = s3_client.get_object(Bucket=S3_BUCKET, Key=STATE_KEY)
        state = json.loads(resp['Body'].read().decode())
        if state.get('date') != today:
            print(f"🆕 Новый день — сброс состояния")
            return empty_state(today)
        return state
    except ClientError as e:
        if e.response['Error']['Code'] == 'NoSuchKey':
            return empty_state(today)
        return empty_state(today)
    except Exception as e:
        print(f"⚠️ S3 load: {e}")
        return empty_state(today)

def save_state(state: dict):
    if not s3_client:
        return
    try:
        s3_client.put_object(
            Bucket=S3_BUCKET, Key=STATE_KEY,
            Body=json.dumps(state).encode(),
            ContentType='application/json'
        )
        print(f"💾 State saved: OR={state['or_built']} "
              f"signal={state['signal_sent']} exit={state['exit_alert_sent']}")
    except Exception as e:
        print(f"⚠️ S3 save: {e}")

# ── Yahoo Finance ─────────────────────────────────────────────
# ФИХ 1: range='2d' + includePrePost='true' + timeout=15
# ФИХ 2: фильтрация только сегодняшних свечей по дате MSK
async def fetch_ng_candles() -> list:
    url     = "https://query1.finance.yahoo.com/v8/finance/chart/NG=F"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
        'Accept': 'application/json',
        'Referer': 'https://finance.yahoo.com/'
    }
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                url,
                params={
                    'interval':       '1m',
                    'range':          '2d',       # ← было '1d'
                    'includePrePost': 'true'       # ← ДОБАВЛЕНО: pre-market свечи
                },
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15)  # ← было 10
            ) as resp:
                if resp.status != 200:
                    print(f"❌ Yahoo HTTP {resp.status}")
                    return []
                data   = await resp.json()
                result = data['chart']['result'][0]
                q      = result['indicators']['quote'][0]
                candles = []
                for i, ts in enumerate(result['timestamp']):
                    if not q['close'][i]:
                        continue
                    c = q['close'][i]
                    candles.append({
                        'ts':    ts,
                        'open':  round(q['open'][i]  or c, 3),
                        'high':  round(q['high'][i]  or c, 3),
                        'low':   round(q['low'][i]   or c, 3),
                        'close': round(c, 3),
                        'vol':   q['volume'][i] or 0,
                    })

                # ФИХ 2: оставляем только свечи сегодняшнего дня MSK
                today_date = datetime.now(tz=MSK).date()
                candles = [
                    c for c in candles
                    if datetime.fromtimestamp(c['ts'], tz=MSK).date() == today_date
                ]

                if not candles:
                    print("⚠️ Нет свечей за сегодня")
                    return []

                # Убираем незакрытые свечи
                while len(candles) > 1 and candles[-1]['vol'] < MIN_VOL:
                    candles.pop()

                last    = candles[-1]
                last_dt = datetime.fromtimestamp(last['ts'], tz=MSK)
                print(f"📊 Свечей: {len(candles)} | "
                      f"последняя: {last_dt.strftime('%H:%M')} "
                      f"${last['close']:.3f} vol={last['vol']:,}")
                return candles
    except Exception as e:
        print(f"❌ Fetch: {e}")
        return []

# ── ORB логика ────────────────────────────────────────────────
# ФИХ 3: минимум 10 свечей вместо > 0, добавлен print для диагностики
def build_or(candles: list) -> tuple:
    """Строит OR из свечей 16:00–16:29 MSK."""
    or_c = [
        c for c in candles
        if (lambda dt: dt.hour == OR_START[0] and dt.minute < OR_END[1])(
            datetime.fromtimestamp(c['ts'], tz=MSK)
        ) and c['vol'] >= MIN_VOL
    ]
    print(f"📐 OR свечей найдено: {len(or_c)}")  # ← диагностика
    if len(or_c) < 10:                            # ← было: if not or_c
        return None, None
    return (
        round(max(c['high'] for c in or_c), 3),
        round(min(c['low']  for c in or_c), 3)
    )

# ── Telegram ──────────────────────────────────────────────────
async def send(text: str, silent: bool = False) -> bool:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("⚠️ Telegram не настроен")
        return False
    url     = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        'chat_id':              TELEGRAM_CHAT_ID,
        'text':                 text.strip(),
        'parse_mode':           'HTML',
        'disable_notification': silent
    }
    async with aiohttp.ClientSession() as session:
        for attempt in range(3):
            try:
                async with session.post(
                    url, json=payload,
                    timeout=aiohttp.ClientTimeout(total=10)
                ) as resp:
                    if resp.status == 200:
                        return True
                    if resp.status == 429:
                        body = await resp.json()
                        await asyncio.sleep(
                            body.get('parameters', {}).get('retry_after', 5)
                        )
                    else:
                        print(f"❌ Telegram {resp.status}: {await resp.text()}")
                        return False
            except Exception as e:
                print(f"⚠️ Telegram attempt {attempt+1}: {e}")
                if attempt < 2:
                    await asyncio.sleep(2)
    return False

# ── Алерты ────────────────────────────────────────────────────
async def alert_or_ready(state: dict, wd: str, wd_ru: str, date_str: str):
    valid  = OR_MIN <= state['or_size'] <= OR_MAX
    status = (
        f"✅ <b>Ждём пробоя вниз</b>\n"
        f"📊 Win 55.7% | avg +$64/контракт | Calmar 1.40"
        if valid else
        f"⚠️ Размер ${state['or_size']:.3f} вне диапазона — "
        f"<b>сигналов сегодня нет</b>"
    )
    report = (
        "\n📰 <b>EIA Report сегодня в 17:30 MSK</b>" if wd == 'Thursday' else
        "\n🔵 <b>API Report сегодня в 22:30 MSK</b>"  if wd == 'Wednesday' else ""
    )
    await send(
        f"📐 <b>Opening Range | {date_str} | {wd_ru}</b>\n"
        f"──────────────────────\n"
        f"🔴 High: <b>${state['or_high']:.3f}</b>\n"
        f"🔵 Low:  <b>${state['or_low']:.3f}</b>\n"
        f"📏 Размер: <b>${state['or_size']:.3f}</b> "
        f"{'✅' if valid else '❌'}\n"
        f"──────────────────────\n"
        f"{status}{report}"
    )

async def alert_sell_signal(state: dict, price: float,
                             wd: str, wd_ru: str, time_str: str):
    report = (
        "\n📰 <b>EIA Report в 17:30 — усиливает движение!</b>" if wd == 'Thursday' else
        "\n🔵 <b>API Report в 22:30 MSK</b>"                   if wd == 'Wednesday' else ""
    )
    await send(
        f"🔴 <b>ORB СИГНАЛ — SELL</b>\n"
        f"══════════════════════\n"
        f"⏱ {time_str} MSK | {wd_ru}\n"
        f"──────────────────────\n"
        f"🎯 Пробой OR Low: <b>${state['or_low']:.3f}</b>\n"
        f"📌 Вход (~след. свеча): <b>${price:.3f}</b>\n"
        f"──────────────────────\n"
        f"📏 OR размер: ${state['or_size']:.3f} ✅\n"
        f"⏱ Выход: <b>22:00 MSK</b> (без TP/SL)\n"
        f"──────────────────────\n"
        f"📊 Бэктест 2018–2025:\n"
        f"   Win Rate: 55.7% | Calmar: 1.40"
        f"{report}"
    )

async def alert_exit_reminder(entry_price: float, current_price: float):
    pnl  = (entry_price - current_price) * 10000
    sign = "🟢" if pnl > 0 else "🔴"
    await send(
        f"⏰ <b>Выход через 5 минут — 22:00 MSK</b>\n"
        f"──────────────────────\n"
        f"📌 Вход:    ${entry_price:.3f}\n"
        f"💰 Сейчас: ${current_price:.3f}\n"
        f"{sign} PnL: <b>${pnl:+.0f}/контракт</b>"
    )

async def alert_session_close(entry_price: float, close_price: float, date_str: str):
    pnl    = (entry_price - close_price) * 10000
    sign   = "🟢" if pnl > 0 else "🔴"
    result = "✅ Прибыль" if pnl > 0 else "❌ Убыток"
    await send(
        f"🏁 <b>Итог сессии | {date_str}</b>\n"
        f"──────────────────────\n"
        f"📌 Вход:  ${entry_price:.3f}\n"
        f"📤 Выход: ${close_price:.3f}\n"
        f"{sign} <b>PnL: ${pnl:+.0f}/контракт</b>\n"
        f"──────────────────────\n"
        f"{result}"
    )

# ══════════════════════════════════════════════════════════════
# HANDLER — Yandex Cloud Function entry point
# ══════════════════════════════════════════════════════════════
async def handler(event, context):
    now      = datetime.now(tz=MSK)
    today    = now.strftime('%Y-%m-%d')
    date_str = now.strftime('%d.%m.%Y')
    h, m     = now.hour, now.minute
    weekday  = now.strftime('%A')
    wd_ru    = WD_RU.get(weekday, weekday)

    print(f"{'='*55}")
    print(f"⏱ {now.strftime('%Y-%m-%d %H:%M')} MSK | {wd_ru}")
    print(f"{'='*55}")

    if h < OR_START[0] or h >= SESSION_END:
        print("💤 Вне сессии")
        return {'statusCode': 200, 'body': '{"status":"outside_session"}'}

    state   = load_state(today)
    candles = await fetch_ng_candles()

    if not candles:
        return {'statusCode': 500, 'body': '{"error":"no_candles"}'}

    last     = candles[-1]
    price    = last['close']
    last_dt  = datetime.fromtimestamp(last['ts'], tz=MSK)
    time_str = last_dt.strftime('%H:%M')

    # ── 1. Строим OR (один раз, после 16:30) ─────────────────
    if not state['or_built'] and (h > OR_END[0] or (h == OR_END[0] and m >= OR_END[1])):
        or_high, or_low = build_or(candles)
        if or_high and or_low:
            state['or_high']  = or_high
            state['or_low']   = or_low
            state['or_size']  = round(or_high - or_low, 4)
            state['or_built'] = True
            print(f"📐 OR: H=${or_high:.3f} L=${or_low:.3f} Δ=${state['or_size']:.3f}")

    # ── 2. Алерт о готовности OR (один раз) ──────────────────
    if state['or_built'] and not state['or_alert_sent']:
        await alert_or_ready(state, weekday, wd_ru, date_str)
        state['or_alert_sent'] = True

    # ── 3. Мониторинг пробоя ──────────────────────────────────
    if state['or_built'] and not state['signal_sent']:
        or_valid = OR_MIN <= state['or_size'] <= OR_MAX

        if or_valid and price < state['or_low']:
            state['signal_sent'] = True
            state['entry_price'] = price
            await alert_sell_signal(state, price, weekday, wd_ru, time_str)

        elif price > state['or_high']:
            state['signal_sent'] = True
            await send(
                f"⚪️ <b>Пробой вверх — не торгуем</b>\n"
                f"💰 ${price:.3f} > OR High ${state['or_high']:.3f}\n"
                f"❌ BUY убыточны (Win 47.7%) | {wd_ru}",
                silent=True
            )

    # ── 4. Напоминание о выходе в 21:55 ──────────────────────
    if (state['signal_sent'] and state['entry_price'] and
            not state['exit_alert_sent'] and
            h == SESSION_END - 1 and m >= 55):
        await alert_exit_reminder(state['entry_price'], price)
        state['exit_alert_sent'] = True

    # ── 5. Итог сессии в 21:59 ────────────────────────────────
    if (state['signal_sent'] and state['entry_price'] and
            not state['close_sent'] and
            h == SESSION_END - 1 and m >= 59):
        await alert_session_close(state['entry_price'], price, date_str)
        state['close_sent'] = True

    save_state(state)
    return {'statusCode': 200, 'body': '{"status":"ok"}'}
