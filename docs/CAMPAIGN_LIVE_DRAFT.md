# #14 — кандидат на создание строго неактивных черновиков

**Принцип:** Анри не отправляет на модерацию, не включает показы, не
переносит деньги и не меняет существующие кампании. Владелец сам решает
когда модерировать и запускать. На синтетических HTTP-ответах проверен
узкий адаптер v501, но **реального запроса записи/приёмки в Яндексе ещё не
было**. Новая команда `review` по умолчанию ничего не отправляет.

## Важное изменение API

С 30 июня Яндекс не позволяет создавать текстово-графические объявления
ЕПК (`TextAd`). Используется [ResponsiveAd](https://yandex.ru/dev/direct/doc/ru/ads/add):
один из допустимых 1–7 заголовков и один из 1–3 текстов; до 3 неархивных
объявлений в группе, до пяти изображений. Это сохраняет раздельность
экспериментальных креативов. Прежний dry-run `campaign_draft`/`campaign_write`
не является исполнимым API-пакетом. Новый хеш обязателен.

[Campaigns.add](https://yandex.ru/dev/direct/doc/ru/campaigns/add-unified-campaign),
[AdGroups.add](https://yandex.ru/dev/direct/doc/ru/adgroups/add),
[Keywords.add](https://yandex.ru/dev/direct/doc/ru/keywords/add),
[Keywords.update](https://yandex.ru/dev/direct/doc/ru/keywords/update): создание
новых ЕПК, групп и фраз; API автоматически создаёт `---autotargeting`.
В Поиске этот авто-критерий обязателен, выбираются только Exact и без
конкурентных брендов. Прямой [автотаргетинг API](https://yandex.ru/dev/direct/doc/ru/best-practice/auto-targeting)
описывает РСЯ как отключённый по умолчанию; здесь для РСЯ требуется
подтверждение SUSPENDED. Не предпринимается попыток включить/отключить
авто-критерий неизвестной группы; поиск использует только точный `Keywords.update`
на ID авто-критерия **созданной нами** группы, с проверенным родителем.
API принудительно связывает динамические места поиска с поисковой выдачей
при создании. Веб-проверка точного размещения остаётся обязательной.

## 1. Изображения либо существующие хеши, либо отдельный upload

Используйте проверенные Yandex hashes существующих изображений аккаунта.
Если нужны новые, модуль `campaign_live_images` отдельно проверяет
1–5 заранее одобренных PNG-файлов (регулярные 450..5000 px, 3:4..4:3,
до 10 MB), байтовый SHA-256 и имя файла внутри каталога манифеста.
Это консервативное подмножество [официальных форматов](https://yandex.ru/support/direct/ru/efficiency/images).
Манифест локальный, не сохранять в Git клиентские файлы или реальные ID.
Пример структуры (фиктивные значения):

```json
{"assets":[{"asset_id":"example-image","file":"example.png","sha256":"<точный SHA-256 одобренного PNG>"}]}
```

Существующий Python на ПК, без `uv sync`, миграций и переноса токенов:

```powershell
python -m direct_module.campaign_live_images review <manifest.json> --organization-id <ORG> --account-id <LOCAL_ACCOUNT> --client-id <YANDEX_CLIENT> --vat-bps <CONFIRMED_VAT_BPS>
```

После ОТДЕЛЬНОГО подтверждения точного аккаунта, файлов и полной SHA-256
плана (`plan_sha256`) оператор может выполнить **только** следующую команду:

```powershell
python -m direct_module.campaign_live_images apply <manifest.json> --organization-id <ORG> --account-id <LOCAL_ACCOUNT> --client-id <YANDEX_CLIENT> --vat-bps <CONFIRMED_VAT_BPS> --confirm-plan-sha256 <APPROVED_SHA256> --confirm 'UPLOAD REVIEWED DRAFT IMAGES ONLY'
```

Она использует [AdImages.add](https://yandex.ru/dev/direct/doc/ru/adimages/add)
по одному PNG и [AdImages.get](https://yandex.ru/dev/direct/doc/ru/adimages/get)
для проверки типа и хеша. Журнал `campaign-live-image-journal.sqlite3`
отдельный от действующей БД. Полученные хеши сохраняются **локально** в
`draft-image-hashes.json` рядом с манифестом, не выводятся в shared log.
Повтор при подтверждённом хеше не повторяет add; таймаут/неизвестный ответ
останавливает операцию, не перезапускать автоматически.

## 2. Предпросмотр содержимого (без сети)

Подготовить согласованный настоящий пакет и supplement: `image_hashes`
(mapping asset_id → полученный Yandex hash), `negative_phrases` (список для
каждой группы, включая явный пустой список РСЯ при отсутствии минус-фраз),
`region_names` (mapping строки ID → точное официальное название региона).
Согласовать географию и фактическую работоспособность каждой посадочной;
placeholder `.invalid` запрещён в apply. Проверить настоящие значения
организации, локального account ID и Yandex Client ID. StartDate временно
не раньше 7 дней от даты просмотра/выполнения; январь 1 на этом этапе
не устанавливается. Яндекс включает показы после модерации/оплаты не ранее
StartDate; менять дату, модерировать и запускать может только владелец.
Временный предохранитель не заменяет проверку DRAFT/OFF.

```powershell
python -m direct_module.campaign_live_draft review <package.json> --supplement <supplement.json> --organization-id <ORG> --account-id <LOCAL_ACCOUNT> --client-id <YANDEX_CLIENT> --region-id <REGION_1> --landing-host <APPROVED_HOST> --vat-bps <CONFIRMED_VAT_BPS>
```

Повторять `--region-id` для всех согласованных регионов. Вывод содержит
полный план, его SHA-256, распределение 8000/12000 рублей с НДС и округлённые
вниз нетто-лимиты в микрорублях. Не передавать полный локальный вывод в
публичный чат/Issue. Сверить содержание и точный хеш с владельцем.

## 3. Apply — отдельно после подтверждения владельца

```powershell
python -m direct_module.campaign_live_draft apply <package.json> --supplement <supplement.json> --organization-id <ORG> --account-id <LOCAL_ACCOUNT> --client-id <YANDEX_CLIENT> --region-id <REGION_1> --landing-host <APPROVED_HOST> --vat-bps <CONFIRMED_VAT_BPS> --confirm-plan-sha256 <APPROVED_SHA256> --confirm 'CREATE DRAFT ONLY'
```

До любых записей: локальная машина Windows, существующая Direct Module
SQLite открывается `mode=ro` и только для точной связи организации/аккаунта
с Yandex ClientId; локальное get_spending, штатное защищённое хранилище,
[Clients.get](https://yandex.ru/dev/direct/doc/ru/clients/get) целевого аккаунта
и положительное EDIT_CAMPAIGNS, RUB, не архив, доступ ЕПК, площадки,
роль CHIEF/DELEGATE. Поддержаны только own/agency route, managed пока
блокируется. Агентский токен отдельно проверяется на его собственном
представителе. Проверяется точное процентное VatRate (если Яндекс вернёт
другую единицу, остановка до уточнения),
[Dictionaries.get](https://yandex.ru/dev/direct/doc/ru/dictionaries/get)
— минимум недельного бюджета, точные гео-ID/названия, часовой пояс Уфы;
[AdImages.get](https://yandex.ru/dev/direct/doc/ru/adimages/get) — целевые хеши.
Яндекс может отклонить API write несмотря на положительные признаки права.

Журнал `campaign-live-draft-journal.sqlite3` фиксирован рядом с рабочей БД,
но отделён от неё собственным application_id. Чужой файл отклоняется.
Каждый add и единственное обязательное update резервируются до вызова,
полученные ID сохраняются сразу после ответа. Ошибки, предупреждения,
таймаут, неизвестный ответ, неподтверждённое состояние блокируют дальнейшие
add и повтор. Точный повтор проверенных операций только заново читает.
Для новой версии плана этого же клиента требуется явное ручное разбирательство
(намеренно не поддерживается автоматический импорт изменённой версии).
Проверяется отсутствие совпадающего имени новой кампании, кроме ID текущего
журнала. Существующие кампании не редактируются, не удаляются, не запускаются.

[Campaigns.get](https://yandex.ru/dev/direct/doc/ru/campaigns/get) и
[Ads.get](https://yandex.ru/dev/direct/doc/ru/ads/get) подтверждают DRAFT/OFF,
нулевые показы/клики у новой кампании, точную дату, бюджет/размещение,
контент и ссылки. `AdGroups.get`, `Keywords.get` проверяют родителя, регионы,
минус-фразы, статус, авто-критерии. Все объекты перепроверяются в конце.
Если ответ сервера не соответствует строгим ожиданиям, команда возвращает
`blocked`, журнал сохраняет фактические ID. **Не удалять журнал и не делать
повторный импорт**, пока не выяснен результат. `draft_verified` — только
положительная сверка статусов в момент операции, не разрешение на модерацию.

## Резерв: официальная Excel-форма

[Официальный XLSX](https://doc-static.yandex.net/src/support/direct/ru/files/direct_example.xlsx),
[правила заполнения](https://yandex.ru/support/direct-commander-new/ru/advanced/file-format),
[Управление с Excel](https://yandex.ru/support/direct/ru/alternative-interfaces/xls-interface).
Шаблон нельзя заменять придуманными столбцами: XLSX содержит одну кампанию,
вкладки Тексты, Регионы и Словарь значений полей. Создавать новую кампанию,
не изменять существующие и не заполнять ID существующих объектов. Тип
комбинаторного объявления, основная/дополнительная строка и номер группы
по официальной структуре. После импорта проверить стратегию, бюджет и
Поиск/РСЯ: Яндекс предупреждает о дефолте без лимита и по всем площадкам.
Не отправлять на модерацию или запускать. Файл шаблона через web lookup
не удалось получить, поэтому непроверенный XLSX не генерировался.
