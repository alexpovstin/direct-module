
function hydrateAssets(tree,registry){function visit(n){if(n.imageRef){const source=registry[n.imageRef];if(typeof source==="string")Object.defineProperty(n,"image",{configurable:true,enumerable:false,get:()=>source})}n.children.forEach(visit)}visit(tree)}
const byId=new Map(),parents=new Map(),depths=new Map();
function index(n,p,d=0){byId.set(n.id,n);if(p)parents.set(n.id,p);depths.set(n.id,d);n.children.forEach(c=>index(c,n.id,d+1))}
index(data);
const PHI_RADIUS=Math.sqrt(.618), EDGE_GAP=54, PAD=9, ROOT_R=100;
const rootId=data.id;
const sizeOf=n=>{let r=ROOT_R*Math.pow(PHI_RADIUS,depths.get(n.id));return{r,w:2*r,h:2*r,c:r+PAD+(n.id!==rootId&&n.children.length ? .764*r : 0)}};
const viewSettings={textPx:12,iconPx:8,iconX:0,iconY:-118,links:100};
function springRest(parent,b,p){const normal=b.r+p.r+EDGE_GAP*viewSettings.links/100,dense=parent&&/таргетинг/i.test(parent.title)&&filteredChildren(parent).length>4;const rest=dense?Math.min(normal,Math.max(b.c+p.c+6,b.r+p.r+20)):normal;return viewSettings.links===100?rest:Math.max(b.c+p.c+3,rest)}
const mass=n=>n.id===rootId?42:Math.max(1,8*Math.pow(.618,depths.get(n.id)));
let opened=new Set([rootId]),bodies=new Map(),visible=[],selected=null,scale=1,pan={x:0,y:0},energy=0,raf=0,drag=null,rootHome={x:0,y:0};
const names={root:'ПРОЕКТ',actual:'ПРИМЕР СОХРАНЁННОГО',plan:'ПЛАН',unknown:'СВЕРИТЬ',info:'СПРАВКА',image:'ИЗОБРАЖЕНИЕ'};

let filterMode="all",filterAllowed=new Set();
const FIELD_STATES={enabled:"Включено",filled:"Заполнено",disabled:"Отключено / не запущено",missing:"Не заполнено",unknown:"Не подтверждено",not_returned:"Не возвращено API (не означает отключено)",planned:"План",information:"Справка"};
function fieldState(n){
 if(FIELD_STATES[n.fieldState])return n.fieldState;
 if(n.type==="plan")return"planned";
 if(n.type==="unknown")return"unknown";
 if(n.type==="info")return"information";
 if(n.image||n.url||n.items?.length||n.children.length)return"filled";
 if(n.type==="image")return"missing";
 return"unknown"
}
function stateEligible(state,mode){
 return mode==="all"||mode==="filled"&&(state==="filled"||state==="enabled")||mode==="active"&&state==="enabled"||mode==="missing"&&state==="missing"||mode==="unknown"&&(state==="unknown"||state==="not_returned")
}
function refreshFilter(mode=filterMode){
 filterMode=["all","filled","active","missing","unknown"].includes(mode)?mode:"all";filterAllowed=new Set();
 function visit(n){let visibleChild=false;for(const c of n.children)if(visit(c))visibleChild=true;const eligible=n.id===rootId||stateEligible(fieldState(n),filterMode)||visibleChild;if(eligible)filterAllowed.add(n.id);return eligible}
 visit(data);
 return {allowed:filterAllowed.size,hidden:byId.size-filterAllowed.size}
}
function filteredChildren(n){return filterMode==="all"?n.children:n.children.filter(c=>filterAllowed.has(c.id))}
function changeFilter(mode){refreshFilter(mode);collect()}
function filterSummary(){let count=byId.size-filterAllowed.size;const labels={all:"Все параметры",filled:"Заполненные",active:"Включённые настройки (не показы)",missing:"Не заполненные",unknown:"Не подтверждённые"};return filterMode==="all"?labels.all:filterAllowed.size<=1?"Нет данных в этом режиме":labels[filterMode]+" · скрыто "+count}

function spawnChildren(n){
 const parent=bodies.get(n.id);if(!parent)return;
 const children=filteredChildren(n),grand=bodies.get(parents.get(n.id)),k=children.length;
 const dir=grand?Math.atan2(parent.y-grand.y,parent.x-grand.x):-Math.PI/2;
 const sweep=grand?Math.min(Math.PI*1.65,Math.max(0,(k-1)*.52)):Math.PI*2;
 const step=grand?(k>1?sweep/(k-1):0):sweep/Math.max(1,k);
 children.forEach((c,i)=>{
  if(bodies.has(c.id))return;
  const s=sizeOf(c),a=grand?dir-sweep/2+i*step:dir+i*step;
  const d=springRest(n,s,sizeOf(n))+(/таргетинг/i.test(n.title)&&k>4?0:Math.max(0,k-4)*12);
  bodies.set(c.id,{x:parent.x+Math.cos(a)*d,y:parent.y+Math.sin(a)*d,vx:0,vy:0,r:s.r,c:s.c,m:mass(c)});
 });
}
function collect(){
 refreshFilter();physicsFramesSinceTopology=0;visible=[];if(!bodies.has(rootId)){const s=sizeOf(data);bodies.set(rootId,{x:rootHome.x,y:rootHome.y,vx:0,vy:0,r:s.r,c:s.c,m:mass(data)})}
 opened.add(rootId);
 function walk(n){visible.push(n);if(opened.has(n.id)){spawnChildren(n);filteredChildren(n).forEach(walk)}}
 walk(data);
}
function closeBranch(n){if(n.id===rootId){n.children.forEach(closeBranch);return}opened.delete(n.id);n.children.forEach(closeBranch)}
function toggleTree(id){
 const n=byId.get(id);if(!n||id===rootId||!filteredChildren(n).length)return false;
 if(opened.has(id))closeBranch(n);else{
  n.children.forEach(c=>{closeBranch(c);bodies.delete(c.id)});
  opened.add(id);
 }
 collect();return true;
}
function collisionDistance(a,b){return a.c+b.c}
function fixed(id){return !!(drag&&drag.active&&drag.id===id)}

/* Exact broad phase: sparse uniform hash-grid, collider AABBs in every occupied cell.
   Dynamic re-query after corrections preserves lexicographic all-pairs order. */
