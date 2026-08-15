#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Ищем рукопожатие потокового режима на втором интерфейсе.

Почему туда. У устройства всего две конечные точки, и обе входящие (0x81, 0x82) --
исходящей interrupt-точки нет, так что команды от хоста могут идти только через
control-канал. А вот ответы устройство шлёт на вход. Документ Keychron (раздел
2.2, "EP2 Response Order Definition") обещает уведомление вида

    0x05, 0xAA, 0xEE, 0x00   -- Sync Initial Ready

где первый байт -- report id 0x05. Endpoint 0x82 -- это второй интерфейс, то
есть у нас отдельная hidraw-нода. Раньше я слушал не её.

Скрипт шлёт команды в узел управления (интерфейс 0) и одновременно слушает
узел уведомлений (интерфейс 1), печатая всё, что придёт.
"""

import argparse
import os
import select
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from keychron import device, protocol, transport
from keychron.hidraw import hexdump

# Репорты с кодами нажатых клавиш -- их содержимое не показываем.
KEYSTROKE_REPORTS = frozenset({0x01, 0x02, 0x03, 0x06})


class Listener(threading.Thread):
    """Слушает ноду уведомлений в фоне и складывает кадры с отметкой времени."""

    def __init__(self, node, start_time):
        super().__init__(daemon=True)
        self.node = node
        self.start_time = start_time
        self.frames = []
        self.stop_flag = threading.Event()
        self.error = None

    def run(self):
        try:
            with self.node.open(write=False) as handle:
                while not self.stop_flag.is_set():
                    ready, _, _ = select.select([handle.fileno()], [], [], 0.2)
                    if not ready:
                        continue
                    data = handle.read_report(64)
                    if data:
                        self.frames.append((time.time() - self.start_time, bytes(data)))
        except Exception as exc:                       # noqa: BLE001
            self.error = exc

    def stop(self):
        self.stop_flag.set()
        self.join(timeout=2)


def find_nodes():
    nodes = device.find_keyboards()
    control = next((n for n in nodes if n.is_usb and n.has_control_channel), None)
    notify = next((n for n in nodes if n.is_usb and not n.has_control_channel), None)
    if control is None:
        raise SystemExit('Не найден USB-узел с каналом управления. '
                         'Тумблер на торце в положение Cable.')
    if notify is None:
        raise SystemExit('Не найден второй USB-узел (интерфейс 1).')
    return control, notify


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--with-data', action='store_true',
                        help='после SYNC_START отправить девять пакетов цвета')
    parser.add_argument('--settle', type=float, default=1.5,
                        help='сколько ждать уведомлений после каждой команды')
    args = parser.parse_args()

    control, notify = find_nodes()
    print(f'Команды  -> {control.path} ({control.phys})')
    print(f'Слушаю   <- {notify.path} ({notify.phys})')
    print()
    print('Не нажимайте клавиши во время опыта: обычные нажатия тоже сюда сыплются.')
    print()

    start = time.time()
    listener = Listener(notify, start)
    listener.start()
    time.sleep(0.3)

    marks = []
    try:
        with control.open() as handle:
            channel = transport.FeatureTransport(handle)

            def step(command, label, extra=None):
                marks.append((time.time() - start, label))
                print(f'[{time.time() - start:7.3f}] -> {label}')
                channel.send(protocol.command_packet(command, extra))
                time.sleep(0.02)
                parsed = protocol.parse_reply(channel.read())
                if parsed:
                    print(f'             ответ: эхо 0x{parsed[1]:02x}, '
                          f'статус 0x{parsed[2]:02x}')
                time.sleep(args.settle)

            step(protocol.LED_SYNC_INITIAL, 'LED_SYNC_INITIAL (0xF1)')
            step(protocol.LED_SYNC_START, 'LED_SYNC_START (0xF2)')

            if args.with_data:
                marks.append((time.time() - start, 'данные'))
                print(f'[{time.time() - start:7.3f}] -> девять пакетов цвета')
                buffer = protocol.build_color_buffer([(0, 255, 0)] * 84)
                for index in range(9):
                    channel.send(buffer[index * 64:(index + 1) * 64])
                    time.sleep(0.01)
                time.sleep(args.settle)

            step(protocol.LED_SYNC_STOP, 'LED_SYNC_STOP (0xF3)')
    finally:
        time.sleep(0.5)
        listener.stop()

    print()
    print('=' * 70)
    if listener.error:
        print(f'Слушатель упал: {listener.error}')
    if not listener.frames:
        print('На втором интерфейсе не пришло ничего.')
        print('Значит рукопожатия по EP2 в этой прошивке нет, либо оно молчит '
              'без корректных данных.')
    else:
        print(f'Пришло кадров: {len(listener.frames)}')
        for elapsed, data in listener.frames:
            report_id = data[0]
            after = [label for mark, label in marks if mark <= elapsed]
            context = after[-1] if after else 'до команд'
            if report_id in KEYSTROKE_REPORTS:
                print(f'[{elapsed:7.3f}] после «{context}»: report 0x{report_id:02x}, '
                      f'{len(data)} байт — похоже на нажатие, содержимое скрыто')
                continue
            print(f'[{elapsed:7.3f}] после «{context}»: report 0x{report_id:02x}, '
                  f'{len(data)} байт')
            print(hexdump(data))
        # то самое, что обещает документ
        for _, data in listener.frames:
            if data[:4] == bytes([0x05, 0xAA, 0xEE, 0x00]):
                print()
                print('НАЙДЕНО: 05 AA EE 00 -- документированное '
                      '"Sync Initial Ready". Рукопожатие существует.')
                break
    return 0


if __name__ == '__main__':
    sys.exit(main())
