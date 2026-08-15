#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Поиск рабочей последовательности потокового режима LED_SYNC.

Зачем. Единственный документированный способ задать произвольные цвета --
команда 0x13, запись в область эффектов, то есть запись во флеш контроллера.
Гонять её в цикле нельзя: анимация убьёт флеш за считанные дни. Опрос команд
показал, что 0xF1/0xF2/0xF3 прошивкой принимаются (статус 0x01), и если это
потоковый режим через оперативную память, анимация становится возможной.

Что известно точно:
  - формат пакета: 0x04, команда, резерв, статус, чек-сумма[4], длина в
    страницах [8:10] -- из документа Keychron, раздел 2.2;
  - ответ устройства: 0x04, эхо команды, резерв, статус (0x01 -- принято);
  - буфер цветов: 576 байт = 144 блока по 4 байта 0x80 RR GG BB.

Что неизвестно: ждёт ли LED_SYNC данные, в каком порядке и нужно ли применять
результат отдельной командой. Это и перебираем.

Каждый вариант сначала ставит заведомо отличную картинку (тусклый синий),
потом пробует залить ярко-зелёный через поток. Если после варианта клавиатура
зелёная -- вариант рабочий.
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from keychron import device, protocol, transport
from keychron.hidraw import hexdump

GREEN = (0x00, 0xFF, 0x00)
BLUE = (0x00, 0x00, 0x40)


def open_channel():
    node = device.find_keyboard(prefer='usb')
    if not node.is_usb:
        raise SystemExit('Нужен USB: по Bluetooth канал управления не отвечает. '
                         'Тумблер на торце в положение Cable.')
    handle = node.open()
    return node, handle, transport.FeatureTransport(handle)


def send_command(channel, command, extra=None, label='', verbose=True):
    """Отправить команду и показать ответ устройства."""
    channel.send(protocol.command_packet(command, extra))
    time.sleep(0.02)
    reply = channel.read()
    parsed = protocol.parse_reply(reply)
    if verbose:
        if parsed:
            header, echoed, status = parsed
            state = 'принято' if status == protocol.STATUS_OK else f'статус 0x{status:02x}'
            print(f'    {label or hex(command)}: эхо 0x{echoed:02x}, {state}')
        else:
            print(f'    {label or hex(command)}: ответа нет')
    return parsed


def color_packets(color):
    """Девять 64-байтных пакетов буфера цветов, все клавиши одним цветом."""
    buffer = protocol.build_color_buffer([color] * 84)
    return [buffer[i * 64:(i + 1) * 64] for i in range(9)]


def set_baseline(channel):
    """Тусклый синий Static обычным путём -- чтобы зелёный был заметен."""
    settings = {e.slug: protocol.EffectSettings() for e in protocol.ALL_EFFECTS}
    settings['static'] = protocol.EffectSettings(color=BLUE, brightness=4)
    protocol.run_sequence(channel, protocol.build_set_mode_sequence('static', settings))


def set_custom_baseline(channel):
    """Пользовательский режим синим -- некоторые варианты требуют его."""
    settings = {e.slug: protocol.EffectSettings() for e in protocol.ALL_EFFECTS}
    settings['custom'] = protocol.EffectSettings(brightness=15)
    protocol.run_sequence(
        channel,
        protocol.build_set_mode_sequence('custom', settings, [BLUE] * 84))


def variant_a(channel):
    """F1, F2, девять пакетов данных, F3."""
    send_command(channel, protocol.LED_SYNC_INITIAL, label='SYNC_INITIAL')
    send_command(channel, protocol.LED_SYNC_START, label='SYNC_START')
    for index, packet in enumerate(color_packets(GREEN)):
        channel.send(packet)
        time.sleep(0.01)
    print(f'    отправлено 9 пакетов цвета')
    send_command(channel, protocol.LED_SYNC_STOP, label='SYNC_STOP')


