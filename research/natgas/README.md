# Исследования NG (NYMEX Henry Hub)

Сначала прочитайте [сводку выводов исследования](FINDINGS.md), затем
[передачу контекста и следующие шаги](HANDOFF.md).

## Установка зависимостей

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r research/natgas/requirements.txt
```

Для `eccodes` также нужна системная библиотека `libeccodes`.
Скрипты в `model/` добавляют `paper_bot` в `sys.path` по абсолютному пути;
разместите `natgas_bot` по ожидаемому скриптами пути (`$HOME/repos/natgas_bot`)
или измените путь в `sys.path.insert`.

## Документы

- [PREREG_11.md](PREREG_11.md) — ночной лонг на среду и дополнительная проверка Q2.
- [PREREG_12.md](PREREG_12.md) — пересмотры погодных прогнозов ECMWF ENS/GFS.
- [PREREG_13.md](PREREG_13.md) — сюрприз EIA относительно консенсуса.
- [PREREG_FLOW.md](PREREG_FLOW.md) — предрегистрация гипотез по потоку агрессоров NYMEX.
- [PREREG_MODEL.md](PREREG_MODEL.md) — предрегистрация объединённой модели NG.
- [REPORT_COMPETITOR.md](REPORT_COMPETITOR.md) — разбор торговых ботов конкурента и проверка идей.
- [REPORT_EDGE_AUDIT.md](REPORT_EDGE_AUDIT.md) — аудит данных и кандидатов на торговое преимущество.
- [REPORT_OPTIONS.md](REPORT_OPTIONS.md) — проверка базы опционов и сигнала GEX.
- [REPORT_STAGE2.md](REPORT_STAGE2.md) — вневыборочная проверка, спреды и FUTOI.
- [DESIGN_FRAMEWORK.md](DESIGN_FRAMEWORK.md) — каркас алгоритма NG, версия 2.
- [DESIGN_FRAMEWORK_v1.md](DESIGN_FRAMEWORK_v1.md) — первая версия каркаса алгоритма.
- [DESIGN_PAPER_BOT.md](DESIGN_PAPER_BOT.md) — проект paper-бота для шорта NG в среду и четверг.
- [BLUEPRINT_PLAN.md](BLUEPRINT_PLAN.md) — план окружения для репозитория `glayned/natgas_bot`.

## Каталоги

- `cal/` — календарные доходности NG.v.0 по дням недели и временным окнам.
- `combo/` — совместные признаки облаков и событий открытого интереса.
- `competitor/` — проверки идей и сделок из материалов торгового конкурента.
- `eia/` — анализ отчётов EIA и консенсусных прогнозов.
- `ema/` — исследования облаков и EMA 86 на минутных и пятиминутных данных.
- `exh/` — реплей детектора «истощения» и проверки реакции потока.
- `filt/` — осцилляторные и фильтрующие условия для торговых сигналов.
- `flow/` — агрегация и тесты потока агрессоров NYMEX.
- `fw_check/` — проверки событий открытого интереса и облаков против эталонного реплея.
- `model/` — этапы движка, таблицы решений и walk-forward проверки модели.
- `night/` — проверка ночной стратегии со вторника на среду.
- `oi/` — события открытого интереса MOEX и их проверка на рядах NYMEX.
- `weather/` — техническая валидация ENS/GFS и признаки для предрегистрации 12.

## Пути к данным

Скрипты сохраняют исходные абсолютные пути. После загрузки каталог релиза сопоставляется так:

- `$HOME/data/databento2/` ← `data/databento/raw/databento/`
- `$HOME/data/gdrive/Databento/` ← `data/databento/raw/gdrive_databento/`

Для окружения с репозиторием в `$HOME/repos/databento` и пустыми целевыми путями:

```bash
./data/databento/fetch_data.sh
mkdir -p "$HOME/data" "$HOME/data/gdrive"
ln -s "$HOME/repos/databento/data/databento/raw/databento" "$HOME/data/databento2"
ln -s "$HOME/repos/databento/data/databento/raw/gdrive_databento" "$HOME/data/gdrive/Databento"
```

`base.py` также ожидает `ng_1m_2018_2026_full.parquet` и
`ng_statistics_2018_2026.parquet` в соответствующих каталогах под
`$HOME/attachments/`. Это те же Google Drive файлы
из `raw/gdrive_databento/`; при необходимости создайте ссылки:

```bash
mkdir -p "$HOME/attachments/9fde976b-c5f2-4be0-b058-68dacd48bfa9"
mkdir -p "$HOME/attachments/c96e4c06-b17d-43d5-8a15-123146290269"
ln -s "$HOME/repos/databento/data/databento/raw/gdrive_databento/ng_1m_2018_2026_full.parquet" "$HOME/attachments/9fde976b-c5f2-4be0-b058-68dacd48bfa9/ng_1m_2018_2026_full.parquet"
ln -s "$HOME/repos/databento/data/databento/raw/gdrive_databento/ng_statistics_2018_2026.parquet" "$HOME/attachments/c96e4c06-b17d-43d5-8a15-123146290269/ng_statistics_2018_2026.parquet"
```

Архивы погодных прогнозов ENS/GFS будут опубликованы отдельно; погодных данных в этом релизе нет.

## Дополнение к релизу MOEX

Скачайте дополнительные материалы командой
`./data/databento/fetch_data.sh data-2026-11-16-moex`. Кэш исследований хранится в
релизном архиве с сохранением относительных путей; распаковка в корень исследований:

```bash
tar -xf "$HOME/repos/databento/data/databento/raw/research_cache/research_cache.tar" -C "$HOME/research"
```

В Git добавлены `eia_wb/*.html`, `eia_schedule.html`, три таблицы Excel в
`weather/` (`NG_STOR_WKLY.xls`, `NG_VCS.xls`, `NG_VRS.xls`), изображения
`stage2_validation.png` и `winter_eia_short.png`, 12 журналов исследований
(без `live_fw/` и `live_check/`) и `JOURNAL.md`. Журнал подготовлен из `NOTES.md`:
строки с деталями доступа и инфраструктуры удалены. Манифест релиза хранится в Git
как `data/databento/SHA256SUMS_moex.txt`; сами кэши и остальные данные доступны
только как assets релиза.
