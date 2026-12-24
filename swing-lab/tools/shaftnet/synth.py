"""Synthetische Schläger auf echte Fotos rendern (Maßstab: Ausschnitt 400 px = 2*0,82 Körperhöhen)."""
import cv2,numpy as np,math
CR=400; BODY=CR/(2*.82); IN=320; ST=4; OUT=IN//ST
CM=BODY/178.0
def _col(r,kind):
    if kind=='dark': b=r.uniform(5,70); return np.clip(b+r.normal(0,8,3),0,255)
    if kind=='steel': b=r.uniform(110,235); return np.clip(b+r.normal(0,8,3),0,255)
    return r.uniform(20,235,3)
def head_poly(r,typ,sc):
    """Punkte (cm) im Schaft-Koordinatensystem: u = weiter in Schaftrichtung, v = quer; Ursprung = Hosel."""
    a=np.linspace(0,2*np.pi,24,endpoint=False)
    if typ=='wood':
        L,W=r.uniform(8,12.5),r.uniform(4,11); p=np.stack([np.cos(a)*W/2,np.sin(a)*L/2],1); p[:,0]*=np.where(p[:,0]>0,1,r.uniform(.7,1))
        c=np.array([r.uniform(.2,.5)*W,r.uniform(.25,.5)*L])
    else:
        L,W=r.uniform(6.5,8.5),r.uniform(1.2,5.5); p=np.array([[-W*.35,0],[W*.45,0],[W*.55,L*.6],[W*.5,L],[-W*.4,L*.95],[-W*.55,L*.6]],float); p[:,0]+=W*.2; c=np.array([0,0.])
    p=p+c; 
    if r.random()<.5: p[:,1]*=-1
    # perspektivische Stauchung quer + leichte Drehung ggü. Schaft
    p[:,1]*=r.uniform(.45,1); t=r.normal(0,.35); R=np.array([[math.cos(t),-math.sin(t)],[math.sin(t),math.cos(t)]]); return p@R.T*sc
