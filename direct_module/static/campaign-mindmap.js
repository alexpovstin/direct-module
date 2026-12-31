
const byId=new Map(),parents=new Map(),depths=new Map();
function index(n,p,d=0){byId.set(n.id,n);if(p)parents.set(n.id,p);depths.set(n.id,d);n.children.forEach(c=>index(c,n.id,d+1))}
index(data);
const PHI_RADIUS=Math.sqrt(.618), EDGE_GAP=54, PAD=9, ROOT_R=100;
const rootId=data.id;
const sizeOf=n=>{let r=ROOT_R*Math.pow(PHI_RADIUS,depths.get(n.id));return{r,w:2*r,h:2*r,c:r+PAD+(n.id!==rootId&&n.children.length ? .764*r : 0)}};
const mass=n=>n.id===rootId?42:Math.max(1,8*Math.pow(.618,depths.get(n.id)));
let opened=new Set([rootId]),bodies=new Map(),visible=[],selected=null,scale=1,pan={x:0,y:0},energy=0,raf=0,drag=null,rootHome={x:0,y:0};
const names={root:'ПРОЕКТ',actual:'ПРИМЕР СОХРАНЁННОГО',plan:'ПЛАН',unknown:'СВЕРИТЬ',info:'СПРАВКА',image:'ИЗОБРАЖЕНИЕ'};
function spawnChildren(n){
 const parent=bodies.get(n.id);if(!parent)return;
 const grand=bodies.get(parents.get(n.id)),k=n.children.length;
 const dir=grand?Math.atan2(parent.y-grand.y,parent.x-grand.x):-Math.PI/2;
 const sweep=grand?Math.min(Math.PI*1.65,Math.max(0,(k-1)*.52)):Math.PI*2;
 const step=grand?(k>1?sweep/(k-1):0):sweep/Math.max(1,k);
 n.children.forEach((c,i)=>{
  if(bodies.has(c.id))return;
  const s=sizeOf(c),a=grand?dir-sweep/2+i*step:dir+i*step;
  const d=sizeOf(n).r+s.r+EDGE_GAP+Math.max(0,k-4)*12;
  bodies.set(c.id,{x:parent.x+Math.cos(a)*d,y:parent.y+Math.sin(a)*d,vx:0,vy:0,r:s.r,c:s.c,m:mass(c)});
 });
}
function collect(){
 visible=[];if(!bodies.has(rootId)){const s=sizeOf(data);bodies.set(rootId,{x:rootHome.x,y:rootHome.y,vx:0,vy:0,r:s.r,c:s.c,m:mass(data)})}
 opened.add(rootId);
 function walk(n){visible.push(n);if(opened.has(n.id)){spawnChildren(n);n.children.forEach(walk)}}
 walk(data);
}
function closeBranch(n){if(n.id===rootId){n.children.forEach(closeBranch);return}opened.delete(n.id);n.children.forEach(closeBranch)}
function toggleTree(id){
 const n=byId.get(id);if(!n||id===rootId||!n.children.length)return false;
 if(opened.has(id))closeBranch(n);else{
  n.children.forEach(c=>{closeBranch(c);bodies.delete(c.id)});
  opened.add(id);
 }
 collect();return true;
}
function collisionDistance(a,b){return a.c+b.c}
function fixed(id){return !!(drag&&drag.active&&drag.id===id)}
function stepPhysics(dt=.9){
 const ids=visible.map(n=>n.id),force=new Map(ids.map(id=>[id,{x:0,y:0}]));
 const f=(id,x,y)=>{const a=force.get(id);if(a){a.x+=x;a.y+=y}};
 for(const id of ids){
  const b=bodies.get(id),pid=parents.get(id),p=bodies.get(pid);
  if(p&&force.has(pid)){const dx=b.x-p.x,dy=b.y-p.y,d=Math.max(.001,Math.hypot(dx,dy)),k=(d-(b.r+p.r+EDGE_GAP))*.032;f(id,-dx/d*k,-dy/d*k);f(pid,dx/d*k,dy/d*k)}
  if(id===rootId){f(id,(rootHome.x-b.x)*.72,(rootHome.y-b.y)*.72)}
 }
 for(let i=0;i<ids.length;i++)for(let j=i+1;j<ids.length;j++){
  const a=bodies.get(ids[i]),b=bodies.get(ids[j]);let dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy);
  if(d<.01){dx=1;dy=0;d=1}
  const min=collisionDistance(a,b),eff=Math.max(0,min+30-d)*.032+Math.min(1.3,7000/(d*d+2000));
  f(ids[i],-dx/d*eff,-dy/d*eff);f(ids[j],dx/d*eff,dy/d*eff)
 }
 for(const id of ids){const b=bodies.get(id),q=force.get(id);if(fixed(id)){b.vx=b.vy=0;continue}b.vx=(b.vx+q.x/b.m*dt)*.76;b.vy=(b.vy+q.y/b.m*dt)*.76;const speed=Math.hypot(b.vx,b.vy);if(speed>13){b.vx*=13/speed;b.vy*=13/speed}b.x+=b.vx*dt;b.y+=b.vy*dt}
 for(let pass=0;pass<14;pass++){let maxOverlap=0;
  for(let i=0;i<ids.length;i++)for(let j=i+1;j<ids.length;j++){
   const ia=ids[i],ib=ids[j],a=bodies.get(ia),b=bodies.get(ib);let dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy);if(d<.0001){dx=1;dy=0;d=1}
   const overlap=collisionDistance(a,b)-d;if(overlap<=0)continue;maxOverlap=Math.max(maxOverlap,overlap);
   let wa=fixed(ia)?0:1/a.m,wb=fixed(ib)?0:1/b.m;
   // Dragged leaf remains under the finger except near the heavily anchored root.
   if(fixed(ia)&&ib===rootId){wa=1;wb=0}else if(fixed(ib)&&ia===rootId){wa=0;wb=1}
   const sum=wa+wb;if(!sum)continue;
   const shift=overlap+.08,x=dx/d*shift,y=dy/d*shift;
   a.x-=x*wa/sum;a.y-=y*wa/sum;b.x+=x*wb/sum;b.y+=y*wb/sum;
  }
  if(maxOverlap<.03)break
 }
}
function releaseDrag(){if(drag?.id){const b=bodies.get(drag.id);if(b){if(drag.active&&drag.id===rootId)rootHome={x:b.x,y:b.y};b.vx=b.vy=0}}drag=null}
function settle(n=80){for(let i=0;i<n;i++)stepPhysics(.85)}

