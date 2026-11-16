"""Выгрузка подтверждённого пакета Databento. Идемпотентно: готовые файлы не перекачиваются (нет повторных списаний).
Перед каждой выгрузкой перепроверяет стоимость; общий лимит BUDGET жёсткий."""
import os, sys, databento as db
OUT = '/home/ubuntu/data/databento2'; BUDGET = 28.0; DS = 'GLBX.MDP3'
JOBS = [  # имя файла, schema, symbols, start, end
 ('ng_1m_c0_v0_2010_2017', 'ohlcv-1m',  ['NG.c.0', 'NG.v.0'], '2010-06-06', '2018-01-01'),
 ('ng_1m_v0_2018_2026',    'ohlcv-1m',  ['NG.v.0'],           '2018-01-01', '2026-11-15'),
 ('ng_bbo1m_v0_2023_2026', 'bbo-1m',    ['NG.v.0'],           '2023-01-01', '2026-11-15'),
 ('ng_1m_c0_2026_tail',    'ohlcv-1m',  ['NG.c.0'],           '2026-08-07', '2026-11-15'),
 ('ng_1d_c0_c3_2010_2026', 'ohlcv-1d',  ['NG.c.0', 'NG.c.1', 'NG.c.2', 'NG.c.3'], '2010-06-06', '2026-11-14'),
 ('ng_stat_c0_2010_2017',  'statistics', ['NG.c.0'],          '2010-06-06', '2018-01-01'),
 ('ng_stat_c0_2026_tail',  'statistics', ['NG.c.0'],          '2026-08-07', '2026-11-15'),
]
c = db.Historical(os.environ['DATABENTO_API_KEY'])
todo, total = [], 0.0
for name, schema, syms, a, b in JOBS:
    if os.path.exists(f'{OUT}/{name}.parquet'):
        print(f'skip {name}: уже есть'); continue
    cost = c.metadata.get_cost(dataset=DS, symbols=syms, schema=schema, stype_in='continuous', start=a, end=b)
    total += cost; todo.append((name, schema, syms, a, b, cost))
print(f'к выгрузке {len(todo)} задач, стоимость ${total:.2f} (лимит ${BUDGET})')
if total > BUDGET:
    sys.exit('ПРЕВЫШЕН ЛИМИТ — выгрузка отменена')
for name, schema, syms, a, b, cost in todo:
    dbn = f'{OUT}/{name}.dbn.zst'
    if not os.path.exists(dbn):                       # частично скачанный файл пишется во временный путь
        tmp = dbn + '.part'
        c.timeseries.get_range(dataset=DS, symbols=syms, schema=schema, stype_in='continuous', start=a, end=b, path=tmp)
        os.replace(tmp, dbn)
    df = db.DBNStore.from_file(dbn).to_df()
    if df.empty:
        sys.exit(f'{name}: пустой ответ')
    df.to_parquet(f'{OUT}/{name}.parquet')
    print(f'{name}: {len(df):,} строк, {df.index.min()} .. {df.index.max()}, ${cost:.2f}', flush=True)
