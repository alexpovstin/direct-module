# Карта кампаний — паспорт приёмки

## Цель текущего среза
Просмотр структуры РК в Direct Module, без правки кабинета. Отдельная ветка
от PR #16, без слияния. Переиспользован v6 UI; частная клиентская карта не входит в GitHub.

## Проверки владельца
1. Откройте локальную панель, выберите «Карта кампаний».
   Видны четыре ветви: красная РСЯ, синяя Поиск; сохранённое отмечено
   «ПРИМЕР СОХРАНЁННОГО», одна плановая ветвь пунктиром. **Все данные синтетические.**
2. Один клик / tap по любому кругу: подробности в поповере над узлом.
   Двойной клик / tap: ровно одно раскрытие или сворачивание. У корня
   нет индикатора и он не сворачивается, у листьев нет плюсика.
   Круглый плюс/минус на внешней стороне от родительской связи только
   показывает состояние, вся поверхность круга — зона жестов.
   Внутри — гео-ID, ключи, сегменты, минус-фразы, логика, объявления.
3. Потяните любой уровень круга мышью или одним пальцем и отпустите:
   узел свободен, упругие связи перестраивают карту. Скрепок и сохранённых
   координат нет. Корень устойчив, но тоже перемещаем во время drag.
   Два пальца поверх узла — масштаб; проверьте реальный touch отдельно.
   Камера не меняется при раскрытии, «Вписать» — только по кнопке.
   Площадь дочернего круга 61,8% родительской, диаметр ~78,6%.
4. В РСЯ раскройте объявление → креативы → изображение. Один клик по узлу изображения, затем «Форматы предпросмотра»
   показывает восемь статических макетов и отдельную карточку видео
   «не установлено». Это синтетические схемы, не обещание обрезки Яндекса.
5. Нажмите «Открыть локальный пакет», выберите
   `examples/campaign-draft-synthetic.json`. Все его ветки — **план**.
   Файл остаётся в браузере, не загружается на сервер, не создаёт РК.
   Ограничение пакета: JSON версии 1, mode preview_only, ≤ 500 КБ, ≤ 4 РК,
   ≤ 8 групп на РК, ≤ 10 объявлений в группе. Обзор «всё» ограничен 160 узлами.
   Несоответствующий файл оставляет прежнюю карту. Сброс «Демо».
   Прямые geo-настройки, реальный статус, несколько заголовков и фото не
   извлекаются из v1 пакета; это ограничение формата, не заполненные поля.
6. Вернитесь в панель. Проверка не требует входа в Яндекс и не имеет
   операций записи. Не отправляйте реальные пакеты в GitHub.

## Разработчику
Штатный Linux/Windows набор проверяет маршрут и локальные ассеты. Opt-in:
`uv run --locked --extra reports pytest tests/browser_reporting.py -k campaign_mindmap_review`.
Привязка реального подтверждённого снимка read-only и приватные ассеты
из локального хранилища — следующий этап, после сверки идентификаторов
и формата. Не подключать синтетический пример к реестру фактов.

В v9 один TapGate отличает одиночное действие, двойное и отмену при движении/двух касаниях. Временный drag без pin, равная упругость и зазор, мягкая стабилизация корня. Целевой тест `node tests/campaign_mindmap_physics.cjs`: полное раскрытие, коллизии, drag/release по всем глубинам, корень, площадь и камера, tap gate. Физический телефон/FPS не измерены.

Уточнение v10: связи прямые от границ кругов. Повторный одиночный клик закрывает подробности выбранного узла, двойной переключает ветку. Поповер предпочитает верх, при тесноте бок, иначе другую свободную полосу; ширина/высота ограничиваются и содержание прокручивается. Если выбранный узел занял практически весь экран, детали скрываются с предложением уменьшить масштаб/переместить карту. Геометрический тест проверяет 1058 допустимых позиций без пересечения bounding box выбранного круга, физика и реальные touch/FPS не изменены.

