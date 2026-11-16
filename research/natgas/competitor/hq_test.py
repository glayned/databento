import pandas as pd, numpy as np
m=pd.read_parquet('/home/ubuntu/data/databento2/v0_all_prep.parquet')
m=m.sort_index()
v=m.volume.astype('float64')
med=v.rolling(30,min_periods=30).median().shift(1)
body=(m.close-m.open)
ev=(v>=5*med)&(body.abs()>=0.005-1e-9)
o=m.open.values; c=m.close.values; iid=m.instrument_id.values
ts=m.index.values.astype('datetime64[s]').astype('int64')
idx=np.flatnonzero(ev.values); idx=idx[idx+1<len(m)]
d=np.sign(body.values[idx]); ent=o[idx+1]
E=pd.DataFrame({'td':m.td.values[idx],'hm':m.hm.values[idx],'d':d},index=m.index[idx])
for h in (15,60,240):
    # выход: close последнего бара с временем <= вход + h мин (searchsorted по времени)
    j=np.searchsorted(ts,ts[idx+1]+h*60,side='right')-1
    ok=(j>idx+1)&(iid[np.minimum(j,len(m)-1)]==iid[idx+1])&(ts[np.minimum(j,len(m)-1)]-ts[idx+1]>=h*60*0.5)
    r=np.where(ok,d*np.log(c[np.minimum(j,len(m)-1)]/ent)*1e4,np.nan)
    E[f'r{h}']=r
E['tick_bp']=0.001/ent*1e4
def st(x,name):
    out=[name.ljust(34)]
    for h in (15,60,240):
        for a,b in (('2010','2017'),('2018','2026')):
            y=x.loc[a:b,['td',f'r{h}']].dropna()
            g=y.groupby('td')[f'r{h}'].mean()
            t=g.mean()/g.std()*np.sqrt(len(g)) if len(g)>5 else np.nan
            out.append(f"h{h} {a[2:]}-{b[2:]}: n={len(y)} {y[f'r{h}'].mean():+.1f}bp t={t:+.1f}")
    print(' | '.join(out))
print('событий',len(E),'дней',E.td.nunique(),'медиана тика bp',E.tick_bp.median().round(1))
ex=~(((E.hm>=630)&(E.hm<=635))|((E.hm>=865)&(E.hm<=875)))
rth=(E.hm>=540)&(E.hm<870)
st(E,'все'); st(E[ex],'без 10:30-35 и 14:25-35 ET'); st(E[rth&ex],'RTH (без EIA/сеттл минут)'); st(E[~rth],'вне RTH')
E.to_pickle('/home/ubuntu/research/competitor/hq_events.pkl')
