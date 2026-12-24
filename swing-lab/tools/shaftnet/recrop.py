"""Echte Golferfotos ohne Randspiegelung neu ausschneiden (gleiche Transformation wie prep.py)."""
import json,cv2,numpy as np,os,multiprocessing as mp
CR=400
S=''  # alle Skripte laufen im Arbeitsordner (siehe README)

C={c['n']:c for c in json.load(open(S+'crops.json'))}
def w(n):
    c=C[n]; b=n.rsplit('_',1)[0]; im=cv2.imread(S+f'oi/raw/{b}.jpg'); k0=min(1,1024/max(im.shape[:2])); im=cv2.resize(im,None,fx=k0,fy=k0,interpolation=cv2.INTER_AREA) if k0<1 else im
    P=np.array(c['P']); V=np.array(c['V']); sc=c['sc']
    # Rueckrechnung: Haende liegen in der Ausschnittmitte -> Verschiebung ueber erneute Suche (Template)
    old=cv2.imread(S+f'crop/{n}.jpg'); g=cv2.resize(im,None,fx=sc,fy=sc,interpolation=cv2.INTER_AREA); g=cv2.copyMakeBorder(g,CR//2,CR//2,CR//2,CR//2,cv2.BORDER_REFLECT_101)
    if g.shape[0]<CR or g.shape[1]<CR: return None
    r=cv2.matchTemplate(g,old,cv2.TM_CCOEFF_NORMED); _,v,_,(x,y)=cv2.minMaxLoc(r)
    if v<.95: return None
    b0=np.zeros((g.shape[0],g.shape[1]),np.uint8); b0[CR//2:-CR//2,CR//2:-CR//2]=1; q=g.copy(); q[b0==0]=0
    cv2.imwrite(S+f'real/{n}.jpg',q[y:y+CR,x:x+CR],[1,94]); return n
if __name__=='__main__':
    os.makedirs(S+'real',exist_ok=True); N=list(json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'real_labels.json'))))
    with mp.Pool(2) as p: ok=[n for n in p.map(w,N) if n]
    print(len(N),len(ok))
