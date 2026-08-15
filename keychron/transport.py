# SPDX-License-Identifier: GPL-3.0-or-later
"""
Стратегии доставки пакета до клавиатуры.

По USB работает ровно одна -- FeatureTransport, её использует OpenRGB.
По Bluetooth заранее не известно ни одной, поэтому стратегий несколько и
probe.py перебирает их по очереди, от самой безопасной к самой сомнительной.

Что физически происходит под Bluetooth:
  FeatureTransport -- HIDIOCSFEATURE -> hidp_set_raw_report -> SET_REPORT
                      по control-каналу L2CAP. Ограничения на размер в ядре
                      нет, только L2CAP MTU, так что 65 байт пройдут.
  OutputTransport  -- write() -> hidp_output_report -> данные по interrupt-каналу.
                      Размер ограничен объявленным репортом: 0xB2 -- это 41 байт.
"""

import time

from .protocol import PACKET_DATA_LENGTH, REPORT_ID


class TransportError(RuntimeError):
    pass


class Transport:
    """Общий интерфейс: send(payload) -> сколько байт ушло, read() -> bytes."""

    name = 'transport'
    description = ''

    def send(self, payload):
        raise NotImplementedError

    def read(self):
        raise NotImplementedError


class FeatureTransport(Transport):
    """
    65-байтные feature-репорты -- ровно то, что OpenRGB шлёт по USB.

    Под Bluetooth это главный кандидат: канал в ядре есть, размер пролезает,
    вопрос только в том, разбирает ли прошивка BT-модуля такие пакеты.
    """

    name = 'feature'
    description = 'HIDIOCSFEATURE, 65 байт (report id 0x00 + 64)'

    def __init__(self, device, report_id=REPORT_ID):
        self.device = device
        self.report_id = report_id

    def send(self, payload):
        if len(payload) != PACKET_DATA_LENGTH:
            raise TransportError(
                f'ожидалось {PACKET_DATA_LENGTH} байт, получено {len(payload)}')
        return self.device.send_feature(self.report_id, payload)

    def read(self):
        return self.device.get_feature(self.report_id, PACKET_DATA_LENGTH + 1)


class OutputTransport(Transport):
    """
    Output-репорт через write(). Полезная нагрузка ограничена размером репорта.

    Для BT-канала 0xB2 это 41 байт -- 64-байтный пакет туда не влезает, поэтому
    payload обрезается, и результат заведомо неполон. Используется только как
    эксперимент: если прошивка вообще реагирует, это будет видно.
    """

    name = 'output'
    description = 'write(), output-репорт'

    def __init__(self, device, report_id, max_payload=None):
        self.device = device
        self.report_id = report_id
        self.max_payload = max_payload

    def send(self, payload):
        data = bytes(payload)
        if self.max_payload is not None and len(data) > self.max_payload:
            data = data[:self.max_payload]
        elif self.max_payload is not None and len(data) < self.max_payload:
            data = data + bytes(self.max_payload - len(data))
        return self.device.write_output(self.report_id, data)

    def read(self):
        # Ответы на output-репорты приходят асинхронно во входящий поток,
        # синхронного чтения тут нет -- слушать надо через probe.py listen.
        time.sleep(0.02)
        return self.device.read_report(64) or b''


class RecordingTransport(Transport):
    """Ничего не отправляет, только записывает пакеты. Для тестов и сухого прогона."""

    name = 'dry-run'
    description = 'ничего не отправляет, только пишет в лог'

    def __init__(self):
        self.sent = []
        self.reads = 0

    def send(self, payload):
        self.sent.append(bytes(payload))
        return len(payload) + 1

    def read(self):
        self.reads += 1
        return b''
