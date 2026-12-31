/* Reusable, offline synthetic preview of Direct ResponsiveAd. No transport, no upload. */
(function(root,factory){const v=factory();if(typeof module==="object"&&module.exports){module.exports=v}else root.AdPreview=v})(globalThis,function(){
"use strict";
const NETWORK=[
 {id:"horizontal",name:"Горизонтальный · полный",class:"horizontal",image:true,title:true,text:true,cta:true,path:true,callouts:2},
 {id:"horizontal-short",name:"Горизонтальный · краткий",class:"horizontal short",image:true,title:true,path:true},
 {id:"square",name:"Квадрат · заголовок",class:"square",image:true,title:true,path:true},
 {id:"vertical",name:"Вертикальный · полный",class:"vertical",image:true,title:true,text:true,cta:true,path:true,callouts:2,links:2},
 {id:"wide",name:"Широкий баннер",class:"wide",image:true,title:true,path:true},
 {id:"mobile",name:"Мобильный компактный",class:"mobile",title:true,cta:true},
 {id:"fullscreen",name:"Мобильный полноэкранный",class:"fullscreen",image:true,title:true,text:true,cta:true,path:true,callouts:2,links:2},
 {id:"text",name:"Текстовый компактный",class:"text-only",title:true,text:true,path:true,callouts:1},
];
const SEARCH=[
 {id:"search-expanded",name:"Поиск · расширенный десктоп",class:"search expanded",title:true,text:true,path:true,callouts:4,links:8,desc:true,business:true},
 {id:"search-standard",name:"Поиск · обычный",class:"search standard",title:true,text:true,path:true,callouts:3,links:4,business:true},
 {id:"search-minimal",name:"Поиск · минималистичный",class:"search minimal",title:true,text:true},
];
const charCount=s=>Array.from(String(s)).length;
const escape=s=>String(s??"").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll("\"","&quot;").replaceAll("'","&#39;");
const safeImage=src=>typeof src==="string"&&(/^\/static\/[A-Za-z0-9._-]+\.(svg|png|jpe?g|webp)$/.test(src)||/^data:image\/(?:png|jpeg|webp|svg\+xml);base64,[A-Za-z0-9+/=]+$/.test(src))?src:null;
const mockUrl=s=>{try{const u=new URL(s);return u.protocol==="https:"&&u.hostname==="example.invalid"&&!u.username&&!u.password}catch{return false}};
function validate(ad){
 const errors=[];
 function check(v,label,max,min=1){if(typeof v!=="string"||charCount(v)<min||charCount(v)>max)errors.push(label+": длина")}
 function arr(v,label,max,min=0){if(!Array.isArray(v)||v.length<min||v.length>max){errors.push(label+": количество");return []}return v}
 const heads=arr(ad.headlines,"Titles",7,1),texts=arr(ad.texts,"Texts",3,1),assets=arr(ad.images,"AdImageHashes",5),links=arr(ad.sitelinks,"SitelinkSetId",8),calls=arr(ad.callouts,"AdExtensionIds",50);
 heads.forEach((v,i)=>{check(v,"Заголовок "+(i+1),56);if(typeof v==="string"&&v.split(/\s+/).some(w=>charCount(w)>22))errors.push("Заголовок: длинное слово")});
 texts.forEach((v,i)=>{check(v,"Текст "+(i+1),81);if(typeof v==="string"&&v.split(/\s+/).some(w=>charCount(w)>23))errors.push("Текст: длинное слово")});
 check(ad.href,"Href",1024);if(!mockUrl(ad.href))errors.push("В синтетическом примере используй example.invalid");
 check(ad.displayPath,"DisplayUrlPath",20);
 if(typeof ad.displayPath==="string"&&(!/^[\p{L}\d№%#/-]+$/u.test(ad.displayPath)||/--|\/\//.test(ad.displayPath)))errors.push("DisplayUrlPath: символы");
 assets.forEach(a=>{if(!a||!safeImage(a.src)||!a.name)errors.push("Изображение: только локальный макет")});
 calls.forEach((v,i)=>check(v,"Уточнение "+(i+1),25));
 if(calls.reduce((n,v)=>n+charCount(v),0)>132)errors.push("Уточнения: сумма более 132");
 const visited=new Set();
 links.forEach((l,i)=>{if(!l){errors.push("Быстрая ссылка");return}check(l.title,"Быстрая ссылка "+(i+1),30);check(l.description,"Описание ссылки "+(i+1),60);if(!mockUrl(l.href)||visited.has(l.href))errors.push("Быстрые ссылки: отдельные демо URL");visited.add(l.href)});
 if(new Set(heads).size!==heads.length||new Set(texts).size!==texts.length)errors.push("Повтор заголовков или текстов");
 if(ad.business?.id!==null)errors.push("BusinessId: не подставлять неподтверждённый ID");
 return {ok:errors.length===0,errors,counts:{headlines:heads.length,texts:texts.length,images:assets.length,sitelinks:links.length,callouts:calls.length}};
}
function select(ad,selection={}){
 const pick=(list,i)=>list[Math.max(0,Math.min(list.length-1,Number.isInteger(i)?i:0))];
 return {headline:pick(ad.headlines,selection.headline),text:pick(ad.texts,selection.text),image:pick(ad.images,selection.image)};
}
function truncateCalls(values,limit){
 let total=0;return values.filter(v=>{const len=charCount(v);if(total+len>limit)return false;total+=len;return true});
}
function card(ad,selection,format){
 const p=select(ad,selection),image=safeImage(p.image?.src);
 const path=format.path?"<div class=\"ad-path\">"+escape(ad.domain)+"/"+escape(ad.displayPath)+"</div>":"";
 const title=format.title?"<div class=\"ad-title\">"+escape(p.headline)+"</div>":"";
 const body=format.text?"<div class=\"ad-text\">"+escape(p.text)+"</div>":"";
 const calls=format.callouts?truncateCalls(ad.callouts.slice(0,format.callouts),format.class.includes("mobile")?76:132):[];
 const callouts=calls.length?"<div class=\"ad-calls\">"+calls.map(v=>"<span>"+escape(v)+"</span>").join("")+"</div>":"";
 const links=format.links?ad.sitelinks.slice(0,format.links):[];
 const sitelinks=links.length?"<div class=\"ad-links "+(format.desc?"desc":"")+"\">"+links.map(l=>"<div class=\"ad-link\"><strong>"+escape(l.title)+"</strong>"+(format.desc?"<small>"+escape(l.description)+"</small>":"")+"</div>").join("")+"</div>":"";
 const business=format.business&&ad.business?"<div class=\"ad-business\">"+escape(ad.business.name)+" · "+escape(ad.business.addressLabel)+"<small>Карточка организации: макет, ID не подтверждён</small></div>":"";
 const cta=format.cta?"<span class=\"ad-cta\">"+escape(ad.cta)+"</span>":"";
 const media=format.image?(image?"<div class=\"ad-img\"><img src=\""+escape(image)+"\" alt=\""+escape(p.image.name)+"\"></div>":"<div class=\"ad-img missing\">Нет изображения</div>"):"";
 const marks=["Заголовок",format.text?"Текст":null,format.image?"Фото":null,format.path?"Путь":null,calls.length?"Уточнения "+calls.length:null,links.length?"Быстрые ссылки "+links.length:null,format.desc?"Описания":null,business?"Организация":null,format.cta?"CTA":null].filter(Boolean);
 return "<article class=\"format-card\" data-format=\""+escape(format.id)+"\"><header><h3>"+escape(format.name)+"</h3><span>СИНТЕТИЧЕСКИЙ МАКЕТ</span></header><div class=\"ad-unit "+format.class+"\">"+media+"<div class=\"ad-copy\"><span class=\"ad-label\">Реклама · демо</span>"+path+title+body+callouts+sitelinks+business+cta+"</div></div><footer>"+marks.map(m=>"<span>"+escape(m)+"</span>").join("")+"</footer></article>";
}
function cards(ad,selection={},channel="network"){
 if(!["network","search"].includes(channel))throw new Error("Неизвестный канал");
 const formats=channel==="network"?NETWORK:SEARCH;
 let html=formats.map(f=>card(ad,selection,f)).join("");
 if(channel==="network")html+="<article class=\"format-card video-absent\" data-format=\"video\"><header><h3>Видео · отсутствует</h3><span>НЕ УСТАНОВЛЕНО</span></header><div class=\"video-slot\">▶<b>Видео или ролик не добавлен</b><small>Проверить отдельный вариант при наличии подтверждённого материала.</small></div><footer><span>VideoExtensionIds</span><span>0/6</span></footer></article>";
 return html
}
function fromMindmapPreview(n,fields){
 // Existing v9 image node data only: preserve known text/image and do not invent additions.
 return {headlines:[...(fields.heads||[])],texts:[...(fields.texts||[])],images:n.image&&safeImage(n.image)?[{src:n.image,name:n.title}]:[],domain:fields.domain||"",displayPath:"",href:"",sitelinks:[],callouts:[],business:null,cta:"Узнать больше"};
}
return {NETWORK,SEARCH,validate,select,card,cards,fromMindmapPreview,charCount,safeImage};
});
