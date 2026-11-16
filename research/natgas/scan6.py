import pandas as pd, numpy as np
from base import *
pd.set_option('display.width',250)
m = load_1m(); R = pd.read_pickle('R.pkl'); rng=np.random.default_rng(7)
f=lambda x: f"n={len(x)} mean={x.mean():+.1f} t={x.mean()/x.std()*np.sqrt(len(x)):+.2f} win={(x>0).mean()*100:.0f}%"
c=R[R.clean].copy(); c['winter']=c.index.month.isin([11,12,1,2])
# 1) перестановочный тест: зимние дни, случайные 128 "EIA"-дней
w=c[c.winter].RTH.dropna(); obs=c[c.winter&c.eia].RTH.mean(); k=int((c.winter&c.eia).sum())
sim=np.array([rng.choice(w.values,k,replace=False).mean() for _ in range(20000)])
print(f'перестановка (зима): obs={obs:.1f}bp, p(one-sided)={(sim<=obs).mean():.5f}, 1%-квантиль симуляции={np.quantile(sim,.01):.1f}')
# то же по всем дням: случайный "день недели"
a=c.RTH.dropna(); obs2=c[c.eia].RTH.mean(); k2=int(c.eia.sum()); sim2=np.array([rng.choice(a.values,k2,replace=False).mean() for _ in range(20000)])
print(f'перестановка (все clean): obs={obs2:.1f}bp, p={(sim2<=obs2).mean():.5f}')
# 2) сделки кандидата: short 09:00 -> 14:28 ET на EIA-днях, MAE/MFE по 1m, издержки
mm=m.join(R[['clean','eia']],on='td'); s=mm[(mm.clean==True)&(mm.eia==True)&(mm.hm>=539)&(mm.hm<868)]
g=s.groupby('td'); ent=g.close.first(); ext=g.close.last(); hi=g.high.max(); lo=g.low.min()
T=pd.DataFrame({'ent':ent,'ret':-np.log(ext/ent)*1e4,'mae':np.log(hi/ent)*1e4,'mfe':-np.log(lo/ent)*1e4,'pnl_usd':(ent-ext)*10000})
T['winter']=T.index.month.isin([11,12,1,2]); T['tick_bp']=0.001/T.ent*1e4; T['net3']=T.ret-3*T.tick_bp; T['yr']=T.index.year
for lab,t in [('ВСЕ EIA',T),('ЗИМА EIA',T[T.winter]),('НЕ-ЗИМА EIA',T[~T.winter])]:
    eq=t.net3.cumsum(); dd=(eq-eq.cummax()).min(); npy=len(t)/8.6
    print(f"\n{lab}: брутто {f(t.ret)} | нетто(3 тика) {f(t.net3)}")
    print(f"   $/контракт NYMEX брутто: mean={t.pnl_usd.mean():+.0f} median={t.pnl_usd.median():+.0f}; нетто(-$30)={t.pnl_usd.mean()-30:+.0f}; сделок/год={npy:.0f}; годовой Sharpe(по сделкам)={t.net3.mean()/t.net3.std()*np.sqrt(npy):.2f}")
    print(f"   худшая={t.net3.min():.0f}bp, 5%={t.net3.quantile(.05):.0f}, 95%={t.net3.quantile(.95):.0f}, maxDD={dd:.0f}bp; MAE медиана={t.mae.median():.0f} 90%={t.mae.quantile(.9):.0f} 99%={t.mae.quantile(.99):.0f}; skew={t.net3.skew():.2f}")
    top=t.net3.sort_values(ascending=False); print(f"   без 5 лучших сделок mean={top.iloc[5:].mean():+.1f}; без 5% лучших={top.iloc[int(len(t)*.05):].mean():+.1f}; медиана={t.net3.median():+.1f}")
# стоп-чувствительность (зима): стоп на X bp против — грубо по MAE (исполнение по стопу без проскальзывания)
W=T[T.winter]
for st in (100,150,200,300,500):
    r=np.where(W.mae>=st,-st,W.ret)-3*W.tick_bp; print(f'   зима, стоп {st}bp: mean={r.mean():+.1f} t={r.mean()/r.std()*np.sqrt(len(r)):+.2f} срабатываний={(W.mae>=st).mean()*100:.0f}%')
T.to_pickle('T.pkl')
# 3) объёмные всплески NYMEX 5m (аналог клаудов): направленный эффект?
b=m[['open','high','low','close','volume','td','hm','instrument_id']].copy(); b['slot']=b.hm//5
B=b.groupby(['td','slot']).agg(o=('open','first'),c=('close','last'),h=('high','max'),l=('low','min'),v=('volume','sum'),iid=('instrument_id','last'),t=('hm','first'))
B=B.join(R[['clean','eia','yr']],on='td'); B=B[B.clean==True]
med=B.v.unstack('slot').rolling(20,min_periods=10).median().shift(1).stack().rename('med'); B=B.join(med)
B['rv']=B.v/B.med; B['r']=np.log(B.c/B.o)*1e4
B=B.reset_index(); 
for h in (3,6,12): B[f'f{h}']=np.log(B.c.shift(-h)/B.c)*1e4; B.loc[(B.td.shift(-h)!=B.td),f'f{h}']=np.nan
rth=(B.t>=540)&(B.t<840)&~((B.t>=625)&(B.t<645)&(B.eia==True))
sig=B[rth&(B.rv>=4)&(B.med>0)].copy(); sig=sig[sig.td.ne(sig.td.shift())|(sig.index.to_series().diff()>6)]
rr=(sig.h-sig.l)/sig.c*1e4; sig['abs']=sig.r.abs()<rr*0.3
print(f'\nвсплески объёма 5m (>=4x медианы слота за 20д), RTH 09:00-14:00 ET, без окна EIA: n={len(sig)}')
for lab,s2 in [('IS',sig[sig.yr<=2023]),('OOS',sig[sig.yr>=2024])]:
    for h,nm in ((3,'15m'),(6,'30m'),(12,'60m')):
        x=(np.sign(s2.r)*s2[f'f{h}']).dropna(); y=s2[f'f{h}'].abs().dropna()
        print(f'  {lab} +{nm}: продолжение по знаку бара {f(x)} | |ход|={y.mean():.0f}bp vs фон {B[rth][f"f{h}"].abs().mean():.0f}bp')
