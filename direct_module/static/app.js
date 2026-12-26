"use strict";

const view = document.querySelector("#view");
const notice = document.querySelector("#notice");
const noticeMessage = document.querySelector("#notice-message");
document.querySelector("#notice-close").addEventListener("click", () => notify(""));
const operations = {
  list_organizations: "Список организаций",
  list_accounts: "Список рекламных аккаунтов",
  check_connection: "Проверка подключения",
  discover_accounts: "Поиск и проверка аккаунтов",
  get_balance: "Чтение баланса",
  get_spending: "Чтение расходов",
  get_financial_summary: "Финансовая сводка",
  save_organization: "Сохранение организации",
  add_contact: "Добавление контакта",
  edit_contact: "Изменение контакта",
  import_sheet: "Импорт таблицы",
  add_connection: "Добавление подключения",
  rename_connection: "Переименование подключения",
  replace_token: "Замена токена",
  register_account: "Подключение аккаунта",
  save_account: "Сохранение аккаунта",
  grant_permission: "Выдача разрешения",
  revoke_permission: "Отзыв разрешения",
  delivery_scope_changed: "Изменение допуска к отправке отчёта",
  interpret_text: "Разбор команды",
};
const connectionTypes = {
  own: "Прямой рекламодатель", agency: "Агентство", manager: "Управляющий доступ",
  client: "Клиент агентства (например, eLama)",
};
const yandexTypes = {
  CLIENT: "Прямой рекламодатель", SUBCLIENT: "Клиент агентства", AGENCY: "Агентство",
  UNKNOWN: "Тип не указан",
};
const principalLabels = {local: "Эта веб-панель", interface: "Внешняя интеграция (API)"};
const connectionStatus = {
  unchecked: "Не проверено", authorized: "Авторизовано", error: "Ошибка подключения",
};
const vatOptions = [
  ["unknown", "Неизвестно"], ["excluded", "Без НДС"], ["included", "С НДС"],
];
const forecastReasons = {
  insufficient_data: "Пока недостаточно данных.",
  currency_mismatch: "Валюты баланса и расходов различаются.",
  vat_unconfirmed: "Подтвердите учёт НДС для баланса в настройках аккаунта.",
  nonpositive_spending: "Среднесуточный расход должен быть больше нуля.",
};
const globalOps = ["list_organizations", "list_accounts"];
const connectionOps = ["check_connection", "discover_accounts"];
const financialOps = ["get_balance", "get_spending", "get_financial_summary"];
const discoveries = new Map();
const liveSummaries = new Map();
const edits = {organization: null, account: null, person: null, connection: null};
let permissionAccount = null;
let selectedContact = null;
let organizationAction = null;
let organizationConnection = null;
let navigation = 0;
let fieldSequence = 0;
const previewUrls = new Map();

function node(tag, options = {}, ...children) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(options)) {
    if (value != null) element.setAttribute(key, value);
  }
  element.append(...children.flat().filter(child => child != null));
  return element;
}

function notify(message, error = false) {
  notice.hidden = !message;
  notice.className = error ? "notice error" : "notice";
  noticeMessage.setAttribute("role", error ? "alert" : "status");
  noticeMessage.setAttribute("aria-live", error ? "assertive" : "polite");
  noticeMessage.textContent = message;
}

async function request(path, method = "GET", body, responseType = "json", extraHeaders = {}) {
  const headers = {"X-Direct-Module": "local-admin", ...extraHeaders};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch("/api/v1/admin" + path, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.ok && responseType === "blob") return response.blob();
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(diagnostic(result.error) || "Запрос завершился с ошибкой.");
  }
  return result;
}

function diagnostic(info) {
  if (!info) return "";
  const code = info.yandex_code == null ? "" : " Код Яндекса " + info.yandex_code + ".";
  const retry = info.retry_after_seconds == null ? "" : " Через " + info.retry_after_seconds + " с.";
  return info.message + code + retry;
}

const run = body => request("/commands", "POST", body);

async function action(control, task) {
  control.disabled = true;
  notify("");
  try {
    await task();
  } catch (error) {
    notify(error.message, true);
  } finally {
    control.disabled = false;
    if (control.isConnected && document.activeElement === document.body) control.focus();
  }
}

function button(label, task, primary = false) {
  const control = node("button", {type: "button", class: primary ? "primary" : null}, label);
  control.addEventListener("click", () => action(control, task));
  return control;
}

function form(label, fields, submit) {
  const control = node("button", {class: "primary", type: "submit"}, label);
  const element = node("form", {class: "form", method: "post"}, fields,
    node("div", {class: "actions"}, control));
  element.addEventListener("submit", event => {
    event.preventDefault();
    action(control, () => submit(new FormData(element)));
  });
  return element;
}

function input(name, value = "", options = {}) {
  return node("input", {name, value, ...options});
}

function select(name, values, current) {
  const element = node("select", {name});
  for (const [value, label] of values) element.append(node("option", {value}, label));
  if (current != null) element.value = current;
  return element;
}

function field(label, control, hint) {
  const id = "field-" + ++fieldSequence;
  control.id = id;
  if (hint) control.setAttribute("aria-describedby", id + "-hint");
  return node("div", {class: "field"}, node("label", {for: id}, label), control,
    hint ? node("small", {id: id + "-hint"}, hint) : null);
}

function displayDate(value) {
  return value ? new Intl.DateTimeFormat("ru", {
    dateStyle: "short", timeStyle: "short",
  }).format(new Date(value)) : "—";
}

function number(value) {
  return value == null ? "—" : new Intl.NumberFormat("ru", {
    maximumFractionDigits: 2,
  }).format(Number(value));
}

function amount(value, currency) {
  return value == null ? "—" : number(value) + " " + currency;
}

function table(columns, rows, empty, compact = false) {
  if (!rows.length) return node("p", {class: "empty"}, empty);
  const entries = rows.map(row => node("tr", {}, row.map((cell, i) =>
    node("td", {"data-label": columns[i]}, cell))));
  const body = node("tbody", {}, entries);
  const collator = new Intl.Collator("ru", {numeric: true, sensitivity: "base"});
  const headers = columns.map((label, index) => {
    const header = node("th", {scope: "col"}, label);
    if (!label || label === "Действия") return header;
    const sort = node("button", {type: "button", class: "sort-heading"}, label);
    sort.addEventListener("click", () => {
      const direction = header.getAttribute("aria-sort") === "ascending" ? "descending" : "ascending";
      for (const cell of headers) cell.removeAttribute("aria-sort");
      header.setAttribute("aria-sort", direction);
      const compare = (left, right) => collator.compare(
        left.cells[index]?.textContent.trim() || "", right.cells[index]?.textContent.trim() || "",
      );
      body.append(...entries.slice().sort((left, right) =>
        direction === "ascending" ? compare(left, right) : compare(right, left)));
    });
    header.replaceChildren(sort);
    return header;
  });
  return node("div", {class: compact ? "table-wrap compact" : "table-wrap"}, node("table", {},
    node("thead", {}, node("tr", {}, headers)), body));
}

function panel(title, ...children) {
  return node("section", {class: "panel"}, title ? node("h2", {}, title) : null, children);
}

function page(title, ...children) {
  return [node("h1", {}, title), ...children.flat()];
}

function editorCard(title, close, ...children) {
  const dismiss = button("×", close);
  dismiss.setAttribute("aria-label", "Закрыть карточку");
  return panel(null, node("div", {class: "bar card-header"}, node("h2", {}, title), dismiss),
    ...children);
}

