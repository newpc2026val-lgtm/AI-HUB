# Локальні модулі AI Sync Hub — API 1

Створіть у цій папці **окрему папку** з ідентифікатором `local.your-module` і файл `module.json`. Повний приклад `module.json` наведено нижче. Hub читає лише цей JSON, а не виконує довільний код. Відкрийте «Модулі», перевірте назву, опис і дозволи, явно встановіть та ввімкніть модуль. Папка й налаштування залишаються при вимкненні/видаленні з каталогу.

- `id`: local. + латинські малі літери, цифри та дефіс; має збігатися з назвою папки.
- `version`: три цілих числа (наприклад, 1.0.0). При будь-якій зміні вже встановленої декларації збільшуйте версію. Hub не підміняє активний модуль автоматично.
- `apiVersion`: 1.
- `title` і `description`: { "uk": "...", "en": "..." }.
- `permissions`: [] для текстових полів або ["module.storage"] для перемикачів/списків.
- `panel.fields`: від 1 до 12. Тип note (id, kind, label, text), toggle (id, kind, label, default: true/false), choice (id, kind, label, default та options з 2–6 елементів {id,label}). Усі label/text двомовні.
- `home` (необов’язково): true, якщо модулю потрібна компактна картка головної.

API не підтримує сторонні JS/CSS, HTML, запуск програм, читання довільних файлів, доступ до браузера, ключів, мережі або драйверів. Для нових можливостей потрібен окремий переглянутий API ядра. Модуль не змінює інші модулі та не може виконати дію від імені користувача.

У GitHub-каталозі публікуються ті самі декларативні файли зі строгою схемою та SHA-256. Завантаження, встановлення й активація — різні дії; перегляд каталогу сам нічого не запускає.

## Повний приклад локального модуля

Створіть папку `local.focus-panel` і збережіть наведений JSON як `module.json`. Це лише приклад: Hub не встановлює його автоматично.

```json
{
  "id": "local.focus-panel",
  "version": "1.0.0",
  "apiVersion": 1,
  "title": {
    "uk": "Робочий ритм",
    "en": "Focus rhythm"
  },
  "description": {
    "uk": "Приклад локальної панелі з власними параметрами.",
    "en": "Example local panel with separate preferences."
  },
  "permissions": [
    "module.storage"
  ],
  "home": true,
  "panel": {
    "fields": [
      {
        "id": "guide",
        "kind": "note",
        "label": {
          "uk": "Налаштування",
          "en": "Preferences"
        },
        "text": {
          "uk": "Збережені параметри цієї картки не змінюють системні налаштування.",
          "en": "Saved card preferences do not change system settings."
        }
      },
      {
        "id": "quiet",
        "kind": "toggle",
        "label": {
          "uk": "Тихий режим",
          "en": "Quiet mode"
        },
        "default": false
      },
      {
        "id": "pace",
        "kind": "choice",
        "label": {
          "uk": "Робочий ритм",
          "en": "Focus pace"
        },
        "default": "balanced",
        "options": [
          {
            "id": "calm",
            "label": {
              "uk": "Спокійний",
              "en": "Calm"
            }
          },
          {
            "id": "balanced",
            "label": {
              "uk": "Помірний",
              "en": "Balanced"
            }
          },
          {
            "id": "fast",
            "label": {
              "uk": "Швидкий",
              "en": "Fast"
            }
          }
        ]
      }
    ]
  }
}
```
