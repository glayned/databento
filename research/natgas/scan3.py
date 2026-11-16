import pandas as pd, numpy as np
from base import *
pd.set_option('display.width',250)
m = load_1m(); R = pd.read_pickle('R.pkl')
m['tmin'] = np.where(m.hm>=1080, m.hm-1440, m.hm)
m = m.join(R[['clean','eia','dow','yr']], on='td'); m=m[m.clean==True]
m['b'] = (m.tmin//30)*30
x = m.groupby(['td','b'])['lr'].sum().unstack().fillna(0)*1e4
meta = R.loc[x.index]
def prof(mask):
    s=x[mask]; return s.mean(), s.mean()/s.std()*np.sqrt(len(s))
grp = {'nonEIA IS':(~meta.eia)&(meta.yr<=2023),'nonEIA OOS':(~meta.eia)&(meta.yr>=2024),'EIA IS':meta.eia&(meta.yr<=2023),'EIA OOS':meta.eia&(meta.yr>=2024)}
out={}
for k,mask in grp.items():
    mu,t=prof(mask.values); out[k]=mu.round(1).astype(str)+'('+t.round(1).astype(str)+')'
o=pd.DataFrame(out); o.index=[f'{int(b)//60%24:02d}:{int(b)%60:02d}' for b in o.index]
print('средняя доходность 30-мин бакета, bp (t); время ET начала бакета; n:',{k:int(v.sum()) for k,v in grp.items()})
print(o.to_string())
# carry: гэп на предыдущем ролле (новый контракт / старый) vs сумма RTH-доходностей за жизнь контракта
full = load_1m(); r = full[full.roll].copy(); prevc = full['close'].shift(1)[full.roll]
gap = (np.log(r['open']/prevc)*1e4).iloc[1:]
d = day_table(full); d['gap']=np.nan
gi = pd.Series(gap.values, index=r['instrument_id'].iloc[1:].values)
d['gap'] = d['iid'].map(gi[~gi.index.duplicated()])
Rc = R.join(d[['gap','iid']]); Rc=Rc[Rc.clean]
Rc['mon']=Rc.index.month
print('\nгэп ролла (контанго c2/c1 при экспирации, bp) квантили:',gap.quantile([.1,.25,.5,.75,.9]).round(0).to_dict())
Rc['gq']=pd.qcut(Rc.gap,4,labels=['Q1 бэквордация/плоско','Q2','Q3','Q4 крутое контанго'])
f=lambda s: pd.Series({'n':len(s),'gap':s.gap.mean(),'RTH':s.RTH.mean(),'RTH_t':s.RTH.mean()/s.RTH.std()*np.sqrt(len(s)),'ON':s.ON.mean(),'PM':s.PM.mean(),'ThuEIA_RTH':s[s.eia].RTH.mean(),'ThuEIA_n':s.eia.sum()})
print(Rc.groupby('gq',observed=True).apply(f).round(1).to_string())
print('\nто же, IS / OOS:')
for lab,s in [('IS',Rc[Rc.yr<=2023]),('OOS',Rc[Rc.yr>=2024])]: print(lab); print(s.groupby('gq',observed=True).apply(f).round(1).to_string())
print('\nпо месяцам (clean): RTH mean, EIA-дни RTH mean'); print(pd.DataFrame({'RTH':Rc.groupby('mon').RTH.mean(),'EIA_RTH':Rc[Rc.eia].groupby('mon').RTH.mean(),'gap':Rc.groupby('mon').gap.mean()}).round(0).T.to_string())
Rc.to_pickle('Rc.pkl')
