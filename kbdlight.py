#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Управление подсветкой Keychron K3 v2 (K3E3).

    kbdlight.py list
    kbdlight.py off
    kbdlight.py static --color '#ff3300' --brightness 12
    kbdlight.py effect breathing --speed 8 --brightness 15
    kbdlight.py effect rainbow-wave --direction left
    kbdlight.py custom --map keys.json
    kbdlight.py status

Протокол требует передавать таблицу всех 20 эффектов целиком, поэтому настройки
каждого эффекта хранятся в ~/.config/keychron-k3/state.json: иначе каждая
команда затирала бы то, что настроено с клавиатуры или предыдущим вызовом.

Прежде чем этим пользоваться, надо знать, какой транспорт работает.
По USB это feature-репорты. По Bluetooth -- выясняется через probe.py.
"""

import argparse
import errno
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from keychron import device, layout, palette, protocol, transport
from keychron.hidraw import HidrawError

CONFIG_DIR = os.path.join(
    os.environ.get('XDG_CONFIG_HOME', os.path.expanduser('~/.config')),
    'keychron-k3')
STATE_PATH = os.path.join(CONFIG_DIR, 'state.json')


# --- состояние -------------------------------------------------------

def load_state():
    """Настройки всех эффектов плюс активный режим."""
    state = {
        'active': 'static',
        'effects': {e.slug: protocol.EffectSettings().to_dict()
                    for e in protocol.ALL_EFFECTS},
        'custom_colors': None,
    }
    try:
        with open(STATE_PATH) as handle:
            stored = json.load(handle)
    except (OSError, ValueError):
        return state

    state['active'] = stored.get('active', state['active'])
    state['custom_colors'] = stored.get('custom_colors')
    for slug, values in (stored.get('effects') or {}).items():
        if slug in state['effects']:
            state['effects'][slug] = values
    return state


def save_state(state):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(STATE_PATH, 'w') as handle:
        json.dump(state, handle, indent=2)


def settings_from_state(state):
    return {slug: protocol.EffectSettings.from_dict(values)
            for slug, values in state['effects'].items()}


# --- разбор аргументов -----------------------------------------------

def parse_color(text):
    """'#ff3300', 'ff3300', '255,51,0' или имя цвета."""
    named = {
        'red': (255, 0, 0), 'green': (0, 255, 0), 'blue': (0, 0, 255),
        'white': (255, 255, 255), 'yellow': (255, 255, 0),
        'cyan': (0, 255, 255), 'magenta': (255, 0, 255),
        'orange': (255, 96, 0), 'purple': (128, 0, 255),
    }
    key = text.strip().lower()
    if key in named:
        return named[key]
    if ',' in key:
        parts = [int(p) for p in key.split(',')]
        if len(parts) != 3:
            raise argparse.ArgumentTypeError('нужно три компоненты: R,G,B')
        return tuple(max(0, min(255, p)) for p in parts)
    key = key.lstrip('#')
    if len(key) == 3:
        key = ''.join(c * 2 for c in key)
    if len(key) != 6:
        raise argparse.ArgumentTypeError(f'непонятный цвет: {text}')
    try:
        return tuple(int(key[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        raise argparse.ArgumentTypeError(f'непонятный цвет: {text}')


def parse_saturation(text):
    value = float(text)
    if not 0.0 <= value <= 1.0:
        raise argparse.ArgumentTypeError('насыщенность задаётся числом от 0 до 1')
    return value


def parse_level(text):
    value = int(text)
    if not protocol.MIN_BRIGHTNESS <= value <= protocol.MAX_BRIGHTNESS:
        raise argparse.ArgumentTypeError(
            f'значение {value} вне диапазона '
            f'{protocol.MIN_BRIGHTNESS}..{protocol.MAX_BRIGHTNESS}')
    return value


# --- отправка --------------------------------------------------------

def open_transport(args):
    node = device.find_keyboard(prefer=args.prefer)
    handle = node.open()
    if args.transport == 'feature':
        channel = transport.FeatureTransport(handle, report_id=args.report_id)
    else:
        channel = transport.OutputTransport(
            handle, report_id=args.report_id or 0xB2, max_payload=41)
    return node, handle, channel


def apply_mode(args, state, slug):
    settings = settings_from_state(state)
    per_led = None
    if slug == 'custom':
        per_led = state.get('custom_colors')

    steps = protocol.build_set_mode_sequence(slug, settings, per_led)

    if args.dry_run:
        channel = transport.RecordingTransport()
        protocol.run_sequence(channel, steps, delay=0)
        print(f'Сухой прогон: {len(channel.sent)} пакетов, режим {slug}')
        return 0

    try:
        node, handle, channel = open_transport(args)
    except device.KeyboardNotFound as exc:
        print(f'Ошибка: {exc}', file=sys.stderr)
        return 1
    except HidrawError as exc:
        print(f'Ошибка доступа: {exc}', file=sys.stderr)
        return 1

    try:
        protocol.run_sequence(channel, steps)
    except OSError as exc:
        name = errno.errorcode.get(exc.errno, exc.errno)
        print(f'Ошибка обмена ({node.bus_name}, транспорт {channel.name}): '
              f'{name} — {exc.strerror}', file=sys.stderr)
        return 1
    finally:
        handle.close()

    state['active'] = slug
    save_state(state)
    print(f'Режим {slug} отправлен через {node.path} ({node.bus_name}, '
          f'транспорт {channel.name}).')
    return 0


# --- команды ---------------------------------------------------------

def cmd_list(args):
    print('Доступные режимы:\n')
    for effect in protocol.ALL_EFFECTS:
        caps = []
        if effect.supports(protocol.HAS_MODE_SPECIFIC_COLOR):
            caps.append('цвет')
        if effect.supports(protocol.HAS_PER_LED_COLOR):
            caps.append('цвет по клавишам')
        if effect.supports(protocol.HAS_BRIGHTNESS):
            caps.append('яркость')
        if effect.supports(protocol.HAS_SPEED):
            caps.append('скорость')
        if effect.supports(protocol.HAS_DIRECTION_LR):
            caps.append('направление влево/вправо')
        if effect.supports(protocol.HAS_DIRECTION_UD):
            caps.append('направление вверх/вниз')
        print(f'  {effect.slug:<28} 0x{effect.value:02x}  {effect.name}')
        if caps:
            print(f'  {"":<28}       {", ".join(caps)}')
    return 0


def cmd_status(args):
    state = load_state()
    print(f'Активный режим по нашим записям: {state["active"]}')
    print(f'Состояние хранится в {STATE_PATH}')
    print()
    try:
        nodes = device.find_keyboards()
    except Exception as exc:
        print(f'Клавиатура не найдена: {exc}')
        return 1
    if not nodes:
        print('Клавиатура не найдена.')
        return 1
    for node in nodes:
        readable = os.access(node.path, os.R_OK | os.W_OK)
        access = 'доступна' if readable else 'НЕТ ПРАВ (нужно udev-правило)'
        print(f'  {node.path}  {node.bus_name:<9}  {access}')
    return 0


def cmd_off(args):
    state = load_state()
    return apply_mode(args, state, 'off')


def cmd_static(args):
    state = load_state()
    entry = state['effects']['static']
    if args.color:
        entry['color'] = list(args.color)
    if args.brightness is not None:
        entry['brightness'] = args.brightness
    return apply_mode(args, state, 'static')


def cmd_effect(args):
    state = load_state()
    if args.name not in protocol.EFFECTS_BY_SLUG:
        print(f'Неизвестный режим: {args.name}. Список: kbdlight.py list',
              file=sys.stderr)
        return 1
    effect = protocol.EFFECTS_BY_SLUG[args.name]
    entry = state['effects'][args.name]

    if args.color:
        if not effect.supports(protocol.HAS_MODE_SPECIFIC_COLOR):
            print(f'У режима {args.name} нет своего цвета, --color игнорируется.')
        else:
            entry['color'] = list(args.color)
    if args.brightness is not None:
        entry['brightness'] = args.brightness
    if args.speed is not None:
        if not effect.supports(protocol.HAS_SPEED):
            print(f'У режима {args.name} нет скорости, --speed игнорируется.')
        else:
            entry['speed'] = args.speed
    if args.direction:
        if not effect.has_direction:
            print(f'У режима {args.name} нет направления, --direction игнорируется.')
        else:
            entry['direction'] = protocol.DIRECTION_NAMES[args.direction]
    if args.random_color:
        entry['random_color'] = True

    return apply_mode(args, state, args.name)


def cmd_custom(args):
    """
    Свой цвет каждой клавише.

    Файл -- это {"имя клавиши": "#rrggbb"}, необязательный ключ "default"
    задаёт цвет остальных клавиш. Имена см. kbdlight.py keys.
    """
    state = load_state()

    try:
        with open(args.map) as handle:
            mapping = json.load(handle)
    except (OSError, ValueError) as exc:
        print(f'Не читается {args.map}: {exc}', file=sys.stderr)
        return 1

    default = mapping.pop('default', None)
    base = parse_color(default) if default else (0, 0, 0)
    colors = [base] * layout.LED_COUNT

    for key, value in mapping.items():
        index = layout.NAME_TO_LED.get(key)
        if index is None:
            print(f'Неизвестная клавиша: {key} (см. kbdlight.py keys)',
                  file=sys.stderr)
            return 1
        colors[index] = parse_color(value)

    state['custom_colors'] = [list(c) for c in colors]
    if args.brightness is not None:
        state['effects']['custom']['brightness'] = args.brightness
    return apply_mode(args, state, 'custom')


def scatter_colors(palette_colors, wallpaper, led_count):
    """
    Разбросать цвета палитры по клавишам.

    Зерно берётся от имени файла обоев: одна и та же картинка всегда даёт одну
    и ту же раскладку, а новая -- новую. Иначе каждый вызов перетасовывал бы
    клавиатуру, и она мигала бы при любом чихе конвейера.

    Соседние по матрице клавиши стараемся не красить одинаково: случайный
    выбор кучкует цвета, и вместо россыпи получаются пятна.
    """
    rng = random.Random(f'keychron-k3:{wallpaper}')
    colors = [None] * led_count

    for row in layout.MATRIX:
        for column, led in enumerate(row):
            if led is None:
                continue
            forbidden = set()
            if column > 0 and row[column - 1] is not None:
                forbidden.add(colors[row[column - 1]])
            choices = [c for c in palette_colors if c not in forbidden]
            colors[led] = rng.choice(choices or palette_colors)

    # на всякий случай: клавиша, не попавшая в матрицу, не должна остаться тёмной
    for index, color in enumerate(colors):
        if color is None:
            colors[index] = rng.choice(palette_colors)
    return colors


def cmd_wallpaper(args):
    """Подсветка по палитре текущих обоев."""
    try:
        wallpaper, colors = palette.load_colors(args.colors_json)
    except palette.PaletteError as exc:
        print(f'Ошибка: {exc}', file=sys.stderr)
        return 1

    palette_colors = palette.build_palette(
        colors, prepare=not args.raw_colors, min_saturation=args.saturation)
    main_color = palette.dominant_color(
        colors, prepare=not args.raw_colors, min_saturation=args.saturation)

    print(f'обои:    {wallpaper or "(не указаны)"}')
    print(f'палитра: {" ".join(palette.to_hex(c) for c in palette_colors)}')
    print(f'главный: {palette.to_hex(main_color)}')

    state = load_state()
    brightness = args.brightness if args.brightness is not None else protocol.MAX_BRIGHTNESS

    if args.mode == 'scatter':
        per_led = scatter_colors(palette_colors, wallpaper, layout.LED_COUNT)
        state['custom_colors'] = [list(c) for c in per_led]
        state['effects']['custom']['brightness'] = brightness
        print(f'режим:   scatter -- {len(palette_colors)} цветов вразброс '
              f'по {layout.LED_COUNT} клавишам')
        return apply_mode(args, state, 'custom')

    effect = protocol.EFFECTS_BY_SLUG.get(args.effect)
    if effect is None or effect.slug in ('custom', 'off'):
        print(f'Неизвестный эффект: {args.effect}. Список: kbdlight.py list',
              file=sys.stderr)
        return 1
    if not effect.supports(protocol.HAS_MODE_SPECIFIC_COLOR):
        print(f'Эффект {effect.slug} не принимает свой цвет — для режима glow '
              f'он не годится. Подойдут, например: sparkle, rain, breathing, '
              f'keystroke-ripples.', file=sys.stderr)
        return 1

    entry = state['effects'][effect.slug]
    entry['color'] = list(main_color)
    entry['brightness'] = brightness
    if args.speed is not None:
        entry['speed'] = args.speed
    print(f'режим:   glow -- аппаратный эффект {effect.slug} '
          f'цветом {palette.to_hex(main_color)}')
    return apply_mode(args, state, effect.slug)


def cmd_keys(args):
    print(f'{layout.LED_COUNT} клавиш, матрица {layout.WIDTH}x{layout.HEIGHT}:\n')
    for row in layout.MATRIX:
        cells = []
        for led in row:
            cells.append('.' if led is None else layout.LED_NAMES[led])
        print('  ' + '  '.join(f'{c:<16}' for c in cells))
    return 0


def main():
    parser = argparse.ArgumentParser(
        description='Подсветка Keychron K3 v2 (K3E3)',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__)
    parser.add_argument('--prefer', choices=('usb', 'bluetooth', 'any'),
                        default='usb',
                        help='какой транспорт предпочесть, если нод несколько')
    parser.add_argument('--transport', choices=('feature', 'output'),
                        default='feature')
    parser.add_argument('--report-id', type=lambda s: int(s, 0), default=0x00)
    parser.add_argument('--dry-run', action='store_true',
                        help='собрать пакеты, но ничего не отправлять')

    sub = parser.add_subparsers(dest='command', required=True)

    sub.add_parser('list', help='список режимов').set_defaults(func=cmd_list)
    sub.add_parser('keys', help='имена клавиш для custom').set_defaults(func=cmd_keys)
    sub.add_parser('status', help='что найдено и есть ли права').set_defaults(func=cmd_status)
    sub.add_parser('off', help='выключить подсветку').set_defaults(func=cmd_off)

    static = sub.add_parser('static', help='ровный цвет')
    static.add_argument('--color', type=parse_color)
    static.add_argument('--brightness', type=parse_level)
    static.set_defaults(func=cmd_static)

    effect = sub.add_parser('effect', help='аппаратный эффект')
    effect.add_argument('name')
    effect.add_argument('--color', type=parse_color)
    effect.add_argument('--brightness', type=parse_level)
    effect.add_argument('--speed', type=parse_level)
    effect.add_argument('--direction', choices=tuple(protocol.DIRECTION_NAMES))
    effect.add_argument('--random-color', action='store_true')
    effect.set_defaults(func=cmd_effect)

    custom = sub.add_parser('custom', help='цвет по клавишам из json')
    custom.add_argument('--map', required=True)
    custom.add_argument('--brightness', type=parse_level)
    custom.set_defaults(func=cmd_custom)

    wall = sub.add_parser('wallpaper', help='подсветка по палитре текущих обоев')
    wall.add_argument('--mode', choices=('scatter', 'glow'), default='scatter',
                      help='scatter -- вся палитра вразброс по клавишам; '
                           'glow -- аппаратный эффект главным цветом')
    wall.add_argument('--effect', default='sparkle',
                      help='какой эффект использовать в режиме glow')
    wall.add_argument('--speed', type=parse_level)
    wall.add_argument('--brightness', type=parse_level)
    wall.add_argument('--colors-json', default=palette.DEFAULT_COLORS_JSON,
                      help='откуда брать палитру')
    wall.add_argument('--raw-colors', action='store_true',
                      help='не поднимать насыщенность и яркость палитры')
    wall.add_argument('--saturation', type=parse_saturation,
                      default=palette.MIN_SATURATION,
                      help='нижний порог насыщенности, 0..1. Ниже 0.7 цвета '
                           'на светодиодах выглядят белёсыми '
                           f'(по умолчанию {palette.MIN_SATURATION})')
    wall.set_defaults(func=cmd_wallpaper)

    args = parser.parse_args()
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
