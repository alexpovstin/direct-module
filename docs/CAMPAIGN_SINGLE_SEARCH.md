# #14 — одна профессиональная кампания Поиска, отдельный v2 контракт

Не заменяет карточку v1 (две кампании 8000/12000). Только один новый
Search, одна группа Уфа (Direct ID 172), восемь фраз, десять минус-фраз,
одно ResponsiveAd без изображения, 1200 ₽ с НДС 22% (983.60 ₽ net,
983600000 API micro). 80 000 ₽/месяц — отдельный совокупный медиаплан, не
лимит этой кампании. Перенос остатков и смена бюджета могут влиять на расходы.

## Проверка без сети

```powershell
uv run --locked --python 3.12 python -m direct_module.campaign_live_draft review-single examples/campaign-single-search-synthetic.json --supplement examples/campaign-single-search-supplement-synthetic.json --capture-report examples/campaign-single-search-capture-report-synthetic.json --capture-raw examples/campaign-single-search-capture-raw-synthetic.json --organization-id 900001 --account-id 900002 --client-id 900005 --region-id 172 --landing-host example.invalid --vat-bps 2200
```

Эта команда только формирует JSON, SHA-256 и 11 операций add (одна РК,
одна группа, восемь фраз, одно объявление). Дополнительно одна узкая
настройка автотаргетинга новой группы. Никаких HTTP-вызовов.
Синтетические ID трех существующих кампаний и домен не пригодны для записи.

## До реальной записи (отдельное решение владельца)

1. Локально, в существующем аккаунте, получить точные organization/account/client
   IDs, account route, права, VAT, валютный минимум, квоты. Только Windows с
   существующим DPAPI и БД read-only. Не передавать токены и ID в GitHub.
2. Получить актуальные Id/Name/Type/Status/State трех существующих кампаний;
   сверить отсутствие четвертой и близких названий. Незавершенный UI не трогать.
3. Экспортировать реальные три РК только методами get, с параметрами
   кампаний, групп, фраз, объявлений, доступных условий показов, быстрых
   ссылок, уточнений, image hashes. Сохранить сырой JSON локально и
   отдельный отчет сравнения схемы. Только отчет и raw с соответствующими
   контрольными суммами разрешают review/apply. Не публиковать raw.
   Подставить фактический утвержденный HTTPS URL и отдельные стабильные
   идентификаторы объявления/группы/креатива, проверить landing и цели.
   Дата удержания должна быть >= текущая дата Москвы + 7 суток.
4. Владелец отдельно принимает фактический пакет + SHA review, включая
   DynamicPlaces=YES (наследуются SearchResults; API не гарантирует отдельное
   отключение) и RegionIds=[172], не HOME-сегмент. При несогласии — stop.
5. Только затем допустим режим apply-single с отдельными параметрами
   --confirm-plan-sha256 <approved SHA> и --confirm "CREATE ONE SEARCH DRAFT ONLY".
   Домен example.invalid запрещен даже при подтверждении. До отдельного
   разрешения режим apply-single не вызывать.

Проверки перед записью: точный клиент, роль/гранты, VAT, RUB, тип ЕПК,
квоты, гео, валюта и минимум, отсутствие дубликатов, snapshot трех существующих
РК. Отдельный локальный журнал campaign-single-search-journal.sqlite3 рядом
с рабочей БД не переиспользует прежний журнал. Резерв перед каждым запросом,
ID сохраняется сразу, чтение состояния каждой сущности; таймаут/ошибка/
warning блокирует повтор. Драфт DRAFT/OFF и 0 показов/кликов, проверка трех
предыдущих РК в конце. Не удалять журнал при неопределенности. Изображения
не запрашиваются и не загружаются. Абсолютный запрет moderate/start/resume,
платежей и изменений существующих кампаний. Проверки с MockTransport;
фактическая запись/совместимость ответа не подтверждена.

Официальные источники:
- https://yandex.ru/dev/direct/doc/ru/campaigns/add-unified-campaign
- https://yandex.ru/dev/direct/doc/ru/ads/add
- https://yandex.ru/dev/direct/doc/ru/keywords/update
- https://yandex.ru/dev/direct/doc/ru/dictionaries/get
- https://yandex.ru/dev/direct/doc/ru/clients/get
- https://yandex.ru/support/direct/ru/strategies/week-budget

## Контракт снимка (два локальных JSON)

`--capture-raw`: объект с массивом `campaigns` (ровно три исходные
строки Campaigns.get, с Id/Name/Type/Status/State; дополнительные параметры
разрешены). Остальные данные API в дополнительных ключах по сервисам,
связанные только с этими тремя РК и без токена/приватных полей. SHA-256
байтов файла записывается в raw_sha256 отчета.

`--capture-report`: schema_version=1, source=actual_api_readonly
(синтетический пример source=synthetic не допускает apply), target с
organization_id/account_id/client_id, campaigns — ровно три локально
подтвержденные записи Id/Name/Type/Status/State в порядке пакета,
services — ровно campaigns, adgroups, keywords, ads, targeting, sitelinks,
callouts, adimages. Для каждого status=complete/not_applicable/unsupported
и массивы requested, present, null, missing, unsupported (каждое
запрошенное поле должно быть учтено, null отличается от отсутствующего).
Первые четыре сервиса обязательны complete и Id среди present. Для
campaigns должны присутствовать все пять базовых полей. Остальные
сервисы при отсутствии явно отражаются, без домысливания. Пример
отчета в examples. SHA-256 байтов отчета записать в capture_review_sha256
пакета до review. При несоответствии повторно не отправлять.
Владелец принимает и сам отчет о сравнении, и точный SHA плана; автоматически
сгенерированный synthetic файл для live не пригоден. Экспортер сам по себе
в этой итерации не разработан: реальный capture координируется отдельно.

Для локального read-only экспорта: Campaigns.get по exact Ids; AdGroups.get
по CampaignIds; Ads.get по CampaignIds/AdGroupIds; Keywords.get по
CampaignIds/AdGroupIds. Для дочерних сущностей проверять родительские ID;
если API ответил LimitedBy — читать следующую страницу с тем же отбором,
сохранять курсор и дедуплицировать. Sitelinks.get/AdExtensions.get/AdImages.get
только по ID/хэшам из этих объявлений; при пустом списке запрос не нужен.
Условия аудитории/RetargetingLists только связанные ID, запросы поддерживаемых
полей сверять по текущей документации. Официальное отсутствие map HOME
в AdGroups.add нельзя подменять RegionIds. Максимальный размер evidence
10 МБ на файл; если снимок больше, выделить согласованное расширение.
