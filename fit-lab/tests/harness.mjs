/* Führt das Skript aus index.html in Node aus: DOM, localStorage, Uhr und Server sind simuliert. */
import vm from 'node:vm';
import {readFileSync} from 'node:fs';

export function makeStorage(init={},quota=Infinity){
  const m=new Map(Object.entries(init)),size=()=>[...m].reduce((a,[k,v])=>a+k.length+v.length,0);
  return {getItem:k=>m.has(k)?m.get(k):null,removeItem:k=>{m.delete(k)},key:i=>[...m.keys()][i]??null,get length(){return m.size},
    setItem(k,v){v=String(v);const old=m.get(k);m.set(k,v);if(size()>this.quota){old===undefined?m.delete(k):m.set(k,old);throw new Error('QuotaExceededError')}},
    quota,dump:()=>Object.fromEntries(m),size};
}
/* Simulierter Supabase-Speicher (fitlab_get / fitlab_put) */
export function makeServer(data=null){
  const srv={data,puts:0,down:false,onGet:null};
  srv.fetch=async(url,o)=>{if(srv.down)throw new Error('Netz weg');const b=JSON.parse(o.body),res=j=>({ok:true,status:200,json:async()=>j,text:async()=>JSON.stringify(j)});
    if(url.endsWith('fitlab_get')){const d=srv.data&&JSON.parse(JSON.stringify(srv.data));if(srv.onGet)srv.onGet();return res(d)}
    if(url.endsWith('fitlab_put')){srv.puts++;srv.data=JSON.parse(JSON.stringify(b.p_data));return res(null)}
    throw new Error('unbekannt: '+url)};
  return srv;
}
const CODE='testcode-testcode-testcode-1234';
export function boot({file=new URL('../index.html',import.meta.url),storage=makeStorage(),now='2026-12-24T10:00:00',server=null,hash='',confirm=()=>true}={}){
  const html=readFileSync(file,'utf8'),js=[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].pop()[1];
  if(server)storage.setItem('fitlab.sync',JSON.stringify({url:'https://test.supabase.co',key:'k',code:CODE}));
  const els=new Map(),log=[],timers=[],L={doc:{},win:{}};
  const el=id=>{if(!els.has(id)){const c=new Set();els.set(id,{id,innerHTML:'',textContent:'',value:'',style:{setProperty(){},removeProperty(){}},dataset:{},children:[],offsetHeight:80,offsetWidth:360,
    classList:{add:x=>c.add(x),remove:x=>c.delete(x),contains:x=>c.has(x),toggle(){}},appendChild(n){log.push(n.innerHTML||'')},addEventListener(){},remove(){},closest:()=>null,querySelector:()=>null,querySelectorAll:()=>[],insertAdjacentHTML(){},scrollIntoView(){}})}return els.get(id)};
  const document={hidden:false,activeElement:null,body:el('body'),documentElement:el('html'),querySelector:s=>/^#(view|nav|topbar|modal|toasts)$/.test(s)?el(s):els.get(s)||null,querySelectorAll:()=>[],createElement:()=>({innerHTML:'',className:'',style:{},dataset:{},remove(){},addEventListener(){},click(){}}),addEventListener:(t,f)=>{(L.doc[t]=L.doc[t]||[]).push(f)}};
  const location={hash,origin:'https://test',pathname:'/fit-lab/',protocol:'http:',search:'',reload(){}};
  const clock={t:+new Date(now)},errors=[];
  const g={document,location,localStorage:storage,history:{replaceState(a,b,u){location.hash=u.includes('#')?u.slice(u.indexOf('#')):''}},navigator:{onLine:true},innerWidth:390,innerHeight:800,scrollY:0,scrollTo(){},
    confirm:m=>{log.push('confirm: '+m);return confirm(m)},prompt(){},alert(){},matchMedia:()=>({matches:true}),
    setTimeout:(f,ms)=>{timers.push({f,ms});return timers.length},clearTimeout:i=>{if(timers[i-1])timers[i-1].f=null},setInterval(){},clearInterval(){},
    fetch:server?server.fetch:async()=>{throw new Error('kein Netz')},AbortController,Blob,URL,crypto:globalThis.crypto,TextEncoder,TextDecoder,atob,btoa,FileReader:class{},
    console:{log(){},warn(){},error:(...a)=>errors.push(a)},addEventListener:(t,f)=>{(L.win[t]=L.win[t]||[]).push(f)},__clock:clock};
  g.window=g;g.globalThis=g;g.self=g;const ctx=vm.createContext(g);
  vm.runInContext(`{const R=Date;globalThis.Date=class extends R{constructor(...a){a.length?super(...a):super(__clock.t)}static now(){return __clock.t}}}`,ctx);
  vm.runInContext(js,ctx);
  const run=c=>vm.runInContext(c,ctx);
  return {run,el,log,errors,storage,clock,L,location,json:c=>JSON.parse(run(`JSON.stringify(${c})`)),
    tick:async()=>{for(let i=0;i<40;i++)await new Promise(r=>setImmediate(r))},
    /* nur kurze Verzögerungen ausführen (Sync-Debounce), nicht die Wiederholungen nach Fehlern */
    flush:async(max=2000)=>{for(let k=0;k<5;k++){const t=timers.filter(x=>x.f&&x.ms<=max);t.forEach(x=>{const f=x.f;x.f=null;f()});for(let i=0;i<40;i++)await new Promise(r=>setImmediate(r))}},
    page:h=>{location.hash='#/'+h;run('render()');return el('#view').innerHTML}};
}
/* Erfundene Trainingshistorie: rein synthetisch, reproduzierbar */
export function fakeState(weeks,end='2026-12-20',seed=7){
  let x=seed;const rnd=()=>(x=x*48271%2147483647)/2147483647,iso=d=>d.toISOString().slice(0,10),E=new Date(end+'T12:00:00Z'),S=[];let n=0;
  const mk=(d,o)=>{const t=+d+n++;S.push({id:'t'+n,date:iso(d),created:t,mod:t,...o})};
  for(let w=weeks-1;w>=0;w--){const day=k=>new Date(+E-(w*7+6-k)*864e5),up=weeks-w;
    if(rnd()>.4)mk(day(0),{kind:'hiit',n:4,m:3,speed:+(11+up*.02+rnd()*.4).toFixed(1),hf:170});
    if(rnd()>.3)mk(day(2),{kind:'z2',mode:['tm','bike','run','row'][w%4],zone:rnd()>.7?3:2,min:20+Math.round(rnd()*40),km:+(5+rnd()*3).toFixed(2),hf:130});
    if(rnd()>.4)mk(day(3),{kind:'mobi',items:[{ex:'plank',n:'Plank',sets:3,sec:40+Math.round(rnd()*30)}]});
    for(const k of [1,4,6])if(rnd()>.25)mk(day(k),{kind:'kraft',items:[{ex:'beinpresse',n:'Beinpresse',sets:3,reps:12,w:60+Math.floor(up/6)*5},{ex:'adduktoren',n:'Adduktoren',sets:3,reps:12,w:50},{ex:'pullup_sup',n:'Pull-up',sets:3,reps:8,w:Math.max(5,30-Math.floor(up/8)*2.5)},{ex:'trizeps',n:'Trizeps',sets:3,reps:12,w:16.25}]})}
  return {v:1,sessions:S,deleted:{},settingsMod:1000,settings:{bw:80,goals:{hiit:1,z2:60,kraft:3,mobi:1},hidden:[],custom:[],cableStack:1}};
}
