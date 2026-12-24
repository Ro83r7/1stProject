import json,cv2,numpy as np,csv,os,sys,multiprocessing as mp,pickle
from synth import *
cv2.setNumThreads(1)
golf={r[0] for r in csv.reader(open('oi/golf_val.csv'))}|{r[0] for r in csv.reader(open('oi/golf_test.csv'))}
C=[c for c in json.load(open('crops.json')) if c['t']=='G' and c['n'].split('_')[1] not in golf and not c['wr']<.18]
def job(a):
    k,n=a; r=np.random.default_rng(1000+k); out=[]
    for i in range(n):
        c=C[r.integers(len(C))]; im=cv2.imread(f"crop/{c['n']}.jpg"); mk=cv2.imread(f"crop/{c['n']}_m.png",0)
        try: x,l=sample(r,im,mk,np.array(c['P']),np.array(c['V']),c['wr'])
        except Exception as e: continue
        out.append((cv2.imencode('.jpg',x,[1,93])[1].tobytes(),l))
    pickle.dump(out,open(f'syn/{k:04d}.pkl','wb')); return len(out)
if __name__=='__main__':
    os.makedirs('syn',exist_ok=True); N=int(sys.argv[1]); 
    with mp.Pool(4) as p: print(len(C),sum(p.imap_unordered(job,[(k,200) for k in range(N)])))
