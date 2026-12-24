/* Fit Lab – Netzwerk zuerst (neueste Version), Cache als Rückfall: ohne Netz sofort, bei sehr langsamem Netz nach 3,5 s. */
const C='fitlab-v6',WAIT=3500;
const CORE=['./','index.html','manifest.webmanifest','icon-192.png','apple-touch-icon.png'];
self.addEventListener('install',e=>{e.waitUntil(caches.open(C).then(c=>c.addAll(CORE.map(u=>new Request(u,{cache:'reload'})))).catch(()=>{}));self.skipWaiting()});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x.startsWith('fitlab-')&&x!==C).map(x=>caches.delete(x)))).then(()=>self.clients.claim()))});
const fromCache=async r=>(await caches.match(r,{ignoreSearch:true}))||(r.mode==='navigate'?caches.match('index.html'):undefined);
self.addEventListener('fetch',e=>{
  const r=e.request,u=new URL(r.url);
  if(r.method!=='GET'||u.origin!==location.origin)return;
  const net=fetch(r.mode==='navigate'?new Request(r.url,{cache:'no-cache',credentials:'same-origin'}):r).then(async res=>{if(res.ok&&!res.redirected){const cp=res.clone();try{await (await caches.open(C)).put(r,cp)}catch(x){}}return res});
  e.waitUntil(net.catch(()=>{}));   // auch nach dem Rückfall fertig laden, damit der Cache aktuell wird
  e.respondWith((async()=>{
    const slow=new Promise(ok=>setTimeout(ok,WAIT,null));
    try{const res=await Promise.race([net,slow]);if(res)return res}catch(x){return (await fromCache(r))||Response.error()}
    return (await fromCache(r))||net.catch(()=>Response.error());
  })());
});
