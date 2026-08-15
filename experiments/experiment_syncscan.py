#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Перебор полей заголовка у команд LED_SYNC.

Зацепка: 0xF2 с байтом 8 равным 9 отвергается (статус 0x00), а с нулём
принимается (0x01). Значит прошивка это поле проверяет. Вместо того чтобы
гадать формат данных, перебираем значения полей и смотрим, какие проходят --
принятое число страниц укажет ожидаемый размер данных.

Проверка чисто программная: смотреть на подсветку не нужно, решение
принимается по байту статуса в ответе.

Что известно про статусы (проверено контрольным опытом):
    0x01 -- принято
    0xff -- команда неизвестна либо неуместна в текущем состоянии
    0x00 -- команда известна, но аргумент не подошёл
"""

import argparse
import os
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from keychron import device, protocol, transport

SYNC_COMMANDS = {
    'F1': protocol.LED_SYNC_INITIAL,
    'F2': protocol.LED_SYNC_START,
    'F3': protocol.LED_SYNC_STOP,
}


def probe(channel, command, extra=None, reset=True):
    """
    Отправить команду и вернуть статус.

    reset -- перед пробой послать LED_SYNC_STOP, чтобы снять возможное
    состояние от предыдущей пробы: 0xF1 показала зависимость от истории.
    """
    if reset:
        channel.send(protocol.command_packet(protocol.LED_SYNC_STOP))
        time.sleep(0.012)
        channel.read()
        time.sleep(0.012)
    channel.send(protocol.command_packet(command, extra))
    time.sleep(0.015)
    parsed = protocol.parse_reply(channel.read())
    return parsed[2] if parsed else None


def scan_field(channel, command, offset, name, reset):
    """Перебрать 0..255 в одном байте заголовка."""
    accepted, statuses = [], Counter()
    for value in range(256):
        status = probe(channel, command, {offset: value}, reset=reset)
        statuses[status] += 1
        if status == protocol.STATUS_OK:
            accepted.append(value)
        time.sleep(0.005)

    print(f'  байт {offset} ({name}): ' +
          ', '.join(f'{"нет ответа" if s is None else "0x%02x" % s}={n}'
                    for s, n in sorted(statuses.items(), key=lambda kv: str(kv[0]))))
    if accepted and len(accepted) < 40:
        print(f'    принято при значениях: ' +
              ', '.join(f'0x{v:02x}' for v in accepted))
    elif accepted:
        print(f'    принято при {len(accepted)} значениях из 256 '
              f'(от 0x{accepted[0]:02x} до 0x{accepted[-1]:02x})')
    else:
        print('    не принято ни при одном значении')
    return accepted


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--command', choices=sorted(SYNC_COMMANDS), default='F2')
    parser.add_argument('--offsets', default='8,9,2,10',
                        help='какие байты заголовка перебирать')
    parser.add_argument('--no-reset', action='store_true',
                        help='не слать F3 перед каждой пробой')
    args = parser.parse_args()

    command = SYNC_COMMANDS[args.command]
    node = device.find_keyboard(prefer='usb')
    if not node.is_usb:
        raise SystemExit('Нужен USB. Тумблер на торце в положение Cable.')

    names = {2: 'резерв', 8: 'длина, младший', 9: 'длина, старший', 10: 'резерв'}
    print(f'{node.path} ({node.bus_name})')
    print(f'Команда 0x{command:02x} ({args.command}), '
          f'сброс перед пробой: {"нет" if args.no_reset else "да"}')
    print()

    with node.open() as handle:
        channel = transport.FeatureTransport(handle)

        base = probe(channel, command, None, reset=not args.no_reset)
        print(f'  без аргументов: статус '
              f'{"нет ответа" if base is None else "0x%02x" % base}')
        print()

        for offset in [int(x) for x in args.offsets.split(',')]:
            scan_field(channel, command, offset,
                       names.get(offset, 'поле'), reset=not args.no_reset)

        # вернуть устройство в спокойное состояние
        channel.send(protocol.command_packet(protocol.LED_SYNC_STOP))
        time.sleep(0.02)
        channel.read()

    return 0


if __name__ == '__main__':
    sys.exit(main())
