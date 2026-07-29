# research/ — воспроизводимый анализ ORB по природному газу (NG)

Честная ре-валидация ORB-стратегии на минутках NG (`data/ng_1m_2010_2026.parquet`, 2010–2026,
Databento `NG.c.0`). Цель: проверить, насколько реален edge, и объяснить, почему он привязан к
окну 13:00 UTC.

## Данные
`data/ng_1m_2010_2026.parquet` (~50 МБ) **не закоммичен** — он превышает лимит GitHub (25 МБ) и
добавлен в `.gitignore`. Положи файл в `data/` перед запуском (или пересобери через
`data/download_data.py` + `data/ng/gluing.py` с ключом Databento).

## Установка
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r research/requirements.txt
```

## Запуск (из корня репозитория)
```bash
PYTHONPATH=research python3 research/orb_repro.py      # точное воспроизведение базлайна
PYTHONPATH=research python3 research/analyze.py        # стат-анализ: комбо, издержки, OOS, нормировка, DST
PYTHONPATH=research python3 research/why_1300utc.py    # почему 13:00 UTC: анкор-тест + интрадей-профиль
PYTHONPATH=research python3 research/why2.py           # сезоны/годы, день-специфичность
PYTHONPATH=research python3 research/event_1030.py     # event-study вокруг отчёта EIA 10:30 ET
PYTHONPATH=research python3 research/plots.py           # графики: эквити, чувствительность к часу OR
PYTHONPATH=research python3 research/plots_why.py       # графики: интрадей-дрейф, асимметрия по дням
PYTHONPATH=research python3 research/check_data.py      # QA по всем parquet в data/
```
`analyze.py` принимает под-команды: `baseline combos cost wf norm dst` (по умолчанию — все).

## Файлы
| Файл | Назначение |
|---|---|
| `harness.py` | переиспользуемый бэктест ORB (параметры: tz/окно/выход/издержки/ATR); загрузчик NG |
| `orb_repro.py` | точное воспроизведение `code_1.py` (Win 56.7%, $53 600) |
| `analyze.py` | комбо + CI/Бонферрони + издержки + OOS-по-годам + %/ATR-нормировка + DST |
| `why_1300utc.py`, `why2.py`, `event_1030.py` | разбор механизма «почему 13:00 UTC» |
| `plots.py`, `plots_why.py` | генерация графиков (`fig_*.png`) |
| `check_data.py` | быстрый QA качества данных |

## Отчёты
- **`FINDINGS.md`** — главный количественный разбор (воспроизведение, статистика, издержки, риски).
- **`WHY_1300UTC.md`** — почему edge на 13:00 UTC (механизм: отчёты EIA 10:30 ET по ср/чт).
- **`REPO_AUDIT.md`** — первичный аудит репозитория, данных и живого бота.

## Краткие выводы
1. Базлайн воспроизводится 1-в-1; данные NG чистые.
2. После реалистичных издержек ($30/круг) живой edge сужается до **Wed/Thu SELL**;
   Mon/Fri комбо статистически не подтверждаются (Бонферрони) и почти умирают после издержек.
3. «13:00 UTC» = утреннее окно, позволяющее встать в short **до отчётов EIA в 10:30 ET** (чт — газ,
   ср — нефть). Это объяснимый календарный edge, но его $-величина зависит от волатильного режима,
   а окно узкое → обязателен forward-тест.
