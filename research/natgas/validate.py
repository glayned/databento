"""Проверка замороженного определения зимнего EIA short на любом 1m-ряде (см. ПРЕДРЕГИСТРАЦИЮ в NOTES.md)."""
import sys, pandas as pd, numpy as np
NY = 'America/New_York'; TICK = 0.001

def prep(m):
    m = m[['instrument_id', 'open', 'high', 'low', 'close', 'volume']].sort_index()
    assert not m.index.has_duplicates
    et = m.index.tz_convert(NY)
    m = m.assign(td=(et + pd.Timedelta(hours=6)).normalize().tz_localize(None), hm=et.hour * 60 + et.minute)
    return m

def days(m):
    d = m.groupby('td').agg(n=('close', 'size'), vol=('volume', 'sum'), iid=('instrument_id', 'last'))
    d = d[d.index.dayofweek < 5]
    last = d.iid.ne(d.iid.shift(-1)).values; idx = np.arange(len(d))
    d['d2roll'] = pd.Series(np.where(last, idx, np.nan)).bfill().values - idx
    med = m[(m.hm >= 600) & (m.hm < 630)].groupby('td').volume.median()
    d['s1030'] = m[m.hm == 630].groupby('td').volume.sum() / med
    d['s1200'] = m[m.hm == 720].groupby('td').volume.sum() / med
    d['eia'] = d.s1030 >= 4
    d['thu'] = d.index.dayofweek == 3
    s = m[(m.hm >= 539) & (m.hm < 868)]; g = s.groupby('td')
    d['ent'] = g.close.first(); d['ext'] = g.close.last(); d['t0'] = g.hm.first(); d['t1'] = g.hm.last()
    d['same'] = g.instrument_id.nunique() == 1
    d['hi'] = g.high.max(); d['lo'] = g.low.min()
    d['ret'] = -np.log(d.ext / d.ent) * 1e4
    d['mae'] = np.log(d.hi / d.ent) * 1e4
    d['net3'] = d.ret - 3 * TICK / d.ent * 1e4
    d['winter'] = d.index.month.isin([11, 12, 1, 2])
    d['season'] = np.where(d.index.month >= 7, d.index.year, d.index.year - 1)
    return d

def f(x):
    x = x.dropna(); n = len(x)
    if n < 3: return f'n={n}'
    return f'n={n:4d} mean={x.mean():+7.1f} med={x.median():+6.1f} t={x.mean()/x.std()*np.sqrt(n):+5.2f} win={(x>0).mean()*100:3.0f}% worst={x.min():+6.0f}'

def report(d, name, clean_min=4, a=None, b=None):
    if a: d = d[d.index >= a]
    if b: d = d[d.index < b]
    ok = d.ent.notna() & (d.t0 <= 545) & (d.t1 >= 860) & d.same       # вход/выход существуют и в одном контракте
    print(f'\n===== {name}: {d.index.min().date()}..{d.index.max().date()}, дней={len(d)}, годных={ok.sum()}, детектор EIA: чт {d[d.thu].eia.mean():.2f} / не-чт {d[~d.thu].eia.mean():.3f}')
    for lab, cl in [(f'clean d2roll>={clean_min}', ok & (d.d2roll >= clean_min)), ('все дни', ok)]:
        c = d[cl]
        print(f'-- {lab}')
        print('  ЗИМА EIA(детектор)  net3:', f(c[c.winter & c.eia].net3))
        print('  ЗИМА четверг        net3:', f(c[c.winter & c.thu].net3))
        print('  ЗИМА не-EIA         net3:', f(c[c.winter & ~c.eia].net3))
        print('  НЕ-ЗИМА EIA         net3:', f(c[~c.winter & c.eia].net3))
        print('  НЕ-ЗИМА четверг     net3:', f(c[~c.winter & c.thu].net3))
        print('  ВСЕ EIA             net3:', f(c[c.eia].net3))
    c = d[ok & (d.d2roll >= clean_min) & d.winter & d.eia]
    print('  по сезонам (clean, зима, EIA):', '  '.join(f"{s}/{str(s+1)[2:]}:{x.mean():+.0f}({len(x)})" for s, x in c.groupby('season').net3))
    return c

def split_continuous(dbn_path):
    """Databento отдаёт запись один раз на instrument_id, поэтому при нескольких continuous-символах колонка symbol теряет дни,
    где оба символа указывают на один контракт. Восстанавливаем каждый ряд по таблице symbology из метаданных DBN (O(n))."""
    import databento as db
    s = db.DBNStore.from_file(dbn_path); x = s.to_df(map_symbols=False)
    day = x.index.tz_convert('UTC').normalize().tz_localize(None)
    out = {}
    for sym, ivs in s.mappings.items():
        days_ = pd.date_range(min(i['start_date'] for i in ivs), max(i['end_date'] for i in ivs), freq='D')
        mp = pd.Series(0, index=days_, dtype='int64')
        for i in ivs:
            mp[(mp.index >= pd.Timestamp(i['start_date'])) & (mp.index < pd.Timestamp(i['end_date']))] = int(i['symbol'])
        out[sym] = x[x.instrument_id.values == mp.reindex(day).fillna(0).values.astype('int64')]
    return out