const GRID_MIN_N=40,GRID_MAX_BUCKET_FRACTION=.35,FRAME_BUDGET_MS=9;
let collisionMode="auto",lastPhysicsMetrics=null,physicsFramesSinceTopology=0;
class SpatialHashGrid{
 constructor(colliders,cellSize){
  this.colliders=colliders;
  const sorted=colliders.map(b=>b.c).sort((a,b)=>a-b);
  this.cellSize=cellSize||Math.max(32,Math.min(192,(sorted[Math.floor(sorted.length/2)]||40)*2+8));
  this.cells=new Map();this.members=new Array(colliders.length);
  for(let i=0;i<colliders.length;i++)this.update(i);
 }
 keys(b){
  const s=this.cellSize,minX=Math.floor((b.x-b.c)/s),maxX=Math.floor((b.x+b.c)/s),minY=Math.floor((b.y-b.c)/s),maxY=Math.floor((b.y+b.c)/s),out=[];
  for(let x=minX;x<=maxX;x++)for(let y=minY;y<=maxY;y++)out.push(x+","+y);
  return out
 }
 update(i){
  const prev=this.members[i]||[],next=this.keys(this.colliders[i]);
  if(prev.length===next.length&&prev.every((x,j)=>x===next[j]))return;
  for(const key of prev){const bucket=this.cells.get(key);bucket.delete(i);if(!bucket.size)this.cells.delete(key)}
  for(const key of next){let bucket=this.cells.get(key);if(!bucket)this.cells.set(key,bucket=new Set());bucket.add(i)}
  this.members[i]=next
 }
 candidates(i,after=i){
  const found=new Set();
  for(const key of this.members[i])for(const j of this.cells.get(key)||[])if(j>after&&j!==i)found.add(j);
  return [...found].sort((a,b)=>a-b)
 }
 maxBucket(){let max=0;for(const b of this.cells.values())max=Math.max(max,b.size);return max}
}
function collidePair(ia,ib,a,b){
 let dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy);if(d<.0001){dx=1;dy=0;d=1}
 const overlap=collisionDistance(a,b)-d;if(overlap<=0)return 0;
 let wa=fixed(ia)?0:1/a.m,wb=fixed(ib)?0:1/b.m;
 if(fixed(ia)&&ib===rootId){wa=1;wb=0}else if(fixed(ib)&&ia===rootId){wa=0;wb=1}
 const sum=wa+wb;if(!sum)return -overlap;
 const shift=overlap+.08,x=dx/d*shift,y=dy/d*shift;
 a.x-=x*wa/sum;a.y-=y*wa/sum;b.x+=x*wb/sum;b.y+=y*wb/sum;
 return overlap
}
function projectCollisions(ids,mode="auto"){
 const colliders=ids.map(id=>bodies.get(id)),n=ids.length,possible=n*(n-1)/2;
 const metric={passes:0,tested:0,possible:0,gridPasses:0,brutePasses:0,corrections:0};
 let preferBrute=mode==='auto'&&n<120&&(physicsFramesSinceTopology<10||!lastPhysicsMetrics||lastPhysicsMetrics.nodeCount!==n||lastPhysicsMetrics.corrections/Math.max(1,lastPhysicsMetrics.passes)>n);
 for(let pass=0;pass<14;pass++){
  let maxOverlap=0,corrections=0,grid=null;
  if(mode==="grid"||mode==="auto"&&n>=GRID_MIN_N&&!preferBrute){
   grid=new SpatialHashGrid(colliders);
   if(mode==="auto"&&grid.maxBucket()>n*GRID_MAX_BUCKET_FRACTION)grid=null
  }
  metric.passes++;metric.possible+=possible;if(grid)metric.gridPasses++;else metric.brutePasses++;
  function exact(i,j){metric.tested++;const result=collidePair(ids[i],ids[j],colliders[i],colliders[j]);maxOverlap=Math.max(maxOverlap,Math.abs(result));if(result>0)corrections++;return result>0}
  if(!grid){
   for(let i=0;i<n;i++)for(let j=i+1;j<n;j++)exact(i,j)
  }else{
   for(let i=0;i<n;i++){
    let list=grid.candidates(i),cursor=0;
    while(cursor<list.length){
     const j=list[cursor++];
     if(exact(i,j)){
      grid.update(i);grid.update(j);
      // Earlier pairs were already tested in the same order as brute force.
      // Re-query only higher j: an overlap created by a correction cannot be lost.
      list=grid.candidates(i,j);cursor=0
     }
    }
   }
  }
  metric.corrections+=corrections;
  if(mode==="auto"&&corrections>n*(n<120?1.1:2.5))preferBrute=true;
  if(maxOverlap<.03)break
 }
 return metric
}

