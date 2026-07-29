"""Refined: ET-aligned, season-split intraday profile; year/outlier breakdown;
compare Wed/Thu vs other days. Goal: identify the real driver of the 13:00 UTC edge."""
import numpy as np
import pandas as pd
from harness import load_ng, build_trades, fmt, TICK_VALUE

df = load_ng('2018-01-01')
WT = {('Wednesday', 'SELL'), ('Thursday', 'SELL')}


def season_of(idx_utc):
    et = idx_utc.tz_convert('America/New_York')
    off = np.array([x.utcoffset().total_seconds() / 3600 for x in et])
    return np.where(off == -4, 'summer', 'winter')


def season_of_dates(dates):
    idx = pd.DatetimeIndex(pd.to_datetime(dates)).tz_localize(
        'America/New_York', nonexistent='shift_forward', ambiguous=True)
    off = np.array([x.utcoffset().total_seconds() / 3600 for x in idx])
    return np.where(off == -4, 'summer', 'winter')


# Trades from the original 13:00 UTC OR
t = build_trades(df, or_tz='UTC', or_start_h=13, or_start_m=0, or_end_m=30, session_end_h=19, cost=30.0)
t = t.assign(combo=list(zip(t['weekday'], t['direction'])))
s = t[t['combo'].isin(WT) & (t['or_size'] >= 0.01) & (t['or_size'] <= 0.04)].copy()
s['season'] = season_of_dates(s['date_ts'])

print('=' * 78)
print('A. Winter Wed+Thu SELL by YEAR (is +$229 a few crisis outliers?) net $30')
print('=' * 78)
w = s[s['season'] == 'winter']
for y, g in w.groupby('year'):
    print(f'  {y}: N={len(g):>3} Win%={g["win"].mean()*100:5.1f} mean=${g["pnl"].mean():+7.0f} '
          f'median=${g["pnl"].median():+7.0f} max=${g["pnl"].max():+.0f} min=${g["pnl"].min():+.0f}')
print(f'  winter trimmed mean (drop top/bottom 10%): ${w["pnl"].sort_values().iloc[len(w)//10:-len(w)//10].mean():+.0f}')

print('\n' + '=' * 78)
print('B. ET-aligned intraday SELL PnL path, season-split (gross $/contract)')
print('   shows WHERE the move happens in true ET clock')
print('=' * 78)
dd = load_ng('2018-01-01')[['close']].copy()
dd['date'] = dd.index.date
dd['key'] = pd.to_datetime(dd['date']).astype(str)
et = dd.index.tz_convert('America/New_York')
dd['et_min'] = et.hour * 60 + et.minute
dd['season'] = season_of(dd.index)
s['key'] = pd.to_datetime(s['date']).astype(str)
entry = s.set_index('key')['entry_price']
seas = s.set_index('key')['season']
sub = dd[dd['key'].isin(set(s['key']))].copy()
sub['entry'] = sub['key'].map(entry)
sub['pnl'] = (sub['entry'] - sub['close']) * TICK_VALUE
for sea in ['winter', 'summer']:
    g = sub[(sub['season'] == sea) & (sub['et_min'] >= 8 * 60) & (sub['et_min'] <= 15 * 60)]
    prof = g.groupby('et_min')['pnl'].mean()
    print(f'\n  {sea}: avg SELL PnL by ET time')
    for hm in range(8 * 60, 15 * 60 + 1, 30):
        if hm in prof.index:
            print(f'    {hm//60:02d}:{hm%60:02d} ET  ${prof[hm]:+8.1f}')

print('\n' + '=' * 78)
print('C. Is the down-drift specific to Wed/Thu? avg full-session move by weekday')
print('   (all days, SELL-sign move = entry-close at +360min, 13:00 UTC OR, net $30)')
print('=' * 78)
for wd in ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']:
    for d in ['SELL', 'BUY']:
        g = t[(t['weekday'] == wd) & (t['direction'] == d) &
              (t['or_size'] >= 0.01) & (t['or_size'] <= 0.04)]
        if len(g):
            print(f'  {wd[:3]} {d}: N={len(g):>3} Win%={g["win"].mean()*100:5.1f} mean=${g["pnl"].mean():+7.0f}')
