"use strict";
const ads=AdPreviewFixtures,preview=AdPreview;
const by=id=>document.getElementById(id);
let selected={ad:0,headline:0,text:0,image:0},channel="network";
function options(el,values,getLabel){el.replaceChildren();values.forEach((v,i)=>{const o=document.createElement("option");o.value=String(i);o.textContent=getLabel(v,i);el.appendChild(o)})}
function el(tag,text,cls){const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(cls)node.className=cls;return node}
function resetFields(){const a=ads[selected.ad];selected.headline=selected.text=selected.image=0;
 options(by("headline"),a.headlines,(s,i)=>(i+1)+". "+s+" · "+preview.charCount(s)+"/56");
 options(by("text"),a.texts,(s,i)=>(i+1)+". "+s+" · "+preview.charCount(s)+"/81");
 options(by("image"),a.images,(s,i)=>(i+1)+". "+s.name);
}
function details(ad){
 const result=preview.validate(ad),box=by("completeness");box.replaceChildren();
 const rows=[["Заголовки · Titles",ad.headlines.length+"/7","ok"],["Тексты · Texts",ad.texts.length+"/3","ok"],["Изображения · AdImageHashes",ad.images.length+"/5 · макеты","ok"],
 ["Отображаемый путь",preview.charCount(ad.displayPath)+"/20","ok"],["Быстрые ссылки",ad.sitelinks.length+"/8 · тест URL","mock"],["Уточнения",ad.callouts.length+" · "+ad.callouts.reduce((n,x)=>n+preview.charCount(x),0)+" символов","ok"],
 ["Организация · BusinessId","Макет · ID не подтверждён","mock"],["Цена · PriceExtension","Не задана","empty"],["Видео · VideoExtensionIds","0/6 · не установлено","empty"]];
 for(const [name,value,state] of rows){const row=el("div",undefined,"field-row");row.append(el("span",name),el("b",value,"state "+state));box.append(row)}
 box.append(el("p",result.ok?"✓ Локальная проверка длины и количества прошла":"Ошибка: "+result.errors.join("; "),result.ok?"valid":"invalid"));
 const d=by("fieldDetails");d.replaceChildren();
 function list(title,items){const h=el("h3",title),ul=el("ol");items.forEach(v=>ul.append(el("li",v)));d.append(h,ul)}
 list("Заголовки",ad.headlines);list("Тексты",ad.texts);list("Изображения",ad.images.map(x=>x.name));list("Уточнения",ad.callouts);
 d.append(el("h3","Быстрые ссылки · тестовые маршруты"));
 for(const l of ad.sitelinks){const item=el("div",undefined,"link-detail");item.append(el("b",l.title),el("p",l.description),el("small",l.href));d.append(item)}
 d.append(el("h3","Отображение и контакт"),el("p",ad.domain+"/"+ad.displayPath),el("p",ad.business.name+" · "+ad.business.addressLabel),el("p","Основная ссылка: "+ad.href),el("p","Все ссылки и карточка организации — mock. Дополнительный заголовок 30 символов не равен второму из 7 элементов ResponsiveAd."));
}
function render(){
 const a=ads[selected.ad];by("currentTitle").textContent=a.name;by("audienceNote").textContent=a.audience;
 by("combos").textContent=a.headlines.length+"×"+a.texts.length+"×"+a.images.length+" = "+(a.headlines.length*a.texts.length*a.images.length)+" возможных комбинаций элементов, не прогноз";
 by("formatNotice").textContent=channel==="network"?"В РСЯ Smart Design выбирает элементы под площадку. Некоторые форматы ниже намеренно без текста, фото, ссылок или кнопки.":"В Поиске обычный и расширенный трафареты могут показать разные дополнения. Описания быстрых ссылок — только в расширенном десктопном/планшетном формате. Точный результат зависит от показа.";
 by("previewCards").className="cards "+(channel==="search"?"search-cards":"");
 by("previewCards").innerHTML=preview.cards(a,{headline:selected.headline,text:selected.text,image:selected.image},channel);
 by("network").setAttribute("aria-selected",String(channel==="network"));by("search").setAttribute("aria-selected",String(channel==="search"));
 details(a)
}
options(by("audience"),ads,a=>a.name);resetFields();render();
by("audience").onchange=e=>{selected.ad=Number(e.target.value);resetFields();render()};
for(const key of ["headline","text","image"]){by(key).onchange=e=>{selected[key]=Number(e.target.value);render()}}
by("network").onclick=()=>{channel="network";render()};by("search").onclick=()=>{channel="search";render()};
by("next").onclick=()=>{const a=ads[selected.ad];selected.headline++;if(selected.headline>=a.headlines.length){selected.headline=0;selected.text++;if(selected.text>=a.texts.length){selected.text=0;selected.image=(selected.image+1)%a.images.length}}for(const k of ["headline","text","image"])by(k).value=String(selected[k]);render()};
