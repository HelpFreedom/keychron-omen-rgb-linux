#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Установка доступа к внешней клавиатуре Keychron.
#
# Ставит udev-правило, чтобы hidraw-нода клавиатуры была доступна вашему
# пользователю без root. Больше ничего не делает: сама подсветка задаётся
# скриптом kbdlight.py, а в конвейер обоев его подключает wall-hook.sh.
#
# Удалить обратно:
#   sudo rm /etc/udev/rules.d/60-keychron-hidraw.rules
#   sudo udevadm control --reload-rules

set -e

DIR=$(cd "$(dirname "$0")" && pwd)
RULE=60-keychron-hidraw.rules

if [ "$(id -u)" -ne 0 ]; then
    echo "Нужен root: sudo sh $0" >&2
    exit 1
fi

TARGET_USER=${SUDO_USER:-root}

echo "1. Ставлю udev-правило"
cp "$DIR/udev/$RULE" /etc/udev/rules.d/$RULE
udevadm control --reload-rules
udevadm trigger --subsystem-match=hidraw
echo "   /etc/udev/rules.d/$RULE"

echo "2. Проверяю группу plugdev у пользователя $TARGET_USER"
if id -nG "$TARGET_USER" 2>/dev/null | tr ' ' '\n' | grep -qx plugdev; then
    echo "   уже состоит"
else
    echo "   НЕ состоит. Добавьте и перезайдите в систему:"
    echo "     sudo usermod -aG plugdev $TARGET_USER"
fi

echo
echo "3. Проверка"
found=
for dev in /sys/class/hidraw/hidraw*/device/uevent; do
    [ -e "$dev" ] || continue
    grep -q '^HID_ID=0003:000005AC:0000024F$' "$dev" 2>/dev/null && found=1
done
if [ -n "$found" ]; then
    echo "   клавиатура подключена по USB"
    python3 "$DIR/kbdlight.py" status || true
else
    echo "   клавиатура сейчас не на кабеле."
    echo "   Управление возможно ТОЛЬКО по USB: по Bluetooth у неё нет канала"
    echo "   управления. Переключите тумблер на торце в положение Cable."
fi

echo
echo "Дальше подключите хук к своему скрипту смены обоев -- строкой"
echo "  sh $DIR/wall-hook.sh"
echo "после того, как отработает pywal. Подробности в README."
