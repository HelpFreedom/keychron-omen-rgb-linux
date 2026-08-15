# SPDX-License-Identifier: GPL-3.0-or-later
"""
Поиск hidraw-ноды клавиатуры Keychron и определение транспорта.

Клавиатура в стоковой прошивке представляется как Apple-клавиатура 05AC:024F --
и по USB, и по Bluetooth. Различить их можно только по типу шины в HID_ID.
"""

import glob
import os

from . import descriptor
from .hidraw import BUS_BLUETOOTH, BUS_NAMES, BUS_USB, HidrawDevice

# Размер пакета протокола подсветки. Нода, объявляющая feature-репорт такого
# размера, и есть та, с которой надо говорить.
CONTROL_FEATURE_SIZE = 64

KEYCHRON_VID = 0x05AC
KEYCHRON_K3_V2_PID = 0x024F


class KeyboardNotFound(RuntimeError):
    pass


class HidrawNode:
    """Найденная нода: путь, шина, идентификаторы, имя."""

    def __init__(self, path, bustype, vendor, product, name, phys, uniq):
        self.path = path
        self.bustype = bustype
        self.vendor = vendor
        self.product = product
        self.name = name
        self.phys = phys
        self.uniq = uniq

    @property
    def bus_name(self):
        return BUS_NAMES.get(self.bustype, f'0x{self.bustype:02x}')

    @property
    def is_bluetooth(self):
        return self.bustype == BUS_BLUETOOTH

    @property
    def is_usb(self):
        return self.bustype == BUS_USB

    def open(self, write=True):
        return HidrawDevice(self.path, write=write)

    def read_descriptor(self):
        """
        Дескриптор из sysfs. Читается без root, в отличие от самой ноды,
        поэтому годится для выбора устройства ещё до открытия.
        """
        name = os.path.basename(self.path)
        with open(f'/sys/class/hidraw/{name}/device/report_descriptor', 'rb') as f:
            return f.read()

    @property
    def has_control_channel(self):
        """
        Объявляет ли нода feature-репорт под пакет протокола.

        Клавиатура по USB показывается двумя нодами: на интерфейсе 0 живёт
        канал управления подсветкой, на интерфейсе 1 -- только медиаклавиши.
        Полагаться на порядок перечисления нельзя, поэтому спрашиваем дескриптор.
        """
        try:
            _, reports = descriptor.parse(self.read_descriptor())
        except OSError:
            return False
        return any(report.size_bytes('feature') >= CONTROL_FEATURE_SIZE
                   for report in reports.values())

    def __str__(self):
        return (f'{self.path}  {self.vendor:04x}:{self.product:04x}  '
                f'{self.bus_name:<9}  {self.name}')


def _read_uevent(sysfs_dir):
    values = {}
    try:
        with open(os.path.join(sysfs_dir, 'uevent')) as handle:
            for line in handle:
                if '=' in line:
                    key, _, value = line.strip().partition('=')
                    values[key] = value
    except OSError:
        pass
    return values


def enumerate_nodes():
    """
    Все hidraw-ноды системы, прочитанные из sysfs.

    Читаем sysfs, а не открываем устройства: /dev/hidraw* по умолчанию
    доступны только root, а перечислить надо в любом случае.
    """
    nodes = []
    for sysfs_link in sorted(glob.glob('/sys/class/hidraw/hidraw*')):
        device_dir = os.path.join(sysfs_link, 'device')
        uevent = _read_uevent(device_dir)
        hid_id = uevent.get('HID_ID')
        if not hid_id:
            continue
        try:
            bus_str, vendor_str, product_str = hid_id.split(':')
            bustype = int(bus_str, 16)
            vendor = int(vendor_str, 16) & 0xFFFF
            product = int(product_str, 16) & 0xFFFF
        except ValueError:
            continue
        nodes.append(HidrawNode(
            path=os.path.join('/dev', os.path.basename(sysfs_link)),
            bustype=bustype,
            vendor=vendor,
            product=product,
            name=uevent.get('HID_NAME', ''),
            phys=uevent.get('HID_PHYS', ''),
            uniq=uevent.get('HID_UNIQ', ''),
        ))
    return nodes


def find_keyboards(vendor=KEYCHRON_VID, product=KEYCHRON_K3_V2_PID):
    """Все ноды, совпадающие по VID/PID."""
    return [n for n in enumerate_nodes()
            if n.vendor == vendor and n.product == product]


def find_keyboard(prefer='usb'):
    """
    Одна нода клавиатуры.

    prefer='usb'       -- USB, если есть, иначе Bluetooth (протокол подтверждён
                          только по USB, так что по умолчанию берём его)
    prefer='bluetooth' -- строго наоборот
    prefer='any'       -- первая попавшаяся
    """
    found = find_keyboards()
    if not found:
        raise KeyboardNotFound(
            f'Клавиатура {KEYCHRON_VID:04x}:{KEYCHRON_K3_V2_PID:04x} не найдена. '
            'Проверьте, что она включена и подключена '
            '(bluetoothctl info, либо кабель в режиме Cable).'
        )
    def bus_rank(node):
        if prefer == 'usb':
            return 0 if node.is_usb else 1
        if prefer == 'bluetooth':
            return 0 if node.is_bluetooth else 1
        return 0

    # Сначала нужная шина, внутри неё -- нода с каналом управления.
    found.sort(key=lambda n: (bus_rank(n), 0 if n.has_control_channel else 1))
    return found[0]
