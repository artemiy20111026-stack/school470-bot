# -*- coding: utf-8 -*-
"""
=====================================================================
 TELEGRAM-БОТ «РАСПИСАНИЕ ЛИЦЕЯ № 470» (5–11 КЛАССЫ)
=====================================================================

ОСОБЕННОСТЬ ЭТОЙ ВЕРСИИ:
кнопки — это постоянная клавиатура ВНИЗУ ЭКРАНА (ReplyKeyboardMarkup),
она заменяет обычную клавиатуру ввода на телефоне.
Это не инлайн-кнопки, прикреплённые к сообщению.

Как работает бот:

1. Пользователь отправляет /start.
2. Внизу экрана появляются кнопки с классами: 5А, 5Б, ... 11Б
   (список классов берётся из файла schedule.json).
3. Пользователь нажимает кнопку класса — бот отправляет клавиатуру
   с днями недели, кнопками «Сегодня», «Завтра» и «К классам».
4. Пользователь нажимает день — бот присылает список уроков.
5. Кнопка «К классам» возвращает меню классов.
6. Администратор может отправить /reload, чтобы бот перечитал schedule.json.

ВАЖНЫЙ ПРИНЦИП:
обычная (reply-)кнопка не отправляет боту «callback» — при нажатии она
отправляет в чат обычный текст кнопки, например «5А» или «Понедельник».
Бот ловит этот текст в обработчике on_text и решает, что делать.

НАПОМИНАНИЯ:
- «Сегодня»: если сегодня ещё есть уроки (сейчас учебное время), бот
  включает напоминания до конца учебного дня и дополнительно ставит их
  на следующий учебный день.
- «Завтра»: бот присылает расписание на завтра и сразу включает
  напоминания на завтрашние уроки. Вечером ничего не приходит —
  напоминания начнут приходить завтра.
В момент окончания каждого урока бот присылает номер, время, кабинет
и учителя следующего урока. Для этого установлено расширение job-queue.

АДМИН И ЗАМЕНЫ:
администратор (ADMIN_ID) присылает боту фотографию ежедневных замен.
Бот отправляет фото в нейросеть DeepSeek (модель deepseek-flash умеет
читать изображения), получает список изменений, показывает предпросмотр
и применяет их только после нажатия «✅ Применить». Замены сохраняются
в changes.json и учитываются в расписании на «Сегодня»/«Завтра»
и в напоминаниях о следующем уроке.
"""

# ============================================================
# 1. ИМПОРТЫ — подключаем готовые модули и классы
# ============================================================

import asyncio                  # запускаем запрос к нейросети в отдельном потоке
import base64                   # кодируем фото в base64 для отправки в API
import json                     # читаем и разбираем JSON-файлы
import os                       # читаем переменные окружения (BOT_TOKEN, ADMIN_ID)
import re                       # ищем дату в подписи к фото
import shutil                   # резервная копия schedule.json перед изменением
from datetime import datetime, time, timedelta, timezone  # работа с датой и временем
from html import escape         # экранирует символы <, >, & чтобы HTML-сообщение не «сломалось»
from pathlib import Path        # удобная работа с путями к файлам

import anthropic                # SDK для DeepSeek через Anthropic-совместимый API
from dotenv import load_dotenv  # загружает переменные из файла .env
from telegram import (          # элементы интерфейса бота
    InlineKeyboardButton,       # кнопка подтверждения под сообщением (для админа)
    InlineKeyboardMarkup,       # набор инлайн-кнопок
    KeyboardButton,             # одна кнопка нижней (reply-)клавиатуры
    ReplyKeyboardMarkup,        # клавиатура внизу экрана вместо клавиатуры ввода
    Update,                     # объект «входящее обновление»: сообщение пользователя
)
from telegram.error import TelegramError  # базовое исключение Telegram (для безопасной отправки)
from telegram.ext import (      # инструменты для работы с ботом
    Application,                # «движок» бота: подключается к Telegram и раздаёт события
    CallbackQueryHandler,       # обработчик нажатий на инлайн-кнопки
    CommandHandler,             # обработчик команд вида /start
    ContextTypes,               # подсказки типов для редактора кода
    MessageHandler,             # обработчик обычных текстовых сообщений и фото
    filters,                    # фильтры: «только текст», «только фото» и т. п.
)

# ============================================================
# 2. НАСТРОЙКИ — где лежат файлы, какие бывают дни и надписи кнопок
# ============================================================

# Читаем файл .env (в нём хранятся токен бота и ID администратора).
# Если файла .env нет, функция просто ничего не сделает — бот сообщит об ошибке позже.
load_dotenv()

# Папка, в которой находится этот файл bot.py.
BASE_DIR = Path(__file__).resolve().parent

# Папка для изменяемых данных (пользователи, напоминания, статистика, замены).
# На BotHost платформа задаёт DATA_DIR=/app/data — эта папка сохраняется
# между перезапусками и обновлениями кода. Локально DATA_DIR не задан,
# поэтому данные лежат рядом с bot.py, как раньше.
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR)))
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Если .env лежит в постоянной папке данных (/app/data/.env на BotHost),
# читаем его. Так не нужно вручную вписывать переменные в панели:
# достаточно один раз загрузить файл в /app/data. Переменные, заданные
# в панели BotHost, имеют приоритет (override=False).
for _env_path in (DATA_DIR / ".env", Path("/app/data/.env")):
    if _env_path.exists():
        load_dotenv(_env_path, override=False)

# Часовой пояс сервера. На хостинге обычно UTC — без этой строки все
# напоминания и отчёт в 21:00 сдвинулись бы на 3 часа. По умолчанию Москва.
# Можно переопределить в .env: TIMEZONE=Europe/Moscow
os.environ.setdefault("TZ", os.getenv("TIMEZONE", "Europe/Moscow"))
try:
    import time as _time
    _time.tzset()          # перечитываем TZ (есть только на Linux/macOS)
except (AttributeError, OSError):
    pass

def _data_file(name):
    """Путь к изменяемому JSON в DATA_DIR.

    При первом запуске на сервере файла ещё нет — копируем заготовку
    из папки проекта (репозитория), чтобы не потерять текущих пользователей.
    При следующих перезапусках /app/data уже существует и не перезаписывается.
    """
    target = DATA_DIR / name
    seed = BASE_DIR / name
    if (not target.exists()) and seed.exists() and target.resolve() != seed.resolve():
        try:
            shutil.copyfile(seed, target)
        except OSError:
            pass
    return target

# Расписание: репозиторий — источник обновлений, /app/data — рабочая копия.
# Если в GitHub положить новый schedule.json, при следующем запуске бот
# увидит новый хеш и перенесёт его в /app/data. Правки, сделанные самим
# ботом (фото расписания), при этом не затираются.
SCHEDULE_REPO_FILE = BASE_DIR / "schedule.json"
SCHEDULE_FILE = DATA_DIR / "schedule.json"
SCHEDULE_HASH_FILE = DATA_DIR / "schedule.repo.sha1"

def _sync_schedule_from_repo():
    import hashlib
    if not SCHEDULE_REPO_FILE.exists():
        return
    repo_hash = hashlib.sha1(SCHEDULE_REPO_FILE.read_bytes()).hexdigest()
    try:
        prev_hash = SCHEDULE_HASH_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        prev_hash = ""
    if repo_hash != prev_hash or not SCHEDULE_FILE.exists():
        try:
            shutil.copyfile(SCHEDULE_REPO_FILE, SCHEDULE_FILE)
            SCHEDULE_HASH_FILE.write_text(repo_hash, encoding="utf-8")
        except OSError:
            pass

_sync_schedule_from_repo()

# Файл с ежедневными заменами (создаётся автоматически после первого фото).
CHANGES_FILE = _data_file("changes.json")

# Кто на какой класс подписан (для рассылки замен).
SUBSCRIBERS_FILE = _data_file("subscribers.json")

# «Свой класс» каждого пользователя и дата последнего захода в него.
USERS_FILE = _data_file("users.json")

# Статистика заходов в бот.
STATS_FILE = _data_file("stats.json")

# Кто должен получать напоминания. Этот файл переживает выключение компьютера:
# при запуске бот заново ставит напоминания всем, кто в нём записан.
REMINDERS_FILE = _data_file("reminders.json")

# Кто из учителей подписан на своё расписание (chat_id → учитель).
TEACHER_USERS_FILE = _data_file("teacher_users.json")

# Расход ИИ-запросов за день (chat_id → {date, count}). Нужен для лимита,
# чтобы бот не превратился в бесплатный ChatGPT и не сжёг баланс DeepSeek.
AI_USAGE_FILE = _data_file("ai_usage.json")

# Время ежедневного отчёта (можно изменить в .env: STATS_TIME=21:00).
STATS_TIME = os.getenv("STATS_TIME", "21:00")

# Код доступа к режиму учителя (можно изменить в .env: TEACHER_CODE=470).
TEACHER_CODE = os.getenv("TEACHER_CODE", "470")


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    """Читает целое число из .env и не падает, если там опечатка."""
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except (TypeError, ValueError):
        return default


# Экономия токенов DeepSeek:
# - в историю уходит максимум 4 сообщения (2 пары «вопрос-ответ»);
# - на одного пользователя — не больше 10 ИИ-запросов в сутки.
# Оба значения можно изменить в .env, не трогая код.
AI_HISTORY_LIMIT = _env_int("AI_HISTORY_LIMIT", 4, 2)
# История хранится парами «вопрос-ответ», поэтому делаем её чётной.
AI_HISTORY_LIMIT = max(2, AI_HISTORY_LIMIT - (AI_HISTORY_LIMIT % 2))
AI_DAILY_LIMIT = _env_int("AI_DAILY_LIMIT", 10, 1)

# Учебные дни недели. Индекс в списке совпадает с номером дня у datetime:
# datetime.weekday() → 0 = понедельник, 1 = вторник, ... 5 = суббота, 6 = воскресенье.
DAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота"]

# Тексты кнопок держим в константах, чтобы не опечататься:
# одна и та же строка используется и при создании кнопки, и при её распознавании.
BUTTON_TODAY = "📅 Сегодня"
BUTTON_TOMORROW = "📅 Завтра"
BUTTON_BACK = "⬅️ К классам"
BUTTON_ADMIN = "🛠 Админ"
BUTTON_TEACHER = "👩‍🏫 Я учитель"

# Кнопки админских режимов на нижней клавиатуре.
BUTTON_MODE_SCHEDULE = "📚 Расписание"
BUTTON_MODE_ROOMS = "🚪 Кабинеты"
BUTTON_MODE_TEACHERS = "👩‍🏫 Учителя"
BUTTON_MODE_REPLACEMENTS = "🔁 Замены"
BUTTON_CHANGES_LIST = "📋 Список замен"

# После этих предметов бот спрашивает «как прошёл урок» и предлагает помощь.
DIFFICULT_SUBJECTS = {
    "математика",
    "алгебра",
    "геометрия",
    "алгебра и начала анализа",
    "физика",
    "химия",
    "информатика",
    "русский язык",
    "английский язык",
}

# Модель DeepSeek с поддержкой изображений. Можно переопределить в .env.
AI_MODEL = os.getenv("AI_MODEL", "deepseek-flash")

# Латинские буквы, похожие на русские: «5A» превращаем в «5А»,
# чтобы нейросеть и расписание понимали друг друга.
LATIN_TO_CYRILLIC = str.maketrans("ABCEHKMOPTXY", "АВСЕНКМОРТХУ")

# Инструкция для нейросети: что извлечь из фото и в каком формате вернуть.
AI_SYSTEM_PROMPT = """Ты — помощник по расписанию лицея № 470. На фото — ежедневные замены уроков.

Верни ТОЛЬКО валидный JSON без markdown-разметки и пояснений:
{
  "date": "YYYY-MM-DD или null",
  "changes": [
    {
      "class": "5А",
      "lesson": 3,
      "action": "replace или cancel",
      "subject": "новый предмет или null",
      "room": "кабинет или null",
      "teacher": "новый учитель или null",
      "old_teacher": "учитель, которого заменяют, или null",
      "note": "короткий комментарий или null"
    }
  ]
}

Правила:
- дату с фото переведи в формат YYYY-MM-DD; если даты нет — null;
- классы пиши как 5А, 10Б (русская буква);
- lesson — номер урока числом;
- если урок отменён — action "cancel";
- если заменили предмет/кабинет/учителя — action "replace";
- если написано «Петрова вместо Ивановой» — teacher=Петрова, old_teacher=Иванова;
- заполняй только те поля, которые указаны на фото, остальное — null;
- текст может быть рукописным: читай буквы внимательно, не угадывай класс и номер урока;
- ничего не выдумывай."""

# Режимы админа: что именно распознаём с фото.
ADMIN_MODE_TITLES = {
    "schedule": "📚 Обновление расписания",
    "rooms": "🚪 Изменение кабинетов",
    "teachers": "👩‍🏫 Назначение учителей",
    "replacements": "🔁 Ежедневные замены",
}

ADMIN_MODE_HINTS = {
    "schedule": "Пришлите фото расписания. Лучше один класс или один день на фото — точнее и дешевле.",
    "rooms": "Пришлите фото списка кабинетов.",
    "teachers": "Пришлите фото распределения учителей.",
    "replacements": "Пришлите фото ежедневных замен.",
}

ADMIN_PROMPTS = {
    # Замены: та же инструкция, что использовалась раньше.
    "replacements": AI_SYSTEM_PROMPT,

    # Полное расписание: возвращаем только то, что видно на фото.
    "schedule": """Ты — помощник лицея №470. Извлеки из фото расписание уроков.
Верни ТОЛЬКО минифицированный JSON без markdown и пояснений:
{"schedule":[{"class":"5А","day":"Понедельник","lessons":[{"lesson":1,"time":"08:30–09:10","subject":"Русский язык","room":"201","teacher":"Иванова А. П."}]}]}
Правила:
- day по-русски: Понедельник, Вторник, Среда, Четверг, Пятница, Суббота;
- lesson — число; time в формате ЧЧ:ММ–ЧЧ:ММ;
- заполняй только видимое на фото; не выдумывай данные;
- текст может быть рукописным: разбирай буквы внимательно;
- если номер урока не виден, определи его по порядку строк 1–7;
- исправляй очевидные опечатки в названиях предметов по списку;
- не добавляй пробелы и переносы строк в JSON.""",

    # Кабинеты: класс + предмет → новый кабинет.
    "rooms": """Ты — помощник лицея №470. Извлеки из фото кабинеты по классам и предметам.
Верни ТОЛЬКО минифицированный JSON без markdown:
{"rooms":[{"class":"5А","subject":"Физика","room":"204"}]}
Если на фото указан конкретный день или номер урока — добавь поля "day" и "lesson".
Текст может быть рукописным: читай внимательно, используй список классов и предметов.
Заполняй только видимое; ничего не выдумывай.""",

    # Учителя: класс + предмет → учитель.
    "teachers": """Ты — помощник лицея №470. Извлеки из фото, какой учитель ведёт предмет в классе.
Верни ТОЛЬКО минифицированный JSON без markdown:
{"teachers":[{"class":"5А","subject":"Физика","teacher":"Волков П. А."}]}
Если на фото указан конкретный день или номер урока — добавь поля "day" и "lesson".
Если предмет не указан — subject: null, не выдумывай его.
Текст может быть рукописным: читай внимательно, используй список классов и предметов.
Заполняй только видимое; ничего не выдумывай.""",
}

