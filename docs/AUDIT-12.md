# Direct Module · архитектурный аудит [#12](https://github.com/alexpovstin/direct-module/issues/12)

26.12.2026 UTC · [уточнение](https://github.com/alexpovstin/direct-module/issues/12#issuecomment-8093327930) · ветка `docs/issue-12-audit-20261226` от main `ce47aeac77e1ecf6f8bd2eb71c557f1327a1a3a0` (без workflow на push). Исследуем #10, локальный HEAD совпал с GitHub. Все ссылки без иной пометки относятся к #10. Срезы PR не образуют единой поставки.

**Итог первого прохода.** Сохранить #10 для проверки одного демо-PNG. Скачанный файл совпал с принятым имитатором. Для клиентской доставки выявлен риск смены организации без смены адресата. После двух остановок нет дублей, но журнал не позволяет установить факт доставки. История #8 ещё не является источником отчётов #10.

[Доставка](#что-пережило-остановку-процесса) · [Интерфейс](#ux-по-фактическому-маршруту-10) · [Риск переноса](#проверенный-риск-смены-организации) · [Интеграция](#пять-веток-и-границы-интеграции) · [План](#план-для-согласования)

|PR|Ветка|HEAD|База в метаданных PR|GitHub mergeable|
|---|---|---|---|---|
|[#2](https://github.com/alexpovstin/direct-module/pull/2)|issue-1-daily-reports|[b00a13e68e8b021b0a38ce254a7486901a0e95c4](https://github.com/alexpovstin/direct-module/tree/b00a13e68e8b021b0a38ce254a7486901a0e95c4)|main ce47aea|true|
|[#5](https://github.com/alexpovstin/direct-module/pull/5)|issue-3-account-catalog|[a329b5e8e48a89538ce791f0e9d9ff338e2737ed](https://github.com/alexpovstin/direct-module/tree/a329b5e8e48a89538ce791f0e9d9ff338e2737ed)|issue-1-daily-reports 99663c2|false|
|[#7](https://github.com/alexpovstin/direct-module/pull/7)|issue-6-report-preview|[abe474820bdfbc82680eb1dcdb02c135169b425c](https://github.com/alexpovstin/direct-module/tree/abe474820bdfbc82680eb1dcdb02c135169b425c)|issue-1-daily-reports 99663c2|false|
|[#8](https://github.com/alexpovstin/direct-module/pull/8)|issue-4-daily-history|[0c546ebd38529261c4d0a63738bf34f0e582b910](https://github.com/alexpovstin/direct-module/tree/0c546ebd38529261c4d0a63738bf34f0e582b910)|issue-1-daily-reports b00a13e|true|
|[#10](https://github.com/alexpovstin/direct-module/pull/10)|issue-6-telegram-mvp|[45b03747ca0b0d5a35315bc7b60feba56eba8693](https://github.com/alexpovstin/direct-module/tree/45b03747ca0b0d5a35315bc7b60feba56eba8693)|issue-1-daily-reports b00a13e|true|

## Матрица покрытия

|Цель|Требование|Код и данные|Доказательство|Остаток|
|---|---|---|---|---|
|ЛпДБ|Организация → доступ|[модели](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/models.py#L11-L105)|[история проверки](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/STATUS.md#L85-L103)|Частично, подтвердить изоляцию пользователей|
|Статистика|Дни и цели|[выбор](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/statistics.py#L103-L134)|[#2](https://github.com/alexpovstin/direct-module/pull/2/files)|Разделить AUTO и другие модели|
|История|Повторное чтение|[#8](https://github.com/alexpovstin/direct-module/pull/8/files)|[статус](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/STATUS.md#L37-L68)|Интеграция [#9](https://github.com/alexpovstin/direct-module/issues/9) открыта|
|Конструктор|Композиция|[V1](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_layout.py#L59-L175)|[PNG](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_preview.py#L178-L203)|Частично, свободного холста нет|
|Выпуск|Без слепого повтора|[claim и finish](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_delivery.py#L174-L270)|[тест](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/tests/test_report_delivery.py#L44-L79)|Физическая приёмка открыта|

**КТ1 · 16:11 UTC.** Сверены пять открытых PR и база. [AGENTS](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/AGENTS.md), [README](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/README.md), [STATUS](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/STATUS.md). На main нет AGENTS. Автопрогон и restart впереди, реальный транспорт исключён. Следом проверка синтетики и детализация матрицы. Управленческие события отсутствуют.

## Что пережило остановку процесса

Синтетика Linux Python 3.12. Копия Git #10 с предустановленным окружением, uv offline --no-sync, вход [test_run --automated-only](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/test_run.py#L91-L121). 43 passed, 1 skipped ([DPAPI](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/tests/test_statistics_workflow.py#L48)), Ruff, upgrade head и alembic check успешны для схемы #10. Предупреждение Starlette о TestClient/httpx. Установка зависимостей с нуля не проверялась.

Два независимых прогона вне дерева исходников. На каждую временную SQLite — отдельный процесс с [LAYOUT, make_timer, NOW](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/tests/test_report_delivery.py#L14-L41), активирован за час до NOW. Delivery.tick в 06:15 UTC 11 декабря, срок 06:00. Рендер заменён байтами-заглушкой. Принятие — один байт в отдельном файле с flush + fsync. Аварийный выход os._exit(71). Новый процесс открыл прежнюю БД, сверил журнал и счётчик, вызвал tick через минуту, ручной run на NOW и retry(1), сверил повторно.

|Точка остановки|Принято при открытии → после трёх действий|Строк / attempts|Состояние до и после|
|---|---|---|---|
|A. В начале render, после commit claim|0 → 0|1 / 1|sending, diagnostic NULL|
|Б. Внутри fake send после принятия, до возврата и finish|1 → 1|1 / 1|sending, diagnostic NULL|

**Вывод.** Дубликата в проверенных путях нет. В A выпуск потерян. В Б приложение не знает о приёме. По SQLite они неразличимы. [Уникальные ключи](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_delivery.py#L67-L105) защищают пару таймер/момент и отчёт/основные даты/адресат. Второй ключ может поглотить намеренную новую редакцию за те же даты, даже если изменён блок. [retry](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_delivery.py#L192-L205) доступен только для failed. Ошибка сети с неизвестным результатом в живом процессе даёт uncertain, это другой путь. [Журнал](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/app.js#L1031-L1044) объединяет активное и прерванное состояния.

Сейчас при зависшем sending или uncertain сверить отчёт, период, получателя и время с чатом. При сомнениях оставить без повтора, не править БД. Предлагается после подтверждения остановки исполнителя показывать «Требует сверки», фиксировать решение оператора и время. Различать подготовку и начало сетевого вызова, хранить подтверждение API. Истечение таймаута само по себе не доказывает недоставку.

Отдельно [occurrence](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_delivery.py#L52-L64) при NOW + 72 ч, той же активации и 09:00 Москвы вернул для всех дней только 14.12 06:00 UTC, для пятницы None. Окно строго моложе 24 ч. Предложение показывать пропуски и согласовать допустимую давность, без автоматической досылки очереди.

**КТ2 · 16:13 UTC.** #12 и #10 перепроверены. Управленческое событие — подтверждение немедленного старта владельцем. Автоматические и restart выше, физическая приёмка открыта. Далее Chromium, договорённости по данным и план.

## UX по фактическому маршруту #10

[ЛпДБ, разделы 16 и 26 декабря](https://app.notion.com/p/42d79aae14f981c2ad5bc83771bc5688) описывает битое изображение на 4ae57f4. Исходный запрос неизвестен. Ниже новый эксперимент на 45b0374, не реконструкция причины той ошибки. Временный стенд: Alembic head, [create_app](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/web.py#L86-L140), Uvicorn на loopback, [YandexStub](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/tests/test_module.py#L17-L46) через MockTransport, временный Fernet, fake report_sender, системные Chromium и Playwright, окно 390×844 CSS px, только локальные запросы. Проход через / и элементы интерфейса. Playwright сам прокручивает к целям, поэтому успешный клик не доказывает видимость.

|Переход|Наблюдение|Что изменить и как принять|
|---|---|---|
|[Организации](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/app.js#L332-L440) → новая → добавить|Карточка перед списком. После сохранения «Создать подключение» на y≈1075 при высоте 844. Между формой и подключениями секция людей.|Показать следующий шаг рядом с названием, с переходом к нужному блоку. Сохранить возможность работы со справочниками.|
|[Создать подключение](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/app.js#L542-L570) → аккаунт|Есть памятка и ссылка OAuth. Ввелась тестовая строка, открылся аккаунт с выбранным подключением. [Поиск](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/app.js#L463-L495) требует отдельного разрешения, проверка и добавление с пустым логином успешны.|Различать «токен сохранён», «Яндекс подтвердил личность», «панели разрешён поиск». При отказе сохранять контекст и объяснять следующий шаг. Сам OAuth не проверен.|
|Аккаунт → права → отчёт|«Разрешить чтение расходов» x≈374…474 в [прокручиваемой таблице](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/style.css#L45-L56). После выдачи открылся отчёт с выбранным account_id=1.|Вынести основное действие в видимую часть мобильной карточки. Объяснять, кому выдаётся право, отделять панель от внешнего API. Проверить отказ и отзыв.|
|[Навигация](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/app.js#L1179-L1216)|[Sticky](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/style.css#L13-L31) работает, низ шапки y≈100 даже при scrollY=1051. При переходе из карточки активная ссылка «Отчёты» x≈411…483 за краем [горизонтального меню](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/style.css#L130-L135).|Доводить активную ссылку в видимую область, оставить доступ к девяти разделам. Проверка при 360/390 px и с клавиатуры.|
|[Период](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/app.js#L816-L853) и сохранение|Переключил источник на демо. Общий weekly, клики daily. После перерисовки получены weekly / пусто / daily / пусто / пусто. Пусто = «Период отчёта» → null. [Тест дат](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/tests/test_report_delivery.py#L97-L111) подтверждает наследование и исключение.|Показывать вычисленные даты и пометку переопределения. Старое явное daily нельзя автоматически заменять на null.|
|Название и ширина|Контроль: ширина документа 390 при вводе «Отчёт за неделю » + 10 повторов «ТестоваяСтрока», **1439 после сохранения**, 390 после сокращения. [saved_report](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/app.js#L877-L887) и [report_id](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/app.js#L1046-L1065) шириной 1413. Длинный PNG 960×1342 показан при ширине 338.|Ограничить минимальную ширину grid/flex-полей и select, дать способ прочитать полное имя. Проверять scrollWidth ≤ viewport после сохранения и повторного открытия.|
|[Предпросмотр](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/app.js#L968-L1029)|Есть decode и защита от изменения во время запроса. После готовности сменил weekly → daily, старое изображение осталось видимым. Уход в организации и обратно вернул сохранённое weekly.|Инвалидировать PNG и ссылку после любой правки, предупреждать о потере черновика. Перед отправкой показывать сохранённую версию, даты и адресата.|
|[Таймер](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/app.js#L1060-L1102)|Кнопка отправляет по сохранённому ID таймера, подтверждение показывает чат. Общее render заменяет форму. Журнал использует текущее имя отчёта.|Отмечать несохранённые изменения отчёта и таймера. Связывать выпуск с историческим именем и версией.|

### Один макет от редактора до имитатора

По [README](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/README.md#L205-L232) в «Сохранённых отчётах» создан «Демо за вчера», четыре стандартных показателя, две колонки, таймер 09:00 Москва выключен. Предпросмотр 200, скачивание через ссылку панели, «Отправить сейчас» с подтверждением → 200. Имитатор принял **один файл, байт-в-байт равный скачанному PNG 960×928, 68 346 байт**. Ширина на странице 338. HTML того же сохранённого макета содержит демо-аккаунт, 25.12.2026, RUB без НДС, 1 240 показов, 41 клик, 760,00 расхода и 3 конверсии. [Демо подставляет 3](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_layout.py#L124-L133), поэтому такой прогон не проверяет реальную цель AUTO. Совпадение в одном прогоне не гарантирует равенство при новом времени генерации или изменении источника. Промежуточные попытки чтения blob из инструмента не дали достоверных байтов, для сравнения использован именно скачанный файл.

**КТ3 · 16:16 UTC.** #12 и #10 сверены. Браузерная синтетика завершена, получение и читаемость в Telegram не проверены. Далее оценка связей, интеграции и плана. Управленческие события отсутствуют.

## Решение для владельца

Оставить локальный модуль и SQLite. Завершить согласованную приёмку [#6](https://github.com/alexpovstin/direct-module/issues/6) на демо. **До отправки клиентских данных** устранить риск изменения организации под действующим таймером. Не начинать реализацию холста до приёмки текущей сборки. Главная граница дальнейшего развития — воспроизводимый выпуск с явно выбранным источником данных и проверенным получателем.

### Проверенный риск смены организации

В отдельном временном TestClient на #10 создана синтетическая А, подключение и аккаунт через [own_account](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/tests/test_module.py#L193-L225), выдано local/get_spending. Сохранены V1 с целью 7 и выключенный таймер. Через POST /api/v1/admin/organizations создана Б с тем же account_ids. Затем POST /api/v1/admin/reporting/timers/{id}/send для старого таймера. MockTransport, DirectV5.statistics возвращал вымышленные строки, вместо снимка передавался сгенерированный HTML, имитатор сравнивал адресата.

**Факт:** sent, один вызов, в HTML Б, адресат совпадает с исходным. Никаких внешних отправок. Это не доказывает инцидент. [Перепривязка](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/catalog.py#L102-L133) меняет организацию. [Layout](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_layout.py#L71-L90) хранит account_id, [таймер](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_delivery.py#L20-L52) — адресата. [Загрузка](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_preview.py#L125-L153) берёт текущую организацию при сохранённом праве. Права чтения и согласие на раскрытие конкретному адресату различны. Предложение фиксировать при одобрении организацию, устойчивый ID источника, адресата и версию отчёта. При переносе, смене источника или отзыве доступа блокировать ручной, плановый выпуск и повтор до новой сверки. Проверять перед чтением и непосредственно перед отправкой, журналировать причину без секретов.

### Архитектурная схема

```text
браузер / → static/app.js → FastAPI /api/v1/admin → каталог, разрешения, отчёты
внешняя команда /api/v1/commands → Bearer → Executor ← локальная консоль
Executor → каталог и права → DirectV5 / DirectLive4 → YandexTransport
         → SQLAlchemy → SQLite: организации, аккаунты, финансы, операции
#8 отдельно: history_cli → sync_history → DirectV5 → профиль + дневные факты
#10 preview → layout_png ← Delivery.run ← ручной запуск / цикл 30 с
              layout_html → demo или load_report → DirectV5 (мимо #8)
              HTML → Chromium → PNG → ответ HTTP или send → журнал
ReportStore → отдельная .reports.sqlite3: reports, timers, report_runs
```

[Точки входа](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/web.py#L72-L139), [Bearer и команды](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/web.py#L195-L232), [два preview](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/web.py#L234-L286), [адаптеры](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/executor.py), [хранилище](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/models.py#L11-L105). Организация → контакты и необязательная привязка аккаунтов. Подключение → несколько аккаунтов с уникальностью логина и Yandex client ID внутри подключения. Финансовая запись фиксирует наблюдение, не заменяет дневной факт. [Отдельная SQLite](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_delivery.py#L67-L106) создаётся через CREATE IF NOT EXISTS без Alembic и межфайловых FK. Для восстановления нужны согласованные копии обеих БД и доступ к тому же механизму ключей. Проверять восстановление с отключёнными таймерами, сверять привязки и выпуски до включения. Версия JSON не версионирует схему БД.

### Расширенная матрица по целям

Источники — [ЛпДБ / Direct Module](https://app.notion.com/p/42d79aae14f981c2ad5bc83771bc5688), [Влейка](https://app.notion.com/p/42d79aae14f981988f06d55ef471e02a), [регламент](https://app.notion.com/p/42d79aae14f98141b575d66a7f6257b7). Решение 08.12 о профиле истории и уточнение 16.12 о единственной цели для первого отчёта относятся к разным уровням. Уточнение 26.12 о запуске заменяет прежнее ожидание лимита. Статусы ниже относятся к названной ветке. «Нет» означает отсутствие в рассмотренном контуре.

|Цель → требование|Реализация и доказательство|Состояние и решение|
|---|---|---|
|ЛпДБ → единый клиентский реестр|[Импорт](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/import_sheet.py#L133-L189) проверяет digest, шифрует архив, сопоставляет имя/псевдоним, пропускает неоднозначность.|Частично. Google Sheets остаётся реестром. Идентификатор строки/версию, владельцев полей, политику переименований и конфликтов согласовать на вымышленной схеме. Файл и его данные не изучались.|
|Разные клиенты → проверяемый доступ|[Permission](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/models.py#L80-L105) задаёт principal × operation × target. [Каталог](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/catalog.py#L24-L71) проверяет личность и пишет аудит. [Тесты](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/tests/test_module.py#L459-L571) разделяют внутреннюю и внешнюю выдачу.|Частично. Local и общий API не являются персональными пользователями. Нет модели членства и политики адресатов. До внешнего доступа требуются субъект, организация, роль, ресурс, цель действия и журнал разрешений/отказов, включая preview и экспорт.|
|OAuth → контролируемое хранение|[DPAPI/Fernet](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/secrets.py#L24-L54), [инструкция](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/README.md#L58-L74), [проверка ротации](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/tests/test_module.py#L495-L530). В UI ручной ввод токена, Telegram берёт переменную окружения.|Частично. Сохранить SecretStore. Отдельно проверять отзыв, смену пользователя Windows и восстановление. Ограничить доступ к файлу отчётов с адресатами и макетами. Не выводить их в диагностику.|
|[#3](https://github.com/alexpovstin/direct-module/issues/3) → фактические права Яндекса|[#5 verify_account](https://github.com/alexpovstin/direct-module/blob/a329b5e8e48a89538ce791f0e9d9ff338e2737ed/direct_module/executor.py#L256-L310) разделяет identity, reports, balance, время и статусы confirmed/denied/unsupported/unknown. [Карточка](https://github.com/alexpovstin/direct-module/blob/a329b5e8e48a89538ce791f0e9d9ff338e2737ed/direct_module/static/app.js#L375-L470).|В #5, не в #10. Сохранить различие сценария входа, подтверждённого типа и внутренних прав. Реальный Live 4 не подтверждён для всех маршрутов.|
|[#1](https://github.com/alexpovstin/direct-module/issues/1) → дни и цели|[statistics](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/yandex_v5.py#L162-L226), [конвертация](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/yandex_v5.py#L264-L296), [принятая сверка](https://github.com/alexpovstin/direct-module/pull/2#issuecomment-7559170634).|Проверено в объёме одной цели AUTO за вчера и 7 дней. Ручная приёмка отдельно от прерванного сетевого этапа. Не распространять на все модели и аккаунты.|
|[#4](https://github.com/alexpovstin/direct-module/issues/4) → собственная история|[#8 план](https://github.com/alexpovstin/direct-module/blob/0c546ebd38529261c4d0a63738bf34f0e582b910/direct_module/history.py#L104-L138), [запись](https://github.com/alexpovstin/direct-module/blob/0c546ebd38529261c4d0a63738bf34f0e582b910/direct_module/history.py#L166-L213), [тесты](https://github.com/alexpovstin/direct-module/blob/0c546ebd38529261c4d0a63738bf34f0e582b910/tests/test_history.py#L95-L370).|Ручной этап подтверждён отдельно. У #10 нет чтения этих таблиц. Расписание доставки не обновляет историю.|
|Отчётность → выбранная цель|[Одна цель AUTO](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_layout.py#L75-L108), [fallback](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_preview.py#L158-L174), [тест отказа](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/tests/test_module.py#L651-L678).|Частично. При отказе остаётся трафик и прочерк, общие конверсии не подставляются. Причину отказа отличать от отсутствия значения. Каталога целей по имени нет.|
|Влейка → сравнение гипотез|[Схема #8](https://github.com/alexpovstin/direct-module/blob/0c546ebd38529261c4d0a63738bf34f0e582b910/direct_module/models.py#L112-L150) имеет дневную гранулярность рекламодателя. В [V1](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_layout.py#L53-L90) четыре метрики.|Нет связи гипотеза → объявление → посадочная → визит → событие. Нужны ключи и интервалы действия связей. По агрегату аккаунта нельзя восстановить поисковый запрос.|
|Влейка → мониторинг и источники|[Сводка и операции](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/web.py#L435-L477), [финансы](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/finance.py).|Частично. Нет единого слоя Метрики/GA4, живых клиентских панелей, предупреждений по аномалиям и коллтрекингу. Проверка доступных полей, квот и условий хранения впереди. Автоматизация расходов вне согласованного объёма.|

### Данные, которые нельзя смешивать

- [#8 профиль](https://github.com/alexpovstin/direct-module/blob/0c546ebd38529261c4d0a63738bf34f0e582b910/direct_module/models.py#L112-L150) общий по client_id. Дневной ключ — client_id, валюта, НДС, день. Для конверсии добавляются цель и атрибуция. Повторное подключение того же рекламодателя [явно проверяется](https://github.com/alexpovstin/direct-module/blob/0c546ebd38529261c4d0a63738bf34f0e582b910/tests/test_history.py#L343-L370). Это экономит импорт, но доступ к срезу нужно проверять для каждого субъекта. При подключении других систем добавить пространство идентификаторов источника. Не суммировать трафик при соединении с несколькими целями.
- В Direct стоимость из микросумм переводится в Decimal, в истории обратно в целые micros. Хранить единицу измерения, валюту, режим НДС и часовой пояс. Валюта баланса не разрешает автоматически объединить его с расходами. [spending](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/yandex_v5.py#L147-L160) заполняет пропуски нулями, [metric_total](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_layout.py#L92-L108) возвращает неизвестно. Установить явный контракт для каждой метрики: ноль, нет строки, нет значения, отказ, устарело.
- [Границы #4](https://github.com/alexpovstin/direct-module/issues/4#issuecomment-7560862788) — 30 завершённых дней, далее семь плюс пробелы. [Покрытие](https://github.com/alexpovstin/direct-module/blob/0c546ebd38529261c4d0a63738bf34f0e582b910/direct_module/history.py#L46-L75) отличает полученную строку с пустой конверсией от отсутствующей строки. [Запись](https://github.com/alexpovstin/direct-module/blob/0c546ebd38529261c4d0a63738bf34f0e582b910/direct_module/history.py#L258-L317) сначала получает все окна, затем BEGIN IMMEDIATE, повторная проверка прав, версии и привязки. При неполной смене среза старый профиль остаётся, при первом импорте возможен активный неполный профиль. Не считать active признаком полноты. Политика коррекций старше семи дней остаётся открытой.
- [Даты](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_layout.py#L24-L55) считаются на момент выпуска в Москве, пояс таймера определяет момент запуска. В коде сравнение сдвигает окно только назад на 1 или 7 дней, окно может пересекаться. [Процент](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_layout.py#L142-L173) при нулевой базе не определён. Семантика месяца не согласована. Для нескольких окон планировать объединение запросов до разбиения по семь дней. Сейчас кэш внутри HTML только по точному диапазону, основной период читается даже для текстового макета.

## Пять веток и границы интеграции

Сверены имена refs с SHA из PR, patches всех пяти PR, комментарии, AGENTS/README/STATUS соответствующих веток. Вторая колонка ниже — исторические запуски, обе job Windows/Linux успешны. Ничего заново не запускалось в GitHub. Для #5 поиск runs по SHA вернул пустой список, связь с HEAD взята из комментария PR, статусы обеих job проверены по его прямой ссылке. У #5/#7 base_sha 99663c2 в карточке не совпадает с текущей вершиной #2, GitHub помечает оба PR конфликтующими. Положительный mergeable остальных не свидетельствует о совместимости всей сборки.

|Разница и состояние|Actions|Последняя сверка PR|Что сохранить|
|---|---|---|---|
|[#2 +1385 / −56](https://github.com/alexpovstin/direct-module/pull/2/files) open|[обе ОС](https://github.com/alexpovstin/direct-module/actions/runs/48357064681)|[комментарий](https://github.com/alexpovstin/direct-module/pull/2#issuecomment-7559330183)|AUTO, безопасная публикация и приёмка|
|[#5 +448 / −90](https://github.com/alexpovstin/direct-module/pull/5/files) draft|[обе ОС](https://github.com/alexpovstin/direct-module/actions/runs/48402642092)|[комментарий](https://github.com/alexpovstin/direct-module/pull/5#issuecomment-7565518343)|Проверки каталога и 0003, прикладная проверка была на d5892af|
|[#7 +545 / −6](https://github.com/alexpovstin/direct-module/pull/7/files) draft|[обе ОС](https://github.com/alexpovstin/direct-module/actions/runs/48124280845)|[комментарий](https://github.com/alexpovstin/direct-module/pull/7#issuecomment-7526015391)|Быстрый preview и установка Chromium|
|[#8 +1165 / −3](https://github.com/alexpovstin/direct-module/pull/8/files) open|[обе ОС](https://github.com/alexpovstin/direct-module/actions/runs/48401269927)|[комментарий](https://github.com/alexpovstin/direct-module/pull/8#issuecomment-7565363534)|История и обе миграции, облачная проверка на 347be53|
|[#10 +2057 / −142](https://github.com/alexpovstin/direct-module/pull/10/files) draft|[обе ОС](https://github.com/alexpovstin/direct-module/actions/runs/49822263128)|[комментарий](https://github.com/alexpovstin/direct-module/pull/10#issuecomment-7774521121)|Редактор, таймер, журнал, синтетика и актуальный регламент|

[STATUS #10](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/STATUS.md#L37-L84) содержит хронику #8, но дерево #10 не содержит history.py и миграций #8. В начале STATUS упомянуты семь разделов, [текущая навигация](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/index.html#L11-L23) содержит девять. README #10 описывает работу рядом с БД истории, не гарантирует единый путь upgrade. [Три теста #7](https://github.com/alexpovstin/direct-module/blob/abe474820bdfbc82680eb1dcdb02c135169b425c/tests/test_report_preview.py#L8-L34) сохранились [в #10](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/tests/test_report_preview.py#L8-L37) с проверкой логина. Это основание сопоставлять функции, а не считать все отличия поглощёнными.

### Рекомендация для существующей [#9](https://github.com/alexpovstin/direct-module/issues/9)

1. После вертикальной приёмки #6 зафиксировать проверенный #2 как общую основу в изолированной интеграционной копии. Снять перечень тестов, маршрутов и миграций. Не менять main без согласия.
2. Перенести #8 с сохранением цепи 0002 → 0003_daily_history → 0004_history_report_rows, затем #5 с независимой 0002 → 0003. Такой порядок сначала изолирует импорт без UI. Сохранить регламент и результаты обеих веток в AGENTS/STATUS. Не переименовывать опубликованные ревизии и не подменять обновление stamp.
3. Связующая ревизия с двумя родителями 0003 и 0004_history_report_rows. Проверить пустую SQLite, 0002, обе вершины и промежуточную 0003_daily_history. Для каждой — upgrade, ровно один head, alembic check, сверка ключей, числа и значений тестовых организаций, подключений, аккаунтов, прав, старых срезов и целей. Повторный upgrade без изменений. Отдельно открыть прежнюю reports-БД. Откат — восстановление проверенной пары копий, без удаления исторических строк.
4. Сопоставить #7 с #10 по CLI, двум ширинам, шаблону, обработке ошибок, быстрому preview и тестам. Взять #10 как линию отчётности, перенести только действительные недостающие различия #7 после согласования. Свести импорты web.py, карточки и маршрут из организации в app.js, объединить tests/test_module.py. Совместный тест — добавление → проверка прав → импорт → чтение того же среза → PNG, отказ после отзыва. Linux и Windows на общей ревизии остаются критерием #9 при отдельном разрешении CI.
5. Альтернатива — буквально #2 → #5 → #7 → #8 → #10. Проще проследить происхождение, но повторно сводятся две версии preview и одни UI-файлы. Вариант начинать всю сборку от #10 быстрее для показа, но смешивает конфликты UI с проверкой миграций. Ни один порядок не проверялся слиянием в этом аудите.

**КТ4 · 16:19 UTC.** Привязка рисков к коду и проверкам завершена. Повторная сверка #12 и #10 без смены SHA. Управленческие события отсутствуют. Не выполнены физическая проверка, интеграция и общий CI. Далее контракты редактора и этапы для согласования.

## Что остаётся владельцу и какие решения открыты

**Ближайшее действие — одна прикладная проверка [#6](https://github.com/alexpovstin/direct-module/issues/6).** Текущая рабочая копия ПК и её локальные изменения неизвестны. Для безопасной сверки в PowerShell в папке проекта сначала проверить состояние, при локальных изменениях сохранить их отдельно до перехода. Ниже только ориентир для будущей приёмки. В рамках аудита переключать ПК или отправлять сообщения не требуется.

```powershell
git status --short --branch
git fetch origin issue-6-telegram-mvp
git rev-parse FETCH_HEAD
```

Только при чистой копии и совпадении удалённой ревизии со строкой #10 в таблице выполнить команды ниже.

```powershell
git switch issue-6-telegram-mvp
git merge --ff-only origin/issue-6-telegram-mvp
git rev-parse HEAD
```

После сверки полного HEAD — [инструкция запуска панели](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/README.md#L205-L232). Владелец должен увидеть название аккаунта, вчера по Москве, показы, клики, стоимость с валютой и НДС, конверсии одной цели AUTO или прочерк при отсутствии, явную пометку демо и время. В согласованном личном чате после однократного ручного запуска из выключенного таймера проверить получение, открытие, читаемость с телефона, переносы, отсутствие обрезки. Это не проверка точности Direct на демо. Только после этого проверять расписание. Не просить владельца воспроизводить аварии.

Для показа владельцу при обсуждении UX — переход из карточки без потери организации, различие поиска и чтения, видимость активного раздела, старый PNG после правки, длинный заголовок, наследование и исключение периода. Это материалы для решения о дизайне, не дополнительные условия первой отправки.

|Вопрос владельцу до соответствующей итерации|Без ответа|
|---|---|
|Кто определяет связь строки LpDB и организации, какие поля допускают локальное изменение?|Не заводить второй реестр и обратную запись.|
|Какие роли вправе выбирать адресата, кто подтверждает перенос аккаунта и повтор выпуска?|Не расширять клиентскую доставку и доступ по общему ключу.|
|Как трактовать пропуск более суток, допустимую давность, повтор за те же даты и новую редакцию?|Без слепой досылки, решение фиксировать вручную.|
|Сравнение с месяцем — календарная дата или соответствующий день недели, как обрабатывать короткий месяц?|Оставить сдвиги 1/7 дней.|
|Какой уровень детализации связывает гипотезу с расходом и заявкой, какие цели и сроки пересмотра нужны?|Не выводить эффективность гипотез из дневной суммы аккаунта.|
|Холст должен допускать перекрытие, произвольную высоту и отдельную мобильную композицию?|Сравнить на одном макете до выбора движка.|

## Что сохранить и что разделить

Сохранить локальную модель, миграции, адаптеры и существующий UI как основу. Разделять в точках, где уже видна цена совместных изменений. [app.js](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/static/app.js#L790-L1216) — 1216 строк, в одном файле DOM, запросы, состояние выбора, таймеры и маршрутизация. [web.py](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/web.py#L86-L286) — 477 строк, одновременно сборка зависимостей, цикл доставки и маршруты. [Executor](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/executor.py#L112-L174) — 433 строки, команды, проверки и финансы. Размер сам по себе не основание для переписи. #5, #7 и #10 изменяют одни и те же файлы app.js, web.py и test_module.py. Первое выделение — состояние черновика и preview, затем отдельный роутер отчётности с переданными зависимостями. Оставить внешние маршруты и формат ошибок совместимыми.

[Два построителя](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_preview.py#L63-L110) и [V1](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_layout.py#L92-L176) по-разному собирают метрики. Быстрый preview содержит дневную таблицу, но это не свободно размещаемый табличный блок. [Рендер](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_preview.py#L178-L202) поднимает Chromium на каждый PNG. Сначала измерить число запросов, время источника и рендера отдельно на коротком и максимальном макетах. Пул браузеров, отдельный сервер, распределённую очередь и замену SQLite отложить до измеримого ограничения.

### Предлагаемые контракты и контрольные примеры

|Граница|Вход → выход|Проверка без реального клиента|
|---|---|---|
|Разрешение публикации|Субъект, организация, аккаунт, адресат, версия → разрешение либо код отказа|Перенос А → Б, отзыв права и смена источника дают 0 вызовов транспорта.|
|Источник|Разрешённый запрос со срезом, метриками, датами и измерениями → строки, единицы, пропуски, происхождение, время и полнота|Одинаковая фикстура для demo, Direct и SQLite. Режим «из истории» без сети, пробел не инициирует скрытый живой запрос. Историю пополняет отдельная команда.|
|План отчёта|Версия шаблона и момент запуска → абсолютные интервалы, необходимые цели и сравнения|Пересечение полуночи, конец недели, null против явного daily, 0 в базе сравнения. Ни одного вызова API при разборе шаблона.|
|Снимок выпуска|План + строки → неизменяемые типизированные значения и метаданные|Две цели не удваивают расход. Повтор после обновления API использует согласованный снимок, либо явно создаёт новую редакцию.|
|Представление|V1 или V2 + снимок → дерево блоков → HTML/SVG → PNG, позднее JPG|Один набор входных данных в preview и экспорте. Контроль текста, порядка, координат, переносов и размера при фиксированных шрифтах и часах.|
|Транспорт|Разрешённый выпуск + файл → подтверждено, отказано или неизвестно|Fake с отказом, таймаутом и двумя остановками. Не передавать транспортному коду настройки источника или доступ к OAuth.|

Переход без потери данных: первым адаптером читать существующий ReportLayout version=1, сохранять порядок, 1–2 колонки, текст, тему и null периода. Не выводить координаты обратно в V1 при редактировании V2. Старые отчёты и уже созданные выпуски остаются читаемы исходным обработчиком. В [ReportStore.list](https://github.com/alexpovstin/direct-module/blob/45b03747ca0b0d5a35315bc7b60feba56eba8693/direct_module/report_delivery.py#L108-L157) вся коллекция валидируется как V1, поэтому первым выпускать чтение по версии с изоляцией неизвестной записи, лишь затем запись V2. Ввести неизменяемые редакции, ссылку таймера на одобренную редакцию, копирование при изменении и явное переключение. Договориться о сроках хранения снимка или файла. Текущий журнал хранит спецификацию и даты, но повтор запускает рендер заново.

### Свободная композиция после приёмки

Для V2 хранить размеры страницы, единицы, сетку, ориентацию, стабильные ID блоков, x/y/w/h, порядок слоёв, тему и ссылки на запросы отдельно от состояния выделения. Вертикальный, горизонтальный и свой размер. Предусмотреть выравнивание, привязку к сетке, ввод координат с клавиатуры, отмену, проверку выхода за край и просмотр в физической ширине телефона. Переиспользуемые блоки и темы привязывать к версии. Фильтры и группировки доступны только при наличии соответствующего измерения у источника.

|Подход|Что даёт|Цена и ограничение|
|---|---|---|
|DOM/CSS + текущий Chromium|Повторное использование HTML, шрифтов, переноса текста, таблиц и экспорта. Абсолютное размещение внутри страницы поверх сетки.|Нужно контролировать переполнение, масштаб, слои и идентичность шрифтов. Предпочтительный первый прототип.|
|SVG для диаграмм и направляющих|Векторные оси и фигуры в том же DOM, масштабирование до экспорта.|Перенос абзацев и таблицы удобнее оставить HTML. Проверять подписи при уменьшении.|
|Canvas 2D с собственной обработкой|Точный контроль рисования произвольной сцены.|Потребуются выбор объектов, ввод текста, доступность, попадание указателя и согласование экспорта. Пока нет измеренного основания строить всё самостоятельно.|
|Готовые кандидаты для пробы: Konva/Fabric.js или interact.js для DOM|Проверить экономию работы над перемещением и изменением размеров на том же примере.|Проверить лицензии, поставку без внешней сети, поддержку клавиатуры, кириллицы и формат сериализации. Внутренний JSON библиотеки не делать контрактом продукта.|

Варианты — проектные гипотезы, библиотеки не устанавливались. Испытательный макет — тот же дневной демо-отчёт, затем длинный заголовок, текст, исключение периода и пропуск. Сравнить перенос в 390 px, воспроизводимость 960 px, количество ручных исправлений, время редактора и экспорта. Только затем выбирать движок. Предпросмотр на холсте не должен обращаться к API при каждом перемещении.

## План для согласования

Это варианты независимых изменений в существующем объёме #1/#3/#4/#6/#9 и дальнейшего развития. Задачи не созданы. S — локальная правка или проверка, M — несколько связанных компонентов, L — изменение данных или согласование границ. Риск оценивает последствия ошибки. Номер строки служит для указания зависимости, не назначает исполнителя.

|Приоритет и результат|Зависимость|Одна проверяемая приёмка|Усилие / риск|
|---|---|---|---|
|P0.1 Демо #6|Согласованный чат и локальная среда|Один ручной PNG из выключенного таймера получен и читается на телефоне.|S / средний|
|P0.2 Плановый выпуск #6|P0.1, согласованное окно|Один выпуск в заданном поясе на запущенном ПК, журнал фиксирует момент и результат. В пределах одного периода нет дубля при ручном запуске.|S / средний|
|P0.3 Сверка прерванного выпуска|Два опыта из КТ2|После рестарта оператор видит необходимость сверки, число принятых фото остаётся 0 в А и 1 в Б. Повтор доступен лишь при подтверждённом отказе.|M / высокий|
|P0.4 Связь организации с адресатом|Согласованное правило выдачи права|Все три пути запуска после переноса А → Б блокируют прежнего адресата, при повторном одобрении выпуск разрешён.|M / высокий|
|P0.5 Актуальность preview|Редактор #10|После правки поля, перестановки или удаления блока старый PNG нельзя скачать как текущий. До пересборки видна причина.|S / средний|
|P0.6 Ширина формы|Случай из КТ3|При названии до 200 символов после сохранения нет горизонтальной прокрутки документа на 360/390 px.|S / средний|
|P1.1 Маршрут из организации #3|Согласованный показ карточек #5 и #10|На мобильной ширине следующий шаг и активный раздел видимы без горизонтального поиска, подключение и аккаунт сохранены.|M / средний|
|P1.2 Единая схема #9|После MVP, ветки #2/#5/#8|Матрица обновления из раздела интеграции проходит с сохранением значений и одним head.|L / высокий|
|P1.3 Единая панель #9|P1.2 и сопоставление #7/#10|Синтетический аккаунт с недоступным балансом сохраняет отдельный успешный статус Reports и формирует PNG, тесты обеих веток сохранены.|M / высокий|
|P1.4 План дат и снимок|V1 и фиксированные часы|Один набор входных строк даёт одинаковые значения preview и рендера после изменения ответа fake Direct.|M / высокий|
|P1.5 Чтение из истории #4/#9|P1.2 и P1.4|Отчёт известного среза строится без сети, неполное покрытие обозначено, чужая организация получает отказ.|M / высокий|
|P1.6 Цель по названию|Уточнение источника каталога и прав|Две одноимённые цели различимы по ID, при удалении выбранной сохраняется трафик и показана причина прочерка.|M / средний|
|P1.7 Версии и восстановление|P0.4 и P1.4|Открывается копия прежних reports/timers/runs, неизвестная версия не ломает список, сохранение копии не меняет старый таймер.|M / высокий|
|P1.8 Роли и реестр|Согласование владельцев полей LpDB|Два синтетических пользователя разных организаций не читают чужие строки, экспорт и журнал. Решение доступа трассируется.|L / высокий|
|P2.1 Прототип холста|Приёмка #6, P1.4, P1.7|Один и тот же макет V1 и свободно размещённый V2 воспроизводимы после открытия без изменения исходника.|M / средний|
|P2.2 Библиотека тем и блоков|P2.1|Обновление общего блока создаёт новую версию, старые выпуски визуально неизменны.|M / средний|
|P2.3 Таблица с фильтром и группировкой|P1.5, P2.1, измерения источника|Сумма по группам совпадает с контрольным срезом без удвоения расходов по целям.|M / высокий|
|P2.4 График и экспорт JPG|P2.1, P1.4|Экспорт одного графика в PNG/JPG сохраняет даты, подписи и пропуски на телефоне.|M / средний|
|P2.5 Связь с гипотезой «Влейки»|Согласованные ключи и доступная детализация|Вымышленное объявление связывается с одной версией посадочной на дату, неоднозначное остаётся несопоставленным.|M / высокий|
|P2.6 Дополнительный источник|После проверки полей, условий и квот для каждого источника|Отдельная фикстура Метрики или GA4 проходит контракт дат и единиц, неподдерживаемые измерения отклоняются.|M на источник / высокий|

Предлагаемый порядок решений: сначала демо и плановая проверка, затем надёжность и клиентские ограничения перед любыми реальными данными. Исправления UX независимы от интеграции. Сводить ветки по #9, не разворачивать второй проект интеграции. Для клиентской многопользовательской работы обязательны также P1.8 и проверка восстановления. Дашборды, автоматический мониторинг, дополнительные транспорты и изменение инфраструктуры оценивать отдельно после появления общего слоя чтения.

### Три сильнейших ускорителя разработки

1. **Один синтетический сценарий от UI до транспорта.** Зафиксировать часы, макет, фальшивый источник и временные базы. Воспроизводить ошибки без ПК владельца. Измерять время от изменения до воспроизведения и количество повторных ручных проверок.
2. **Один план данных и снимок для двух preview, экспорта и таймера.** Изменение композиции перестаёт зависеть от Reports API. Контроль — ноль сетевых запросов при перемещении блока, одна проверка семантики метрик на все представления.
3. **Изолированные изменения и матрица миграций #9.** Выделить интерфейс каталога, черновик редактора и границу хранилища. На каждой небольшой ревизии проверять только относящиеся к ней контракты, полный штатный прогон на общей сборке. Измерять число конфликтующих файлов и повторных исправлений при интеграции.

**КТ5 · 26.12.2026, 16:21 UTC.** Аудит по [#12](https://github.com/alexpovstin/direct-module/issues/12) и план сохранены. Ветки и SHA указаны в первой таблице, все эксперименты на issue-6-telegram-mvp, 45b03747ca0b0d5a35315bc7b60feba56eba8693. Управленческих изменений после разрешения старта нет. Физическая приёмка и плановый запуск на ПК открыты. Интеграция, её общие тесты, новые источники и прототип V2 не выполнялись. Следующий шаг — решение владельца по плану и отдельная демо-приёмка. При продолжении сначала сверить #12, комментарии, refs, AGENTS и STATUS с этой ревизией. Самостоятельный повтор не назначен.
