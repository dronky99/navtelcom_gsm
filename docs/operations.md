# Эксплуатация: всё о развёрнутой системе

Справочник по тому, что и как развёрнуто. **Секретов здесь нет** — только где они лежат.
Обновлён: 25.09.2026.

---

## 1. Сервер

| Параметр | Значение |
|---|---|
| Публичный IP | `185.195.27.207` |
| Хост | `vm4681344`, Debian 11 (bullseye), ядро 5.10, x86_64 |
| Пользователь | `deploy` (группа `sudo`, пароль sudo требуется) |
| Проект | `/home/deploy/navtelecom` (git, ветка `main`) |
| Python | системный 3.9.2, окружение `/home/deploy/navtelecom/.venv` |
| PostgreSQL | 13.23, локально, порт 5432 (только localhost) |
| Часовой пояс данных | в БД — UTC, интерфейс — `Asia/Yekaterinburg` (UTC+5) |

### Правила sudo для `deploy` (без пароля)

Файл `/etc/sudoers.d/deploy`: `apt`, `apt-get`, `systemctl` от root и любые команды от `postgres`.
Остальное (правка `/etc`, firewall) — только вручную под своей учёткой.

### Доступ через MCP navtelecom

- Команды проходят через белый список по первому слову: `git`, `psql`, `systemctl`, `sudo`, `curl`,
  `env`, `cat`, `ls`, `find`, `tar`, `sed`, `chmod`, `mkdir`, `printf` и т.п.
- Запрещены `rm`, `dd`, `mkfs`, `reboot`, `shutdown`, `touch`, `tee`, `openssl`, `cd`, `ss`.
- Python/pip запускаются через `env`: `env PYTHONPATH=/home/deploy/navtelecom/src /home/deploy/navtelecom/.venv/bin/python ...`
- Многострочные сообщения коммитов — через файл: `git commit -F /home/deploy/xfer/commit_msg.txt`.
- Файл «удалить» нельзя — можно перезаписать пустым через `write_file`.

### APT: Debian 11 снят с поддержки

- `/etc/apt/sources.list` указывает на `archive.debian.org/debian bullseye-security` — **такого
  репозитория нет**, `apt update` падает (исправить нужно вручную под root).
- Рабочий список источников: `/home/deploy/sources-fixed.list` (security из снапшота
  `snapshot.debian.org/.../20260831T000000Z`). Установка пакетов:
  ```bash
  sudo -n apt-get install -y -o Dir::Etc::sourcelist=/home/deploy/sources-fixed.list \
       -o Dir::Etc::sourceparts=- <пакет>
  ```
- `python3-venv` из архива не ставится (конфликт версий python3.9) — venv создан через
  `python3 -m venv --without-pip` + `get-pip.py` (это делает `deploy/install.sh`).
- В перспективе: обновить ОС до Debian 12/13.

---

## 2. Службы

| Служба | Что делает | Порт | Unit-файл |
|---|---|---|---|
| `navtelecom` | Приёмник NTCB/FLEX | **5600/TCP** (терминалы), 5600/UDP (только журнал) | `deploy/navtelecom.service` |
| `navtelecom-web` | Веб-интерфейс | **8080/TCP** (HTTP) | `deploy/navtelecom-web.service` |
| `postgresql@13-main` | База данных | 5432, только localhost | системный |

Unit-файлы подключены через `systemctl link` (симлинки в `/etc/systemd/system`), автозапуск включён.

```bash
sudo systemctl status navtelecom navtelecom-web
sudo systemctl restart navtelecom          # терминал переподключится сам
journalctl -u navtelecom -f                # приёмник
journalctl -u navtelecom-web -f            # веб
```

Проверено извне (portchecker.io, 24–25.09.2026): 5600 и 8080 открыты, 22 снаружи закрыт.
Локальный firewall (ufw/nftables) не запущен.

---

## 3. Настройки

Файл `/home/deploy/navtelecom/.env` (права 600, в git не попадает). Шаблон — `.env.example`.

