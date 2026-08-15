#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Установка подсветки встроенной клавиатуры HP OMEN как системного сервиса.
#
# Запускать один раз через sudo. После этого sudo больше не понадобится:
# сервис работает от root сам и красит клавиатуру по палитре обоев.
#
# Почему сервис, а не права на /proc/acpi/call: через этот файл вызывается
# ЛЮБОЙ метод ACPI, так что доступ к нему равносилен правам root мимо sudo.
# Сервис же умеет ровно одно -- читать палитру и красить клавиатуру.
#
# Настройки можно переопределить переменными окружения, например:
#   sudo FPS=15 MIN_TIME=1 MAX_TIME=4 sh install-omen.sh
#
# Удалить всё обратно:
#   sudo systemctl disable --now omen-keyboard-light.service
#   sudo rm /etc/systemd/system/omen-keyboard-light.service
#   sudo rm /etc/modules-load.d/acpi_call.conf
#   sudo systemctl daemon-reload

set -e

DIR=$(cd "$(dirname "$0")" && pwd)
UNIT=omen-keyboard-light.service
TEMPLATE="$DIR/systemd/$UNIT.in"

MODE=${MODE:-random}
FPS=${FPS:-10}
MIN_TIME=${MIN_TIME:-3}
MAX_TIME=${MAX_TIME:-8}
BRIGHTNESS=${BRIGHTNESS:-100}

if [ "$(id -u)" -ne 0 ]; then
    echo "Нужен root: sudo sh $0" >&2
    exit 1
fi

# Сервис системный, но палитру читает из домашнего каталога того, кто ставит.
TARGET_USER=${SUDO_USER:-root}
TARGET_HOME=$(getent passwd "$TARGET_USER" | cut -d: -f6)
if [ -z "$TARGET_HOME" ]; then
    echo "Не удалось определить домашний каталог пользователя $TARGET_USER" >&2
    exit 1
fi
COLORS_JSON=${COLORS_JSON:-$TARGET_HOME/.cache/wal/colors.json}

PYTHON=$(command -v python3 || true)
MODPROBE=$(command -v modprobe || echo /sbin/modprobe)
if [ -z "$PYTHON" ]; then
    echo "python3 не найден" >&2
    exit 1
fi

echo "Пользователь: $TARGET_USER"
echo "Палитра:      $COLORS_JSON"
echo "Проект:       $DIR"
echo

echo "1. Модуль acpi_call"
if ! "$MODPROBE" acpi_call 2>/dev/null; then
    echo "   не загрузился. Поставьте пакет acpi-call-dkms:" >&2
    echo "     Debian/Ubuntu: apt-get install acpi-call-dkms" >&2
    echo "     Arch:          pacman -S acpi_call-dkms" >&2
    echo "     Fedora:        dnf install acpi_call-kmod" >&2
    exit 1
fi
echo "   загружен"

echo "2. Загрузка модуля при старте системы"
mkdir -p /etc/modules-load.d
echo acpi_call > /etc/modules-load.d/acpi_call.conf
echo "   /etc/modules-load.d/acpi_call.conf"

echo "3. Опрос прошивки: есть ли четырёхзонная подсветка"
if ! "$PYTHON" "$DIR/omenlight.py" caps >/dev/null 2>&1; then
    echo "   прошивка не подтвердила четырёхзонную подсветку." >&2
    echo "   Проверьте вручную: sudo python3 $DIR/omenlight.py caps" >&2
    echo "   Если там сказано, что зон нет -- ваша модель не поддерживается." >&2
    exit 1
fi
echo "   подтверждено"

echo "4. Сборка и установка юнита"
sed -e "s|@PROJECT_DIR@|$DIR|g" \
    -e "s|@COLORS_JSON@|$COLORS_JSON|g" \
    -e "s|@PYTHON@|$PYTHON|g" \
    -e "s|@MODPROBE@|$MODPROBE|g" \
    -e "s|@MODE@|$MODE|g" \
    -e "s|@FPS@|$FPS|g" \
    -e "s|@MIN_TIME@|$MIN_TIME|g" \
    -e "s|@MAX_TIME@|$MAX_TIME|g" \
    -e "s|@BRIGHTNESS@|$BRIGHTNESS|g" \
    "$TEMPLATE" > /etc/systemd/system/$UNIT

systemctl daemon-reload
systemctl enable --now $UNIT
echo "   $UNIT установлен и запущен"

echo
echo "Готово. Состояние:"
systemctl --no-pager --lines=5 status $UNIT || true

echo
echo "Если подсветка не горит -- включите её клавишей на самой клавиатуре"
echo "(на OMEN это обычно Fn+F4). Это отдельный аппаратный выключатель,"
echo "программно он не управляется."
