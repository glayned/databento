# NG (Henry Hub, NYMEX) — все данные Databento, использованные в бэктестах

## Получение файлов

Релиз: [`data-2026-11-16`](https://github.com/glayned/databento/releases/tag/data-2026-11-16).
Из корня репозитория выполните:

```bash
./data/databento/fetch_data.sh
```

Скрипт скачает файлы релиза и проверит их по `SHA256SUMS.txt`. Данные появятся в
`data/databento/raw/databento/` и `data/databento/raw/gdrive_databento/`.

## Лицензия и доступ

Данные Databento распространяются на условиях лицензии Databento. Репозиторий
должен оставаться приватным; не публикуйте его содержимое или данные публично.

Датасет Databento: GLBX.MDP3. Время везде UTC (`ts_event`), цены в $/MMBtu.
- `NG.v.0` — continuous по объёму (фронт = самый торгуемый контракт). Основной ряд бэктестов.
- `NG.c.0..c.3` — continuous по календарю (ближайший, второй, ...).
- `instrument_id` — конкретный контракт; смена значения = ролл. В бэктестах вход и выход только на одном `instrument_id`.

## databento/ — выгружено скриптами `research/natgas/db_fetch.py`, `db_trades*.py`

| Файл | Схема | Символ | Период (UTC) | Строк |
|---|---|---|---|---|
| `v0_all_prep.parquet` | ohlcv-1m, **склеенный ряд** | NG.v.0 | 2010-06-07 … 2026-11-13 | 4 749 166 |
| `ng_1m_v0_2010_2017_fixed.parquet` | ohlcv-1m | NG.v.0 | 2010-06-07 … 2017-12-29 | 1 945 349 |
| `ng_1m_v0_2018_2026.parquet` / `.dbn.zst` | ohlcv-1m | NG.v.0 | 2018-01-01 … 2026-11-13 | 2 803 817 |
| `ng_1m_c0_2010_2017_fixed.parquet` | ohlcv-1m | NG.c.0 | 2010-06-07 … 2017-12-29 | 1 884 631 |
| `ng_1m_c0_v0_2010_2017.parquet` / `.dbn.zst` | ohlcv-1m, сырой общий запрос | NG.c.0 + NG.v.0 | 2010-06-07 … 2017-12-29 | 2 023 353 |
| `ng_1m_c0_2026_tail.parquet` / `.dbn.zst` | ohlcv-1m | NG.c.0 | 2026-08-07 … 2026-11-13 | 84 603 |
| `ng_1d_c0_c3_2010_2026.parquet` / `.dbn.zst` | ohlcv-1d | NG.c.0…c.3 | 2010-06-07 … 2026-11-13 | 20 402 |
| `ng_bbo1m_v0_2023_2026.parquet` / `.dbn.zst` | bbo-1m (лучшие bid/ask) | NG.v.0 | 2023-01-02 … 2026-11-13 | 1 347 737 |
| `ng_stat_c0_2010_2017.parquet` / `.dbn.zst` | statistics (сеттл, OI, …) | NG.c.0 | 2010-06-07 … 2017-12-31 | 358 487 |
| `ng_stat_c0_2026_tail.parquet` / `.dbn.zst` | statistics | NG.c.0 | 2026-08-07 … 2026-11-13 | 16 712 |
| `ng_trades_v0_2023_2024.dbn.zst` | trades (каждая сделка, side агрессора) | NG.v.0 | 2023-01-01 … 2024-12-31 | — ($26.55) |
| `ng_trades_v0_2025_2026.dbn.zst` | trades | NG.v.0 | 2025-01-01 … 2026-11-13 | ~23.5 млн ($29.45) |

Пояснения:
- **`v0_all_prep.parquet` — главный файл:** `ng_1m_v0_2010_2017_fixed` + `ng_1m_v0_2018_2026`, склеенные в один ряд 2010–2026. Индекс `ts_event` (UTC); добавлены `td` — торговая дата CME (сессия начинается в 18:00 ET) и `hm` — минута дня по Нью-Йорку (`час*60+мин`).
- **`*_fixed`:** при запросе `NG.c.0` и `NG.v.0` одним вызовом колонка `symbol` в Databento неверна в дни, когда оба символа указывают на один контракт. `_fixed` — ряды, разделённые заново по `mappings`; сырой файл `ng_1m_c0_v0_2010_2017` оставлен для справки, для расчётов его не использовать.
- **trades:** `side` B = агрессор-покупатель, A = агрессор-продавец, N = не определён (~8% объёма). Читать: `databento.DBNStore.from_file(path).to_df()`.
- Дни с пометкой Databento «degraded» (напр. 2024-09-18, 2025-09-17, 2026-11-01, 2026-11-08) не удалены.

## gdrive_databento/ — ваша папка Google Drive (Databento)
| Файл | Схема | Символ | Период (UTC) | Строк |
|---|---|---|---|---|
| `ng_1m_2018_2026_full.parquet` | ohlcv-1m | NG.c.0 | 2018-01-01 … 2026-08-07 | 2 547 353 |
| `ng_1s_2022_2026.parquet` | ohlcv-1s | NG.c.0 | 2022-01-02 … 2026-08-05 | 12 830 550 |
| `ng_statistics_2018_2026.parquet` | statistics | NG.c.0 | 2018-01-01 … 2026-08-07 | 622 662 |

## Исходные скрипты и логи

`db_fetch.py`, `db_trades.py`, `db_trades2.py` — скрипты выгрузки из Databento
(ключ читается из переменной окружения `DATABENTO_API_KEY`); `base.py` — пример
загрузки и разметки торговых дат. Исходные скрипты находятся в `research/natgas/`.
`fetch.log`, `trades_fetch.log`, `trades2_fetch.log` — журналы выгрузки, приложенные
к релизу вместе с данными.

Контрольные суммы всех файлов релиза — `SHA256SUMS.txt` (проверка из каталога
`raw`: `cd data/databento/raw && sha256sum -c SHA256SUMS.txt`).

## Релиз data-2026-11-16-moex

Дополнительные данные MOEX AlgoPack, опционы, архивы и пользовательские
материалы. Загрузка из корня репозитория:

```bash
./data/databento/fetch_data.sh data-2026-11-16-moex
```

Файлы появятся под `data/databento/raw/`; `SHA256SUMS.txt` проверяется скриптом.
В таблице для CSV указаны строки без заголовка и диапазон по `tradedate`.

| Файл релиза | Источник | Период / строки | Использование |
|---|---|---:|---|
| `futoi_NG.csv` | `/home/ubuntu/data/algopack/` | 2020-02-03—2026-11-13; 595 659 | FUTOI: кандидаты на события открытого интереса. |
| `futoi_test.csv` | `/home/ubuntu/data/algopack/` | 2026-11-12—2026-11-13; 806 | Тестовый срез для проверки загрузки FUTOI. |
| `obstats_NG.csv` | `/home/ubuntu/data/algopack/` | 2023-01-03—2026-11-13; 173 497 | Данные стакана MOEX для проверки спреда. |
| `tradestats_NG.csv` | `/home/ubuntu/data/algopack/` | 2020-02-05—2026-11-13; 280 457 | Проверки бота и shadow-режима. |
| `front_NG.csv` | `/home/ubuntu/data/algopack/` | 2023-01-03—2026-11-13; 984 | Ряд фронт-контракта для сопоставления роллов. |
| `front_NG_full.csv` | `/home/ubuntu/data/algopack/` | 2020-02-03—2026-11-13; 1 718 | Полный ряд фронт-контракта. |
| `futoi.log` | `/home/ubuntu/data/algopack/` | — | Журнал выгрузки FUTOI. |
| `obstats.log` | `/home/ubuntu/data/algopack/` | — | Журнал выгрузки стакана. |
| `tradestats.log` | `/home/ubuntu/data/algopack/` | — | Журнал выгрузки статистики сделок. |
| `front.log` | `/home/ubuntu/data/algopack/` | — | Журнал выгрузки ряда фронт-контракта. |
| `front_full.log` | `/home/ubuntu/data/algopack/` | — | Журнал полной выгрузки фронт-контракта. |
| `options_history.db` | `/home/ubuntu/data/barchart/` | База истории опционов | `REPORT_OPTIONS.md` и анализ dGEX. |
| `live_fw_backfill.tar.gz` | `/home/ubuntu/research/live_fw/`, без `*.lock` | 359 файлов | Сверка и reconciliation shadow-модуля. |
| `research_cache.tar` | `/home/ubuntu/research/`, пути сохранены | 49 файлов `.pkl` / `.parquet` / `.npz` | Промежуточные таблицы, пересчитываемые скриптами; включает `weather/revisions.pkl`. |
| `user_MOEX_ISS.zip` | Оригинал `MOEX_ISS.zip` из вложений пользователя | — | Пользовательские материалы по MOEX ISS. |
| `user_MOEX_algopack.zip` | Оригинал `MOEX_алгопак.zip` из вложений пользователя | — | Пользовательские материалы AlgoPack. |
| `user_NG_Board.zip` | Оригинал `NG_Board.zip` из вложений пользователя | — | Пользовательские материалы по NG Board. |
| `user_algobots.zip` | Оригинал `Алгоботы.zip` из вложений пользователя | — | Пользовательские материалы по алгоботам. |
| `user_TS_noapi.zip` | Архив `TS.zip` из вложений пользователя | — | Торговые стратегии; файл с API-данными для бота исключён. |
| `user_texts.zip` | Пять текстовых вложений пользователя | — | Исходные заметки и инструкции пользователя. |
| `SHA256SUMS.txt` | Манифест релиза | 20 файлов | Контрольные суммы; пути имеют вид `префикс/имя`. |

`moex_ca_bundle.pem` в релиз не включён. Репозиторий и пользовательские материалы
должны оставаться приватными.