| Ключ | Значение на сервере |
|---|---|
| `DB_DSN` | `postgresql://navt@localhost:5432/navtelecom` (пароль из `~/.pgpass`) |
| `LISTEN_HOST` / `LISTEN_PORT_TCP` / `LISTEN_PORT_UDP` | `0.0.0.0` / `5600` / `5600` |
| `LOG_LEVEL` | `INFO` (`DEBUG` — пишет в журнал каждый принятый блок байт) |
| `WEB_HOST` / `WEB_PORT` | `0.0.0.0` / `8080` |
| `WEB_TZ` | `Asia/Yekaterinburg` |
| `WEB_FUEL_SLOT` | `1` — слот цифрового ДУТ, где ждём Escort TD-BLE |
| `WEB_SECURE_COOKIE` | `false` (включить после перехода на HTTPS) |
| `TIME_SYNC` / `TIME_SYNC_THRESHOLD` / `TIME_SYNC_COOLDOWN` | `true` / `30` с / `3600` с — автокоррекция часов терминала (по умолчанию, в `.env` не заданы) |

---

## 4. База данных

| | |
|---|---|
| БД / пользователь | `navtelecom` / `navt` (права на БД) |
| Пароль `navt` | `/home/deploy/.pgpass` (права 600) |
| Подключение | `psql -h localhost -U navt -d navtelecom` |
| Схема | `schema.sql` + `migrations/000N_*.sql`, применяются `python -m navtelecom.db migrate` |

| Таблица | Назначение |
|---|---|
| `devices` | Терминалы, последний IP, версия FLEX и маска полей, расхождение часов (`clock_offset_sec`) и последняя поправка (`time_sync_*`) |
| `raw_packets` | Все пакеты in/out (hex, `parse_error`) |
| `telemetry` | Записи: колонки (время, событие, координаты, скорость, питание, GSM…) + `params jsonb` со всеми полями |
| `telemetry_view` | Телеметрия + IMEI + расшифровка события |
| `event_codes`, `user_param_aliases` | Справочники Navtelecom (687 и 729 записей) |
| `device_user_params` | Какие пользовательские поля 207–255 что означают на терминале |
| `web_users`, `web_sessions` | Пользователи и сессии веб-интерфейса |
| `schema_migrations` | Применённые миграции |

Полезные запросы — в `README.md`.

---

## 5. Веб-интерфейс

- Адрес: **http://185.195.27.207:8080**
- Суперпользователь: `root` (создан 25.09.2026). Пароль передан владельцу в переписке —
  **сменить после первого входа** (кнопка «Пароль»).
- Пользователей добавляет/отключает администратор в интерфейсе («Пользователи») или из консоли:
  ```bash
  env PYTHONPATH=src .venv/bin/python -m navtelecom.web adduser NAME [--superuser]
  env PYTHONPATH=src .venv/bin/python -m navtelecom.web passwd NAME
  ```
- Защита: scrypt-хеши паролей, сессии в БД на 7 дней (cookie HttpOnly, SameSite=Strict),
  10 неудачных входов с IP → блокировка на 15 минут, проверка заголовка против CSRF, CSP.
- **Работает по HTTP** — пароль передаётся открыто. Нужен HTTPS (nginx + сертификат), затем
  `WEB_SECURE_COOKIE=true` и закрыть 8080 снаружи.

### Блоки графиков и источники

| № | Блок | Источник данных | Статус |
|---|---|---|---|
| 1 | Моточасы | поле 37 → 67 (CAN) → 205 | терминал шлёт 0 — датчик работы двигателя не настроен |
| 2 | Расход топлива (накопительный, л/ч) | поле 54 (CAN) → BLE `fs1` | CAN/расходомер не подключены |
| 3 | Цикл работы ковша | — | заглушка, источник не определён; показывается только время работы ковша, время простоя не отображается |
| 4 | Позиционирование | `valid_nav`, `lat/lon` | заглушка, будет карта с треком |
| 5 | Напряжение питания | поля 19, 20 | работает |
| 6 | Уровень GSM | поле 7 (0–31, 99 = нет сети) | работает |
| 7 | Уровень топлива Escort TD-BLE | `rs485fuel_level{WEB_FUEL_SLOT}`, `rs485fuel_temp…` | данные есть в слоте №1 (уровень 38, 21 °C) |
| 8 | Углы наклона Escort DU-BLE | `as1…as4` через `device_user_params` | ждёт сопоставления полей |

---

## 6. Терминал

| | |
|---|---|
| Модель | Navtelecom SMART S-2435 |
| IMEI | `869132076048835` |
| Настройки подключения | сервер `185.195.27.207`, порт `5600`, TCP, FLEX 3.0, шифрование выкл. |
| ID NTCB | сервер 1, устройство 0 (по умолчанию) |
| Маска FLEX | 50 полей, 103 байта на запись (сохранена в `devices.flex_mask`) |
| Первое подключение | 24.09.2026 ~11:24 UTC, выгружено 49 записей чёрного ящика (номера до 155) |

