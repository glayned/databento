import sys
import numpy as np
import pandas as pd
from scipy import stats as st
from harness import load_ng, build_trades, fmt, summarize, TICK_VALUE

np.random.seed(42)
df = load_ng('2018-01-01')

GOOD = {('Monday', 'BUY'), ('Monday', 'SELL'), ('Wednesday', 'SELL'),
        ('Thursday', 'SELL'), ('Friday', 'BUY')}
WD = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']


def wilson(k, n, z=1.96):
    if n == 0:
        return (float('nan'), float('nan'))
    p = k / n
    den = 1 + z*z/n
    c = (p + z*z/(2*n)) / den
    h = z*np.sqrt(p*(1-p)/n + z*z/(4*n*n)) / den
    return (c-h)*100, (c+h)*100


def boot_mean_ci(x, nb=5000):
    x = np.asarray(x)
    if len(x) < 5:
        return (float('nan'), float('nan'))
    bs = np.random.choice(x, (nb, len(x)), replace=True).mean(axis=1)
    return np.percentile(bs, 2.5), np.percentile(bs, 97.5)


def filt_abs(t, lo=0.010, hi=0.040):
    return t[(t['or_size'] >= lo) & (t['or_size'] <= hi)]


def section(title):
    print('\n' + '=' * 78 + f'\n{title}\n' + '=' * 78)