function openEditor(key, value) {
  edits[key] = value;
  window.scrollTo(0, 0);
  return render(key === "organization" && value != null
    ? (value === "new" ? "input[name=name]" : ".account-flow button") : null);
}

function organizationChoices(data, empty = "Без привязки к организации") {
  return [["", empty], ...data.organizations.slice()
    .sort((left, right) => left.name.localeCompare(right.name, "ru", {numeric: true}))
    .map(item => [item.id, item.name])];
}

function organizationField(data, selected, required = false) {
  const base = organizationChoices(data, required ? "Выберите организацию" : undefined);
  const choice = select("organization", base, selected);
  choice.required = required;
  const filter = input("organization_filter", "", {type: "search"});
  filter.addEventListener("input", () => {
    const current = choice.value;
    const query = filter.value.trim().toLocaleLowerCase("ru");
    const matches = base.filter(([id, name]) =>
      !id || String(id) === current || name.toLocaleLowerCase("ru").includes(query));
    choice.replaceChildren(...matches.map(([id, name]) => node("option", {value: id}, name)));
    choice.value = current;
  });
  return node("div", {class: "field"}, field("Найти организацию", filter),
    field("Организация в Direct Module", choice));
}

function labelFor(items, id, getter = item => item.name) {
  const item = items.find(entry => entry.id === id);
  return item ? getter(item) : "—";
}

function badge(value, label) {
  return node("span", {class: "badge " + value}, label);
}

async function grantSet(target, keys) {
  await writeGrants("local", keys, target, true);
  liveSummaries.clear();
  await render();
  notify("Доступ из этой веб-панели разрешён.");
}

async function writeGrants(principal, keys, target, allowed) {
  const principals = principal === "both" ? Object.keys(principalLabels) : [principal];
  const permissions = principals.flatMap(source => keys.map(operation => ({
    principal: source, operation, target_id: target, allowed,
  })));
  await request("/permissions/batch", "PUT", {permissions});
}

function hasGrants(data, id, keys) {
  return keys.every(operation => data.permissions.some(item =>
    item.principal === "local" && item.operation === operation && item.target_id === id));
}

async function refreshSummary(id = null) {
  const body = {operation: "get_financial_summary"};
  if (id != null) body.account_id = id;
  const result = await run(body);
  for (const row of result.data.accounts) liveSummaries.set(row.account.id, row);
  await render();
  const rows = result.data.accounts;
  if (!rows.length) notify("Нет аккаунтов для обновления.");
  else if (rows.some(row => Object.keys(row.diagnostics).length)) {
    notify("Некоторые показатели недоступны. Причины указаны в таблице.", true);
  } else notify("Сводка обновлена.");
}

function overview(data) {
  const rows = data.accounts.map(cached => {
    const live = liveSummaries.get(cached.account.id);
    const item = live?.date_to === cached.date_to ? live : cached;
    const balance = item.balance;
    const spending = item.spending;
    const balanceIssue = diagnostic(item.diagnostics.balance);
    const spendingIssue = diagnostic(item.diagnostics.spending);
    const forecastIssue = item.forecast_reason === "insufficient_data"
      ? (!balance ? "Нет данных о балансе." : "Нет полных данных о расходах.")
      : forecastReasons[item.forecast_reason];
    const forecast = item.forecast_days == null ? node("span", {
      title: forecastIssue,
    }, "—") : number(item.forecast_days);
    const monetaryNote = node("small", {}, [
      balance ? "Баланс · " + vatOptions.find(([key]) => key === balance.vat)[1] : "",
      spending ? "Расход · " + vatOptions.find(([key]) => key === spending.vat)[1] : "",
    ].filter(Boolean).join(" / "));
    return [
      node("div", {}, node("strong", {}, item.organization_name || "Без организации"),
        node("small", {}, item.account.login)),
      node("div", {}, amount(balance?.amount, balance?.currency), monetaryNote,
        balanceIssue ? node("small", {class: "diagnostics"}, balanceIssue) : null),
      item.currency || "—",
      amount(item.spending_yesterday, spending?.currency),
      node("div", {}, amount(item.spending_7_days, spending?.currency),
        spendingIssue ? node("small", {class: "diagnostics"}, spendingIssue) : null),
      amount(item.average_daily_spending, spending?.currency),
      node("div", {}, forecast, item.forecast_reason
        ? node("small", {}, forecastIssue)
        : Number(item.forecast_days) < 0 ? node("small", {}, "Баланс исчерпан.") : null),
      node("div", {}, displayDate(item.updated_at),
        balance && spending && balance.updated_at !== spending.updated_at
          ? node("small", {}, "Баланс " + displayDate(balance.updated_at) +
            " · расходы " + displayDate(spending.updated_at)) : null),
      node("div", {}, badge(item.connection_status, connectionStatus[item.connection_status]),
        item.connection_diagnostic ? node("small", {class: "diagnostics"},
          diagnostic(item.connection_diagnostic)) : null,
        button("Обновить", () => refreshSummary(item.account.id))),
    ];
  });
  const period = data.accounts[0];
  return page("Финансовая сводка", panel(null,
    node("div", {class: "bar"}, node("p", {}, period ?
      "Период расходов " + period.date_from + " — " + period.date_to + " по Москве."
      : "Подключите рекламный аккаунт, чтобы посмотреть баланс и расходы."),
    rows.length ? button("Обновить сводку", () => refreshSummary(), true)
      : node("a", {href: "#connections"}, "К подключениям")),
    table(["Организация и аккаунт", "Баланс", "Валюта", "Вчера", "За 7 дней",
      "В среднем за день", "Дней до исчерпания", "Обновлено", "Подключение"], rows,
      "Подключённых аккаунтов пока нет.")));
}

function organizations(data) {
  const current = data.organizations.find(row => row.id === edits.organization);
  const options = data.accounts.map(item => {
    const option = node("option", {
      value: item.id, selected: current && item.organization_id === current.id ? "" : null,
    }, item.login + (item.organization_id && item.organization_id !== current?.id
      ? " · " + labelFor(data.organizations, item.organization_id) : ""));
    return option;
  });
  const accounts = node("select", {name: "accounts", multiple: "", size: 4}, options);
  const editor = form(current ? "Сохранить изменения" : "Добавить организацию", [
    field("Название", input("name", current?.name, {required: "", maxlength: 200})),
    field("Псевдонимы", node("textarea", {name: "aliases", rows: 3}, current?.aliases.join("\n") || ""),
      "По одному псевдониму в строке."),
    field("Сайт", input("website", current?.website, {type: "url", placeholder: "https://example.ru"})),
    field("Примечание", node("textarea", {name: "notes", rows: 3, maxlength: 4000}, current?.notes || ""),
      "Для рабочих сведений. Доступы из таблицы хранятся в зашифрованном архиве."),
    field("Рекламные аккаунты", accounts, "Выбор аккаунта переносит его в эту организацию."),
  ], async values => {
    const saved = await request("/organizations" + (current ? "/" + current.id : ""), current ? "PUT" : "POST", {
      name: values.get("name"), website: values.get("website") || null,
      notes: values.get("notes").trim() || null,
      aliases: values.get("aliases").split(/\r?\n/).map(line => line.trim()).filter(Boolean),
      account_ids: values.getAll("accounts").map(Number),
    });
    edits.organization = saved.id;
    organizationAction = null;
    liveSummaries.clear();
    await render(".account-flow button");
    notify("Организация сохранена.");
  });
  return page("Организации",
    edits.organization == null
      ? node("div", {class: "bar"}, button("Новая организация", () => openEditor("organization", "new"), true))
      : editorCard(current?.name || "Новая организация", () => {
        organizationAction = null;
        selectedContact = null;
        return openEditor("organization", null);
      }, current ? organizationDetails(data, current, editor) : editor),
    panel(null, table(["Название", "Псевдонимы", "Сайт", "Аккаунты", ""], data.organizations.map(item => [
      item.name, item.aliases.join(", ") || "—", item.website || "—",
      data.accounts.filter(account => account.organization_id === item.id).map(account => account.login).join(", ") || "—",
      button("Открыть карточку", () => {
        selectedContact = null;
        organizationAction = null;
        return openEditor("organization", item.id);
      }),
    ]), "Организаций пока нет.", true)));
}

