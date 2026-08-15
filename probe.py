#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Исследование каналов управления подсветкой Keychron K3 v2 (K3E3).

По USB протокол известен и работает. По Bluetooth клавиатура объявляет совсем
другой набор репортов, поэтому надо выяснить экспериментально, доходит ли
что-нибудь до прошивки. Команды идут от безопасных к рискованным:

  info        какие ноды видны, что объявлено в дескрипторе   -- ничего не шлёт
  descriptor  подробный разбор дескриптора                    -- ничего не шлёт
  listen      слушать входящие репорты                        -- ничего не шлёт
  leds        подёргать штатный LED-репорт клавиатуры         -- безопасно
  try-feature послать известный протокол feature-репортами    -- низкий риск
  try-output  послать в 41-байтный канал 0xB2                 -- ТРЕБУЕТ --i-accept-risk

Про риск try-output: Keychron обновляет прошивку BT-модуля по Bluetooth HID,
и 41-байтная пара репортов 0xB1/0xB2 очень похожа на канал этого загрузчика.
Поэтому туда уходят только осмысленные кадры, без перебора, и только явно.
"""

import argparse
import errno
import os
import select
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from keychron import descriptor, device, protocol, transport
from keychron.hidraw import HidrawError, hexdump

DEFAULT_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'notes.md')

# Репорты, несущие коды нажатых клавиш: boot-клавиатура и NKRO-битмапа.
# Их содержимое по умолчанию не показываем и не пишем в журнал.
KEYSTROKE_REPORTS = frozenset({0x01, 0x0C})


def log_note(path, title, body):
    """Дописать запись в журнал экспериментов."""
    stamp = time.strftime('%Y-%m-%d %H:%M:%S')
    with open(path, 'a') as handle:
        handle.write(f'\n## {stamp} — {title}\n\n```\n{body}\n```\n')


def pick_node(args):
    nodes = device.find_keyboards()
    if not nodes:
        raise device.KeyboardNotFound(
            'Клавиатура 05ac:024f не найдена. Включена ли она и подключена?')
    if args.path:
        for node in nodes:
            if node.path == args.path:
                return node
        raise device.KeyboardNotFound(f'{args.path} не относится к клавиатуре')
    return device.find_keyboard(prefer=args.prefer)


def read_sysfs_descriptor(node):
    """Дескриптор из sysfs -- читается без root, в отличие от /dev/hidraw*."""
    name = os.path.basename(node.path)
    path = f'/sys/class/hidraw/{name}/device/report_descriptor'
    with open(path, 'rb') as handle:
        return handle.read()


# --- команды ---------------------------------------------------------

def cmd_info(args):
    nodes = device.enumerate_nodes()
    print('Все hidraw-ноды системы:')
    for node in nodes:
        mark = '  <-- Keychron' if (node.vendor == device.KEYCHRON_VID
                                    and node.product == device.KEYCHRON_K3_V2_PID) else ''
        print(f'  {node}{mark}')

    target = pick_node(args)
    print(f'\nВыбрана: {target.path} ({target.bus_name}), phys={target.phys}, '
          f'uniq={target.uniq}')

    try:
        data = read_sysfs_descriptor(target)
    except OSError as exc:
        print(f'Дескриптор не прочитан: {exc}')
        return 1

    print()
    print(descriptor.summary(data))

    _, reports = descriptor.parse(data)
    feature_reports = [r for r in reports.values() if r.feature_bits]
    print()
    if feature_reports:
        print('Feature-репорты объявлены -- транспорт feature штатный.')
    else:
        print('Feature-репортов не объявлено. Это не запрещает попытку: ядро '
              'не сверяет HIDIOCSFEATURE с дескриптором и отправит SET_REPORT '
              'по control-каналу. Разберёт ли его прошивка -- вопрос к try-feature.')
    return 0


def cmd_descriptor(args):
    target = pick_node(args)
    data = read_sysfs_descriptor(target)
    print(f'{target.path} ({target.bus_name})')
    print()
    print(hexdump(data))
    print()
    print(descriptor.summary(data))
    if args.log:
        log_note(args.log, f'Дескриптор {target.path} ({target.bus_name})',
                 hexdump(data) + '\n\n' + descriptor.summary(data))
        print(f'\nЗаписано в {args.log}')
    return 0


def cmd_listen(args):
    """
    Фаза 1: слушать, что клавиатура шлёт сама.

    Главный вопрос -- отправляет ли она состояние подсветки на репорт 0xB1,
    когда его меняют Fn-комбинациями. Если да, мы узнаем формат кадра.
    """
    target = pick_node(args)
    print(f'Слушаю {target.path} ({target.bus_name}). Ctrl+C -- выход.')
    print()
    print('Нажимайте комбинации подсветки и смотрите, появляются ли кадры:')
    print('  Fn + →   включить / выключить подсветку')
    print('  Fn + ←   сменить эффект')
    print('  Fn + -   медленнее      Fn + =   быстрее')
    print('  Fn + B   яркость')
    print()
    print('Обычные нажатия клавиш тоже сыплются сюда -- это репорты 0x01 и 0x0c,')
    print('они не интересны. Интересен любой кадр с report id 0xb1.')
    print()

    captured = []
    seen_any = 0
    try:
        with target.open(write=False) as handle:
            start = time.time()
            while True:
                if args.seconds and time.time() - start >= args.seconds:
                    print(f'\nПрошло {args.seconds} с, останавливаюсь.')
                    break
                ready, _, _ = select.select([handle.fileno()], [], [], 0.5)
                if not ready:
                    continue
                data = handle.read_report(64)
                if not data:
                    continue
                report_id = data[0]
                if args.only and report_id not in args.only:
                    continue
                elapsed = time.time() - start

                # Репорты 0x01 и 0x0c -- это коды нажатых клавиш, то есть всё,
                # что набирают. Содержимое не печатаем и не пишем в журнал:
                # для нашей задачи важен только факт, что кадр пришёл.
                seen_any += 1
                if report_id in KEYSTROKE_REPORTS and not args.raw_keys:
                    print(f'[{elapsed:8.3f}] report 0x{report_id:02x}, '
                          f'{len(data)} байт — нажатие клавиши, содержимое скрыто')
                    continue

                interesting = report_id in (0xB1, 0xB2)
                mark = '  <== ЭТО ИНТЕРЕСНО' if interesting else ''
                print(f'[{elapsed:8.3f}] report 0x{report_id:02x}, '
                      f'{len(data)} байт{mark}')
                print(hexdump(data))
                print()
                captured.append((elapsed, bytes(data)))
    except HidrawError as exc:
        print(f'Ошибка: {exc}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\nОстановлено.')

    if captured and args.log:
        body = '\n'.join(
            f'[{t:8.3f}] id 0x{d[0]:02x}\n{hexdump(d)}' for t, d in captured)
        log_note(args.log, f'Прослушивание {target.path} ({target.bus_name})', body)
        print(f'Записано {len(captured)} кадров в {args.log}')

    seen = {d[0] for _, d in captured}
    print()
    print(f'Итого кадров: {seen_any}, из них не-клавиатурных: {len(captured)}.')
    if 0xB1 in seen:
        print('Кадры 0xB1 получены -- у vendor-канала есть живой формат. '
              'Это единственная зацепка, которая осталась по Bluetooth.')
    elif seen_any == 0:
        print('Не пришло вообще ничего. Либо клавиатура не подключена, либо в '
              'это окно на ней не нажимали.')
    else:
        print('Ничего похожего на состояние подсветки не пришло: клавиатура '
              'наружу о ней не сообщает.')
        if not captured:
            print('Были только обычные нажатия.')
    return 0


def cmd_leds(args):
    """
    Штатный LED-репорт клавиатуры (CapsLock и компания).

    Единственный доказанно работающий путь host -> контроллер по Bluetooth.
    Шансы, что через него управляется подсветка, близки к нулю, но проверка
    стоит десяти строк и ничем не рискует.
    """
    target = pick_node(args)
    print(f'{target.path}: перебираю 32 комбинации бит штатного LED-репорта.')
    print('Смотрите на клавиатуру -- если подсветка как-то отреагирует, скажите.')
    print()
    try:
        with target.open() as handle:
            for bits in range(32):
                try:
                    handle.write_output(0x01, bytes([bits]))
                    print(f'  бит-маска 0x{bits:02x} отправлена')
                except OSError as exc:
                    print(f'  бит-маска 0x{bits:02x}: {errno.errorcode.get(exc.errno)} '
                          f'({exc.strerror})')
                time.sleep(0.3)
    except HidrawError as exc:
        print(f'Ошибка: {exc}', file=sys.stderr)
        return 1
    print('\nГотово. Штатное состояние LED вернётся при следующем нажатии CapsLock.')
    return 0


def build_test_sequence(args):
    """Ярко-красный Static на максимальной яркости -- ни с чем не спутать."""
    settings = {effect.slug: protocol.EffectSettings() for effect in protocol.ALL_EFFECTS}
    settings['static'] = protocol.EffectSettings(
        color=(0xFF, 0x00, 0x00),
        brightness=protocol.MAX_BRIGHTNESS,
    )
    return protocol.build_set_mode_sequence('static', settings)


def cmd_try_feature(args):
    """Фаза 2: известный протокол через feature-репорты."""
    target = pick_node(args)
    print(f'Транспорт: feature-репорты на {target.path} ({target.bus_name})')
    if target.is_bluetooth:
        print('Идём в BT control-канал (SET_REPORT). Ограничения по размеру в '
              'ядре нет, 65 байт пройдут -- вопрос только в прошивке.')
    print()

    lines = []

    def report(text):
        print(f'  {text}')
        lines.append(text)

    try:
        with target.open() as handle:
            channel = transport.FeatureTransport(handle, report_id=args.report_id)

            print(f'Шаг 1: GET_BASIC_INFO (0x{protocol.GET_BASIC_INFO:02x}) — '
                  'самая безобидная команда протокола.')
            try:
                replies = protocol.run_sequence(
                    channel, protocol.build_get_basic_info_sequence(), log=report)
                for label, reply in replies:
                    if reply:
                        print(f'  ответ {label}: {len(reply)} байт')
                        print(hexdump(reply))
                        lines.append(hexdump(reply))
                    else:
                        report(f'ответ {label}: пусто')
            except OSError as exc:
                name = errno.errorcode.get(exc.errno, exc.errno)
                report(f'ОШИБКА: {name} — {exc.strerror}')
                print()
                print('Транспорт feature этой прошивкой по данному каналу не '
                      'принимается. Дальше пробовать нечего.')
                if args.log:
                    log_note(args.log, f'try-feature на {target.bus_name}: отказ',
                             '\n'.join(lines))
                return 2

            if args.info_only:
                return 0

            print()
            print('Шаг 2: полная установка режима — Static, ярко-красный, '
                  'максимальная яркость.')
            steps = build_test_sequence(args)
            print(f'  {sum(1 for s in steps if s.kind == "send")} отправок, '
                  f'{sum(1 for s in steps if s.kind == "read")} чтений')
            protocol.run_sequence(channel, steps, log=report)

    except HidrawError as exc:
        print(f'Ошибка доступа: {exc}', file=sys.stderr)
        return 1
    except OSError as exc:
        name = errno.errorcode.get(exc.errno, exc.errno)
        print(f'Ошибка обмена: {name} — {exc.strerror}', file=sys.stderr)
        if args.log:
            log_note(args.log, f'try-feature на {target.bus_name}: сбой обмена',
                     '\n'.join(lines))
        return 1

    print()
    print('Последовательность ушла целиком, без ошибок ввода-вывода.')
    print('ТЕПЕРЬ ПОСМОТРИТЕ НА КЛАВИАТУРУ: подсветка стала ярко-красной?')
    print('  да  -> транспорт найден, дальше kbdlight.py')
    print('  нет -> прошивка приняла пакеты молча и проигнорировала')
    if args.log:
        log_note(args.log, f'try-feature на {target.bus_name}: отправлено без ошибок',
                 '\n'.join(lines))
    return 0


def cmd_try_output(args):
    """Фаза 3: 41-байтный output-канал 0xB2."""
    if not args.i_accept_risk:
        print('Эта команда пишет в репорт 0x%02x -- вероятно, канал загрузчика '
              'BT-модуля.' % args.report_id)
        print('Keychron обновляет прошивку BT именно по Bluetooth HID, и пара '
              '0xB1/0xB2 очень похожа на этот канал.')
        print('Риск: Bluetooth в клавиатуре может перестать работать.')
        print()
        print('Если это осознанное решение, добавьте --i-accept-risk.')
        return 1

    target = pick_node(args)
    payload_size = args.payload_size
    print(f'Транспорт: output-репорт 0x{args.report_id:02x}, '
          f'{payload_size} байт на {target.path} ({target.bus_name})')
    print('64-байтные пакеты в этот канал не влезают и будут обрезаны -- '
          'результат заведомо неполный, это проверка реакции, а не рабочий режим.')
    print()

    lines = []

    def report(text):
        print(f'  {text}')
        lines.append(text)

    try:
        with target.open() as handle:
            channel = transport.OutputTransport(
                handle, report_id=args.report_id, max_payload=payload_size)
            steps = build_test_sequence(args)
            protocol.run_sequence(channel, steps, log=report)
    except HidrawError as exc:
        print(f'Ошибка доступа: {exc}', file=sys.stderr)
        return 1
    except OSError as exc:
        name = errno.errorcode.get(exc.errno, exc.errno)
        print(f'Ошибка записи: {name} — {exc.strerror}', file=sys.stderr)
        if args.log:
            log_note(args.log, f'try-output 0x{args.report_id:02x}: сбой',
                     '\n'.join(lines))
        return 1

    print()
    print('Отправлено. Проверьте: 1) изменилась ли подсветка, '
          '2) продолжает ли клавиатура печатать,')
    print('3) держится ли Bluetooth (bluetoothctl info <адрес клавиатуры>).')
    if args.log:
        log_note(args.log, f'try-output 0x{args.report_id:02x}', '\n'.join(lines))
    return 0


def cmd_commands(args):
    """
    Какие команды протокола прошивка вообще поддерживает.

    Устройство отвечает на каждую команду пакетом вида
    `04 <команда> 00 <статус>`, где статус 0x01 означает "принято". Значит
    поддержку можно проверить программно, не глядя на подсветку.

    Главный вопрос -- живы ли LED_SYNC (0xF1/0xF2/0xF3). Если да, появляется
    потоковый режим, и анимацию можно рисовать с компьютера, не насилуя флеш.

    Команды записи в области раскладки, макросов и игрового режима не трогаем:
    они в protocol.FORBIDDEN_COMMANDS и сюда не попадают.
    """
    target = pick_node(args)
    if not target.is_usb and not args.force_bluetooth:
        print('Нужен USB: по Bluetooth канал управления не отвечает вовсе '
              '(и попытка роняет связь). Переключите тумблер в Cable.',
              file=sys.stderr)
        return 1

    probes = [
        (protocol.GET_BASIC_INFO, 'GET_BASIC_INFO', 'контрольный: заведомо работает'),
        (protocol.READ_LED_EFFECT_DEFINITION_AREA, 'READ_LED_EFFECT_AREA', 'чтение области эффектов'),
        (protocol.LED_SYNC_INITIAL, 'LED_SYNC_INITIAL', 'потоковый режим: подготовка'),
        (protocol.LED_SYNC_START, 'LED_SYNC_START', 'потоковый режим: старт'),
        (protocol.LED_SYNC_STOP, 'LED_SYNC_STOP', 'потоковый режим: стоп'),
        (protocol.LED_EFFECT_START, 'LED_EFFECT_START', 'применить эффект'),
        (protocol.COMMUNICATION_END, 'COMMUNICATION_END', 'завершение обмена'),
    ]

    lines = []
    print(f'{target.path} ({target.bus_name})\n')
    print(f'{"команда":<22} {"код":>5}  {"ответ":<14} итог')
    print('-' * 72)

    supported = []
    try:
        with target.open() as handle:
            channel = transport.FeatureTransport(handle)
            for command, name, note in probes:
                try:
                    channel.send(protocol.command_packet(command))
                    time.sleep(0.02)
                    reply = channel.read()
                except OSError as exc:
                    verdict = f'ошибка {errno.errorcode.get(exc.errno, exc.errno)}'
                    reply = None
                    parsed = None
                else:
                    parsed = protocol.parse_reply(reply)

                if parsed is None:
                    shown, verdict = '-', 'ответа нет'
                else:
                    header, echoed, status = parsed
                    shown = f'{header:02x} {echoed:02x} .. {status:02x}'
                    if header != protocol.PACKET_HEADER:
                        verdict = 'мусор в ответе'
                    elif echoed != command:
                        verdict = f'эхо чужой команды 0x{echoed:02x}'
                    elif status == protocol.STATUS_OK:
                        verdict = 'ПОДДЕРЖИВАЕТСЯ'
                        supported.append(name)
                    else:
                        verdict = f'отклонена, статус 0x{status:02x}'

                row = f'{name:<22} 0x{command:02x}  {shown:<14} {verdict}   ({note})'
                print(row)
                lines.append(row)
                time.sleep(0.05)
    except HidrawError as exc:
        print(f'Ошибка доступа: {exc}', file=sys.stderr)
        return 1

    print()
    sync = [n for n in supported if n.startswith('LED_SYNC')]
    if len(sync) == 3:
        print('Все три команды LED_SYNC приняты — потоковый режим, скорее всего, '
              'есть. Дальше надо проверить, какие данные он ждёт.')
    elif sync:
        print(f'Принято частично: {", ".join(sync)}. Нужен более осторожный разбор.')
    else:
        print('LED_SYNC не поддерживается. Значит произвольные цвета можно задавать '
              'только через запись во флеш, а её нельзя гонять в цикле.')

    if args.log:
        log_note(args.log, f'Опрос поддержки команд ({target.bus_name})',
                 '\n'.join(lines))
    return 0


def cmd_scan(args):
    """
    Какие вообще каналы прошивка принимает.

    Шлём один безобидный пакет GET_BASIC_INFO разными способами и смотрим на
    errno. Всё идёт по control-каналу (SET_REPORT), то есть мимо предполагаемого
    OTA-канала: обычный write() в 0xb2 сюда не входит, он живёт в try-output.

    Интересен любой исход, кроме EIO: он означает, что кадр не приняли.

    ВНИМАНИЕ. Проверено на живой клавиатуре 2026-08-15: один отвергнутый
    SET_REPORT роняет HID-сессию целиком, после чего клавиатуру приходится
    будить руками. Полный прогон -- это десять таких разрывов подряд. Поэтому
    команда закрыта флагом. Подробности в notes.md.
    """
    if not args.i_accept_disconnect:
        print('Каждое отвергнутое сочетание роняет HID-сессию клавиатуры: '
              'она пропадает из системы, и поднять её можно только физически '
              '(нажать клавишу или передёрнуть тумблер).')
        print('Прогон -- до десяти таких разрывов подряд.')
        print()
        print('Если это осознанное решение, добавьте --i-accept-disconnect.')
        return 1

    target = pick_node(args)
    packet = protocol.command_packet(protocol.GET_BASIC_INFO)

    attempts = []
    for report_id in (0x00, 0x01, 0xB1, 0xB2):
        attempts.append(('feature', report_id, protocol.PACKET_DATA_LENGTH))
        attempts.append(('output-ctrl', report_id, protocol.PACKET_DATA_LENGTH))
    # Тот же пакет, обрезанный под объявленный размер 41 байт.
    attempts.append(('feature', 0xB2, 41))
    attempts.append(('output-ctrl', 0xB2, 41))

    lines = []
    accepted = []
    print(f'{target.path} ({target.bus_name}): проверяю {len(attempts)} сочетаний\n')
    print(f'{"метод":<12} {"report":>7} {"размер":>7}  результат')
    print('-' * 58)

    try:
        with target.open() as handle:
            for method, report_id, size in attempts:
                payload = bytes(packet[:size])
                try:
                    if method == 'feature':
                        written = handle.send_feature(report_id, payload)
                    else:
                        written = handle.send_output_ctrl(report_id, payload)
                    verdict = f'ПРИНЯТО, {written} байт'
                    accepted.append((method, report_id, size))
                except OSError as exc:
                    name = errno.errorcode.get(exc.errno, str(exc.errno))
                    verdict = f'{name} — {exc.strerror}'
                row = (f'{method:<12} {"0x%02x" % report_id:>7} {size:>7}  {verdict}')
                print(row)
                lines.append(row)
                time.sleep(0.05)
    except HidrawError as exc:
        print(f'Ошибка доступа: {exc}', file=sys.stderr)
        return 1

    print()
    if accepted:
        print('Прошивка что-то приняла:')
        for method, report_id, size in accepted:
            print(f'  {method}, report 0x{report_id:02x}, {size} байт')
        print('Это кандидат на рабочий транспорт -- дальше try-feature с этими '
              'параметрами.')
    else:
        print('Все сочетания отвергнуты. Прошивка BT-модуля не принимает '
              'SET_REPORT ни в каком виде.')

    if args.log:
        log_note(args.log, f'scan control-канала ({target.bus_name})',
                 '\n'.join(lines))
    return 0 if accepted else 2


def cmd_dry_run(args):
    """Собрать последовательность и показать её, ничего не отправляя."""
    steps = build_test_sequence(args)
    channel = transport.RecordingTransport()
    protocol.run_sequence(channel, steps, delay=0)
    print(f'Шагов: {len(steps)}, отправок: {len(channel.sent)}, '
          f'чтений: {channel.reads}')
    print()
    for step, payload in zip((s for s in steps if s.kind == 'send'), channel.sent):
        nonzero = sum(1 for b in payload if b)
        print(f'--- {step.label} ({nonzero} ненулевых байт) ---')
        if args.verbose or nonzero:
            print(hexdump(payload))
        print()
    return 0


def add_common_options(parser):
    """
    Общие флаги. Живут только на подкомандах: у --log есть необязательный
    аргумент, и на корневом парсере он съедал бы имя подкоманды
    (`probe.py --log info` -> log='info').
    """
    parser.add_argument('--path', help='конкретная hidraw-нода, например /dev/hidraw1')
    parser.add_argument('--prefer', choices=('usb', 'bluetooth', 'any'),
                        default='bluetooth',
                        help='какой транспорт выбирать, если нод несколько')
    parser.add_argument('--log', nargs='?', const=DEFAULT_LOG, default=None,
                        help=f'дописывать результаты в журнал (по умолчанию {DEFAULT_LOG})')


def main():
    parser = argparse.ArgumentParser(
        description='Исследование каналов подсветки Keychron K3 v2',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    common = argparse.ArgumentParser(add_help=False)
    add_common_options(common)

    sub = parser.add_subparsers(dest='command', required=True)

    def add(name, help_text):
        return sub.add_parser(name, help=help_text, parents=[common])

    add('info', 'ноды и сводка по дескриптору').set_defaults(func=cmd_info)
    add('descriptor', 'полный разбор дескриптора').set_defaults(func=cmd_descriptor)

    listen = add('listen', 'слушать входящие репорты')
    listen.add_argument('--only', type=lambda s: [int(x, 0) for x in s.split(',')],
                        help='показывать только эти report id, например 0xb1')
    listen.add_argument('--raw-keys', action='store_true',
                        help='показывать и содержимое репортов с кодами клавиш '
                             '(по умолчанию скрыто -- это всё, что набирают)')
    listen.add_argument('--seconds', type=int, default=0,
                        help='остановиться через N секунд (0 -- до Ctrl+C)')
    listen.set_defaults(func=cmd_listen)

    add('leds', 'перебрать штатный LED-репорт').set_defaults(func=cmd_leds)
    commands = add('commands', 'какие команды протокола поддерживаются')
    commands.add_argument('--force-bluetooth', action='store_true',
                          help='не отказываться, если нода не USB')
    commands.set_defaults(func=cmd_commands)

    scan = add('scan', 'какие каналы прошивка принимает (роняет связь)')
    scan.add_argument('--i-accept-disconnect', action='store_true')
    scan.set_defaults(func=cmd_scan)

    feature = add('try-feature', 'протокол через feature-репорты')
    feature.add_argument('--report-id', type=lambda s: int(s, 0), default=0x00)
    feature.add_argument('--info-only', action='store_true',
                         help='только GET_BASIC_INFO, без установки режима')
    feature.set_defaults(func=cmd_try_feature)

    output = add('try-output', 'протокол через output-репорт (риск)')
    output.add_argument('--report-id', type=lambda s: int(s, 0), default=0xB2)
    output.add_argument('--payload-size', type=int, default=41)
    output.add_argument('--i-accept-risk', action='store_true')
    output.set_defaults(func=cmd_try_output)

    dry = add('dry-run', 'показать пакеты, ничего не отправляя')
    dry.add_argument('--verbose', action='store_true')
    dry.set_defaults(func=cmd_dry_run)

    args = parser.parse_args()
    try:
        return args.func(args)
    except device.KeyboardNotFound as exc:
        print(f'Ошибка: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
