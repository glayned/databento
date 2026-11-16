import pandas as pd, numpy as np
from base import *
R=pd.read_pickle('R.pkl'); c=R[R.clean].copy(); c['winter']=c.index.month.isin([11,12,1,2])
f=lambda x: f"n={len(x)} mean={x.mean():+.1f} t={x.mean()/x.std()*np.sqrt(len(x)):+.2f} win={(x>0).mean()*100:.0f}%"
print('Wed AM (09:00-10:25) по годам:',c[c.dow==2].groupby('yr').AM.mean().round(0).to_dict()); print('  зима:',f(c[(c.dow==2)&c.winter].AM.dropna()),'| не-зима:',f(c[(c.dow==2)&~c.winter].AM.dropna()))
print('зима EIA по сегментам: AM',f(c[c.winter&c.eia].AM),'| EIAw',f(c[c.winter&c.eia].EIAw),'| MID',f(c[c.winter&c.eia].MID))
s=pd.read_parquet(P1S,columns=['open','close','volume','instrument_id'])
et=s.index.tz_convert(NY); s['td']=et.normalize().tz_localize(None); s['sec']=et.hour*3600+et.minute*60+et.second
days=c.index[c.eia&(c.index>='2022-01-01')]; s=s[s.td.isin(days)&(s.sec>=37700)&(s.sec<=41400)]
T0=37800
def px(t):   # последняя цена до момента t (сек от полуночи ET), не старше 60с
    x=s[(s.sec<t)&(s.sec>=t-60)].groupby('td').close.last(); return x
P={t:px(T0+t) for t in (0,2,5,10,30,60,300,900,1800,3600)}
print('\n1s, EIA-дни 2022-26: n=',len(P[0]),'; |реакция| медиана bp: 2s=%.0f 5s=%.0f 10s=%.0f 30s=%.0f 60s=%.0f 5m=%.0f'%tuple((np.log(P[t]/P[0]).abs()*1e4).median() for t in (2,5,10,30,60,300)))
for a in (5,10,30,60):
    imp=np.log(P[a]/P[0])*1e4
    for b in (300,900,1800,3600):
        cont=(np.sign(imp)*np.log(P[b]/P[a])*1e4).dropna()
        big=cont[imp.abs()>=imp.abs().median()]
        print(f'  импульс 0->{a:2d}s, продолжение {a}s->{b//60:2d}m: {f(cont)} | крупные импульсы: {f(big)}')