function contactForm(organization, contact, data = null) {
  return form(contact ? "Сохранить контакт" : "Добавить человека", [
    !organization && data ? organizationField(data, null, true) : null,
    field("Имя", input("name", contact?.name, {required: "", maxlength: 200})),
    field("Телефон", input("phone", contact?.phone, {type: "tel", maxlength: 80})),
  ], async values => {
    const organizationId = organization?.id || Number(values.get("organization"));
    const endpoint = "/organizations/" + organizationId + "/contacts";
    await request(contact ? endpoint + "/" + contact.id : endpoint, contact ? "PUT" : "POST", {
      name: values.get("name"), phone: values.get("phone").trim() || null,
    });
    selectedContact = null;
    edits.person = null;
    await render();
    notify("Контакт сохранён.");
  });
}

function organizationDetails(data, organization, editor) {
  const contacts = data.contacts.filter(item => item.organization_id === organization.id);
  const refs = data.import_references.filter(item => item.organization_id === organization.id);
  const linked = data.accounts.filter(item => item.organization_id === organization.id);
  const manage = async actionName => {
    organizationAction = actionName;
    organizationConnection = null;
    await render(actionName ? ".account-flow form :is(input,select)" : ".account-flow button");
  };
  const setup = organizationAction === "connection"
    ? connectionForm(saved => {
      organizationConnection = saved.id;
      organizationAction = "account";
    })
    : organizationAction === "account" && data.connections.length
      ? accountForm(data, organization.id, organizationConnection, () => { organizationAction = null; })
      : null;
  const accounts = linked.map(item => {
    const granted = hasGrants(data, item.id, ["get_spending"]);
    const primary = granted
      ? button("Создать отчёт", () => startReport(item.id), true)
      : button("Разрешить чтение расходов", async () => {
        await writeGrants("local", ["get_spending"], item.id, true);
        liveSummaries.clear();
        await render("#report-action-" + item.id);
        notify("Панели разрешено чтение расходов. Отправка согласуется отдельно.");
      }, true);
    primary.id = "report-action-" + item.id;
    return [item.login, labelFor(data.connections, item.connection_id),
      granted ? "Разрешено для панели" : "Панели нужен доступ",
      node("div", {class: "actions"}, primary,
        button("Настроить права", () => openAccountPermissions(item.id)))];
  });
  return node("div", {},
    node("section", {class: "account-flow"},
      node("h3", {}, "Подключения и рекламные аккаунты"),
      setup ? editorCard(organizationAction === "connection" ? "Новое подключение" : "Новый рекламный аккаунт",
        () => manage(null), setup) :
        node("div", {class: "actions"},
          button("Создать подключение", () => manage("connection"), !data.connections.length),
          data.connections.length ? button("Добавить рекламный аккаунт", () => manage("account")) : null),
      table(["Аккаунт", "Подключение", "Чтение расходов", "Действия"], accounts,
        "Сохраните подключение и проверьте аккаунт, чтобы создать отчёт.", true)),
    node("details", {}, node("summary", {}, "Изменить организацию и привязки"), editor),
    panel("Люди", table(["Имя", "Телефон", ""], contacts.map(item => [item.name, item.phone || "—",
      button("Изменить", async () => { selectedContact = item.id; await render(); })]), "Контактов пока нет."),
      contactForm(organization, contacts.find(item => item.id === selectedContact))),
    refs.length ? panel("Строки исходной таблицы", node("p", {},
      "Полная копия зашифрована. Номера строк помогают найти исходные сведения при восстановлении архива."),
      table(["Архив", "Вкладка по порядку", "Строка"], refs.map(item =>
        [String(item.archive_id), String(item.sheet), String(item.row)]), "")) : null);
}

function people(data) {
  const person = data.contacts.find(item => item.id === edits.person);
  const organization = data.organizations.find(item => item.id === person?.organization_id);
  return page("Люди",
    edits.person == null ? node("div", {class: "bar"}, button("Добавить человека",
      () => openEditor("person", "new"), true)) : editorCard(person?.name || "Новый человек",
      () => openEditor("person", null), data.organizations.length
        ? contactForm(organization, person, data)
        : node("a", {href: "#organizations"}, "Сначала создайте организацию")),
    panel(null, table(["Имя", "Телефон", "Организация", ""], data.contacts.map(item => [
    item.name, item.phone || "—", button(labelFor(data.organizations, item.organization_id), async () => {
      edits.organization = item.organization_id;
      selectedContact = item.id;
      organizationAction = null;
      location.hash = "organizations";
    }),
    button("Изменить", () => openEditor("person", item.id)),
  ]), "Контактов пока нет. Добавьте человека в карточке организации."),
  node("a", {href: "#organizations"}, "К организациям")));
}

function accountForm(data, organizationId, connectionId, onSaved) {
  const connection = select("connection", data.connections.map(item => [item.id, item.name]), connectionId);
  const permitted = new Set(data.connections.filter(item =>
    hasGrants(data, item.id, ["discover_accounts"])).map(item => item.id));
  const status = node("small", {role: "status"});
  const login = input("login", "", {maxlength: 255});
  const grant = button("Разрешить поиск аккаунтов для подключения", async () => {
    const id = Number(connection.value);
    await writeGrants("local", ["discover_accounts"], id, true);
    permitted.add(id);
    update();
    login.focus();
    notify("Поиск аккаунтов разрешён.");
  });
  const update = () => {
    grant.hidden = permitted.has(Number(connection.value));
    status.textContent = grant.hidden
      ? "Поиск разрешён. При добавлении Яндекс проверит логин."
      : "Подключение сохранено. Сначала разрешите панели поиск аккаунтов.";
  };
  connection.addEventListener("change", update);
  update();
  return form("Проверить и добавить", [
    field("Подключение", connection), status, grant,
    field("Логин в Яндекс Директе", login,
      "Оставьте поле пустым, чтобы добавить аккаунт, на который выдан токен этого подключения."),
    organizationId == null ? organizationField(data) : null,
  ], async values => {
    if (!permitted.has(Number(values.get("connection")))) {
      throw new Error("Сначала разрешите поиск аккаунтов для выбранного подключения.");
    }
    const saved = await request("/accounts", "POST", {
      connection_id: Number(values.get("connection")), login: values.get("login") || null,
      organization_id: organizationId ?? (Number(values.get("organization")) || null),
    });
    onSaved();
    await render(organizationId ? "#report-action-" + saved.id : null);
    notify("Аккаунт проверен и добавлен.");
  });
}

