import pandas as pd, numpy as np
NY='America/New_York'; TICK=0.001
m=pd.read_parquet('/home/ubuntu/data/gdrive/Databento/ng_1s_2022_2026.parquet',columns=['instrument_id','high','low','close','volume']).sort_index()
assert not m.index.has_duplicates
et=m.index.tz_convert(NY)
td=(et+pd.Timedelta(hours=6)).normalize().tz_localize(None)
hm=(et.hour*60+et.minute).values
d=pd.DataFrame({'iid':m.instrument_id.values},index=td).groupby(level=0).iid.last()
d=d[d.index.dayofweek<5]
last=d.ne(d.shift(-1)).values; ix=np.arange(len(d))
d2=pd.Series(pd.Series(np.where(last,ix,np.nan)).bfill().values-ix,index=d.index)
clean=d2.reindex(td).fillna(-1).values>=4
v=m.volume.astype('float64')
v30=v.rolling('30s').sum().values; v1800=v.rolling('1800s').sum().values
lo30=m.low.rolling('30s').min().values; hi30=m.high.rolling('30s').max().values
c=m.close.values; hi=m.high.values; lo=m.low.values; iid=m.instrument_id.values
ts=m.index.values.astype('datetime64[s]').astype('int64')
avg=(v1800-v30)/59.0
big=(avg>0)&(v30>=5*avg)&clean
up=big&(c-lo30>=10*TICK-1e-9); dn=big&(hi30-c>=10*TICK-1e-9)
trig=np.flatnonzero(up|dn)
rows=[]; nxt=0; ntrig=0
for i in trig:
    if ts[i]<nxt: continue
    nxt=ts[i]+300; ntrig+=1
    s=1 if up[i] else -1
    e=np.searchsorted(ts,ts[i]+60,side='right')
    if s==1:
        ext=np.maximum.accumulate(hi[i:e]); hit=np.flatnonzero(ext-c[i:e]>=4*TICK-1e-9)
    else:
        ext=np.minimum.accumulate(lo[i:e]); hit=np.flatnonzero(c[i:e]-ext>=4*TICK-1e-9)
    if len(hit)==0: continue
    j=i+hit[0]; r={'ts':ts[j],'td':td[j],'hm':hm[j],'burst':s,'ent':c[j]}
    for h in (15,60,240):
        k=np.searchsorted(ts,ts[j]+h*60,side='right')-1
        ok=k>j and iid[k]==iid[j] and ts[k]-ts[j]>=h*30
        r[f'r{h}']=(-s*np.log(c[k]/c[j])*1e4) if ok else np.nan   # fade
    rows.append(r)
E=pd.DataFrame(rows); E.index=pd.to_datetime(E.ts,unit='s'); E['tb']=TICK/E.ent*1e4
E.to_pickle('/home/ubuntu/research/competitor/ha_events.pkl')
print('триггеров',ntrig,'входов',len(E),'дней',E.td.nunique(),'тик bp мед',E.tb.median().round(2),'всплесков вверх %',(E.burst==1).mean().round(2)*100)
def st(x,name):
    out=[name.ljust(8)]
    for h in (15,60,240):
        for a,b in (('2022','2023'),('2024','2026')):
            y=x.loc[a:b,['td',f'r{h}','tb']].dropna()
            g=(y[f'r{h}']-2*y.tb).groupby(y.td).mean()
            t=g.mean()/g.std()*np.sqrt(len(g)) if len(g)>5 else np.nan
            out.append(f"h{h} {a[2:]}-{b[2:]}: n={len(y)} gross {y[f'r{h}'].mean():+.1f} net2 {(y[f'r{h}']-2*y.tb).mean():+.1f}bp t={t:+.1f} win={(y[f'r{h}']>2*y.tb).mean()*100:.0f}%")
    print('\n   '.join(out))
rth=(E.hm>=540)&(E.hm<870)
st(E,'все'); st(E[rth],'RTH'); st(E[~rth],'вне RTH')
