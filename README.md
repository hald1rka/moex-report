# Отчёт МосБиржи на VPS: установка за 10 минут

Комплект рассчитан на обычный VPS с **Ubuntu 24.04 LTS** (подойдут также
Ubuntu 22.04 и Debian 12) и доступом по SSH. Достаточно самого дешёвого тарифа:
1 vCPU, 512 МБ–1 ГБ RAM. Скрипт использует только стандартную библиотеку Python.

После установки отчёт будет отправляться в Telegram **только в будни (пн–пт) в
12:00 и 19:00 по Москве**, независимо от того, включён ли ваш компьютер.

Установщик также добавляет в системное хранилище доверия официальные
сертификаты НУЦ Минцифры (Russian Trusted Root CA и Russian Trusted Sub CA).
Они нужны для проверки HTTPS-сертификата `iss.moex.com`; без них Python на
Ubuntu завершается ошибкой `CERTIFICATE_VERIFY_FAILED`. Файлы сертификатов
лежат в папке `certs` комплекта, их SHA-256 проверяются перед установкой.

## Сначала: перевыпустите токен бота

Прежний токен был записан прямо в коде, поэтому считайте его скомпрометированным.

1. Откройте в Telegram **@BotFather**.
2. Отправьте `/revoke`, выберите своего бота и подтвердите.
3. BotFather выдаст **новый токен** — скопируйте его, он понадобится установщику.
   В код и в этот файл его вписывать не нужно.
4. Старый токен сразу перестанет работать. Поэтому после установки на VPS
   отключите старую задачу в Планировщике задач Windows, чтобы она не пыталась
   запускать локальную копию.

В обновлённом скрипте токена больше нет: он берёт `TELEGRAM_TOKEN` и `CHAT_ID`
из переменных окружения.

## Шаг 1. Загрузите комплект на VPS

Откройте PowerShell на компьютере и выполните (замените `ВАШ_IP` на IP-адрес VPS):

```powershell
cd "C:\Users\Пользователь\Documents\deepseek-harness\default-workspace"
scp -r .\vps-deploy root@ВАШ_IP:/tmp/
ssh root@ВАШ_IP
```

Если папка `/tmp/vps-deploy` на сервере уже была от прошлой попытки, удалите её
перед копированием: `rm -rf /tmp/vps-deploy`. Вместо `scp` можно загрузить
архив `moex-vps-deploy.zip` через файловый менеджер хостинга, распаковать его
в `/tmp` и перейти в `/tmp/vps-deploy`.

При первом подключении подтвердите отпечаток сервера (`yes`) и введите пароль
root (при вводе пароль не отображается). Если на VPS вход под root закрыт,
используйте своего пользователя с `sudo`:

```powershell
scp -r .\vps-deploy ИМЯ_ПОЛЬЗОВАТЕЛЯ@ВАШ_IP:/tmp/
ssh ИМЯ_ПОЛЬЗОВАТЕЛЯ@ВАШ_IP
```

## Шаг 2. Запустите установщик

На сервере (в сессии SSH):

```bash
cd /tmp/vps-deploy
sudo bash install.sh
```

Установщик спросит:

1. **Новый токен бота** — вставьте его и нажмите Enter (ввод не отображается).
2. **CHAT_ID** — нажмите Enter, чтобы оставить `291793936`.

Дальше всё произойдёт само: установится Python 3, создастся системный
пользователь `moex`, файлы попадут в `/opt/moex-report`, секреты — в
`/etc/moex-report.env` (доступ только у root), включатся systemd-таймер и
сервис. В конце установщик сразу выполнит тестовый запуск — **проверьте Telegram:
должен прийти отчёт**.

Ожидаемый результат в конце:

```text
ГОТОВО. Таймер включён: 12:00 и 19:00 по Москве, только в будни (пн–пт).
Тестовый отчёт отправлен — проверьте Telegram.
```

## Шаг 3. Проверьте, что всё работает