function popoverRect(w,h,c,desiredW,desiredH){
 const margin=8,gap=12,minW=Math.min(170,w-2*margin),minH=95;
 const left=Math.max(margin,Math.min(w-margin,c.x-c.r-gap));
 const right=Math.max(margin,Math.min(w-margin,c.x+c.r+gap));
 const top=Math.max(margin,Math.min(h-margin,c.y-c.r-gap));
 const bottom=Math.max(margin,Math.min(h-margin,c.y+c.r+gap));
 const rooms=[
  {side:"above",x:margin,y:margin,w:w-2*margin,h:top-margin},
  {side:"right",x:right,y:margin,w:w-margin-right,h:h-2*margin},
  {side:"left",x:margin,y:margin,w:left-margin,h:h-2*margin},
  {side:"below",x:margin,y:bottom,w:w-2*margin,h:h-margin-bottom}
 ];
 const candidates=rooms.filter(q=>q.w>=minW&&q.h>=minH).map(q=>({...q,width:Math.min(q.w,desiredW),height:Math.min(q.h,desiredH)}));
 const full=q=>q.width>=desiredW-1&&q.height>=desiredH-1;
 const byArea=(a,b)=>b.width*b.height-a.width*a.height;
 const q=candidates.find(q=>q.side==='above'&&full(q))||candidates.filter(q=>q.side==='right'||q.side==='left').sort(byArea)[0]||candidates.find(q=>q.side==='below'&&full(q))||candidates.sort(byArea)[0];
 if(!q)return null;
 const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
 let x,y;
 if(q.side==="above"||q.side==="below"){x=clamp(c.x-q.width/2,q.x,q.x+q.w-q.width);y=q.side==="above"?q.y+q.h-q.height:q.y}
 else{x=q.side==="left"?q.x+q.w-q.width:q.x;y=clamp(c.y-q.height/2,q.y,q.y+q.h-q.height)}
 return {x,y,width:q.width,height:q.height,side:q.side}
}


const DASH_STYLE={dash:6,gap:5,width:2,minLength:26,minCircumference:66};
function dashVisible(kind,length){return Number.isFinite(length)&&length>=(kind==="circle"?DASH_STYLE.minCircumference:DASH_STYLE.minLength)}
function indicatorVisible(n){return n.id!==rootId&&n.children.length>0&&!opened.has(n.id)}
function openCollapsedTree(id){return !opened.has(id)&&toggleTree(id)}
function channelOf(n){let cur=n;while(cur){if(cur.channel==="rsy"||cur.channel==="search")return cur.channel;cur=byId.get(parents.get(cur.id))}return ""}
function shortLabel(n){
 if(n.label)return n.label;
 const s=String(n.title||"");
 if(/^РК · РСЯ/.test(s))return s.includes("Профессионал")?"РК · РСЯ · профи":"РК · РСЯ · жители";
 if(/^РК · Поиск/.test(s))return s.includes("Профессионал")?"РК · Поиск · профи":"РК · Поиск · жители";
 if(/^Объявление №/.test(s))return "Объявление";
 if(/^География/.test(s))return "Гео";
 if(/^Ключевые фразы/.test(s))return "Ключи"+(s.match(/· \d+/)?.[0]?" "+s.match(/· \d+/)[0]:"");
 if(/^Минус-фразы/.test(s))return "Минус-фразы";
 if(/^Сегменты Аудиторий/.test(s))return "Сегменты";
 if(/^Интересы и привычки/.test(s))return "Интересы";
 if(/^Прочие условия/.test(s))return "Условия";
 if(/^Офферный ретаргетинг/.test(s))return "Ретаргетинг";
 if(/^Связь условий/.test(s))return "Логика И / ИЛИ";
 if(/^Изображения креативов/.test(s))return "Креативы";
 if(/^Следующая детализация/.test(s))return "Детализация";
 if(/^Гипотезы таргетинга/.test(s))return "Гипотезы";
 if(/^Группы по гео/.test(s))return "Геогруппы";
 if(/^Креатив и посыл/.test(s))return "Креатив";
 if(/^Заголовок:/.test(s))return "Заголовки";
 const words=s.split(/\s+/).filter(Boolean);let out=[];
 for(const word of words){if(word.length>17)break;const next=[...out,word].join(" ");if(next.length>30||out.length>=5)break;out.push(word)}
 return out.length?out.join(" "):"Подробности"
}
function labelFont(projected){return projected<44?0:Math.min(17,Math.max(10,projected*.108))}
function ringColor(n){const ch=channelOf(n);if(ch==="rsy")return "#d34755";if(ch==="search")return "#4587d9";return ({root:"#168a7d",plan:"#c39a47",unknown:"#a6afb7",image:"#85a5b7",info:"#6e9bd2",actual:"#8aa9b9"})[n.type]||"#aac3d4"}


