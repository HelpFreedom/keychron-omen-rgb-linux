#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Разведка подсветки встроенной клавиатуры ноутбука HP OMEN.

Только чтение: ничего не загружает, не пишет и не меняет. Часть сведений
лежит в файлах, доступных лишь root (BMOF и таблицы ACPI), поэтому запускать
имеет смысл через sudo -- без него скрипт просто пропустит эти разделы.

Что выясняем:
  - модель и версия прошивки;
  - есть ли у ядра интерфейс подсветки клавиатуры (его тут нет по умолчанию);
  - какие WMI-устройства объявлены и кто из драйверов их занял;
  - упоминаются ли в прошивке методы, связанные с зонами и цветом;
  - что уже установлено в системе из сторонних модулей.
"""

import glob
import os
import re
import shutil
import sys

HP_BIOS_GUID = '5FB7F034-2C63-45E9-BE91-3D44E2C707E4'
BMOF_GUID = '05901221-D566-11D1-B2F0-00A0C9062910'

LIGHT_WORDS = re.compile(r'(?i)zone|rgb|backlight|keyboard|colou?r|led|light|anim')


def section(title):
    print()
    print('=' * 72)
    print(title)
    print('=' * 72)


def read_text(path, default=''):
    try:
        with open(path) as handle:
            return handle.read().strip()
    except OSError:
        return default


def dmi():
    section('Модель')
    fields = ('sys_vendor', 'product_name', 'product_family', 'product_sku',
              'board_name', 'bios_version', 'bios_date')
    for field in fields:
        value = read_text(f'/sys/class/dmi/id/{field}', '—')
        print(f'  {field:<16} {value}')


def kernel_leds():
    section('Что ядро отдаёт как светодиоды')
    leds = sorted(os.path.basename(p) for p in glob.glob('/sys/class/leds/*'))
    if not leds:
        print('  ничего')
        return
    for led in leds:
        mark = '   <-- подсветка клавиатуры' if 'kbd' in led or 'backlight' in led else ''
        print(f'  {led}{mark}')
    if not any('kbd' in l or 'backlight' in l for l in leds):
        print()
        print('  Интерфейса подсветки клавиатуры нет. Штатный hp-wmi его для этой')
        print('  модели не создаёт -- нужен сторонний модуль.')


def wmi_devices():
    section('WMI-устройства и их драйверы')
    for path in sorted(glob.glob('/sys/bus/wmi/devices/*')):
        guid = os.path.basename(path)
        driver = os.path.realpath(os.path.join(path, 'driver'))
        driver = os.path.basename(driver) if os.path.exists(
            os.path.join(path, 'driver')) else '—'
        note = ''
        if guid.upper() == HP_BIOS_GUID:
            note = '   <-- интерфейс OMEN, через него идёт управление подсветкой'
        elif guid.upper() == BMOF_GUID:
            note = '   <-- описание методов прошивки'
        print(f'  {guid}  {driver:<10}{note}')


def bmof():
    section('Методы, объявленные прошивкой (BMOF)')
    path = f'/sys/bus/wmi/devices/{BMOF_GUID}/bmof'
    try:
        with open(path, 'rb') as handle:
            data = handle.read()
    except PermissionError:
        print('  нет прав. Запустите через sudo, чтобы увидеть этот раздел.')
        return
    except OSError as exc:
        print(f'  недоступно: {exc}')
        return

    print(f'  размер: {len(data)} байт, сигнатура: {data[:4]!r}')
    names = set()
    for encoding in ('utf-16-le', 'latin-1'):
        text = data.decode(encoding, errors='ignore')
        names |= set(re.findall(r'[A-Za-z_][A-Za-z0-9_]{3,}', text))
    hits = sorted(n for n in names if LIGHT_WORDS.search(n))
    if hits:
        print('  имена, связанные с подсветкой:')
        for name in hits[:40]:
            print(f'    {name}')
    else:
        print('  явных имён про подсветку не видно.')
        print('  Это нормально: BMOF обычно сжат, и без bmfdec строки не читаются.')


def dsdt(data=None):
    section('Таблица ACPI: имена методов')
    if data is None:
        path = '/sys/firmware/acpi/tables/DSDT'
        try:
            with open(path, 'rb') as handle:
                data = handle.read()
        except PermissionError:
            print('  нет прав. Запустите через sudo либо положите рядом DSDT.aml.')
            return
        except OSError as exc:
            print(f'  недоступно: {exc}')
            return

    print(f'  размер: {len(data)} байт')
    # Имена в ACPI -- ровно четыре символа из [A-Z0-9_]
    names = sorted({n.decode() for n in set(re.findall(rb'[A-Z_][A-Z0-9_]{3}', data))})
    wanted = [n for n in names if re.search(r'(?i)ZON|RGB|LED|KBB|KBD|LIGH|LGH|BKL', n)]
    print(f'  всего имён: {len(names)}, похожих на подсветку: {len(wanted)}')
    for name in wanted[:40]:
        print(f'    {name}')
    for method in ('WMAA', 'WMBA', 'WMBB', 'WMBC'):
        count = data.count(method.encode())
        if count:
            print(f'  метод {method}: встречается {count} раз')


def guid_to_bytes(text):
    """
    GUID в двоичном виде, как он лежит в таблице _WDG.

    Первые три поля пишутся с обратным порядком байт, последние восемь --
    как есть. Ошибиться тут легко, поэтому порядок задан явно.
    """
    parts = text.split('-')
    first = bytes.fromhex(parts[0])[::-1]
    second = bytes.fromhex(parts[1])[::-1]
    third = bytes.fromhex(parts[2])[::-1]
    rest = bytes.fromhex(parts[3] + parts[4])
    return first + second + third + rest


def wdg(data=None):
    """
    Разобрать записи _WDG: какой GUID каким ACPI-методом обслуживается.

    Каждая запись -- 20 байт: 16 байт GUID, 2 байта идентификатора объекта,
    счётчик экземпляров и флаги. Для методов имя получается как "WM" плюс
    два символа идентификатора.
    """
    section('Таблица _WDG: GUID -> метод ACPI')
    if data is None:
        try:
            with open('/sys/firmware/acpi/tables/DSDT', 'rb') as handle:
                data = handle.read()
        except OSError as exc:
            print(f'  недоступно: {exc}')
            return

    target = guid_to_bytes(HP_BIOS_GUID)
    found = False
    for guid_text in (HP_BIOS_GUID,):
        blob = guid_to_bytes(guid_text)
        offset = data.find(blob)
        while offset >= 0:
            entry = data[offset:offset + 20]
            if len(entry) == 20:
                object_id = entry[16:18]
                instances = entry[18]
                flags = entry[19]
                readable = object_id.decode('latin-1')
                kinds = []
                if flags & 0x02:
                    kinds.append('метод')
                if flags & 0x08:
                    kinds.append('событие')
                if flags & 0x04:
                    kinds.append('строка')
                if flags & 0x01:
                    kinds.append('дорогой вызов')
                name = ('WM' + readable) if flags & 0x02 else readable
                print(f'  {guid_text}')
                print(f'    смещение в таблице: 0x{offset:x}')
                print(f'    объект: {readable!r} -> метод {name}')
                print(f'    экземпляров: {instances}, флаги: 0x{flags:02x} '
                      f'({", ".join(kinds) or "нет"})')
                found = True
            offset = data.find(blob, offset + 1)

    if not found:
        print(f'  GUID {HP_BIOS_GUID} в таблице не найден.')
        print('  Это означало бы, что интерфейс OMEN прошивкой не объявлен.')


def modules():
    section('Модули и сторонние драйверы')
    lsmod = read_text('/proc/modules')
    loaded = {line.split()[0] for line in lsmod.splitlines() if line}
    for name in ('hp_wmi', 'wmi', 'wmi_bmof', 'omen_rgb_keyboard', 'hp_omen_wmi'):
        print(f'  {name:<20} {"загружен" if name in loaded else "нет"}')

    print()
    for path in sorted(glob.glob('/usr/src/*omen*')) + sorted(glob.glob('/usr/src/*hp*')):
        print(f'  исходники: {path}')

    print()
    # dkms обычно лежит в /usr/sbin, которого нет в PATH обычного пользователя
    extra_paths = ['/usr/sbin', '/sbin']
    search_path = os.pathsep.join([os.environ.get('PATH', '')] + extra_paths)
    for tool in ('dkms', 'make', 'gcc'):
        found = shutil.which(tool, path=search_path)
        print(f'  {tool:<20} {found or "НЕ УСТАНОВЛЕН"}')

    headers = f'/lib/modules/{os.uname().release}/build'
    print(f'  заголовки ядра      {"есть" if os.path.exists(headers) else "НЕТ"} '
          f'({headers})')


def main():
    if os.geteuid() != 0:
        print('Запущено без root: разделы BMOF и ACPI будут пропущены.')
        print('Для полной картины: sudo python3 omen-probe.py')
    # Если рядом лежит копия таблицы, работаем с ней -- root тогда не нужен.
    local_copy = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'DSDT.aml')
    table = None
    if os.path.exists(local_copy):
        with open(local_copy, 'rb') as handle:
            table = handle.read()
        print(f'Использую копию таблицы: {local_copy} ({len(table)} байт)')

    dmi()
    kernel_leds()
    wmi_devices()
    bmof()
    dsdt(table)
    wdg(table)
    modules()
    print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
