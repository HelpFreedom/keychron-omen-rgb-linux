# SPDX-License-Identifier: GPL-3.0-or-later
"""
Палитра из pywal и её подготовка для подсветки.

Цвета pywal подобраны для экрана: их читают на фоне обоев, поэтому они часто
приглушённые. На светодиодах такое выглядит грязно-серым и тусклым -- цвет
вроде #4A5853 глазом воспринимается почти как выключенная клавиша.

Поэтому цвета проходят подготовку: оттенок сохраняется (именно он связывает
клавиатуру с картинкой), а насыщенность и яркость поднимаются до уровня,
который светодиод показывает внятно.
"""

import colorsys
import json
import os
import pwd


def user_home():
    """
    Домашний каталог того, кто на самом деле работает.

    Под sudo `~` разворачивается в /root, а палитра pywal лежит у обычного
    пользователя. Поэтому смотрим, от чьего имени вызвали sudo.
    """
    sudo_user = os.environ.get('SUDO_USER')
    if sudo_user and os.geteuid() == 0:
        try:
            return pwd.getpwnam(sudo_user).pw_dir
        except KeyError:
            pass
    return os.path.expanduser('~')


DEFAULT_COLORS_JSON = os.path.join(user_home(), '.cache/wal/colors.json')

# Какие записи палитры брать. color0 -- это фон, почти всегда почти чёрный;
# color7/8/15 -- оттенки текста, обычно белёсые; color9-14 у pywal дублируют
# color1-6. Осмысленные акценты живут в color1..color6.
ACCENT_KEYS = ['color1', 'color2', 'color3', 'color4', 'color5', 'color6']

# Пороги подготовки.
#
# Насыщенность решает всё. Светодиод -- источник света, а не краска на бумаге:
# при высокой яркости и средней насыщенности он показывает почти белый, потому
# что во всех трёх каналах много энергии. Цвет вроде (255, 217, 115) на экране
# читается золотым, а на клавише -- белёсым. Поэтому насыщенность поднимаем
# почти в потолок, а за общую яркость отвечает отдельное поле протокола.
MIN_SATURATION = 0.90
MIN_VALUE = 1.00

# Цвет, у которого насыщенность ниже этого порога, считается серым: у него нет
# осмысленного оттенка, и поднимать его нечем -- получится случайный цвет.
GRAY_SATURATION = 0.08


class PaletteError(RuntimeError):
    pass


def parse_hex(text):
    """'#RRGGBB' или 'RRGGBB' -> (r, g, b)."""
    value = text.strip().lstrip('#')
    if len(value) == 3:
        value = ''.join(c * 2 for c in value)
    if len(value) != 6:
        raise PaletteError(f'непонятный цвет: {text!r}')
    try:
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        raise PaletteError(f'непонятный цвет: {text!r}') from None


def to_hex(color):
    return '#%02x%02x%02x' % tuple(color)


def load_colors(path=DEFAULT_COLORS_JSON):
    """
    Прочитать colors.json, который pywal кладёт после смены обоев.

    Возвращает (обои, {имя: (r,g,b)}).
    """
    try:
        with open(path) as handle:
            data = json.load(handle)
    except OSError as exc:
        raise PaletteError(f'не читается {path}: {exc}') from None
    except ValueError as exc:
        raise PaletteError(f'{path} -- битый JSON: {exc}') from None

    raw = data.get('colors') or {}
    if not raw:
        raise PaletteError(f'в {path} нет раздела colors')

    colors = {}
    for name, value in raw.items():
        try:
            colors[name] = parse_hex(value)
        except PaletteError:
            continue
    special = data.get('special') or {}
    for name, value in special.items():
        try:
            colors[name] = parse_hex(value)
        except PaletteError:
            continue

    return data.get('wallpaper', ''), colors


def condition(color, min_saturation=MIN_SATURATION, min_value=MIN_VALUE):
    """
    Поднять цвет до читаемого на светодиоде, сохранив оттенок.

    Серые цвета возвращаются как есть: у них нет оттенка, и «поднимать»
    там нечего -- вышел бы произвольный цвет, не имеющий отношения к обоям.
    """
    red, green, blue = (c / 255.0 for c in color)
    hue, saturation, value = colorsys.rgb_to_hsv(red, green, blue)

    if saturation < GRAY_SATURATION:
        # почти серый: оставляем как есть, только не даём ему быть чёрным
        value = max(value, 0.5)
        red, green, blue = colorsys.hsv_to_rgb(hue, saturation, value)
        return tuple(min(255, round(c * 255)) for c in (red, green, blue))

    saturation = max(saturation, min_saturation)
    value = max(value, min_value)
    red, green, blue = colorsys.hsv_to_rgb(hue, saturation, value)
    return tuple(min(255, round(c * 255)) for c in (red, green, blue))