# Лимиты вывода: защищают от больших счетов за токены.
ADMIN_MAX_TOKENS = {
    "schedule": 8192,
    "rooms": 2048,
    "teachers": 4096,
    "replacements": 2048,
}

# Системная инструкция для AI-помощника.
# Она всегда одинаковая — это включает кэширование промпта в DeepSeek
# (повторяющееся начало тарифицируется со скидкой до 90%).
AI_TUTOR_SYSTEM = (
    "Ты — дружелюбный школьный помощник. Отвечай по-русски максимально "
    "кратко: 1–3 предложения, без вступлений и воды. Если просят разобрать "
    "тему — объясни в 3 коротких шага с примером. Не делай домашнее задание "
    "за ученика, а помогай понять. Без markdown и списков."
)


# ============================================================
# 3. РАБОТА С ФАЙЛОМ РАСПИСАНИЯ
# ============================================================

def load_schedule() -> dict:
    """
    Читает schedule.json и возвращает словарь с расписанием.

    Структура файла:
        {
            "5А": {
                "Понедельник": [
                    {"lesson": 1, "time": "...", "subject": "...", "room": "...", "teacher": "..."},
                    ...
                ],
                "Вторник": [...],
                ...
            },
            "5Б": {...},
            ...
        }
    """
    # Открываем файл в режиме чтения ("r"), явно указываем кодировку UTF-8,
    # чтобы русские буквы читались правильно на любой системе.
    with open(SCHEDULE_FILE, "r", encoding="utf-8") as file:
        # json.load превращает текст файла в обычный Python-словарь.
        return json.load(file)