const TYPE_SCALE={h1:.145,h2:.076,icon:.30};
function typeSize(d,z){return{title:d*TYPE_SCALE.h1*z,secondary:d*TYPE_SCALE.h2*z,icon:d*TYPE_SCALE.icon*z}}
function typeVisibility(d,z){const t=typeSize(d,z);return{title:t.title>=12,secondary:t.secondary>=12,icon:t.icon>=8}}
function treeBounds(ids){
 const rect={xmin:Infinity,xmax:-Infinity,ymin:Infinity,ymax:-Infinity};
 for(const id of ids){const b=bodies.get(id);if(!b)continue;rect.xmin=Math.min(rect.xmin,b.x-b.c);rect.xmax=Math.max(rect.xmax,b.x+b.c);rect.ymin=Math.min(rect.ymin,b.y-b.c);rect.ymax=Math.max(rect.ymax,b.y+b.c)}
 return Number.isFinite(rect.xmin)?rect:null
}
function rawFit(bounds,w,h,padding=36){
 if(!bounds||w<=2*padding||h<=2*padding)return .35;
 return Math.min((w-2*padding)/Math.max(1,bounds.xmax-bounds.xmin),(h-2*padding)/Math.max(1,bounds.ymax-bounds.ymin))
}
function minZoomFor(w,h,overview,minD){
 const campaignD=2*ROOT_R*PHI_RADIUS,readable=12/(campaignD*TYPE_SCALE.h1);
 const overviewFit=rawFit(overview,w,h,22);
 return Math.max(.18,Math.min(readable,overviewFit),Math.min(1.7,18/Math.max(1,minD)))
}
function cameraFor(bounds,w,h,padding,minZoom){
 if(!bounds)return {scale:1,pan:{x:w/2,y:h/2},fullyFits:true};
 const raw=rawFit(bounds,w,h,padding),z=Math.min(5,Math.max(minZoom,raw));
 return{scale:z,pan:{x:w/2-(bounds.xmin+bounds.xmax)*z/2,y:h/2-(bounds.ymin+bounds.ymax)*z/2},fullyFits:z<=raw+1e-8}
}
function overviewIds(){return [rootId,...data.children.map(n=>n.id)]}
function resetRootBranch(){data.children.forEach(closeBranch);opened.add(rootId);collect();return overviewIds()}
function fitIdsFor(id,expanded){
 const n=byId.get(id);
 if(!n||id===rootId)return overviewIds();
 const parent=expanded?n:byId.get(parents.get(id))||data;
 return [parent.id,...parent.children.map(c=>c.id)].filter(x=>bodies.has(x))
}
function iconKind(n){
 const id=n.id,s=n.title.toLowerCase(),ch=channelOf(n);
 if(id===rootId)return "brand";
 if(n.type==="image")return "image";
 if(depths.get(id)===1)return /проф|pro/.test(s)?"helmet":"house";
 if((id.startsWith("g-")||/^g\d+$/.test(id))&&depths.get(id)===2)return /проф|ключ|строит|подряд/.test(s)?"helmet":"house";
 if(id.startsWith("ad")||s.startsWith("объявлен"))return "ad";
 if(s.includes("креатив"))return "image";
 if(s.includes("фраз")||s.includes("ключ"))return "key";
 if(s.includes("гео")||s.includes("таргет"))return "target";
 if(s.includes("посадоч"))return "link";
 return "list"
}
function iconSvg(kind){
 const paths={
 brand:'<circle cx="12" cy="12" r="8"/><path d="M8 12h8M12 8v8"/>',
 house:'<path d="M3 11 12 3l9 8v10h-6v-6H9v6H3Z"/>',
 helmet:'<path d="M4 13v-2a8 8 0 0 1 16 0v2M2 14h20v3H2z" fill="#fff"/><path d="M12 4v7M7 17v3M17 17v3M8 22h8"/>',
 image:'<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8" cy="9" r="2"/><path d="m3 17 6-5 4 4 3-3 5 5"/>',
 ad:'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 9h10M7 13h8M7 16h4"/>',
 key:'<circle cx="8" cy="10" r="4"/><path d="m12 13 8 7m-3-3 3-3"/>',
 target:'<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><path d="M12 1v4M12 19v4M1 12h4M19 12h4"/>',
 link:'<path d="m8 16-2 2a4 4 0 0 1-6-6l5-5a4 4 0 0 1 6 0m2 1 2-2a4 4 0 0 1 6 6l-5 5a4 4 0 0 1-6 0M8 16l8-8" transform="translate(1 0)"/>',
 list:'<path d="M7 6h14M7 12h14M7 18h14"/><circle cx="3" cy="6" r="1"/><circle cx="3" cy="12" r="1"/><circle cx="3" cy="18" r="1"/>'
 };
 return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+(paths[kind]||paths.list)+'</svg>'
}
function semanticTitle(n){
 if(n.semantic)return n.semantic;
 if(n.id===rootId)return "Карта РК";
 const k=iconKind(n),ch=channelOf(n);
 if(depths.get(n.id)===1)return (ch==="rsy"?"РСЯ":"Поиск")+" · "+(k==="helmet"?"профи":"жители");
 if(k==="helmet"&&depths.get(n.id)===2)return "Уфа · профи";if(n.title.startsWith('Автотаргетинг'))return 'Авто';if(n.title.startsWith('Следующая детализация'))return 'Детали';
 if(n.type==="image")return n.title==="Не жди весны"?"Не жди весны":n.title==="Газель"?"Газель":"Изображение";
 const text=shortLabel(n),words=text.replace(/\s*·\s*/g," ").split(/\s+/).filter(Boolean);
 if(words.length<=2)return text;
 if(text.startsWith("Жители"))return "Жители посёлков";
 if(text.startsWith("Логика"))return "Логика";
 return words.slice(0,2).join(" ")
}
function secondaryLine(n){
 if(n.id===rootId)return n.summaryShort||"4 ветви";
 if(depths.get(n.id)===1)return n.type==="plan"?"○ План":n.type==="actual"?"◼ Черновик":"Сверить";
 if(n.type==="plan")return "План";
 if(n.image)return "Фото";
 if(n.type==="unknown")return "Сверить";
 return n.children.length?n.children.length+" внутри":""
}
function adImageContext(n){
 if(!n||!n.image)return null;
 if(n.preview)return {heads:n.preview.heads||[],texts:n.preview.texts||[],domain:n.preview.domain||"",group:n.preview.group||n.title,source:n.sub?.includes("Ассет")?"Локальный план: файл ассета не загружен, компоновки синтетические":"Синтетический пример"};
 let cur=byId.get(parents.get(n.id));
 while(cur&&!/^ad\d+$/.test(cur.id))cur=byId.get(parents.get(cur.id));
 if(!cur)return null;
 const h=cur.children.find(c=>/^head\d+$/.test(c.id)),t=cur.children.find(c=>/^texts\d+$/.test(c.id)),l=cur.children.find(c=>/^landing\d+$/.test(c.id));
 let domain="";try{domain=l?.url?new URL(l.url).hostname:""}catch{}
 if(!h?.items?.length||!t?.items?.length)return null;
 return{heads:h.items,texts:t.items,domain,group:cur.title,source:"Фактические тексты и фото снимка; компоновки синтетические"}
}


