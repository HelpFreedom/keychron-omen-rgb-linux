# SPDX-License-Identifier: GPL-3.0-or-later
"""
Управление четырёхзонной подсветкой встроенной клавиатуры HP OMEN.

Протокол разобран по таблице ACPI самого ноутбука; подробности и выдержки --
в omen-notes.md. Работает через модуль acpi_call, штатный hp_wmi не трогаем.
"""

from .acpi_call import AcpiCallError
from .wmi import WmiError

__all__ = ['AcpiCallError', 'WmiError']