function stepPhysics(dt=.9){
 const started=performance.now();
 const ids=visible.map(n=>n.id),force=new Map(ids.map(id=>[id,{x:0,y:0}]));
 const f=(id,x,y)=>{const a=force.get(id);if(a){a.x+=x;a.y+=y}};
 for(const id of ids){
  const b=bodies.get(id),pid=parents.get(id),p=bodies.get(pid);
  if(p&&force.has(pid)){const dx=b.x-p.x,dy=b.y-p.y,d=Math.max(.001,Math.hypot(dx,dy)),k=(d-springRest(byId.get(pid),b,p))*.032;f(id,-dx/d*k,-dy/d*k);f(pid,dx/d*k,dy/d*k)}
  if(id===rootId){f(id,(rootHome.x-b.x)*.72,(rootHome.y-b.y)*.72)}
 }
 for(let i=0;i<ids.length;i++)for(let j=i+1;j<ids.length;j++){
  const a=bodies.get(ids[i]),b=bodies.get(ids[j]);let dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy);
  if(d<.01){dx=1;dy=0;d=1}
  const min=collisionDistance(a,b),eff=Math.max(0,min+30-d)*.032+Math.min(1.3,7000/(d*d+2000));
  f(ids[i],-dx/d*eff,-dy/d*eff);f(ids[j],dx/d*eff,dy/d*eff)
 }
 for(const id of ids){const b=bodies.get(id),q=force.get(id);if(fixed(id)){b.vx=b.vy=0;continue}b.vx=(b.vx+q.x/b.m*dt)*.76;b.vy=(b.vy+q.y/b.m*dt)*.76;const speed=Math.hypot(b.vx,b.vy);if(speed>13){b.vx*=13/speed;b.vy*=13/speed}b.x+=b.vx*dt;b.y+=b.vy*dt}
 const forceMs=performance.now()-started;const metrics=projectCollisions(ids,collisionMode);lastPhysicsMetrics={...metrics,nodeCount:ids.length,repulsionPairs:ids.length*(ids.length-1)/2,forceMs,collisionMs:performance.now()-started-forceMs,totalMs:performance.now()-started};physicsFramesSinceTopology++;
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
function indicatorVisible(n){return n.id!==rootId&&filteredChildren(n).length>0&&!opened.has(n.id)}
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
function visualBounds(b,plus=false){const ip=iconPosition(b),ir=.32*b.r,c=Math.max(b.c,b.r*1.35);return {xmin:b.x+Math.min(-c,ip.x-ir),xmax:b.x+Math.max(c,ip.x+ir),ymin:b.y+Math.min(-c,ip.y-ir),ymax:b.y+Math.max(c,ip.y+ir)}}
function treeBounds(ids){
 const rect={xmin:Infinity,xmax:-Infinity,ymin:Infinity,ymax:-Infinity};
 for(const id of ids){const b=bodies.get(id);if(!b)continue;const v=visualBounds(b);rect.xmin=Math.min(rect.xmin,v.xmin);rect.xmax=Math.max(rect.xmax,v.xmax);rect.ymin=Math.min(rect.ymin,v.ymin);rect.ymax=Math.max(rect.ymax,v.ymax)}
 return Number.isFinite(rect.xmin)?rect:null
}
function rawFit(bounds,w,h,padding=36){
 if(!bounds||w<=2*padding||h<=2*padding)return .35;
 return Math.min((w-2*padding)/Math.max(1,bounds.xmax-bounds.xmin),(h-2*padding)/Math.max(1,bounds.ymax-bounds.ymin))
}
function minZoomFor(w,h,overview,minD){
 const campaignD=2*ROOT_R*PHI_RADIUS,readable=viewSettings.textPx/(campaignD*TYPE_SCALE.h1);
 const overviewFit=rawFit(overview,w,h,22);
 return Math.max(.18,Math.min(readable,overviewFit),Math.min(1.7,18/Math.max(1,minD)))
}
// The overview floor follows the bounds, not the smallest leaf. It is finite and
// responsive; additional 15% breathing room allows manual zoom-out after fitting.
function iconFloor(minD){return Math.min(5,viewSettings.iconPx/(Math.max(1,minD)*.32)+.0001)}
function overviewFloor(bounds,w,h,padding=34,minD=200){return iconFloor(minD)}
// A single stage for the entire graph, determined by the smallest visible
// diameter. No per-node threshold changes text/icon/ring visibility.
function graphLOD(z,minD){
 const d=Math.max(1,minD)*z;
 if(d*TYPE_SCALE.h2>=viewSettings.textPx)return "details";
 if(d*TYPE_SCALE.h1>=viewSettings.textPx)return "titles";
 if(d*.32>=viewSettings.iconPx)return "icons";
 if(d>=7)return "circles";
 return "lines"
}
function visualEdge(a,b,stage){
 const dx=b.x-a.x,dy=b.y-a.y,d=Math.max(.001,Math.hypot(dx,dy)),ux=dx/d,uy=dy/d;
 if(stage==="lines")return [a.x,a.y,b.x,b.y];
 return [a.x+ux*a.r,a.y+uy*a.r,b.x-ux*b.r,b.y-uy*b.r]
}
function focusedFloor(w,h,overview,minD,visibleMinD){
 return Math.max(minZoomFor(w,h,overview,minD),Math.min(5,viewSettings.textPx/(Math.max(1,visibleMinD)*TYPE_SCALE.h1)+.0001))
}
// Pan inertia is a camera operation in screen px, never a body force.
function inertiaStep(vx,vy,dt,strength){
 if(!(strength>0)||Math.hypot(vx,vy)<.018||dt<=0)return {dx:0,dy:0,vx:0,vy:0,done:true};
 const tau=75+strength*3.1,decay=Math.exp(-Math.min(dt,48)/tau),factor=(1-decay)*tau;
 const nx=vx*decay,ny=vy*decay;
 return {dx:vx*factor,dy:vy*factor,vx:nx,vy:ny,done:Math.hypot(nx,ny)<.018}
}
function panVelocity(previous,p,now){
 const dt=now-previous.time;if(dt<2)return previous;
 if(dt>180)return {x:p.x,y:p.y,time:now,vx:0,vy:0};
 let vx=(p.x-previous.x)/dt,vy=(p.y-previous.y)/dt;const speed=Math.hypot(vx,vy);if(speed>3.2){vx*=3.2/speed;vy*=3.2/speed}
 return {x:p.x,y:p.y,time:now,vx:.25*previous.vx+.75*vx,vy:.25*previous.vy+.75*vy}
}
function shouldCloseDetailTap(start,end,scrollTop){return Boolean(start&&!start.moved&&!start.interactive&&Math.hypot(end.x-start.x,end.y-start.y)<8&&Math.abs(scrollTop-start.scrollTop)<2)}
function mediaRect(d,aspect,fill=.94){
 const a=Number.isFinite(aspect)&&aspect>0?aspect:1,diag=d*fill,h=diag/Math.hypot(a,1);
 return {w:h*a,h}
}
function previewRecordFor(n){
 if(!n)return null;
 let ad=n;while(ad&&!ad.previewRecord)ad=byId.get(parents.get(ad.id));
 if(!ad)return null;
 const r=ad.previewRecord,selected=Math.max(0,r.pictures.findIndex(p=>p.nodeId===n.id));
 return {ad,record:r,pictureIndex:selected}
}
function previewAsset(p){const img=byId.get(p?.nodeId)?.image;return typeof img==="string"&&(/^data:image\/(?:png|jpeg|webp|svg\+xml);base64,/i.test(img)||/^\/static\/[A-Za-z0-9._-]+\.(?:png|jpeg|jpg|webp|svg)$/i.test(img))?img:""}
function cameraFor(bounds,w,h,padding,minZoom){
 if(!bounds)return {scale:1,pan:{x:w/2,y:h/2},fullyFits:true};
 const raw=rawFit(bounds,w,h,padding),z=Math.min(5,Math.max(minZoom,raw));
 return{scale:z,pan:{x:w/2-(bounds.xmin+bounds.xmax)*z/2,y:h/2-(bounds.ymin+bounds.ymax)*z/2},fullyFits:z<=raw+1e-8}
}
function overviewIds(){return [rootId,...filteredChildren(data).map(n=>n.id)]}
function resetRootBranch(){data.children.forEach(closeBranch);opened.add(rootId);collect();return overviewIds()}
function fitIdsFor(id,expanded){
 const n=byId.get(id);
 if(!n||id===rootId)return overviewIds();
 const live=new Set(visible.map(n=>n.id)),parent=expanded?n:byId.get(parents.get(id))||data;
 if(expanded)return [parent.id,...filteredChildren(parent).map(c=>c.id)].filter(x=>live.has(x));
 const ids=[];function visit(cur){if(!live.has(cur.id))return;ids.push(cur.id);if(opened.has(cur.id))filteredChildren(cur).forEach(visit)}
 visit(parent);return ids
}
function iconKind(n){
 const id=n.id,s=n.title.toLowerCase(),ch=channelOf(n);
 if(id===rootId)return "brand";
 if(n.type==="image")return "image";
 if(depths.get(id)===1)return /проф|pro/.test(s)?"helmet":"house";
 if((id.startsWith("g-")||/^g\d+$/.test(id))&&depths.get(id)===2)return /проф|ключ|строит|подряд/.test(s)?"helmet":"house";
 if(id.startsWith("ad")||s.startsWith("объявлен"))return "ad";if(s.includes('заголов'))return 'heading';if(s.includes('текст'))return 'text';if(s.includes('аудит')||s.includes('сегмент'))return 'people';if(s.includes('авто')||s.includes('ретаргет'))return 'sliders';
 if(s.includes("креатив"))return "image";
 if(s.includes("фраз")||s.includes("ключ"))return "key";
 if(s.includes("гео")||s.includes("таргет"))return "target";
 if(s.includes("посадоч"))return "link";
 return "list"
}
const EMOJI_FAMILIES={brand:["🟢"],house:["🏡","🏘️","🏠","🛖"],helmet:["👷","🦺","🛠️","🧰"],image:["🖼️","📷","🎨"],ad:["📰","📣","📄"],heading:["🔠","🔤"],text:["📝","📃"],people:["👥","🧑‍🤝‍🧑"],sliders:["🎚️","⚙️","🔧"],key:["🔑","🗝️"],target:["🎯","📍","🗺️"],link:["🔗","🌐"],list:["📋","📌","📚","🗂️","🧩"]};
const EMOJI_FALLBACK=["🧭","📦","🔍","💬","🗃️","🧪","🪪","🔎","🏷️","📊","📈","🧱","🪜","📐","🧮","🪧","🗒️","🪄","🧲","💡","🕹️","🌟","📎","🔖","🎛️","🎲","🛎️","📍","🗺️"];
function emojiFor(n){const p=byId.get(parents.get(n.id));if(!p)return "🟢";const used=new Set();for(const q of p.children){const candidates=[...(EMOJI_FAMILIES[iconKind(q)]||[]),...EMOJI_FALLBACK];const symbol=candidates.find(v=>!used.has(v))||"•"+(used.size+1);if(q.id===n.id)return symbol;used.add(symbol)}return "📋"}
function iconPosition(b,parent=null,stage='titles'){return stage==='icons'?{x:0,y:0}:{x:b.r*viewSettings.iconX/100,y:b.r*viewSettings.iconY/100}}
function plusPosition(b,parent,stage='titles'){if(!parent)return{x:0,y:0};const a=Math.atan2(b.y-parent.y,b.x-parent.x),ip=iconPosition(b,null,stage),t=b.r*1.382,angles=[a,a+.35,a-.35,a+.7,a-.7,a+1.05,a-1.05,a+1.4,a-1.4],q=angles.map(x=>({x:t*Math.cos(x),y:t*Math.sin(x)}));return q.find(p=>Math.hypot(p.x-ip.x,p.y-ip.y)>=.76*b.r)||q.sort((x,y)=>Math.hypot(y.x-ip.x,y.y-ip.y)-Math.hypot(x.x-ip.x,x.y-ip.y))[0]}
function iconSvg(kind){
 const paths={
 brand:'<circle cx="12" cy="12" r="3" fill="currentColor"/><circle cx="5" cy="5" r="2"/><circle cx="19" cy="5" r="2"/><circle cx="5" cy="19" r="2"/><circle cx="19" cy="19" r="2"/><path d="M7 7l3 3m4 0 3-3M7 17l3-3m4 0 3 3"/>',
 house:'<path d="M3 11 12 3l9 8v10h-6v-6H9v6H3Z"/>',
 helmet:'<path d="M4 13v-2a8 8 0 0 1 16 0v2M2 14h20v3H2z" fill="#fff"/><path d="M12 4v7M7 17v3M17 17v3M8 22h8"/>',
 image:'<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8" cy="9" r="2"/><path d="m3 17 6-5 4 4 3-3 5 5"/>',
 ad:'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 9h10M7 13h8M7 16h4"/>',
 key:'<circle cx="8" cy="10" r="4"/><path d="m12 13 8 7m-3-3 3-3"/>',
 target:'<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><path d="M12 1v4M12 19v4M1 12h4M19 12h4"/>',
 link:'<path d="m8 16-2 2a4 4 0 0 1-6-6l5-5a4 4 0 0 1 6 0m2 1 2-2a4 4 0 0 1 6 6l-5 5a4 4 0 0 1-6 0M8 16l8-8" transform="translate(1 0)"/>',
 heading:'<path d="M4 20V4m0 8h16m0-8v16"/>',text:'<path d="M4 5h16M4 9h12M4 13h16M4 17h10"/>',people:'<circle cx="9" cy="7" r="3"/><circle cx="17" cy="9" r="2"/><path d="M2 21v-4a7 7 0 0 1 14 0v4M16 14a5 5 0 0 1 6 5v2"/>',sliders:'<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2" fill="white"/><circle cx="15" cy="12" r="2" fill="white"/><circle cx="10" cy="18" r="2" fill="white"/>',list:'<path d="M7 6h14M7 12h14M7 18h14"/><circle cx="3" cy="6" r="1"/><circle cx="3" cy="12" r="1"/><circle cx="3" cy="18" r="1"/>'
 };
 return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+(paths[kind]||paths.list)+'</svg>'
}
function semanticTitle(n){
 if(n.semantic)return n.semantic;
 if(n.id===rootId)return "Уран Директ";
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
function cleanCanvasLabel(s){return String(s||'').replace(/\s*[·•]\s*/g,' ').replace(/\s+/g,' ').trim()}
function canvasTitle(n){return cleanCanvasLabel(semanticTitle(n))}
function secondaryLine(n){
 if(n.id===rootId)return n.summaryShort||"4 ветви";
 if(depths.get(n.id)===1)return n.children.filter(c=>c.type!=='plan').length+' групп';
 if(n.type==="plan")return "";
 if(n.image)return "Фото";
 if(n.type==="unknown")return "";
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
const detailBackdrop=document.getElementById('detailBackdrop'),detailClose=document.getElementById('closeDetail'),headEl=document.getElementById('head');
let detailReturnFocus=null,detailGesture=null;
function closeDetail(){const was=detailEl.classList.contains('open');detailEl.classList.remove('open');detailBackdrop.classList.remove('open');detailEl.setAttribute('aria-hidden','true');viewport.inert=false;headEl.inert=false;selected=null;for(const e of nodesLayer.children)e.classList.remove('selected');if(was&&detailReturnFocus?.isConnected)detailReturnFocus.focus({preventScroll:true});detailReturnFocus=null;detailGesture=null}
detailClose.onclick=closeDetail;detailBackdrop.onclick=closeDetail;
function positionDetail(){return true}
function detailStatus(n){let c=n;while(c&&depths.get(c.id)>1)c=byId.get(parents.get(c.id));if(n.type==='plan'||c?.type==='plan')return {kind:'plan',label:'◌ План'};const level=depths.get(n.id);if(level>2&&!n.previewRecord){const f=fieldState(n);return{kind:f==='enabled'?'play':f==='disabled'?'off':'unknown',label:FIELD_STATES[f]}}const delivery=n.deliveryState||c?.deliveryState;if(delivery==='ON')return{kind:'play',label:level===1?'▶ Активна':'▶ РК активна'};if(delivery==='PAUSED')return{kind:'pause',label:level===1?'Ⅱ Пауза':'Ⅱ РК на паузе'};if(delivery==='OFF'||(depths.get(c?.id)===1&&fieldState(c)==='disabled'))return{kind:'off',label:level===1?'■ Выкл / черновик':'■ РК выключена'};return {kind:'unknown',label:'○ Снимок / не подтверждено'}}
detailEl.addEventListener('pointerdown',e=>{detailGesture={id:e.pointerId,x:e.clientX,y:e.clientY,scrollTop:detailEl.scrollTop,moved:false,interactive:!!e.target.closest('a,button,input,select,textarea,img,[role=button]')}});
detailEl.addEventListener('pointermove',e=>{if(detailGesture?.id===e.pointerId&&Math.hypot(e.clientX-detailGesture.x,e.clientY-detailGesture.y)>=8)detailGesture.moved=true});
detailEl.addEventListener('pointercancel',()=>detailGesture=null);
detailEl.addEventListener('pointerup',e=>{const g=detailGesture;detailGesture=null;if(g?.id===e.pointerId&&shouldCloseDetailTap(g,{x:e.clientX,y:e.clientY},detailEl.scrollTop))closeDetail()});
detailEl.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();closeDetail()}else if(e.key==='Tab'){const q=[...detailEl.querySelectorAll('button,a[href],input,select,[tabindex="0"]')].filter(el=>!el.disabled);if(!q.length){e.preventDefault();detailClose.focus()}else if(e.shiftKey&&document.activeElement===q[0]){e.preventDefault();q.at(-1).focus()}else if(!e.shiftKey&&document.activeElement===q.at(-1)){e.preventDefault();q[0].focus()}}});
const TARGETING_CATALOG='https://github.com/alexpovstin/direct-module/blob/27095721c1e977d506a33c99d103bb2362eff06c/docs/epk-targeting-catalog.json';
function isTargetingNode(n){let cur=n;while(cur){if(/таргетинг/i.test(cur.title)||/-target$/.test(cur.id))return true;cur=byId.get(parents.get(cur.id))}return false}
function breadcrumb(n){const parts=[];let p=byId.get(parents.get(n.id));while(p){parts.unshift(p.title);p=byId.get(parents.get(p.id))}return parts.join(' › ')}
function entityGoal(n){const d=depths.get(n.id),t=n.title.toLowerCase(),ch=channelOf(n);if(d===0)return 'Аренда мобильных парогенераторов с оператором в Уфе и окрестностях.';if(d===1){const pro=/проф|pro/.test(t);return pro?(ch==='search'?'Планируем перехватывать спрос специалистов на оборудование для зимнего строительства.':'Предлагаем прорабам и подрядчикам выполнять больше зимних заказов.'):(ch==='search'?'Перехватываем сформированный спрос на зимние строительные работы.':'Мотивируем владельцев частных домов начинать работы зимой, не дожидаясь весны.')}if(d===2&&/^g(?:\d|[-])/.test(n.id))return /проф|ключ|строит|подряд/.test(t)?'Ищем специалистов с профильными строительными намерениями.':'Обращаемся к жителям выбранной территории с предложением зимних строительных работ.';if(n.previewRecord)return 'Рекламное предложение и варианты конкретного объявления.';if(n.image)return 'Исходный креатив и связанные условные форматы объявления.';if(n.projectLanding||/посадоч/.test(t))return 'Страница предложения; отслеживание звонков и форм требует проверки.';if(/таргетинг/.test(t))return 'Кого, где и по каким условиям ищет эта группа.';if(/минус/.test(t))return 'Исключения, ограничивающие нерелевантные запросы.';if(/ключ|фраз/.test(t))return 'Условия, по которым ищем подходящий спрос.';if(/сегмент|аудитор/.test(t))return 'Условия для выбранных аудиторий; отсутствие ответа API не доказывает отключение.';return ''}
function detail(n,virtualAnchor=null){
 if(!n)return;if(!detailEl.classList.contains('open'))detailReturnFocus=document.activeElement;selected=virtualAnchor||n.id;const box=document.getElementById('detailContent'),badge=document.getElementById('detailState'),st=detailStatus(n);badge.dataset.state=st.kind;badge.textContent=st.label;document.getElementById('detailCrumbs').textContent=breadcrumb(n);document.getElementById('detailTitle').textContent=n.title;const m=document.getElementById('moderationState');m.hidden=!n.previewRecord;m.textContent=n.previewRecord?'⚪ Модерация не подтверждена':'';
 box.innerHTML=(entityGoal(n)?'<p class="entity-goal">'+esc(entityGoal(n))+'</p>':'')+(n.sub?'<p>'+esc(depths.get(n.id)===1&&n.type!=='plan'?n.sub.replace(/\s*·\s*черновик\b/gi,''):n.sub)+'</p>':'');if(n.planBudget){const p=document.createElement('p');p.textContent='План января: '+n.planBudget.toLocaleString('ru-RU')+' ₽ с НДС; не фактический лимит кабинета.';box.appendChild(p)}if(n.apiNote){const p=document.createElement('p');p.textContent=n.apiNote;box.appendChild(p)}if(n.id===rootId){const a=document.createElement('a');a.textContent='Внешняя ссылка: справочник параметров ЕПК (105 полей)';a.href=TARGETING_CATALOG;a.target='_blank';a.rel='noopener';box.appendChild(a)}
 if(n.items?.length){const ul=document.createElement('ul');for(const i of n.items){const li=document.createElement('li');li.textContent=i;ul.appendChild(li)}box.appendChild(ul)}
 if(n.image){const img=document.createElement('img');img.src=n.image;img.alt=n.title;img.onclick=()=>{closeDetail();openImage(n.image)};box.appendChild(img);}
 if(previewRecordFor(n)){const b=document.createElement('button');b.className='landing-card';b.textContent='Предпросмотр этого объявления';b.onclick=()=>showAdPreview(n);box.appendChild(b)}
 if(n.url){const a=document.createElement('a');a.textContent=n.projectLanding?'Внешняя ссылка: проектная посадочная ↗':'Внешняя ссылка: источник ↗';a.href=n.url;a.target='_blank';a.rel='noopener';if(n.projectLanding)a.className='landing-card';box.appendChild(a)}if(n.projectLinks?.length){const h=document.createElement('h3');h.textContent='Закреплённые ссылки проекта';box.appendChild(h);for(const q of n.projectLinks){const a=document.createElement('a');a.href=q.url;a.textContent='Внешняя ссылка: '+q.label;a.target='_blank';a.rel='noopener';a.className='landing-card';box.appendChild(a)}}
 if(filteredChildren(n).length){const list=document.createElement('div');list.className='childlist';for(const c of filteredChildren(n)){const b=document.createElement('button');b.textContent=c.title;b.onclick=()=>detail(c,selected);list.appendChild(b)}box.appendChild(list)}
 if(n.source){const p=document.createElement('p');p.className='source-line';p.textContent='Источник: '+n.source;box.appendChild(p)}detailEl.classList.add('open');detailBackdrop.classList.add('open');detailEl.setAttribute('aria-hidden','false');viewport.inert=true;headEl.inert=true;detailEl.scrollTop=0;for(const e of nodesLayer.children)e.classList.toggle('selected',e.dataset.id===selected);detailClose.focus({preventScroll:true})
}
const isPreview=n=>Boolean(n?.image&&previewRecordFor(n));
const formatsNetwork=[
 ["Горизонтальный","horizontal full",true,true],["Горизонтальный компактный","horizontal tiny",true,false],["Квадратный","square headonly",true,false],["Вертикальный","vertical full",true,true],["Широкий баннер","wide",true,false],["Мобильный узкий","mobile",false,false],["Полноэкранный","fullscreen",true,true],["Нативный текстовый","mobile",false,true]
];
const formatsSearch=[["Поиск: заголовок и текст","search-format",false,true],["Поиск: компактный","search-format",false,false],["Поиск: расширенное место для дополнительных элементов","search-format",false,true]];
function showAdPreview(n){
 const ctx=previewRecordFor(n);if(!ctx)return;
 const {ad,record:r,pictureIndex}=ctx;detail(ad,n.id);
 const box=document.getElementById('detailContent');box.replaceChildren();
 const mk=(tag,text,cls)=>{const e=document.createElement(tag);if(text)e.textContent=text;if(cls)e.className=cls;return e};
 box.append(mk('h2','Предпросмотр объявления'),mk('p','Условные форматы. Яндекс может выбирать и сочетать варианты; фиксированный фактический показ не подтверждён.'));
 if(r.draft)box.append(mk('p','Черновик / показы не включены','field-state'));
 
 const controls=mk('div','','ad-preview-controls'),selectors={};let selection={headline:0,text:0,image:pictureIndex};
 for(const [key,label,values] of [['headline','Заголовок',r.headlines],['text','Текст',r.texts],['image','Изображение',r.pictures]]){
  const wrap=mk('label',label),sel=mk('select');sel.setAttribute('aria-label',label);const valuesOrMissing=values.length?values:['Не установлено / не подтверждено'];valuesOrMissing.forEach((v,i)=>{const o=mk('option',typeof v==='string'?v:v.name);o.value=String(i);sel.append(o)});sel.value=String(selection[key]);sel.disabled=!values.length;sel.onchange=()=>{selection[key]=Number(sel.value);draw()};wrap.append(sel);controls.append(wrap);selectors[key]=sel
 }
 box.append(controls);const original=mk('div','','ad-original'),cards=mk('div','','gallery-grid ad-preview-formats'),fields=mk('div','','ad-preview-fields');box.append(original,cards,fields);
 function draw(){
  const h=r.headlines[selection.headline]||'',t=r.texts[selection.text]||'',pic=r.pictures[selection.image],asset=previewAsset(pic),network=r.channel==='network';original.replaceChildren();if(asset){const im=mk('img');im.src=asset;im.alt=pic.name;original.append(im,mk('p','Исходная копия: '+pic.name))}else original.append(mk('p',network?'Изображение не установлено / копия недоступна':'Поиск: фактические изображения не установлены'));
  cards.replaceChildren();for(const [name,cls,withImage,withText] of network?formatsNetwork:formatsSearch){const card=mk('article','','preview-card');card.append(mk('h3',name));const unit=mk('div','','ad '+cls);if(withImage){if(asset){const im=mk('img');im.src=asset;im.alt=pic.name;unit.append(im)}else unit.append(mk('div','Нет изображения','video-empty'))}const copy=mk('div','','ad-copy');if(r.domain)copy.append(mk('div',r.domain+' · РЕКЛАМА','ad-domain'));copy.append(mk('div',h||'Заголовок не подтверждён','ad-head'));if(withText)copy.append(mk('div',t||'Текст не подтверждён','ad-body'));unit.append(copy);card.append(unit);cards.append(card)}
  if(network){const v=mk('article','','preview-card');v.append(mk('h3','Видео'),mk('div',r.extras==='empty'?'Видео не установлено':'Видео не подтверждено','video-empty'));cards.append(v)}
  fields.replaceChildren(mk('h3','Дополнительные поля'),mk('p',r.extras==='empty'?'AdExtensions = []; SitelinkSetId = null; VideoExtensions = null (частичная диагностика).':'Дополнительные поля не подтверждены / синтетический пример.'),mk('p','Точный отображаемый путь, сведения об организации, цена и другие неподтверждённые поля не добавлены.'),mk('p',(r.source||'Синтетический пример')+(r.imageEvidence?' · '+r.imageEvidence:''),'source-line'));
 }
 draw();
}
function warm(frames=100){energy=Math.max(energy,frames);if(!raf)raf=requestAnimationFrame(loop)}
function loop(){raf=0;if(energy>0||drag?.active){const frameStart=performance.now();stepPhysics(.85);if(performance.now()-frameStart<FRAME_BUDGET_MS)stepPhysics(.85);if(followOverview||followFocus){const target=cameraTarget(followOverview?visible.map(n=>n.id):focusIds);fitLimited=!target.fullyFits;scale=target.scale;pan.x=target.pan.x;pan.y=target.pan.y}paint();energy=Math.max(0,energy-1);if(energy>0||drag?.active)raf=requestAnimationFrame(loop)}}
function screen(p){return{x:pan.x+p.x*scale,y:pan.y+p.y*scale}}
let cameraRaf=0,fitGeneration=0,fitLimited=false,overviewMode=false,followOverview=false,followFocus=false,focusIds=null,inertiaRaf=0,inertiaStrength=100;
function minimumScale(){
 const r=viewport.getBoundingClientRect();return overviewFloor(treeBounds(visible.map(n=>n.id)),r.width,r.height,34,Math.min(...visible.map(n=>sizeOf(n).w)))
}
function cancelInertia(){if(inertiaRaf){cancelAnimationFrame(inertiaRaf);inertiaRaf=0}}
function cancelCamera(){cancelInertia();followOverview=false;followFocus=false;fitLimited=false;fitGeneration++;if(cameraRaf){cancelAnimationFrame(cameraRaf);cameraRaf=0}}
function cameraTarget(ids,padding=34){const r=viewport.getBoundingClientRect(),minD=Math.min(...ids.map(id=>sizeOf(byId.get(id)).w)),floor=overviewMode?minimumScale():focusedFloor(r.width,r.height,treeBounds(overviewIds()),minD,Math.min(...visible.map(n=>sizeOf(n).w)));return cameraFor(treeBounds(ids),r.width,r.height,padding,floor)}
function setCamera(target){scale=target.scale;pan.x=target.pan.x;pan.y=target.pan.y;paint()}
function fitVisible(){cancelCamera();overviewMode=true;followOverview=true;const target=cameraTarget(visible.map(n=>n.id));fitLimited=!target.fullyFits;setCamera(target)}
function animateFit(ids){
 cancelCamera();overviewMode=false;focusIds=ids;const target=cameraTarget(ids);fitLimited=!target.fullyFits;const origin={scale,pan:{...pan}},generation=fitGeneration,start=performance.now();
 function frame(now){if(generation!==fitGeneration)return;const t=Math.min(1,(now-start)/280),ease=t*t*(3-2*t);setCamera({scale:origin.scale+(target.scale-origin.scale)*ease,pan:{x:origin.pan.x+(target.pan.x-origin.pan.x)*ease,y:origin.pan.y+(target.pan.y-origin.pan.y)*ease}});if(t<1)cameraRaf=requestAnimationFrame(frame);else{cameraRaf=0;followFocus=true}}
 cameraRaf=requestAnimationFrame(frame)
}
function toggle(id){closeDetail();if(id===rootId){resetRootBranch();render();warm(90);animateFit(overviewIds());return}const expanded=!opened.has(id);if(toggleTree(id)){render();warm(140);animateFit(fitIdsFor(id,expanded))}}
function openCollapsed(id){gate.cancel();closeDetail();if(openCollapsedTree(id)){render();warm(140);animateFit(fitIdsFor(id,true))}}
const gate=new TapGate(id=>{const n=byId.get(id);if(isPreview(n)){showAdPreview(n);return}if(selected===id&&detailEl.classList.contains('open'))closeDetail();else detail(n)},id=>toggle(id));
function render(){
 nodesLayer.textContent='';
 for(const n of visible){
  const el=document.createElement('section'),sz=sizeOf(n);
  el.className='node '+n.type+' '+channelOf(n)+(selected===n.id?' selected':'');el.dataset.id=n.id;el.style.width=sz.w+'px';el.style.height=sz.h+'px';
  el.style.setProperty('--diameter',sz.w+'px');el.style.setProperty('--label-size',(sz.w*TYPE_SCALE.h1)+'px');el.style.setProperty('--secondary-size',(sz.w*TYPE_SCALE.h2)+'px');
  el.tabIndex=0;el.title=n.title;el.setAttribute('role','button');el.setAttribute('aria-label',n.title+(n.id!==rootId&&n.children.length?'. Дважды: раскрыть или свернуть':''));
  if(n.id!==rootId&&filteredChildren(n).length)el.setAttribute('aria-expanded',String(opened.has(n.id)));
  const kind=iconKind(n);el.innerHTML='<span class="node-icon" style="order:0">'+(n.id===rootId&&n.brandAsset?'<img class="brand-symbol" alt="Эко-Сити" src="'+esc(n.brandAsset)+'">':esc(emojiFor(n)))+'</span><h2 style="order:1">'+esc(canvasTitle(n))+'</h2><span class="label" style="order:2">'+esc(secondaryLine(n))+'</span>'+((depths.get(n.id)===1||n.type==='plan')?'<span class="node-status" aria-label="Статус">'+(n.type==='plan'?'◌':'■')+'</span>':'');if(n.image){el.classList.add('has-thumb','media-petal');const img=document.createElement('img');img.className='node-thumb';img.style.order='0';img.alt=n.title;img.draggable=false;const apply=a=>{const title=mediaRect(sz.w,a,.72),icon=mediaRect(sz.w,a,.94);el.style.setProperty('--media-w',title.w+'px');el.style.setProperty('--media-h',title.h+'px');el.style.setProperty('--media-icon-w',icon.w+'px');el.style.setProperty('--media-icon-h',icon.h+'px');el.style.setProperty('--media-label-y',(sz.w/2+title.h/2+sz.w*.018)+'px');const y=title.h/2+sz.w*.15;el.style.setProperty('--media-label-w',(2*Math.sqrt(Math.max(0,(sz.w/2)**2-y*y)))+'px')};apply(n.mediaAspect||1);img.addEventListener('load',()=>{if(img.naturalWidth&&img.naturalHeight)apply(img.naturalWidth/img.naturalHeight)});img.src=n.image;el.insertBefore(img,el.firstChild)}
  if(indicatorVisible(n)){const exp=document.createElement('span');exp.className='exp';exp.textContent='+';exp.tabIndex=0;exp.setAttribute('role','button');exp.setAttribute('aria-label','Раскрыть '+n.title);exp.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();e.stopPropagation();openCollapsed(n.id)}});el.appendChild(exp);el._exp=exp}
  el.addEventListener('keydown',e=>{if(e.target!==el)return;if(e.key==='Enter'){e.preventDefault();if(isPreview(n))showAdPreview(n);else detail(n)}else if(e.key===' '){e.preventDefault();toggle(n.id)}});
  nodesLayer.appendChild(el)
 }
 paint()
}

