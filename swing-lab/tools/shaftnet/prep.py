"""Pose + Personenmaske je Foto; speichert Ausschnitt (400 px) um die Hände."""
import sys,os,glob,json,cv2,numpy as np,multiprocessing as mp
S=''  # alle Skripte laufen im Arbeitsordner (siehe README)

CR=400; HALF=0.82
def work(paths):
    import mediapipe as m
    from mediapipe.tasks.python import BaseOptions, vision
    o=vision.PoseLandmarkerOptions(base_options=BaseOptions(model_asset_path=os.environ['POSE_MODEL']),running_mode=vision.RunningMode.IMAGE,num_poses=3,output_segmentation_masks=True,min_pose_detection_confidence=.5)
    d=vision.PoseLandmarker.create_from_options(o); out=[]
    for p in paths:
        im=cv2.imread(p)
        if im is None: continue
        k0=min(1,1024/max(im.shape[:2])); im=cv2.resize(im,None,fx=k0,fy=k0,interpolation=cv2.INTER_AREA) if k0<1 else im
        H,W=im.shape[:2]
        r=d.detect(m.Image(image_format=m.ImageFormat.SRGB,data=cv2.cvtColor(im,cv2.COLOR_BGR2RGB)))
        for k,l in enumerate(r.pose_landmarks or []):
            P=np.array([[q.x*W,q.y*H] for q in l]); V=np.array([q.visibility for q in l])
            torso=np.linalg.norm((P[11]+P[12])/2-(P[23]+P[24])/2)
            legs=max(np.linalg.norm(P[a]-P[b])+np.linalg.norm(P[b]-P[c]) for a,b,c in((23,25,27),(24,26,28)))
            body=max(torso*3.35, legs/0.491 if min(V[25],V[27],V[26],V[28])>.4 else 0)
            if body<150 or V[[11,12]].min()<.5: continue
            wr=np.linalg.norm(P[15]-P[16])/torso; hv=V[[15,16]].max()
            if hv<.4: continue
            w=np.clip(V[[15,16,19,20]],.05,1)**2; hands=(P[[15,16,19,20]]*w[:,None]).sum(0)/w.sum()
            hb=HALF*body; sc=CR/(2*hb)
            M=np.array([[sc,0,CR/2-sc*hands[0]],[0,sc,CR/2-sc*hands[1]]])
            n=f"{os.path.basename(p)[:-4]}_{k}"
            cv2.imwrite(S+f'crop/{n}.jpg',cv2.warpAffine(im,M,(CR,CR),flags=cv2.INTER_AREA if sc<1 else cv2.INTER_LINEAR,borderMode=cv2.BORDER_REFLECT_101),[1,93])
            mk=r.segmentation_masks[k].numpy_view(); mk=mk[...,0] if mk.ndim==3 else mk
            cv2.imwrite(S+f'crop/{n}_m.png',cv2.warpAffine((mk*255).astype(np.uint8),M,(CR,CR)))
            Q=P@M[:,:2].T+M[:,2]
            out.append(dict(n=n,t=os.path.basename(p)[0],wr=float(wr),sc=float(sc),P=np.round(Q,1).tolist(),V=np.round(V,2).tolist()))
    return out
if __name__=='__main__':
    os.makedirs(S+'crop',exist_ok=True); ps=sorted(glob.glob(S+'oi/raw/*.jpg')); ch=[ps[i:i+100] for i in range(0,len(ps),100)]
    with mp.Pool(4) as po:
        res=[]
        for i,r in enumerate(po.imap_unordered(work,ch)): res+=r; print(i,len(ch),len(res),flush=True) if i%10==0 else 0
    json.dump(res,open(S+'crops.json','w')); print('total',len(res),'gefaltete Haende',sum(r['wr']<.45 for r in res if r['t']!='G'))