function openAccountPermissions(id) {
  permissionAccount = id;
  location.hash = "permissions";
}

function accounts(data) {
  const current = data.accounts.find(row => row.id === edits.account);
  const createOrganization = !data.organizations.length
    ? node("a", {href: "#organizations"}, "Добавить организацию") : null;
  const editor = current ? form("Сохранить настройки", [
    organizationField(data, current.organization_id),
    node("details", {}, node("summary", {}, "Настройки общего счёта"),
      field("ID общего счёта", input("shared", current.shared_account_id, {type: "number", min: 1, step: 1}),
        "Номер счёта в Директе. Укажите его, если Яндекс вернул несколько счетов."),
      field("НДС в сумме баланса", select("vat", vatOptions, current.balance_vat),
        "НДС — налог на добавленную стоимость. Для прогноза баланс и расходы должны учитывать налог одинаково. При сомнении выберите «Неизвестно».")),
  ], async values => {
    await request("/accounts/" + current.id, "PUT", {
      organization_id: Number(values.get("organization")) || null,
      shared_account_id: Number(values.get("shared")) || null,
      balance_vat: values.get("vat"),
    });
    liveSummaries.delete(current.id);
    edits.account = null;
    await render();
    notify("Настройки сохранены.");
  }) : null;
  return page("Рекламные аккаунты",
    edits.account == null ? node("div", {class: "bar"}, button("Добавить аккаунт",
      () => openEditor("account", "new"), true)) : editorCard(current?.login || "Добавить аккаунт",
      () => openEditor("account", null), editor || (data.connections.length
        ? accountForm(data, null, null, () => { edits.account = null; })
        : node("a", {href: "#connections"}, "Создать подключение")), createOrganization),
    panel(null,
    table(["Логин", "Организация", "Подключение", "Валюта", "Действия"],
      data.accounts.map(item => [
        node("strong", {}, item.login), labelFor(data.organizations, item.organization_id),
        labelFor(data.connections, item.connection_id), item.currency || "—",
        node("div", {class: "actions"},
          button("Настройки", () => openEditor("account", item.id)),
          button("Настроить права", () => openAccountPermissions(item.id)),
          hasGrants(data, item.id, financialOps) ? null
            : button("Разрешить баланс и расходы в панели", () => grantSet(item.id, financialOps))),
      ]), "Рекламных аккаунтов пока нет.")));
}

function tokenField() {
  const url = "https://oauth.yandex.ru/authorize?response_type=token&client_id=59992ad7c23b477bafda8debbdf99f7f";
  const token = field("OAuth-токен", input("oauth_token", "", {
    type: "password", required: "", maxlength: 4096, autocomplete: "off",
    spellcheck: "false", autocapitalize: "off",
  }), "Вставьте значение access_token, полученное для нужной учётной записи Яндекса.");
  return node("div", {class: "field"},
    node("p", {}, "Войдите в Яндекс под учётной записью для подключения, откройте ссылку LPDB и разрешите доступ."),
    node("div", {class: "actions"},
      node("a", {href: url, target: "_blank", rel: "noopener noreferrer"}, "Открыть Яндекс OAuth"),
      button("Скопировать ссылку", async () => {
        await navigator.clipboard.writeText(url);
        notify("Ссылка скопирована.");
      })), token);
}

function connectionForm(onSaved) {
  return form("Сохранить подключение", [
    field("Название", input("name", "", {required: "", maxlength: 200})),
    field("Сценарий подключения", select("kind", Object.entries(connectionTypes), "own"),
      "Проверка авторизации покажет тип аккаунта по данным Яндекса."),
    tokenField(),
  ], async values => {
    const saved = await request("/connections", "POST", Object.fromEntries(values));
    onSaved(saved);
    await render(".account-flow select[name=connection]");
    notify("Подключение сохранено.");
  });
}

function connectionCard(data, item) {
  const detected = item.identity?.kind;
  const agency = detected === "AGENCY" || (!detected && item.kind === "agency");
  const managed = item.kind === "manager" && (!detected || detected === "CLIENT");
  const result = discoveries.get(item.id);
  const actions = node("div", {class: "actions"},
    hasGrants(data, item.id, connectionOps) ? null
      : button("Разрешить проверку и поиск", () => grantSet(item.id, connectionOps)),
    button("Проверить авторизацию", async () => {
      try {
        await run({operation: "check_connection", connection_id: item.id});
        notify("Авторизация подтверждена.");
      } finally {
        liveSummaries.clear();
        await render();
      }
    }),
    button(agency ? "Получить список клиентов" : "Показать доступный аккаунт", async () => {
      const response = await run({operation: "discover_accounts", connection_id: item.id});
      discoveries.set(item.id, response.data);
      await render();
    }));
  return editorCard(item.name, () => openEditor("connection", null),
    node("p", {class: "metadata"},
      "Выбранный сценарий — " + connectionTypes[item.kind],
      "Токен сохранён",
      badge(item.status, connectionStatus[item.status]),
      item.identity ? "Яндекс подтвердил " + item.identity.login + " · " + yandexTypes[detected] : null,
      item.checked_at ? displayDate(item.checked_at) : null),
    item.diagnostic ? node("p", {class: "diagnostics"}, diagnostic(item.diagnostic)) : null,
    actions,
    agency || managed ? node("details", {}, node("summary", {}, "Проверить доступ к другому аккаунту"),
      form("Проверить в Яндексе", [field("Логин другого аккаунта в Директе",
        input("lookup", "", {maxlength: 255, required: ""}),
        "Запрос проверяет, может ли токен читать этот аккаунт в Яндексе. При успехе аккаунт появится ниже, и его можно добавить.")],
      async values => {
        const response = await run({operation: "discover_accounts", connection_id: item.id,
          login: values.get("lookup").trim()});
        discoveries.set(item.id, response.data);
        await render();
      })) : null,
    result ? node("div", {},
      result.diagnostic ? node("p", {}, diagnostic(result.diagnostic)) : null,
      table(["Доступный логин", "Валюта", ""], result.accounts.map(account => [
        account.login, account.currency || "—",
        data.accounts.some(saved => saved.connection_id === item.id
          && saved.yandex_client_id === account.client_id) ? "Добавлен"
          : button("Добавить аккаунт", async () => {
            await request("/accounts", "POST", {connection_id: item.id, login: account.login});
            await render();
            notify("Аккаунт добавлен. Организацию можно указать в его настройках.");
          }),
      ]), "Яндекс не вернул доступных аккаунтов.")) : null,
    node("details", {}, node("summary", {}, "Переименовать подключение"),
      form("Сохранить название", [field("Название подключения",
        input("name", item.name, {required: "", maxlength: 200}))], async values => {
        await request("/connections/" + item.id, "PUT", {name: values.get("name")});
        await render();
        notify("Название подключения изменено.");
      })),
    node("details", {}, node("summary", {}, "Заменить токен"), form("Сохранить новый токен",
      [tokenField()], async values => {
        await request("/connections/" + item.id + "/token", "PUT", {oauth_token: values.get("oauth_token")});
        discoveries.delete(item.id);
        liveSummaries.clear();
        await render();
        notify("Токен заменён. Проверьте авторизацию.");
      })));
}