const ringCache=new Map(),edgeCache=new Map();
function svgCached(cache,id,tag,layer){let el=cache.get(id);if(!el){el=document.createElementNS("http://www.w3.org/2000/svg",tag);cache.set(id,el);layer.appendChild(el)}el.style.display="";return el}
function clipVisible(x,y,r,w,h,margin=60){return x+r>=-margin&&x-r<=w+margin&&y+r>=-margin&&y-r<=h+margin}
function edgeVisible(x1,y1,x2,y2,w,h,margin=20){return Math.max(x1,x2)>=-margin&&Math.min(x1,x2)<=w+margin&&Math.max(y1,y2)>=-margin&&Math.min(y1,y2)<=h+margin}
function pruneSvg(cache,used,live){for(const [id,el] of cache){if(!live.has(id)){el.remove();cache.delete(id)}else if(!used.has(id))el.style.display="none"}}

function paint(){
 const r=viewport.getBoundingClientRect();svg.setAttribute('width',r.width);svg.setAttribute('height',r.height);rings.setAttribute('width',r.width);rings.setAttribute('height',r.height);const bounds={},live=new Set(visible.map(n=>n.id)),usedRings=new Set(),usedEdges=new Set(),minD=Math.min(...visible.map(n=>sizeOf(n).w)),stage=graphLOD(scale,minD);if(viewport.dataset.lod!==stage)viewport.dataset.lod=stage;
 for(const e of nodesLayer.children){
  const b=bodies.get(e.dataset.id);if(!b)continue;const p=screen(b),sz=b.r*2*scale,onscreen=clipVisible(p.x,p.y,Math.max(b.c,Math.hypot(viewSettings.iconX,viewSettings.iconY)*b.r/100+.32*b.r)*scale,r.width,r.height);if(e._onscreen!==onscreen){e.style.visibility=onscreen?'visible':'hidden';e._onscreen=onscreen}if(onscreen){if(e._lastScale!==scale){e.style.transformOrigin='top left';e.style.transform='scale('+scale+')';e._lastScale=scale}e.style.left=(p.x-sz/2)+'px';e.style.top=(p.y-sz/2)+'px'}
  bounds[e.dataset.id]={x:p.x,y:p.y,r:sz/2};const n=byId.get(e.dataset.id);if(onscreen&&stage!=='lines'&&(!n.image||stage==='circles')){const ring=svgCached(ringCache,n.id,'circle',rings);usedRings.add(n.id);ring.setAttribute('cx',p.x);ring.setAttribute('cy',p.y);ring.setAttribute('r',sz/2);ring.setAttribute('fill','none');ring.setAttribute('stroke',ringColor(n));ring.setAttribute('stroke-width',DASH_STYLE.width);if(n.type==='plan'){ring.setAttribute('stroke-dasharray',DASH_STYLE.dash+' '+DASH_STYLE.gap)}else ring.removeAttribute('stroke-dasharray')}
  const exp=e._exp,parent=bodies.get(parents.get(e.dataset.id));if(!n.image){const pos=iconPosition(b,null,stage);e.style.setProperty('--icon-x',(b.r+pos.x)+'px');e.style.setProperty('--icon-y',(b.r+pos.y)+'px')}
  if(exp&&parent){const p=plusPosition(b,parent,stage);exp.style.left=(b.r+p.x)+'px';exp.style.top=(b.r+p.y)+'px'}
 }
 for(const n of visible){const a=bounds[parents.get(n.id)],b=bounds[n.id];if(!a||!b)continue;const [x1,y1,x2,y2]=visualEdge(a,b,stage);if(!edgeVisible(x1,y1,x2,y2,r.width,r.height))continue;const path=svgCached(edgeCache,n.id,'path',svg);usedEdges.add(n.id);path.setAttribute('d','M '+x1+' '+y1+' L '+x2+' '+y2);path.setAttribute('class',n.type+' '+channelOf(n));path.setAttribute('stroke-width',DASH_STYLE.width);if(n.type==='plan')path.setAttribute('stroke-dasharray',DASH_STYLE.dash+' '+DASH_STYLE.gap);else path.removeAttribute('stroke-dasharray')}
 pruneSvg(ringCache,usedRings,live);pruneSvg(edgeCache,usedEdges,live);const note=document.getElementById('filterNote'),summary=filterSummary();if(note.textContent!==summary)note.textContent=summary;
 const fits=positionDetail();document.getElementById('status').textContent=fits?(fitLimited?'Минимум для различимых значков / заголовков · вся ветка не помещается, перемещайте карту':'Узлов: '+visible.length+' · '+Math.round(scale*100)+'% · '+({details:'детали',titles:'заголовки',icons:'иконки',circles:'круги',lines:'линии'})[stage]+' · tap — детали · двойной tap — ветка'):'Нет свободной области для деталей: уменьшите масштаб или переместите карту.'
}
function startInertia(sample,now){
 cancelInertia();if(!sample||now-sample.time>180||inertiaStrength===0)return;
 const age=Math.max(0,now-sample.time),fade=Math.exp(-age/240),r=viewport.getBoundingClientRect(),limit=Math.min(1200,Math.max(180,Math.hypot(r.width,r.height)*1.25));let vx=sample.vx*fade,vy=sample.vy*fade,last=now,travel=0;const start=now;
 function frame(t){inertiaRaf=0;if(pointers.size||t-start>2400||travel>=limit)return;const q=inertiaStep(vx,vy,t-last,inertiaStrength);last=t;vx=q.vx;vy=q.vy;const dist=Math.hypot(q.dx,q.dy),k=dist>0?Math.min(1,(limit-travel)/dist):0;travel+=dist*k;pan.x+=q.dx*k;pan.y+=q.dy*k;paint();if(!q.done&&travel<limit)inertiaRaf=requestAnimationFrame(frame)}
 if(Math.hypot(vx,vy)>=.018)inertiaRaf=requestAnimationFrame(frame)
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
 pinchUsed=false;const id=e.target.closest('.node')?.dataset.id,plus=!!e.target.closest('.exp');gesture={type:'single',p,px:pan.x,py:pan.y,id,plus,moved:false,velocity:{x:p.x,y:p.y,time:performance.now(),vx:0,vy:0}};
 if(id&&!plus){const b=bodies.get(id);drag={id,active:false,x:b.x,y:b.y}}else{gate.cancel();if(!plus)closeDetail()}
});
viewport.addEventListener('pointermove',e=>{
 if(!pointers.has(e.pointerId))return;const p=point(e);pointers.set(e.pointerId,p);
 if(pointers.size>=2){const next=makePinch();if(gesture?.type==='pinch'){const prev=gesture;zoom(next.distance/prev.distance,prev.cx,prev.cy);pan.x+=next.cx-prev.cx;pan.y+=next.cy-prev.cy;paint()}gesture=next;return}
 if(pinchUsed||gesture?.type!=='single')return;const dx=p.x-gesture.p.x,dy=p.y-gesture.p.y;
 if(!gesture.moved&&Math.hypot(dx,dy)>(e.pointerType==='touch'?6:3)){gesture.moved=true;gate.cancel();closeDetail()}
 if(!gesture.moved||gesture.plus)return;
 if(drag){drag.active=true;const b=bodies.get(drag.id);b.x=drag.x+dx/scale;b.y=drag.y+dy/scale;b.vx=b.vy=0;warm(10)}
 else{gesture.velocity=panVelocity(gesture.velocity,p,performance.now());pan.x=gesture.px+dx;pan.y=gesture.py+dy;paint()}
});
function endPointer(e){
 if(!pointers.has(e.pointerId))return;pointers.delete(e.pointerId);
 if(e.type==='pointercancel'){gate.cancel();releaseDrag();gesture=null;warm(100);if(!pointers.size)pinchUsed=false;return}
 if(pinchUsed){releaseDrag();if(!pointers.size){gesture=null;pinchUsed=false}return}
 const g=gesture;
 if(drag?.active){releaseDrag();warm(210)}
 else if(g?.id&&!g.moved){releaseDrag();if(g.plus)openCollapsed(g.id);else gate.tap(g.id)}
 else if(g?.moved&&!g.id&&!g.plus&&!pointers.size)startInertia(g.velocity,performance.now());
 if(!pointers.size){gesture=null;releaseDrag()}
}
viewport.addEventListener('pointerup',endPointer);viewport.addEventListener('pointercancel',endPointer);viewport.addEventListener('dblclick',e=>e.preventDefault());
document.addEventListener('pointerdown',()=>cancelInertia());
function centerZoom(f){const r=viewport.getBoundingClientRect();zoom(f,r.width/2,r.height/2)}
document.getElementById('minus').onclick=()=>centerZoom(.82);document.getElementById('plus').onclick=()=>centerZoom(1.22);document.getElementById('fit').onclick=()=>{fitVisible()};
function initial(){cancelCamera();overviewMode=false;focusIds=null;gate.cancel();closeDetail();opened=new Set([rootId]);bodies.clear();releaseDrag();rootHome={x:0,y:0};collect();settle(100);render();fitVisible();warm(70)}
document.getElementById('home').onclick=()=>{gate.cancel();closeDetail();resetRootBranch();render();warm(100);animateFit(overviewIds())};document.getElementById('fold').onclick=()=>{gate.cancel();closeDetail();resetRootBranch();render();warm(100);animateFit(overviewIds())};
document.getElementById('reset').onclick=initial;
document.getElementById('inertia').oninput=e=>{cancelInertia();inertiaStrength=Number(e.target.value);document.getElementById('inertiaValue').textContent=inertiaStrength+'%'};
const prefs=document.getElementById('mapSettings'),prefsBtn=document.getElementById('settingsButton'),settingsCarousel=document.getElementById('settingsCarousel'),settingsSectors=[...settingsCarousel.querySelectorAll('.settings-sector')],settingsDots=[...prefs.querySelectorAll('[data-settings-sector]')],settingsPrev=document.getElementById('settingsPrev'),settingsNext=document.getElementById('settingsNext'),settingsPosition=document.getElementById('settingsPosition');
let settingsIndex=0,settingsScrollRaf=0;
function settingsOffset(i){const c=settingsCarousel.getBoundingClientRect(),r=settingsSectors[i].getBoundingClientRect();return settingsCarousel.scrollLeft+r.left-c.left}
function nearestSettingsSector(){if(prefs.hidden)return settingsIndex;return settingsSectors.reduce((best,_,i)=>Math.abs(settingsOffset(i)-settingsCarousel.scrollLeft)<Math.abs(settingsOffset(best)-settingsCarousel.scrollLeft)?i:best,0)}
function updateSettingsNav(i){settingsIndex=Math.max(0,Math.min(settingsSectors.length-1,i));settingsPrev.disabled=settingsIndex===0;settingsNext.disabled=settingsIndex===settingsSectors.length-1;settingsPosition.textContent=(settingsIndex+1)+' / '+settingsSectors.length;for(const b of settingsDots){const active=Number(b.dataset.settingsSector)===settingsIndex;b.setAttribute('aria-current',active?'true':'false');b.classList.toggle('current',active)}}
function goSettingsSector(i,smooth=false){i=Math.max(0,Math.min(settingsSectors.length-1,i));updateSettingsNav(i);settingsCarousel.scrollTo({left:settingsOffset(i),behavior:smooth?'smooth':'auto'})}
settingsPrev.onclick=()=>goSettingsSector(settingsIndex-1);settingsNext.onclick=()=>goSettingsSector(settingsIndex+1);for(const b of settingsDots)b.onclick=()=>goSettingsSector(Number(b.dataset.settingsSector));
settingsCarousel.addEventListener('scroll',()=>{if(!settingsScrollRaf)settingsScrollRaf=requestAnimationFrame(()=>{settingsScrollRaf=0;updateSettingsNav(nearestSettingsSector())})},{passive:true});
settingsCarousel.addEventListener('keydown',e=>{if(e.target!==settingsCarousel)return;if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.preventDefault();goSettingsSector(settingsIndex+(e.key==='ArrowRight'?1:-1))}});
prefsBtn.onclick=()=>{cancelCamera();prefs.hidden=!prefs.hidden;prefsBtn.setAttribute('aria-expanded',String(!prefs.hidden));if(!prefs.hidden)requestAnimationFrame(()=>goSettingsSector(settingsIndex,false))};document.getElementById('closeSettings').onclick=()=>{prefs.hidden=true;prefsBtn.setAttribute('aria-expanded','false');prefsBtn.focus()};
updateSettingsNav(0);
for(const [id,k,suffix] of [['textThreshold','textPx',' px'],['iconThreshold','iconPx',' px'],['iconOffsetX','iconX','%'],['iconOffsetY','iconY','%'],['springLength','links','%']]){document.getElementById(id).oninput=e=>{cancelCamera();viewSettings[k]=Number(e.target.value);document.getElementById(id+'Value').textContent=viewSettings[k]+suffix;if(k==='links')warm(100);const r=viewport.getBoundingClientRect();if(scale<minimumScale())zoom(1,r.width/2,r.height/2);else paint()}}
document.getElementById('all').onclick=()=>{if(filterAllowed.size>500){document.getElementById('status').textContent='Больше 500 узлов: используйте фильтр или раскрывайте ветки по одной';return}gate.cancel();closeDetail();byId.forEach(n=>{if(filteredChildren(n).length&&filterAllowed.has(n.id))opened.add(n.id)});collect();render();fitVisible();warm(200)};
document.getElementById('viewFilter').onchange=e=>{gate.cancel();closeDetail();cancelCamera();changeFilter(e.target.value);render();warm(100);document.getElementById('filterNote').textContent=filterSummary();if(visible.length===1)animateFit([rootId])};
function resize(){const wasOverview=followOverview;cancelCamera();viewport.style.top=document.getElementById('head').offsetHeight+'px';if(wasOverview&&visible.length){fitVisible();return}if(visible.length&&scale<minimumScale()){const r=viewport.getBoundingClientRect();zoom(1,r.width/2,r.height/2)}else paint()}window.addEventListener('resize',resize);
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
  data=next;byId.clear();parents.clear();depths.clear();textFitCache.clear();index(data);filterMode='all';refreshFilter();document.getElementById('viewFilter').value='all';document.getElementById('filterNote').textContent=filterSummary();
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
