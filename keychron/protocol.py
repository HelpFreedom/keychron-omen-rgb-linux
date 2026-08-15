# SPDX-License-Identifier: GPL-3.0-or-later
"""
Протокол подсветки стоковой прошивки Keychron (K3 v2 / K3E3).

Дословный порт из OpenRGB, Controllers/KeychronKeyboardController/
KeychronKeyboardController.cpp (Morgan Guimard, GPL-2.0-or-later).

Транспорт по USB: HID feature-репорт, 65 байт = report id 0x00 + 64 байта данных.
По Bluetooth транспорт под вопросом -- этим занимается probe.py.
"""

import time

from . import layout

PACKET_DATA_LENGTH = 64
COLOR_BUF_SIZE = 576
EFFECT_PAGE_LENGTH = 16
LED_SPECIAL_EFFECT_PACKETS = 0x12
PACKET_HEADER = 0x04
EFFECT_PAGE_CHECK_CODE_L = 0xAA
EFFECT_PAGE_CHECK_CODE_H = 0x55
REPORT_ID = 0x00

INTER_PACKET_DELAY = 0.010

# --- команды ---------------------------------------------------------
COMMUNICATION_END = 0x02
GET_BASIC_INFO = 0x05
READ_KEY_DEFINITION_AREA = 0x10
WRITE_KEY_DEFINITION_AREA = 0x11
READ_LED_EFFECT_DEFINITION_AREA = 0x12
WRITE_LED_SPECIAL_EFFECT_AREA = 0x13
READ_MACRO_DEFINITION_AREA = 0x14
WRITE_MACRO_DEFINITION_AREA = 0x15
READ_GAME_MODE_AREA = 0x16
WRITE_GAME_MODE_AREA = 0x17
TURN_ON_CUSTOMIZATION = 0x18
TURN_OFF_CUSTOMIZATION = 0x19
LED_EFFECT_START = 0xF0
LED_SYNC_INITIAL = 0xF1
LED_SYNC_START = 0xF2
LED_SYNC_STOP = 0xF3
RANDOM_PACKET_START = 0xAB

# Команды, которые пишут в области определений клавиш/макросов/игрового режима.
# Мы их не трогаем: испортить раскладку куда неприятнее, чем не угадать с цветом.
FORBIDDEN_COMMANDS = frozenset({
    WRITE_KEY_DEFINITION_AREA,
    WRITE_MACRO_DEFINITION_AREA,
    WRITE_GAME_MODE_AREA,
})

# --- флаги режимов ---------------------------------------------------
HAS_RANDOM_COLOR = 1 << 0
HAS_MODE_SPECIFIC_COLOR = 1 << 1
HAS_BRIGHTNESS = 1 << 2
HAS_SPEED = 1 << 3
HAS_DIRECTION_LR = 1 << 4
HAS_DIRECTION_UD = 1 << 5
HAS_PER_LED_COLOR = 1 << 6

MIN_SPEED = 0x00
MAX_SPEED = 0x0F
MIN_BRIGHTNESS = 0x00
MAX_BRIGHTNESS = 0x0F

DIRECTION_LEFT = 0
DIRECTION_RIGHT = 1
DIRECTION_UP = 2
DIRECTION_DOWN = 3

DIRECTION_NAMES = {
    'left': DIRECTION_LEFT,
    'right': DIRECTION_RIGHT,
    'up': DIRECTION_UP,
    'down': DIRECTION_DOWN,
}

CUSTOM_MODE_VALUE = 0x00
LIGHTS_OFF_MODE_VALUE = 0x80


class Effect:
    """Описание одного аппаратного эффекта."""

    def __init__(self, slug, name, value, flags):
        self.slug = slug
        self.name = name
        self.value = value
        self.flags = flags

    def supports(self, flag):
        return bool(self.flags & flag)

    @property
    def has_direction(self):
        return self.supports(HAS_DIRECTION_LR | HAS_DIRECTION_UD)


_COLOR = HAS_RANDOM_COLOR | HAS_MODE_SPECIFIC_COLOR
_BS = HAS_BRIGHTNESS | HAS_SPEED