function connections(data) {
  const current = data.connections.find(item => item.id === edits.connection);
  const card = current ? connectionCard(data, current) : edits.connection === "new"
    ? editorCard("Новое подключение", () => openEditor("connection", null),
      connectionForm(saved => { edits.connection = saved.id; }))
    : null;
  return page("Подключения", card || node("div", {class: "bar"},
    button("Новое подключение", () => openEditor("connection", "new"), true)),
    panel(null, table(["Название", "Сценарий", "Авторизация", ""], data.connections.map(item => [
      item.name, connectionTypes[item.kind], badge(item.status, connectionStatus[item.status]),
      button("Открыть карточку", () => openEditor("connection", item.id)),
    ]), "Подключений пока нет.")));
}

function permissions(data) {
  const scopes = {
    catalog: {operations: globalOps, targets: []},
    connection: {operations: connectionOps, targets: data.connections.map(item => [item.id, item.name])},
    account: {operations: financialOps, targets: data.accounts.map(item => [item.id,
      labelFor(data.organizations, item.organization_id, org => org.name) + " · " + item.login])},
  };
  const scope = select("scope", [["catalog", "Весь каталог"], ["connection", "Одно подключение"],
    ["account", "Один рекламный аккаунт"]]);
  const target = select("target_id", []);
  const targetField = field("Выберите запись", target);
  const principal = select("principal", [...Object.entries(principalLabels), ["both", "Оба источника"]]);
  const checklist = node("fieldset", {class: "checklist"});
  function loadScope() {
    const config = scopes[scope.value];
    targetField.hidden = scope.value === "catalog";
    target.required = !targetField.hidden;
    target.replaceChildren(node("option", {value: ""}, config.targets.length
      ? "Выберите запись" : "Доступных записей пока нет"),
      ...config.targets.map(([id, label]) => node("option", {value: id}, label)));
    checklist.replaceChildren(node("legend", {}, "Операции чтения"), ...config.operations.map(key =>
      node("label", {}, input("operation", key, {type: "checkbox", checked: ""}), operations[key])));
  }
  scope.addEventListener("change", loadScope);
  if (permissionAccount != null) scope.value = "account";
  loadScope();
  if (permissionAccount != null) {
    target.value = String(permissionAccount);
    permissionAccount = null;
  }
  async function refreshPermissions() {
    permissionAccount = scope.value === "account" ? Number(target.value) || null : null;
    liveSummaries.clear();
    await render(permissionAccount ? "select[name=target_id]" : null);
  }
  return page("Разрешения",
    panel("Выдать доступ", form("Разрешить выбранные операции", [
      field("Откуда можно запускать команды", principal,
        "Веб-панель — сайт, консоль и встроенные отчёты. Внешний API — команды других программ, например бота через «Интерфейс». Для внешнего API нужен отдельный ключ."),
      field("К каким данным", scope, "Каталог — списки организаций и аккаунтов. Баланс и отчёты выдаются отдельно по аккаунтам."),
      targetField, checklist,
    ], async values => {
      const selected = values.getAll("operation");
      if (!selected.length) throw new Error("Выберите хотя бы одну операцию.");
      await writeGrants(values.get("principal"), selected, Number(values.get("target_id")) || null, true);
      await refreshPermissions();
      notify("Разрешения выданы.");
    })),
    panel("Выданные разрешения", table(["Источник команд", "Операция", "Область", ""], data.permissions.map(item => [
      principalLabels[item.principal],
      operations[item.operation],
      item.target_id == null ? "Весь каталог" : connectionOps.includes(item.operation)
        ? labelFor(data.connections, item.target_id) : labelFor(data.accounts, item.target_id, account => account.login),
      button("Отозвать", async () => {
        await request("/permissions", "PUT", {...item, allowed: false});
        await refreshPermissions();
        notify("Разрешение отозвано.");
      }),
    ]), "Разрешения пока не выдавались.", true)));
}

function log(data) {
  const statuses = {ok: "Выполнено", partial: "Частично", error: "Ошибка"};
  return page("Журнал операций", panel(null, table(
    ["Время", "Источник", "Операция", "ID цели", "Статус", "Код диагностики"],
    data.entries.map(item => [
      displayDate(item.observed_at), principalLabels[item.principal],
      operations[item.operation] || item.operation, String(item.target_id ?? "—"),
      badge(item.status, statuses[item.status]), item.code || "—",
    ]), "Операций пока нет.")));
}

function consoleResult(result) {
  const {data} = result;
  if (data.connection) {
    const item = data.connection;
    return node("p", {}, item.name + " · " + connectionStatus[item.status]);
  }
  if (Array.isArray(data.organizations)) {
    return table(["Организация"], data.organizations.map(item => [item.name]), "Организаций пока нет.");
  }
  if (!Array.isArray(data.accounts)) return node("p", {}, "Команда выполнена.");
  if (result.operation === "list_accounts" || result.operation === "discover_accounts") {
    return table(["Логин", "Валюта"], data.accounts.map(item => [item.login, item.currency || "—"]),
      "Аккаунтов нет.");
  }
  return table(["Аккаунт", "Баланс", "Расход за период", "Дней до исчерпания", "Диагностика"],
    data.accounts.map(item => [
      [item.organization_name, item.account.login].filter(Boolean).join(" · "),
      amount(item.balance?.amount, item.balance?.currency),
      amount(item.spending?.total, item.spending?.currency),
      number(item.forecast_days),
      Object.values(item.diagnostics).map(diagnostic).join(" ") || "—",
    ]), "Нет аккаунтов, доступных для этой команды.");
}

function commandConsole(data) {
  const output = node("div", {"aria-live": "polite", hidden: ""});
  const command = node("textarea", {name: "command", rows: 4, maxlength: 1000, required: "",
    placeholder: "Покажи расходы за неделю"});
  const mode = select("mode", [["text", "Текст"], ["structured", "JSON"]]);
  const organization = data.organizations[0]?.name;
  const examples = node("div", {class: "actions"}, [
    organization ? "Проверь баланс организации " + organization : "Сколько денег осталось у всех клиентов?",
    organization ? "Покажи расходы за неделю организации " + organization : "Покажи расходы за неделю",
    "Покажи расходы за вчера", "На сколько дней хватит рекламного бюджета?",
  ].map(example => button(example, async () => {
    mode.value = "text";
    command.value = example;
    command.focus();
  })));
  return page("Консоль команд", panel(null,
    node("p", {}, "Проверьте, какую команду выполнит Direct Module. Выберите пример, затем нажмите «Выполнить». Консоль использует разрешения этой веб-панели."),
    form("Выполнить", [field("Формат", mode, "Текст подходит для обычных запросов. JSON нужен для проверки запросов интеграции."),
      field("Команда", command)], async values => {
      output.hidden = true;
      let body;
      const structured = values.get("mode") === "structured";
      if (structured) {
        try { body = JSON.parse(values.get("command")); }
        catch { throw new Error("Проверьте синтаксис JSON."); }
      } else {
        body = {text: values.get("command")};
      }
      const result = await request(structured ? "/commands" : "/commands/text", "POST", body);
      output.replaceChildren(node("h2", {}, operations[result.operation]), consoleResult(result),
        node("details", {}, node("summary", {}, "Ответ API в JSON"),
          node("pre", {}, JSON.stringify(result, null, 2))));
      output.hidden = false;
      if (result.operation === "get_financial_summary") {
        for (const row of result.data.accounts) liveSummaries.set(row.account.id, row);
      } else if (result.operation !== "list_organizations" && result.operation !== "list_accounts") {
        liveSummaries.clear();
      }
    }), examples, output));
}