На сервере:

```bash
# Когда сработает в следующий раз
systemctl list-timers moex-report.timer --all --no-pager

# Статус таймера и последнего запуска
systemctl status moex-report.timer --no-pager
systemctl status moex-report.service --no-pager

# Отправить отчёт вручную ещё раз (например, после правки настроек)
sudo systemctl start moex-report.service

# Журнал systemd и лог самого скрипта
journalctl -u moex-report.service -n 50 --no-pager
tail -n 20 /opt/moex-report/moex_report.log
```

В журнале успешный запуск печатает `OK`, а в логе появляется строка
«Отчёт отправлен в Telegram».

Можно посмотреть ближайшие даты срабатывания таймера:

```bash
systemd-analyze calendar 'Mon..Fri *-*-* 12:00:00 Europe/Moscow' --iterations=2
systemd-analyze calendar 'Mon..Fri *-*-* 19:00:00 Europe/Moscow' --iterations=2
```

### Если отчёт не пришёл

1. Посмотрите журнал: `journalctl -u moex-report.service -n 50 --no-pager`.
   Там будет текст ошибки.
2. Частые причины: неверный или неперевыпущенный токен (нужен именно новый
   после `/revoke`); сервер не достучался до `api.telegram.org` или
   `iss.moex.com`; у пользователя бота нет доступа к этому чату (напишите боту
   `/start` с аккаунта с CHAT_ID `291793936`).
3. Исправьте `/etc/moex-report.env` (она доступна только root):

   ```bash
   sudo nano /etc/moex-report.env
   sudo systemctl start moex-report.service
   ```

   Строки должны быть вида `TELEGRAM_TOKEN=123456:ABC...` и `CHAT_ID=291793936`
   без кавычек и пробелов вокруг `=`.
4. Если МосБиржа доступна, а соединение с `api.telegram.org` зависает
   (`urlopen error timed out`), значит Telegram блокируется на сети провайдера.
   Скрипт уже умеет автоматически повторить отправку через резервный IP
   Telegram Bot API `149.154.167.220` (тот же сертификат `api.telegram.org`).
   Резервный IP можно переопределить переменной `TELEGRAM_API_FALLBACK_IP` в
   `/etc/moex-report.env` или отключить пустым значением. Если недоступны оба
   адреса, нужен VPS вне РФ или прокси-релей.
5. Проверить сеть VPS до API:

   ```bash
   curl -sS -m 15 -o /dev/null -w 'MOEX: %{http_code}\n' 'https://iss.moex.com/iss/index.json'
   curl -sS -m 15 -o /dev/null -w 'Telegram: %{http_code}\n' 'https://api.telegram.org'
   ```

   Если запросы не проходят, проверьте firewall VPS у провайдера или смените
   регион/провайдера.

## Что и где установлено

| Что | Где |
|---|---|
| Скрипт отчёта | `/opt/moex-report/moex_report.py` |
| Лог скрипта | `/opt/moex-report/moex_report.log` |
| Токен и CHAT_ID | `/etc/moex-report.env` (root, права 600) |
| Описание сервиса | `/etc/systemd/system/moex-report.service` |
| Расписание | `/etc/systemd/system/moex-report.timer` |
| Журнал запусков | `journalctl -u moex-report.service` |

Таймер задан как `OnCalendar=Mon..Fri ... Europe/Moscow`: будни по Москве,
суббота и воскресенье пропускаются. Часовой пояс VPS менять не нужно. Скрипт
тоже явно считает дату по Москве (UTC+3), а не по часам сервера. Сервис
работает от непривилегированного системного пользователя `moex`, запускается
по одному разу и завершается; постоянный процесс не нужен.

Если VPS был выключен в момент расписания, пропущенный запуск не выполняется.
Чтобы досылать отчёт после перезагрузки, добавьте в секцию `[Timer]` строку
`Persistent=true` в `/etc/systemd/system/moex-report.timer` и выполните
`sudo systemctl daemon-reload && sudo systemctl restart moex-report.timer`.

