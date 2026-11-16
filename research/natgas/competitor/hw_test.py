import pandas as pd, numpy as np
m=pd.read_parquet('/home/ubuntu/data/databento2/v0_all_prep.parquet',columns=['close','open','instrument_id','td','hm']).sort_index()
et=m.index.tz_convert('America/New_York'); m['cd']=et.normalize().tz_localize(None); m['dow']=et.dayofweek
a=m[m.hm<840].groupby('cd').agg(c14=('close','last'),i14=('instrument_id','last'),dow=('dow','first'))   # последний бар до 14:00 ET
b=m[m.hm>=539].groupby('cd').agg(c9=('close','first'),i9=('instrument_id','first'),h9=('hm','first'))
b=b[b.h9<=545]
days=a.index.intersection(b.index).sort_values()
a=a.loc[days]; nx=pd.Series(days[1:],index=days[:-1])
r=pd.DataFrame({'dow':a.dow[:-1],'gap':(pd.DatetimeIndex(nx.values)-days[:-1]).days,'ret':np.log(b.c9.reindex(nx.values).values/a.c14[:-1].values)*1e4,'same':b.i9.reindex(nx.values).values==a.i14[:-1].values})
r=r[r.same]
W=r[(r.dow==4)&(r.gap==3)]; N=r[(r.dow<4)&(r.gap==1)]
def st(x,n):
    for p,q in (('2010','2017'),('2018','2026')):
        y=x.loc[p:q,'ret']; print(f"{n} {p}-{q}: n={len(y)} mean={y.mean():+.1f}bp t={y.mean()/y.std()*np.sqrt(len(y)):+.2f} sd={y.std():.0f} |r|>300: {(y.abs()>300).mean()*100:.1f}% p1={y.quantile(.01):.0f} p99={y.quantile(.99):.0f}")
st(W,'W пт14:00->пн09:00'); st(N,'N пн-чт 14:00->09:00')
# чистый гэп выходных: пт последний бар -> вс первый бар
g=m.groupby('td').agg(o=('open','first'),c=('close','last'),i0=('instrument_id','first'),i1=('instrument_id','last'))
g=g[g.index.dayofweek<5]; G=pd.DataFrame({'ret':np.log(g.o.shift(-1)/g.c)*1e4,'same':g.i0.shift(-1)==g.i1,'dow':g.index.dayofweek},index=g.index)
G=G[G.same]; st(G[G.dow==4],'G гэп выходных'); st(G[G.dow<4],'g гэп будни 17->18 ET')
