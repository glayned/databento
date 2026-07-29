"""Event study: the 10:30 ET EIA storage report reaction, conditional on a morning
down-breakout. Tests whether the Wed/Thu SELL edge is the report reaction.

For each day: define morning bias = sign of (price at 10:25 ET vs OR built 13:00-13:30 UTC).
Measure return from 10:29 ET close to 10:34/10:44/11:30/close, by weekday and by bias.
NG return expressed in $/contract (move * 10000), SELL-perspective = -(close-open).
"""
import numpy as np
import pandas as pd
from harness import load_ng

df = load_ng('2018-01-01')
df = df[['open', 'high', 'low', 'close']].copy()
et = df.index.tz_convert('America/New_York')
df['et_min'] = et.hour * 60 + et.minute
df['wd'] = et.day_name()
df['date'] = et.date
df['utc_h'] = df.index.hour
df['utc_m'] = df.index.minute

# OR low from 13:00-13:30 UTC (the strategy's morning OR)
or_low = df[(df['utc_h'] == 13) & (df['utc_m'] < 30)].groupby('date')['low'].min()
or_high = df[(df['utc_h'] == 13) & (df['utc_m'] < 30)].groupby('date')['high'].max()

# price just before 10:30 ET (10:25-10:29 ET last close) and at report minutes
def at(minute):
    g = df[df['et_min'] == minute].groupby('date')['close'].last()
    return g

p1029 = df[df['et_min'] <= 629].groupby('date')['close'].last()  # last close <=10:29 ET
p1034 = at(634)
p1044 = at(644)
p1130 = at(690)
pclose = df[df['et_min'] <= 840].groupby('date')['close'].last()  # ~14:00 ET

panel = pd.DataFrame({'or_low': or_low, 'or_high': or_high, 'p1029': p1029,
                      'p1034': p1034, 'p1044': p1044, 'p1130': p1130, 'pclose': pclose}).dropna(subset=['p1029'])
panel['wd'] = pd.to_datetime(panel.index).day_name()
panel['down_break'] = panel['p1029'] < panel['or_low']  # market weak into the report
panel['up_break'] = panel['p1029'] > panel['or_high']

# SELL-perspective $ move (profit if price falls) from 10:29 ET
for col, lbl in [('p1034', '+5min'), ('p1044', '+15min'), ('p1130', '+60min'), ('pclose', 'to_close')]:
    panel[f'sell_{lbl}'] = (panel['p1029'] - panel[col]) * 10000

print('=' * 84)
print('Event study around 10:30 ET report. SELL-perspective $ move from 10:29 ET close.')
print('Conditioned on DOWN-break (price<OR low) into the report. By weekday.')
print('=' * 84)
print(f"{'wd':10s} {'N':>4} {'+5min':>8} {'+15min':>8} {'+60min':>8} {'to_close':>9} {'win%_close':>10}")
for wd in ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']:
    g = panel[(panel['wd'] == wd) & panel['down_break']]
    if len(g) == 0:
        continue
    wr = (g['sell_to_close'] > 0).mean() * 100
    print(f"{wd:10s} {len(g):>4} {g['sell_+5min'].mean():>8.1f} {g['sell_+15min'].mean():>8.1f} "
          f"{g['sell_+60min'].mean():>8.1f} {g['sell_to_close'].mean():>9.1f} {wr:>9.1f}%")

print('\nPLACEBO — same, but UNCONDITIONAL (all days that weekday, ignore break):')
print(f"{'wd':10s} {'N':>4} {'+5min':>8} {'+15min':>8} {'+60min':>8} {'to_close':>9}")
for wd in ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']:
    g = panel[panel['wd'] == wd]
    print(f"{wd:10s} {len(g):>4} {g['sell_+5min'].mean():>8.1f} {g['sell_+15min'].mean():>8.1f} "
          f"{g['sell_+60min'].mean():>8.1f} {g['sell_to_close'].mean():>9.1f}")

print('\nIsolated 10:29->10:34 ET jump (5-min report reaction), DOWN-break days:')
for wd in ['Wednesday', 'Thursday']:
    g = panel[(panel['wd'] == wd) & panel['down_break']]['sell_+5min']
    from scipy import stats as st
    tp = st.ttest_1samp(g.dropna(), 0)
    print(f"  {wd}: N={len(g)} mean=${g.mean():+.1f} median=${g.median():+.1f} t-p={tp.pvalue:.4f}")