def hue_of(color):
    red, green, blue = (c / 255.0 for c in color)
    return colorsys.rgb_to_hsv(red, green, blue)[0]


def saturation_of(color):
    red, green, blue = (c / 255.0 for c in color)
    return colorsys.rgb_to_hsv(red, green, blue)[1]


def _dedupe_by_hue(colors, min_distance=0.04):
    """
    Выбросить цвета, чей оттенок почти совпадает с уже взятым.

    Палитры pywal часто содержат несколько близких оттенков одного цвета;
    на клавиатуре они неотличимы и только съедают разнообразие.
    """
    kept = []
    for color in colors:
        hue = hue_of(color)
        if saturation_of(color) < GRAY_SATURATION:
            # серые между собой по оттенку не сравниваются
            if any(saturation_of(k) < GRAY_SATURATION for k in kept):
                continue
            kept.append(color)
            continue
        clash = False
        for other in kept:
            if saturation_of(other) < GRAY_SATURATION:
                continue
            distance = abs(hue - hue_of(other))
            distance = min(distance, 1.0 - distance)   # оттенок цикличен
            if distance < min_distance:
                clash = True
                break
        if not clash:
            kept.append(color)
    return kept


def build_palette(colors, keys=None, prepare=True, dedupe=True,
                  min_saturation=MIN_SATURATION):
    """
    Собрать палитру подсветки из разбора pywal.

    Возвращает список цветов в порядке ключей. Список никогда не пуст:
    если после отсева ничего не осталось, берётся белый.
    """
    keys = keys or ACCENT_KEYS
    picked = [colors[key] for key in keys if key in colors]
    if prepare:
        picked = [condition(c, min_saturation=min_saturation) for c in picked]
    if dedupe:
        picked = _dedupe_by_hue(picked)
    if not picked:
        picked = [(255, 255, 255)]
    return picked


def mix(first, second, ratio):
    """
    Смешать два цвета. ratio=0 даёт первый, ratio=1 -- второй.

    Смешиваем в HSV по кратчайшей дуге оттенка, а не покомпонентно в RGB:
    линейная интерпляция RGB между, скажем, красным и зелёным проходит через
    грязно-жёлтый с провалом яркости, что на светодиодах особенно заметно.
    """
    import colorsys
    h1, s1, v1 = colorsys.rgb_to_hsv(*(c / 255.0 for c in first))
    h2, s2, v2 = colorsys.rgb_to_hsv(*(c / 255.0 for c in second))

    delta = h2 - h1
    if delta > 0.5:
        delta -= 1.0
    elif delta < -0.5:
        delta += 1.0
    hue = (h1 + delta * ratio) % 1.0

    saturation = s1 + (s2 - s1) * ratio
    value = v1 + (v2 - v1) * ratio
    red, green, blue = colorsys.hsv_to_rgb(hue, saturation, value)
    return tuple(min(255, max(0, round(c * 255))) for c in (red, green, blue))


def sample_gradient(colors, position):
    """
    Точка на замкнутом градиенте из палитры.

    position -- вещественное число, дробная часть задаёт место на круге.
    Градиент замкнут: после последнего цвета плавно возвращаемся к первому,
    иначе анимация дёргалась бы на стыке.
    """
    if not colors:
        return (255, 255, 255)
    if len(colors) == 1:
        return colors[0]

    count = len(colors)
    scaled = (position % 1.0) * count
    index = int(scaled) % count
    return mix(colors[index], colors[(index + 1) % count], scaled - int(scaled))


def dominant_color(colors, keys=None, prepare=True,
                   min_saturation=MIN_SATURATION):
    """
    Главный цвет обоев: самый насыщенный из исходных акцентов.

    Считать насыщенность надо ДО подготовки. После неё она у всех поднята до
    общего порога, и выбор по ней превращается в «первый попавшийся».
    """
    keys = keys or ACCENT_KEYS
    picked = [colors[key] for key in keys if key in colors]
    if not picked:
        return (255, 255, 255)
    best = max(picked, key=saturation_of)
    return condition(best, min_saturation=min_saturation) if prepare else best
