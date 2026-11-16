import sqlite3, pandas as pd, numpy as np
c=sqlite3.connect('file:/home/ubuntu/data/barchart/options_history.db?mode=ro',uri=True)
d=pd.read_sql("select symbol,date,futures_price fp,settle_price sp,price_basis pb,dte,net_gex gex,premium_flow_ratio pfr,timestamp ts from daily_metrics order by symbol,date",c)
f=pd.read_sql("select symbol,date,close,open_interest oi from futures_eod where open_interest>0 order by symbol,date",c)
f['nclose']=f.groupby('symbol').close.shift(-1); f['pclose']=f.groupby('symbol').close.shift(1); f['ndate']=f.groupby('symbol').date.shift(-1)
d['root']=d.symbol.str[:2]
d['pgex']=d.groupby('symbol').gex.shift(1); d['pdate']=d.groupby('symbol').date.shift(1)
x=d.merge(f,on=['symbol','date'],how='inner')
# предыдущая строка метрик должна быть предыдущим торговым днём
fd=f.groupby('symbol').date.shift(1); f['pdate_f']=fd
x=x.merge(f[['symbol','date','pdate_f']],on=['symbol','date'])
x=x[(x.pdate==x.pdate_f)&(x.dte>=5)].dropna(subset=['gex','pgex','nclose','pclose','fp'])
# front = минимальный dte>=5 на (root,date)
x=x.sort_values(['root','date','dte']).groupby(['root','date']).head(1).copy()
x['dgex']=x.gex-x.pgex; x['dz']=x.groupby('root').dgex.transform(lambda s:s/s.std())
x['retT']=np.log(x.close/x.pclose)*100; x['next']=np.log(x.nclose/x.close)*100
x['leak']=np.log(x.fp/x.close)*100; x['rest']=x.next-x.leak
x['lag_h']=(pd.to_datetime(x.ts)-pd.to_datetime(x.date)).dt.total_seconds()/3600
x.to_pickle('/home/ubuntu/research/opt_panel.pkl')
def ct(a,b,g=None):
    m=a.notna()&b.notna(); a=a[m]; b=b[m]; r=np.corrcoef(a,b)[0,1]; n=len(a)
    return f"r={r:+.2f} t={r*np.sqrt((n-2)/(1-r*r)):+.1f} n={n}"
def ols(y,X):
    X=np.column_stack([np.ones(len(y))]+X); b,*_=np.linalg.lstsq(X,y,rcond=None); e=y-X@b
    V=np.linalg.inv(X.T@X)@(X.T*e**2)@X@np.linalg.inv(X.T@X); return b,b/np.sqrt(np.diag(V))
def rep(y,name):
    print(f'\n== {name}: n={len(y)}, |leak| мед {y.leak.abs().median():.2f}%, sd leak {y.leak.std():.2f}%, sd next {y.next.std():.2f}%, corr(leak,next)={np.corrcoef(y.leak,y.next)[0,1]:+.2f}')
    print(' dGEX_z ~ retT          ',ct(y.dz,y.retT))
    print(' dGEX_z -> ret_next     ',ct(y.dz,y.next),'  <- то, что мерил агент')
    print(' dGEX_z -> leak         ',ct(y.dz,y.leak),'  (сеттл T -> момент записи)')
    print(' dGEX_z -> rest         ',ct(y.dz,y.rest),'  (момент записи -> сеттл T+1) = достижимая часть')
    b,t=ols(y.next.values,[y.dz.values,y.retT.values]); print(f' next ~ dz + retT:        b_dz={b[1]:+.2f}% t={t[1]:+.1f}')
    b,t=ols(y.next.values,[y.dz.values,y.retT.values,y.leak.values]); print(f' next ~ dz + retT + leak: b_dz={b[1]:+.2f}% t={t[1]:+.1f}; b_leak={b[3]:+.2f} t={t[3]:+.1f}')
    b,t=ols(y.rest.values,[y.dz.values,y.retT.values]); print(f' rest ~ dz + retT:        b_dz={b[1]:+.2f}% t={t[1]:+.1f}')
    b,t=ols(y.dz.values,[y.retT.values,y.leak.values]); print(f' dz ~ retT + leak:        b_retT={b[1]:+.2f} t={t[1]:+.1f}; b_leak={b[2]:+.2f} t={t[2]:+.1f}')
rep(x,'ПАНЕЛЬ 7 корней'); rep(x[x.root=='NG'],'NG'); rep(x[x.root!='NG'],'без NG')
rep(x[x.pb.isna()],'price_basis=None (до 18.09)'); rep(x[x.pb.notna()],"price_basis='settle' (с 21.09)")
rep(x[x.lag_h<30],'только строки с лагом 28 ч'); rep(x[x.lag_h>=30],'строки с лагом >=47 ч')
print(x.groupby('root').size().to_dict())