function fitsTwoLines(text,available,measure,maxLines=2){
 if(!text)return true;
 let lines=1,line="";
 for(const word of text.split(/\s+/).filter(Boolean)){
  if(measure(word)>available)return false;
  const next=line?line+" "+word:word;
  if(measure(next)<=available)line=next;else{lines++;line=word;if(lines>maxLines)return false}
 }
 return true
}

class TapGate{
 constructor(single,double,timer=(fn,ms)=>setTimeout(fn,ms),cancelTimer=id=>clearTimeout(id)){this.single=single;this.double=double;this.timer=timer;this.cancelTimer=cancelTimer;this.pending=null}
 cancel(){if(this.pending)this.cancelTimer(this.pending.timer);this.pending=null}
 tap(id,now=Date.now()){
  const prev=this.pending;
  if(prev&&prev.id===id&&now-prev.time<=320){this.cancel();this.double(id);return}
  if(prev){this.cancel();this.single(prev.id)}
  const next={id,time:now,timer:null};this.pending=next;
  next.timer=this.timer(()=>{if(this.pending===next){this.pending=null;this.single(id)}},340)
 }
}


const viewport=document.getElementById('viewport'),nodesLayer=document.getElementById('nodes'),svg=document.getElementById('edges'),rings=document.getElementById('rings');
const detailEl=document.getElementById('detail');
const textMetric=document.createElement('canvas').getContext('2d');const textFitCache=new Map();
function labelFits(n,d,secondary=false){const key=n.id+':'+secondary+':'+d;if(textFitCache.has(key))return textFitCache.get(key);const text=secondary?secondaryLine(n):semanticTitle(n),size=d*(secondary?TYPE_SCALE.h2:TYPE_SCALE.h1);const measure=x=>{if(!textMetric)return x.length*size*.6;textMetric.font='650 '+size+'px system-ui';return textMetric.measureText(x).width};const ok=fitsTwoLines(text,d*.85,measure,secondary?1:2);textFitCache.set(key,ok);return ok}
function esc(s){const x=document.createElement('span');x.textContent=s??'';return x.innerHTML}
function closeDetail(){detailEl.classList.remove('open');selected=null;for(const e of nodesLayer.children)e.classList.remove('selected')}
document.getElementById('closeDetail').onclick=closeDetail;
function positionDetail(){
 if(!selected||!detailEl.classList.contains('open'))return true;
 const b=bodies.get(selected);if(!b)return true;
 const v=viewport.getBoundingClientRect(),p=screen(b),c={x:v.left+p.x,y:v.top+p.y,r:b.r*scale};
 const desiredWidth=Math.min(380,innerWidth-16),desiredHeight=Math.min(420,Math.floor(innerHeight*.48));
 const q=popoverRect(innerWidth,innerHeight,c,desiredWidth,desiredHeight);
 if(!q){detailEl.style.visibility='hidden';return false}
 detailEl.style.visibility='visible';detailEl.style.width=q.width+'px';detailEl.style.maxHeight=q.height+'px';detailEl.style.left=q.x+'px';detailEl.style.top=(q.side==='above'?q.y+q.height-detailEl.offsetHeight:q.side==='left'||q.side==='right'?q.y+(q.height-detailEl.offsetHeight)/2:q.y)+'px';detailEl.dataset.side=q.side;
 return true
}
function detail(n,virtualAnchor=null){
 if(!n)return;selected=virtualAnchor||n.id;const box=document.getElementById('detailContent');
 box.innerHTML='<span class="label">'+names[n.type]+'</span><h2>'+esc(n.title)+'</h2><p>'+esc(n.sub)+'</p>';
 if(n.items?.length){const ul=document.createElement('ul');for(const i of n.items){const li=document.createElement('li');li.textContent=i;ul.appendChild(li)}box.appendChild(ul)}
 if(n.image){const img=document.createElement('img');img.src=n.image;img.alt=n.title;img.onclick=()=>openImage(n.image);box.appendChild(img);if(isPreview(n)){const b=document.createElement('button');b.textContent='Форматы предпросмотра';b.onclick=()=>showGallery(n);box.appendChild(b)}}
 if(n.url){const a=document.createElement('a');a.textContent='Открыть источник';a.href=n.url;a.target='_blank';a.rel='noopener';box.appendChild(a)}
 if(n.children.length){const list=document.createElement('div');list.className='childlist';for(const c of n.children){const b=document.createElement('button');b.textContent=c.title+' · '+names[c.type];b.onclick=()=>detail(c,selected);list.appendChild(b)}box.appendChild(list)}
 detailEl.classList.add('open');for(const e of nodesLayer.children)e.classList.toggle('selected',e.dataset.id===selected);if(!positionDetail())document.getElementById('status').textContent='Нет свободной области для деталей: уменьшите масштаб или переместите карту.'
}
const isPreview=n=>Boolean(adImageContext(n));
function warm(frames=100){energy=Math.max(energy,frames);if(!raf)raf=requestAnimationFrame(loop)}
function loop(){raf=0;if(energy>0||drag?.active){stepPhysics(.85);stepPhysics(.85);paint();energy=Math.max(0,energy-1);if(energy>0||drag?.active)raf=requestAnimationFrame(loop)}}
function screen(p){return{x:pan.x+p.x*scale,y:pan.y+p.y*scale}}
let cameraRaf=0,fitGeneration=0,fitLimited=false;
function minimumScale(){
 const r=viewport.getBoundingClientRect(),overview=treeBounds(overviewIds()),minD=Math.min(...visible.map(n=>sizeOf(n).w));
 return minZoomFor(r.width,r.height,overview,minD)
}
function cancelCamera(){fitLimited=false;fitGeneration++;if(cameraRaf){cancelAnimationFrame(cameraRaf);cameraRaf=0}}
function cameraTarget(ids,padding=34){const r=viewport.getBoundingClientRect();return cameraFor(treeBounds(ids),r.width,r.height,padding,minimumScale())}
function setCamera(target){scale=target.scale;pan.x=target.pan.x;pan.y=target.pan.y;paint()}
function fitVisible(){cancelCamera();const target=cameraTarget(visible.map(n=>n.id));fitLimited=!target.fullyFits;setCamera(target)}
function animateFit(ids){
 cancelCamera();const target=cameraTarget(ids);fitLimited=!target.fullyFits;const origin={scale,pan:{...pan}},generation=fitGeneration,start=performance.now();
 function frame(now){if(generation!==fitGeneration)return;const t=Math.min(1,(now-start)/280),ease=t*t*(3-2*t);setCamera({scale:origin.scale+(target.scale-origin.scale)*ease,pan:{x:origin.pan.x+(target.pan.x-origin.pan.x)*ease,y:origin.pan.y+(target.pan.y-origin.pan.y)*ease}});if(t<1)cameraRaf=requestAnimationFrame(frame);else cameraRaf=0}
 cameraRaf=requestAnimationFrame(frame)
}
function toggle(id){closeDetail();if(id===rootId){resetRootBranch();render();warm(90);animateFit(overviewIds());return}const expanded=!opened.has(id);if(toggleTree(id)){render();warm(140);animateFit(fitIdsFor(id,expanded))}}
function openCollapsed(id){gate.cancel();closeDetail();if(openCollapsedTree(id)){render();warm(140);animateFit(fitIdsFor(id,true))}}
const gate=new TapGate(id=>{const n=byId.get(id);if(isPreview(n)){closeDetail();showGallery(n);return}if(selected===id&&detailEl.classList.contains('open'))closeDetail();else detail(n)},id=>toggle(id));
function render(){
 nodesLayer.textContent='';
 for(const n of visible){
  const el=document.createElement('section'),sz=sizeOf(n);
  el.className='node '+n.type+' '+channelOf(n)+(selected===n.id?' selected':'');el.dataset.id=n.id;el.style.width=sz.w+'px';el.style.height=sz.h+'px';
  el.style.setProperty('--diameter',sz.w+'px');el.style.setProperty('--label-size',Math.max(8,Math.min(17,sz.w*.108))+'px');
  el.tabIndex=0;el.title=n.title;el.setAttribute('role','button');el.setAttribute('aria-label',n.title+(n.id!==rootId&&n.children.length?'. Дважды: раскрыть или свернуть':''));
  if(n.id!==rootId&&n.children.length)el.setAttribute('aria-expanded',String(opened.has(n.id)));
  const kind=iconKind(n);el.innerHTML='<span class="node-icon">'+iconSvg(kind)+'</span><h2>'+esc(semanticTitle(n))+'</h2><span class="label">'+esc(secondaryLine(n))+'</span>';if(n.image){el.classList.add('has-thumb');const img=document.createElement('img');img.className='node-thumb';img.src=n.image;img.alt=n.title;img.draggable=false;el.insertBefore(img,el.firstChild)}
  if(indicatorVisible(n)){const exp=document.createElement('span');exp.className='exp';exp.textContent='+';exp.tabIndex=0;exp.setAttribute('role','button');exp.setAttribute('aria-label','Раскрыть '+n.title);exp.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();e.stopPropagation();openCollapsed(n.id)}});el.appendChild(exp)}
  el.addEventListener('keydown',e=>{if(e.target!==el)return;if(e.key==='Enter'){e.preventDefault();if(isPreview(n))showGallery(n);else detail(n)}else if(e.key===' '){e.preventDefault();toggle(n.id)}});
  nodesLayer.appendChild(el)
 }
 paint()
}
function paint(){
 const r=viewport.getBoundingClientRect();svg.setAttribute('width',r.width);svg.setAttribute('height',r.height);svg.innerHTML='';rings.setAttribute('width',r.width);rings.setAttribute('height',r.height);rings.innerHTML='';const bounds={};
 for(const e of nodesLayer.children){
  const b=bodies.get(e.dataset.id);if(!b)continue;const p=screen(b),sz=b.r*2*scale;
  e.style.transformOrigin='top left';e.style.transform='scale('+scale+')';e.style.left=(p.x-sz/2)+'px';e.style.top=(p.y-sz/2)+'px';
  bounds[e.dataset.id]={x:p.x,y:p.y,r:sz/2};const n=byId.get(e.dataset.id),vis=typeVisibility(b.r*2,scale),showTitle=vis.title&&labelFits(n,b.r*2),showSecondary=showTitle&&vis.secondary&&labelFits(n,b.r*2,true);e.classList.toggle('tiny-node',!showTitle);e.classList.toggle('compact-node',!showSecondary);e.classList.toggle('icon-only',!showTitle);e.style.setProperty('--label-size',(b.r*2*TYPE_SCALE.h1)+'px');e.style.setProperty('--secondary-size',(b.r*2*TYPE_SCALE.h2)+'px');if(n.type!=='plan'||dashVisible('circle',Math.PI*sz)){const ring=document.createElementNS('http://www.w3.org/2000/svg','circle');ring.setAttribute('cx',p.x);ring.setAttribute('cy',p.y);ring.setAttribute('r',sz/2);ring.setAttribute('fill','none');ring.setAttribute('stroke',ringColor(n));ring.setAttribute('stroke-width',DASH_STYLE.width);if(n.type==='plan'){ring.setAttribute('stroke-dasharray',DASH_STYLE.dash+' '+DASH_STYLE.gap)}rings.appendChild(ring)}
  const exp=e.querySelector('.exp'),parent=bodies.get(parents.get(e.dataset.id));
  if(exp&&parent){const angle=Math.atan2(b.y-parent.y,b.x-parent.x);const tangent=b.r*1.382;exp.style.left=(b.r+Math.cos(angle)*tangent)+'px';exp.style.top=(b.r+Math.sin(angle)*tangent)+'px'}
 }
 for(const n of visible){const a=bounds[parents.get(n.id)],b=bounds[n.id];if(!a||!b)continue;const dx=b.x-a.x,dy=b.y-a.y,d=Math.max(1,Math.hypot(dx,dy)),ux=dx/d,uy=dy/d,x1=a.x+ux*a.r,y1=a.y+uy*a.r,x2=b.x-ux*b.r,y2=b.y-uy*b.r;const visibleLength=Math.hypot(x2-x1,y2-y1);if(n.type==='plan'&&!dashVisible('edge',visibleLength))continue;const path=document.createElementNS('http://www.w3.org/2000/svg','path');path.setAttribute('d','M '+x1+' '+y1+' L '+x2+' '+y2);path.setAttribute('class',n.type+' '+channelOf(n));path.setAttribute('stroke-width',DASH_STYLE.width);if(n.type==='plan')path.setAttribute('stroke-dasharray',DASH_STYLE.dash+' '+DASH_STYLE.gap);svg.appendChild(path)}
 const fits=positionDetail();document.getElementById('status').textContent=fits?(fitLimited?'Минимальный читаемый масштаб · переместите карту для обзора':'Пузырьков: '+visible.length+' · '+Math.round(scale*100)+'% · tap — детали · двойной tap — ветка'):'Нет свободной области для деталей: уменьшите масштаб или переместите карту.'
}
function zoom(f,cx,cy){cancelCamera();const old=scale;scale=Math.min(5,Math.max(minimumScale(),scale*f));pan.x=cx-(cx-pan.x)*scale/old;pan.y=cy-(cy-pan.y)*scale/old;paint()}
viewport.addEventListener('wheel',e=>{e.preventDefault();gate.cancel();const r=viewport.getBoundingClientRect();zoom(Math.exp(-e.deltaY*.0012),e.clientX-r.left,e.clientY-r.top)},{passive:false});
let pointers=new Map(),gesture=null,pinchUsed=false;
function point(e){const r=viewport.getBoundingClientRect();return{x:e.clientX-r.left,y:e.clientY-r.top}}
function makePinch(){const q=[...pointers.values()];return{type:'pinch',distance:Math.max(1,Math.hypot(q[1].x-q[0].x,q[1].y-q[0].y)),cx:(q[0].x+q[1].x)/2,cy:(q[0].y+q[1].y)/2}}
viewport.addEventListener('pointerdown',e=>{
 if(e.pointerType==='mouse'&&e.button!==0)return;
 cancelCamera();const p=point(e);pointers.set(e.pointerId,p);try{viewport.setPointerCapture(e.pointerId)}catch{}
 if(pointers.size>=2){gate.cancel();closeDetail();releaseDrag();pinchUsed=true;gesture=makePinch();warm(100);e.preventDefault();return}
 pinchUsed=false;const id=e.target.closest('.node')?.dataset.id,plus=!!e.target.closest('.exp');gesture={type:'single',p,px:pan.x,py:pan.y,id,plus,moved:false};
 if(id&&!plus){const b=bodies.get(id);drag={id,active:false,x:b.x,y:b.y}}else{gate.cancel();if(!plus)closeDetail()}
});
viewport.addEventListener('pointermove',e=>{
 if(!pointers.has(e.pointerId))return;const p=point(e);pointers.set(e.pointerId,p);
 if(pointers.size>=2){const next=makePinch();if(gesture?.type==='pinch'){const prev=gesture;zoom(next.distance/prev.distance,prev.cx,prev.cy);pan.x+=next.cx-prev.cx;pan.y+=next.cy-prev.cy;paint()}gesture=next;return}
 if(pinchUsed||gesture?.type!=='single')return;const dx=p.x-gesture.p.x,dy=p.y-gesture.p.y;
 if(!gesture.moved&&Math.hypot(dx,dy)>(e.pointerType==='touch'?6:3)){gesture.moved=true;gate.cancel();closeDetail()}
 if(!gesture.moved||gesture.plus)return;
 if(drag){drag.active=true;const b=bodies.get(drag.id);b.x=drag.x+dx/scale;b.y=drag.y+dy/scale;b.vx=b.vy=0;warm(10)}
 else{pan.x=gesture.px+dx;pan.y=gesture.py+dy;paint()}
});
function endPointer(e){
 if(!pointers.has(e.pointerId))return;pointers.delete(e.pointerId);
 if(e.type==='pointercancel'){gate.cancel();releaseDrag();gesture=null;warm(100);if(!pointers.size)pinchUsed=false;return}
 if(pinchUsed){releaseDrag();if(!pointers.size){gesture=null;pinchUsed=false}return}
 const g=gesture;
 if(drag?.active){releaseDrag();warm(210)}
 else if(g?.id&&!g.moved){releaseDrag();if(g.plus)openCollapsed(g.id);else gate.tap(g.id)}
 if(!pointers.size){gesture=null;releaseDrag()}
}
viewport.addEventListener('pointerup',endPointer);viewport.addEventListener('pointercancel',endPointer);viewport.addEventListener('dblclick',e=>e.preventDefault());
document.addEventListener('pointerdown',e=>{if(!e.target.closest('#detail')&&!e.target.closest('.node')&&detailEl.classList.contains('open'))closeDetail()});
function centerZoom(f){const r=viewport.getBoundingClientRect();zoom(f,r.width/2,r.height/2)}
document.getElementById('minus').onclick=()=>centerZoom(.82);document.getElementById('plus').onclick=()=>centerZoom(1.22);document.getElementById('fit').onclick=()=>{settle(16);fitVisible()};
function initial(){cancelCamera();gate.cancel();closeDetail();opened=new Set([rootId]);bodies.clear();releaseDrag();rootHome={x:0,y:0};collect();settle(100);render();fitVisible();warm(70)}
document.getElementById('home').onclick=()=>{gate.cancel();closeDetail();resetRootBranch();render();warm(100);animateFit(overviewIds())};document.getElementById('fold').onclick=()=>{gate.cancel();closeDetail();resetRootBranch();render();warm(100);animateFit(overviewIds())};
document.getElementById('reset').onclick=initial;
document.getElementById('all').onclick=()=>{if(byId.size>160){document.getElementById('status').textContent='Карта большая: раскрывайте ветки по одной';return}gate.cancel();closeDetail();byId.forEach(n=>{if(n.children.length)opened.add(n.id)});collect();render();warm(200)};
function resize(){cancelCamera();viewport.style.top=document.getElementById('head').offsetHeight+'px';if(visible.length&&scale<minimumScale()){const r=viewport.getBoundingClientRect();zoom(1,r.width/2,r.height/2)}else paint()}window.addEventListener('resize',resize);
resize();initial();

