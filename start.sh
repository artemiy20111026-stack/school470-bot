#!/usr/bin/env bash
# Запуск бота на Linux-хостинге.
set -e
cd "$(dirname "$0")"
export TZ="${TZ:-Europe/Moscow}"
exec python3 -u bot.py
