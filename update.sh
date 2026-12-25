#!/usr/bin/env bash
# Обновление установленного отчёта из git-репозитория на VPS.
# Запуск: bash update.sh (из папки репозитория, например /opt/moex-report-src).
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_DIR"

if [[ ! -d .git ]]; then
  echo "ОШИБКА: папка $REPO_DIR не является git-репозиторием." >&2
  exit 1
fi

echo "==> Забираю обновления из git..."
git pull --ff-only

echo "==> Устанавливаю обновлённую версию..."
exec bash "$REPO_DIR/install.sh"
