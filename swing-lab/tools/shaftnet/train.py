import torch,cv2,numpy as np,pickle,glob,sys,time,copy,math,json,os
from model import *; from synth import *
import argparse; a=argparse.ArgumentParser(); a.add_argument('--it',type=int,default=2500); a.add_argument('--out'); a.add_argument('--init'); a.add_argument('--real'); a.add_argument('--preal',type=float,default=0.); a.add_argument('--lr',type=float,default=2e-3); a.add_argument('--rva',nargs='*',default=['real_va.pkl']); a=a.parse_args()
BS=16
class DSet(torch.utils.data.IterableDataset):
    def __init__(s,files,real): s.f=files; s.real=real
    def __iter__(s):
        cv2.setNumThreads(1); w=torch.utils.data.get_worker_info(); r=np.random.default_rng((w.id if w else 0)+int(time.time())); buf=[]; fi=0
        order=r.permutation(len(s.f))
        while True:
            while len(buf)<2400: buf+=pickle.load(open(s.f[order[fi%len(order)]],'rb')); fi+=1
            for _ in range(1500):
                if s.real and r.random()<a.preal: b,l=s.real[r.integers(len(s.real))]
                else: b,l=buf[r.integers(len(buf))]
                im=cv2.imdecode(np.frombuffer(b,np.uint8),1); x,L=augment(r,im,l); T,W=targets(L)
                yield x[...,::-1].transpose(2,0,1).copy(),T,W
            buf=buf[600:]
def loss_fn(y,T,W):
    p=torch.sigmoid(y).clamp(1e-4,1-1e-4); tot=0
    for i,wt in((0,1.),(1,.6)):
        q,t,w=p[:,i],T[:,i],W[:,i]; pos=(t>.97).float()*w; neg=(1-t)**4*w*(1-pos)
        tot=tot-wt*((pos*(1-q)**2*q.log()).sum()+(neg*q**2*(1-q).log()).sum())/(pos.sum()+1)
    q,t,w=p[:,2],T[:,2],W[:,2]; bce=-(t*q.log()*6+(1-t)*(1-q).log())*w; inter=(q*t*w).sum((1,2)); dice=1-(2*inter+1)/((q*q*w).sum((1,2))+(t*t*w).sum((1,2))+1)
    return tot+bce.mean()*4+dice.mean()
def peaks(y):
    p=torch.sigmoid(y); v,i=p.flatten(2).max(2); w=p.shape[-1]; return v,torch.stack([i%w,i//w],-1).float()
if __name__=='__main__':
    torch.set_num_threads(3); fs=sorted(glob.glob('syn/*.pkl')); val=fs[:1]; tr=fs[1:]
    real=pickle.load(open(a.real,'rb')) if a.real else None
    net=load_keras(ShaftNet(),'mnv2_05.h5')
    if a.init: net.load_state_dict(torch.load(a.init))
    net=net.to(memory_format=torch.channels_last); ema=copy.deepcopy(net)
    enc=[p for n,p in net.named_parameters() if n.startswith(('stem','blocks'))]; dec=[p for n,p in net.named_parameters() if not n.startswith(('stem','blocks'))]
    opt=torch.optim.AdamW([dict(params=enc,lr=a.lr*.4),dict(params=dec,lr=a.lr)],weight_decay=1e-2)
    f=lambda i:min(1,(i+1)/150)*(.5+.5*math.cos(math.pi*i/a.it))*.98+.02; sch=torch.optim.lr_scheduler.LambdaLR(opt,f)
    dl=iter(torch.utils.data.DataLoader(DSet(tr,real),batch_size=BS,num_workers=2,prefetch_factor=6))
    r=np.random.default_rng(0); V=[]
    for b,l in pickle.load(open(val[0],'rb'))[:192]:
        x,L=augment(r,cv2.imdecode(np.frombuffer(b,np.uint8),1),l); T,W=targets(L); V.append((x[...,::-1].transpose(2,0,1).copy(),T,W))
    RVS={}
    if a.real:
        for f in a.rva:
            RV=RVS[os.path.basename(f)]=[]
            for b,l in pickle.load(open(f,'rb')):
                im=cv2.imdecode(np.frombuffer(b,np.uint8),1); k=IN/CR; RV.append((cv2.resize(im,(IN,IN),interpolation=cv2.INTER_AREA)[...,::-1].transpose(2,0,1).copy(),l['head'][0]*k/ST-.5,l['grip'][0]*k/ST-.5,l['grip'][1]))
    nrm=lambda x:(x.float()/127.5-1).to(memory_format=torch.channels_last)
    t0=time.time(); run=0
    for i in range(a.it):
        x,T,W=next(dl); y=net(nrm(x)); L=loss_fn(y,T,W); opt.zero_grad(); L.backward(); torch.nn.utils.clip_grad_norm_(net.parameters(),5.); opt.step(); sch.step(); run=.98*run+.02*L.item() if i else L.item()
        d=min(.998,(i+1)/(i+20))
        with torch.no_grad():
            for (k,e),(k2,n) in zip(ema.state_dict().items(),net.state_dict().items()):
                e.copy_(e*d+n*(1-d)) if e.dtype.is_floating_point else e.copy_(n)
        if (i+1)%250==0:
            ema.eval(); ok=n=fa=nn_=0; g=0
            with torch.no_grad():
                for j in range(0,192,32):
                    xb=torch.tensor(np.stack([v[0] for v in V[j:j+32]])); Tb=torch.tensor(np.stack([v[1] for v in V[j:j+32]])); v,c=peaks(ema(nrm(xb))); m=Tb.flatten(2).max(2); tc=torch.stack([m[1]%OUT,m[1]//OUT],-1).float(); has=m[0]>.8
                    d_=(c-tc).norm(dim=-1); ok+=((d_[:,0]<3)&has[:,0]).sum().item(); n+=has[:,0].sum().item(); g+=((d_[:,1]<3)&has[:,1]).sum().item()
            print(f'{i+1} loss {run:.3f} Kopf<12px {ok/n:.2f} Griff {g/n:.2f} {time.time()-t0:.0f}s',flush=True); torch.save(ema.state_dict(),a.out.replace('.pt',f'_{i+1}.pt'))
            for nm,RV in RVS.items():
                with torch.no_grad(): _,c=peaks(ema(nrm(torch.tensor(np.stack([v[0] for v in RV])))))
                c=c.numpy(); dh=np.array([np.hypot(*(c[q,0]-RV[q][1])) for q in range(len(RV))])*ST; dg=np.array([np.hypot(*(c[q,1]-RV[q][2])) for q in range(len(RV)) if RV[q][3]==1])*ST
                print(f'   ECHT {nm} Kopf median {np.median(dh):.1f}px <12px {(dh<12).mean():.2f} | Griff median {np.median(dg):.1f} <12px {(dg<12).mean():.2f}',flush=True)
