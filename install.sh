#!/usr/bin/env bash
# Установка отчёта МосБиржи на VPS с Ubuntu/Debian и systemd.
# Запуск: sudo bash install.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="/opt/moex-report"
ENV_FILE="/etc/moex-report.env"
SERVICE_NAME="moex-report.service"
TIMER_NAME="moex-report.timer"
DEFAULT_CHAT_ID="291793936"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "ОШИБКА: запустите установщик от root: sudo bash $0" >&2
  exit 1
fi

if ! command -v systemctl >/dev/null 2>&1 || [[ ! -d /run/systemd/system ]]; then
  echo "ОШИБКА: не найден работающий systemd. Нужен обычный VPS с Ubuntu/Debian." >&2
  exit 1
fi

if ! command -v apt-get >/dev/null 2>&1; then
  echo "ОШИБКА: поддерживаются Ubuntu/Debian (пакетный менеджер apt)." >&2
  exit 1
fi

echo "==> Устанавливаю Python 3..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 ca-certificates tzdata >/dev/null

if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'; then
  echo "ОШИБКА: нужен Python 3.9 или новее, установлен: $(python3 --version)" >&2
  exit 1
fi

# iss.moex.com использует TLS-сертификат НУЦ Минцифры. В стандартном наборе
# доверенных сертификатов Ubuntu его нет, поэтому Python не может проверить
# цепочку. Ставим официальные корневой и выпускающий сертификаты в системное
# хранилище. Сверяем SHA-256 файлов с эталонными значениями.
CA_SOURCE_DIR="$SCRIPT_DIR/certs"
CA_SYSTEM_DIR="/usr/local/share/ca-certificates"
verify_ca_file() {
  local file="$1" expected="$2" actual
  if [[ ! -f "$file" ]]; then
    echo "ОШИБКА: не найден файл сертификата $file. Комплект загружен не полностью." >&2
    exit 1
  fi
  actual="$(sha256sum "$file")"
  actual="${actual%% *}"
  if [[ "$actual" != "$expected" ]]; then
    echo "ОШИБКА: файл сертификата $file повреждён или подменён." >&2
    exit 1
  fi
}
ROOT_CA_FILE="russian_trusted_root_ca_pem.crt"
SUB_CA_FILE="russian_trusted_sub_ca_pem.crt"
verify_ca_file "$CA_SOURCE_DIR/$ROOT_CA_FILE" "0819977502d9aed2234830f6ffb91f82f401d3674c6e51dd19e16d8b3dbf0eb4"
verify_ca_file "$CA_SOURCE_DIR/$SUB_CA_FILE" "a97bea1a5b8f4fc386016b3e13d9eb63544cf4fd82985ad80741bdb5a08cb5c5"
echo "==> Устанавливаю российские доверенные сертификаты (нужны для iss.moex.com)..."
install -d -o root -g root -m 755 "$CA_SYSTEM_DIR"
install -o root -g root -m 644 "$CA_SOURCE_DIR/$ROOT_CA_FILE" "$CA_SYSTEM_DIR/$ROOT_CA_FILE"
install -o root -g root -m 644 "$CA_SOURCE_DIR/$SUB_CA_FILE" "$CA_SYSTEM_DIR/$SUB_CA_FILE"
update-ca-certificates

if ! getent group moex >/dev/null; then
  groupadd --system moex
fi
if ! id -u moex >/dev/null 2>&1; then
  useradd --system --gid moex --home-dir "$APP_DIR" --no-create-home \
    --shell /usr/sbin/nologin moex
fi

install -d -o moex -g moex -m 750 "$APP_DIR"
install -o root -g moex -m 640 "$SCRIPT_DIR/moex_report.py" "$APP_DIR/moex_report.py"
install -o root -g moex -m 640 "$SCRIPT_DIR/README.md" "$APP_DIR/README.md"

if [[ -f "$ENV_FILE" ]]; then
  echo "==> Файл $ENV_FILE уже существует — оставляю его без изменений."
else
  echo
  echo "Нужны новые данные бота."
  echo "Токен: @BotFather -> /revoke -> выбрать бота -> новый токен."
  echo
  TELEGRAM_TOKEN="${TELEGRAM_TOKEN:-}"
  CHAT_ID="${CHAT_ID:-}"
  if [[ -z "$TELEGRAM_TOKEN" ]]; then
    read -rsp "Вставьте НОВЫЙ токен бота (ввод не отображается): " TELEGRAM_TOKEN
    echo
  fi
  if [[ -z "$CHAT_ID" ]]; then
    read -rp "CHAT_ID [$DEFAULT_CHAT_ID]: " CHAT_ID
    CHAT_ID="${CHAT_ID:-$DEFAULT_CHAT_ID}"
  fi
  TELEGRAM_TOKEN="${TELEGRAM_TOKEN//[[:space:]]/}"
  CHAT_ID="${CHAT_ID//[[:space:]]/}"
  if [[ ! "$TELEGRAM_TOKEN" =~ ^[0-9]+:[A-Za-z0-9_-]+$ ]]; then
    echo "ОШИБКА: токен выглядит некорректно. Скопируйте его из @BotFather целиком." >&2
    exit 1
  fi
  if [[ ! "$CHAT_ID" =~ ^-?[0-9]+$ ]]; then
    echo "ОШИБКА: CHAT_ID должен быть числом (для групп он может быть отрицательным)." >&2
    exit 1
  fi
  (
    umask 077
    printf 'TELEGRAM_TOKEN=%s\nCHAT_ID=%s\n' "$TELEGRAM_TOKEN" "$CHAT_ID" > "$ENV_FILE"
  )
  chown root:root "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  echo "==> Создан $ENV_FILE (права 600, только для root)."
fi

install -o root -g root -m 644 "$SCRIPT_DIR/$SERVICE_NAME" "/etc/systemd/system/$SERVICE_NAME"
install -o root -g root -m 644 "$SCRIPT_DIR/$TIMER_NAME" "/etc/systemd/system/$TIMER_NAME"

systemctl daemon-reload
systemctl enable --now "$TIMER_NAME" >/dev/null
systemctl reset-failed "$SERVICE_NAME" >/dev/null 2>&1 || true

echo "==> Тестовый запуск (отчёт придёт в Telegram)..."
if ! systemctl start "$SERVICE_NAME"; then
  echo >&2
  echo "ОШИБКА: тестовый запуск не удался. Последние строки журнала:" >&2
  journalctl -u "$SERVICE_NAME" -n 30 --no-pager -o cat >&2 || true
  echo >&2
  echo "Проверьте токен в $ENV_FILE и повторите: systemctl start $SERVICE_NAME" >&2
  exit 1
fi

echo
echo "ГОТОВО. Таймер включён: 12:00 и 19:00 по Москве, только в будни (пн–пт)."
echo "Тестовый отчёт отправлен — проверьте Telegram."
echo
systemctl list-timers "$TIMER_NAME" --no-pager || true
echo
echo "Журнал:   journalctl -u $SERVICE_NAME -n 50 --no-pager"
echo "Лог:      $APP_DIR/moex_report.log"
echo "Настройки: $ENV_FILE"