Поля в маске: 1–15, 19, 20, 29, 31, 37–39, 45, 46, 53–57, 63–65, 67–69, 71, 78, 79, 123–125, 139,
163, 164, 167, 168, 200, 207, 223, 238.

### Часы терминала

Сервер сравнивает время записи «текущее состояние» (номер 0, событие 0xFF00) со своим временем
и сохраняет расхождение в `devices.clock_offset_sec`. Если оно больше 30 с, после подтверждения
пакета отправляется `*!SETTIME ±N` (не чаще раза в час); ответ терминала (`OK`/`FAIL`) —
в `devices.time_sync_result`. 25.09.2026 часы отставали на ~17,5 ч (терминал разрядился ночью,
GPS-синхронизации нет): записи 156–206 получены 25.09 около 10:10, но помечены 24.09 16:24–16:40.

Наблюдения по первым данным (24.09.2026):
- внешнего питания нет (19–120 мВ), резервный аккумулятор разряжается (3,7 В в мае → 2,65 В);
- GNSS включён, но спутников 0 (терминал, вероятно, в помещении);
- ДУТ №1 отвечает (уровень 38–39, 21–22 °C); ДУТ №2 настроен, но отсутствует (код 65531 = «не инициализирован»);
- CAN, датчики 1-Wire, высокоточные датчики температуры/влажности — не подключены (коды «нет данных»);
- пользовательские поля: `user_1u_1` = 37 (вероятно, батарея BLE-датчика 3,7 В — `ub1`),
  `user_2u_1` = 4 (вероятно, угол DU-BLE — `as1`), `user_4u_1` = 0; **требует подтверждения
  по конфигурации в NTC Configurator**, затем:
  ```sql
  INSERT INTO device_user_params (device_id, flex_field, alias, value_type)
  SELECT id, 223, 'as1', 's' FROM devices WHERE imei = '869132076048835';
  ```

---

## 7. Обновление кода на сервере

```bash
cd /home/deploy/navtelecom
git pull                                   # или перенос файлов
env .venv/bin/pip install -r requirements.txt
env PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -q
env PYTHONPATH=src .venv/bin/python -m navtelecom.db migrate
sudo systemctl restart navtelecom navtelecom-web
```

Проверка приёмника без терминала:
```bash
env PYTHONPATH=src .venv/bin/python scripts/emulate_terminal.py 127.0.0.1 5600 860000000000001
```
(потом удалить тестовое устройство `860000000000001` и его данные из БД).

---

## 8. Репозиторий

- GitHub: `github.com/dronky99/navtelcom_gsm` (приватный), `origin` — HTTPS.
- Автор коммитов на сервере: `dronky <gimadeev.i1999@gmail.com>`.
- Токен GitHub на сервере **не хранится**; push выполнялся одноразово с токеном в URL.
  Лучше настроить deploy key (SSH) для `deploy`.
- Релизы: `v0.1.0` (24.09.2026) — приёмник NTCB/FLEX.

| Коммит | Что |
|---|---|
| `7bc5d11` | Каркас проекта |
| `88f4466` (`v0.1.0`) | Приёмник NTCB/FLEX, БД, systemd |
| `e7935e6` | Веб-интерфейс: графики, вход, пользователи; журнал недочитанных байт в приёмнике |

---

## 9. Открытые задачи

- [ ] HTTPS для веб-интерфейса (домен, nginx, сертификат), закрыть 8080 снаружи
- [ ] Сменить пароль `root`; отозвать/перевыпустить токены GitHub, настроить deploy key
- [ ] Исправить `/etc/apt/sources.list`; план обновления на Debian 12/13
- [ ] Подключить внешнее питание терминала, проверить координаты на улице
- [ ] Сопоставить пользовательские параметры (DU-BLE `as1…`, батареи `ub1…`) по конфигурации терминала
- [ ] Подтвердить, что TD-BLE находится в слоте ДУТ №1
- [ ] Цикл работы ковша: определить источник (датчик/угол/вход) и алгоритм; выводить только время работы, без простоя
- [ ] Карта позиционирования (трек за дату)
- [ ] Отправка команд на терминал (`handlers/outgoing.py`) и интерфейс для неё
- [ ] Пересчитать время записей 156–206 (смещены на ~17,5 ч из-за остановившихся часов)
- [ ] Превращать значения «нет данных» (65535, 255, −128…) в NULL, коды ошибок ДУТ — в расшифровку