Уточнение v11 после принятия механики v9: плюсик касателен снаружи круга, для его внешней области зарезервирован невидимый радиус. Только корневой круг при drag переносит мягкую точку сборки на новое место при release; остальные остаются временно перетаскиваемыми и перестраиваются после отпускания. Сброс положения возвращает точку сборки к исходной. Node проверяет перенос точки, движение дочерних ветвей и отсутствие перекрытий; физический браузер не проверен.

Уточнение v12: плюсик только у закрытой ветки, одиночный tap по нему открывает ровно раз и удаляет индикатор; двойной tap по parent закрывает. Root без плюса. Короткая смысловая подпись отделена от полного названия; на малом масштабе шрифт не уменьшается ниже 10 экранных px, label скрывается при диаметре <44px, 2–3 строки без разрыва слова. Целая SVG-рамка вместо конфликтующих CSS border-left, красный цвет РСЯ/синий Поиск наследуются потомками; статус отдельно. Stroke 2px, dash 6/gap 5px, planned ring скрывается при окружности <66px, planned edge при длине <26px. Пороги конфигурируются DASH_STYLE, зум восстанавливает пунктир. Реальное визуальное переполнение и сенсорные жесты ещё проверить вручную.

Уточнение v13 (отдельный новый прототип): world-space font H1 и H2 пропорционален диаметру, H1 читается с 12px; H2 скрывается раньше, затем вместо текста иконка. Минимальный масштаб зависит от viewport, root/campaign bounds и видимого icon; при невозможности уместить всё в читаемом масштабе не уменьшает бесконечно, используйте pan. Двойной клик по корню сбрасывает детализацию (не точку сборки), fit корня и РК; double/+ раскрывает и плавно вписывает parent+children, collapse возвращает на родительский уровень. Ручной pointer/wheel отменяет tween, drag сам по себе не запускает fit. Image node виден thumbnail, один tap открывает sheet из полей конкретного родительского объявления; в demo/плане source явно синтетика, не фактический вид Яндекса. PR20 reusable расширенные дополнения — отдельно до интеграции; неизвестные поля не выдумываются. Node проверяет fit bounds/порог, reset, типографику и связь изображения с полями. Реальный браузер, touch и визуальная сходимость fit ещё требуют приёмки.

