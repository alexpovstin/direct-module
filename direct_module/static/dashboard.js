"use strict";

const byId = id => document.getElementById(id);
const canvas = document.querySelector(".grid-stack");
const exportState = document.querySelector('meta[name="export-state"]');
const storageKey = "direct-module.dashboard.demo.v1";
const widgetTitles = {kpi: "Клики за период", text: "О данных", chart: "Клики по дням", table: "Дневные значения"};
const initial = {
  1440: [
    {id: "kpi", x: 0, y: 0, w: 4, h: 3}, {id: "text", x: 4, y: 0, w: 8, h: 3},
    {id: "chart", x: 0, y: 3, w: 7, h: 7}, {id: "table", x: 7, y: 3, w: 5, h: 7},
  ],
  390: [
    {id: "kpi", x: 0, y: 0, w: 2, h: 3}, {id: "text", x: 0, y: 3, w: 2, h: 3},
    {id: "chart", x: 0, y: 6, w: 2, h: 5}, {id: "table", x: 0, y: 11, w: 2, h: 7},
  ],
};

function validateLayout(widgets, width) {
  if (!Array.isArray(widgets) || widgets.length !== 4) return false;
  const ids = new Set();
  const cells = new Set();
  for (const {id, x, y, w, h} of widgets) {
    if (!Object.hasOwn(widgetTitles, id) || ids.has(id) || ![x, y, w, h].every(Number.isInteger)) return false;
    if (x < 0 || y < 0 || y > 28 || w < 1 || x + w > (width === 390 ? 2 : 12)
        || h < (id === "table" ? 7 : 3) || h > 9 || y + h > 32) return false;
    ids.add(id);
    for (let row = y; row < y + h; row++) {
      for (let col = x; col < x + w; col++) {
        const key = row * 12 + col;
        if (cells.has(key)) return false;
        cells.add(key);
      }
    }
  }
  return true;
}

function readLayouts() {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (saved?.version === 1 && validateLayout(saved.layouts[390], 390)
        && validateLayout(saved.layouts[1440], 1440)) return saved.layouts;
  } catch {
    // A fresh layout is available even if storage is disabled.
  }
  return structuredClone(initial);
}

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function dateText(day) {
  return day.split("-").reverse().join(".");
}

async function request(path, options = {}) {
  const response = await fetch("/api/v1/admin/dashboard/" + path, {
    ...options, headers: {"X-Direct-Module": "local-admin", "Content-Type": "application/json"},
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.error?.message || "Не удалось выполнить действие.");
  }
  return response;
}

async function loadSnapshot(revision) {
  return (await request("snapshot/" + revision)).json();
}

function drawWidget(id, body, snapshot) {
  body.append(node("h2", widgetTitles[id], "widget-title"));
  if (id === "kpi") {
    const total = snapshot.rows.reduce((sum, row) => sum + row.clicks, 0);
    body.append(node("p", total.toLocaleString("ru-RU"), "widget-value"));
  } else if (id === "text") {
    body.append(node("p", "Синтетические клики за завершённую неделю. Даты указаны по Москве."));
  } else if (id === "table") {
    const table = node("table", null, "widget-table");
    const headers = table.createTHead().insertRow();
    for (const title of ["Дата", "Клики"]) {
      const heading = node("th", title);
      heading.scope = "col";
      headers.append(heading);
    }
    const rows = table.createTBody();
    for (const entry of snapshot.rows) {
      const line = rows.insertRow();
      line.append(node("td", dateText(entry.day)), node("td", entry.clicks));
    }
    body.append(table);
  } else {
    const chart = node("div", null, "widget-chart");
    chart.setAttribute("role", "img");
    chart.setAttribute("aria-label", "Линейный график дневных кликов. Значения также приведены в таблице.");
    body.append(chart);
    const instance = echarts.init(chart);
    instance.setOption({
      animation: false,
      grid: {left: 10, right: 14, top: 14, bottom: 12, containLabel: true},
      xAxis: {type: "category", data: snapshot.rows.map(row => dateText(row.day).slice(0, 5))},
      yAxis: {type: "value", min: 0},
      series: [{type: "line", data: snapshot.rows.map(row => row.clicks), color: "#245cb2"}],
      tooltip: {trigger: "axis", renderMode: "richText"},
    });
    return instance;
  }
  return null;
}

