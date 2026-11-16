import pandas as pd, numpy as np
from base import *
pd.set_option('display.width',240)
m = load_1m(); R = pd.read_pickle('R.pkl')
# детектор EIA: всплеск объёма в баре 10:30 ET относительно медианы баров 10:00-10:29
a = m[(m.hm>=600)&(m.hm<630)].groupby('td')['volume'].median()
for hm,name in [(630,'s1030'),(720,'s1200'),(780,'s1300')]:
    R[name] = m[m.hm==hm].groupby('td')['volume'].sum()/a
R['eia'] = R.s1030>=4
print('доля дней со всплеском 10:30 (>=4x) по дням недели (clean):'); print(R[R.clean].groupby('dow').eia.agg(['mean','sum','count']).round(3).T.to_string())
print('квантили s1030 Thu:',R[R.dow==3].s1030.quantile([.05,.1,.25,.5,.75]).round(1).to_dict(),'| не-Thu:',R[R.dow!=3].s1030.quantile([.5,.9,.95,.99]).round(1).to_dict())
def ts(x):
    x=x.dropna(); return f"n={len(x):4d} mean={x.mean():+6.1f} t={x.mean()/x.std()*np.sqrt(len(x)):+.2f} win={(x>0).mean()*100:.0f}%"
c=R[R.clean]
for lab,s in [('Thu & EIA 10:30',c[(c.dow==3)&c.eia]),('Thu & нет EIA',c[(c.dow==3)&~c.eia]),('не-Thu & EIA 10:30',c[(c.dow!=3)&c.eia]),('не-Thu, не EIA',c[(c.dow!=3)&~c.eia])]:
    print(f'\n{lab}');  [print(f'  {k:5s}',ts(s[k])) for k in ['AM','EIAw','MID','RTH','PM']]
# B. пост-EIA дрейф: знак реакции 10:25->10:35 -> MID (10:35->14:30)
e=c[c.eia].copy()
print('\n=== EIA-дни (clean): MID по знаку и размеру реакции EIAw')
e['q']=pd.qcut(e.EIAw,5,labels=False)
print(e.groupby('q').agg(n=('MID','size'),eiaw=('EIAw','mean'),mid=('MID','mean'),mid_t=('MID',lambda x:x.mean()/x.std()*np.sqrt(len(x))),pm=('PM','mean')).round(1).to_string())
print('corr(EIAw,MID)=%.3f  corr(AM,EIAw)=%.3f corr(AM,MID)=%.3f'%(e.EIAw.corr(e.MID),e.AM.corr(e.EIAw),e.AM.corr(e.MID)))
for lab,s in [('IS',e[e.yr<=2023]),('OOS',e[e.yr>=2024])]:
    print(lab,'EIAw<0 -> MID:',ts(s[s.EIAw<0].MID),'| EIAw>0 -> MID:',ts(s[s.EIAw>0].MID))
# C. внутридневной моментум/реверс на всех чистых днях
print('\n=== все clean дни: корреляции сегментов'); print(c[['ON','AM','MID','PM']].corr(method='spearman').round(3).to_string())
c2=c.copy(); c2['prevRTH']=R.RTH.shift(1); c2['prevPM']=R.PM.shift(1)
for a_,b_ in [('ON','RTH'),('AM','MID'),('prevRTH','RTH'),('prevRTH','ON'),('RTH','PM')]:
    for lab,s in [('IS',c2[c2.yr<=2023]),('OOS',c2[c2.yr>=2024])]:
        x=(np.sign(s[a_])*s[b_]).dropna(); print(f'sign({a_})*{b_} {lab}: n={len(x)} mean={x.mean():+.1f} t={x.mean()/x.std()*np.sqrt(len(x)):+.2f}')
R.to_pickle('R.pkl')
