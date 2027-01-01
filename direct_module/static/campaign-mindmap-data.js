/* Synthetic fixture; no real client IDs, keys or ad image bytes. */
"use strict";
const DEMO_IMAGE = "/static/campaign-mindmap-demo.svg";
function leaf(id,title,sub,items=[],type="info",extra={}) {
  return {id,title,sub,items,type,children:[],...extra};
}
function node(id,title,sub,children,type="info",extra={}) {
  return {id,title,sub,type,children,...extra};
}
function reasonPath(val) {
  try {
    const url=new URL(val);
    if(url.protocol!=="https:" || url.username || url.password) return null;
    return url;
  } catch { return null; }
}
const makeText=(value,limit=4000)=> typeof value==="string"&&value.length<=limit ? value : "";
const requiredText=(value,limit=255)=>{
  const s=makeText(value,limit);
  if(!s.trim())throw new Error("Пустое или слишком длинное текстовое поле");
  return s;
};
function strictList(value,max,min=0) {
  if(!Array.isArray(value)||value.length>max||value.length<min)throw new Error("Неверный размер списка");
  return value;
}
function makeAd(c,g,a,ai,gi,ci,synthetic) {
  const id="a-"+ci+"-"+gi+"-"+ai;
  const title=requiredText(a.title,56), text=requiredText(a.text,81);
  const domain=reasonPath(a.landing_url);
  if(!domain)throw new Error("Посадочная: ожидается адрес HTTPS");
  const adChildren=[
    leaf(id+"-head","Заголовок",title,[title],"info",{fieldState:"filled"}),
    leaf(id+"-text","Текст",text,[text],"info",{fieldState:"filled"}),
    leaf(id+"-landing","Посадочная",domain.hostname,[domain.href],"info",{fieldState:"filled"})
  ];
  if(c.channel==="network") {
    const source=makeText(a.image_asset_id,80);
    // No implicit fetch of asset URLs; only a bundled synthetic placeholder.
    adChildren.push(node(id+"-creative","Креативы",source?"1 ссылка на ассет":"Не заполнено",
      source?[leaf(id+"-image","Изображение",synthetic?"Пример, не реальный файл":"Ассет указан, файл не загружен",
        [source],"image",{image:DEMO_IMAGE,preview:{heads:[title],texts:[text],domain:domain.hostname,group:g.name}})]:[]));
  }
  const media=adChildren.find(n=>n.id===id+"-creative")?.children||[];
  const previewRecord={id,name:g.name,channel:c.channel,headlines:[title],texts:[text],pictures:media.map(n=>({nodeId:n.id,name:n.title})),domain:domain.hostname,draft:true,extras:"unknown",source:synthetic?"Синтетический пример":"Локальный план, не данные кабинета"};
  return node(id,title,"Объявление · "+(synthetic?"пример":"локальный план"),adChildren,synthetic?"actual":"plan",{previewRecord});
}
function makeGroup(c,g,gi,ci,synthetic) {
  const id="g-"+ci+"-"+gi;
  const name=requiredText(g.name);
  const regs=strictList(g.region_ids,20,1);
  if(!regs.every(x=>Number.isSafeInteger(x)&&x>0))throw new Error("Некорректный ID региона");
  const phrases=strictList(g.keywords,30).map(s=>requiredText(s));
  const negatives=g.negative_keywords===undefined?[]:strictList(g.negative_keywords,100).map(s=>requiredText(s));
  const targeting=node(id+"-target","Таргетинги","Условия показа",[
    leaf(id+"-geo","География","ID регионов",regs.map(String),"info",{fieldState:synthetic?"enabled":"filled"}),
    leaf(id+"-phrase","Ключевые фразы",phrases.length?"Фраз: "+phrases.length:"Не указаны",phrases,"info",{fieldState:phrases.length?(synthetic?"enabled":"filled"):"missing"}),
    leaf(id+"-negative","Минус-фразы",negatives.length?"Фраз: "+negatives.length:"Не указаны",negatives,"info",{fieldState:negatives.length?"filled":"missing"}),
    leaf(id+"-aud","Сегменты","Нет данных в пакете",[], "unknown"),
    leaf(id+"-logic","Логика","Требует сверки перед запуском",
      ["Пакет не доказывает фактическое состояние геолокаций, автотаргетинга и сочетаний условий."],"unknown")
  ]);
  const ads=strictList(g.ads,10,1).map((a,ai)=>makeAd(c,{name},a,ai,gi,ci,synthetic));
  return node(id,name,"Группа · "+ads.length+" объявл.",[
    targeting,node(id+"-ads","Объявления","Список данных",ads)
  ],synthetic?"actual":"plan");
}
function makeCampaign(c,ci,synthetic) {
  if(!["search","network"].includes(c.channel))throw new Error("Неизвестный канал");
  const name=requiredText(c.name);
  const channel=c.channel==="network"?"rsy":"search";
  const type=synthetic&&c.demoState==="saved"?"actual":"plan";
  const groups=strictList(c.groups,8,synthetic&&type==="plan"?0:1).map((g,gi)=>makeGroup(c,g,gi,ci,synthetic));
  const budget=c.weekly_budget_gross_kopecks;
  if(!Number.isSafeInteger(budget)||budget<1)throw new Error("Некорректный бюджет");
  return node("c-"+ci,"РК · "+name,groups.length+" групп · "+(budget/100).toLocaleString("ru-RU")+" ₽ / нед.",
      groups,type,{channel,fieldState:type==="actual"?"disabled":"planned"});
}
function fromPackage(pkg,synthetic=false) {
  if(!pkg||pkg.schema_version!==1||pkg.mode!=="preview_only")throw new Error("Нужен пакет campaign_draft версии 1, preview_only");
  const campaigns=strictList(pkg.campaigns,4,1).map((c,ci)=>makeCampaign(c,ci,synthetic));
  const adCount=pkg.campaigns.reduce((sum,c)=>sum+c.groups.reduce((n,g)=>n+g.ads.length,0),0);
  return node("root",synthetic?"Демонстрационный проект":"Локальный пакет",
    campaigns.length+" РК · "+adCount+" объявл. · "+(synthetic?"синтетика":"план, не снимок кабинета"),
    campaigns,"root");
}
function demoAd(channel,index) {
  return {
    title:channel==="network"?"Начните работы без ожидания":"Подберите услугу рядом",
    text:channel==="network"?"Согласуйте условия выезда и режим работ.":"Уточните доступность, стоимость и условия.",
    image_asset_id: channel==="network"?"demo-image-"+index:null,
    landing_url:"https://example.invalid/demo/"
  };
}
function demoGroup(name,channel,index) {
  return {name,region_ids:[900000+index],keywords:["пример ключевой фразы","пример второго запроса"],ads:[demoAd(channel,index)]};
}
const demoPackage={schema_version:1,mode:"preview_only",campaigns:[
 {name:"РСЯ · жители",channel:"network",demoState:"saved",weekly_budget_gross_kopecks:60000,groups:[demoGroup("Посёлок А","network",1),demoGroup("Посёлок Б","network",2)]},
 {name:"Поиск · жители",channel:"search",demoState:"saved",weekly_budget_gross_kopecks:40000,groups:[demoGroup("Посёлок А","search",3),demoGroup("Посёлок Б","search",4)]},
 {name:"РСЯ · профессионалы",channel:"network",demoState:"saved",weekly_budget_gross_kopecks:60000,groups:[demoGroup("Город · тематические слова","network",5)]},
 {name:"Поиск · профессионалы",channel:"search",demoState:"planned",weekly_budget_gross_kopecks:40000,groups:[]}
]};
let data=fromPackage(demoPackage,true);
