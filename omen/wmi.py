# SPDX-License-Identifier: GPL-3.0-or-later
"""
Интерфейс HP OMEN WMI: четырёхзонная подсветка встроенной клавиатуры.

Всё, что здесь закодировано, вычитано из таблицы ACPI самого ноутбука
(см. omen-notes.md), а не взято на веру из чужого драйвера.

Точка входа -- метод \\_SB.WMID.WMAA(экземпляр, id_метода, буфер).
Формат буфера задан методом HWMC:

    0x00  DWORD  сигнатура    0x55434553
    0x04  DWORD  команда      0x00020009 для подсветки
    0x08  DWORD  тип команды
    0x0C  DWORD  размер данных
    0x10  ...    данные

id_метода задаёт размер ответа: 1->0, 2->4, 3->128, 4->1024, 5->4096 байт.

Ответ: байты 0-3 -- 'PASS' либо 'FAIL', 4-7 -- код возврата, дальше данные.
"""

import struct

from . import acpi_call

WMAA = '\\_SB.WMID.WMAA'

SIGNATURE = 0x55434553
PASS = 0x53534150
FAIL = 0x4C494146

COMMAND_BACKLIGHT = 0x00020009

# Типы команд группы 0x00020009 -- методы LM01..LM05 в таблице ACPI.
# Команд 0x06/0x07 (анимации) в этой прошивке нет: LM06 и LM07 -- заглушки.
CMD_CAPS = 0x01
CMD_COLOR_GET = 0x02
CMD_COLOR_SET = 0x03
CMD_BRIGHT_GET = 0x04
CMD_BRIGHT_SET = 0x05

STATE_SIZE = 128
ZONE_OFFSET = 25      # зоны занимают 12 байт по этому смещению
ZONE_COUNT = 4

RETURN_CODES = {
    0x00: 'успех',
    0x02: 'неверная сигнатура',
    0x03: 'неизвестная команда',
    0x04: 'неизвестный тип команды',
    0x05: 'размер данных не подошёл',
}


class WmiError(RuntimeError):
    pass


def encode_outsize(size):
    """id метода WMAA по нужному размеру ответа (логика HWMC)."""
    if size > 4096:
        raise ValueError('ответ больше 4096 байт не поддерживается')
    if size > 1024:
        return 5
    if size > 128:
        return 4
    if size > 4:
        return 3
    if size > 0:
        return 2
    return 1


def perform(command, command_type, data=b'', out_size=STATE_SIZE):
    """
    Выполнить запрос и вернуть блок данных из ответа.

    Ошибки прошивки поднимаются как WmiError с расшифровкой кода.
    """
    payload = bytes(data)
    request = struct.pack('<IIII', SIGNATURE, command, command_type,
                          len(payload)) + payload

    result = acpi_call.call(WMAA, 0, encode_outsize(out_size), request)

    if isinstance(result, int):
        raise WmiError(f'ожидался буфер, получено число 0x{result:x}')
    if len(result) < 8:
        raise WmiError(f'ответ короче заголовка: {len(result)} байт')

    signature, code = struct.unpack('<II', result[:8])
    if signature == FAIL:
        raise WmiError(
            f'прошивка вернула FAIL, код {code} '
            f'({RETURN_CODES.get(code, "неизвестный")})')
    if signature != PASS:
        raise WmiError(f'непонятная сигнатура ответа 0x{signature:08x}')
    if code != 0:
        raise WmiError(f'код возврата {code} '
                       f'({RETURN_CODES.get(code, "неизвестный")})')
    return result[8:]


def capabilities():
    """
    Опрос возможностей (LM01).

    В байте 0 младший бит -- поддержка четырёх зон; он выставлен, когда
    регистр KBT0 встроенного контроллера равен 0x02.
    """
    data = perform(COMMAND_BACKLIGHT, CMD_CAPS, b'\x00' * 4, out_size=4)
    if not data:
        raise WmiError('пустой ответ на опрос возможностей')
    first = data[0]
    return {
        'raw': data[:4],
        'four_zone': bool(first & 0x01),
        'code': first >> 1,
    }


def read_state():
    """
    Блок состояния подсветки (LM02).

    Возвращает (данные, сколько байт реально пришло). Чтение обрезается:
    у acpi_call буфер вывода 256 байт, а каждый байт печатается шестью
    символами, поэтому до нас доходит около 42 байт из 128. Зоны начинаются
    с 25-го байта, так что первые три зоны видны, четвёртая -- нет.
    """
    data = perform(COMMAND_BACKLIGHT, CMD_COLOR_GET, b'\x00' * STATE_SIZE)
    received = len(data)
    return bytearray(data[:STATE_SIZE].ljust(STATE_SIZE, b'\x00')), received


def zones_readable(received):
    """Сколько зон целиком поместилось в обрезанный ответ."""
    return max(0, min(ZONE_COUNT, (received - ZONE_OFFSET) // 3))


def zones_from_state(state):
    """Четыре цвета (r, g, b), разобранные из блока состояния."""
    zones = []
    for index in range(ZONE_COUNT):
        base = ZONE_OFFSET + index * 3
        zones.append((state[base], state[base + 1], state[base + 2]))
    return zones


def build_state(colors):
    """
    Собрать 128-байтный блок для записи цветов.

    Читать текущее состояние не нужно, и это не упрощение: метод LM03 в
    таблице ACPI берёт из входного буфера ровно байты 0x19..0x24 (25..36)
    и складывает их в 12-байтный LDAT, который затем уходит в LRGB и BRGB.
    Все прочие байты входа он не читает вовсе, так что нули в них
    безвредны -- и это кстати, потому что полностью прочитать состояние
    через acpi_call всё равно нельзя.
    """
    if len(colors) != ZONE_COUNT:
        raise ValueError(f'нужно ровно {ZONE_COUNT} цвета, получено {len(colors)}')

    state = bytearray(STATE_SIZE)
    for index, color in enumerate(colors):
        red, green, blue = color
        base = ZONE_OFFSET + index * 3
        state[base] = red & 0xFF
        state[base + 1] = green & 0xFF
        state[base + 2] = blue & 0xFF
    return state


def ensure_supported():
    """
    Убедиться, что прошивка сообщает о четырёхзонной подсветке.

    Проверка нужна не для нашей машины, а для чужой: на модели без зон та же
    команда 0x00020009 может означать что-то другое, и слепая запись туда --
    плохая идея. Результат кэшируется, чтобы не опрашивать на каждом кадре
    анимации.
    """
    global _supported
    if _supported is None:
        _supported = capabilities()['four_zone']
    if not _supported:
        raise WmiError(
            'прошивка не сообщает о четырёхзонной подсветке. '
            'Похоже, эта модель не поддерживается -- запись отменена.')


_supported = None


def write_zones(colors, check=True):
    """Записать цвета четырёх зон (LM03)."""
    if check:
        ensure_supported()
    state = build_state(colors)
    perform(COMMAND_BACKLIGHT, CMD_COLOR_SET, bytes(state))
    return state


def read_brightness():
    """Яркость подсветки (LM04)."""
    data = perform(COMMAND_BACKLIGHT, CMD_BRIGHT_GET, b'\x00' * 4, out_size=4)
    return data[0] if data else None


def write_brightness(value, check=True):
    """Задать яркость (LM05). Диапазон 0..100."""
    if check:
        ensure_supported()
    payload = bytes([value & 0xFF]) + b'\x00' * 3
    perform(COMMAND_BACKLIGHT, CMD_BRIGHT_SET, payload, out_size=4)
