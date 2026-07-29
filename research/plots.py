import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pandas as pd
import numpy as np
from harness import load_ng, build_trades, fmt, summarize

df = load_ng('2018-01-01')
GOOD = {('Monday', 'BUY'), ('Monday', 'SELL'), ('Wednesday', 'SELL'), ('Thursday', 'SELL'), ('Friday', 'BUY')}
WT = {('Wednesday', 'SELL'), ('Thursday', 'SELL')}


def trades(cost):
    t = build_trades(df, cost=cost)
    return t.assign(combo=list(zip(t['weekday'], t['direction'])))


def absf(t):
    return t[(t['or_size'] >= 0.01) & (t['or_size'] <= 0.04)]


def maxdd(eq):
    return (np.maximum.accumulate(eq) - eq).max()


# ---- Fig 1: equity curves net of $30 ----
t30 = trades(30.0)
fo = absf(t30)
g5 = fo[fo['combo'].isin(GOOD)].sort_values('date_ts')
wt = fo[fo['combo'].isin(WT)].sort_values('date_ts')
g0 = absf(trades(0.0))
g5_0 = g0[g0['combo'].isin(GOOD)].sort_values('date_ts')

fig, ax = plt.subplots(figsize=(11, 5))
for s, lbl in [(g5_0, 'GOOD-5, gross (cost=0)'), (g5, 'GOOD-5, net $30'), (wt, 'Wed+Thu SELL, net $30')]:
    eq = s['pnl'].cumsum().values
    ax.plot(pd.to_datetime(s['date_ts'].values), eq, label=f"{lbl}  (end ${eq[-1]:,.0f}, maxDD ${maxdd(eq):,.0f})")
ax.set_title('ORB NG — equity per 1 contract (OR $0.01-0.04, 2018-2026)')
ax.set_ylabel('cumulative $ / contract'); ax.legend(); ax.grid(alpha=.3)
fig.tight_layout(); fig.savefig('research/fig_equity.png', dpi=110); plt.close(fig)

# ---- Fig 2: sensitivity of Wed+Thu SELL to OR start time (the fragility chart) ----
rows = []
for tz, hours, frame in [('Europe/Moscow', range(13, 21), 'MSK'), ('America/New_York', range(6, 14), 'ET')]:
    for h in hours:
        tt = build_trades(df, or_tz=tz, or_start_h=h, or_start_m=0, or_end_m=30, session_end_h=(22 if frame == 'MSK' else 16), cost=30.0)
        tt = tt.assign(combo=list(zip(tt['weekday'], tt['direction'])))
        w = tt[(tt['combo'].isin(WT)) & (tt['or_size'] >= 0.01) & (tt['or_size'] <= 0.04)]
        d = summarize(w)
        rows.append((frame, h, d['N'], d['win'], d['avg']))
r = pd.DataFrame(rows, columns=['frame', 'h', 'N', 'win', 'avg'])

fig, axes = plt.subplots(1, 2, figsize=(13, 4.5))
for ax, frame in zip(axes, ['MSK', 'ET']):
    sub = r[r['frame'] == frame]
    ax2 = ax.twinx()
    ax.bar(sub['h'], sub['avg'], color=np.where(sub['avg'] > 0, '#2a9d8f', '#e76f51'), alpha=.8)
    ax2.plot(sub['h'], sub['win'], 'k-o', ms=4)
    ax2.axhline(50, color='gray', ls='--', lw=1)
    ax.set_title(f'Wed+Thu SELL vs OR start hour ({frame}), net $30')
    ax.set_xlabel(f'OR start hour ({frame})'); ax.set_ylabel('$/trade (bars)')
    ax2.set_ylabel('Win% (line)')
    if frame == 'MSK':
        ax.axvline(16, color='blue', ls=':', lw=1.5)
fig.tight_layout(); fig.savefig('research/fig_or_start_sensitivity.png', dpi=110); plt.close(fig)
print('saved fig_equity.png, fig_or_start_sensitivity.png')
print(r.to_string(index=False, float_format=lambda x: f'{x:.1f}'))
