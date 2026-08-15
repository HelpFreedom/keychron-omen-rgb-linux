#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Подсветка внешней клавиатуры Keychron вслед за обоями.
#
# Вызывать из скрипта смены обоев после того, как pywal обновил свою палитру.
# Например, в конце цикла рядом с вызовами тем для Telegram и браузера:
#
#     sh /путь/к/проекту/wall-hook.sh
#
# Клавиатура управляется только по USB-кабелю: по Bluetooth у неё нет канала
# управления (см. docs/research-keychron.md). Поэтому её отсутствие -- это
# норма, а не ошибка: скрипт молча выходит и не роняет ваш конвейер.
#
# Настройки задаются переменными окружения, значения ниже -- по умолчанию.

# Каталог проекта определяем от самого скрипта, чтобы не прошивать путь.
DIR=$(cd "$(dirname "$0")" && pwd)

KBD_MODE=${KBD_MODE:-scatter}          # scatter | glow
KBD_EFFECT=${KBD_EFFECT:-sparkle}      # эффект для режима glow
KBD_BRIGHTNESS=${KBD_BRIGHTNESS:-15}   # 0..15
KBD_SATURATION=${KBD_SATURATION:-0.9}  # 0..1, ниже 0.7 цвета блёкнут
KBD_COLORS=${KBD_COLORS:-${XDG_CACHE_HOME:-$HOME/.cache}/wal/colors.json}
KBD_PYTHON=${KBD_PYTHON:-python3}

# Есть ли клавиатура на USB. Смотрим sysfs, чтобы зря не поднимать python.
# 0003 -- шина USB, 05AC:024F -- как представляется Keychron в стоковой прошивке.
found=
for dev in /sys/class/hidraw/hidraw*/device/uevent; do
    [ -e "$dev" ] || continue
    if grep -q '^HID_ID=0003:000005AC:0000024F$' "$dev" 2>/dev/null; then
        found=1
        break
    fi
done

if [ -z "$found" ]; then
    echo "wall-hook: клавиатура Keychron не подключена по USB, пропускаю"
    exit 0
fi

exec "$KBD_PYTHON" "$DIR/kbdlight.py" --prefer usb wallpaper \
    --mode "$KBD_MODE" \
    --effect "$KBD_EFFECT" \
    --brightness "$KBD_BRIGHTNESS" \
    --saturation "$KBD_SATURATION" \
    --colors-json "$KBD_COLORS"
