import pandas as pd, numpy as np
from base import *
pd.set_option('display.width',250)
m = load_1m(); R = pd.read_pickle('R.pkl')
mx = pd.read_parquet('/home/ubuntu/data/MOEX_ISS/MOEX ISS/NG/moex_ng_1m_continuous.parquet', columns=['open','close','high','low','volume','secid'])
mx = mx[~mx.index.duplicated()].sort_index()
et = mx.index.tz_convert(NY); mx['td']=et.normalize().tz_localize(None); mx['hm']=et.hour*60+et.minute
print('MOEX: баров/день по годам (медиана), объём/день (медиана):'); dd=mx.groupby('td').agg(n=('close','size'),v=('volume','sum')); print(dd.groupby(dd.index.year).median().T.to_string())
g=mx.reset_index(drop=True)
def at(t):
    s=g[g.hm<t].groupby('td').tail(1).set_index('td'); return s
A,B=at(540),at(868)
ix=A.index.intersection(B.index); A,B=A.loc[ix],B.loc[ix]
mo = pd.DataFrame({'m_rth':np.log(B.close/A.close)*1e4,'lagA':540-1-A.hm,'lagB':868-1-B.hm,'same':A.secid==B.secid})
J = R.join(mo,how='inner'); J=J[J.clean&J.same&(J.lagA<=10)&(J.lagB<=10)]
ny=m.reset_index(drop=True); nyB=ny[ny.hm<868].groupby('td').tail(1).set_index('td').close; nyA=ny[ny.hm<540].groupby('td').tail(1).set_index('td').close
J['n_rth']=np.log(nyB/nyA)*1e4
print('\nдней в сравнении:',len(J),' corr(MOEX,NYMEX) RTH 09:00->14:28 ET = %.4f'%J.m_rth.corr(J.n_rth),' | std разности bp = %.1f'%(J.m_rth-J.n_rth).std(),'| mean разности = %+.2f'%(J.m_rth-J.n_rth).mean())
print('по годам std(MOEX-NYMEX) bp:',(J.m_rth-J.n_rth).groupby(J.yr).std().round(1).to_dict())
E=J[J.eia]; f=lambda x: f"n={len(x)} mean={x.mean():+.1f} t={x.mean()/x.std()*np.sqrt(len(x)):+.2f} win={(x>0).mean()*100:.0f}%"
print('EIA-дни 2021-26 short: NYMEX',f(-E.n_rth),'| MOEX',f(-E.m_rth)); W=E[E.index.month.isin([11,12,1,2])]; print('  зима: NYMEX',f(-W.n_rth),'| MOEX',f(-W.m_rth))
# микроструктура MOEX в рабочие окна: объём, доля минут с баром, прокси спреда (Roll) и средний диапазон бара в тиках
mx['ret']=mx.close.diff().where(mx.secid==mx.secid.shift())
def roll(x):
    c=np.cov(x[1:],x[:-1])[0,1]; return 2*np.sqrt(-c) if c<0 else 0.0
rows=[]
for yr in range(2022,2027):
    for lab,(a,b) in {'09:00-10:25':(540,625),'10:30-10:40':(630,640),'10:40-14:30':(640,870),'14:30-15:30':(870,930)}.items():
        s=mx[(mx.td.dt.year==yr)&(mx.hm>=a)&(mx.hm<b)&(mx.td.isin(R.index[R.clean]))]
        nd=s.td.nunique(); x=s.ret.dropna().values
        rows.append({'yr':yr,'win':lab,'fill%':round(len(s)/nd/(b-a)*100),'vol/min':round(s.volume.sum()/nd/(b-a)),'range_ticks':round(((s.high-s.low)/0.001).median(),1),'roll_spread_ticks':round(roll(x)/0.001,2),'absret_ticks':round(np.abs(x).mean()/0.001,2)})
print(pd.DataFrame(rows).pivot(index='win',columns='yr',values=['fill%','vol/min','range_ticks','roll_spread_ticks']).to_string())
# lead-lag: кто ведёт, 1m (совпадающие минуты в RTH)
a=m[['close']].rename(columns={'close':'ny'}).join(mx[['close','secid']].rename(columns={'close':'mo'}),how='inner')
a=a[(a.index.year>=2024)]; a['rn']=np.log(a.ny).diff()*1e4; a['rm']=np.log(a.mo).diff()*1e4
dt=a.index.to_series().diff().dt.total_seconds(); a=a[(dt==60)&(a.rn.abs()<300)&(a.rm.abs()<300)]
print('\n2024-26 1m corr: rm~rn(t)=%.3f  rm(t)~rn(t-1)=%.3f  rn(t)~rm(t-1)=%.3f'%(a.rm.corr(a.rn),a.rm.corr(a.rn.shift(1)),a.rn.corr(a.rm.shift(1))))
