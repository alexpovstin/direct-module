# Direct Module · архитектурный аудит [#12](https://github.com/alexpovstin/direct-module/issues/12)

26.12.2026 UTC · [уточнение](https://github.com/alexpovstin/direct-module/issues/12#issuecomment-8093327930) · ветка `docs/issue-12-audit-20261226` от main `ce47aeac77e1ecf6f8bd2eb71c557f1327a1a3a0` (без workflow на push). Исследуем #10, локальный HEAD совпал с GitHub. Все ссылки без иной пометки относятся к #10. Срезы PR не образуют единой поставки.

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
