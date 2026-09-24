#!/usr/bin/env bash
# Установка/обновление приёмника на сервере (Debian 11).
# Запускать от пользователя deploy из корня проекта: ./deploy/install.sh
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP_DIR"

echo "==> python venv"
if [ ! -x .venv/bin/pip ]; then
    if python3 -c "import ensurepip" 2>/dev/null; then
        python3 -m venv .venv
    else
        # Debian 11: пакет python3-venv из архива конфликтует с установленным python3.9,
        # поэтому ставим pip в venv официальным get-pip.py
        python3 -m venv --without-pip .venv
        curl -sS -o /tmp/get-pip.py https://bootstrap.pypa.io/pip/3.9/get-pip.py
        .venv/bin/python /tmp/get-pip.py -q
    fi
fi
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

echo "==> .env"
if [ ! -f .env ]; then
    cp .env.example .env
    chmod 600 .env
    echo "Создан .env из шаблона — заполните DB_DSN и LISTEN_HOST и запустите скрипт снова."
    exit 1
fi

echo "==> тесты"
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -q

echo "==> миграции БД"
PYTHONPATH=src .venv/bin/python -m navtelecom.db migrate

echo "==> systemd"
sudo -n systemctl link "$APP_DIR/deploy/navtelecom.service" >/dev/null 2>&1 || true
sudo -n systemctl daemon-reload
sudo -n systemctl enable navtelecom.service
sudo -n systemctl restart navtelecom.service
sleep 2
sudo -n systemctl --no-pager status navtelecom.service | head -n 12
