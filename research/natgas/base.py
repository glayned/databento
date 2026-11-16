"""Базовый загрузчик: NG.c.0 1m -> ET-время, торговая дата, флаг предэкспирационных тонких дней."""
import pandas as pd, numpy as np
P1M='/home/ubuntu/attachments/9fde976b-c5f2-4be0-b058-68dacd48bfa9/ng_1m_2018_2026_full.parquet'
P1S='/home/ubuntu/data/gdrive/Databento/ng_1s_2022_2026.parquet'
PST='/home/ubuntu/attachments/c96e4c06-b17d-43d5-8a15-123146290269/ng_statistics_2018_2026.parquet'
NY='America/New_York'

def load_1m():
    m = pd.read_parquet(P1M, columns=['instrument_id','open','high','low','close','volume'])
    et = m.index.tz_convert(NY)
    m['et'] = et
    m['td'] = (et + pd.Timedelta(hours=6)).normalize().tz_localize(None)   # сессия CME начинается в 18:00 ET
    m['hm'] = et.hour*60 + et.minute
    m['roll'] = m['instrument_id'].ne(m['instrument_id'].shift())
    m['lr'] = np.log(m['close']).diff()
    m.loc[m['roll'],'lr'] = np.log(m['close']/m['open'])[m['roll']]        # не переносим гэп ролла в доходность
    return m

def day_table(m):
    d = m.groupby('td').agg(n=('close','size'), vol=('volume','sum'), iid=('instrument_id','last'))
    d['dow'] = d.index.dayofweek
    d = d[d.dow<5]
    med = d['vol'].rolling(20, min_periods=10).median().shift(1)
    d['relvol'] = d['vol']/med
    # дней до смены контракта (0 = последний день контракта)
    last = d['iid'].ne(d['iid'].shift(-1))
    idx = np.arange(len(d)); nxt = np.where(last, idx, np.nan)
    nxt = pd.Series(nxt).bfill().values
    d['d2roll'] = nxt - idx
    return d
if __name__=='__main__':
    m = load_1m(); d = day_table(m)
    print(d.groupby('d2roll')['relvol'].median().head(12).round(2))
    print(d.groupby('d2roll')['n'].median().head(12))
