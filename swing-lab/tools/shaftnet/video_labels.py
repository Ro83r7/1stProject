"""video_labels.json + freie Flickr-Videos (YFCC100M, AWS Open Data) -> vid_tr.pkl, vid_va.pkl, vid_va2.pkl, real_tr2.pkl.

Lädt jedes Video einmal nach vid/raw/, schneidet die beschrifteten Bilder aus (400 px um die Hände) und mischt die
Trainingsbilder mit den Fotos aus labels.py (real_tr.pkl)."""
import json,os,pickle,urllib.request,cv2,numpy as np
from concurrent.futures import ThreadPoolExecutor
D=json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'video_labels.json'))); os.makedirs('vid/raw',exist_ok=True)
def load(kv):
    k,h=kv[0],kv[1]['file']; p=f'vid/raw/{k}.mp4'
    if not os.path.exists(p):
        b=urllib.request.urlopen(f'https://multimedia-commons.s3-us-west-2.amazonaws.com/data/videos/mp4/{h[:3]}/{h[3:6]}/{h}.mp4',timeout=120).read()
        open(p+'.t','wb').write(b); os.replace(p+'.t',p)
def cut(k):
    need={int(n.split('_')[1]):n for n in D['frames'] if n.split('_')[0]==k}; c=cv2.VideoCapture(f'vid/raw/{k}.mp4'); out={}
    for f in range(max(need)+1):
        ok,im=c.read()
        if not ok: break
        if f in need:
            s,x,y=D['frames'][need[f]]['M']; im=cv2.warpAffine(im,np.array([[s,0,x],[0,s,y]]),(400,400),flags=cv2.INTER_AREA if s<1 else cv2.INTER_CUBIC); out[need[f]]=cv2.imencode('.jpg',im,[1,95])[1].tobytes()
    return out
with ThreadPoolExecutor(4) as ex:
    list(ex.map(load,D['videos'].items())); J={n:b for o in ex.map(cut,D['videos']) for n,b in o.items()}
out=dict(train=[],val=[],val2=[])
for n,l in D['frames'].items():
    if n not in J: print('fehlt',n); continue
    h=np.array(l['head'],np.float32); ok=l['grip'] is not None; g=np.array(l['grip'] if ok else [200,200],np.float32)
    t=np.linspace(0,1,24)[:,None]; vis=np.ones(24,int) if ok else np.where(t[:,0]>.55,1,-1)   # Griff unklar: nur kopfnahe Hälfte zählt
    out[l['split']].append((J[n],dict(head=(h,1),grip=(g,1 if ok else -1),seg=((g*(1-t)+h*t).astype(np.float32),vis))))
for s,f in(('train','vid_tr'),('val','vid_va'),('val2','vid_va2')): pickle.dump(out[s],open(f+'.pkl','wb'))
if os.path.exists('real_tr.pkl'): pickle.dump(pickle.load(open('real_tr.pkl','rb'))+out['train'],open('real_tr2.pkl','wb'))
print({k:len(v) for k,v in out.items()})
