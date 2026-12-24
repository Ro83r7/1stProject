import torch,torch.nn as nn,torch.nn.functional as F
def mk(v,d=8):
    n=max(d,int(v+d/2)//d*d); return n+d if n<.9*v else n
class CBR(nn.Module):
    """Keras-kompatibel: 'same'-Padding bei Stride 2 asymmetrisch."""
    def __init__(s,i,o,k=3,st=1,g=1,act=True):
        super().__init__(); s.st,s.k=st,k; s.c=nn.Conv2d(i,o,k,st,0 if st==2 else k//2,groups=g,bias=False); s.b=nn.BatchNorm2d(o,eps=1e-3,momentum=.01); s.a=act
    def forward(s,x):
        if s.st==2: x=F.pad(x,(0,1,0,1))
        x=s.b(s.c(x)); return F.relu6(x) if s.a else x
class IR(nn.Module):
    def __init__(s,i,o,st,e):
        super().__init__(); h=i*e; s.res=st==1 and i==o
        s.ex=CBR(i,h,1) if e!=1 else None; s.dw=CBR(h,h,3,st,h); s.pw=CBR(h,o,1,act=False)
    def forward(s,x):
        y=s.ex(x) if s.ex else x; y=s.pw(s.dw(y)); return x+y if s.res else y
class DS(nn.Module):
    def __init__(s,i,o): 
        super().__init__(); s.f=nn.Sequential(nn.Conv2d(i,i,3,1,1,groups=i,bias=False),nn.BatchNorm2d(i),nn.Conv2d(i,o,1,bias=False),nn.BatchNorm2d(o),nn.ReLU(True))
    def forward(s,x): return s.f(x)
class ShaftNet(nn.Module):
    """MobileNetV2(0.5)-Encoder + leichter U-Net-Decoder. Ausgabe Stride 4: Kopf, Griff-Austritt, Schaft (Logits)."""
    CFG=[(1,16,1,1),(6,24,2,2),(6,32,3,2),(6,64,4,2),(6,96,3,1),(6,160,3,2)]
    def __init__(s,a=.5):
        super().__init__(); c=mk(32*a); s.stem=CBR(3,c,3,2); bl=[];s.ends=[]
        for e,o,n,st in s.CFG:
            o=mk(o*a)
            for j in range(n): bl.append(IR(c,o,st if j==0 else 1,e)); c=o
        s.blocks=nn.ModuleList(bl)
        ch=[mk(x*a) for x in(16,24,32,96,160)]
        s.l=nn.ModuleList([nn.Conv2d(x,o,1) for x,o in zip(ch,(24,40,48,64,96))])
        s.ctx=nn.Sequential(DS(96,96),DS(96,96))
        s.u4=nn.Sequential(DS(96+64,64),DS(64,64)); s.u3=nn.Sequential(DS(64+48,56),DS(56,56)); s.u2=nn.Sequential(DS(56+40,48),DS(48,48))
        s.d1=nn.Sequential(nn.Conv2d(24,24,3,2,1,groups=24,bias=False),nn.Conv2d(24,24,1),nn.ReLU(True))
        s.out=nn.Sequential(DS(48+24,48),DS(48,48),nn.Conv2d(48,3,1)); nn.init.constant_(s.out[-1].bias,-3.)
    def forward(s,x):
        x=s.stem(x); f=[]
        for i,b in enumerate(s.blocks):
            x=b(x)
            if i in(0,2,5,12,15): f.append(x)
        f=[l(y) for l,y in zip(s.l,f)]
        up=lambda t:F.interpolate(t,scale_factor=2,mode='bilinear',align_corners=False)
        y=s.ctx(f[4]); y=s.u4(torch.cat([up(y),f[3]],1)); y=s.u3(torch.cat([up(y),f[2]],1)); y=s.u2(torch.cat([up(y),f[1]],1))
        return s.out(torch.cat([y,s.d1(f[0])],1))
def load_keras(net,path):
    import h5py,numpy as np
    h=h5py.File(path,'r'); W={}
    h.visititems(lambda n,o: W.__setitem__(n.split('/')[-2]+'/'+n.split('/')[-1].split(':')[0],np.array(o)) if hasattr(o,'shape') else None)
    def conv(m,name,dw=False):
        k=W[name+('/depthwise_kernel' if dw else '/kernel')]; k=k.transpose(2,3,0,1) if dw else k.transpose(3,2,0,1)
        assert tuple(k.shape)==tuple(m.weight.shape),(name,k.shape,m.weight.shape); m.weight.data=torch.tensor(k).float()
    def bn(m,name):
        for a,b in(('weight','gamma'),('bias','beta'),('running_mean','moving_mean'),('running_var','moving_variance')): getattr(m,a).data=torch.tensor(W[f'{name}/{b}']).float()
    conv(net.stem.c,'Conv1'); bn(net.stem.b,'bn_Conv1')
    for i,b in enumerate(net.blocks):
        p=f'mobl{i}_conv_{i}_'; q=f'bn{i}_conv_{i}_bn_'
        if b.ex: conv(b.ex.c,p+'expand'); bn(b.ex.b,q+'expand')
        conv(b.dw.c,p+'depthwise',True); bn(b.dw.b,q+'depthwise'); conv(b.pw.c,p+'project'); bn(b.pw.b,q+'project')
    return net
if __name__=='__main__':
    import time; n=ShaftNet(); print(sum(p.numel() for p in n.parameters())/1e6,'M')
    load_keras(n,'mnv2_05.h5'); x=torch.randn(16,3,320,320); t=time.time(); y=n(x); y.sum().backward(); print(y.shape,time.time()-t)