function clearReportPreview(kind) {
  for (const [key, url] of previewUrls) {
    if (kind && key !== kind) continue;
    URL.revokeObjectURL(url);
    previewUrls.delete(key);
  }
}

const savedPeriods = [
  ["daily", "Вчера"], ["previous_day", "Позавчера"], ["weekly", "Прошлая неделя (пн–вс)"],
  ["last_days", "Последние N завершённых дней"], ["fixed", "Фиксированные даты"],
];
const savedMetrics = [
  ["impressions", "Показы"], ["clicks", "Клики"], ["cost", "Расход"], ["conversions", "Конверсии"],
];
let openedReport = null;
let reportAccount = null;
let openedTimer = null;

function startReport(accountId = null) {
  openedReport = null;
  reportAccount = accountId;
  if (location.hash === "#reports") {
    window.scrollTo(0, 0);
    return render();
  }
  location.hash = "reports";
}

function periodFields(current, inherit = false) {
  const options = inherit ? [["", "Период отчёта"], ...savedPeriods] : savedPeriods;
  const kind = select("period", options, current?.kind || (inherit ? "" : "daily"));
  current ??= {};
  const days = input("days", current.days || 7, {type: "number", min: 1, max: 31});
  const start = input("start", current.start || "", {type: "date"});
  const end = input("end", current.end || "", {type: "date"});
  const fields = [field("Период", kind), field("Число дней", days),
    field("Начало", start), field("Конец", end)];
  function show() {
    days.disabled = fields[1].hidden = kind.value !== "last_days";
    start.disabled = end.disabled = fields[2].hidden = fields[3].hidden = kind.value !== "fixed";
  }
  kind.addEventListener("change", show);
  show();
  return {fields, values: () => kind.value === "" ? null : ({
    kind: kind.value, days: Number(days.value) || 7,
    start: kind.value === "fixed" ? start.value || null : null,
    end: kind.value === "fixed" ? end.value || null : null,
  })};
}

function reportBlocks(initial) {
  const list = node("div", {class: "form saved-blocks"});
  function add(block) {
    let read;
    let fields;
    if (block.type === "metric") {
      const metric = select("metric", savedMetrics, block.metric);
      const period = periodFields(block.period, true);
      const comparison = select("comparison", [
        ["none", "Без сравнения"], ["day", "Сдвиг на день назад"], ["week", "Сдвиг на неделю назад"],
      ], block.comparison || "none");
      fields = [field("Показатель", metric), ...period.fields, field("Сравнение", comparison)];
      read = () => ({type: "metric", metric: metric.value, period: period.values(), comparison: comparison.value});
    } else {
      const value = input("text", block.text || "", {maxlength: 400});
      fields = [field(block.type === "heading" ? "Заголовок" : "Текст", value)];
      read = () => ({type: block.type, text: value.value.trim()});
    }
    const row = node("fieldset", {class: "form saved-block"}, fields);
    row.readBlock = read;
    const moveUp = button("Выше", () => {
      if (row.previousElementSibling) list.insertBefore(row, row.previousElementSibling);
    });
    const moveDown = button("Ниже", () => {
      if (row.nextElementSibling) list.insertBefore(row.nextElementSibling, row);
    });
    row.append(node("div", {class: "actions"}, moveUp, moveDown,
      button("Удалить блок", () => row.remove())));
    list.append(row);
  }
  initial.forEach(add);
  const controls = node("div", {class: "actions"},
    button("Добавить заголовок", () => add({type: "heading"})),
    button("Добавить текст", () => add({type: "text"})),
    button("Добавить показатель", () => add({type: "metric", metric: "impressions"})));
  return {element: node("div", {}, list, controls),
    values: () => [...list.children].map(row => row.readBlock())};
}

