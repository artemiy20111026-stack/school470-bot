# Туториал: GitHub → BotHost

Пошагово, без установки Git — всё делается через сайт GitHub и панель
BotHost. Папка для загрузки уже подготовлена:
`C:\AI_Projects\school470_bot_github`.

> Важно: в этой папке **нет** файла `.env` с токенами. Это специально —
> секреты нельзя выкладывать на GitHub. Их впишем в панели BotHost.

---

## Шаг 0. Что понадобится

- Аккаунт GitHub — https://github.com/signup (если нет).
- Аккаунт BotHost — https://bothost.ru
- Токен бота из @BotFather (уже есть).
- Ключ DeepSeek (уже есть в локальном `.env`).
- Папка `C:\AI_Projects\school470_bot_github`.

**Перед запуском на сервере остановите бота на компьютере.** Иначе два
процесса с одним токеном будут конфликтовать
(`Conflict: terminated by other getUpdates request`).

---

## Часть 1. Загрузка на GitHub

### 1.1. Создайте репозиторий

1. Откройте https://github.com/new.
2. **Repository name**: `school470-bot`.
3. Выберите **Private** (обязательно: в JSON лежат Telegram ID учеников).
4. Галочку «Add a README file» можно не ставить.
5. Нажмите **Create repository**.

### 1.2. Загрузите файлы

1. На странице нового репозитория нажмите
   **Add file → Upload files**
   (или ссылку «uploading an existing file»).
2. Откройте `C:\AI_Projects\school470_bot_github` в Проводнике.
3. Выделите **всё содержимое папки** и перетащите в окно GitHub:
   - `bot.py`
   - `schedule.json`
   - `requirements.txt`
   - `start.sh`, `Procfile`, `runtime.txt`
   - `users.json`, `reminders.json`, `subscribers.json`,
     `stats.json`, `teacher_users.json`, `changes.json`
   - папку `docs`
4. **Не перетаскивайте** `.env` — в этой папке его и нет.
5. Внизу нажмите **Commit changes**.

### 1.3. Проверьте скрытые файлы

GitHub иногда не показывает файлы, начинающиеся с точки. Проверьте,
что в репозитории есть:

- `.env.example`
- `.gitignore`

Если их нет — создайте вручную:

1. **Add file → Create new file**.
2. Имя файла: `.env.example` → вставьте содержимое из локального
   `C:\AI_Projects\school470_bot_github\.env.example` → **Commit**.
3. Повторите для `.gitignore` (содержимое — из одноимённого файла).

Эти файлы не обязательны для работы бота, но `.gitignore` защитит
от случайной загрузки `.env` в будущем.

### 1.4. Проверка структуры

В корне репозитория должны лежать именно `bot.py`, `schedule.json` и
`requirements.txt` — не внутри вложенной папки. Если при перетаскивании
образовалась папка `school470_bot_github`, откройте её на GitHub и
перетащите файлы в корень заново.

**Репозиторий готов.**

---

## Часть 2. Доступ BotHost к приватному репозиторию

BotHost умеет клонировать приватные репозитории по токену или SSH-ключу.
Самый простой путь — токен GitHub.

### Вариант А. Personal Access Token (проще)

1. GitHub → аватар → **Settings**.
2. Внизу слева **Developer settings**.
3. **Personal access tokens → Fine-grained tokens → Generate new token**.
4. Название: `bothost-school470`.
5. **Repository access**: Only select repositories → `school470-bot`.
6. **Permissions → Repository permissions → Contents**: **Read-only**.
7. **Generate token**, скопируйте его (показывается один раз).

В BotHost:

1. Откройте раздел **Git репозитории** (по документации:
   https://bothost.ru/docs/git-repository-access).
2. Добавьте репозиторий: URL `https://github.com/ВАШ_ЛОГИН/school470-bot.git`,
   в качестве пароля/токена вставьте сгенерированный токен.
3. Сохраните.

### Вариант Б. Deploy key (SSH)

1. В BotHost в разделе Git-репозиториев создайте SSH-ключ и скопируйте
   публичную часть.
2. GitHub → репозиторий → **Settings → Deploy keys → Add deploy key**.
3. Вставьте ключ, галочку «Allow write access» **не** ставьте.
4. В BotHost используйте SSH-URL вида
   `git@github.com:ВАШ_ЛОГИН/school470-bot.git`.

### Если не получается с приватным

Можно сделать репозиторий публичным, но тогда **сначала удалите** из него:
`users.json`, `reminders.json`, `subscribers.json`, `stats.json`,
`teacher_users.json`, `changes.json`. Бот запустится с чистого листа,
расписание будет работать. Это менее удобно — лучше приватный.

---

## Часть 3. Создание бота на BotHost

1. Войдите на https://bothost.ru.
2. Откройте https://bothost.ru/create-bot.php.
3. Заполните:
   - **Название**: `Расписание 470`.
   - **Платформа**: Telegram.
   - **Библиотека/язык**: Python (определится по `requirements.txt`).
   - **Bot Token**: вставьте токен из @BotFather.
   - **Git URL**: `https://github.com/ВАШ_ЛОГИН/school470-bot.git`.
   - **Ветка**: `main`.
   - Если репозиторий приватный — выберите сохранённые Git-данные
     из части 2.
4. Нажмите **Создать бота**.
5. Дождитесь сборки (обычно 2–5 минут). В логах будет:
   клонирование репозитория → установка зависимостей → сборка Docker →
   запуск.

Если панель отдельно спрашивает точку входа/команду запуска:

- **Главный файл**: `bot.py`
- **Команда**: `python bot.py`

Порт и домен не нужны: бот работает через long polling.

---

## Часть 4. Переменные окружения

Откройте настройки созданного бота → раздел **Переменные окружения**
(Environment variables) и добавьте:

| Переменная | Значение |
|---|---|
| `BOT_TOKEN` | токен из @BotFather (может уже быть) |
| `ADMIN_ID` | ваш Telegram ID (число) |
| `TEACHER_CODE` | код учителя, например `470` |
| `ANTHROPIC_BASE_URL` | `https://api.deepseek.com/anthropic` |
| `ANTHROPIC_AUTH_TOKEN` | ключ DeepSeek |
| `AI_MODEL` | `deepseek-flash` |
| `TIMEZONE` | `Europe/Moscow` |
| `STATS_TIME` | `21:00` |

Значения `BOT_TOKEN`, `ADMIN_ID`, `ANTHROPIC_AUTH_TOKEN`, `TEACHER_CODE`
возьмите из локального файла `C:\AI_Projects\school470_bot\.env`.

**`DATA_DIR`** — BotHost сам устанавливает его в `/app/data`.
Именно там бот хранит изменяемые данные. Если в панели этой переменной
нет, добавьте вручную: `DATA_DIR=/app/data`.

После добавления переменных перезапустите бота (Restart/Перезапуск).

---

## Часть 5. Проверка

В логах должно появиться:

```
✅ Бот запущен. Откройте его в Telegram и отправьте /start.
🤖 Распознавание фото замен: включено (deepseek-flash).
```

Проверьте в Telegram:

- [ ] `/start` — появились кнопки классов.
- [ ] Класс → «Сегодня» — расписание с учителями и кабинетами.
- [ ] Класс → «Завтра» — расписание на завтра.
- [ ] `/stats` — админ видит статистику.
- [ ] `/admin` — открывается админ-панель.
- [ ] `/replacements` → фото замены → предпросмотр → «✅ Применить».
- [ ] `/teacher` → код из `TEACHER_CODE` — режим учителя.

---

## Часть 6. Данные, обновления и расписание

### Где хранятся данные

BotHost даёт постоянную папку `/app/data` (переменная `DATA_DIR`).
Бот складывает туда:

```
/app/data/schedule.json
/app/data/users.json
/app/data/reminders.json
/app/data/subscribers.json
/app/data/stats.json
/app/data/teacher_users.json
/app/data/changes.json
/app/data/schedule.backup.json
```

Эта папка **переживает перезапуски и обновления кода**. При первом
запуске бот копирует туда заготовки из репозитория, дальше работает
с постоянной копией.

### Как обновить код

1. Измените файл на GitHub (можно прямо в веб-редакторе) → **Commit**.
2. Если в BotHost включено автообновление — бот пересоберётся сам.
   Если нет — нажмите **Обновить/Redeploy** в панели.
3. Данные в `/app/data` не затрагиваются.

### Как обновить расписание

Два способа:

1. **Через бота** (рекомендуется): админ-команды `/schedule` или
   `/replacements` + фото. Изменения сохраняются в `/app/data` и
   переживают перезапуск.
2. **Через GitHub**: замените `schedule.json` в репозитории и сделайте
   commit. После перезапуска бот увидит новый файл (по хешу) и
   скопирует его в `/app/data`. Правки, сделанные ботом, не затрутся,
   пока файл в GitHub не изменится.

### Резервная копия

В панели BotHost откройте терминал и выполните:

```bash
ls -la /app/data
```

Скачайте нужные JSON через файловый менеджер/терминал. Минимум:
`schedule.json`, `users.json`, `reminders.json`, `subscribers.json`,
`stats.json`, `teacher_users.json`.

---

## Часть 7. Если что-то не так

| Симптом | Решение |
|---|---|
| `Conflict: terminated by other getUpdates request` | Работает вторая копия бота. Остановите локального или другого бота с тем же токеном. |
| Сборка падает на зависимостях | Убедитесь, что в репозитории есть `requirements.txt` в корне; в BotHost выберите Python 3.11/3.12. |
| `Ошибка: не найден BOT_TOKEN` | Добавьте `BOT_TOKEN` в переменные окружения BotHost. |
| Время напоминаний сдвинуто на 3 часа | Добавьте `TIMEZONE=Europe/Moscow` и перезапустите бота. |
| Бот пишет, что нет расписания | Проверьте, что `schedule.json` есть в репозитории и в `/app/data`. |
| После обновления пропали пользователи | Проверьте, что `DATA_DIR=/app/data` (BotHost ставит сам) и не удаляли эту папку. |
| Приватный репозиторий не клонируется | Проверьте токен: доступ к репозиторию + Contents: Read-only; или deploy key. |
| Фото замен не распознаётся | Проверьте `ANTHROPIC_AUTH_TOKEN` и баланс DeepSeek. Остальное работает и без него. |

Полезные страницы документации BotHost:

- Быстрый старт: https://bothost.ru/docs/getting-started
- Приватный репозиторий: https://bothost.ru/docs/git-repository-access
- Ветка репозитория: https://bothost.ru/docs/repository-branch-deploy
- Хранение базы/данных: https://bothost.ru/docs/database-storage
- Почему пропадают данные: https://bothost.ru/docs/sqlite-data-lost
- Переменные окружения: https://bothost.ru/docs/environment-variables
- Ошибки деплоя: https://bothost.ru/docs/common-errors

---

## Часть 8. Безопасность

- В репозитории **нет** `.env` — так и должно быть.
- Токены храните только в переменных окружения BotHost.
- Репозиторий делайте **приватным**: в JSON есть Telegram ID и имена.
- Если токен случайно попал в Git — перевыпустите его у @BotFather
  (`/revoke`) и обновите `BOT_TOKEN` в BotHost.
- Не публикуйте архив с локальным `.env`.