### v14 — оптимизация и фильтры
Во всех шагах projection использован spatial hash grid, variable radii и multi-cell AABB, точная узкая проверка; после перемещения индексы обоих коллайдеров обновляются, кандидаты повторно запрашиваются после текущего j, сохраняется порядок исходного all-pairs. На малом графе при первых 10 шагах топологии и плотных случаях adaptive brute, дальняя глобальная repulsion O(N²) оставлена. RAF budget 9 ms между шагами, один тяжёлый шаг может быть длиннее; SVG reuse/culling, Expand All max500. Node exact parity 71/98/300/500 sparse+dense. [Технический референс](https://learn.physics-simulation.org/examples/spatial_hashing.html). Цифры не являются измерением физического FPS.
Фильтр default «Все»; filled/active/missing/unknown не объединяют неизвестное с отключённым или пустым. Active означает включённую настройку, не запущенную РК. Контекст предков остаётся, показано число скрытых узлов; данные popover не вырезаются. Collapse fit охватывает видимые открытые ветви родительской группы. Приватные ассеты хранятся по content hash один раз; синтетическая версия содержит только свой placeholder, поддерживает hydration registry. Ручная приёмка: переключить фильтры, раскрыть всё, проверить отсутствие пересечений/видимость и возврат thumbnail; реальные FPS и touch отдельно.

### v15 — полный обзор и источники
Иконка или миниатюра сверху, подпись ниже; корневой символ графа не является плюсом. Полный обзор («Раскрыть всё» и «Вписать») вписывает текущие границы всех видимых узлов с полями и во время асинхронного успокоения поддерживает вписывание до ручного жеста. Нижняя граница overviewFloor зависит от размера экрана и полного bounding box, не от мельчайшего листа; 15% запас ручного уменьшения; значение конечное и положительное. Сфокусированные ветви используют прежний читаемый режим, мелкие подписи скрываются семантически. Физика/grid неизменны. Unknown и not_returned раздельны по деталям, обе доступны в фильтре «Не подтверждённые»; not_returned не является missing или disabled. В деталях таргетинга — ссылка на утверждённый каталог 105 полей без новых узлов; источник/частичную API-диагностику поддерживают опциональные source и apiNote. Repo fixture остаётся синтетикой; приватный диагностический снимок вне GitHub.
Проверки Node: 98/300/500 sparse+dense на 320×430/390×590/1440×900, fit boundaries, bounded overview floor, manual minus, root glyph, not_returned, previous exact parity. Реальное визуальное расположение и touch не подтверждены.

### v16 — исправление каскада экспорта
В реально доставленном v15 override ошибочно вставлялся в первый из десяти style-блоков, позже старые order:-2/-1 возвращали текст вверх. Новая последняя группа правил и явные inline order на каждом созданном узле фиксируют иконку/thumbnail 0, заголовок 1, статус 2; факт/solver/zoom unchanged. Добавлен opt-in Playwright regression на 390/1440 и пяти масштабах, проверяет computed order и screen rectangle icon.bottom <= title.top. Он не выполнен в среде без исполняемого Chromium; проверки фактического HTML source cascade, unchanged data/solver и JS syntax PASS. Не заявляется визуальная приёмка.


### v17 — синхронные ступени обзора
Весь viewport получает один data-lod: details → titles → icons → circles → lines. Порог вычисляется по минимальному диаметру среди видимых узлов, не независимо для каждой карточки. На последней ступени скрыты заливка/рамка/иконки/фото/подписи, связи идут от центра к центру; DOM hit targets сохраняются для жестов, доступен zoom-in. Плановые связи больше не скрываются по длине до исчезновения узлов; stroke 2, dash 6/gap 5 screen-space сохранены. Нижний ручной предел 2.5% или меньше для fit большого графа, finite, focused auto-fit остаётся прежним. Принятая физика/grid не изменены. В кадре удалены три индивидуальные classList-операции и две повторные typography properties на каждый узел, cached exp и scale; offscreen DOM geometry updates пропускаются. На 98 приватных геометрических круглах после 16 и 76 шагов максимальное визуальное пересечение 0 в Node; это не доказывает отсутствие пересечений линий/индикаторов, DOM/touch/FPS. В тесте 59.65 ms/16, 102.73 ms/60, синтетические времена одного запуска. Полный suite Node PASS, добавлен opt-in browser test (не выполнен). Закреплённая проектная ссылка предусмотрена отдельно от фактического API source, открывается как карточка; в private snapshot root and five landing details, без скриншота/photo write. Прямоугольные лепестки в natural aspect ratio и фото/preview нуждаются в отдельном проходе collision shape validation; существующий gallery сохранён, 98 узлов и ассеты сохранены. No live/public changes.

### v18 — инерция и читаемый локальный фокус
Инерция камеры от 0 до 100% (default 45), velocity px/ms, сглаживание, cap 2.5 px/ms, интегрированное экспоненциальное затухание, прекращение при velocity <.018 или max 1.1s, не стартует после паузы >90ms. Только drag пустого фона; node/plus/pinch не запускают. Новое касание, zoom/reset/fit/filter и изменение slider отменяют. Отдельно focus-floor учитывает общий LOD threshold заголовков для малого узла; если вся раскрытая ветка не помещается, честно показывает подсказку pan вместо скрытия заголовков. Overview Fit прежний. Node decay, zero, stale, finite focus vs overview, previous parity PASS; private 98 count/syntax PASS. Реальный browser/touch не проверен. Не изменены physical solver, data, assets, gallery; v17 артефакт сохранён.

### v19 — строгий минимум, инерция 300%, единое «Подробнее»
Последняя директива отменяет ручной line-only: camera floor сохраняет минимум 8 CSS px для минимальной icon, если весь граф не входит при этом масштабе — explicit pan hint, не тайный сброс предела. Canvas заголовки очищены от декоративных разделителей без изменения данных. Inertia slider 0–300%, default100; возраст релиза ≤180ms, speed cap 3.2px/ms, max travel=min(1200px,1.25 viewport diagonal) с минимумом 180px, duration ≤2.4s; чистая модель при одинаковом 1px/ms начальном v даёт ~378px при 100% и ~913px при 300% до cap. Stop on pointer/zoom/fit/reset сохранён. Единый modal fixed inset uniform max safe-area/12px, backdrop blur, inert map/header, focus trap Escape/close; tap без движения closes, scroll/link/image/button не closes. Статус badge только read-only, с явной unknown/plan/off. Пользовательская раскладка next preview v20 отдельно, no changes to solver. Private Node checks PASS 98, source syntax PASS; репозиторные проверки pure JS в V8 isolate прошли (Node process недоступен после отключения executor, URL/assert shim), browser test добавлен, не выполнен. No API/write/deploy.

### v20 — прямоугольные креативы и объявление внутри «Подробнее»
Изображение — прямоугольная лепестковая плитка, исходное соотношение сторон (private 1050×788 / 1050×1050), центр фото = прежний физический anchor. Диагональ плитки ≤ диаметра прежней круглой envelope, collision solver/grid unchanged; при наличии заголовков reserve for caption, краткий caption может быть усечён, полный title доступен в modal/aria. При LOD icons используется 94% диагонали; circles/lines внутренний режим скрывает media. Single tap opens exact parent ad, selects corresponding photo; modal содержит варианты конкретного объявления, 8 условных РСЯ + video absent, 3 Search без фото. Синтетическая fixture хранит previewRecord per ad, private exact snapshot 5 ads cross-verified against provided preview data, 5 picture refs → 2 byte-identical assets; data:image bytes only one registry (плановый кандидат отдельно). Не выдаём условный формат за фиксированный показ/раскладку Яндекса; дополнительные поля partial diagnostics empty/null, чужие/unknown fields не выдуманы. Existing no-screenshot landing link unchanged; no API/cabinet/site writes. Private 98 count, five ad cross-match, ratio/envelope 0 overlap geometric after16 steps, Node full suite PASS; browser integration tests added/updated, unavailable executable (not visual acceptance).

### v21 — паспорта, композиция, локальный фокус (owner-approved)
Название centered independently from top-edge emoji and subtitle; siblings unique by deterministic semantic family/fallback, icon avoids tangent plus in 360 sampled angles. Private brand SVG from two byte-identical local copies of user-owned project landing; live published copy not verified, repo synthetic placeholder, no logo data published. Focus bounds conservatively include previous plus envelope and 1.35r icon; follow bbox through settling until explicit camera gesture; dense targeting spring rest may shorten only when collision envelope permits (root anchor, collider projection unchanged). Icon floor uses actual 32% glyph scale; strict floor may require pan. Modal breadcrumbs → entity title → status; visually hidden accessible close + Escape; concise goals, budget plan distinct, single provenance, catalog link on root, separate moderation unknown and actual delivery/parameter state. Private 98 count, five previews/two assets unchanged, no screenshots. Node full suite PASS, 360 placements and geometric zero circle overlaps after 16 steps; actual DOM/touch unverified. v20 retained, no live writes/deploy/merge.

### v22 — прозрачные знаки и настройки
Private logo mark = ровно два оригинальных зелёных SVG path из локальной копии подготовленной посадочной (fill и path d unchanged, original wordmark black paths excluded), published website not rechecked. Emoji/mark transparent (native emoji intrinsic background outside CSS control). Global X/Y relative radius, fixed independent of plus; plus may shift along tangent near icon, never moves icon. Titles 1–3 centered, subtitle separate; icon-only smoothly centers glyph. Full bounds conservative include configured overhang plus previous envelope. Separate compact settings button, horizontal 4-sector native scroll-snap carousel: inertia 0–300, text CSS px, strict icon CSS px, X/Y radius %, link rest length collision-safe adjustable. Session-only settings. New touch cancels inertia; root anchor, preview and data preserved. Card child labels no duplicated type/status; clearly labeled external links, source once subtle, 105 catalog on root. Actual private 98 count, five ads/2 actual assets, 360 fixed-icon plus angles, threshold/fit bounds, zero geometric circle overlap after16, syntax PASS. Node full suite PASS; browser/snap/touch not tested (Chromium executable absent), opt-in test added. No screenshots, real account or site changes, deployment/merge.
