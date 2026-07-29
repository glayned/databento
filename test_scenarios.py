import asyncio
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, AsyncMock, MagicMock

os.environ['TELEGRAM_BOT_TOKEN'] = 'ВАШ_ТОКЕН'
os.environ['TELEGRAM_CHAT_ID']   = 'ВАШ_CHAT_ID'

MSK = timezone(timedelta(hours=3))

# ✅ ФИКС 1: импорт на верхнем уровне — один раз, для всех тестов
from orb_bot import handler

# ── Фабрика тестовых свечей ───────────────────────────────────
def make_candle(hour, minute, close, vol=200,
                open_=None, high_offset=0.002, low_offset=0.002):
    ts = int(datetime(2026, 2, 27, hour - 3, minute,
                      tzinfo=timezone.utc).timestamp())
    o  = open_ or close
    return {
        'ts':    ts,
        'open':  round(o, 3),
        'high':  round(close + high_offset, 3),
        'low':   round(close - low_offset, 3),
        'close': round(close, 3),
        'vol':   vol
    }

def make_or_candles(or_high_price=3.500, or_low_price=3.470):
    candles = []
    for m in range(30):
        price = or_high_price if m < 15 else or_low_price
        candles.append(make_candle(16, m, price, vol=300))
    return candles

def empty_state():
    return {
        'date': '2026-02-27',
        'or_high': None, 'or_low': None, 'or_size': None,
        'or_built': False, 'or_alert_sent': False,
        'signal_sent': False, 'entry_price': None,
        'exit_alert_sent': False, 'close_sent': False
    }

# ── Хелпер: патчим окружение и вызываем handler ───────────────
async def run_handler(fake_now, candles, state_override=None):
    """Единый хелпер для всех тестов — DRY принцип."""
    state      = {**empty_state(), **(state_override or {})}
    messages   = []

    async def fake_send(text, silent=False):
        label = "🔇" if silent else "🔔"
        print(f"    {label} {text[:70].strip().replace(chr(10), ' | ')}")
        messages.append({'text': text, 'silent': silent})
        return True

    with patch('orb_bot.datetime') as mock_dt, \
         patch('orb_bot.fetch_ng_candles',
               new_callable=AsyncMock) as mock_fetch, \
         patch('orb_bot.send', new=fake_send), \
         patch('orb_bot.load_state', return_value=state), \
         patch('orb_bot.save_state'):

        mock_dt.now.return_value  = fake_now
        mock_dt.fromtimestamp     = datetime.fromtimestamp
        mock_fetch.return_value   = candles
        await handler({}, MagicMock())

    return messages

# ── Сценарий 1: SELL пробой ───────────────────────────────────
async def test_sell_breakout():
    print("\n" + "="*50)
    print("🧪 СЦЕНАРИЙ 1: SELL пробой — должен прийти алерт")
    print("="*50)

    # ✅ ФИКС 2: правильное имя параметра or_high_price
    candles = make_or_candles(or_high_price=3.500, or_low_price=3.470)
    candles += [make_candle(16, 30 + i, 3.490, vol=200) for i in range(5)]
    candles.append(make_candle(16, 35, 3.465, vol=500))  # пробой вниз

    msgs = await run_handler(
        fake_now=datetime(2026, 2, 27, 16, 36, tzinfo=MSK),
        candles=candles
    )

    passed = any("SELL" in m['text'] for m in msgs)
    print(f"\n  SELL алерт отправлен: {'✅' if passed else '❌'}")
    print(f"  Всего сообщений: {len(msgs)}")
    return passed