# Порядок обязателен: прошивка ждёт ровно эти 20 эффектов в этом порядке,
# по 4 штуки в каждом из 5 пакетов.
EFFECTS = [
    Effect('static', 'Static', 0x01, _COLOR | HAS_BRIGHTNESS),
    Effect('keystroke-light-up', 'Keystroke light up', 0x02, _COLOR | _BS),
    Effect('keystroke-dim', 'Keystroke dim', 0x03, _COLOR | _BS),
    Effect('sparkle', 'Sparkle', 0x04, _COLOR | _BS),
    Effect('rain', 'Rain', 0x05, _COLOR | _BS),
    Effect('random-colors', 'Random colors', 0x06, HAS_RANDOM_COLOR | _BS),
    Effect('breathing', 'Breathing', 0x07, _COLOR | _BS),
    Effect('spectrum-cycle', 'Spectrum cycle', 0x08, HAS_RANDOM_COLOR | _BS),
    Effect('ring-gradient', 'Ring gradient', 0x09, _COLOR | _BS),
    Effect('vertical-gradient', 'Vertical gradient', 0x0A,
           _COLOR | _BS | HAS_DIRECTION_UD),
    Effect('rainbow-wave', 'Horizontal gradient / Rainbow wave', 0x0B,
           _COLOR | _BS | HAS_DIRECTION_LR),
    Effect('around-edges', 'Around edges', 0x0C, _COLOR | _BS),
    Effect('keystroke-horizontal-lines', 'Keystroke horizontal lines', 0x0D,
           _COLOR | _BS),
    Effect('keystroke-tilted-lines', 'Keystroke tilted lines', 0x0E, _COLOR | _BS),
    Effect('keystroke-ripples', 'Keystroke ripples', 0x0F, _COLOR | _BS),
    Effect('sequence', 'Sequence', 0x10, _COLOR | _BS | HAS_DIRECTION_LR),
    Effect('wave-line', 'Wave line', 0x11, _COLOR | _BS),
    Effect('tilted-lines', 'Tilted lines', 0x12, _COLOR | _BS),
    Effect('back-and-forth', 'Back and forth', 0x13, _COLOR | _BS | HAS_DIRECTION_LR),
    Effect('off', 'Off', LIGHTS_OFF_MODE_VALUE, 0),
]

CUSTOM_EFFECT = Effect('custom', 'Custom', CUSTOM_MODE_VALUE,
                       HAS_PER_LED_COLOR | HAS_BRIGHTNESS)

ALL_EFFECTS = [CUSTOM_EFFECT] + EFFECTS
EFFECTS_BY_SLUG = {e.slug: e for e in ALL_EFFECTS}