const narrow = matchMedia("(max-width: 699px)");
let width, grid, chart, observer, snapshot, frozen;
let editing = false;
const layouts = exportState ? null : readLayouts();

function render(nextWidth, widgets) {
  observer?.disconnect();
  chart?.dispose();
  grid?.destroy(false);
  canvas.replaceChildren();
  width = nextWidth;
  const columns = width === 390 ? 2 : 12;
  grid = GridStack.init({
    column: columns, cellHeight: 62, margin: 6, maxRow: 32, float: true, animate: false, staticGrid: !editing,
    alwaysShowResizeHandle: true,
    draggable: {handle: ".widget-title"},
    nonce: document.querySelector('meta[name="style-nonce"]').content,
  }, canvas);
  for (const widget of widgets) {
    const item = grid.addWidget({...widget, minH: widget.id === "table" ? 7 : 3, maxH: 9});
    item.dataset.widget = widget.id;
    const body = item.querySelector(".grid-stack-item-content");
    body.setAttribute("aria-label", widgetTitles[widget.id]);
    const instance = drawWidget(widget.id, body, snapshot);
    if (instance) chart = instance;
  }
  if (chart) {
    observer = new ResizeObserver(() => chart.resize());
    observer.observe(chart.getDom());
  }
  byId("period").textContent = dateText(snapshot.from) + " — " + dateText(snapshot.to) + " · МСК";
  document.body.dataset.snapshot = snapshot.id;
  chart?.resize();
}

function coordinates() {
  return grid.save(false).map(({id, x, y, w, h}) => ({id, x: x ?? 0, y: y ?? 0, w: w ?? 1, h: h ?? (id === "table" ? 7 : 3)}));
}

function remember() {
  const widgets = coordinates();
  if (!validateLayout(widgets, width)) throw new Error("Проверьте границы и размеры блоков.");
  layouts[width] = widgets;
}

function action(id, task) {
  const control = byId(id);
  control.onclick = async () => {
    control.disabled = true;
    byId("status").textContent = "";
    try {
      await task();
    } catch (error) {
      byId("status").textContent = error.message;
    } finally {
      control.disabled = false;
    }
  };
}

async function start() {
  if (exportState) {
    const {snapshot: data, layout} = JSON.parse(exportState.content);
    snapshot = data;
    render(layout.width, layout.widgets);
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    document.body.dataset.ready = "";
    return;
  }
  snapshot = await loadSnapshot("demo-v1-a");
  render(narrow.matches ? 390 : 1440, layouts[narrow.matches ? 390 : 1440]);
  narrow.addEventListener("change", () => {
    remember();
    const next = narrow.matches ? 390 : 1440;
    render(next, layouts[next]);
  });
  action("edit", () => {
    editing = !editing;
    grid.setStatic(!editing);
    byId("edit").textContent = editing ? "Режим просмотра" : "Редактировать";
    byId("edit").setAttribute("aria-pressed", String(editing));
    if (editing) byId("save").hidden = false;
  });
  action("save", () => {
    remember();
    localStorage.setItem(storageKey, JSON.stringify({version: 1, layouts}));
    byId("status").textContent = "Раскладка сохранена в этом браузере.";
  });
  action("refresh", async () => {
    const next = await loadSnapshot(snapshot.id === "demo-v1-a" ? "demo-v1-b" : "demo-v1-a");
    remember();
    snapshot = next;
    render(width, layouts[width]);
    byId("status").textContent = "Данные обновлены.";
  });
  action("freeze", () => {
    remember();
    frozen = {version: 1, revision: snapshot.id, width, widgets: structuredClone(layouts[width])};
    byId("frozen").textContent = "Зафиксирован выпуск · " + byId("period").textContent
      + " · " + (width === 390 ? "мобильная раскладка" : "настольная раскладка");
    byId("download").disabled = false;
  });
  action("download", async () => {
    const release = frozen;
    const response = await request("png", {method: "POST", body: JSON.stringify(release)});
    const url = URL.createObjectURL(await response.blob());
    const link = node("a");
    link.href = url;
    link.download = "dashboard-" + release.revision + ".png";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  document.body.dataset.ready = "";
}

start().catch(error => { byId("status").textContent = error.message; });