def variant_b(channel):
    """
    Точная копия рабочей последовательности 0x13, но с F2 вместо неё.

    Рабочий обмен выглядит так: объявить число страниц в байте 8, получить
    подтверждение, отправить страницы, послать COMMUNICATION_END, получить
    контрольную сумму, применить через LED_EFFECT_START. Повторяем этот
    скелет для потокового режима.
    """
    send_command(channel, protocol.LED_SYNC_INITIAL, label='SYNC_INITIAL')
    send_command(channel, protocol.LED_SYNC_START, {8: 9}, label='SYNC_START(9 стр.)')

    for packet in color_packets(GREEN):
        channel.send(packet)
        time.sleep(0.01)
    print('    отправлено 9 пакетов цвета')

    # Прошивка могла отбраковать данные -- посмотрим, что она скажет.
    reply = channel.read()
    parsed = protocol.parse_reply(reply)
    if parsed:
        header, echoed, status = parsed
        print(f'    ответ после данных: эхо 0x{echoed:02x}, статус 0x{status:02x}')
    else:
        print('    ответ после данных: пусто')

    send_command(channel, protocol.COMMUNICATION_END, label='COMM_END')
    send_command(channel, protocol.LED_EFFECT_START, label='EFFECT_START')


def variant_c(channel):
    """Сначала обычный Custom, потом поток поверх него."""
    print('    ставлю Custom синим обычным путём...')
    set_custom_baseline(channel)
    time.sleep(0.5)
    send_command(channel, protocol.LED_SYNC_INITIAL, label='SYNC_INITIAL')
    send_command(channel, protocol.LED_SYNC_START, {8: 9}, label='SYNC_START(9 стр.)')
    for packet in color_packets(GREEN):
        channel.send(packet)
        time.sleep(0.01)
    print('    отправлено 9 пакетов цвета')


def variant_d(channel):
    """Поток без остановки: F1, F2, и данные подряд, оставляем открытым."""
    send_command(channel, protocol.LED_SYNC_INITIAL, label='SYNC_INITIAL')
    send_command(channel, protocol.LED_SYNC_START, label='SYNC_START')
    print('    гоняю 20 кадров, чередуя зелёный и красный...')
    for frame in range(20):
        color = GREEN if frame % 2 == 0 else (0xFF, 0, 0)
        for packet in color_packets(color):
            channel.send(packet)
        time.sleep(0.15)
    send_command(channel, protocol.LED_SYNC_STOP, label='SYNC_STOP')


VARIANTS = {
    'a': (variant_a, 'F1, F2, данные, F3'),
    'b': (variant_b, 'F1, F2 с числом страниц, данные, F0, F3'),
    'c': (variant_c, 'обычный Custom, затем поток поверх'),
    'd': (variant_d, 'непрерывный поток, 20 кадров зелёный/красный'),
}


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('variant', choices=sorted(VARIANTS),
                        help='какой вариант последовательности пробовать')
    parser.add_argument('--no-baseline', action='store_true',
                        help='не ставить синий перед опытом')
    parser.add_argument('--restore', action='store_true',
                        help='в конце вернуть обычный Static белым')
    args = parser.parse_args()

    action, description = VARIANTS[args.variant]
    node, handle, channel = open_channel()
    print(f'Устройство: {node.path} ({node.bus_name})')
    print(f'Вариант {args.variant}: {description}')
    print()

    try:
        if not args.no_baseline and args.variant != 'c':
            print('  Ставлю тусклый синий как исходную точку...')
            set_baseline(channel)
            time.sleep(1.0)
            print('  СЕЙЧАС клавиатура должна быть тускло-синей.')
            time.sleep(2.0)

        print('  Пробую поток:')
        action(channel)

        print()
        print('  ГОТОВО. Смотрите на клавиатуру:')
        if args.variant == 'd':
            print('  мигала ли она зелёным и красным во время прогона?')
        else:
            print('  стала ли она ярко-зелёной?')

        if args.restore:
            time.sleep(3)
            print('  возвращаю белый Static...')
            settings = {e.slug: protocol.EffectSettings()
                        for e in protocol.ALL_EFFECTS}
            protocol.run_sequence(
                channel, protocol.build_set_mode_sequence('static', settings))
    finally:
        handle.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