class EffectSettings:
    """Настройки одного эффекта: цвет, яркость, скорость, направление."""

    def __init__(self, color=(0xFF, 0xFF, 0xFF), brightness=MAX_BRIGHTNESS,
                 speed=MAX_SPEED // 2, direction=DIRECTION_LEFT, random_color=False,
                 force_color=False):
        self.color = tuple(color)
        self.brightness = brightness
        self.speed = speed
        self.direction = direction
        self.random_color = random_color
        # Записать цвет даже в режим, у которого по модели OpenRGB своего цвета
        # нет. Модель снята с официальной программы, а не с прошивки, поэтому
        # проверить, читает ли прошивка эти байты, можно только опытом.
        self.force_color = force_color

    def to_dict(self):
        return {
            'color': list(self.color),
            'brightness': self.brightness,
            'speed': self.speed,
            'direction': self.direction,
            'random_color': self.random_color,
            'force_color': self.force_color,
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            color=tuple(data.get('color', (0xFF, 0xFF, 0xFF))),
            brightness=data.get('brightness', MAX_BRIGHTNESS),
            speed=data.get('speed', MAX_SPEED // 2),
            direction=data.get('direction', DIRECTION_LEFT),
            random_color=data.get('random_color', False),
            force_color=data.get('force_color', False),
        )


def _clamp(value, low, high):
    return max(low, min(high, value))


def build_effect_page(effect, settings):
    """16 байт настроек одного эффекта."""
    page = bytearray(EFFECT_PAGE_LENGTH)
    page[0] = effect.value

    if effect.supports(HAS_MODE_SPECIFIC_COLOR) or settings.force_color:
        red, green, blue = settings.color
        page[1] = red & 0xFF
        page[2] = green & 0xFF
        page[3] = blue & 0xFF

    # Поля, которых у эффекта нет, остаются нулями: в OpenRGB структура mode
    # обнулена, и соответствующие поля просто никогда не присваиваются.
    page[8] = 1 if (settings.random_color and effect.supports(HAS_RANDOM_COLOR)) else 0
    if effect.supports(HAS_BRIGHTNESS):
        page[9] = _clamp(settings.brightness, MIN_BRIGHTNESS, MAX_BRIGHTNESS)
    if effect.supports(HAS_SPEED):
        page[10] = _clamp(settings.speed, MIN_SPEED, MAX_SPEED)
    if effect.has_direction:
        page[11] = settings.direction & 0xFF

    page[14] = EFFECT_PAGE_CHECK_CODE_L
    page[15] = EFFECT_PAGE_CHECK_CODE_H
    return page


def build_color_buffer(per_led_colors):
    """
    576-байтный буфер пользовательских цветов: 144 блока по 4 байта 80 RR GG BB.

    per_led_colors -- список из 84 кортежей (r, g, b) либо None.
    """
    buffer = bytearray(COLOR_BUF_SIZE)
    for index in range(0, COLOR_BUF_SIZE, 4):
        buffer[index] = 0x80

    if per_led_colors:
        for led, color in enumerate(per_led_colors):
            if color is None or led >= len(layout.LED_SEQUENCE):
                continue
            offset = layout.LED_SEQUENCE[led] * 4
            red, green, blue = color
            buffer[offset + 1] = red & 0xFF
            buffer[offset + 2] = green & 0xFF
            buffer[offset + 3] = blue & 0xFF
    return buffer


def command_packet(command, extra=None):
    """
    64-байтный командный пакет: заголовок 0x04, байт команды, опциональные поля.

    extra -- {смещение: значение} для команд с аргументами.
    """
    if command in FORBIDDEN_COMMANDS:
        raise ValueError(
            f'команда 0x{command:02x} пишет в область определений клавиш или макросов '
            'и намеренно заблокирована'
        )
    packet = bytearray(PACKET_DATA_LENGTH)
    packet[0] = PACKET_HEADER
    packet[1] = command
    for offset, value in (extra or {}).items():
        packet[offset] = value
    return packet


class Step:
    """Один шаг обмена: SEND (64 байта в устройство) или READ (ответ)."""

    SEND = 'send'
    READ = 'read'

    def __init__(self, kind, payload=None, label=''):
        self.kind = kind
        self.payload = payload
        self.label = label

    def __repr__(self):
        return f'<Step {self.kind} {self.label}>'


def build_set_mode_sequence(active_slug, settings_by_slug, per_led_colors=None):
    """
    Полная последовательность установки режима -- 22 отправки и 3 чтения.

    Повторяет KeychronKeyboardController::SetMode шаг в шаг: прошивка ждёт
    таблицу всех 20 эффектов целиком, а не одну строку, поэтому settings_by_slug
    должен содержать настройки для каждого эффекта.
    """
    active = EFFECTS_BY_SLUG[active_slug]
    steps = []

    # 1. Включить или выключить режим пользовательских цветов.
    customization = (TURN_ON_CUSTOMIZATION if active.value == CUSTOM_MODE_VALUE
                     else TURN_OFF_CUSTOMIZATION)
    steps.append(Step(Step.SEND, command_packet(customization), 'set-customization'))
    steps.append(Step(Step.READ, label='ack-customization'))

    # 2. Предупредить устройство, что дальше пойдут 0x12 = 18 пакетов.
    steps.append(Step(Step.SEND,
                      command_packet(WRITE_LED_SPECIAL_EFFECT_AREA,
                                     {8: LED_SPECIAL_EFFECT_PACKETS}),
                      'start-effect-page'))
    steps.append(Step(Step.READ, label='ack-effect-page'))

    # 3. Пять пакетов по четыре страницы эффектов.
    selected_page = None
    for packet_index in range(5):
        packet = bytearray(PACKET_DATA_LENGTH)
        for slot in range(4):
            effect = EFFECTS[slot + packet_index * 4]
            settings = settings_by_slug.get(effect.slug) or EffectSettings()
            page = build_effect_page(effect, settings)

            # Custom и Off делят значение режима, поэтому активную страницу
            # ловим по тому же условию, что и оригинал.
            is_active = (effect.value == active.value
                         or (effect.value == LIGHTS_OFF_MODE_VALUE
                             and active.value == CUSTOM_MODE_VALUE))
            if is_active:
                active_settings = settings_by_slug.get(active.slug) or EffectSettings()
                page[9] = _clamp(active_settings.brightness, MIN_BRIGHTNESS, MAX_BRIGHTNESS)
                selected_page = bytes(page)

            offset = slot * EFFECT_PAGE_LENGTH
            packet[offset:offset + EFFECT_PAGE_LENGTH] = page
        steps.append(Step(Step.SEND, packet, f'effect-page-{packet_index}'))

    if selected_page is None:
        raise ValueError(f'режим {active_slug} не найден в таблице эффектов')

    # 4. Три пустых пакета. В оригинале помечены как "guess why" -- назначение
    #    неизвестно, но без них последовательность не сходится по счёту.
    for index in range(3):
        steps.append(Step(Step.SEND, bytearray(PACKET_DATA_LENGTH), f'padding-{index}'))

    # 5. Девять пакетов буфера пользовательских цветов.
    color_buffer = build_color_buffer(per_led_colors)
    for index in range(9):
        chunk = color_buffer[index * PACKET_DATA_LENGTH:(index + 1) * PACKET_DATA_LENGTH]
        steps.append(Step(Step.SEND, bytearray(chunk), f'colors-{index}'))

    # 6. Последний, 18-й пакет: какой режим сделать активным.
    final = bytearray(PACKET_DATA_LENGTH)
    final[0:EFFECT_PAGE_LENGTH] = selected_page
    steps.append(Step(Step.SEND, final, 'active-mode'))

    # 7. Завершить обмен и применить.
    steps.append(Step(Step.SEND, command_packet(COMMUNICATION_END), 'end-communication'))
    steps.append(Step(Step.READ, label='ack-end'))
    steps.append(Step(Step.SEND, command_packet(LED_EFFECT_START), 'start-effect'))

    return steps


# Смещения в 64-байтном пакете, по документу Keychron "2.2 Communication
# command format". Ответ устройства повторяет заголовок и команду и кладёт
# в байт 3 статус: 0x01 -- принято.
REPLY_HEADER = 0
REPLY_COMMAND = 1
REPLY_STATUS = 3
STATUS_OK = 0x01


def parse_reply(reply):
    """
    Разобрать ответ устройства.

    Возвращает (header, command, status) либо None, если ответ пустой или
    слишком короткий. Учитывает, что первый байт -- это report id.
    """
    if not reply or len(reply) < 5:
        return None
    payload = reply[1:]
    return payload[REPLY_HEADER], payload[REPLY_COMMAND], payload[REPLY_STATUS]


def build_get_basic_info_sequence():
    """Минимальная безопасная последовательность для проверки транспорта."""
    return [
        Step(Step.SEND, command_packet(GET_BASIC_INFO), 'get-basic-info'),
        Step(Step.READ, label='basic-info'),
    ]


def run_sequence(transport, steps, delay=INTER_PACKET_DELAY, log=None):
    """
    Выполнить последовательность через transport.

    transport должен иметь send(payload) -> int и read() -> bytes.
    Возвращает список ответов на шаги READ.
    """
    replies = []
    for step in steps:
        if step.kind == Step.SEND:
            written = transport.send(step.payload)
            if log:
                log(f'send {step.label}: {written} байт')
        else:
            reply = transport.read()
            replies.append((step.label, reply))
            if log:
                log(f'read {step.label}: {len(reply) if reply else 0} байт')
        time.sleep(delay)
    return replies
