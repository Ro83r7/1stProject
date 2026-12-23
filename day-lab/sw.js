/* Offline-Hülle: Seite selbst network-first (Updates sofort sichtbar), übrige App-Dateien stale-while-revalidate, API-Aufrufe nie. */
const V='daylab-v10',SHELL=['./','index.html','motd.js','manifest.webmanifest','icon-192.png'];
self.addEventListener('install',e=>{e.waitUntil(caches.open(V).then(c=>c.addAll(SHELL)).then(()=>self.skipWaiting()))});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x!==V).map(x=>caches.delete(x)))).then(()=>self.clients.claim()))});
self.addEventListener('fetch',e=>{
  const r=e.request;if(r.method!=='GET'||new URL(r.url).origin!==location.origin)return;
  const page=r.mode==='navigate'||/\/(index\.html)?$/.test(new URL(r.url).pathname);
  e.respondWith(caches.open(V).then(async c=>{
    const net=fetch(r,{cache:'no-cache'}).then(res=>{if(res.ok)c.put(r,res.clone());return res});
    if(page)return net.catch(async()=>(await c.match(r))||(await c.match('index.html')));
    const hit=await c.match(r);
    return hit?(net.catch(()=>{}),hit):net.catch(()=>hit);
  }));
});
