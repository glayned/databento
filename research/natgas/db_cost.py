"""Оценка стоимости выгрузок Databento (metadata.get_cost — бесплатный вызов, ничего не списывает)."""
import os, databento as db
c = db.Historical(os.environ['DATABENTO_API_KEY'])
rng = c.metadata.get_dataset_range('GLBX.MDP3'); print('доступный диапазон GLBX.MDP3:', rng)
END = str(rng['end'])[:19] if isinstance(rng, dict) else '2026-11-14'
jobs = [
 ('holdout 1m  NG.c.0  2026-08-07..end', 'ohlcv-1m', ['NG.c.0'], '2026-08-07', END),
 ('holdout 1s  NG.c.0  2026-08-05..end', 'ohlcv-1s', ['NG.c.0'], '2026-08-05', END),
 ('holdout stat NG.c.0 2026-08-07..end', 'statistics', ['NG.c.0'], '2026-08-07', END),
 ('1m NG.v.0+NG.c.1    2018-01-01..end', 'ohlcv-1m', ['NG.v.0','NG.c.1'], '2018-01-01', END),
 ('1d NG.c.0..c.3      2018-01-01..end', 'ohlcv-1d', ['NG.c.0','NG.c.1','NG.c.2','NG.c.3'], '2018-01-01', END),
 ('tbbo NG.v.0         2025-11-01..2026-03-01 (одна зима)', 'tbbo', ['NG.v.0'], '2025-11-01', '2026-03-01'),
 ('mbp-1 NG.v.0        2025-11-01..2026-03-01 (одна зима)', 'mbp-1', ['NG.v.0'], '2025-11-01', '2026-03-01'),
 ('bbo-1s NG.v.0       2023-01-01..end', 'bbo-1s', ['NG.v.0'], '2023-01-01', END),
]
for name, schema, syms, a, b in jobs:
    try:
        cost = c.metadata.get_cost(dataset='GLBX.MDP3', symbols=syms, schema=schema, stype_in='continuous', start=a, end=b)
        size = c.metadata.get_billable_size(dataset='GLBX.MDP3', symbols=syms, schema=schema, stype_in='continuous', start=a, end=b)
        print(f'{name:58s} ${cost:9.2f}  {size/1e6:9.1f} MB')
    except Exception as e:
        print(f'{name:58s} ERROR {type(e).__name__}: {str(e)[:160]}')
