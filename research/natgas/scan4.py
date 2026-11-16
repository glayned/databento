import pandas as pd, numpy as np
from base import *
pd.set_option('display.width',250)
m = load_1m(); R = pd.read_pickle('R.pkl'); px=pd.read_pickle('px.pkl')
def ts(x):
    x=x.dropna(); return f"n={len(x):4d} mean={x.mean():+6.2f} t={x.mean()/x.std()*np.sqrt(len(x)):+.2f} win={(x>0).mean()*100:.0f}%"
print('цена NG по годам (медиана) и 1 тик ($0.001) в bp:'); p=px.h09.groupby(px.index.year).median(); print(pd.DataFrame({'px':p.round(2),'tick_bp':(0.001/p*1e4).round(1)}).T.to_string())
# (a) сеттл: поминутный профиль 14:15-15:10 на clean не-EIA днях
mm = m.join(R[['clean','eia','yr','dow']],on='td'); mm=mm[(mm.clean==True)]
w = mm[(mm.hm>=855)&(mm.hm<910)]
x = w.pivot_table(index='td',columns='hm',values='lr',aggfunc='sum').fillna(0)*1e4
meta=R.loc[x.index]
o=pd.DataFrame({k:x[msk.values].mean() for k,msk in {'IS':meta.yr<=2023,'OOS':meta.yr>=2024}.items()}).round(2)
o.index=[f'{h//60}:{h%60:02d}' for h in o.index]; print('\nпоминутно bp (все clean дни):'); print(o.T.to_string())
g = mm.reset_index(drop=True)
def at(t):
    s=g[g.hm<t].groupby('td').tail(1).set_index('td'); return s['close']
P={t:at(t) for t in (840,865,868,870,871,875,885,900,930,960)}
r=lambda a,b: np.log(P[b]/P[a])*1e4
S=pd.DataFrame({'pre':r(840,868),'win':r(868,870),'p1':r(870,871),'p5':r(870,875),'p15':r(870,885),'p30':r(870,900),'p60':r(870,930),'p90':r(870,960),'l15_30':r(885,900)}).join(R[['clean','eia','yr','dow']])
S=S[S.clean]
for lab,s in [('IS',S[S.yr<=2023]),('OOS',S[S.yr>=2024])]:
    print(f'\n{lab}: после сеттла (14:30 ET) long'); [print(f'   +{k:6s}',ts(s[k])) for k in ['p1','p5','p15','p30','p60','p90']]
    print('   условно: pre(14:00-14:28)<0 -> p30:',ts(s[s.pre<0].p30),'\n            pre>0 -> p30:',ts(s[s.pre>0].p30))
    print('   условно: win(14:28-14:30)<0 -> p30:',ts(s[s.win<0].p30),'\n            win>0 -> p30:',ts(s[s.win>0].p30))
    print('   по дням недели p30:',s.groupby('dow').p30.mean().round(1).to_dict())
print('\np30 по годам:',S.groupby('yr').p30.mean().round(1).to_dict())
# (b) EIA short: нормировка на волу, зима/лето, IS/OOS; сетка входов/выходов (робастность, не оптимизация)
E=R[R.clean&R.eia].copy(); vol=R.RTH.rolling(60,min_periods=30).std().shift(1); E['z']=E.RTH/vol.loc[E.index]; E['winter']=E.index.month.isin([11,12,1,2])
print('\nEIA-дни short RTH, vol-норм. z (mean z, t):')
for a in ('IS','OOS'):
    for wn in (True,False):
        s=E[((E.yr<=2023) if a=='IS' else (E.yr>=2024))&(E.winter==wn)]; print(f"  {a} {'зима' if wn else 'не-зима'}: bp {ts(-s.RTH)} | z {ts(-s.z)}")
print('  по годам z short:',(-E.groupby('yr').z.mean()).round(2).to_dict())
ent={'09:00':540,'10:00':600,'10:25':625,'10:35':635,'11:00':660}; ex={'12:00':720,'14:00':840,'14:28':868,'15:00':900,'17:00':1020}
Q={t:at(t) for t in set(ent.values())|set(ex.values())}
rows={}
for en,a in ent.items():
    rows[en]={}
    for xn,b in ex.items():
        v=(-(np.log(Q[b]/Q[a])*1e4)).reindex(E.index).dropna(); rows[en][xn]=f"{v.mean():+5.1f}({v.mean()/v.std()*np.sqrt(len(v)):+.1f})"
print('\nEIA-day short, вход(строка ET) x выход(столбец ET), bp брутто (t), n=%d:'%len(E)); print(pd.DataFrame(rows).T.to_string())
