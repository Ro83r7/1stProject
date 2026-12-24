import sys,torch,cv2,numpy as np
from model import *
class Wrap(nn.Module):
    def __init__(s,n): super().__init__(); s.n=n
    def forward(s,x): return torch.sigmoid(s.n(x))
n=ShaftNet(); n.load_state_dict(torch.load(sys.argv[1])); w=Wrap(n).eval(); x=torch.rand(1,3,320,320)*2-1
torch.onnx.export(w,x,sys.argv[2],input_names=['image'],output_names=['maps'],opset_version=13,dynamo=False,do_constant_folding=True)
d=cv2.dnn.readNetFromONNX(sys.argv[2]); d.setInput(x.numpy()); 
import time; t=time.time(); y=d.forward(); print('ms',(time.time()-t)*1000,'max diff',abs(y-w(x).detach().numpy()).max(),y.shape)
import os; print(os.path.getsize(sys.argv[2])/1e6,'MB')
