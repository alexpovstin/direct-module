/* Offline actual-snapshot gallery; input is local, never fetched. */
"use strict";
(() => {
  const snapshot = JSON.parse(document.getElementById("snapshot-data").textContent);
  const ads = snapshot.ads;
  const by = id => document.getElementById(id);
  const make = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const safe = ref => {
    const src = snapshot.assets[ref];
    return typeof src === "string" && /^data:image\/(?:jpeg|png|webp);base64,[A-Za-z0-9+/=]+$/.test(src) ? src : null;
  };
  let idx = 0, selection = {headline:0,text:0,image:0}, contain = true;
  const fields = ["headline","text","image"];
  const listFor = (ad, key) => ({headline:ad.headlines,text:ad.texts,image:ad.pictures})[key];
  const options = (ad,key) => {
    const box = by(key), list = listFor(ad,key);
    box.replaceChildren();
    const vals = list.length ? list : ["Не установлено / не подтверждено"];
    vals.forEach((v,i) => {
      const o = make("option", typeof v === "string" ? v : v.name);
      o.value = String(i); box.append(o);
    });
    box.disabled = list.length < 2;
    box.value = String(selection[key]);
  };
  function imgFor(picture) {
    const src = safe(picture?.ref);
    if (!src) return null;
    const img = make("img"); img.src = src; img.alt = picture.name;
    return img;
  }
  function card(ad,f,picture,headline,text){
    const wrapper = make("article",undefined,"format-card");
    wrapper.dataset.format = f.id;
    const header = make("header");
    header.append(make("h3",f.name), make("span","СИНТЕТИЧЕСКИЙ МАКЕТ"));
    const unit = make("div",undefined,"ad-unit "+f.class);
    if (f.image) {
      const media = make("div",undefined,"ad-img");
      const image = imgFor(picture);
      if (image) {if (contain) image.className="contain"; media.append(image);}
      else media.append(make("p","Фото недоступно в снимке","missing"));
      unit.append(media);
    }
    const copy = make("div",undefined,"ad-copy");
    copy.append(make("span","Реклама · макет","ad-label"));
    if (f.path && ad.domain) copy.append(make("div",ad.domain,"ad-path"));
    if (f.title) copy.append(make("div",headline ?? "Заголовок не подтверждён","ad-title"));
    if (f.text) copy.append(make("div",text ?? "Текст не подтверждён","ad-text"));
    unit.append(copy);
    const footer = make("footer");
    footer.append(make("span",f.title?"Заголовок":"Без заголовка"));
    if(f.text) footer.append(make("span","Текст"));
    if(f.image) footer.append(make("span",contain?"Фото целиком":"Рамка с обрезкой · макет"));
    if(f.cta) footer.append(make("span","CTA не подтверждён"));
    wrapper.append(header,unit,footer);
    return wrapper;
  }
  function video(ad){
    const article=make("article",undefined,"format-card video-absent");
    article.dataset.format="video";
    const header=make("header"); header.append(make("h3","Видео"),make("span",ad.extras==="empty"?"НЕ УСТАНОВЛЕНО":"НЕ ПОДТВЕРЖДЕНО"));
    const slot=make("div",undefined,"video-slot");
    slot.append(make("span","▶"),make("b",ad.extras==="empty"?"Видео не добавлено":"Состояние видео неизвестно"),make("small","Видеоматериалы не генерировались и не загружались."));
    article.append(header,slot); return article;
  }
  function row(name,value,state) {
    const div=make("div",undefined,"field-row");
    div.append(make("span",name),make("b",value,"state "+state));return div;
  }
  function details(ad){
    const known=ad.extras==="empty";
    const rows=[
      ["Заголовки · ручной снимок",ad.headlines.length+"/7",ad.headlines.length?"ok":"unknown"],
      ["Тексты · ручной снимок",ad.texts.length+"/3",ad.texts.length?"ok":"unknown"],
      ["Изображения · привязка",ad.pictures.length+"/5",ad.pictures.length?"ok":"empty"],
      ["Быстрые ссылки · SitelinkSetId",known?"0 · не заданы":"Не подтверждено",known?"empty":"unknown"],
      ["Уточнения · AdExtensions",known?"0 · не заданы":"Не подтверждено",known?"empty":"unknown"],
      ["Видео · VideoExtensions",known?"0 · не задано":"Не подтверждено",known?"empty":"unknown"],
      ["Отображаемый путь","Не подтверждён","unknown"],
      ["Организация / контакты","Не подтверждены","unknown"],
      ["Цена / кнопка CTA","Не подтверждены","unknown"],
      ["Посадочная · домен",ad.domain??"Не подтверждён",ad.domain?"ok":"unknown"],
    ];
    by("fields").replaceChildren(...rows.map(r=>row(...r)));
    const pane=by("details"); pane.replaceChildren();
    for(const [title,values] of [["Заголовки",ad.headlines],["Тексты",ad.texts],["Изображения",ad.pictures.map(p=>p.name)]]){
      const ul=make("ol"); values.forEach(v=>ul.append(make("li",v)));
      pane.append(make("h3",title),values.length?ul:make("p","Нет подтверждённых элементов"));
    }
  }
  function render(){
    const ad=ads[idx], picture=ad.pictures[selection.image];
    by("currentTitle").textContent=ad.name;
    by("currentState").textContent=ad.draft?"Черновик / OFF (частичная диагностика)":"Состояние не подтверждено";
    const h=ad.headlines.length,t=ad.texts.length,i=ad.pictures.length;
    by("combos").textContent=h+" × "+t+(i?" × "+i:" · без изображения")+" = "+(h*t*Math.max(i,1))+" условных комбинаций, не прогноз";
    const original=by("original"); original.replaceChildren();
    const media=imgFor(picture), info=make("div"), size=make("p",media?"Размер копии снимка: определяем…":"Изображение не установлено или копия недоступна");
    info.append(make("p",picture?.name??"Без изображения","asset-summary"),size,make("small",ad.imageEvidence||"Источник изображения не подтверждён"),make("small","Это размеры встроенной копии, не метаданные оригинала Яндекса."));
    if (media) {
      media.onload=()=>{size.textContent="Копия: "+media.naturalWidth+" × "+media.naturalHeight+" px · "+(media.naturalWidth/media.naturalHeight).toFixed(2)+":1";};
      media.onerror=()=>{size.textContent="Файл изображения не открылся";};
      original.append(media);
      if(media.complete&&media.naturalWidth)media.onload();
    }
    original.append(info);
    const network=ad.channel==="network";
    by("formatNotice").textContent=network?"РСЯ · 8 условных макетов и состояние видео. Некоторые форматы не содержат фото или текста.":"Поиск · 3 условных макета без фото. Расширенный блок не добавляет неизвестные или отсутствующие дополнения.";
    const cards=by("cards");cards.className="cards"+(network?"":" search-cards");cards.replaceChildren();
    for(const f of network?AdPreview.NETWORK:AdPreview.SEARCH)cards.append(card(ad,f,picture,ad.headlines[selection.headline],ad.texts[selection.text]));
    if(network)cards.append(video(ad));
    details(ad);
  }
  function choose(i) {
    idx=i; selection={headline:0,text:0,image:0};
    fields.forEach(key=>options(ads[idx],key));
    [...by("adButtons").children].forEach((b,j)=>{b.classList.toggle("active",i===j);b.setAttribute("aria-pressed",String(i===j));});
    render();
  }
  function next() {
    const ad=ads[idx];
    for(const key of fields) {
      const n=Math.max(1,listFor(ad,key).length);
      selection[key]=(selection[key]+1)%n; by(key).value=String(selection[key]);
      if(selection[key]!==0)break;
    }
    render();
  }
  const refs=ads.reduce((n,a)=>n+a.pictures.length,0);
  by("snapshot").textContent=snapshot.snapshot+" · "+ads.length+" объявлений · "+refs+" привязок фото · "+Object.keys(snapshot.assets).length+" уникальных сохранённых изображений";
  ads.forEach((ad,i)=>{const b=make("button",ad.name);b.type="button";b.onclick=()=>choose(i);by("adButtons").append(b);});
  fields.forEach(key=>{by(key).onchange=e=>{selection[key]=Number(e.target.value);render();};});
  by("crop").onchange=e=>{contain=e.target.value==="contain";render();};
  by("next").onclick=next;choose(0);
})();
