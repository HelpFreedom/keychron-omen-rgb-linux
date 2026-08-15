# SPDX-License-Identifier: GPL-3.0-or-later
"""
Вызов методов ACPI через модуль acpi_call.

Модуль создаёт /proc/acpi/call: в него пишут строку вызова, из него читают
результат. Нужен root -- права на файле 0660 root:root.

Почему именно так, а не свой модуль ядра: acpi_call ничего не подменяет.
Штатный hp_wmi со всеми горячими клавишами остаётся на месте, а откат -- это
`rmmod acpi_call`. Альтернативы требовали заменить системный драйвер
экспериментальной сборкой либо отключить hp_wmi целиком.
"""

import os
import re

CALL_PATH = '/proc/acpi/call'


class AcpiCallError(RuntimeError):
    pass


def available():
    return os.path.exists(CALL_PATH)


def encode_arg(value):
    """
    Аргумент в синтаксисе acpi_call.

    Целые пишутся как 0x..., буферы -- буквой b и шестнадцатеричными байтами.
    """
    if isinstance(value, int):
        return f'0x{value:x}'
    if isinstance(value, (bytes, bytearray)):
        return 'b' + bytes(value).hex()
    raise TypeError(f'нечем закодировать аргумент типа {type(value).__name__}')


def parse_result(text):
    """
    Разобрать то, что вернул acpi_call.

    Возможные виды ответа: `Error: ...`, целое `0x1234`, буфер
    `{0x01, 0x02, ...}` либо `[1, 2, ...]`. Возвращает int или bytes.
    """
    text = text.strip().strip('\x00').strip()
    if not text:
        raise AcpiCallError('пустой ответ: вызов не выполнился')
    if text.lower().startswith('error'):
        raise AcpiCallError(text)

    if text.startswith('{'):
        # Ответ может быть обрезан: у acpi_call буфер вывода 256 байт, а байт
        # печатается как ", 0x%02x" -- шесть символов, то есть не более
        # 42 байт. Закрывающей скобки тогда нет, и разбирать надо то, что есть.
        body = text[1:]
        if body.endswith('}'):
            body = body[:-1]
        parts = [p.strip() for p in body.split(',')]
        out = bytearray()
        for part in parts:
            if not part:
                continue
            try:
                out.append(int(part, 0))
            except ValueError:
                break        # оборванный последний токен
        return bytes(out)

    if text.startswith('[') and text.endswith(']'):
        body = text[1:-1].strip()
        return bytes(int(p, 0) for p in body.split(',') if p.strip())

    try:
        return int(text, 0)
    except ValueError:
        raise AcpiCallError(f'непонятный ответ: {text!r}') from None


def call(method, *args):
    """
    Вызвать метод ACPI. Возвращает int либо bytes.

    Пишем и читаем один и тот же файл: acpi_call выполняет вызов на запись,
    а результат отдаёт при следующем чтении.
    """
    if not available():
        raise AcpiCallError(
            f'{CALL_PATH} не найден. Модуль не загружен: sudo modprobe acpi_call')

    line = ' '.join([method] + [encode_arg(a) for a in args])
    try:
        with open(CALL_PATH, 'w') as handle:
            handle.write(line)
    except PermissionError:
        raise AcpiCallError(
            f'нет прав на запись в {CALL_PATH}. Нужен root.') from None
    except OSError as exc:
        raise AcpiCallError(f'не удалось выполнить вызов: {exc}') from None

    try:
        with open(CALL_PATH) as handle:
            raw = handle.read()
    except OSError as exc:
        raise AcpiCallError(f'не удалось прочитать результат: {exc}') from None

    return parse_result(raw)
