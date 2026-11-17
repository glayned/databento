# Исследования природного газа (NG)

Приватный архив данных, исследовательских скриптов и проверок для природного газа
Henry Hub. Материалы разделены на два трека: прежняя проверка ORB и текущие
исследования данных MOEX, опционов и paper/shadow-стратегий.

## С чего начать

1. [Выводы исследований](research/natgas/FINDINGS.md).
2. [Передача контекста и следующие шаги](research/natgas/HANDOFF.md).
3. [Каталог документов и данных](research/natgas/README.md).

## Данные и код

- [`data/databento/`](data/databento/README.md) описывает каталоги и контрольные суммы.
  Релиз `data-2026-11-16`: `./data/databento/fetch_data.sh`.
  Релиз `data-2026-11-16-moex`: `./data/databento/fetch_data.sh data-2026-11-16-moex`.
  Релиз `data-2026-11-16-ngm`: `./data/databento/fetch_data.sh data-2026-11-16-ngm`.
  Релизы `data-2026-11-17-weather` (погода ENS/GFS) и `data-2026-11-17-state` (снимок VPS):
  `gh release download <TAG> -R glayned/databento`, состав — в описании релиза и в `research/natgas/HANDOFF.md`.
- [`research/natgas/`](research/natgas/README.md) — текущие отчёты, предрегистрации,
  скрипты и инструкции; начинайте с `FINDINGS.md`, затем читайте `HANDOFF.md`.
- [`research/`](research/README.md) и `orb_bot.py` — более ранняя линия ORB:
  воспроизведение бэктестов, аудит и старые результаты в `data/backtest/csv/orb_*.csv`.

## Связанные репозитории

- `glayned/natgas_bot` — paper/shadow-бот NG для MOEX/FORTS; котировки получает в
  режиме read-only, реальные ордера не размещает.
- `glayned/algopack` — модуль позиционирования MOEX AlgoPack с FUTOI и Super Candles;
  OI-детекторы скопированы в `natgas_bot`.
- `glayned/alerts` — облачные функции, отправляющие алерты о всплесках объёма.
- `market_desk` — README содержит только название репозитория, область проекта там
  пока не описана.
- `tick_collector` — сборщик тиков сделок и стакана MOEX FORTS через AlgoPack.

## Приватность

Лицензия Databento запрещает перераспространение данных. Репозиторий должен
оставаться приватным; данные и материалы из него нельзя публиковать или передавать
третьим лицам.