def render(r,shape,G,th,ell,start,cm,spec,sweep,n,up=3):
    """RGBA-Schläger; Kopf-Mittelpunkt bei mittlerer Drehung zurückgeben."""
    H,W=shape; acc=np.zeros((H,W,4),np.float32); headc=None; hosel=None
    for k in range(n):
        dt=(k/(n-1)-.5)*sweep if n>1 else 0.
        im=np.zeros((H*up//1,W*up//1,3),np.uint8) if False else None
        cv=np.zeros((H,W,4),np.float32); t=th+dt; d=np.array([math.cos(t),math.sin(t)]); q=np.array([-d[1],d[0]])
        s=np.linspace(start,ell,14); bend=spec['bend']*(s/ell)**2*ell
        pts=G+s[:,None]*d+bend[:,None]*q; F=16
        def line(c,w,a,b,al=1.):
            m=np.zeros((H,W),np.uint8); P=np.round(pts[a:b]*F*2).astype(np.int32)
            m2=np.zeros((H*2,W*2),np.uint8); cv2.polylines(m2,[P],False,255,max(1,int(round(w*2))),cv2.LINE_AA,4)
            m=cv2.resize(m2,(W,H),interpolation=cv2.INTER_AREA).astype(np.float32)/255
            if w*2<1: m*=w*2
            m=(m*al)[...,None]; cv[...,:3]=cv[...,:3]*(1-m)+c*m; cv[...,3:]=cv[...,3:]*(1-m)+m
        line(spec['c1'],spec['w'],0,14); 
        if spec['seg'] is not None: a,b=spec['seg']; line(spec['c2'],spec['w']*.9,a,b)
        gl=int(np.searchsorted(s,start+spec['grip']*cm)); 
        if gl>=2: line(spec['cg'],spec['w']*1.7,0,gl)
        hs=pts[-1]; dd=pts[-1]-pts[-2]; dd/=max(1e-6,np.linalg.norm(dd)); qq=np.array([-dd[1],dd[0]])
        P=hs+spec['hp'][:,:1]*dd+spec['hp'][:,1:]*qq
        m2=np.zeros((H*2,W*2),np.uint8); cv2.fillPoly(m2,[np.round(P*F*2).astype(np.int32)],255,cv2.LINE_AA,4)
        m=(cv2.resize(m2,(W,H),interpolation=cv2.INTER_AREA).astype(np.float32)/255)[...,None]
        yy=(np.arange(H)[:,None]-P[:,1].mean())/(np.ptp(P[:,1])+1); xx=(np.arange(W)[None]-P[:,0].mean())/(np.ptp(P[:,0])+1)
        sh=np.clip(1+spec['sh'][0]*xx+spec['sh'][1]*yy,.3,2.2)[...,None]
        cv[...,:3]=cv[...,:3]*(1-m)+np.clip(spec['ch']*sh,0,255)*m; cv[...,3:]=cv[...,3:]*(1-m)+m
        if spec['hl'] is not None:
            c=P.mean(0)+spec['hl'][:2]*np.ptp(P,0)*.35; mm=np.zeros((H,W),np.float32); cv2.circle(mm,tuple(np.round(c).astype(int).tolist()),max(1,int(spec['hl'][2]*cm)),1.,-1); mm=cv2.GaussianBlur(mm,(3,3),0)[...,None]*spec['hl'][3]
            cv[...,:3]=cv[...,:3]*(1-mm)+245*mm*cv[...,3:]
        acc+=cv; 
        if k==n//2: headc=P.mean(0); hosel=hs.copy(); mid=pts.copy()
    acc/=n; return acc,headc,hosel,mid
def sample(r,img,mask,P,V,wr,noclub=.06):
    """-> Bild (400), Label-Dict in 400er-Koordinaten"""
    H=W=CR; im=img.astype(np.float32); cm=CM*r.uniform(.8,1.2)
    w=15 if (r.random()<.5) else 16
    if V[w]<.4: w=31-w
    f=P[w+4]+0*P[w]; hand=(P[w]+f)/2; 
    if wr<.5 and min(V[15],V[16])>.4: hand=(P[15]+P[16]+P[19]+P[20])/4
    if not(5<hand[0]<W-5 and 5<hand[1]<H-5): hand=np.array([CR/2,CR/2])+r.normal(0,15,2)
    lab=dict(head=None,grip=None,seg=None)
    # Ablenker-Linien
    for _ in range(r.integers(0,3) if r.random()<.35 else 0):
        a=r.uniform(0,CR,2); b=a+r.normal(0,140,2); c=_col(r,r.choice(['dark','steel','any'])); 
        cv2.line(im,tuple(a.astype(int).tolist()),tuple(b.astype(int).tolist()),c.tolist(),int(r.integers(1,4)),cv2.LINE_AA)
    if r.random()>noclub:
        wood=r.random()<.55; full=r.uniform(95,116) if wood else r.uniform(80,96)
        u=r.random(); fs=r.uniform(.75,1.05) if u<.55 else (r.uniform(.35,.75) if u<.8 else r.uniform(.06,.35))
        ell=max(6*cm,full*cm*fs); th=r.uniform(-math.pi,math.pi); start=min(ell*.6,r.uniform(3,11)*cm)
        kind=r.choice(['dark','steel','any'],p=[.5,.38,.12]); wpx=max(.55,r.uniform(.8,1.7)*cm*r.uniform(.8,1.25))
        hk=r.choice(['dark','steel','any'],p=[.62,.26,.12]) if wood else r.choice(['dark','steel'],p=[.35,.65])
        spec=dict(c1=_col(r,kind),c2=_col(r,r.choice(['dark','steel','any'])),cg=_col(r,'dark' if r.random()<.85 else 'any'),ch=_col(r,hk),w=wpx,
          seg=None if r.random()<.5 else sorted(r.choice(14,2,replace=False)+np.array([0,1])),grip=r.uniform(0,16) if r.random()<.6 else 0,
          bend=r.normal(0,.02),hp=head_poly(r,'wood' if wood else 'iron',cm),sh=r.normal(0,.5,2),hl=None if r.random()<.5 else [*r.normal(0,.6,2),r.uniform(.6,2),r.uniform(.4,1)])
        sw=0 if r.random()<.45 else r.uniform(0,.30); n=1 if sw<.01 else int(np.clip(sw*ell/1.5,3,17))
        e=np.array([hand+(ell+16*cm)*np.array([math.cos(th+q),math.sin(th+q)]) for q in(-sw/2,0,sw/2)]+[hand]); m_=14*cm+4
        x0,y0=np.floor(np.maximum(e.min(0)-m_,0)).astype(int); x1,y1=np.ceil(np.minimum(e.max(0)+m_,CR)).astype(int); o_=np.array([x0,y0],float)
        rr,headc,hosel,mid=render(r,(y1-y0,x1-x0),hand-o_,th,ell,start,cm,spec,sw,n); headc=headc+o_; mid=mid+o_
        rg=np.zeros((H,W,4),np.float32); rg[y0:y1,x0:x1]=rr
        al=rg[...,3:]; vis=np.ones((H,W),np.float32)
        if r.random()<.4:   # hinter dem Körper
            vis=1-cv2.GaussianBlur(mask,(3,3),0).astype(np.float32)/255
        if r.random()<.3 : # Hand/Unterarm liegt vor dem Schaft
            for a,b in((13,15),(14,16),(15,19),(16,20)):
                m=np.zeros((H,W),np.uint8); cv2.line(m,tuple(P[a].astype(int).tolist()),tuple(P[b].astype(int).tolist()),255,max(2,int(8*cm))); vis=vis*(1-(m>0)*(mask>120))
        amb=np.clip(r.normal(1,.12),.7,1.25); v=vis[...,None]
        im=im*(1-al*v)+np.clip(rg[...,:3]*amb,0,255)*v
        def at(p):
            x,y=int(round(p[0])),int(round(p[1])); 
            if not(3<=x<W-3 and 3<=y<H-3): return 0.
            q=vis[y-3:y+4,x-3:x+4]; return float(q.mean())
        hin=at(headc)
        lab['head']=(headc,1. if hin>.5 else (0. if hin<.15 else -1.)); 
        sv=np.array([at(p) for p in mid]); lab['seg']=(mid,sv); lab['grip']=(mid[0],1. if sv[0]>.5 else (0. if sv[0]<.15 else -1.))
    return np.clip(im,0,255).astype(np.uint8),lab
def targets(lab):
    """Heatmaps (80x80) nach geometrischer Augmentierung; Punkte in 320er-Koordinaten."""
    yy,xx=np.mgrid[0:OUT,0:OUT].astype(np.float32); T=np.zeros((3,OUT,OUT),np.float32); Wt=np.ones((3,OUT,OUT),np.float32)
    def g(p,s): x,y=p[0]/ST-.5,p[1]/ST-.5; return np.exp(-((xx-x)**2+(yy-y)**2)/(2*s*s))
    for i,k in((0,'head'),(1,'grip')):
        if lab[k] is None: continue
        p,v=lab[k]
        if v==1: T[i]=np.maximum(T[i],g(p,1.5))
        elif v<0: Wt[i][g(p,3.)>.1]=0
    if lab['seg'] is not None:
        pts,sv=lab['seg']
        for a,b,va,vb in zip(pts[:-1],pts[1:],sv[:-1],sv[1:]):
            A,B=a/ST-.5,b/ST-.5; d=B-A; L2=max(1e-6,float(d@d)); t=np.clip(((xx-A[0])*d[0]+(yy-A[1])*d[1])/L2,0,1)
            D=(xx-A[0]-t*d[0])**2+(yy-A[1]-t*d[1])**2; h=np.exp(-D/(2*.8**2))
            if min(va,vb)>.5: T[2]=np.maximum(T[2],h)
            elif max(va,vb)>.15: Wt[2][h>.1]=0
    return T,Wt
def augment(r,img,lab):
    """Drehen/Skalieren/Spiegeln/Farbe/Unschärfe/JPEG -> 320er Eingabe"""
    s=IN/CR*r.uniform(.82,1.25); a=r.normal(0,8)*math.pi/180; fl=-1 if r.random()<.5 else 1; sh=r.normal(0,14,2)
    A=np.array([[math.cos(a)*fl,-math.sin(a)],[math.sin(a)*fl,math.cos(a)]])*s; t=np.array([IN/2,IN/2])+sh-A@np.array([CR/2,CR/2]); M=np.hstack([A,t[:,None]])
    im=cv2.warpAffine(img,M,(IN,IN),flags=cv2.INTER_AREA,borderMode=cv2.BORDER_REFLECT_101 if r.random()<.5 else cv2.BORDER_CONSTANT)
    f=lambda p:np.asarray(p)@A.T+t; ins=lambda p:-2<p[0]<IN+2 and -2<p[1]<IN+2
    L=dict(head=None,grip=None,seg=None)
    for k in('head','grip'):
        if lab[k] is not None and ins(f(lab[k][0])): L[k]=(f(lab[k][0]),lab[k][1])
    if lab['seg'] is not None: L['seg']=(f(lab['seg'][0]),lab['seg'][1])
    x=im.astype(np.float32)
    x=(x-128)*r.uniform(.7,1.3)+128+r.normal(0,16)
    x*=r.uniform(.93,1.07,3); 
    if r.random()<.25: g=x.mean(2,keepdims=True); x=g+(x-g)*r.uniform(0,.8)
    u=r.random()
    if u<.25: x=cv2.GaussianBlur(x,(0,0),r.uniform(.4,1.3))
    elif u<.4: k=r.uniform(.35,.8); x=cv2.resize(cv2.resize(x,None,fx=k,fy=k,interpolation=cv2.INTER_AREA),(IN,IN))
    if r.random()<.4: x+=r.normal(0,r.uniform(1,8),x.shape)
    x=np.clip(x,0,255).astype(np.uint8)
    if r.random()<.5: x=cv2.imdecode(cv2.imencode('.jpg',x,[1,int(r.integers(35,92))])[1],1)
    return x,L
