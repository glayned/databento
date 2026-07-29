import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from harness import load_ng, build_trades, TICK_VALUE

df = load_ng('2018-01-01')
WT = {('Wednesday', 'SELL'), ('Thursday', 'SELL')}


def season_idx(idx_utc):
    et = idx_utc.tz_convert('America/New_York')
    off = np.array([x.utcoffset().total_seconds() / 3600 for x in et])
    return np.where(off == -4, 'summer', 'winter')


t = build_trades(df, or_tz='UTC', or_start_h=13, or_start_m=0, or_end_m=30, session_end_h=19, cost=30.0)
t = t.assign(combo=list(zip(t['weekday'], t['direction'])))
s = t[t['combo'].isin(WT) & (t['or_size'] >= 0.01) & (t['or_size'] <= 0.04)].copy()
s['key'] = pd.to_datetime(s['date']).astype(str)

dd = load_ng('2018-01-01')[['close']].copy()
dd['key'] = pd.to_datetime(dd.index.date).astype(str)
et = dd.index.tz_convert('America/New_York')
dd['et_min'] = et.hour * 60 + et.minute
dd['season'] = season_idx(dd.index)
sub = dd[dd['key'].isin(set(s['key']))].copy()
sub['entry'] = sub['key'].map(s.set_index('key')['entry_price'])
sub['pnl'] = (sub['entry'] - sub['close']) * TICK_VALUE

# Fig A: ET-aligned intraday drift by season
fig, ax = plt.subplots(figsize=(11, 5))
for sea, col in [('winter', '#264653'), ('summer', '#e9c46a')]:
    g = sub[(sub['season'] == sea) & (sub['et_min'] >= 480) & (sub['et_min'] <= 900)]
    prof = g.groupby('et_min')['pnl'].mean()
    ax.plot(prof.index / 60, prof.values, label=f'{sea} (N={s[s.key.isin(g.key)].shape[0]})', color=col, lw=2)
ax.axhline(0, color='gray', lw=1)
ax.axvline(10.5, color='red', ls='--', lw=1.2, label='EIA gas report 10:30 ET')
ax.axvline(8.5, color='green', ls=':', lw=1.2, label='08:30 ET US macro')
ax.set_xlabel('ET hour'); ax.set_ylabel('avg SELL PnL $/contract (vs entry)')
ax.set_title('Wed+Thu SELL: profit accrues in the AFTERNOON, not at the report (ET-aligned)')
ax.legend(); ax.grid(alpha=.3)
fig.tight_layout(); fig.savefig('research/fig_intraday_drift.png', dpi=110); plt.close(fig)

# Fig B: weekday SELL vs BUY asymmetry
fig, ax = plt.subplots(figsize=(10, 4.5))
days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']
x = np.arange(len(days))
for i, d in enumerate(['SELL', 'BUY']):
    vals = []
    for wd in days:
        g = t[(t['weekday'] == wd) & (t['direction'] == d) & (t['or_size'] >= 0.01) & (t['or_size'] <= 0.04)]
        vals.append(g['pnl'].mean())
    ax.bar(x + (i - 0.5) * 0.4, vals, width=0.4, label=d, color=['#e76f51', '#2a9d8f'][i])
ax.axhline(0, color='gray', lw=1)
ax.set_xticks(x); ax.set_xticklabels([d[:3] for d in days])
ax.set_ylabel('avg $/trade net $30'); ax.set_title('Edge is day-specific: SELL works only Wed/Thu (storage-report days)')
ax.legend(); ax.grid(alpha=.3, axis='y')
fig.tight_layout(); fig.savefig('research/fig_weekday.png', dpi=110); plt.close(fig)
print('saved fig_intraday_drift.png, fig_weekday.png')
