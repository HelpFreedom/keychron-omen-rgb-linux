# SPDX-License-Identifier: GPL-3.0-or-later
"""
Тонкая обёртка над Linux hidraw поверх stdlib (fcntl + ctypes-free).

Нужна именно она, а не hidapi: под Bluetooth важно точно контролировать, каким
именно путём уходит пакет -- HIDIOCSFEATURE идёт в BT control-канал (SET_REPORT),
а write() -- в interrupt-канал. hidapi это различие прячет.
"""

import errno
import fcntl
import os
import struct

_IOC_NONE = 0
_IOC_WRITE = 1
_IOC_READ = 2


def _ioc(direction, type_char, nr, size):
    request = (direction << 30) | (size << 16) | (ord(type_char) << 8) | nr
    # fcntl.ioctl ожидает знаковое 32-битное число
    if request >= 0x80000000:
        request -= 0x100000000
    return request


HIDIOCGRDESCSIZE = _ioc(_IOC_READ, 'H', 0x01, 4)
HIDIOCGRDESC = _ioc(_IOC_READ, 'H', 0x02, 4 + 4096)
HIDIOCGRAWINFO = _ioc(_IOC_READ, 'H', 0x03, 8)


def HIDIOCGRAWNAME(size):
    return _ioc(_IOC_READ, 'H', 0x04, size)


def HIDIOCGRAWPHYS(size):
    return _ioc(_IOC_READ, 'H', 0x05, size)


def HIDIOCSFEATURE(size):
    return _ioc(_IOC_WRITE | _IOC_READ, 'H', 0x06, size)


def HIDIOCGFEATURE(size):
    return _ioc(_IOC_WRITE | _IOC_READ, 'H', 0x07, size)


def HIDIOCGINPUT(size):
    return _ioc(_IOC_WRITE | _IOC_READ, 'H', 0x0A, size)


def HIDIOCSOUTPUT(size):
    """
    SET_REPORT с типом Output, но по control-каналу -- не тот же путь,
    что обычный write(), который уходит в interrupt-канал.
    """
    return _ioc(_IOC_WRITE | _IOC_READ, 'H', 0x0B, size)


BUS_USB = 0x03
BUS_BLUETOOTH = 0x05

BUS_NAMES = {
    0x01: 'PCI',
    0x03: 'USB',
    0x05: 'Bluetooth',
    0x18: 'I2C',
    0x06: 'Virtual',
}


class HidrawError(OSError):
    """Ошибка операции над hidraw-нодой, с сохранённым errno."""


class HidrawDevice:
    """Открытая hidraw-нода. Использовать как контекстный менеджер."""

    def __init__(self, path, write=True):
        self.path = path
        flags = os.O_RDWR if write else os.O_RDONLY
        try:
            self.fd = os.open(path, flags | os.O_NONBLOCK)
        except OSError as exc:
            raise HidrawError(
                exc.errno,
                f"не открывается {path}: {exc.strerror}. "
                f"Права: см. udev-правило в README",
            ) from exc

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def fileno(self):
        return self.fd

    # --- информация об устройстве -------------------------------------

    def info(self):
        """(bustype, vendor_id, product_id)"""
        buf = bytearray(8)
        fcntl.ioctl(self.fd, HIDIOCGRAWINFO, buf, True)
        bustype, vendor, product = struct.unpack('IhH', bytes(buf))
        return bustype, vendor & 0xFFFF, product

    def name(self):
        buf = bytearray(256)
        fcntl.ioctl(self.fd, HIDIOCGRAWNAME(256), buf, True)
        return buf.split(b'\x00', 1)[0].decode('utf-8', 'replace')

    def phys(self):
        buf = bytearray(256)
        fcntl.ioctl(self.fd, HIDIOCGRAWPHYS(256), buf, True)
        return buf.split(b'\x00', 1)[0].decode('utf-8', 'replace')

    def report_descriptor(self):
        size_buf = bytearray(4)
        fcntl.ioctl(self.fd, HIDIOCGRDESCSIZE, size_buf, True)
        size = struct.unpack('I', bytes(size_buf))[0]
        desc_buf = bytearray(struct.pack('I', size) + bytes(4096))
        fcntl.ioctl(self.fd, HIDIOCGRDESC, desc_buf, True)
        return bytes(desc_buf[4:4 + size])

    # --- обмен данными ------------------------------------------------

    def send_feature(self, report_id, payload):
        """
        SET_REPORT (Feature). По Bluetooth уходит в control-канал.
        Возвращает число записанных байт.
        """
        buf = bytearray([report_id]) + bytearray(payload)
        return fcntl.ioctl(self.fd, HIDIOCSFEATURE(len(buf)), buf, True)

    def get_feature(self, report_id, length):
        """GET_REPORT (Feature). Возвращает bytes длиной ровно ret."""
        buf = bytearray(length)
        buf[0] = report_id
        ret = fcntl.ioctl(self.fd, HIDIOCGFEATURE(length), buf, True)
        return bytes(buf[:ret]) if ret > 0 else b''

    def send_output_ctrl(self, report_id, payload):
        """SET_REPORT (Output) по control-каналу."""
        buf = bytearray([report_id]) + bytearray(payload)
        return fcntl.ioctl(self.fd, HIDIOCSOUTPUT(len(buf)), buf, True)

    def get_input_ctrl(self, report_id, length):
        """GET_REPORT (Input) по control-каналу."""
        buf = bytearray(length)
        buf[0] = report_id
        ret = fcntl.ioctl(self.fd, HIDIOCGINPUT(length), buf, True)
        return bytes(buf[:ret]) if ret > 0 else b''

    def write_output(self, report_id, payload):
        """
        Output-репорт через write(). По Bluetooth уходит в interrupt-канал.
        report_id=0 означает "устройство без нумерованных репортов".
        """
        buf = bytes([report_id]) + bytes(payload)
        return os.write(self.fd, buf)

    def read_report(self, length=64):
        """
        Неблокирующее чтение входящего репорта.
        Возвращает bytes или None, если данных нет.
        """
        try:
            return os.read(self.fd, length)
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return None
            raise


def hexdump(data, width=16):
    """Компактный hex-дамп с ASCII-колонкой."""
    lines = []
    for offset in range(0, len(data), width):
        chunk = data[offset:offset + width]
        hexpart = ' '.join(f'{b:02x}' for b in chunk)
        text = ''.join(chr(b) if 32 <= b < 127 else '.' for b in chunk)
        lines.append(f'{offset:04x}  {hexpart:<{width * 3 - 1}}  |{text}|')
    return '\n'.join(lines)
