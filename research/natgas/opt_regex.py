"""Пересчёт GEX по сеттлу дня T из oi_history (Black-76, r=0)."""
import sqlite3, numpy as np, pandas as pd
from scipy.stats import norm
MULT={'NG':10000,'CL':1000,'GC':100,'SI':5000,'KC':375,'CC':10,'BT':5}
c=sqlite3.connect('file:/home/ubuntu/data/barchart/options_history.db?mode=ro',uri=True)
o=pd.read_sql("select symbol,date,strike k,option_type t,open_interest oi,premium p,gamma g,gamma_model gm,timestamp ts from oi_history where open_interest>0",c)
d=pd.read_sql("select symbol,date,futures_price fp,settle_price sp,dte,net_gex,price_basis pb,timestamp mts from daily_metrics",c)
f=pd.read_sql("select symbol,date,close from futures_eod where open_interest>0",c)
d=d.merge(f,on=['symbol','date'],how='inner')
o=o.merge(d[['symbol','date','close','fp','dte']],on=['symbol','date'],how='inner')
o=o[(o.dte>=1)&(o.p>0)].copy()
o['cp']=np.where(o.t=='Call',1.0,-1.0); F=o.close.values; K=o.k.values; T=o.dte.values/365.0; P=o.p.values; cp=o.cp.values
def price(s):
    sd=s*np.sqrt(T); d1=np.log(F/K)/sd+sd/2; d2=d1-sd
    return cp*(F*norm.cdf(cp*d1)-K*norm.cdf(cp*d2))
intr=np.maximum(cp*(F-K),0); ok=(P>intr+1e-6)&(P<np.where(cp>0,F,K))
lo=np.full(len(o),0.01); hi=np.full(len(o),5.0)
for _ in range(50):                                   # бисекция, векторно
    mid=(lo+hi)/2; up=price(mid)<P; lo=np.where(up,mid,lo); hi=np.where(up,hi,mid)
iv=np.where(ok&(hi<4.99)&(lo>0.011),(lo+hi)/2,np.nan)
sd=iv*np.sqrt(T); d1=np.log(F/K)/sd+sd/2
o['iv_s']=iv; o['g_s']=norm.pdf(d1)/(F*sd)            # гамма Black-76 по сеттлу (r=0)
o['root']=o.symbol.str[:2]; m=o.root.map(MULT)
o['gex_s']=(o.cp*o.g_s*o.oi*m*o.close**2*0.01).fillna(0)
o['gex_bc_fp']=o.cp*o.g*o.oi*m*o.fp**2*0.01            # гипотеза о старой формуле
o['gex_m']=(o.cp*o.gm*o.oi*m*o.close**2*0.01).fillna(0)
o['cov']=o.iv_s.notna()*o.oi
a=o.groupby(['symbol','date']).agg(gex_s=('gex_s','sum'),gex_bc_fp=('gex_bc_fp','sum'),gex_m=('gex_m','sum'),cov=('cov','sum'),oi=('oi','sum')).reset_index()
a['cov']=a['cov']/a.oi
x=d.merge(a,on=['symbol','date']); x['root']=x.symbol.str[:2]
x['lag_h']=(pd.to_datetime(x.mts)-pd.to_datetime(x.date)).dt.total_seconds()/3600
old=x[x.pb.isna()&x.net_gex.notna()]; new=x[x.pb.notna()&x.net_gex.notna()]
print('ДО 18.09: хранимый net_gex против Σ gamma(Barchart)·fp²: медиана отношения',(old.net_gex/old.gex_bc_fp).median().round(4),'corr',np.corrcoef(old.net_gex,old.gex_bc_fp)[0,1].round(4),'n',len(old))
print('С 21.09: хранимый против gex_m (gamma_model): corr',np.corrcoef(new.net_gex,new.gex_m)[0,1].round(4))
print('С 21.09: мой пересчёт gex_s против хранимого по корням (corr, медиана отношения, покрытие OI):')
for r,g in new.groupby('root'): print(' ',r,len(g),np.corrcoef(g.net_gex,g.gex_s)[0,1].round(3),(g.gex_s/g.net_gex).median().round(2),g['cov'].median().round(2))
print('ДО 18.09: мой пересчёт gex_s против хранимого (ожидаем расхождение из-за цены):')
for r,g in old.groupby('root'): print(' ',r,len(g),np.corrcoef(g.net_gex,g.gex_s)[0,1].round(3),g['cov'].median().round(2))
x.to_pickle('/home/ubuntu/research/opt_clean.pkl')