def run(mode):
    if mode == 'baseline':
        section('1. BASELINE via harness (cost=0) — sanity check vs code_1.py')
        t = build_trades(df, cost=0.0)
        fo = filt_abs(t)
        fo = fo.assign(combo=list(zip(fo['weekday'], fo['direction'])))
        best = fo[fo['combo'].isin(GOOD)]
        print(fmt(t, 'ALL'))
        print(fmt(fo, 'OR $0.01-0.04'))
        print(fmt(best, 'BEST combos'))

    if mode == 'combos':
        section('2. ALL 10 day×direction combos (OR $0.01-0.04, cost=0) + stats + multiple testing')
        t = build_trades(df, cost=0.0)
        fo = filt_abs(t)
        rows = []
        for wd in WD:
            for d in ['BUY', 'SELL']:
                g = fo[(fo['weekday'] == wd) & (fo['direction'] == d)]
                n = len(g); k = int(g['win'].sum())
                if n == 0:
                    continue
                win = k/n*100
                wl, wh = wilson(k, n)
                # binomial test win-rate > 0.5
                p_bin = st.binomtest(k, n, 0.5, alternative='greater').pvalue
                # t-test mean pnl > 0
                p_t = st.ttest_1samp(g['pnl'], 0).pvalue/2 if g['pnl'].mean() > 0 else 1.0
                yearly = g.groupby('year')['pnl'].mean()
                rows.append((f'{wd[:3]} {d}', n, win, wl, wh, g['pnl'].mean(),
                             p_bin, p_t, f"{(yearly>0).sum()}/{len(yearly)}", (wd, d) in GOOD))
        r = pd.DataFrame(rows, columns=['combo', 'N', 'Win%', 'CIlo', 'CIhi', 'avg$',
                                        'p_bin', 'p_t', 'yrs+', 'in_GOOD'])
        r = r.sort_values('Win%', ascending=False)
        pd.set_option('display.width', 200)
        print(r.to_string(index=False, float_format=lambda x: f'{x:.3f}'))
        bonf = 0.05/len(r)
        print(f"\nBonferroni threshold for {len(r)} combos: p < {bonf:.4f}")
        print("Combos with win-rate significantly >50% AND CIlo>50:")
        for _, x in r.iterrows():
            ok = (x['p_bin'] < bonf) and (x['CIlo'] > 50)
            print(f"  {x['combo']:9s} p_bin={x['p_bin']:.4f} CIlo={x['CIlo']:.1f}  {'<== PASSES' if ok else ''}")

    if mode == 'cost':
        section('3. COST SENSITIVITY (round-trip $/contract). NG tick=$10.')
        for cost in [0, 20, 30, 40, 50]:
            t = build_trades(df, cost=float(cost))
            fo = filt_abs(t).assign(combo=lambda x: list(zip(x['weekday'], x['direction'])))
            best = fo[fo['combo'].isin(GOOD)]
            wt = fo[fo['combo'].isin({('Wednesday', 'SELL'), ('Thursday', 'SELL')})]
            print(f"\n-- cost=${cost} --")
            print(fmt(best, 'BEST 5 combos'))
            print(fmt(wt, 'Wed+Thu SELL only'))
            for c in [('Thursday', 'SELL'), ('Wednesday', 'SELL'), ('Monday', 'SELL'),
                      ('Monday', 'BUY'), ('Friday', 'BUY')]:
                g = fo[fo['combo'] == c]
                print(fmt(g, f'  {c[0][:3]} {c[1]}'))

    if mode == 'wf':
        section('4. WALK-FORWARD (expanding train, test next year) — portfolio of a fixed rule')
        t = build_trades(df, cost=30.0)  # realistic cost
        fo = filt_abs(t).assign(combo=lambda x: list(zip(x['weekday'], x['direction'])))
        # Rule A: trade all 5 "GOOD" combos (as the user proposes)
        # Rule B: trade only Wed/Thu SELL (report-driven)
        rules = {
            'GOOD-5': GOOD,
            'Wed+Thu SELL': {('Wednesday', 'SELL'), ('Thursday', 'SELL')},
        }
        years = sorted(fo['year'].unique())
        for name, combos in rules.items():
            print(f"\n-- Rule: {name} (cost=$30) --")
            oos = []
            for ty in years:
                if ty <= years[0]:
                    continue
                test = fo[(fo['year'] == ty) & (fo['combo'].isin(combos))]
                if len(test) == 0:
                    continue
                d = summarize(test)
                oos.append(test)
                print(f"  {ty}: N={d['N']:>4} Win%={d['win']:5.1f} $/trade={d['avg']:+7.0f} total={d['total']:+9,.0f}")
            allo = pd.concat(oos)
            d = summarize(allo)
            k = int(allo['win'].sum()); n = d['N']
            wl, wh = wilson(k, n)
            bl, bh = boot_mean_ci(allo['pnl'].values)
            print(f"  OOS ALL: N={n} Win%={d['win']:.1f} [{wl:.1f},{wh:.1f}]  "
                  f"$/trade={d['avg']:+.0f} (boot95 [{bl:+.0f},{bh:+.0f}]) total={d['total']:+,.0f}")

    if mode == 'norm':
        section('5. RELATIVE OR FILTER (% of price and ATR) vs absolute — regime robustness')
        t = build_trades(df, cost=30.0).assign(combo=lambda x: list(zip(x['weekday'], x['direction'])))
        wt = t[t['combo'].isin({('Wednesday', 'SELL'), ('Thursday', 'SELL')})]
        print("Distribution of OR by year (all first-breakouts):")
        by = t.groupby('year').agg(or_med=('or_size', 'median'), pct_med=('or_pct', 'median'),
                                   atr_med=('or_atr', 'median'), price=('price', 'median'),
                                   n_abs=('or_size', lambda s: ((s>=0.01)&(s<=0.04)).sum()), n=('or_size', 'size'))
        print(by.to_string(float_format=lambda x: f'{x:.3f}'))
        print("\nWed+Thu SELL under different filters (cost=$30):")
        print(fmt(wt, 'no filter'))
        print(fmt(wt[(wt['or_size']>=0.010)&(wt['or_size']<=0.040)], 'abs $0.01-0.04'))
        for lo, hi in [(0.2, 1.2), (0.3, 1.5)]:
            print(fmt(wt[(wt['or_pct']>=lo)&(wt['or_pct']<=hi)], f'pct {lo}-{hi}%'))
        for lo, hi in [(0.15, 0.7), (0.1, 0.8)]:
            print(fmt(wt[(wt['or_atr']>=lo)&(wt['or_atr']<=hi)], f'ATR {lo}-{hi}'))
        print("\nPer-year Wed+Thu SELL with pct filter 0.2-1.2% (cost=$30):")
        f = wt[(wt['or_pct']>=0.2)&(wt['or_pct']<=1.2)]
        for y, g in f.groupby('year'):
            print(fmt(g, f'  {y}'))

    if mode == 'dst':
        section('6. DST ROBUSTNESS — fixed MSK 16:00 vs fixed ET 09:00 OR window (cost=$30)')
        for tz, sh, eh, lbl in [('Europe/Moscow', 16, 22, 'MSK 16:00-16:30, end 22'),
                                 ('America/New_York', 9, 15, 'ET 09:00-09:30, end 15'),
                                 ('America/New_York', 9, 16, 'ET 09:30 RTH? use 9-15')]:
            if lbl.startswith('ET 09:30'):
                t = build_trades(df, or_tz='America/New_York', or_start_h=9, or_start_m=30,
                                 or_end_m=60, session_end_h=15, cost=30.0)
                lbl = 'ET 09:30-10:00, end 15'
            else:
                t = build_trades(df, or_tz=tz, or_start_h=sh, or_start_m=0, or_end_m=30,
                                 session_end_h=eh, cost=30.0)
            t = t.assign(combo=lambda x: list(zip(x['weekday'], x['direction'])))
            wt = t[(t['combo'].isin({('Wednesday', 'SELL'), ('Thursday', 'SELL')})) &
                   (t['or_size']>=0.010)&(t['or_size']<=0.040)]
            print(fmt(wt, lbl))


if __name__ == '__main__':
    for m in (sys.argv[1:] or ['baseline', 'combos', 'cost', 'wf', 'norm', 'dst']):
        run(m)
