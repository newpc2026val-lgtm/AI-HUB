# AI Sync Hub Rebuilt

**7.6.1 — кваліфікований знімок ядра, підготовлений до контрольного встановлення.**

- [Джерела 7.6.1 та результати перевірки](source-releases/7.6.1/README.md)
- [Попередні джерела 7.6.0](source-releases/7.6.0/README.md)
- [Каталог декларативних модулів](catalog/index.json)
- [Окремий каталог Orbit](catalog/first-party/README.md)

Hub зберігає компактний інтерфейс, єдиний робочий простір чатів та окремі модулі. CodeBuddy CLI інтегровано через офіційні підтримувані інтерфейси; доступність конкретних моделей залежить від фактичної підписки і каталогу. Живий вхід до облікового запису не є частиною автоматичних тестів.

Чистий Hub за замовчуванням не встановлює додаткових модулів. Доступ до публічного каталогу не потребує токена; встановлення модуля є окремою дією користувача.

[Релізи Windows](https://github.com/newpc2026val-lgtm/AI-HUB/releases) — публічний інсталятор стане доступним після завершення контрольного встановлення. Репозиторій джерел не містить середовища Python/Qt, CodeBuddy CLI/SDK, персональних чатів або приватних ключів.

Підпис Ed25519 маніфесту релізу перевіряє цілісність пакета. Він не є Windows Authenticode і не скасовує захист Windows.

## License / Ліцензія

Власні оригінальні джерела 7.6.1 доступні під [MIT](source-releases/7.6.1/LICENSE). [Сторонні матеріали й атрибуція](source-releases/7.6.1/THIRD-PARTY-NOTICES.json) мають власні умови. Історичні джерела, сторонній CLI/SDK та ресурси не отримують нової ліцензії. Самостійні модулі мають окремі ліцензії, як-от [Orbit](catalog/first-party/hub.pet/LICENSE).

---

English: 7.6.1 is a qualified public-core source candidate. The prior 7.6.0 source remains available. No optional modules are installed by default. Official CodeBuddy CLI/SDK integration does not imply account-specific entitlement. The Windows package is undergoing owner-side installation verification; the public catalog and source are available without tokens.
