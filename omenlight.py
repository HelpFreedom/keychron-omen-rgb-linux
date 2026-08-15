#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Подсветка встроенной клавиатуры HP OMEN: четыре зоны.

    sudo python3 omenlight.py caps            что говорит прошивка о клавиатуре
    sudo python3 omenlight.py read            текущие цвета зон -- ничего не меняет
    sudo python3 omenlight.py set '#ff0000' '#00ff00' '#0000ff' '#ffff00'
    sudo python3 omenlight.py set --all '#ff3300'
    sudo python3 omenlight.py brightness 80
    sudo python3 omenlight.py wallpaper       цвета из палитры текущих обоев

Нужен root: /proc/acpi/call доступен только ему.

Команды caps и read ничего не меняют -- с них и стоит начинать.
"""

import argparse
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from keychron import palette
from omen import acpi_call, wmi


def parse_color(text):
    try:
        return palette.parse_hex(text)
    except palette.PaletteError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def show_zones(zones, title='зоны'):
    print(f'{title}:')
    for index, color in enumerate(zones):
        print(f'  зона {index}: {palette.to_hex(color)}  rgb{color}')


def cmd_caps(args):
    caps = wmi.capabilities()
    print(f'ответ прошивки: {caps["raw"].hex(" ")}')
    print(f'четыре зоны:    {"да" if caps["four_zone"] else "НЕТ"}')
    print(f'код типа:       {caps["code"]}')
    if not caps['four_zone']:
        print()
        print('Прошивка сообщает, что четырёхзонной подсветки нет.')
        print('Дальше идти нет смысла: запись цветов ничего не даст.')
        return 2
    return 0


def cmd_read(args):
    state, received = wmi.read_state()
    complete = wmi.zones_readable(received)
    zones = wmi.zones_from_state(state)

    print(f'получено {received} байт из {wmi.STATE_SIZE} '
          f'(acpi_call обрезает вывод), целых зон: {complete}')
    print()
    print('текущие цвета:')
    for index, color in enumerate(zones):
        if index < complete:
            print(f'  зона {index}: {palette.to_hex(color)}  rgb{color}')
        else:
            print(f'  зона {index}: не поместилась в ответ')

    if args.verbose:
        print()
        print(f'блок состояния, первые {received} байт:')
        for offset in range(0, received, 16):
            chunk = state[offset:min(offset + 16, received)]
            mark = ''
            if offset <= wmi.ZONE_OFFSET < offset + 16:
                mark = '   <-- здесь начинаются зоны'
            print(f'  {offset:03d}: ' + ' '.join(f'{b:02x}' for b in chunk) + mark)
    try:
        print(f'\nяркость: {wmi.read_brightness()}')
    except wmi.WmiError as exc:
        print(f'\nяркость не прочиталась: {exc}')
    return 0


def cmd_set(args):
    if args.all:
        colors = [args.all] * wmi.ZONE_COUNT
    elif args.colors:
        if len(args.colors) != wmi.ZONE_COUNT:
            print(f'Нужно ровно {wmi.ZONE_COUNT} цвета либо --all',
                  file=sys.stderr)
            return 1
        colors = args.colors
    else:
        print('Укажите четыре цвета либо --all', file=sys.stderr)
        return 1

    wmi.write_zones(colors)
    show_zones(colors, 'отправлено')
    return 0


def cmd_brightness(args):
    current = wmi.read_brightness()
    print(f'было: {current}')
    wmi.write_brightness(args.value)
    print(f'стало: {wmi.read_brightness()}')
    return 0


def cmd_wallpaper(args):
    """Раскрасить четыре зоны цветами палитры текущих обоев."""
    wallpaper, colors = palette.load_colors(args.colors_json)
    palette_colors = palette.build_palette(colors, min_saturation=args.saturation)

    print(f'обои:    {wallpaper or "(не указаны)"}')
    print(f'палитра: {" ".join(palette.to_hex(c) for c in palette_colors)}')

    # Зон четыре, цветов в палитре может быть меньше или больше -- растягиваем
    # по кругу, чтобы соседние зоны по возможности отличались.
    zones = [palette_colors[i % len(palette_colors)] for i in range(wmi.ZONE_COUNT)]

    show_zones(zones, 'раскладка по зонам')
    if args.dry_run:
        print('\nсухой прогон: ничего не отправлено')
        return 0
    wmi.write_zones(zones)
    print('\nотправлено.')
    return 0


class ZoneDrift:
    """
    Одна зона, живущая сама по себе.

    Держит текущий цвет, цель и время перехода. Когда переход закончен,
    выбирает новую цель из палитры и новую длительность. Зоны между собой
    не связаны, поэтому согласованной волны не возникает -- цвета меняются
    вразнобой, как и просили.
    """

    def __init__(self, colors, rng, min_time, max_time):
        self.colors = colors
        self.rng = rng
        self.min_time = min_time
        self.max_time = max_time
        self.current = rng.choice(colors)
        self.target = self.current
        self.started = 0.0
        self.duration = 0.0
        self._pick_target(0.0)

    def _pick_target(self, now):
        choices = [c for c in self.colors if c != self.current] or self.colors
        self.target = self.rng.choice(choices)
        self.started = now
        self.duration = self.rng.uniform(self.min_time, self.max_time)

    def color_at(self, now):
        if self.duration <= 0:
            return self.target
        ratio = (now - self.started) / self.duration
        if ratio >= 1.0:
            self.current = self.target
            self._pick_target(now)
            return self.current
        return palette.mix(self.current, self.target, ratio)


def cmd_animate(args):
    """
    Плавная смена цветов палитры по зонам.

    На Keychron такое невозможно: там задание цвета -- запись во флеш с
    ресурсом в десятки тысяч циклов. Здесь цвета зон лежат в обычной
    системной памяти (OperationRegion H2RA, SystemMemory 0xFE400000),
    и запись ничего не изнашивает.

    Зон всего четыре: подсветка этого ноутбука зонная, а не по клавишам --
    поле LRGB в прошивке имеет ширину 96 бит, то есть 4 зоны по 3 байта.
    """
    # При запуске из системного сервиса палитры может ещё не быть: pywal
    # отрабатывает после того, как поднимется графика. Ждём, а не падаем.
    while True:
        try:
            wallpaper, colors = palette.load_colors(args.colors_json)
            palette_colors = palette.build_palette(
                colors, min_saturation=args.saturation)
            break
        except palette.PaletteError as exc:
            if not args.wait_for_palette:
                raise
            print(f'жду палитру: {exc}', flush=True)
            time.sleep(5)

    print(f'обои:    {wallpaper or "(не указаны)"}', flush=True)
    print(f'палитра: {" ".join(palette.to_hex(c) for c in palette_colors)}',
          flush=True)
    print(f'режим:   {args.mode}, {args.fps} кадров/с, '
          f'{"без остановки" if not args.duration else f"{args.duration} с"}',
          flush=True)
    print('Ctrl+C -- выход', flush=True)
    print(flush=True)

    rng = random.Random(args.seed)
    drifts = [ZoneDrift(palette_colors, rng, args.min_time, args.max_time)
              for _ in range(wmi.ZONE_COUNT)]

    if args.brightness is not None:
        try:
            wmi.write_brightness(args.brightness)
        except wmi.WmiError as exc:
            print(f'яркость не задалась: {exc}')

    delay = 1.0 / max(1, args.fps)
    started = time.monotonic()
    frames = 0
    slowest = 0.0

    def palette_mtime():
        try:
            return os.stat(args.colors_json).st_mtime
        except OSError:
            return None

    last_mtime = palette_mtime()
    next_check = 0.0

    try:
        while True:
            now = time.monotonic()
            if args.duration and now - started >= args.duration:
                break

            # Обои меняются редко, поэтому файл проверяем раз в секунду,
            # а не на каждом кадре.
            if args.watch and now >= next_check:
                next_check = now + 1.0
                mtime = palette_mtime()
                if mtime is not None and mtime != last_mtime:
                    last_mtime = mtime
                    try:
                        wallpaper, colors = palette.load_colors(args.colors_json)
                        fresh = palette.build_palette(
                            colors, min_saturation=args.saturation)
                    except palette.PaletteError as exc:
                        print(f'палитра не перечиталась: {exc}', flush=True)
                    else:
                        palette_colors = fresh
                        # Меняем палитру у существующих зон: текущий цвет
                        # остаётся, а следующая цель уже берётся из новой.
                        # Так переход к новым обоям происходит плавно.
                        for drift in drifts:
                            drift.colors = fresh
                        print(f'обои сменились: {wallpaper}', flush=True)
                        print(f'палитра: '
                              f'{" ".join(palette.to_hex(c) for c in fresh)}',
                              flush=True)

            if args.mode == 'wave':
                phase = (now - started) * args.speed
                zones = [
                    palette.sample_gradient(palette_colors,
                                            phase + index * args.spread)
                    for index in range(wmi.ZONE_COUNT)
                ]
            else:
                zones = [drift.color_at(now - started) for drift in drifts]

            frame_start = time.monotonic()
            wmi.write_zones(zones)
            spent = time.monotonic() - frame_start
            slowest = max(slowest, spent)
            frames += 1

            time.sleep(max(0.0, delay - spent))
    except KeyboardInterrupt:
        print('\nостановлено')

    elapsed = time.monotonic() - started
    print(f'\nкадров: {frames} за {elapsed:.1f} с '
          f'({frames / max(elapsed, 0.001):.1f} в секунду)')
    print(f'самая долгая запись: {slowest * 1000:.1f} мс')
    return 0


def main():
    parser = argparse.ArgumentParser(
        description='Четырёхзонная подсветка клавиатуры HP OMEN',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    sub.add_parser('caps', help='что прошивка сообщает о клавиатуре').set_defaults(
        func=cmd_caps)

    read = sub.add_parser('read', help='текущие цвета зон (ничего не меняет)')
    read.add_argument('--verbose', action='store_true',
                      help='показать весь блок состояния')
    read.set_defaults(func=cmd_read)

    setter = sub.add_parser('set', help='задать цвета зон')
    setter.add_argument('colors', nargs='*', type=parse_color)
    setter.add_argument('--all', type=parse_color, help='один цвет на все зоны')
    setter.set_defaults(func=cmd_set)

    bright = sub.add_parser('brightness', help='яркость подсветки')
    bright.add_argument('value', type=int)
    bright.set_defaults(func=cmd_brightness)

    wall = sub.add_parser('wallpaper', help='цвета из палитры текущих обоев')
    wall.add_argument('--colors-json', default=palette.DEFAULT_COLORS_JSON)
    wall.add_argument('--saturation', type=float, default=palette.MIN_SATURATION)
    wall.add_argument('--dry-run', action='store_true')
    wall.set_defaults(func=cmd_wallpaper)

    anim = sub.add_parser('animate', help='плавная смена цветов палитры по зонам')
    anim.add_argument('--mode', choices=('random', 'wave'), default='random',
                      help='random -- каждая зона меняется сама по себе; '
                           'wave -- согласованная волна по зонам')
    anim.add_argument('--duration', type=float, default=0,
                      help='сколько секунд крутить (0 -- до Ctrl+C)')
    anim.add_argument('--fps', type=int, default=20)
    anim.add_argument('--min-time', type=float, default=2.0,
                      help='самый быстрый переход между цветами, секунд')
    anim.add_argument('--max-time', type=float, default=6.0,
                      help='самый медленный переход, секунд')
    anim.add_argument('--seed', type=int, default=None,
                      help='зерно случайности, чтобы повторить картину')
    anim.add_argument('--watch', action='store_true',
                      help='подхватывать смену обоев на лету')
    anim.add_argument('--brightness', type=int, default=None,
                      help='задать яркость при старте, 0..100')
    anim.add_argument('--wait-for-palette', action='store_true',
                      help='не падать, если палитры ещё нет, а ждать её '
                           '(нужно при запуске из системного сервиса)')
    anim.add_argument('--speed', type=float, default=0.08,
                      help='для режима wave: оборотов палитры в секунду')
    anim.add_argument('--spread', type=float, default=0.25,
                      help='для режима wave: сдвиг фазы между зонами, 0..1')
    anim.add_argument('--colors-json', default=palette.DEFAULT_COLORS_JSON)
    anim.add_argument('--saturation', type=float, default=palette.MIN_SATURATION)
    anim.set_defaults(func=cmd_animate)

    args = parser.parse_args()

    # Единственная команда, которой железо не нужно, -- сухой прогон.
    needs_device = not getattr(args, 'dry_run', False)

    if needs_device and not acpi_call.available():
        print('Модуль acpi_call не загружен: sudo modprobe acpi_call',
              file=sys.stderr)
        return 1
    if needs_device and os.geteuid() != 0:
        print('Нужен root: /proc/acpi/call доступен только ему.\n'
              'Для постоянной работы поставьте сервис: sudo sh install-omen.sh',
              file=sys.stderr)
        return 1

    try:
        return args.func(args)
    except (wmi.WmiError, acpi_call.AcpiCallError) as exc:
        print(f'Ошибка: {exc}', file=sys.stderr)
        return 1
    except palette.PaletteError as exc:
        print(f'Ошибка палитры: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