def load_changes() -> dict:
    """
    Читает changes.json с ежедневными заменами.
    Если файла ещё нет или он повреждён — возвращает пустой словарь.
    """
    if not CHANGES_FILE.exists():
        return {}

    try:
        # Файл хранит замены в кодировке UTF-8.
        with open(CHANGES_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        # Ошибку чтения не роняем: бот просто работает без замен.
        return {}


def save_changes(data: dict) -> None:
    """Сохраняет замены в changes.json (с отступами, чтобы читать руками)."""
    with open(CHANGES_FILE, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


def save_schedule(data: dict) -> None:
    """
    Сохраняет schedule.json.
    Перед первой перезаписью делает резервную копию schedule.backup.json.
    """
    backup = DATA_DIR / "schedule.backup.json"
    if SCHEDULE_FILE.exists() and not backup.exists():
        shutil.copy2(SCHEDULE_FILE, backup)

    with open(SCHEDULE_FILE, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


def load_subscribers() -> dict:
    """Читает subscribers.json: кто на какой класс подписан."""
    if not SUBSCRIBERS_FILE.exists():
        return {}
    try:
        with open(SUBSCRIBERS_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_subscribers(data: dict) -> None:
    """Сохраняет подписки в subscribers.json."""
    with open(SUBSCRIBERS_FILE, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


def load_users() -> dict:
    """Читает users.json: свой класс и дата последнего захода."""
    if not USERS_FILE.exists():
        return {}
    try:
        with open(USERS_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_users(data: dict) -> None:
    """Сохраняет users.json."""
    with open(USERS_FILE, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


def load_stats() -> dict:
    """Читает stats.json с заходами и пользователями."""
    if not STATS_FILE.exists():
        return {}
    try:
        with open(STATS_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_stats(data: dict) -> None:
    """Сохраняет stats.json."""
    with open(STATS_FILE, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


def load_reminders() -> dict:
    """Читает reminders.json: кто и по какому классу получает напоминания."""
    if not REMINDERS_FILE.exists():
        return {}
    try:
        with open(REMINDERS_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_reminders(data: dict) -> None:
    """Сохраняет список получателей напоминаний."""
    with open(REMINDERS_FILE, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


def load_teacher_users() -> dict:
    """Читает teacher_users.json: кто из учителей подписан на расписание."""
    if not TEACHER_USERS_FILE.exists():
        return {}
    try:
        with open(TEACHER_USERS_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_teacher_users(data: dict) -> None:
    """Сохраняет подписки учителей."""
    with open(TEACHER_USERS_FILE, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


def load_ai_usage() -> dict:
    """Читает счётчик ИИ-запросов. Вчерашние записи не нужны — отбрасываем."""
    if not AI_USAGE_FILE.exists():
        return {}
    try:
        with open(AI_USAGE_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    today = datetime.now().date().isoformat()
    return {
        str(key): value
        for key, value in data.items()
        if isinstance(value, dict) and value.get("date") == today
    }


def save_ai_usage(data: dict) -> None:
    """Сохраняет счётчик атомарно, чтобы не потерять его при сбое."""
    temp = AI_USAGE_FILE.with_suffix(".tmp")
    try:
        with open(temp, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
        os.replace(temp, AI_USAGE_FILE)
    except OSError as error:
        print("Не удалось сохранить ai_usage.json:", error)


def class_sort_key(name: str):
    """
    Ключ сортировки классов: чтобы 5А шёл раньше 10А.
    Обычная сортировка строк поставила бы "10А" перед "5А",
    поэтому сначала сравниваем число класса.
    """
    # Собираем все цифры из названия: "10А" → "10", "5Б" → "5".
    grade = "".join(ch for ch in name if ch.isdigit())
    # Возвращаем пару (число, название). Если цифр нет — считаем класс нулевым.
    return (int(grade) if grade else 0, name)


# ============================================================
# 4. КЛАВИАТУРЫ (КНОПКИ ВНИЗУ ЭКРАНА)
# ============================================================

def chunk(items: list, size: int) -> list:
    """
    Делит список на группы по `size` элементов.
    Нужно, чтобы кнопки классов шли не по одной в ряд, а, например, по три.
    """
    # Проходим по индексам 0, size, 2*size... и берём срез из `size` элементов.
    return [items[i:i + size] for i in range(0, len(items), size)]


def build_class_keyboard(schedule: dict, admin: bool = False) -> ReplyKeyboardMarkup:
    """Нижняя клавиатура с классами. Админу добавляется кнопка «🛠 Админ»."""
    # Берём все названия классов из расписания и сортируем по возрастанию.
    classes = sorted(schedule.keys(), key=class_sort_key)

    # Для каждого класса создаём кнопку нижней клавиатуры.
    # По 5 кнопок в ряд: у Telegram лимит 8 строк, а классов 23.
    buttons = [KeyboardButton(cls) for cls in classes]
    rows = chunk(buttons, 5)

    # Вход в режим учителя — под классами.
    rows.append([KeyboardButton(BUTTON_TEACHER)])

    if admin:
        # Админские режимы прямо на клавиатуре.
        rows.append([
            KeyboardButton(BUTTON_MODE_SCHEDULE),
            KeyboardButton(BUTTON_MODE_ROOMS),
            KeyboardButton(BUTTON_MODE_TEACHERS),
            KeyboardButton(BUTTON_MODE_REPLACEMENTS),
        ])
        rows.append([KeyboardButton(BUTTON_ADMIN)])

    return ReplyKeyboardMarkup(
        rows,
        resize_keyboard=True,        # подогнать размер кнопок под экран телефона
        is_persistent=True,          # не скрывать клавиатуру после нажатия кнопки
        input_field_placeholder="Выберите класс",
    )


def build_day_keyboard(admin: bool = False) -> ReplyKeyboardMarkup:
    """Клавиатура с днями недели, кнопками «Сегодня»/«Завтра» и «К классам»."""
    # Сначала создаём кнопки для всех дней недели.
    day_buttons = [KeyboardButton(day) for day in DAYS]

    # Собираем строки клавиатуры:
    rows = [
        # Первая строка — быстрые кнопки.
        [KeyboardButton(BUTTON_TODAY), KeyboardButton(BUTTON_TOMORROW)],
        # Дальше дни недели по две кнопки в ряд.
        *chunk(day_buttons, 2),
        # Режим учителя и возврат к меню классов.
        [KeyboardButton(BUTTON_TEACHER)],
        [KeyboardButton(BUTTON_BACK)],
    ]

    # Кнопку админки видит только администратор.
    if admin:
        rows.append([KeyboardButton(BUTTON_ADMIN)])

    # Возвращаем готовую нижнюю клавиатуру.
    return ReplyKeyboardMarkup(
        rows,
        resize_keyboard=True,
        is_persistent=True,
    )


def build_admin_keyboard() -> ReplyKeyboardMarkup:
    """Компактная клавиатура админ-панели с режимами."""
    rows = [
        [
            KeyboardButton(BUTTON_MODE_SCHEDULE),
            KeyboardButton(BUTTON_MODE_ROOMS),
        ],
        [
            KeyboardButton(BUTTON_MODE_TEACHERS),
            KeyboardButton(BUTTON_MODE_REPLACEMENTS),
        ],
        [KeyboardButton(BUTTON_CHANGES_LIST)],
        [KeyboardButton(BUTTON_BACK)],
    ]
    return ReplyKeyboardMarkup(
        rows,
        resize_keyboard=True,
        is_persistent=True,
    )


# ============================================================
# 5. ФОРМИРОВАНИЕ ТЕКСТА РАСПИСАНИЯ
# ============================================================

def format_room(room) -> str:
    """
    Приводит кабинет к красивому виду:
    "201" → "каб. 201", а "Спортзал" → "Спортзал".
    """
    room = str(room)
    return f"каб. {room}" if room.isdigit() else room


def build_schedule_text(schedule: dict, cls: str, day: str,
                        changes: dict | None = None,
                        date_iso: str | None = None) -> str:
    """
    Собирает текст сообщения: расписание класса на выбранный день.

    Если переданы changes и date_iso — накладывает ежедневные замены:
    изменённые уроки помечаются 🔁, отменённые — ❌.
    """
    # Если известна дата и есть замены — берём объединённое расписание.
    if changes is not None and date_iso is not None:
        lessons = merged_lessons(schedule, changes, cls, day, date_iso)
    else:
        # Иначе — обычное недельное расписание из schedule.json.
        lessons = schedule.get(cls, {}).get(day, [])

    # Заголовок сообщения. escape() защищает текст от поломки HTML-разметки.
    # <b>...</b> делает текст жирным.
    header = f"📚 <b>{escape(cls)} класс</b> · {escape(day)}"

    # Если уроков нет — честно сообщаем об этом и выходим из функции.
    if not lessons:
        return header + "\n\nНа этот день расписание пока не заполнено."

    # Здесь будем складывать блоки текста — по одному на каждый урок.
    blocks = []

    # Перебираем уроки по очереди.
    for lesson in lessons:
        # Отменённый урок показываем зачёркнутым.
        if lesson.get("canceled"):
            block = (
                f"<b>{lesson['lesson']}.</b> {escape(lesson['time'])}\n"
                f"<s>{escape(lesson['subject'])}</s> · ❌ урок отменён"
            )
        else:
            # Пометка «🔁 замена» появляется, если урок изменили.
            marker = " · 🔁 замена" if lesson.get("changed") else ""
            block = (
                f"<b>{lesson['lesson']}.</b> {escape(lesson['time'])}\n"
                f"{escape(lesson['subject'])} · "
                f"{escape(format_room(lesson['room']))}{marker}\n"
                f"👤 {escape(lesson['teacher'])}"
            )

        # Комментарий к замене (если нейросеть его увидела).
        if lesson.get("change_note"):
            block += f"\n📝 {escape(lesson['change_note'])}"

        blocks.append(block)

    # Склеиваем заголовок и блоки через пустую строку (так читать удобнее).
    return header + "\n\n" + "\n\n".join(blocks)


def current_day_name(offset: int = 0):
    """
    Название дня недели со сдвигом:
    offset=0 → сегодня, offset=1 → завтра.
    Возвращает None, если это воскресенье (в нашей школе уроков нет).
    """
    # weekday() даёт 0..6. Прибавляем сдвиг и берём остаток от деления на 7,
    # чтобы, например, «завтра» после субботы (5 + 1 = 6) стало воскресеньем.
    index = (datetime.now().weekday() + offset) % 7

    # В списке DAYS всего 6 дней (0..5). Индекс 6 — это воскресенье → None.
    return DAYS[index] if index < len(DAYS) else None


# ============================================================
# 6. ЕЖЕДНЕВНЫЕ ЗАМЕНЫ (АДМИН + НЕЙРОСЕТЬ)
# ============================================================

def create_ai_client():
    """
    Создаёт клиент для DeepSeek через Anthropic-совместимый API.
    Если токена нет — возвращает None, и бот работает без распознавания фото.
    """
    auth_token = os.getenv("ANTHROPIC_AUTH_TOKEN")
    api_key = os.getenv("ANTHROPIC_API_KEY")

    if not auth_token and not api_key:
        return None

    # Передаём только тот способ авторизации, который найден.
    kwargs = {"base_url": os.getenv("ANTHROPIC_BASE_URL") or None}
    if auth_token:
        kwargs["auth_token"] = auth_token
    else:
        kwargs["api_key"] = api_key

    return anthropic.Anthropic(**kwargs)


def normalize_class_name(raw) -> str:
    """Приводит класс к виду «5А»: убирает пробелы и исправляет латиницу."""
    if not isinstance(raw, str):
        return ""
    return raw.strip().replace(" ", "").translate(LATIN_TO_CYRILLIC).upper()


def parse_iso_date(value):
    """Разбирает дату вида «2026-12-02». Если не получилось — None."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def parse_caption_date(caption: str):
    """
    Пытается понять дату из подписи к фото:
    «завтра», «сегодня», «02.12.2026», «02.12», «2026-12-02».
    """
    text = (caption or "").strip().lower()
    if not text:
        return None

    today = datetime.now().date()

    # Слова-подсказки.
    if "завтра" in text:
        return today + timedelta(days=1)
    if "сегодня" in text:
        return today

    # Полная дата через дефис: 2026-12-02.
    match = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    if match:
        try:
            return datetime(
                int(match.group(1)), int(match.group(2)), int(match.group(3))
            ).date()
        except ValueError:
            return None

    # Дата через точку/слэш/дефис: 02.12 или 02.12.2026.
    match = re.search(r"\b(\d{1,2})[.\-/](\d{1,2})(?:[.\-/](\d{2,4}))?\b", text)
    if match:
        day = int(match.group(1))
        month = int(match.group(2))
        year_text = match.group(3)
        year = int(year_text) if year_text else today.year
        if year < 100:
            year += 2000
        try:
            return datetime(year, month, day).date()
        except ValueError:
            return None

    return None


def resolve_change_date(ai_date_value, caption: str):
    """
    Определяет, к какой дате относятся замены.
    Приоритет: подпись к фото → дата, распознанная на фото → сегодня.
    Возвращает (date, человекочитаемый источник).
    """
    caption_date = parse_caption_date(caption)
    if caption_date is not None:
        return caption_date, "по подписи к фото"

    ai_date = parse_iso_date(ai_date_value)
    if ai_date is not None:
        return ai_date, "по фото"

    return datetime.now().date(), "по умолчанию (сегодня)"


def day_name_for_date(date_value):
    """Название учебного дня по дате. Для воскресенья — None."""
    index = date_value.weekday()
    return DAYS[index] if index < len(DAYS) else None


def canonical_day(value):
    """Приводит день недели к написанию из DAYS. Если не распознан — None."""
    text = str(value or "").strip().lower()
    for day in DAYS:
        if day.lower() == text:
            return day
    return None


def merged_lessons(schedule: dict, changes: dict, cls: str,
                   day_name: str, date_iso: str) -> list:
    """
    Возвращает уроки класса на конкретную дату с наложенными заменами.
    Исходное расписание не меняется — работаем с копиями.
    """
    # Базовое недельное расписание.
    base_lessons = schedule.get(cls, {}).get(day_name, [])

    # Замены для этого класса на эту дату.
    class_changes = (changes.get(date_iso) or {}).get(cls, {})

    result = []
    for lesson in base_lessons:
        # dict(...) создаёт копию, чтобы не испортить schedule.json в памяти.
        item = dict(lesson)

        # Замена хранится по номеру урока (ключи JSON — строки).
        change = class_changes.get(str(lesson["lesson"]))
        if change:
            if change.get("action") == "cancel":
                item["canceled"] = True
            else:
                # Заменяем только те поля, которые указаны.
                for field in ("subject", "room", "teacher"):
                    value = change.get(field)
                    if value:
                        item[field] = value
                item["changed"] = True

            if change.get("note"):
                item["change_note"] = change["note"]

        result.append(item)

    return result


def clean_optional(value):
    """Превращает пустые значения в None, а остальные — в строку без пробелов."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def validate_ai_changes(parsed: dict, schedule: dict, day_name: str):
    """
    Проверяет ответ нейросети: классы, номера уроков, поля.
    Возвращает (список корректных замен, список предупреждений).
    """
    valid = []
    warnings = []

    raw_changes = parsed.get("changes") if isinstance(parsed, dict) else None
    if not isinstance(raw_changes, list):
        return valid, ["нейросеть не вернула список замен"]

    for raw in raw_changes:
        if not isinstance(raw, dict):
            continue

        # 1. Проверяем класс.
        cls = normalize_class_name(raw.get("class"))
        if cls not in schedule:
            warnings.append(f"неизвестный класс «{raw.get('class')}»")
            continue

        base_lessons = schedule.get(cls, {}).get(day_name, [])
        if not base_lessons:
            warnings.append(f"{cls}: нет уроков в этот день")
            continue

        # 2. Проверяем номер урока.
        try:
            lesson_number = int(raw.get("lesson"))
        except (TypeError, ValueError):
            warnings.append(f"{cls}: не указан номер урока")
            continue

        base_lesson = next(
            (lesson for lesson in base_lessons if lesson["lesson"] == lesson_number),
            None,
        )
        if base_lesson is None:
            warnings.append(f"{cls}: нет урока №{lesson_number}")
            continue

        # 3. Разбираем действие и поля.
        action = str(raw.get("action") or "replace").strip().lower()
        if action not in ("replace", "cancel"):
            action = "replace"

        subject = clean_optional(raw.get("subject"))
        room = clean_optional(raw.get("room"))
        teacher = clean_optional(raw.get("teacher"))
        old_teacher = clean_optional(raw.get("old_teacher"))
        note = clean_optional(raw.get("note"))

        if action == "replace" and not any((subject, room, teacher, note)):
            warnings.append(f"{cls}, урок №{lesson_number}: замена без данных")
            continue

        valid.append({
            "class": cls,
            "lesson": lesson_number,
            "action": action,
            "subject": subject,
            "room": room,
            "teacher": teacher,
            "old_teacher": old_teacher,
            "note": note,
            "base": base_lesson,  # нужно только для предпросмотра
        })

    return valid, warnings


def store_changes(date_iso: str, valid_changes: list) -> dict:
    """
    Сохраняет замены в changes.json и возвращает обновлённый словарь.
    Ключ — дата, затем класс, затем номер урока. Повторная замена
    на тот же урок перезаписывается.
    """
    data = load_changes()
    day_bucket = data.setdefault(date_iso, {})

    for change in valid_changes:
        class_bucket = day_bucket.setdefault(change["class"], {})
        class_bucket[str(change["lesson"])] = {
            "action": change["action"],
            "subject": change["subject"],
            "room": change["room"],
            "teacher": change["teacher"],
            "old_teacher": change.get("old_teacher"),
            "note": change["note"],
        }

    save_changes(data)
    return data


def prepare_schedule_update(parsed: dict, schedule: dict):
    """
    Проверяет ответ нейросети для режима «расписание».
    Возвращает (список классо-дней, предупреждения).
    """
    entries = []
    warnings = []

    raw_entries = parsed.get("schedule") if isinstance(parsed, dict) else None
    if not isinstance(raw_entries, list):
        return entries, ["нейросеть не вернула расписание"]

    for raw_entry in raw_entries:
        if not isinstance(raw_entry, dict):
            continue

        cls = normalize_class_name(raw_entry.get("class"))
        day = canonical_day(raw_entry.get("day"))
        if not cls:
            warnings.append("не указан класс")
            continue
        if day is None:
            warnings.append(f"{cls}: не распознан день недели")
            continue

        raw_lessons = raw_entry.get("lessons")
        if not isinstance(raw_lessons, list):
            warnings.append(f"{cls}, {day}: нет списка уроков")
            continue

        lessons = []
        for raw_lesson in raw_lessons:
            if not isinstance(raw_lesson, dict):
                continue
            try:
                number = int(raw_lesson.get("lesson"))
            except (TypeError, ValueError):
                continue

            subject = clean_optional(raw_lesson.get("subject"))
            if not subject:
                continue

            lessons.append({
                "lesson": number,
                "time": clean_optional(raw_lesson.get("time")) or "",
                "subject": subject,
                "room": clean_optional(raw_lesson.get("room")) or "—",
                "teacher": clean_optional(raw_lesson.get("teacher")) or "—",
            })

        if not lessons:
            warnings.append(f"{cls}, {day}: не удалось прочитать уроки")
            continue

        lessons.sort(key=lambda item: item["lesson"])
        entries.append({"class": cls, "day": day, "lessons": lessons})

    return entries, warnings


def apply_schedule_update(entries: list) -> dict:
    """Заменяет расписание указанных классо-дней и сохраняет schedule.json."""
    data = load_schedule()

    for entry in entries:
        # Если класса ещё нет — добавляем его.
        data.setdefault(entry["class"], {})[entry["day"]] = entry["lessons"]

    save_schedule(data)
    return data


def prepare_field_update(parsed: dict, schedule: dict, field: str):
    """
    Проверяет ответ нейросети для режимов «кабинеты» и «учителя».
    field = "room" или "teacher".
    Возвращает (список изменений, предупреждения).
    """
    key = "rooms" if field == "room" else "teachers"
    raw_items = parsed.get(key) if isinstance(parsed, dict) else None

    if not isinstance(raw_items, list):
        return [], ["нейросеть не вернула список изменений"]

    valid = []
    warnings = []

    for raw in raw_items:
        if not isinstance(raw, dict):
            continue

        cls = normalize_class_name(raw.get("class"))
        subject = clean_optional(raw.get("subject"))
        value = clean_optional(raw.get(field))

        if cls not in schedule:
            warnings.append(f"неизвестный класс «{raw.get('class')}»")
            continue

        # День и номер урока могут быть указаны в расписании учителя.
        day_filter = canonical_day(raw.get("day")) if raw.get("day") else None
        try:
            lesson_filter = (
                int(raw.get("lesson")) if raw.get("lesson") is not None else None
            )
        except (TypeError, ValueError):
            lesson_filter = None

        # Если предмет не написан, но известны день и урок —
        # определяем предмет по базовому расписанию класса.
        if not subject and day_filter and lesson_filter is not None:
            base_lesson = next(
                (
                    lesson
                    for lesson in schedule[cls].get(day_filter, [])
                    if lesson["lesson"] == lesson_filter
                ),
                None,
            )
            if base_lesson:
                subject = base_lesson["subject"]

        if not subject or not value:
            warnings.append(f"{cls}: не указан предмет или новое значение")
            continue

        # Считаем, сколько уроков будет изменено.
        count = 0
        for day in DAYS:
            if day_filter and day != day_filter:
                continue
            for lesson in schedule[cls].get(day, []):
                if lesson["subject"].strip().lower() != subject.lower():
                    continue
                if lesson_filter is not None and lesson["lesson"] != lesson_filter:
                    continue
                count += 1

        if count == 0:
            warnings.append(f"{cls} · {subject}: подходящих уроков не найдено")
            continue

        valid.append({
            "class": cls,
            "subject": subject,
            "value": value,
            "day": day_filter,
            "lesson": lesson_filter,
            "count": count,
        })

    return valid, warnings


def apply_field_update(items: list, field: str) -> dict:
    """Меняет кабинет или учителя во всех подходящих уроках и сохраняет файл."""
    data = load_schedule()

    for item in items:
        for day in DAYS:
            if item.get("day") and day != item["day"]:
                continue
            for lesson in data.get(item["class"], {}).get(day, []):
                if lesson["subject"].strip().lower() != item["subject"].lower():
                    continue
                if item.get("lesson") is not None and lesson["lesson"] != item["lesson"]:
                    continue
                lesson[field] = item["value"]

    save_schedule(data)
    return data


def build_schedule_update_preview(entries: list, warnings: list) -> str:
    """Предпросмотр полной замены расписания."""
    total = sum(len(entry["lessons"]) for entry in entries)

    lines = [
        "📚 <b>Новое расписание</b>",
        f"Классо-дней: {len(entries)} · уроков: {total}",
        "",
    ]

    for entry in entries[:8]:
        short = ", ".join(
            f"{lesson['lesson']}. {lesson['subject']}"
            for lesson in entry["lessons"][:6]
        )
        if len(entry["lessons"]) > 6:
            short += "…"
        lines.append(f"<b>{escape(entry['class'])} · {escape(entry['day'])}</b>")
        lines.append(escape(short))
        lines.append("")

    if len(entries) > 8:
        lines.append(f"…и ещё {len(entries) - 8}.")
        lines.append("")

    if warnings:
        lines.append("⚠️ Пропущено:")
        lines.extend(f"• {escape(warning)}" for warning in warnings[:10])
        lines.append("")

    lines.append("⚠️ Расписание указанных классо-дней будет заменено целиком.")
    lines.append("Нажмите «✅ Применить», чтобы сохранить.")
    return "\n".join(lines)


def build_field_update_preview(items: list, field: str, warnings: list) -> str:
    """Предпросмотр изменения кабинетов или учителей."""
    title = "🚪 <b>Кабинеты</b>" if field == "room" else "👩‍🏫 <b>Учителя</b>"
    lines = [title, ""]

    for item in items[:12]:
        value = format_room(item["value"]) if field == "room" else item["value"]
        lines.append(
            f"• {escape(item['class'])} · {escape(item['subject'])} → "
            f"{escape(value)} (уроков: {item['count']})"
        )

    if len(items) > 12:
        lines.append(f"…и ещё {len(items) - 12}.")
    lines.append("")

    if warnings:
        lines.append("⚠️ Пропущено:")
        lines.extend(f"• {escape(warning)}" for warning in warnings[:10])
        lines.append("")

    lines.append("Нажмите «✅ Применить», чтобы сохранить.")
    return "\n".join(lines)


def build_changes_preview(date_value, day_name: str, date_source: str,
                          valid_changes: list, warnings: list) -> str:
    """Собирает сообщение-предпросмотр перед применением замен."""
    lines = [
        f"📅 <b>Замены на {date_value.strftime('%d.%m.%Y')}</b> "
        f"({escape(day_name)})",
        f"Дата определена {date_source}.",
        "",
    ]

    # Показываем не больше 10 замен, чтобы уложиться в лимит сообщения.
    shown = valid_changes[:10]

    for change in shown:
        base = change["base"]
        lines.append(f"<b>{escape(change['class'])}, урок №{change['lesson']}</b>")

        # Старый учитель: из фото («вместо Ивановой»), иначе из расписания.
        old_teacher = change.get("old_teacher") or base["teacher"]
        lines.append(
            "Было: "
            f"{escape(base['subject'])} · {escape(format_room(base['room']))} · "
            f"{escape(old_teacher)}"
        )

        if change["action"] == "cancel":
            lines.append("Станет: ❌ урок отменён")
        else:
            new_subject = change["subject"] or base["subject"]
            new_room = change["room"] if change["room"] is not None else base["room"]
            new_teacher = change["teacher"] or old_teacher
            lines.append(
                "Станет: "
                f"{escape(new_subject)} · {escape(format_room(new_room))} · "
                f"{escape(new_teacher)}"
            )

        if change["note"]:
            lines.append(f"📝 {escape(change['note'])}")
        lines.append("")

    if len(valid_changes) > len(shown):
        lines.append(
            f"…и ещё {len(valid_changes) - len(shown)} замен(ы)."
        )
        lines.append("")

    if warnings:
        lines.append("⚠️ Пропущено:")
        for warning in warnings[:10]:
            lines.append(f"• {escape(warning)}")
        lines.append("")

    lines.append("Нажмите «✅ Применить», чтобы сохранить замены.")
    return "\n".join(lines)


def build_student_replacement_text(schedule: dict, cls: str, day_name: str,
                                   date_iso: str, changes: list) -> str:
    """Короткое уведомление ученикам класса о заменах."""
    date_value = datetime.strptime(date_iso, "%Y-%m-%d").date()

    lines = [
        f"🔁 <b>Замены на {date_value.strftime('%d.%m.%Y')}</b> "
        f"({escape(day_name)}) — <b>{escape(cls)}</b>",
        "",
    ]

    base_lessons = schedule.get(cls, {}).get(day_name, [])

    for change in changes:
        base = next(
            (
                lesson
                for lesson in base_lessons
                if lesson["lesson"] == change["lesson"]
            ),
            None,
        )

        if change.get("action") == "cancel":
            subject = base["subject"] if base else ""
            lines.append(
                f"<b>{change['lesson']} урок:</b> ❌ {escape(subject)} отменён"
            )
            continue

        parts = []

        if change.get("subject"):
            old_subject = base["subject"] if base else "?"
            parts.append(f"{escape(old_subject)} → {escape(change['subject'])}")

        if change.get("room"):
            parts.append(f"каб. {escape(change['room'])}")

        if change.get("teacher"):
            old_teacher = change.get("old_teacher") or (
                base["teacher"] if base else ""
            )
            if old_teacher and old_teacher != "—":
                parts.append(
                    f"{escape(old_teacher)} → {escape(change['teacher'])}"
                )
            else:
                parts.append(escape(change["teacher"]))

        if change.get("note"):
            parts.append(escape(change["note"]))

        if not parts:
            parts.append("изменён")

        lines.append(f"<b>{change['lesson']} урок:</b> " + " · ".join(parts))

    lines.append("")
    lines.append("Отключить уведомления: /unsubscribe")
    return "\n".join(lines)


def build_confirm_keyboard() -> InlineKeyboardMarkup:
    """Две инлайн-кнопки под предпросмотром: применить или отменить."""
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Применить", callback_data="apply_changes"),
        InlineKeyboardButton("❌ Отмена", callback_data="cancel_changes"),
    ]])


def analyze_photo_with_ai(client, image_bytes: bytes, caption: str,
                          mode: str = "replacements",
                          media_type: str = "image/jpeg",
                          known_classes: list | None = None,
                          known_subjects: list | None = None) -> dict:
    """
    Отправляет фото в DeepSeek и возвращает разобранный JSON.
    mode выбирает инструкцию: schedule / rooms / teachers / replacements.

    Функция синхронная: сетевой запрос может идти несколько секунд,
    поэтому вызывающий код запускает её через asyncio.to_thread.
    """
    # API принимает изображение в base64-строке.
    image_data = base64.standard_b64encode(image_bytes).decode("utf-8")

    today = datetime.now()
    weekday_index = today.weekday()
    weekday_text = DAYS[weekday_index] if weekday_index < len(DAYS) else "воскресенье"

    # Подсказки повышают точность на рукописных фото.
    extra_context = ""
    if known_classes:
        extra_context += "\nКлассы: " + ", ".join(known_classes)
    if known_subjects:
        extra_context += "\nПредметы: " + ", ".join(known_subjects)

    message = client.messages.create(
        model=AI_MODEL,
        max_tokens=ADMIN_MAX_TOKENS.get(mode, 2048),
        system=ADMIN_PROMPTS.get(mode, AI_SYSTEM_PROMPT),
        # Для рукописных фото включаем глубокое распознавание.
        output_config={"effort": "high"},
        messages=[{
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": image_data,
                    },
                },
                {
                    "type": "text",
                    "text": (
                        f"Сегодня {today.strftime('%d.%m.%Y')} ({weekday_text}). "
                        f"Подпись к фото: {caption or 'нет'}.\n"
                        "Фото может быть рукописным. Читай внимательно, "
                        "не выдумывай отсутствующие данные."
                        + extra_context
                    ),
                },
            ],
        }],
    )

    # Склеиваем текстовые блоки ответа.
    raw_text = "".join(
        block.text for block in message.content if block.type == "text"
    )

    # Нейросеть может обернуть JSON в пояснения — вырезаем от { до }.
    start = raw_text.find("{")
    end = raw_text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("нейросеть вернула ответ без JSON")

    parsed = json.loads(raw_text[start:end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("нейросеть вернула неверный формат")

    return parsed


def ask_ai_tutor(client, subject: str, history: list, question: str,
                 max_tokens: int = 300) -> str:
    """
    Короткий ответ AI-помощника. Экономия: low effort, 1–3 предложения,
    максимум AI_HISTORY_LIMIT сообщений истории и фиксированный system-промпт
    (его начало кэшируется DeepSeek и стоит дешевле).

    Расписание и списки учителей сюда не передаются — только вопрос ученика
    и короткая история диалога. Предмет добавляем в сообщение пользователя,
    чтобы system-промпт оставался неизменным.
    """
    user_content = f"Предмет: {subject}. {question}" if subject else question
    messages = list(history[-AI_HISTORY_LIMIT:]) + [
        {"role": "user", "content": user_content}
    ]

    message = client.messages.create(
        model=AI_MODEL,
        max_tokens=max_tokens,
        system=AI_TUTOR_SYSTEM,
        output_config={"effort": "low"},
        messages=messages,
    )

    answer = "".join(
        block.text for block in message.content if block.type == "text"
    ).strip()

    return answer or "Не смог сформулировать ответ, попробуй переформулировать."


# ============================================================
# 7. НАПОМИНАНИЯ О СЛЕДУЮЩЕМ УРОКЕ
# ============================================================

def parse_lesson_end(lesson: dict, target_date) -> datetime | None:
    """
    Достаёт время окончания урока из строки вида "08:30–09:10"
    и собирает полный момент времени: дата + время окончания.
    Если строку разобрать не удалось — возвращает None.
    """
    # Берём строку времени урока, например "08:30–09:10".
    raw = str(lesson.get("time", ""))

    # Разные тире приводим к одному виду, чтобы не зависеть от того,
    # какое тире использовано в schedule.json.
    normalized = raw.replace("—", "–")

    # Отделяем часть после тире — это время окончания урока.
    if "–" in normalized:
        end_part = normalized.split("–", 1)[1]
    elif "-" in normalized:
        end_part = normalized.split("-", 1)[1]
    else:
        return None

    # Убираем лишние пробелы и разбираем "ЧЧ:ММ".
    end_part = end_part.strip()
    try:
        hours, minutes = end_part.split(":")
        naive = datetime.combine(target_date, time(int(hours), int(minutes)))
    except (ValueError, TypeError):
        return None

    # Превращаем «наивное» время в локальное с часовым поясом.
    return naive.astimezone()


def cancel_reminders(job_queue, chat_id: int, target_date=None) -> None:
    """
    Удаляет ранее запланированные напоминания пользователя.
    Если target_date указана — только на эту дату,
    иначе — вообще все напоминания этого чата.
    """
    # Планировщика может не быть, если не установлено расширение job-queue.
    if job_queue is None:
        return

    # Имя каждой задачи начинается с "remind:<chat_id>:".
    prefix = f"remind:{chat_id}:"
    if target_date is not None:
        prefix += f"{target_date.isoformat()}:"

    # Перебираем все задачи планировщика и помечаем нужные на удаление.
    for job in job_queue.jobs():
        if job.name and job.name.startswith(prefix):
            job.schedule_removal()


def is_difficult(subject: str) -> bool:
    """Сложный ли предмет — после него бот спросит, как прошёл урок."""
    return subject.strip().lower() in DIFFICULT_SUBJECTS


async def send_next_lesson(context: ContextTypes.DEFAULT_TYPE):
    """
    Вызывается планировщиком в момент окончания урока.
    Отправляет напоминание и, если урок сложный, включает AI-контекст.
    """
    job_data = context.job.data

    # Напоминания приходят только если пользователь зашёл в свой класс
    # в тот день, к которому относится напоминание.
    home_class = job_data.get("home_class")
    home_date = job_data.get("home_date")
    if home_class and home_date:
        users = context.application.bot_data.get("users", {})
        record = users.get(str(context.job.chat_id), {})
        if (
            record.get("home_class") != home_class
            or record.get("last_visit") != home_date
        ):
            return

    try:
        await context.bot.send_message(
            chat_id=context.job.chat_id,
            text=job_data["text"],
            parse_mode="HTML",
        )
    except TelegramError:
        # Пользователь мог заблокировать бота — молча пропускаем.
        return

    # Запоминаем, что можно обсудить этот урок с AI-помощником (на 1 час).
    subject = job_data.get("ai_subject")
    if subject:
        contexts = context.application.bot_data.setdefault("ai_context", {})
        contexts[context.job.chat_id] = {
            "subject": subject,
            "expires": datetime.now().timestamp() + 3600,
        }


def schedule_reminders(application, chat_id: int, lessons: list,
                       target_date, checkins: bool = True,
                       home_class: str | None = None) -> int:
    """
    Ставит напоминания о следующем уроке. После сложных предметов
    добавляет вопрос «как прошёл урок» (если checkins=True).
    home_class нужен, чтобы проверять: заходил ли ученик в свой класс.
    Возвращает количество поставленных задач.
    """
    job_queue = application.job_queue

    # Если уроков нет — планировать нечего.
    if job_queue is None or not lessons:
        return 0

    # Убираем старые задачи на эту дату, чтобы не было дублей.
    cancel_reminders(job_queue, chat_id, target_date)

    now = datetime.now(timezone.utc)
    scheduled = 0

    # Перебираем ВСЕ уроки: у последнего нет «следующего»,
    # но после сложного последнего урока тоже можно задать вопрос.
    for index, current in enumerate(lessons):
        next_lesson = lessons[index + 1] if index + 1 < len(lessons) else None

        end_at = parse_lesson_end(current, target_date)
        if end_at is None:
            continue

        end_at_utc = end_at.astimezone(timezone.utc)
        if end_at_utc <= now:
            # Урок уже закончился — напоминание не нужно.
            continue

        parts = []

        # Напоминание о следующем уроке.
        if next_lesson is not None:
            parts.append(
                f"🔔 Урок {current['lesson']} закончился.\n\n"
                f"Следующий урок:\n"
                f"<b>{next_lesson['lesson']}.</b> {escape(next_lesson['subject'])}\n"
                f"{escape(next_lesson['time'])} · "
                f"{escape(format_room(next_lesson['room']))}\n"
                f"👤 {escape(next_lesson['teacher'])}"
            )

        # Вопрос после сложного урока и включённый AI-контекст.
        subject_text = str(current.get("subject", ""))
        difficult = checkins and is_difficult(subject_text)
        if difficult:
            parts.append(
                f"🧠 Как прошёл урок по предмету «{escape(subject_text)}»?\n"
                "Если что-то непонятно — напиши, помогу разобраться."
            )

        if not parts:
            continue

        job_data = {"text": "\n\n".join(parts)}
        if difficult:
            job_data["ai_subject"] = subject_text

        # По этим полям send_next_lesson проверит, что ученик
        # заходил в свой класс в нужный день.
        if home_class:
            job_data["home_class"] = home_class
            job_data["home_date"] = target_date.isoformat()

        job_queue.run_once(
            callback=send_next_lesson,
            when=end_at_utc,
            chat_id=chat_id,
            name=f"remind:{chat_id}:{target_date.isoformat()}:{index}",
            data=job_data,
        )
        scheduled += 1

    return scheduled


def find_next_school_day(schedule: dict, cls: str):
    """
    Ищет ближайший учебный день ПОСЛЕ сегодняшнего, на который есть уроки.
    Нужен, чтобы после запроса расписания на сегодня напоминания
    пришли и в следующий учебный день.

    Возвращает (название дня, дата, список уроков).
    Если подходящего дня нет — (None, None, []).
    """
    today = datetime.now().date()

    # Проверяем следующие 7 дней — дальше искать смысла нет,
    # потому что расписание повторяется каждую неделю.
    for offset in range(1, 8):
        candidate = today + timedelta(days=offset)
        index = candidate.weekday()

        # Индекс 6 — воскресенье: уроков нет, пропускаем.
        if index >= len(DAYS):
            continue

        day_name = DAYS[index]
        lessons = schedule.get(cls, {}).get(day_name, [])
        if lessons:
            return day_name, candidate, lessons

    return None, None, []


def schedule_home_reminders(context: ContextTypes.DEFAULT_TYPE,
                            chat_id: int, cls: str) -> int:
    """
    Включает напоминания для своего класса: остаток сегодняшнего дня
    и ближайший учебный день. Вызывается, когда ученик заходит в свой класс.
    """
    application = context.application
    schedule = application.bot_data["schedule"]
    changes = application.bot_data.get("changes", {})
    checkins = context.user_data.get("ai_on", True)

    total = 0
    today = datetime.now().date()

    # Остаток сегодняшнего дня.
    today_name = day_name_for_date(today)
    if today_name is not None:
        merged = merged_lessons(
            schedule, changes, cls, today_name, today.isoformat()
        )
        lessons = [lesson for lesson in merged if not lesson.get("canceled")]
        total += schedule_reminders(
            application, chat_id, lessons, today, checkins, home_class=cls
        )

    # Ближайший следующий учебный день.
    next_day, next_date, _ = find_next_school_day(schedule, cls)
    if next_date is not None:
        merged = merged_lessons(
            schedule, changes, cls, next_day, next_date.isoformat()
        )
        lessons = [lesson for lesson in merged if not lesson.get("canceled")]
        total += schedule_reminders(
            application, chat_id, lessons, next_date, checkins, home_class=cls
        )

    return total


def restore_reminders(application) -> int:
    """
    Заново ставит напоминания всем, кто записан в reminders.json.

    Вызывается при каждом запуске бота и каждый день в 06:00: очередь
    задач живёт только в памяти, поэтому после выключения компьютера
    её нужно собрать заново. Список получателей при этом сохраняется.

    Напоминания ставятся без проверки «заходил ли сегодня»: ученик уже
    включил их сам, когда выбирал свой класс.
    """
    schedule = application.bot_data.get("schedule", {})
    changes = application.bot_data.get("changes", {})
    reminders = application.bot_data.setdefault("reminders", {})

    # Первый запуск этой версии: напоминания уже были поставлены в памяти,
    # но файла ещё нет. Берём получателей из users.json, чтобы никто их
    # не потерял при первом перезапуске.
    if not reminders and not REMINDERS_FILE.exists():
        stats_users = (application.bot_data.get("stats") or {}).get("users", {})
        for chat_id, record in application.bot_data.get("users", {}).items():
            cls = record.get("home_class")
            if cls in schedule:
                info = stats_users.get(str(chat_id)) or {}
                reminders[str(chat_id)] = {
                    "class": cls,
                    "ai": True,
                    "name": info.get("name", ""),
                    "username": info.get("username", ""),
                    "updated": today_iso(),
                }
        save_reminders(reminders)

    total = 0
    today = datetime.now().date()

    for chat_id, record in list(reminders.items()):
        cls = record.get("class")
        if cls not in schedule:
            continue
        try:
            chat = int(chat_id)
        except (TypeError, ValueError):
            continue

        checkins = record.get("ai", True)

        # Остаток сегодняшнего дня.
        day_name = day_name_for_date(today)
        if day_name is not None:
            merged = merged_lessons(
                schedule, changes, cls, day_name, today.isoformat()
            )
            lessons = [lesson for lesson in merged if not lesson.get("canceled")]
            total += schedule_reminders(
                application, chat, lessons, today, checkins=checkins
            )

        # Ближайший следующий учебный день.
        next_day, next_date, _ = find_next_school_day(schedule, cls)
        if next_date is not None:
            merged = merged_lessons(
                schedule, changes, cls, next_day, next_date.isoformat()
            )
            lessons = [lesson for lesson in merged if not lesson.get("canceled")]
            total += schedule_reminders(
                application, chat, lessons, next_date, checkins=checkins
            )

    return total


async def refresh_reminders_job(context: ContextTypes.DEFAULT_TYPE):
    """Ежедневное восстановление напоминаний, если компьютер не выключали."""
    count = restore_reminders(context.application)
    print(f"🔔 Напоминания восстановлены: {count} задач")


# ---------------------- РЕЖИМ УЧИТЕЛЯ ----------------------

def list_teachers(schedule: dict) -> list:
    """Все учителя, которые встречаются в расписании."""
    names = set()
    for days in schedule.values():
        for lessons in days.values():
            for lesson in lessons:
                for part in str(lesson.get("teacher") or "").split(" / "):
                    part = part.strip()
                    if part and part != "—":
                        names.add(part)
    return sorted(names)


def teacher_slots(schedule: dict, changes: dict, teacher: str,
                  day_name: str, date_iso: str) -> list:
    """Уроки учителя на дату, сгруппированные по номеру урока."""
    slots = {}
    for cls in schedule:
        for lesson in merged_lessons(schedule, changes, cls, day_name, date_iso):
            if lesson.get("canceled"):
                continue
            names = [
                n.strip()
                for n in str(lesson.get("teacher") or "").split(" / ")
            ]
            if teacher not in names:
                continue
            number = int(lesson["lesson"])
            slot = slots.setdefault(number, {
                "lesson": number,
                "time": str(lesson.get("time") or ""),
                "classes": [],
                "rooms": [],
                "subjects": [],
            })
            if cls not in slot["classes"]:
                slot["classes"].append(cls)
            room = str(lesson.get("room") or "").strip()
            if room and room != "—" and room not in slot["rooms"]:
                slot["rooms"].append(room)
            subject = str(lesson.get("subject") or "").strip()
            if subject and subject not in slot["subjects"]:
                slot["subjects"].append(subject)
    return [slots[n] for n in sorted(slots)]


def slot_summary(slot: dict) -> str:
    """Одна строка расписания учителя."""
    classes = ", ".join(slot["classes"])
    rooms = " / ".join(slot["rooms"])
    subjects = " / ".join(slot["subjects"])
    text = f"{slot['lesson']}. {escape(slot['time'])} · {escape(classes)}"
    if rooms:
        text += f" · каб. {escape(rooms)}"
    if subjects:
        text += f" · {escape(subjects)}"
    return text


def build_teacher_schedule_text(schedule: dict, changes: dict, teacher: str,
                                date_value) -> str:
    """Текст расписания учителя на конкретную дату."""
    head = f"👩‍🏫 <b>{escape(teacher)}</b>\n"
    pretty_date = date_value.strftime("%d.%m.%Y")
    day_name = day_name_for_date(date_value)
    if day_name is None:
        return head + f"{pretty_date} — воскресенье, выходной."
    slots = teacher_slots(
        schedule, changes, teacher, day_name, date_value.isoformat()
    )
    if not slots:
        return head + f"<b>{day_name}</b>, {pretty_date} — уроков нет."
    lines = [head + f"<b>{day_name}</b>, {pretty_date}"]
    lines.extend(slot_summary(slot) for slot in slots)
    return "\n".join(lines)


def find_next_teacher_day(schedule: dict, teacher: str, start_date,
                          changes: dict):
    """Ближайшая дата после start_date, когда у учителя есть уроки."""
    for offset in range(1, 8):
        candidate = start_date + timedelta(days=offset)
        day_name = day_name_for_date(candidate)
        if day_name is None:
            continue
        if teacher_slots(
            schedule, changes, teacher, day_name, candidate.isoformat()
        ):
            return candidate
    return None


def cancel_teacher_reminders(job_queue, chat_id: int, target_date=None) -> None:
    """Удаляет напоминания учителя на дату (или все)."""
    if job_queue is None:
        return
    prefix = f"trem:{chat_id}:"
    if target_date is not None:
        prefix += f"{target_date.isoformat()}:"
    for job in job_queue.jobs():
        if job.name and job.name.startswith(prefix):
            job.schedule_removal()


def schedule_teacher_reminders(application, chat_id: int, teacher: str,
                               target_date) -> int:
    """В конце урока учителя присылает, какой класс следующий."""
    job_queue = application.job_queue
    if job_queue is None:
        return 0
    schedule = application.bot_data.get("schedule", {})
    changes = application.bot_data.get("changes", {})
    day_name = day_name_for_date(target_date)
    if day_name is None:
        return 0
    slots = teacher_slots(
        schedule, changes, teacher, day_name, target_date.isoformat()
    )
    cancel_teacher_reminders(job_queue, chat_id, target_date)

    now = datetime.now(timezone.utc)
    count = 0
    for index, slot in enumerate(slots):
        if index + 1 >= len(slots):
            break
        end_at = parse_lesson_end({"time": slot["time"]}, target_date)
        if end_at is None:
            continue
        end_utc = end_at.astimezone(timezone.utc)
        if end_utc <= now:
            continue
        text = (
            f"🔔 Урок {slot['lesson']} закончился.\n\n"
            f"Следующий урок:\n{slot_summary(slots[index + 1])}"
        )
        job_queue.run_once(
            callback=send_next_lesson,
            when=end_utc,
            chat_id=chat_id,
            name=f"trem:{chat_id}:{target_date.isoformat()}:{index}",
            data={"text": text},
        )
        count += 1
    return count


def build_teacher_list_keyboard(teachers: list,
                                page: int = 0) -> InlineKeyboardMarkup:
    """Инлайн-список учителей с постраничной навигацией."""
    page_size = 8
    total_pages = max(1, (len(teachers) + page_size - 1) // page_size)
    page = max(0, min(page, total_pages - 1))
    start = page * page_size
    rows = [
        [InlineKeyboardButton(name, callback_data=f"tch_pick:{start + i}")]
        for i, name in enumerate(teachers[start:start + page_size])
    ]
    nav = []
    if page > 0:
        nav.append(
            InlineKeyboardButton("◀️", callback_data=f"tch_page:{page - 1}")
        )
    nav.append(
        InlineKeyboardButton(
            f"{page + 1}/{total_pages}", callback_data="tch_noop"
        )
    )
    if page < total_pages - 1:
        nav.append(
            InlineKeyboardButton("▶️", callback_data=f"tch_page:{page + 1}")
        )
    rows.append(nav)
    return InlineKeyboardMarkup(rows)


def build_teacher_control_keyboard() -> InlineKeyboardMarkup:
    """Кнопки под расписанием учителя."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📅 Сегодня", callback_data="tch_day:0"),
            InlineKeyboardButton("📅 Завтра", callback_data="tch_day:1"),
        ],
        [InlineKeyboardButton("🔄 Сменить учителя", callback_data="tch_change")],
    ])


async def send_teacher_schedule(application, chat_id: int, teacher: str,
                                date_value) -> bool:
    """Отправляет учителю расписание на дату."""
    schedule = application.bot_data.get("schedule", {})
    changes = application.bot_data.get("changes", {})
    text = build_teacher_schedule_text(schedule, changes, teacher, date_value)
    try:
        await application.bot.send_message(chat_id, text, parse_mode="HTML")
    except TelegramError:
        return False
    return True


async def maybe_send_teacher_daily(application, chat_id: int, teacher: str,
                                   record: dict) -> bool:
    """Утренняя отправка расписания после запуска ПК (не ночью)."""
    now = datetime.now()
    today = now.date()
    if record.get("last_daily") == today.isoformat():
        return False
    if today.weekday() >= len(DAYS):
        return False
    # До 06:30 не будим; после конца последнего урока тоже не шлём.
    if now.hour < 6 or (now.hour == 6 and now.minute < 30):
        return False
    schedule = application.bot_data.get("schedule", {})
    changes = application.bot_data.get("changes", {})
    day_name = day_name_for_date(today)
    slots = teacher_slots(
        schedule, changes, teacher, day_name, today.isoformat()
    )
    if not slots:
        return False
    last_end = parse_lesson_end({"time": slots[-1]["time"]}, today)
    if last_end is None or last_end <= now.astimezone():
        return False
    if not await send_teacher_schedule(application, chat_id, teacher, today):
        return False
    record["last_daily"] = today.isoformat()
    save_teacher_users(application.bot_data.get("teacher_users", {}))
    return True


async def restore_teacher_state(application) -> int:
    """После запуска ПК восстанавливает напоминания учителям."""
    users = application.bot_data.get("teacher_users", {})
    schedule = application.bot_data.get("schedule", {})
    changes = application.bot_data.get("changes", {})
    today = datetime.now().date()
    total = 0
    for chat_id, record in list(users.items()):
        teacher = record.get("teacher")
        if not teacher:
            continue
        try:
            chat = int(chat_id)
        except (TypeError, ValueError):
            continue
        total += schedule_teacher_reminders(application, chat, teacher, today)
        next_date = find_next_teacher_day(schedule, teacher, today, changes)
        if next_date is not None:
            total += schedule_teacher_reminders(
                application, chat, teacher, next_date
            )
        await maybe_send_teacher_daily(application, chat, teacher, record)
    return total


async def daily_teacher_schedule_job(context: ContextTypes.DEFAULT_TYPE):
    """Каждый учебный день в 07:30 отправляет учителям расписание."""
    application = context.application
    users = application.bot_data.get("teacher_users", {})
    schedule = application.bot_data.get("schedule", {})
    changes = application.bot_data.get("changes", {})
    today = datetime.now().date()
    if today.weekday() >= len(DAYS):
        return
    for chat_id, record in list(users.items()):
        teacher = record.get("teacher")
        if not teacher:
            continue
        try:
            chat = int(chat_id)
        except (TypeError, ValueError):
            continue
        schedule_teacher_reminders(application, chat, teacher, today)
        next_date = find_next_teacher_day(schedule, teacher, today, changes)
        if next_date is not None:
            schedule_teacher_reminders(
                application, chat, teacher, next_date
            )
        if record.get("last_daily") == today.isoformat():
            continue
        if await send_teacher_schedule(application, chat, teacher, today):
            record["last_daily"] = today.isoformat()
    save_teacher_users(users)


# ============================================================
# 8. ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ДЛЯ ОБРАБОТЧИКОВ
# ============================================================

def get_selected_class(context: ContextTypes.DEFAULT_TYPE):
    """
    Возвращает класс, который пользователь выбрал ранее.
    Он хранится в context.user_data — это личная «памятка» бота для
    каждого пользователя (у каждого она своя).
    Если класс ещё не выбран — возвращает None.
    """
    return context.user_data.get("class")


def is_admin(update: Update) -> bool:
    """Проверяет, что сообщение или нажатие пришло от администратора."""
    return str(update.effective_user.id) == os.getenv("ADMIN_ID")


def today_iso() -> str:
    """Сегодняшняя дата в формате ГГГГ-ММ-ДД."""
    return datetime.now().date().isoformat()


def register_reminders(application, chat_id: int, cls: str,
                       user=None, ai_on: bool = True) -> None:
    """
    Запоминает, что этому чату нужно присылать напоминания по классу cls.
    Запись хранится в reminders.json, поэтому не пропадает после
    выключения компьютера: при следующем запуске бот восстановит задачи.
    """
    reminders = application.bot_data.setdefault("reminders", {})
    entry = reminders.get(str(chat_id)) or {}
    entry["class"] = cls
    entry["ai"] = ai_on
    entry["updated"] = today_iso()
    if user is not None:
        entry["name"] = user.full_name or ""
        entry["username"] = user.username or ""
    reminders[str(chat_id)] = entry
    save_reminders(reminders)


def restore_ai_state(context: ContextTypes.DEFAULT_TYPE, chat_id: int) -> None:
    """Возвращает сохранённый выбор /ai on|off после перезапуска бота."""
    if "ai_on" in context.user_data:
        return
    record = context.application.bot_data.get("reminders", {}).get(str(chat_id))
    if record is not None and "ai" in record:
        context.user_data["ai_on"] = record["ai"]


def get_home_class(context: ContextTypes.DEFAULT_TYPE, chat_id: int):
    """Возвращает «свой класс» пользователя или None."""
    users = context.application.bot_data.get("users", {})
    record = users.get(str(chat_id)) or {}
    return record.get("home_class")


def set_home_class(context: ContextTypes.DEFAULT_TYPE,
                   chat_id: int, cls: str) -> None:
    """Запоминает свой класс, подписывает на замены и сбрасывает старые напоминания."""
    users = context.application.bot_data.setdefault("users", {})
    record = users.setdefault(str(chat_id), {})
    record["home_class"] = cls
    record["last_visit"] = today_iso()
    save_users(users)

    # Уведомления о заменах приходят только по своему классу.
    subscribers = context.application.bot_data.setdefault("subscribers", {})
    subscribers[str(chat_id)] = cls
    save_subscribers(subscribers)

    # Если класс сменился — старые напоминания больше не нужны.
    cancel_reminders(context.application.job_queue, chat_id)


def mark_home_visit(context: ContextTypes.DEFAULT_TYPE,
                    chat_id: int, cls: str) -> None:
    """Отмечает, что пользователь зашёл в свой класс сегодня."""
    users = context.application.bot_data.setdefault("users", {})
    record = users.get(str(chat_id))
    if not record or record.get("home_class") != cls:
        return
    record["last_visit"] = today_iso()
    save_users(users)


def build_stats_text(stats: dict, title: str = "📊 Статистика") -> str:
    """Уникальные пользователи: один Telegram-аккаунт = один человек."""
    today = datetime.now().date().isoformat()
    users = stats.get("users", {}) if isinstance(stats, dict) else {}
    daily = stats.get("daily_users", {}) if isinstance(stats, dict) else {}

    users_today = len(daily.get(today, {}))
    new_today = sum(
        1 for record in users.values()
        if str(record.get("first_seen", "")).startswith(today)
    )

    lines = [
        f"<b>{title}</b>",
        f"Дата: {datetime.now().strftime('%d.%m.%Y')}",
        "",
        f"Пользователей сегодня: {users_today}",
        f"Новых пользователей сегодня: {new_today}",
        f"Всего пользователей: {len(users)}",
    ]

    recent = sorted(daily.items())[-7:]
    if recent:
        lines.append("")
        lines.append("По дням (уникальные):")
        for date_iso, ids in recent:
            try:
                nice = datetime.strptime(date_iso, "%Y-%m-%d").strftime("%d.%m")
            except ValueError:
                nice = date_iso
            lines.append(f"• {nice}: {len(ids)}")

    return "\n".join(lines)


def record_start(context, user) -> dict:
    """Записывает заход /start и возвращает статистику для админа."""
    stats = context.application.bot_data.setdefault("stats", {})
    users = stats.setdefault("users", {})
    starts = stats.setdefault("starts", {})

    user_id = str(user.id)
    is_new = user_id not in users
    today = datetime.now().date().isoformat()

    record = users.get(user_id, {})
    record.update({
        "name": " ".join(filter(None, [user.first_name, user.last_name])),
        "username": user.username or "",
        "first_seen": record.get("first_seen") or datetime.now().isoformat(timespec="seconds"),
    })
    users[user_id] = record

    # Уникальные пользователи за день: повторные /start не добавляют счётчик.
    daily = stats.setdefault("daily_users", {})
    today_users = daily.setdefault(today, {})
    today_users[user_id] = True

    # Общий счётчик заходов оставляем для истории.
    starts[today] = starts.get(today, 0) + 1
    save_stats(stats)

    return {
        "is_new": is_new,
        "users_today": len(today_users),
        "total_users": len(users),
    }


async def notify_admin_start(context, user, info: dict):
    """Сообщает админу о каждом заходе (кроме его собственного)."""
    admin_id = os.getenv("ADMIN_ID")
    if not admin_id or str(user.id) == admin_id:
        return

    name = " ".join(filter(None, [user.first_name, user.last_name])) or "без имени"
    username = f"@{user.username}" if user.username else "username нет"

    text = (
        "👤 Заход в бот\n\n"
        f"{name}\n"
        f"{username}\n"
        f"ID: {user.id}\n\n"
        f"Новый пользователь: {'да' if info['is_new'] else 'нет'}\n"
        f"Пользователей сегодня: {info['users_today']}\n"
        f"Всего пользователей: {info['total_users']}"
    )

    try:
        await context.bot.send_message(chat_id=int(admin_id), text=text)
    except TelegramError:
        pass


async def daily_stats_job(context):
    """Ежедневный отчёт админу."""
    admin_id = os.getenv("ADMIN_ID")
    if not admin_id:
        return

    stats = context.application.bot_data.get("stats", {})
    try:
        await context.bot.send_message(
            chat_id=int(admin_id),
            text=build_stats_text(stats, "📊 Итоги дня"),
            parse_mode="HTML",
        )
    except TelegramError:
        pass


async def post_init(application):
    """После запуска восстанавливаем напоминания и ставим ежедневные задачи."""
    if application.job_queue is None:
        print("⚠️ Планировщик задач недоступен: напоминания не работают.")
        return

    local_tz = datetime.now().astimezone().tzinfo

    # Главное: после выключения компьютера очередь задач пуста —
    # собираем напоминания заново по сохранённому списку получателей.
    try:
        count = restore_reminders(application)
        print(f"🔔 Напоминания восстановлены: {count} задач")
    except Exception as error:
        print("Не удалось восстановить напоминания:", error)

    # И на каждый следующий день, если бот работает без перезапуска.
    try:
        application.job_queue.run_daily(
            refresh_reminders_job,
            time(6, 0, tzinfo=local_tz),
            name="daily_reminders",
        )
        print("🔔 Ежедневное восстановление напоминаний: 06:00")
    except Exception as error:
        print("Не удалось поставить ежедневное восстановление:", error)

    # Расписания учителей после перезапуска компьютера.
    try:
        count = await restore_teacher_state(application)
        print(f"👩‍🏫 Расписания учителей восстановлены: {count} задач")
    except Exception as error:
        print("Не удалось восстановить расписания учителей:", error)

    try:
        application.job_queue.run_daily(
            daily_teacher_schedule_job,
            time(7, 30, tzinfo=local_tz),
            name="daily_teacher_schedule",
        )
        print("👩‍🏫 Рассылка расписания учителям: 07:30")
    except Exception as error:
        print("Не удалось поставить рассылку учителям:", error)

    # Ежедневный отчёт по статистике (нужен ADMIN_ID).
    admin_id = os.getenv("ADMIN_ID")
    if not admin_id:
        return

    try:
        hour, minute = [int(part) for part in STATS_TIME.split(":")]
    except (ValueError, AttributeError):
        hour, minute = 21, 0

    try:
        application.job_queue.run_daily(
            daily_stats_job,
            time(hour, minute, tzinfo=local_tz),
            name="daily_stats",
        )
        print(f"📊 Ежедневная статистика: {hour:02d}:{minute:02d}")
    except Exception as error:
        print("Не удалось поставить ежедневную статистику:", error)


async def show_class_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показывает сообщение с клавиатурой классов внизу экрана."""
    # Берём расписание из памяти бота.
    schedule = context.application.bot_data["schedule"]

    # Отправляем подпись и прикрепляем нижнюю клавиатуру с классами.
    await update.message.reply_text(
        "Выберите класс:",
        reply_markup=build_class_keyboard(schedule, is_admin(update)),
    )


# ============================================================
# 9. ОБРАБОТЧИКИ — что бот делает в ответ на действия пользователя
# ============================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /start: спрашиваем свой класс или показываем известный."""
    # Сбрасываем просматриваемый класс, но «свой класс» сохраняется.
    context.user_data.pop("class", None)

    # Учёт заходов и уведомление админу.
    info = record_start(context, update.effective_user)
    await notify_admin_start(context, update.effective_user, info)

    schedule = context.application.bot_data["schedule"]
    home = get_home_class(context, update.effective_chat.id)

    if home:
        greeting = (
            f"🏠 Твой класс: <b>{escape(home)}</b>.\n\n"
            "Выбери класс для просмотра. Нажми свой класс, чтобы включить "
            "напоминания на ближайшие дни."
        )
    else:
        # Новый пользователь: следующий выбранный класс станет своим.
        context.user_data["awaiting_home_class"] = True
        greeting = (
            "Привет! 👋 В каком классе ты учишься?\n\n"
            "Выбери свой класс — его расписание и напоминания будут основными. "
            "Другие классы тоже можно смотреть."
        )

    # Отправляем приветствие вместе с нижней клавиатурой классов.
    await update.message.reply_text(
        greeting,
        parse_mode="HTML",
        reply_markup=build_class_keyboard(schedule, is_admin(update)),
    )

    # Дополнительная инлайн-кнопка админки — видна только администратору.
    if is_admin(update):
        await update.message.reply_text(
            "🛠 Панель администратора:",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(
                    "Открыть админ-панель",
                    callback_data="admin_menu",
                )
            ]]),
        )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /help: короткая инструкция."""
    await update.message.reply_text(
        "ℹ️ Как пользоваться ботом:\n\n"
        "1. Отправьте /start — внизу появятся кнопки классов.\n"
        "2. Нажмите на свой класс (5А – 11Б).\n"
        "3. Нажмите день недели или «Сегодня»/«Завтра».\n\n"
        "Кнопки находятся внизу экрана вместо клавиатуры ввода — "
        "печатать ничего не нужно.\n\n"
        "Команды:\n"
        "/start — открыть меню классов\n"
        "/myclass — указать или сменить свой класс\n"
        "/teacher — режим учителя (по коду)\n"
        "/help — эта справка\n"
        "/unsubscribe — отключить уведомления о заменах"
    )


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Обработчик обычных текстов сообщений.
    Сюда попадают и нажатия на нижние кнопки: Telegram присылает текст
    кнопки как обычное сообщение, поэтому мы сравниваем текст с надписями.
    """
    # Берём текущее расписание из памяти бота.
    schedule = context.application.bot_data["schedule"]

    # Текст, который прислал пользователь (или текст нажатой кнопки).
    text = (update.message.text or "").strip()

    # После перезапуска бота возвращаем сохранённый выбор /ai on|off.
    restore_ai_state(context, update.effective_chat.id)

    # --- Ввод кода учителя ---
    if context.user_data.pop("awaiting_teacher_code", False):
        chat_id = update.effective_chat.id
        if text.strip() == TEACHER_CODE:
            users = context.application.bot_data.setdefault(
                "teacher_users", {}
            )
            record = users.get(str(chat_id)) or {}
            record["unlocked"] = True
            users[str(chat_id)] = record
            save_teacher_users(users)
            await update.message.reply_text(
                "✅ Код верный. Выберите себя в списке учителей:",
                reply_markup=build_teacher_list_keyboard(
                    list_teachers(schedule)
                ),
            )
        else:
            await update.message.reply_text(
                "❌ Неверный код. Нажмите «👩‍🏫 Я учитель» и попробуйте снова."
            )
        return

    # --- Режим учителя ---
    if text == BUTTON_TEACHER:
        await teacher_mode(update, context)
        return

    # --- Админские кнопки нижней клавиатуры ---
    if is_admin(update):
        if text == BUTTON_ADMIN:
            await admin_cmd(update, context)
            return
        if text in ADMIN_MODE_BUTTONS:
            await activate_admin_mode(
                update, context, ADMIN_MODE_BUTTONS[text]
            )
            return
        if text == BUTTON_CHANGES_LIST:
            await changes_cmd(update, context)
            return

    # --- 1. Пользователь нажал кнопку с названием класса ---
    if text in schedule:
        chat_id = update.effective_chat.id
        home = get_home_class(context, chat_id)
        awaiting_home = context.user_data.pop("awaiting_home_class", False)
        context.user_data["class"] = text

        if not home or awaiting_home:
            # Первый выбор или смена своего класса.
            set_home_class(context, chat_id, text)
            register_reminders(
                context.application, chat_id, text,
                user=update.effective_user,
                ai_on=context.user_data.get("ai_on", True),
            )
            count = schedule_home_reminders(context, chat_id, text)

            note = (
                "\n\n🔔 Напоминания включены: остаток сегодняшнего дня "
                "и ближайший учебный день."
                if count else ""
            )
            await update.message.reply_text(
                f"🏠 Твой класс: {text}.\nВыбери день:{note}",
                reply_markup=build_day_keyboard(is_admin(update)),
            )
            return

        if text == home:
            # Зашёл в свой класс — отмечаем визит и включаем напоминания.
            mark_home_visit(context, chat_id, text)
            register_reminders(
                context.application, chat_id, text,
                user=update.effective_user,
                ai_on=context.user_data.get("ai_on", True),
            )
            count = schedule_home_reminders(context, chat_id, text)

            note = (
                "\n\n🔔 Напоминания включены на ближайшие дни."
                if count else ""
            )
            await update.message.reply_text(
                f"🏠 Твой класс: {text}. Выбери день:{note}",
                reply_markup=build_day_keyboard(is_admin(update)),
            )
        else:
            # Чужой класс — только просмотр, напоминания не трогаем.
            await update.message.reply_text(
                f"👀 Смотришь класс {text}. Твой класс: {home}.\n"
                "Расписание доступно, но напоминания приходят только "
                "за твой класс.",
                reply_markup=build_day_keyboard(is_admin(update)),
            )
        return

    # --- 2. Пользователь нажал «К классам» ---
    if text == BUTTON_BACK:
        # Забываем выбранный класс и снова показываем меню классов.
        context.user_data.pop("class", None)
        await show_class_menu(update, context)
        return

    # --- 3. Пользователь нажал «Сегодня» или «Завтра» ---
    if text in (BUTTON_TODAY, BUTTON_TOMORROW):
        # Без выбранного класса непонятно, чьё расписание показывать.
        cls = get_selected_class(context)
        if cls is None:
            await update.message.reply_text(
                "Сначала выберите класс:",
                reply_markup=build_class_keyboard(schedule, is_admin(update)),
            )
            return

        # Сдвиг 0 — сегодня, 1 — завтра.
        offset = 0 if text == BUTTON_TODAY else 1
        day = current_day_name(offset)

        if day is None:
            # day is None бывает только в воскресенье.
            word = "Сегодня" if offset == 0 else "Завтра"
            await update.message.reply_text(
                f"{word} воскресенье — выходной день 🙂",
                reply_markup=build_day_keyboard(is_admin(update)),
            )
        else:
            # Дата: сегодня (offset=0) или завтра (offset=1).
            target_date = (datetime.now() + timedelta(days=offset)).date()
            date_iso = target_date.isoformat()

            # Ежедневные замены, если админ их присылал.
            changes = context.application.bot_data.get("changes", {})

            # Уроки с учётом замен на эту дату.
            merged = merged_lessons(schedule, changes, cls, day, date_iso)

            # Для напоминаний отменённые уроки не учитываем.
            effective_lessons = [
                lesson for lesson in merged if not lesson.get("canceled")
            ]

            home = get_home_class(context, update.effective_chat.id)
            is_home = (cls == home)

            if is_home:
                # Заход в свой класс отмечается на сегодня.
                mark_home_visit(context, update.effective_chat.id, cls)

            # Напоминания планируем только для своего класса.
            # Для чужого класса расписание просто показывается.
            count = 0
            if is_home:
                # Сохраняем получателя: после выключения ПК напоминания
                # восстановятся при следующем запуске.
                register_reminders(
                    context.application,
                    update.effective_chat.id,
                    cls,
                    user=update.effective_user,
                    ai_on=context.user_data.get("ai_on", True),
                )
                count = schedule_reminders(
                    context.application,
                    update.effective_chat.id,
                    effective_lessons,
                    target_date,
                    checkins=context.user_data.get("ai_on", True),
                    home_class=cls,
                )

            # Основной текст — само расписание (тоже с учётом замен).
            text = build_schedule_text(schedule, cls, day, changes, date_iso)

            if offset == 0:
                # ---------- Расписание на СЕГОДНЯ ----------
                notes = []

                if count:
                    # Сегодня ещё есть уроки («сейчас время школы»),
                    # значит напоминания идут до конца учебного дня.
                    notes.append("сегодня — в конце оставшихся уроков")

                    # Дополнительно включаем напоминания на ближайший
                    # следующий учебный день (завтра, а если завтра
                    # воскресенье — на понедельник).
                    next_day, next_date, _ = find_next_school_day(schedule, cls)
                    if next_date is not None:
                        # Учитываем замены и на следующий учебный день.
                        next_iso = next_date.isoformat()
                        next_merged = merged_lessons(
                            schedule, changes, cls, next_day, next_iso
                        )
                        next_effective = [
                            lesson for lesson in next_merged
                            if not lesson.get("canceled")
                        ]
                        next_count = schedule_reminders(
                            context.application,
                            update.effective_chat.id,
                            next_effective,
                            next_date,
                            checkins=context.user_data.get("ai_on", True),
                            home_class=cls,
                        )
                        if next_count:
                            notes.append(
                                f"на следующий учебный день ({next_day.lower()}) — "
                                "в конце каждого урока"
                            )

                if notes:
                    text += "\n\n🔔 Напоминания включены: " + "; ".join(notes) + "."

            else:
                # ---------- Расписание на ЗАВТРА ----------
                # Вечером человек получает только расписание на завтра.
                # Напоминания придут уже завтра, в конце каждого урока.
                if count:
                    text += (
                        "\n\n🔔 Напоминания на завтра включены: "
                        "в конце каждого урока пришлю следующий."
                    )

            if not is_home:
                text += (
                    "\n\n🔕 Это не твой класс — напоминания не включены.\n"
                    f"Твой класс: {home or 'не выбран'}."
                )

            # Отправляем расписание.
            await update.message.reply_text(
                text,
                parse_mode="HTML",             # включаем HTML, чтобы работал <b>
                reply_markup=build_day_keyboard(is_admin(update)),
            )
        return

    # --- 4. Пользователь нажал кнопку с днём недели ---
    if text in DAYS:
        cls = get_selected_class(context)
        if cls is None:
            await update.message.reply_text(
                "Сначала выберите класс:",
                reply_markup=build_class_keyboard(schedule, is_admin(update)),
            )
            return

        # Присылаем уроки выбранного класса на выбранный день.
        await update.message.reply_text(
            build_schedule_text(schedule, cls, text),
            parse_mode="HTML",
            reply_markup=build_day_keyboard(is_admin(update)),
        )
        return

    # --- 5. Любой свободный текст → AI-помощник (экономно) ---
    if text and context.user_data.get("ai_on", True):
        ai_context = context.application.bot_data.get("ai_context", {}).get(
            update.effective_chat.id
        )

        # Если контекст урока истёк — обычный чат.
        if ai_context and ai_context.get("expires", 0) <= datetime.now().timestamp():
            ai_context = None

        # После сложного урока даём чуть больше токенов на разбор темы,
        # в обычном чате — меньше.
        await handle_ai_chat(
            update,
            context,
            text,
            ai_context,
            max_tokens=350 if ai_context else 300,
        )
        return

    # --- 6. Любой другой текст ---
    # Показываем подходящую клавиатуру и подсказку, чтобы пользователь не потерялся.
    keyboard = (
        build_day_keyboard(is_admin(update))
        if get_selected_class(context)
        else build_class_keyboard(schedule, is_admin(update))
    )
    await update.message.reply_text(
        "Пользуйтесь кнопками ниже 👇\n"
        "Или отправьте /start, чтобы вернуться в начало.",
        reply_markup=keyboard,
    )


async def handle_ai_chat(update: Update, context: ContextTypes.DEFAULT_TYPE,
                         text: str, ai_context: dict | None = None,
                         max_tokens: int = 300):
    """Отвечает на любой свободный текст (экономно)."""
    client = context.application.bot_data.get("ai_client")
    if client is None:
        await update.message.reply_text("AI-помощник сейчас недоступен.")
        return

    chat_id = update.effective_chat.id

    # Антиспам: не больше одного ответа в 2 секунды.
    last_calls = context.application.bot_data.setdefault("ai_last", {})
    now_ts = datetime.now().timestamp()
    if now_ts - last_calls.get(chat_id, 0) < 2:
        return
    last_calls[chat_id] = now_ts

    # --- Дневной лимит ИИ-запросов (защита баланса DeepSeek) ---
    # Кнопки расписания сюда не попадают: они обрабатываются выше обычным
    # Python-кодом и не тратят ни одного токена.
    today = datetime.now().date().isoformat()
    usage = context.application.bot_data.setdefault("ai_usage", {})
    key = str(chat_id)
    record = usage.get(key)
    if not isinstance(record, dict) or record.get("date") != today:
        record = {"date": today, "count": 0}
    if int(record.get("count", 0)) >= AI_DAILY_LIMIT:
        await update.message.reply_text(
            f"На сегодня лимит ИИ-запросов ({AI_DAILY_LIMIT}) исчерпан.\n"
            "Расписание по кнопкам работает без ограничений — "
            "можно смотреть его как обычно."
        )
        return
    record["count"] = int(record.get("count", 0)) + 1
    usage[key] = record
    save_ai_usage(usage)

    histories = context.application.bot_data.setdefault("ai_history", {})
    history = histories.get(chat_id, [])

    # Ограничиваем длину вопроса, чтобы не тратить лишние токены.
    question = text.strip()[:800]
    subject = (ai_context or {}).get("subject", "")

    # В DeepSeek уходит только вопрос и короткая история.
    # Расписание и списки учителей в промпт не попадают.
    try:
        answer = await asyncio.to_thread(
            ask_ai_tutor,
            client,
            subject,
            history,
            question,
            max_tokens,
        )
    except Exception as error:
        print("Ошибка AI-помощника:", error)
        # Неудачный запрос не должен съедать дневной лимит.
        record["count"] = max(0, int(record.get("count", 1)) - 1)
        usage[key] = record
        save_ai_usage(usage)
        await update.message.reply_text(
            "Не получилось ответить. Попробуй ещё раз чуть позже."
        )
        return

    # Храним только последние AI_HISTORY_LIMIT сообщений (2 пары).
    histories[chat_id] = (
        history + [
            {"role": "user", "content": question},
            {"role": "assistant", "content": answer},
        ]
    )[-AI_HISTORY_LIMIT:]

    # Если шёл разговор про урок — продлеваем его ещё на 30 минут.
    if ai_context is not None:
        ai_context["expires"] = now_ts + 1800

    await update.message.reply_text(answer)


async def ai_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /ai: включить или выключить умного помощника."""
    args = context.args or []

    # Возвращаем сохранённый выбор после перезапуска бота.
    restore_ai_state(context, update.effective_chat.id)

    if not args:
        status = "включён" if context.user_data.get("ai_on", True) else "выключен"
        await update.message.reply_text(
            f"🤖 Умный помощник {status}.\n"
            "Он спрашивает «как прошёл урок» после сложных предметов "
            "и помогает разобрать тему.\n\n"
            "/ai on — включить\n"
            "/ai off — выключить"
        )
        return

    value = args[0].strip().lower()
    if value in ("on", "вкл", "1", "да"):
        context.user_data["ai_on"] = True
        await update.message.reply_text("🤖 Помощник включён.")
    elif value in ("off", "выкл", "0", "нет"):
        context.user_data["ai_on"] = False
        await update.message.reply_text("🤖 Помощник выключен.")
    else:
        await update.message.reply_text("Использование: /ai on или /ai off")
        return

    # Запоминаем выбор в reminders.json, чтобы он пережил перезапуск.
    reminders = context.application.bot_data.get("reminders", {})
    record = reminders.get(str(update.effective_chat.id))
    if record is not None:
        record["ai"] = context.user_data.get("ai_on", True)
        save_reminders(reminders)


async def myid_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /myid: показать свой Telegram ID (нужен для ADMIN_ID)."""
    await update.message.reply_text(
        f"Ваш Telegram ID: {update.effective_user.id}"
    )


async def myclass_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /myclass: указать или сменить свой класс."""
    schedule = context.application.bot_data["schedule"]

    # Следующая нажатая кнопка класса станет «своим классом».
    context.user_data["awaiting_home_class"] = True
    context.user_data.pop("class", None)

    await update.message.reply_text(
        "Выбери свой класс:",
        reply_markup=build_class_keyboard(schedule, is_admin(update)),
    )


async def unsubscribe_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /unsubscribe: отключить уведомления о заменах."""
    subscribers = context.application.bot_data.setdefault("subscribers", {})
    removed = subscribers.pop(str(update.effective_chat.id), None)

    if removed:
        save_subscribers(subscribers)
        await update.message.reply_text(
            f"🔕 Уведомления о заменах для {removed} отключены."
        )
    else:
        await update.message.reply_text(
            "Вы не подписаны на уведомления о заменах."
        )


async def on_admin_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Админ присылает фото. Режим задаётся командами:
    /schedule, /rooms, /teachers или /replacements.
    """
    # Фото от учеников не обрабатываем.
    if not is_admin(update):
        if update.effective_chat.type == "private":
            await update.message.reply_text(
                "⛔ Изменять расписание может только администратор."
            )
        return

    client = context.application.bot_data.get("ai_client")
    if client is None:
        await update.message.reply_text(
            "⚠️ Нейросеть не настроена.\n"
            "Добавьте в .env строки ANTHROPIC_BASE_URL, ANTHROPIC_AUTH_TOKEN "
            "и AI_MODEL=deepseek-flash."
        )
        return

    # Режим выбирается командой. Без выбора фото не анализируем,
    # чтобы не тратить токены на неправильное распознавание.
    mode = context.user_data.get("admin_mode")
    if not mode:
        await update.message.reply_text(
            "Сначала выберите, что присылаете:\n"
            "/teachers — учителя и классы\n"
            "/schedule — расписание\n"
            "/rooms — кабинеты\n"
            "/replacements — замены"
        )
        return

    schedule = context.application.bot_data["schedule"]

    # Фото может прийти обычным фото или файлом (файл лучше для рукописи).
    if update.message.photo:
        attachment = update.message.photo[-1]
        media_type = "image/jpeg"
    else:
        attachment = update.message.document
        media_type = (attachment.mime_type if attachment else None) or "image/jpeg"

    # Известные классы и предметы помогают точнее читать рукописный текст.
    known_classes = sorted(schedule.keys(), key=class_sort_key)
    known_subjects = sorted({
        lesson["subject"]
        for days in schedule.values()
        for lessons in days.values()
        for lesson in lessons
    })

    # Сразу отвечаем, чтобы админ видел, что бот работает.
    title = ADMIN_MODE_TITLES.get(mode, "Замены")
    status = await update.message.reply_text(f"🧠 Распознаю: {title}...")

    try:
        # Скачиваем фото из Telegram.
        telegram_file = await attachment.get_file()
        image_bytes = bytes(await telegram_file.download_as_bytearray())

        # Синхронный запрос к API запускаем в отдельном потоке.
        parsed = await asyncio.to_thread(
            analyze_photo_with_ai,
            client,
            image_bytes,
            update.message.caption or "",
            mode,
            media_type,
            known_classes,
            known_subjects,
        )
    except Exception as error:
        print("Ошибка распознавания:", error)
        await status.edit_text(
            f"❌ Не удалось распознать фото.\n\n{error}\n\n"
            "Попробуйте сфотографировать ровнее и ближе."
        )
        return

    # Дальше всё зависит от выбранного режима.
    if mode == "schedule":
        entries, warnings = prepare_schedule_update(parsed, schedule)
        if not entries:
            text = "⚠️ Не удалось прочитать расписание."
            if warnings:
                text += "\n\n" + "\n".join(f"• {w}" for w in warnings)
            await status.edit_text(text)
            return
        context.user_data["pending_changes"] = {
            "kind": "schedule",
            "entries": entries,
        }
        preview = build_schedule_update_preview(entries, warnings)

    elif mode in ("rooms", "teachers"):
        field = "room" if mode == "rooms" else "teacher"
        items, warnings = prepare_field_update(parsed, schedule, field)
        if not items:
            text = "⚠️ Не удалось прочитать изменения."
            if warnings:
                text += "\n\n" + "\n".join(f"• {w}" for w in warnings)
            await status.edit_text(text)
            return
        context.user_data["pending_changes"] = {
            "kind": mode,
            "items": items,
        }
        preview = build_field_update_preview(items, field, warnings)

    else:
        # Режим ежедневных замен: нужна дата.
        date_value, date_source = resolve_change_date(
            parsed.get("date"), update.message.caption or ""
        )
        day_name = day_name_for_date(date_value)
        if day_name is None:
            await status.edit_text(
                f"❌ {date_value.strftime('%d.%m.%Y')} — воскресенье. "
                "В этот день уроков нет."
            )
            return

        valid_changes, warnings = validate_ai_changes(parsed, schedule, day_name)
        if not valid_changes:
            text = "⚠️ Не нашёл ни одной корректной замены."
            if warnings:
                text += "\n\n" + "\n".join(f"• {w}" for w in warnings)
            await status.edit_text(text)
            return

        pending_items = [
            {key: value for key, value in change.items() if key != "base"}
            for change in valid_changes
        ]
        context.user_data["pending_changes"] = {
            "kind": "replacements",
            "date": date_value.isoformat(),
            "changes": pending_items,
        }
        preview = build_changes_preview(
            date_value, day_name, date_source, valid_changes, warnings
        )

    await status.edit_text(
        preview,
        parse_mode="HTML",
        reply_markup=build_confirm_keyboard(),
    )


async def notify_subscribers(context: ContextTypes.DEFAULT_TYPE,
                             affected_classes: set, date_iso: str,
                             changes: list):
    """Рассылает замены всем, кто выбрал затронутые классы."""
    subscribers = context.application.bot_data.get("subscribers", {})
    if not subscribers:
        return

    schedule = context.application.bot_data["schedule"]
    date_value = datetime.strptime(date_iso, "%Y-%m-%d").date()
    day_name = day_name_for_date(date_value)
    if day_name is None:
        return

    for chat_id_text, cls in list(subscribers.items()):
        if cls not in affected_classes:
            continue

        class_changes = [c for c in changes if c["class"] == cls]
        if not class_changes:
            continue

        text = build_student_replacement_text(
            schedule, cls, day_name, date_iso, class_changes
        )

        try:
            await context.bot.send_message(
                chat_id=int(chat_id_text),
                text=text,
                parse_mode="HTML",
            )
        except TelegramError:
            # Пользователь заблокировал бота — пропускаем.
            continue


async def on_changes_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Нажатие «✅ Применить» или «❌ Отмена» под предпросмотром замен."""
    query = update.callback_query

    if not is_admin(update):
        await query.answer(
            "Этой кнопкой может пользоваться только администратор.",
            show_alert=True,
        )
        return

    pending = context.user_data.pop("pending_changes", None)
    if pending is None:
        await query.answer(
            "Данные устарели — пришлите фото заново.",
            show_alert=True,
        )
        return

    await query.answer()

    if query.data == "cancel_changes":
        await query.edit_message_text("❌ Отменено. Файлы не изменены.")
        return

    # Применяем изменения в зависимости от режима.
    kind = pending.get("kind", "replacements")

    if kind == "replacements":
        date_iso = pending["date"]
        changes = pending["changes"]
        context.application.bot_data["changes"] = store_changes(date_iso, changes)

        date_value = datetime.strptime(date_iso, "%Y-%m-%d").date()
        text = (
            f"✅ Замены на {date_value.strftime('%d.%m.%Y')} применены: "
            f"{len(changes)} шт.\n\n"
            "Ученики увидят их в «Сегодня»/«Завтра» и в напоминаниях."
        )

    elif kind == "schedule":
        entries = pending["entries"]
        context.application.bot_data["schedule"] = apply_schedule_update(entries)
        text = (
            f"✅ Расписание обновлено: {len(entries)} классо-дней.\n\n"
            "Резервная копия исходного файла: schedule.backup.json."
        )

    else:
        # mode = rooms или teachers.
        field = "room" if kind == "rooms" else "teacher"
        items = pending["items"]
        context.application.bot_data["schedule"] = apply_field_update(items, field)
        label = "Кабинеты" if kind == "rooms" else "Учителя"
        text = f"✅ {label} обновлены: {len(items)} записей."

    await query.edit_message_text(text)

    # После применения замен — рассылка подписчикам классов.
    if kind == "replacements":
        affected_classes = {change["class"] for change in pending["changes"]}
        await notify_subscribers(
            context,
            affected_classes,
            pending["date"],
            pending["changes"],
        )


ADMIN_MODE_COMMANDS = {
    "schedule": "schedule",
    "rooms": "rooms",
    "teachers": "teachers",
    "replacements": "replacements",
}

# Какая кнопка нижней клавиатуры включает какой режим.
ADMIN_MODE_BUTTONS = {
    BUTTON_MODE_SCHEDULE: "schedule",
    BUTTON_MODE_ROOMS: "rooms",
    BUTTON_MODE_TEACHERS: "teachers",
    BUTTON_MODE_REPLACEMENTS: "replacements",
}


async def activate_admin_mode(update: Update, context: ContextTypes.DEFAULT_TYPE,
                              mode: str):
    """Включает админский режим и просит прислать фото."""
    context.user_data["admin_mode"] = mode
    context.user_data.pop("pending_changes", None)

    await update.message.reply_text(
        f"{ADMIN_MODE_TITLES[mode]}\n\n{ADMIN_MODE_HINTS[mode]}\n\n"
        "После фото я покажу предпросмотр и попрошу подтверждение."
    )


async def admin_mode_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команды /schedule, /rooms, /teachers, /replacements: выбор режима."""
    if not is_admin(update):
        await update.message.reply_text("⛔ Команда доступна только администратору.")
        return

    # Берём команду, которой вызвали обработчик: "/rooms@bot" → "rooms".
    command = (update.message.text or "").split()[0]
    command = command.lstrip("/").split("@")[0].lower()
    mode = ADMIN_MODE_COMMANDS.get(command, "replacements")

    await activate_admin_mode(update, context, mode)


def build_admin_menu_text(context: ContextTypes.DEFAULT_TYPE) -> str:
    """Текст админ-панели — общий для команды /admin и кнопки."""
    changes = context.application.bot_data.get("changes", {})
    ai_client = context.application.bot_data.get("ai_client")
    mode = context.user_data.get("admin_mode")

    lines = [
        "🛠 <b>Админ-панель</b>",
        "",
        "Выберите команду, затем пришлите фото — нейросеть распознает его, "
        "покажет предпросмотр и применит только после «✅ Применить».",
        "",
        "/schedule — обновить расписание по фото",
        "/rooms — изменить кабинеты по фото",
        "/teachers — назначить учителей по фото",
        "/replacements — ежедневные замены по фото",
        "",
        "Фото можно отправлять как обычное фото или как файл — "
        "файл даёт лучшее качество для рукописного текста.",
        "",
        "Для замен дату можно указать в подписи: «02.12.2026», «завтра», "
        "«сегодня».",
        "",
        f"Текущий режим: {ADMIN_MODE_TITLES.get(mode, 'не выбран')}",
        "Нейросеть: "
        + ("подключена (" + AI_MODEL + ")" if ai_client else "не настроена"),
        f"Дней с заменами: {len(changes)}",
        "",
        "/changes — сохранённые замены",
        "/clear_changes ГГГГ-ММ-ДД — удалить замены на дату",
        "/stats — статистика заходов",
        "/reload — перечитать файлы",
    ]

    return "\n".join(lines)


async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /admin: инструкция и состояние админ-функций."""
    if not is_admin(update):
        await update.message.reply_text("⛔ Команда доступна только администратору.")
        return

    await update.message.reply_text(
        build_admin_menu_text(context),
        parse_mode="HTML",
        reply_markup=build_admin_keyboard(),
    )


async def on_admin_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Инлайн-кнопка «Открыть админ-панель»."""
    query = update.callback_query

    if not is_admin(update):
        await query.answer("Только администратор.", show_alert=True)
        return

    await query.answer()
    await query.message.reply_text(
        build_admin_menu_text(context),
        parse_mode="HTML",
        reply_markup=build_admin_keyboard(),
    )


async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /stats: статистика заходов (только админ)."""
    if not is_admin(update):
        await update.message.reply_text("⛔ Команда доступна только администратору.")
        return

    stats = context.application.bot_data.get("stats", {})
    await update.message.reply_text(
        build_stats_text(stats),
        parse_mode="HTML",
    )


async def changes_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /changes: список дат с сохранёнными заменами."""
    if not is_admin(update):
        await update.message.reply_text("⛔ Команда доступна только администратору.")
        return

    data = context.application.bot_data.get("changes", {})
    if not data:
        await update.message.reply_text(
            "Замен пока нет. Пришлите фото замен — я сохраню их после подтверждения."
        )
        return

    lines = ["📋 <b>Сохранённые замены:</b>"]
    for date_iso in sorted(data)[:30]:
        day_changes = data[date_iso]
        total = sum(len(lessons) for lessons in day_changes.values())
        classes = ", ".join(sorted(day_changes))
        try:
            nice_date = datetime.strptime(date_iso, "%Y-%m-%d").strftime("%d.%m.%Y")
        except ValueError:
            nice_date = date_iso
        lines.append(f"• {nice_date}: {total} замен — {escape(classes)}")

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def clear_changes_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /clear_changes ГГГГ-ММ-ДД: удалить замены на дату."""
    if not is_admin(update):
        await update.message.reply_text("⛔ Команда доступна только администратору.")
        return

    if not context.args:
        await update.message.reply_text(
            "Использование: /clear_changes 2026-12-02"
        )
        return

    date_iso = context.args[0].strip()
    data = load_changes()

    if date_iso not in data:
        await update.message.reply_text(f"Замен на {date_iso} нет.")
        return

    del data[date_iso]
    save_changes(data)
    context.application.bot_data["changes"] = data

    await update.message.reply_text(f"✅ Замены на {date_iso} удалены.")


async def on_old_inline_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Отвечает на инлайн-кнопки из сообщений, отправленных предыдущей версией бота.
    Они остались в истории чата, но новый код их уже не обрабатывает.
    """
    await update.callback_query.answer(
        "Меню обновлено: теперь кнопки внизу экрана. Отправьте /start.",
        show_alert=True,  # показать текст во всплывающем окне
    )


async def reload_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /reload: заново прочитать файлы (только для администратора)."""
    if not is_admin(update):
        await update.message.reply_text("⛔ Команда доступна только администратору.")
        return

    # Перечитываем базовое расписание и ежедневные замены.
    context.application.bot_data["schedule"] = load_schedule()
    context.application.bot_data["changes"] = load_changes()

    # Подтверждаем успех.
    await update.message.reply_text(
        "✅ Расписание и замены перезагружены из schedule.json и changes.json."
    )


# ============================================================
# 10. ЗАПУСК БОТА
# ============================================================

async def teacher_mode(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Кнопка «Я учитель» или команда /teacher."""
    chat_id = update.effective_chat.id
    users = context.application.bot_data.setdefault("teacher_users", {})
    record = users.get(str(chat_id)) or {}
    schedule = context.application.bot_data["schedule"]

    if record.get("teacher"):
        teacher = record["teacher"]
        await send_teacher_schedule(
            context.application, chat_id, teacher, datetime.now().date()
        )
        await update.message.reply_text(
            f"👩‍🏫 Ваш профиль: <b>{escape(teacher)}</b>.\n"
            "Расписание приходит в каждый учебный день, а в конце урока — "
            "какой класс следующий.",
            parse_mode="HTML",
            reply_markup=build_teacher_control_keyboard(),
        )
        return

    if record.get("unlocked"):
        await update.message.reply_text(
            "Выберите себя в списке учителей:",
            reply_markup=build_teacher_list_keyboard(list_teachers(schedule)),
        )
        return

    context.user_data["awaiting_teacher_code"] = True
    await update.message.reply_text("🔐 Режим учителя.\nВведите код доступа:")


async def on_teacher_callback(update: Update,
                              context: ContextTypes.DEFAULT_TYPE):
    """Кнопки списка учителей и управления расписанием."""
    query = update.callback_query
    data = query.data or ""
    chat_id = update.effective_chat.id
    application = context.application
    schedule = application.bot_data["schedule"]
    changes = application.bot_data.get("changes", {})
    users = application.bot_data.setdefault("teacher_users", {})
    record = users.get(str(chat_id)) or {}

    if data == "tch_noop":
        await query.answer()
        return

    if data.startswith("tch_page:"):
        try:
            page = int(data.split(":", 1)[1])
        except ValueError:
            page = 0
        await query.answer()
        await query.edit_message_text(
            "Выберите себя в списке учителей:",
            reply_markup=build_teacher_list_keyboard(
                list_teachers(schedule), page
            ),
        )
        return

    if data == "tch_change":
        await query.answer()
        await query.edit_message_text(
            "Выберите себя в списке учителей:",
            reply_markup=build_teacher_list_keyboard(list_teachers(schedule)),
        )
        return

    teacher = record.get("teacher")

    if data.startswith("tch_day:"):
        if not teacher:
            await query.answer("Сначала выберите учителя.", show_alert=True)
            return
        offset = 1 if data.endswith(":1") else 0
        target = datetime.now().date() + timedelta(days=offset)
        await query.answer()
        await send_teacher_schedule(application, chat_id, teacher, target)
        return

    if data.startswith("tch_pick:"):
        try:
            index = int(data.split(":", 1)[1])
        except ValueError:
            index = -1
        teachers = list_teachers(schedule)
        if not (0 <= index < len(teachers)):
            await query.answer(
                "Список устарел, откройте его заново.", show_alert=True
            )
            return
        teacher = teachers[index]
        users[str(chat_id)] = {
            "teacher": teacher,
            "unlocked": True,
            "last_daily": record.get("last_daily", ""),
        }
        save_teacher_users(users)

        today = datetime.now().date()
        schedule_teacher_reminders(application, chat_id, teacher, today)
        next_date = find_next_teacher_day(schedule, teacher, today, changes)
        if next_date is not None:
            schedule_teacher_reminders(
                application, chat_id, teacher, next_date
            )

        await query.answer("Готово")
        await query.edit_message_text(
            f"✅ Вы: <b>{escape(teacher)}</b>.\n"
            "Расписание будет приходить каждый учебный день, "
            "а в конце урока — какой класс следующий.",
            parse_mode="HTML",
            reply_markup=build_teacher_control_keyboard(),
        )
        await send_teacher_schedule(application, chat_id, teacher, today)
        return


def main():
    """Главная функция: проверяет настройки, создаёт бота и запускает его."""
    # Читаем токен из .env (или из переменной окружения).
    token = os.getenv("BOT_TOKEN")

    # Без токена бот не сможет подключиться к Telegram — останавливаемся с понятным текстом.
    if not token:
        raise SystemExit(
            "Ошибка: не найден BOT_TOKEN.\n"
            "Создайте файл .env рядом с bot.py и добавьте строку:\n"
            "BOT_TOKEN=ваш_токен_из_@BotFather"
        )

    # Проверяем, что файл расписания вообще существует.
    if not SCHEDULE_FILE.exists():
        raise SystemExit(
            f"Ошибка: не найден файл расписания:\n{SCHEDULE_FILE}\n"
            "Запустите generate_schedule.py или положите schedule.json рядом с bot.py."
        )

    # Создаём «движок» бота с нашим токеном.
    application = (
        Application.builder()
        .token(token)
        .post_init(post_init)
        .build()
    )

    # Загружаем расписание, замены, подписки и статистику при старте.
    application.bot_data["schedule"] = load_schedule()
    application.bot_data["changes"] = load_changes()
    application.bot_data["subscribers"] = load_subscribers()
    application.bot_data["users"] = load_users()
    application.bot_data["stats"] = load_stats()
    application.bot_data["reminders"] = load_reminders()
    application.bot_data["teacher_users"] = load_teacher_users()
    application.bot_data["ai_usage"] = load_ai_usage()

    # Клиент нейросети для распознавания фото замен (может быть None).
    application.bot_data["ai_client"] = create_ai_client()

    # Регистрируем обработчики команд.
    application.add_handler(CommandHandler("start", start))          # /start
    application.add_handler(CommandHandler("help", help_cmd))        # /help
    application.add_handler(CommandHandler("reload", reload_cmd))    # /reload
    application.add_handler(CommandHandler("ai", ai_cmd))            # /ai
    application.add_handler(CommandHandler("myid", myid_cmd))        # /myid
    application.add_handler(CommandHandler("myclass", myclass_cmd))  # /myclass
    application.add_handler(CommandHandler("teacher", teacher_mode))  # /teacher
    application.add_handler(
        CommandHandler("unsubscribe", unsubscribe_cmd)               # /unsubscribe
    )
    application.add_handler(CommandHandler("admin", admin_cmd))      # /admin
    application.add_handler(CommandHandler("changes", changes_cmd))  # /changes
    application.add_handler(CommandHandler("stats", stats_cmd))      # /stats
    application.add_handler(
        CommandHandler("clear_changes", clear_changes_cmd)           # /clear_changes
    )

    # Режимы админа: /schedule, /rooms, /teachers, /replacements.
    for command in ADMIN_MODE_COMMANDS:
        application.add_handler(CommandHandler(command, admin_mode_cmd))

    # Кнопка «Открыть админ-панель».
    application.add_handler(
        CallbackQueryHandler(on_admin_menu, pattern="^admin_menu$")
    )

    # Кнопки «Применить»/«Отмена» под предпросмотром замен.
    # Эти обработчики должны стоять ДО общего обработчика инлайн-кнопок.
    application.add_handler(
        CallbackQueryHandler(
            on_changes_callback,
            pattern="^(apply|cancel)_changes$",
        )
    )

    # Кнопки режима учителя должны стоять ДО общего обработчика.
    application.add_handler(
        CallbackQueryHandler(on_teacher_callback, pattern="^tch_")
    )

    # Старые инлайн-кнопки из прошлых сообщений — просто отвечаем подсказкой.
    application.add_handler(CallbackQueryHandler(on_old_inline_button))

    # Фото или файл-изображение от администратора распознаёт нейросеть.
    application.add_handler(
        MessageHandler(filters.PHOTO | filters.Document.IMAGE, on_admin_photo)
    )

    # Все обычные текстовые сообщения (в том числе нажатия нижних кнопок)
    # обрабатывает on_text. Команды сюда не попадают: их отсекает ~filters.COMMAND.
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, on_text)
    )

    # Сообщаем в консоль, что всё хорошо, и запускаем бесконечный цикл опроса Telegram.
    print("✅ Бот запущен. Откройте его в Telegram и отправьте /start.")
    if application.bot_data["ai_client"] is not None:
        print(f"🤖 Распознавание фото замен: включено ({AI_MODEL}).")
    else:
        print("⚠️ Распознавание фото замен: выключено (нет токена в .env).")
    print("   Чтобы остановить — нажмите Ctrl+C.")
    application.run_polling()


# Эта строка означает: код ниже выполнится, только если запустить bot.py напрямую
# (а не импортировать его из другого файла).
if __name__ == "__main__":
    main()