let mag=1;const modal=document.getElementById('modal'),large=document.getElementById('largeImg');function openImage(src){large.src=src;mag=1;large.style.transform='scale(1)';modal.classList.add('open');document.getElementById('closeImg').focus()}function closeImage(){modal.classList.remove('open')}document.getElementById('closeImg').onclick=closeImage;document.getElementById('increaseImg').onclick=()=>{mag=Math.min(3,mag+.25);large.style.transform='scale('+mag+')'};document.getElementById('decreaseImg').onclick=()=>{mag=Math.max(.6,mag-.25);large.style.transform='scale('+mag+')'};modal.onclick=e=>{if(e.target===modal)closeImage()};document.addEventListener('keydown',e=>{if(e.key==='Escape')closeImage()});
const gallery=document.getElementById('previewGallery'),galleryCards=document.getElementById('galleryCards'),galleryTitle=document.getElementById('galleryTitle'),headsel=document.getElementById('galleryHead'),textsel=document.getElementById('galleryText');
let chosenImg=null;
function getPreviewFields(){return adImageContext(chosenImg)}
function setupSelect(select,values){select.innerHTML='';for(const [i,v] of values.entries()){let o=document.createElement('option');o.value=i;o.textContent=v;select.append(o)}}
function showGallery(n){const fields=adImageContext(n);if(!fields)return;chosenImg=n;let f=getPreviewFields();galleryTitle.textContent=n.title+' · '+f.group;document.getElementById('gallerySource').textContent=f.source;setupSelect(headsel,f.heads);setupSelect(textsel,f.texts);gallery.classList.add('open');renderGallery();document.getElementById('closeGallery').focus()}
function renderGallery(){if(!chosenImg)return;let f=getPreviewFields(),h=esc(f.heads[Number(headsel.value)||0]),t=esc(f.texts[Number(textsel.value)||0]);let image='<img src="'+DEMO_IMAGE+'" alt="Синтетический placeholder">',dom='<div class="ad-domain">'+esc(f.domain)+' · РЕКЛАМА</div>',head='<div class="ad-head">'+h+'</div>',body='<div class="ad-body">'+t+'</div>',cta='<div class="ad-cta">Узнать больше</div>',arrow='<div class="ad-arrow">›</div>';
const entries=[
['Горизонтальный №1 · по референсу','horizontal full',image+'<div class="ad-copy">'+dom+head+body+cta+'</div>'],
['Горизонтальный №2 · по референсу','horizontal tiny',image+'<div class="ad-copy">'+dom+head+'</div>'],
['Квадратный №1 · по референсу','square headonly',image+'<div class="ad-copy">'+head+dom+arrow+'</div>'],
['Вертикальный №1 · по референсу','vertical full',image+'<div class="ad-copy">'+dom+head+body+cta+'</div>'],
['Широкий баннер · синтетический','wide',image+'<div class="ad-copy">'+head+dom+'</div>'+arrow],
['Мобильный узкий · синтетический','mobile',head+arrow],
['Полноэкранный · синтетический','fullscreen',image+'<div class="ad-copy">'+dom+head+body+cta+'</div><span class="ad-close">×</span>'],
['Компактный текстовый · синтетический','mobile',dom+head+arrow],
['Видео · не установлено','video','<div class="video-empty">▶<br>Видео не установлено</div><div class="ad-copy">'+dom+head+'</div>']
];galleryCards.innerHTML=entries.map(e=>'<article class="preview-card"><h3>'+e[0]+'</h3><div class="ad '+e[1]+'">'+e[2]+'</div></article>').join('')}
headsel.onchange=renderGallery;textsel.onchange=renderGallery;document.getElementById('closeGallery').onclick=()=>gallery.classList.remove('open');

function useData(next,status) {
  data=next;byId.clear();parents.clear();depths.clear();textFitCache.clear();index(data);
  document.getElementById("sourceStatus").textContent=status;
  gallery.classList.remove("open");closeImage();chosenImg=null;initial();resize();
}
document.getElementById("demo").onclick=()=>useData(fromPackage(demoPackage,true),"Синтетический пример, не данные кабинета");
document.getElementById("importPackage").addEventListener("change",async e=>{
  const file=e.target.files[0];if(!file)return;
  try {
    if(file.size>500000)throw new Error("Пакет больше 500 КБ");
    const next=fromPackage(JSON.parse(await file.text()),false);
    useData(next,"Локальный план, не данные кабинета. Файл не отправлен.");
  } catch(err) {
    document.getElementById("sourceStatus").textContent="Импорт отклонён; карта не изменена ("+String(err.message).slice(0,160)+")";
  } finally {e.target.value="";}
});
document.addEventListener("keydown",e=>{
  if(e.key==="Escape"){
    if(gallery.classList.contains("open"))gallery.classList.remove("open");
    else if(!modal.classList.contains("open"))document.getElementById("closeDetail").click();
  }
});
