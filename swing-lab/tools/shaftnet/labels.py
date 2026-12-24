"""real_labels.json (von Hand geprüfte Griff-/Kopfpunkte) + real/*.jpg -> real_tr.pkl / real_va.pkl für train.py."""
import json,os,pickle,numpy as np
L=json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'real_labels.json'))); out=dict(train=[],val=[])
for n,l in L.items():
    p=f'real/{n}.jpg'
    if not os.path.exists(p): continue
    h=np.array(l['head'],np.float32); ok=l['grip'] is not None; g=np.array(l['grip'],np.float32) if ok else np.array([200.,200.],np.float32)
    t=np.linspace(0,1,24)[:,None]; vis=np.ones(24,int) if ok else np.where(t[:,0]>.55,1,-1)   # Griff verdeckt: nur kopfnahe Hälfte zählt
    out[l['split']].append((open(p,'rb').read(),dict(head=(h,1),grip=(g,1 if ok else -1),seg=((g*(1-t)+h*t).astype(np.float32),vis))))
pickle.dump(out['train'],open('real_tr.pkl','wb')); pickle.dump(out['val'],open('real_va.pkl','wb')); print({k:len(v) for k,v in out.items()})
