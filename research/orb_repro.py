"""Reproduce the user's ORB baseline (code_1.py / ng_backtest_17.py) to confirm alignment."""
import pandas as pd
import numpy as np

df = pd.read_parquet('data/ng_1m_2010_2026.parquet')
df = df['2018-01-01':][['open', 'high', 'low', 'close', 'volume']].copy()
df.index = df.index.tz_convert('Europe/Moscow')

SESSION_START = 16
RANGE_END = 30
SESSION_END = 22
EXIT_MINUTES = 360
OR_MIN, OR_MAX = 0.010, 0.040

df['date'] = df.index.date

or_ranges = df[(df.index.hour == SESSION_START) & (df.index.minute < RANGE_END)].groupby('date').agg(
    or_high=('high', 'max'), or_low=('low', 'min')).reset_index()
or_ranges['or_size'] = or_ranges['or_high'] - or_ranges['or_low']
or_ranges = or_ranges[or_ranges['or_size'] > 0.001]

is_session = (((df.index.hour > SESSION_START) |
               ((df.index.hour == SESSION_START) & (df.index.minute >= RANGE_END))) &
              (df.index.hour < SESSION_END))
session = df[is_session].copy()
session = session.reset_index().merge(or_ranges, on='date', how='inner').set_index('ts_event')

session['breakout_up'] = session['close'] > session['or_high']
session['breakout_down'] = session['close'] < session['or_low']
session['any_breakout'] = session['breakout_up'] | session['breakout_down']
session['bo_cumsum'] = session.groupby('date')['any_breakout'].cumsum()

first_bo = session[session['any_breakout'] & (session['bo_cumsum'] == 1)].copy()
first_bo['direction'] = np.where(first_bo['breakout_up'], 'BUY', 'SELL')
session['next_open'] = session['open'].shift(-1)
session['next_date'] = session['date'].shift(-1)
session.loc[session['date'] != session['next_date'], 'next_open'] = np.nan
first_bo['entry_price'] = session.loc[first_bo.index, 'next_open'].values
first_bo = first_bo.dropna(subset=['entry_price'])
first_bo['year'] = pd.to_datetime(first_bo['date']).dt.year
first_bo['weekday'] = pd.to_datetime(first_bo['date']).dt.day_name()

session_grouped = {date: grp for date, grp in session.groupby('date')}
pnl_list = []
for _, row in first_bo.iterrows():
    day = session_grouped.get(row['date'])
    if day is None:
        pnl_list.append(np.nan); continue
    remaining = day[day.index > row.name]
    if len(remaining) == 0:
        pnl_list.append(np.nan); continue
    target = row.name + pd.Timedelta(minutes=EXIT_MINUTES)
    future = remaining[remaining.index <= target]
    exit_p = future.iloc[-1]['close'] if len(future) > 0 else remaining.iloc[-1]['close']
    pnl = (exit_p - row['entry_price']) if row['direction'] == 'BUY' else (row['entry_price'] - exit_p)
    pnl_list.append(pnl)
first_bo['pnl'] = pnl_list
first_bo = first_bo.dropna(subset=['pnl'])

GOOD = {('Monday', 'BUY'), ('Monday', 'SELL'), ('Wednesday', 'SELL'), ('Thursday', 'SELL'), ('Friday', 'BUY')}
fo = first_bo[(first_bo['or_size'] >= OR_MIN) & (first_bo['or_size'] <= OR_MAX)].copy()
fo['combo'] = list(zip(fo['weekday'], fo['direction']))
best = fo[fo['combo'].isin(GOOD)]

def stats(s):
    return f"N={len(s):,} Win%={(s['pnl']>0).mean()*100:.1f} $/trade={s['pnl'].mean()*10000:+.0f} total={s['pnl'].sum()*10000:+,.0f}"

print("ALL             ", stats(first_bo))
print("OR-filtered     ", stats(fo))
print("BEST combos     ", stats(best))
print("\nPer-combo (best):")
for (wd, d), g in best.groupby(['weekday', 'direction']):
    yearly = g.groupby('year')['pnl'].mean()
    print(f"  {wd[:3]} {d}: {stats(g)} | {(yearly>0).sum()}/{len(yearly)} yrs")
print("\nPer-year (best):")
for y, g in best.groupby('year'):
    print(f"  {y}: {stats(g)}")
