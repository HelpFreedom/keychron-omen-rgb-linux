#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Проверка, что всё установлено и переживёт перезагрузку.
#
# Ничего не меняет, только смотрит. Полезно запускать до и после перезагрузки.

ok()   { printf '  \033[32m+\033[0m %s\n' "$1"; }
bad()  { printf '  \033[31m-\033[0m %s\n' "$1"; FAILED=1; }
warn() { printf '  \033[33m?\033[0m %s\n' "$1"; }

FAILED=0
DIR=$(cd "$(dirname "$0")" && pwd)
COLORS=${KBD_COLORS:-${XDG_CACHE_HOME:-$HOME/.cache}/wal/colors.json}

# dkms и systemctl часто лежат в /usr/sbin, которого нет в PATH пользователя
DKMS=$(command -v dkms || echo /usr/sbin/dkms)

echo "=== Ноутбук HP OMEN: четыре зоны ==="

if [ -f /etc/modules-load.d/acpi_call.conf ]; then
    ok "модуль acpi_call прописан на загрузку при старте"
else
    bad "нет /etc/modules-load.d/acpi_call.conf -- после перезагрузки модуля не будет"
fi

if grep -q '^acpi_call ' /proc/modules 2>/dev/null; then
    ok "модуль acpi_call загружен сейчас"
else
    warn "модуль сейчас не загружен"
fi

if [ -x "$DKMS" ] && "$DKMS" status 2>/dev/null | grep -q '^acpi.call.*installed'; then
    ok "acpi_call собран через dkms -- переживёт обновление ядра"
elif [ -x "$DKMS" ]; then
    bad "acpi_call не собран в dkms: после обновления ядра модуль пропадёт"
else
    warn "dkms не найден, проверить не удалось"
fi

if [ -x "$DKMS" ] && "$DKMS" status 2>/dev/null | grep -q '^hp-omen-wmi'; then
    warn "в dkms числится hp-omen-wmi. Этот проект его не использует, а у него"
    warn "  AUTOINSTALL=yes и он подменяет системный hp-wmi. Убрать:"
    warn "  sudo dkms remove hp-omen-wmi/<версия> --all"
fi

if [ -f /etc/systemd/system/omen-keyboard-light.service ]; then
    ok "юнит сервиса установлен"
else
    bad "юнит не найден: sudo sh $DIR/install-omen.sh"
fi

case "$(systemctl is-enabled omen-keyboard-light.service 2>/dev/null)" in
    enabled) ok "сервис включён в автозапуск" ;;
    *)       bad "сервис НЕ включён: systemctl enable omen-keyboard-light" ;;
esac

case "$(systemctl is-active omen-keyboard-light.service 2>/dev/null)" in
    active) ok "сервис работает прямо сейчас" ;;
    *)      bad "сервис не работает: systemctl status omen-keyboard-light" ;;
esac

echo
echo "=== Keychron K3: раскраска клавиш ==="

if [ -f /etc/udev/rules.d/60-keychron-hidraw.rules ]; then
    ok "udev-правило на месте -- доступ к клавиатуре без root"
else
    bad "нет правила: sudo sh $DIR/install-keychron.sh"
fi

if [ -x "$DIR/wall-hook.sh" ]; then
    ok "wall-hook.sh на месте и исполняемый"
else
    bad "$DIR/wall-hook.sh отсутствует или без флага запуска"
fi

if grep -rqs 'wall-hook.sh' /etc/xdg ~/.config ~/.local/bin ~/bin 2>/dev/null; then
    ok "хук найден в каком-то из ваших скриптов"
else
    warn "не нашёл вызова wall-hook.sh в типичных местах."
    warn "  Проверьте, что он вписан в ваш скрипт смены обоев."
fi

found=
for dev in /sys/class/hidraw/hidraw*/device/uevent; do
    [ -e "$dev" ] || continue
    grep -q '^HID_ID=0003:000005AC:0000024F$' "$dev" 2>/dev/null && found=1
done
if [ -n "$found" ]; then
    ok "Keychron подключена по USB"
else
    warn "Keychron сейчас не на кабеле -- по Bluetooth ей управлять нельзя"
fi

echo
echo "=== Палитра ==="
if [ -f "$COLORS" ]; then
    ok "палитра pywal на месте: $COLORS"
else
    bad "нет файла палитры: $COLORS"
fi

echo
if [ "$FAILED" = 1 ]; then
    echo "Есть замечания -- смотрите строки со знаком минус."
    exit 1
fi
echo "Всё на месте: конструкция переживёт перезагрузку."
echo
echo "Единственное, что может потребовать вашего участия -- выключатель"
echo "подсветки ноутбука (обычно Fn+F4). Прошивка держит его отдельно,"
echo "программно он недоступен."