## Обновление скрипта или настроек

- **Через Git (рекомендуется).** Если проект хранится в git-репозитории, на
  сервере один раз клонируйте его в `/opt/moex-report-src`, а дальше обновляйте
  одной командой:

  ```bash
  cd /opt/moex-report-src
  bash update.sh
  ```

  Скрипт `update.sh` выполнит `git pull --ff-only` и запустит `install.sh`.
  Установщик обновит файлы в `/opt/moex-report`, не тронет токен в
  `/etc/moex-report.env` и сделает тестовый запуск. На компьютере изменения
  отправляются обычным `git add`, `git commit`, `git push`. В репозиторий не
  попадают секреты и логи — за это отвечает `.gitignore`.

  Быстрая первоначальная настройка (GitHub, приватный репозиторий):

  1. Создайте на GitHub пустой приватный репозиторий, например `moex-report`.
  2. На компьютере в папке `vps-deploy` (локальный git уже инициализирован):

     ```powershell
     git remote add origin https://github.com/ВАШ_ЛОГИН/moex-report.git
     git push -u origin main
     ```

     Git Credential Manager откроет браузер для входа в GitHub.
  3. На VPS установите git и создайте ключ для чтения репозитория:

     ```bash
     apt-get update && apt-get install -y git
     ssh-keygen -t ed25519 -C "moex-vps" -f /root/.ssh/moex_deploy -N ""
     cat /root/.ssh/moex_deploy.pub
     ```

     Скопируйте выведенный публичный ключ в GitHub:
     **репозиторий → Settings → Deploy keys → Add deploy key**. Права на запись
     давать не нужно.
  4. Пропишите ключ для github.com и склонируйте репозиторий на VPS:

     ```bash
     cat >> /root/.ssh/config <<'EOF'
     Host github.com
         HostName github.com
         User git
         IdentityFile /root/.ssh/moex_deploy
         IdentitiesOnly yes
     EOF
     chmod 600 /root/.ssh/config
     ssh -T git@github.com
     git clone git@github.com:ВАШ_ЛОГИН/moex-report.git /opt/moex-report-src
     cd /opt/moex-report-src
     bash install.sh
     ```

- Заменить только файл скрипта: скопируйте новую версию на VPS и установите её:

  ```bash
  sudo install -o root -g moex -m 640 /tmp/moex_report.py /opt/moex-report/moex_report.py
  ```

- Сменить токен/CHAT_ID: отредактируйте `/etc/moex-report.env`, затем
  `sudo systemctl start moex-report.service` для проверки.
- Установить комплект заново поверх старого: запустите `sudo bash install.sh` из
  папки комплекта — существующий `/etc/moex-report.env` не перезаписывается.

## Полное удаление

```bash
sudo systemctl disable --now moex-report.timer
sudo rm -f /etc/systemd/system/moex-report.service /etc/systemd/system/moex-report.timer
sudo systemctl daemon-reload
sudo rm -f /etc/moex-report.env
sudo rm -rf /opt/moex-report
sudo userdel moex 2>/dev/null || true
sudo groupdel moex 2>/dev/null || true
```

## Состав комплекта

- `moex_report.py` — обновлённый скрипт отчёта;
- `install.sh` — установщик для Ubuntu/Debian;
- `certs/` — официальные сертификаты НУЦ Минцифры для доступа к `iss.moex.com`;
- `moex-report.service` — описание systemd-сервиса;
- `moex-report.timer` — расписание 12:00 и 19:00 МСК только в будни (пн–пт);
- `moex-report.env.example` — образец файла с секретами (не для реального токена);
- `diagnose_network.py` — диагностика DNS/TCP/HTTPS до МосБиржи и Telegram;
- `update.sh` — обновление из git-репозитория на VPS одной командой;
- `README.md` — эта инструкция.