function savedReportPanel(data) {
  const reports = data.reporting.reports;
  const draft = reports.find(row => row.id === openedReport);
  const chosen = select("saved_report", [["", "Выберите сохранённый отчёт"], ...reports.map(row => [row.id, row.name])],
    draft?.id || "");
  chosen.addEventListener("change", () => {
    openedReport = Number(chosen.value) || null;
    reportAccount = null;
    render();
  });
  const accounts = data.accounts.filter(row => row.organization_id != null).map(row => [
    row.id, labelFor(data.organizations, row.organization_id) + " · " + row.login,
  ]);
  const currentAccount = draft ? draft.account_id : reportAccount;
  const unavailable = currentAccount && !accounts.some(([id]) => id === currentAccount);
  if (unavailable) {
    accounts.push([currentAccount, "Аккаунт без привязки или удалён"]);
  }
  const account = select("account_id", [["", "Демонстрационные данные"], ...accounts], currentAccount || "");
  const granted = new Set(data.accounts.filter(row =>
    hasGrants(data, row.id, ["get_spending"])).map(row => row.id));
  const access = node("div", {class: "actions"});
  const goal = input("goal", draft?.goal || "", {type: "number", min: 1});
  function showAccess() {
    const id = Number(account.value);
    const row = data.accounts.find(item => item.id === id);
    const add = node("a", {href: "#accounts"}, "Добавить или привязать аккаунт");
    const missingAccess = row?.organization_id != null && !granted.has(id);
    access.replaceChildren(...[
      missingAccess ? button("Разрешить чтение расходов", async () => {
        await writeGrants("local", ["get_spending"], id, true);
        granted.add(id);
        showAccess();
        notify("Чтение расходов разрешено.");
      }) : null,
      (!id || row?.organization_id == null) ? add : null,
    ].filter(Boolean));
  }
  account.addEventListener("change", showAccess);
  showAccess();
  const period = periodFields(draft?.period);
  const blocks = reportBlocks(draft?.blocks || savedMetrics.map(([metric]) => ({type: "metric", metric})));
  const preview = node("img", {class: "report-preview-image", alt: "Предпросмотр сохранённого отчёта", hidden: ""});
  const download = node("a", {download: "report.png", hidden: ""}, "Скачать PNG");
  const status = node("p", {class: "report-status", role: "status", "aria-live": "polite"});
  function reportStatus(message, failed = false) {
    status.classList.toggle("error", failed);
    status.textContent = message;
  }
  function values() {
    const data = new FormData(editor);
    return {
      version: 1, name: String(data.get("name")).trim(), account_id: Number(account.value) || null,
      goal: Number(data.get("goal")) || null, vat: data.get("vat"), period: period.values(),
      columns: Number(data.get("columns")), theme: data.get("theme"), blocks: blocks.values(),
    };
  }
  function validate(layout) {
    if (!editor.reportValidity() || !layout.name) throw new Error("Укажите название отчёта и проверьте поля.");
    if (!layout.blocks.length || layout.blocks.length > 16) throw new Error("Добавьте от 1 до 16 блоков.");
    if (layout.blocks.some(block => block.type !== "metric" && !block.text)) {
      throw new Error("Заполните текст заголовков и текстовых блоков.");
    }
    if (layout.account_id && !data.accounts.some(row =>
      row.id === layout.account_id && row.organization_id != null)) {
      throw new Error("Привяжите рекламный аккаунт к организации.");
    }
    if (layout.account_id && !layout.goal && layout.blocks.some(block => block.metric === "conversions")) {
      goal.focus();
      throw new Error("Укажите ID цели для блока конверсий или удалите этот блок.");
    }
    const periods = [layout.period, ...layout.blocks.map(block => block.period)].filter(Boolean);
    for (const range of periods) {
      if (range.kind === "fixed" && (!range.start || !range.end || range.start > range.end)) {
        throw new Error("Укажите начало и конец фиксированного периода по порядку.");
      }
      if (range.kind === "fixed" && Date.parse(range.end) - Date.parse(range.start) >= 31 * 86400000) {
        throw new Error("Фиксированный период может охватывать до 31 дня.");
      }
    }
  }
  const editor = form("Сохранить отчёт", [
    field("Название", input("name", draft?.name || "Ежедневная сводка", {required: "", maxlength: 200})),
    field("Источник данных · организация и аккаунт", account), access,
    field("ID цели", goal,
      "Для конверсий реального аккаунта укажите одну цель. Модель атрибуции — AUTO."),
    field("НДС", select("vat", [["excluded", "Без НДС"], ["included", "С НДС"]], draft?.vat)),
    node("fieldset", {class: "form"}, node("legend", {}, "Основной период выпуска"), period.fields),
    field("Колонки карточек в PNG", select("columns", [[1, "Одна"], [2, "Две"]], draft?.columns || 2)),
    field("Тема", select("theme", [["light", "Светлая"], ["soft", "Голубая"]], draft?.theme)),
    blocks.element,
  ], async () => {
    try {
      reportStatus("Сохраняем отчёт…");
      const layout = values();
      validate(layout);
      const saved = await request("/reporting/reports" + (draft ? "/" + draft.id : ""),
        draft ? "PUT" : "POST", layout);
      openedReport = saved.id;
      reportAccount = null;
      await render();
      notify("Отчёт сохранён. " + layout.name);
    } catch (error) {
      reportStatus(error.message, true);
      throw error;
    }
  });
  let dirty = false;
  function invalidate() {
    dirty = true;
    clearReportPreview("saved");
    preview.hidden = download.hidden = true;
    preview.removeAttribute("src");
    download.removeAttribute("href");
    reportStatus("Макет изменён. Обновите предпросмотр и сохраните отчёт перед отправкой.");
  }
  editor.addEventListener("input", invalidate);
  editor.addEventListener("change", invalidate);
  new MutationObserver(invalidate).observe(blocks.element.querySelector(".saved-blocks"), {childList: true});
  const showPreview = button("Предпросмотр макета", async () => {
    clearReportPreview("saved");
    preview.hidden = download.hidden = true;
    reportStatus("Формируем PNG…");
    try {
      const layout = values();
      validate(layout);
      if (layout.account_id && !granted.has(layout.account_id)) {
        throw new Error("Разрешите чтение расходов для этого аккаунта рядом с полем источника.");
      }
      const png = await request("/reporting/preview", "POST", layout, "blob");
      if (!editor.isConnected) return;
      if (JSON.stringify(layout) !== JSON.stringify(values())) {
        reportStatus("Настройки изменились. Сформируйте предпросмотр заново.");
        return;
      }
      const url = URL.createObjectURL(png);
      preview.src = url;
      try {
        await preview.decode();
      } catch {
        URL.revokeObjectURL(url);
        throw new Error("Полученное изображение не удалось открыть.");
      }
      if (!editor.isConnected) {
        URL.revokeObjectURL(url);
        return;
      }
      if (JSON.stringify(layout) !== JSON.stringify(values())) {
        URL.revokeObjectURL(url);
        reportStatus("Настройки изменились. Сформируйте предпросмотр заново.");
        return;
      }
      previewUrls.set("saved", url);
      download.href = url;
      preview.hidden = download.hidden = false;
      reportStatus("PNG готов · " + preview.naturalWidth + " × " + preview.naturalHeight + " px");
    } catch (error) {
      reportStatus(error.message, true);
      throw error;
    }
  });
  const element = panel("Сохранённые отчёты",
    node("div", {class: "actions"}, field("Открыть отчёт", chosen),
      button("Создать отчёт", () => startReport(), true)),
    editor, showPreview, status, preview, download);
  return {element, dirty: () => dirty};
}

const weekdayNames = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
const deliveryStates = {
  sent: "API подтвердил отправку", failed: "Ошибка", uncertain: "Результат неизвестен",
  preparing: "Подготовка", sending: "Отправляется", review: "Требует сверки",
};

const deliveryMessages = {
  interrupted_preparing: "Подготовка прервана до отправки. Сверьте выпуск. Автоповтора нет.",
  interrupted_sending: "Исход отправки неизвестен. Проверьте чат. Автоповтора нет.",
  approval_required: "Сверьте организацию, права и чат. Согласуйте таймер заново.",
  telegram_token_required: "Настройте токен бота в окружении сервера.",
  telegram_connect: "Связь с Telegram не установлена.",
  telegram_rejected: "Telegram отклонил запрос. Проверьте токен, чат и права бота.",
  telegram_result_unknown: "Проверьте получение в чате.",
  report_render_failed: "Проверьте предпросмотр этого отчёта.",
};

function reportingTimers(data, editor) {
  let changed = false;
  function requireSaved() {
    if (editor.dirty() || changed) throw new Error("Сохраните изменения отчёта и таймера перед отправкой.");
  }
  const {reports, timers, runs} = data.reporting;
  const draft = timers.find(row => row.id === openedTimer);
  const choices = timers.map(row => [row.id, row.name + (row.needs_confirmation ? " · Согласовать" : "")]);
  const chosen = select("timer", [["", "Новый таймер"], ...choices], draft?.id || "");
  chosen.addEventListener("change", () => {
    openedTimer = Number(chosen.value) || null;
    render();
  });
  const model = form("Сохранить таймер", [
    field("Название таймера", input("name", draft?.name || "", {required: "", maxlength: 200})),
    field("Сохранённый отчёт", select("report_id", reports.map(row => [row.id, row.name]), draft?.report_id)),
    field("Время", input("at", draft?.at?.slice(0, 5) || "", {type: "time", required: ""})),
    field("Часовой пояс расписания", input("timezone", draft?.timezone || "Europe/Moscow", {required: ""}),
      "Даты статистики рассчитываются по Москве."),
    node("fieldset", {class: "checklist"}, node("legend", {}, "Дни недели"),
      weekdayNames.map((day, index) => node("label", {}, input("weekday", index, {
        type: "checkbox", checked: !draft || draft.weekdays.includes(index) ? "" : null,
      }), day))),
    field("ID согласованного Telegram-чата", input("recipient", draft?.recipient || "",
      {required: "", inputmode: "numeric", maxlength: 20})),
    node("label", {}, input("enabled", "yes", {type: "checkbox", checked: draft?.enabled ? "" : null}),
      "Включить отправку по расписанию в указанный чат"),
  ], async values => {
    if (editor.dirty()) throw new Error("Сначала сохраните изменения отчёта.");
    const timer = {
      name: values.get("name"), report_id: Number(values.get("report_id")), at: values.get("at"),
      timezone: values.get("timezone"), weekdays: values.getAll("weekday").map(Number),
      recipient: String(values.get("recipient")).trim(), enabled: values.has("enabled"),
    };
    const check = await request("/reporting/approval", "POST", timer);
    if (!window.confirm(["Согласовать выпуск?", check.source, check.report, "Чат " + timer.recipient,
      timer.enabled ? "Расписание включено" : "Расписание выключено"].join("\n"))) return;
    const saved = await request("/reporting/timers" + (draft ? "/" + draft.id : ""),
      draft ? "PUT" : "POST", {...timer, confirmation: check.confirmation});
    openedTimer = saved.id;
    await render();
    notify("Таймер сохранён.");
  });
  model.addEventListener("input", () => { changed = true; });
  model.addEventListener("change", () => { changed = true; });
  const send = draft?.needs_confirmation
    ? node("p", {role: "status"}, "Отправка заблокирована. Проверьте права и заново сохраните таймер.")
    : draft ? button("Отправить сейчас", async () => {
    requireSaved();
    if (!window.confirm("Отправить сохранённый отчёт в Telegram-чат " + draft.recipient + "?")) return;
    await request("/reporting/timers/" + draft.id + "/send", "POST", undefined, "json",
      {"If-Match": draft.revision});
    await render();
  }) : null;
  const timer = panel("Таймеры Telegram", button("Добавить таймер", async () => {
    openedTimer = null;
    await render();
  }), field("Открыть таймер", chosen), reports.length ? model : node("p", {}, "Сначала сохраните отчёт."),
  send, node("p", {}, "Планирование работает, пока запущен локальный сервер Direct Module."));
  const journal = panel("Выпуски", button("Обновить журнал", () => render()),
    table(["Отчёт", "Период", "Запуск", "Результат", ""], runs.map(row => [
      labelFor(reports, row.report_id), row.start === row.end ? row.start : row.start + " — " + row.end,
      displayDate(row.scheduled_at),
      deliveryStates[row.state] + (row.diagnostic
        ? " · " + (deliveryMessages[row.diagnostic] || row.diagnostic) : ""),
      row.state === "failed" ? button("Повторить выпуск", async () => {
        requireSaved();
        if (!window.confirm("Повторить отправку в чат, записанный при первоначальном запуске?")) return;
        await request("/reporting/runs/" + row.id + "/retry", "POST");
        await render();
      }) : "",
    ]), "Выпусков пока нет."));
  return [timer, journal];
}

