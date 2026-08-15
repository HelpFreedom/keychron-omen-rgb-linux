# SPDX-License-Identifier: GPL-3.0-or-later
"""
Минимальный разбор HID report descriptor.

Нужен для одного вопроса: какие репорты устройство объявляет, какого размера
и в какую сторону. По ответу видно, есть ли вообще канал, по которому можно
попробовать говорить с прошивкой.
"""

MAIN_INPUT = 0x80
MAIN_OUTPUT = 0x90
MAIN_FEATURE = 0xB0
MAIN_COLLECTION = 0xA0
MAIN_END_COLLECTION = 0xC0

USAGE_PAGE_NAMES = {
    0x01: 'Generic Desktop',
    0x02: 'Simulation',
    0x06: 'Generic Device Controls',
    0x07: 'Keyboard/Keypad',
    0x08: 'LED',
    0x09: 'Button',
    0x0C: 'Consumer',
    0x0D: 'Digitizer',
}


class ReportField:
    """Одно поле Input/Output/Feature внутри репорта."""

    def __init__(self, kind, report_id, size, count, usage_page, usages, flags):
        self.kind = kind
        self.report_id = report_id
        self.size = size
        self.count = count
        self.usage_page = usage_page
        self.usages = usages
        self.flags = flags

    @property
    def bits(self):
        return self.size * self.count

    @property
    def is_constant(self):
        return bool(self.flags & 0x01)

    def __str__(self):
        page = USAGE_PAGE_NAMES.get(self.usage_page, f'0x{self.usage_page:04x}')
        usage_text = ', '.join(f'0x{u:02x}' for u in self.usages) or '-'
        const = ' (padding)' if self.is_constant else ''
        return (f'report 0x{self.report_id:02x}  {self.kind:<7} '
                f'{self.count:>3} x {self.size:>2} бит = {self.bits // 8:>3} байт  '
                f'{page} [{usage_text}]{const}')


class Report:
    """Сводка по одному report ID."""

    def __init__(self, report_id):
        self.report_id = report_id
        self.input_bits = 0
        self.output_bits = 0
        self.feature_bits = 0

    def size_bytes(self, kind):
        bits = {'input': self.input_bits,
                'output': self.output_bits,
                'feature': self.feature_bits}[kind]
        return (bits + 7) // 8


def parse(data):
    """
    Разобрать дескриптор.

    Возвращает (fields, reports): список ReportField в порядке появления и
    словарь report_id -> Report со суммарными размерами.
    """
    fields = []
    reports = {}

    report_id = 0
    report_size = 0
    report_count = 0
    usage_page = 0
    usages = []

    index = 0
    while index < len(data):
        prefix = data[index]
        index += 1

        length = prefix & 0x03
        if length == 3:
            length = 4
        tag = prefix & 0xFC

        value = 0
        for byte_index in range(length):
            if index + byte_index < len(data):
                value |= data[index + byte_index] << (8 * byte_index)
        index += length

        if tag in (MAIN_INPUT, MAIN_OUTPUT, MAIN_FEATURE):
            kind = {MAIN_INPUT: 'input',
                    MAIN_OUTPUT: 'output',
                    MAIN_FEATURE: 'feature'}[tag]
            field = ReportField(kind, report_id, report_size, report_count,
                                usage_page, list(usages), value)
            fields.append(field)
            report = reports.setdefault(report_id, Report(report_id))
            setattr(report, f'{kind}_bits',
                    getattr(report, f'{kind}_bits') + field.bits)
            usages = []
        elif tag in (MAIN_COLLECTION, MAIN_END_COLLECTION):
            usages = []
        elif tag == 0x04:      # Global: Usage Page
            usage_page = value
        elif tag == 0x74:      # Global: Report Size
            report_size = value
        elif tag == 0x94:      # Global: Report Count
            report_count = value
        elif tag == 0x84:      # Global: Report ID
            report_id = value
        elif tag == 0x08:      # Local: Usage
            usages.append(value)

    return fields, reports


def summary(data):
    """Человекочитаемая сводка по дескриптору."""
    fields, reports = parse(data)
    lines = [f'Дескриптор: {len(data)} байт, репортов: {len(reports)}', '']
    for field in fields:
        lines.append('  ' + str(field))
    lines.append('')
    lines.append('Итого по репортам:')
    for report_id in sorted(reports):
        report = reports[report_id]
        parts = []
        for kind in ('input', 'output', 'feature'):
            size = report.size_bytes(kind)
            if size:
                parts.append(f'{kind} {size} байт')
        lines.append(f'  0x{report_id:02x}: ' + (', '.join(parts) or 'пусто'))
    return '\n'.join(lines)
