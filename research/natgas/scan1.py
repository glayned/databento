import pandas as pd, numpy as np
from base import *
pd.set_option('display.width',240)
m = load_1m(); d = day_table(m)
m['tmin'] = np.where(m.hm>=1080, m.hm-1440, m.hm)   # минуты от полуночи ET торговой даты (вечер < 0)
g = m[['td','tmin','open','close','instrument_id']].reset_index(drop=True)
marks = {'h02':120,'h08':480,'h09':540,'h1025':625,'h1035':635,'h12':720,'h1430':870,'h17':1020}
px = pd.DataFrame(index=d.index)
f = g.groupby('td').head(1).set_index('td'); f = f[f.tmin<=-330]            # сессия реально открылась в 18:00-18:30
px['o18'] = f['open']; px['o18_i'] = f['instrument_id']
for k,t in marks.items():
    x = g[g.tmin<t].groupby('td').tail(1).set_index('td')                   # последний бар, закрывшийся до T
    px[k] = x['close']; px[k+'_i'] = x['instrument_id']
def seg(a,b):
    r = np.log(px[b]/px[a])*1e4
    r[px[a+'_i']!=px[b+'_i']] = np.nan                                      # сегмент пересёк ролл
    return r
S = {'ON1':('o18','h02'),'ON2':('h02','h08'),'PRE':('h08','h09'),'AM':('h09','h1025'),'EIAw':('h1025','h1035'),
     'MID':('h1035','h1430'),'RTH':('h09','h1430'),'PM':('h1430','h17'),'ON':('o18','h09')}
R = pd.DataFrame({k:seg(*v) for k,v in S.items()})
R['dow']=d.dow; R['clean']=d.d2roll>=4; R['yr']=R.index.year; R['d2roll']=d.d2roll
R.to_pickle('R.pkl'); px.to_pickle('px.pkl')
def cell(x):
    x=x.dropna(); return f"{x.mean():+6.1f}({x.mean()/x.std()*np.sqrt(len(x)):+.1f})"
days=['Mon','Tue','Wed','Thu','Fri']; cols=['ON1','ON2','PRE','AM','EIAw','MID','RTH','PM']
for lab,sub in [('CLEAN IS 2018-23',R[R.clean&(R.yr<=2023)]),('CLEAN OOS 2024-26',R[R.clean&(R.yr>=2024)]),('CLEAN all',R[R.clean]),('DIRTY all',R[~R.clean])]:
    print('\n===',lab,' mean bp (t)')
    rows=[{c:cell(sub[sub.dow==dw][c]) for c in cols}|{'n':(sub.dow==dw).sum()} for dw in range(5)]
    rows.append({c:cell(sub[c]) for c in cols}|{'n':len(sub)})
    print(pd.DataFrame(rows,index=days+['ALL']).to_string())
print('\n=== CLEAN по годам, mean bp: Thu short RTH | все дни RTH | все дни PM | все дни ON')
c=R[R.clean]; t=c[c.dow==3]
print(pd.DataFrame({'ThuShort':-t.groupby('yr').RTH.mean(),'n':t.groupby('yr').RTH.count(),'RTH_all':c.groupby('yr').RTH.mean(),'PM_all':c.groupby('yr').PM.mean(),'ON_all':c.groupby('yr').ON.mean()}).round(1).T.to_string())