function reports(data) {
  const source = select("source", [["demo", "Демонстрационные данные"], ["account", "Мой аккаунт"]]);
  const organization = select("organization", organizationChoices(data).slice(1));
  const account = select("account", []);
  const organizationField = field("Организация", organization);
  const accountField = field("Аккаунт", account);
  const selectedMetrics = [
    ["impressions", "Показы"], ["clicks", "Клики"], ["cost", "Расход"],
  ];
  const output = panel("Предпросмотр PNG");
  output.hidden = true;
  const image = node("img", {class: "report-preview-image", alt: "Предпросмотр отчёта"});
  const download = node("a", {download: "report.png"}, "Скачать PNG");
  output.append(image, download);
  let settingsVersion = 0;
  function updateSource() {
    const demo = source.value === "demo";
    organizationField.hidden = accountField.hidden = demo;
    account.replaceChildren(...data.accounts.filter(
      row => String(row.organization_id) === organization.value,
    ).map(row => node("option", {value: row.id}, row.login + " · "
      + labelFor(data.connections, row.connection_id))));
  }
  source.addEventListener("change", updateSource);
  organization.addEventListener("change", updateSource);
  updateSource();
  const editor = form("Сформировать PNG", [
    field("Источник данных", source), organizationField, accountField,
    field("Период", select("kind", [
      ["daily", "Вчера"], ["weekly", "Прошлая неделя (пн–вс)"],
    ]), "Периоды считаются по Москве."),
    field("НДС", select("vat", [["excluded", "Без НДС"], ["included", "С НДС"]])),
    node("fieldset", {class: "checklist"}, node("legend", {}, "Показатели"),
      selectedMetrics.map(([key, label]) => node("label", {},
        input("metric", key, {type: "checkbox", checked: ""}), label))),
    field("Ширина изображения", select("width", [["480", "960 px"], ["640", "1280 px"]]),
      "Высота подбирается по числу строк."),
  ], async values => {
    const demo = values.get("source") === "demo";
    const metrics = values.getAll("metric");
    const accountId = Number(values.get("account"));
    if (!demo && !accountId) throw new Error("Выберите организацию с привязанным аккаунтом.");
    if (!metrics.length) throw new Error("Выберите хотя бы один показатель.");
    const version = settingsVersion;
    const png = await request("/reports/preview", "POST", {
      account_id: demo ? null : accountId, kind: values.get("kind"), vat: values.get("vat"),
      metrics, width: Number(values.get("width")),
    }, "blob");
    if (!editor.isConnected || version !== settingsVersion) return;
    clearReportPreview("quick");
    const reportPreviewUrl = URL.createObjectURL(png);
    previewUrls.set("quick", reportPreviewUrl);
    image.src = download.href = reportPreviewUrl;
    output.hidden = false;
  });
  editor.addEventListener("change", () => {
    settingsVersion += 1;
    output.hidden = true;
    download.removeAttribute("href");
    image.removeAttribute("src");
    clearReportPreview("quick");
  });
  const quick = node("details", {}, node("summary", {}, "Быстрый предпросмотр"), editor, output);
  const saved = savedReportPanel(data);
  return page("Отчёты", saved.element, ...reportingTimers(data, saved), panel(null, quick));
}

const views = {
  overview: ["/dashboard", overview],
  organizations: ["/catalog", organizations],
  people: ["/catalog", people],
  accounts: ["/catalog", accounts],
  reports: ["/catalog", reports],
  connections: ["/catalog", connections],
  permissions: ["/catalog", permissions],
  log: ["/log", log],
  console: ["/catalog", commandConsole],
};

function revealSection() {
  const active = document.querySelector('nav a[aria-current="page"]');
  if (!active) return;
  const nav = active.parentElement;
  const link = active.getBoundingClientRect();
  const area = nav.getBoundingClientRect();
  if (link.left < area.left || link.right > area.right) {
    nav.scrollLeft += link.left - area.left - (area.width - link.width) / 2;
  }
}
window.addEventListener("resize", revealSection);

async function render(focusSelector = null) {
  const revision = ++navigation;
  const requested = location.hash.slice(1);
  const key = Object.hasOwn(views, requested) ? requested : "overview";
  const [url, draw] = views[key];
  for (const link of document.querySelectorAll("nav a")) {
    if (link.hash === "#" + key) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  revealSection();
  view.setAttribute("aria-busy", "true");
  view.inert = true;
  try {
    const data = key === "reports"
      ? await Promise.all([request(url), request("/reporting")]).then(([catalog, reporting]) => ({
        ...catalog, reporting,
      }))
      : url ? await request(url) : undefined;
    if (revision === navigation) {
      clearReportPreview();
      view.replaceChildren(...draw(data));
    }
  } catch (error) {
    if (revision === navigation) notify(error.message, true);
  } finally {
    if (revision === navigation) {
      view.setAttribute("aria-busy", "false");
      view.inert = false;
      const target = focusSelector && view.querySelector(focusSelector);
      if (target) {
        target.focus({preventScroll: true});
        target.scrollIntoView({block: "center", inline: "nearest"});
      }
    }
  }
}

window.addEventListener("hashchange", () => {
  clearReportPreview();
  view.replaceChildren();
  notify("");
  window.scrollTo(0, 0);
  render(location.hash === "#reports" && reportAccount ? "input[name=name]" : null);
});
render();
