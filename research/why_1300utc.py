"""Investigate WHY the ORB edge concentrates at 13:00 UTC (=16:00 MSK).

Hypothesis: the OR *closes* at 13:30 UTC. In winter (EST) 13:30 UTC = 08:30 ET =
the standard US macro data release time (incl. Thursday weekly jobless claims).
In summer (EDT) 13:30 UTC = 09:30 ET (no 8:30 release in the window). That would
explain (a) the razor sensitivity to the OR hour and (b) winter >> summer.

Test plan:
1. Anchor OR to fixed ET so it always closes at 08:30 ET; compare seasons. If the
   edge becomes season-consistent, the driver is the 08:30 ET release, not 13:00 UTC.
2. Locate WHEN the PnL actually accrues intraday (8:30 ET vs 10:30 ET EIA gas report).
"""
import numpy as np
import pandas as pd
from harness import load_ng, build_trades, fmt, summarize, TICK_VALUE

df = load_ng('2018-01-01')
WT = {('Wednesday', 'SELL'), ('Thursday', 'SELL')}


def tag_season(trades):
    ts = pd.to_datetime(trades['date_ts'], utc=True).dt.tz_convert('America/New_York')
    off = ts.apply(lambda x: x.utcoffset().total_seconds() / 3600)
    return np.where(off == -4, 'summer(EDT)', 'winter(EST)')


def wt(t, absfilt=True):
    t = t.assign(combo=list(zip(t['weekday'], t['direction'])))
    s = t[t['combo'].isin(WT)]
    if absfilt:
        s = s[(s['or_size'] >= 0.01) & (s['or_size'] <= 0.04)]
    return s


print('=' * 78)
print('TEST 1 — anchor comparison, split by DST season (Wed+Thu SELL, net $30)')
print('=' * 78)
configs = [
    ('UTC 13:00-13:30 (=16 MSK)  closes 13:30 UTC', dict(or_tz='UTC', or_start_h=13, or_start_m=0, or_end_m=30, session_end_h=19)),
    ('ET 08:00-08:30  closes 08:30 ET (data!)', dict(or_tz='America/New_York', or_start_h=8, or_start_m=0, or_end_m=30, session_end_h=14)),
    ('ET 09:00-09:30  closes 09:30 ET (RTH open)', dict(or_tz='America/New_York', or_start_h=9, or_start_m=0, or_end_m=30, session_end_h=15)),
    ('ET 10:00-10:30  closes 10:30 ET (EIA gas!)', dict(or_tz='America/New_York', or_start_h=10, or_start_m=0, or_end_m=30, session_end_h=16)),
]
for label, cfg in configs:
    t = build_trades(df, cost=30.0, **cfg)
    s = wt(t)
    s = s.assign(season=tag_season(s))
    print(f'\n{label}')
    print(fmt(s, '  ALL'))
    for k, g in s.groupby('season'):
        print(fmt(g, f'  {k}'))


print('\n' + '=' * 78)
print('TEST 2 — where does PnL accrue intraday? avg cumulative move from OR close')
print('  (Wed/Thu, first SELL breakouts, original 13:00 UTC OR, gross, by UTC minute)')
print('=' * 78)
# Build trades to get the set of Wed/Thu SELL days + entry, then track the path.
t = build_trades(df, or_tz='UTC', or_start_h=13, or_start_m=0, or_end_m=30, session_end_h=19, cost=0.0)
s = wt(t).copy()
s['key'] = pd.to_datetime(s['date']).astype(str)

dd = load_ng('2018-01-01')[['open', 'high', 'low', 'close']].copy()
dd['utc_h'] = dd.index.hour
dd['utc_m'] = dd.index.minute
dd['date'] = dd.index.date
dd['key'] = pd.to_datetime(dd['date']).astype(str)
dd['mins_from_1300'] = (dd.index.hour - 13) * 60 + dd.index.minute
# season per row
ets = dd.index.tz_convert('America/New_York')
dd['et_label'] = ets.strftime('%H:%M')

sel = dd[dd['key'].isin(set(s['key']))].copy()
entry = s.set_index('key')['entry_price']
sel = sel.join(entry, on='key', rsuffix='_e').rename(columns={'entry_price': 'entry'})
# SELL pnl path = entry - close (per contract $)
sel['pnl_path'] = (sel['entry'] - sel['close']) * TICK_VALUE
sel = sel[(sel['mins_from_1300'] >= 30) & (sel['mins_from_1300'] <= 360)]
prof = sel.groupby('mins_from_1300')['pnl_path'].mean()
# print every 15 min, annotate ET times for both seasons
print('min_from_13:00UTC | avg SELL PnL$ (cum) | ~ET winter | ~ET summer')
for m in range(30, 361, 15):
    if m in prof.index:
        et_w = (pd.Timestamp('2000-01-15 13:00') + pd.Timedelta(minutes=m)) - pd.Timedelta(hours=5)
        et_s = (pd.Timestamp('2000-07-15 13:00') + pd.Timedelta(minutes=m)) - pd.Timedelta(hours=4)
        print(f'  {m:>4}  | {prof[m]:+8.1f} | {et_w.strftime("%H:%M")} | {et_s.strftime("%H:%M")}')
