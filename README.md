# AI Sync Hub Rebuilt

**7.6.0 — оглядовий знімок кваліфікованих джерел ядра.** Публічного інсталятора поки немає.

- [Джерела версії 7.6.0](source-releases/7.6.0/README.md): основа чистого Hub, без вбудованих додаткових модулів та без середовища виконання.
- [Каталог декларативних модулів](catalog/index.json): чинний local.checklist 1.0.0, збережений без змін.
- [Окремий каталог Orbit](catalog/first-party/README.md): точний пакет першої сторони з фіксованими SHA-256, який сумісне ядро може перевірити після явного вибору користувача.

Попередні джерела 7.5.0 збережено в історії Git у [попередньому коміті](https://github.com/newpc2026val-lgtm/AI-HUB/tree/1443c33bd80d1d1427d36aa9f7076ffbc6f7378a). Гілка main містить лише актуальні джерела 7.6.0 та каталог модулів; старі кореневі папки прибрано, історія не переписувалася.

Чистий Hub передбачає порожній набір додаткових модулів. Публічний каталог доступний без токенів; метадані можна оновити без завантаження пакета. Завантаження не встановлює модуль: користувач окремо обирає встановлення, а згодом може його вимкнути чи ввімкнути. Для локальних декларативних модулів Hub створює інструкцію AGENTS.md зі справжнім прикладом.

Зображення провайдерів у публічному варіанті замінено нейтральними авторськими позначеннями (не офіційні логотипи). Зберігається основний вигляд Hub, світла/темна теми, фон і розташування елементів. Інші модулі (Температури, Telegram, MistralEmber, Skyline та інші) не включені до ядра цієї версії. Не заявлено їхню роботу без окремого створеного й перевіреного модуля.

Цей репозиторій не містить готового Setup.exe, Python/Qt runtime, CLI/SDK, драйверів, персональних чатів або секретів. Розповсюдження інсталятора, підписання та тест встановлення в чистому профілі потребують окремого завершення. Живого входу в акаунти та доступності окремих моделей цей знімок не підтверджує.

Для власних оригінальних джерел 7.6.0 обрано ліцензію MIT; сторонні матеріали й історичні версії мають окремі умови. Публічна видимість файлів не створює додаткового дозволу на їх використання; ліцензії перевірених сторонніх ресурсів збережені у джерелах.

---

## English

7.6.0 contains a qualified public-core source candidate, not a signed standalone installer. The historical 7.5.0 tree is preserved; the declarative catalog remains unchanged, and a separate exact host-pinned Orbit package is included. No optional module is installed by default. Neutral original provider identifiers replace proprietary logos. See the [source review and integrity notices](source-releases/7.6.0/README.md).

## License scope

Project-owned original 7.6.0 source is available under the scoped [MIT License](source-releases/7.6.0/LICENSE). See [third-party notices](source-releases/7.6.0/THIRD-PARTY-NOTICES.json). Orbit has a separate [scoped MIT license](catalog/first-party/hub.pet/LICENSE) and [provenance notice](catalog/first-party/hub.pet/PROVENANCE-LICENSE.md); the embedded artwork provenance remains unverified. This does not relicense the historical repository tree or its unchanged legacy catalog, third-party components, or third-party artwork.

## Release integrity

The 7.6.0 source pins the owner's approved public Ed25519 release-verification key. Public release notifications are metadata only; the native dialog verifies selected local release manifests and packages and can stage an inert pending copy only on explicit approval. No automatic installation or Windows Authenticode claim. See [release review](source-releases/7.6.0/README.md#release-review-and-integrity).

Виправлення першого запуску ядра: відсутність додаткових модулів більше не перериває роботу локального API й діагностики; програма показує версію 7.6.0. Див. [результати перевірки джерел](source-releases/7.6.0/README.md#first-launch-qualification). Інсталятор із виправленнями ще тестується.

Нові чисті профілі за замовчуванням використовують темну тему та графітовий значок Slate. Явно збережені налаштування вигляду не змінюються.
