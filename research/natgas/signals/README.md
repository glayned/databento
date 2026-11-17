# Сигналы группы NG: EMA, Cloud, Market Desk, NG Board, COMBO

Исследование 2026-11-17/18. Вопрос: можно ли усилить торговые правила
сигналами, которые уже публикуются в Telegram-группе (`alerts`, AlgoPack,
Market Desk), не переобучаясь на дальней истории. Все проверки
предрегистрированы в `PREREG_*.md` до расчёта. Тик NG = 0.001 $.
Расходы — модельные 3 тика за круг, стресс 6. Пропуск входа = 0.

## Итог

| Проверка | Результат | Решение |
|---|---|---|
| EMA20/EMA60 для шорта ср/чт (`../cal/REPORT_EMA.md`) | Фиксированный фильтр ухудшил базу; квартальная модель +0,10 тика на возможность, CI [−5,11; +6,44] | Оставить базовый календарный шорт |
| Cloud у ложного пробоя вчерашнего хая (аналог Market Desk) | NYMEX +3,74 тика на возможность, CI [−0,58; +7,82]; MOEX −95 → −120 | Не фильтр входа |
| Cloud как предупреждение о размахе | MOEX +3,4 тика диапазона за 15 мин, CI [+1,6; +5,2]; окт–ноя CI включает 0 | Контекст риска |
| Пять «эмоций» Cloud | Ни одна не дала устойчивого направления; 📊 лучше всего подтвердил размах | Только метки контекста |
| Поток NG Board по времени публикации | Cloud по направлению кружка −497 тиков / 144; размах +2,32 тика, CI [+0,03; +4,71] | Cloud — мониторинг |
| BIG SELL → OI BUILD-UP против одиночного BUILD-UP | +16,39 тика на возможность, CI [+2,26; +30,33]; лишь 6 пар за 5 недель, в окт–ноя ни одной оценённой | Кандидат для shadow |
| BIG BUY → FIZ LONG LIQ против одиночного LONG LIQ | −4,91 тика на возможность, CI [−15,86; +4,66] | Контроль — одиночный LONG LIQ |

Подробности: `REPORT_NG_BOARD.md`, `REPORT_COMBO.md`, `results/`.

## Оговорки

- Цены MOEX — минутные открытия ISS, не bid/ask. Чистые рубли не измерены.
- Архив MOEX покрывает только 01.07–13.11.2026.
- Пороги «эмоций» в описании группы и в коде `alerts` (commit d64335a)
  различаются; тесты используют код.
- Репозиторий `glayned/market_desk` в сессии отвечал 404. Использован аналог
  ложного пробоя, не код работающего бота. Отдельной ленты Market Desk в
  экспорте NG Board нет.
- Медианная задержка Cloud от закрытия M1 до Telegram — 52 с, 214 из 1 708
  позже 10 минут (переключения Finam → Yahoo). AlgoPack — 68,5 с от среза.
- Результаты COMBO по архиву разведочные: итог опубликованных COMBO был
  виден до фиксации протокола.

## Следующий шаг

Shadow только для `BIG SELL → OI BUILD-UP` (окно 120 мин, выход через 4 ч):
записывать фактическое время получения обоих событий и bid/ask полного NG,
считать чистые рубли на каждую возможность против одиночного BUILD-UP.
Решение — после 20+ исполненных пар на 10+ неделях. Тест направления потока
NYMEX и Cloud-риска для COMBO — только после этого.

## Воспроизведение

Скрипты лежат в одной папке и импортируют друг друга. Нужны pandas, numpy,
pyarrow, beautifulsoup4, matplotlib и `glayned/alerts` в `PYTHONPATH`
(модули `core`, `gas`; для импорта нужен `boto3`).

Входные данные в Git не входят:

- NYMEX 1m `v0_all_prep.parquet` — релиз `data-2026-11-16`;
- MOEX ISS 1m `moex_iss_1m_NG_2026-07_2026-11.parquet` — свечи ISS `candles`
  NG* за 07–11.2026, в релизы не добавлены;
- котировки `NGX6@RTSX_2026-11-17.jsonl.gz` — коллектор, релиз `data-2026-11-17-state`;
- экспорт Telegram `ChatExport_2026-11-18.zip` топика «Природный газ» NG Board
  (HTML без медиа) — хранится у пользователя.

```sh
export PYTHONPATH=/path/to/alerts
python replay_levels.py  --nymex v0_all_prep.parquet --moex moex.parquet --out out
python cloud_risk.py     --nymex v0_all_prep.parquet --moex moex.parquet --out out
python cloud_emotions.py --nymex v0_all_prep.parquet --moex moex.parquet --out out
python ng_board.py --export ChatExport_2026-11-18.zip --moex moex.parquet \
  --nymex v0_all_prep.parquet --quotes NGX6@RTSX_2026-11-17.jsonl.gz --out out
python combo_increment.py --export ChatExport_2026-11-18.zip --moex moex.parquet \
  --quotes NGX6@RTSX_2026-11-17.jsonl.gz --out out
```