# ── Сценарий 2: BUY пробой — тихое уведомление ───────────────
async def test_buy_breakout():
    print("\n" + "="*50)
    print("🧪 СЦЕНАРИЙ 2: BUY пробой — тихое 'не торгуем'")
    print("="*50)

    candles = make_or_candles(or_high_price=3.500, or_low_price=3.470)
    candles += [make_candle(16, 30 + i, 3.490, vol=200) for i in range(5)]
    candles.append(make_candle(16, 35, 3.510, vol=500))  # пробой вверх

    msgs = await run_handler(
        fake_now=datetime(2026, 2, 27, 16, 36, tzinfo=MSK),
        candles=candles
    )

    silent_ok = any(m['silent'] and "вверх" in m['text'] for m in msgs)
    no_sell   = not any("SELL" in m['text'] for m in msgs)
    print(f"\n  Тихий 'не торгуем': {'✅' if silent_ok else '❌'}")
    print(f"  SELL не отправлен:  {'✅' if no_sell else '❌'}")
    return silent_ok and no_sell

# ── Сценарий 3: OR вне диапазона ─────────────────────────────
async def test_or_too_large():
    print("\n" + "="*50)
    print("🧪 СЦЕНАРИЙ 3: OR=$0.080 — вне диапазона, нет сигнала")
    print("="*50)

    # OR = 3.500 - 3.420 = $0.080 > OR_MAX=$0.040
    candles = make_or_candles(or_high_price=3.500, or_low_price=3.420)
    candles += [make_candle(16, 30 + i, 3.415, vol=200) for i in range(6)]

    msgs = await run_handler(
        fake_now=datetime(2026, 2, 27, 16, 36, tzinfo=MSK),
        candles=candles
    )

    no_signal = not any("SELL" in m['text'] for m in msgs)
    print(f"\n  Сигнала нет: {'✅' if no_signal else '❌'}")
    return no_signal

# ── Сценарий 4: Напоминание о выходе в 21:55 ─────────────────
async def test_exit_reminder():
    print("\n" + "="*50)
    print("🧪 СЦЕНАРИЙ 4: Напоминание о выходе в 21:55")
    print("="*50)

    msgs = await run_handler(
        fake_now=datetime(2026, 2, 27, 21, 55, tzinfo=MSK),
        candles=[make_candle(21, 55, 3.460, vol=200)],
        state_override={
            'or_high': 3.500, 'or_low': 3.470, 'or_size': 0.030,
            'or_built': True, 'or_alert_sent': True,
            'signal_sent': True, 'entry_price': 3.465,
        }
    )

    passed = any("Выход через 5" in m['text'] for m in msgs)
    print(f"\n  Напоминание отправлено: {'✅' if passed else '❌'}")
    return passed

# ── Сценарий 5: OR слишком маленький ─────────────────────────
async def test_or_too_small():
    print("\n" + "="*50)
    print("🧪 СЦЕНАРИЙ 5: OR=$0.005 — слишком мал, нет сигнала")
    print("="*50)

    candles = make_or_candles(or_high_price=3.500, or_low_price=3.497)
    candles += [make_candle(16, 30 + i, 3.494, vol=200) for i in range(6)]

    msgs = await run_handler(
        fake_now=datetime(2026, 2, 27, 16, 36, tzinfo=MSK),
        candles=candles
    )

    no_signal = not any("SELL" in m['text'] for m in msgs)
    print(f"\n  Сигнала нет: {'✅' if no_signal else '❌'}")
    return no_signal

# ── Запуск ────────────────────────────────────────────────────
async def run_all():
    results = {
        'SELL пробой':         await test_sell_breakout(),
        'BUY пропуск':         await test_buy_breakout(),
        'OR слишком большой':  await test_or_too_large(),
        'OR слишком маленький':await test_or_too_small(),
        'Напоминание выход':   await test_exit_reminder(),
    }

    print("\n" + "="*50)
    print("📋 ИТОГ ТЕСТОВ:")
    print("="*50)
    all_ok = True
    for name, passed in results.items():
        print(f"  {'✅ PASS' if passed else '❌ FAIL'} — {name}")
        if not passed: all_ok = False
    print()
    print("🏁 Все тесты пройдены!" if all_ok
          else "⚠️ Есть провалы — проверь логику")

asyncio.run(run_all())
