# SPDX-License-Identifier: GPL-3.0-or-later
"""
Управление подсветкой Keychron K3 v2 (K3E3) из Linux.

Протокол портирован из OpenRGB (GPL-2.0-or-later) и подтверждён только для
USB-подключения. Работа по Bluetooth -- предмет исследования, см. probe.py
и notes.md.
"""

from .device import KeyboardNotFound, find_keyboard, find_keyboards
from .hidraw import HidrawDevice, HidrawError, hexdump

__all__ = [
    'KeyboardNotFound',
    'find_keyboard',
    'find_keyboards',
    'HidrawDevice',
    'HidrawError',
    'hexdump',
]
