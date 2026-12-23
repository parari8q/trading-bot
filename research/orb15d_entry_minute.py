"""ORB 15 dyn.: wpływ założenia o kolejności ruchów w minucie wejścia (close = tylko zamknięcie, path = O→L→H→C / O→H→L→C). 23.12.2026"""
import sys; sys.path.insert(0, __import__('os').path.dirname(__file__))
import numpy as np, pandas as pd, cfd_polish as P
days=P.load(sys.argv[1] if len(sys.argv) > 1 else '/tmp/nas1m.parquet')
def run(d, sl, tg, mode):
    hi,lo=d["h5"][:3].max(),d["l5"][:3].min(); sc=d["o"][0]/P.REF; off=5*sc; up,dn=hi+off,lo-off; sd=sl*sc
    h,l,c,o=d["h"],d["l"],d["c"],d["o"]
    for m in range(15,150):
        u,w=h[m]>=up,l[m]<=dn
        if u and w: return None
        if u or w:
            dr=1 if u else -1; e=max(o[m],up) if u else min(o[m],dn); stop=e-dr*sd; tgt=e+dr*sd*tg/sl
            # minuta wejścia
            adverse = (l[m]<=stop) if dr>0 else (h[m]>=stop)
            fav = (h[m]>=tgt) if dr>0 else (l[m]<=tgt)
            if mode=='close': st = dr*(c[m]-stop)<=0; tg_hit = dr*(c[m]-tgt)>=0
            elif mode=='path':   # świeca rosnąca: O→L→H→C, spadająca: O→H→L→C
                bull = c[m]>=o[m]
                adverse_after = adverse and ((dr>0 and not bull) or (dr<0 and bull))
                st = adverse_after or dr*(c[m]-stop)<=0; tg_hit = (not st) and fav
            if st: ex=stop; j=m
            elif tg_hit: ex=tgt; j=m
            else:
                ex=None
                for j in range(m+1,P.SESSION):
                    if (dr>0 and l[j]<=stop) or (dr<0 and h[j]>=stop): ex=stop; break
                    if (dr>0 and h[j]>=tgt) or (dr<0 and l[j]<=tgt): ex=tgt; break
                if ex is None: ex=c[-1]; j=P.SESSION-1
            return (dr*(ex-e)-P.cost(e,m)-P.cost(ex,j))/sd
    return None
for mode in ('close','path'):
    for sl,tg in ((10,40),(15,15),(15,40),(20,40),(20,60),(30,60),(30,90)):
        for cp in (1.0,2.0):
            P.COST_PTS=cp
            rows=[(d["date"],run(d,sl,tg,mode)) for d in days]
            s=pd.Series([r for _,r in rows if r is not None],index=[t for t,r in rows if r is not None])
            t=s.mean()/(s.std()/np.sqrt(len(s))); yr=s.groupby(s.index.year).mean()
            print(mode, f"stop {sl} cel {tg} koszt {cp}: n={len(s)} {s.mean():+.3f}R t={t:+.2f} lat<0: {(yr<0).sum()}/8")
