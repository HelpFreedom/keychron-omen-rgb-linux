#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Можно ли заставить аппаратный эффект работать в наших цветах.

Вопрос простой: модель OpenRGB говорит, что у режима Random colors нет своего
цвета -- но эта модель снята с официальной программы, а не с прошивки. Байты
цвета в странице эффекта есть всегда, вопрос лишь в том, читает ли их прошивка.
Проверяется только опытом.

Каждый шаг ждёт Enter, чтобы было время посмотреть на клавиатуру.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from keychron import device, protocol, transport


def send(slug, settings_overrides, per_led=None):
    settings = {e.slug: protocol.EffectSettings() for e in protocol.ALL_EFFECTS}
    settings.update(settings_overrides)
    steps = protocol.build_set_mode_sequence(slug, settings, per_led)

    node = device.find_keyboard(prefer='usb')
    if not node.is_usb:
        raise SystemExit('Нужен USB: по Bluetooth канала управления нет. '
                         'Тумблер на торце в положение Cable.')
    with node.open() as handle:
        channel = transport.FeatureTransport(handle)
        protocol.run_sequence(channel, steps)


def step(title, expectation, question):
    print()
    print('=' * 70)
    print(title)
    print('-' * 70)
    print(f'Ожидание: {expectation}')
    print(f'ВОПРОС:   {question}')
    print('=' * 70)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only', type=int, help='выполнить только один шаг')
    args = parser.parse_args()

    red = (0xFF, 0x00, 0x00)

    experiments = [
        (
            'Шаг 1. Random colors БЕЗ подмены цвета (контрольный замер)',
            'клавиатура переливается своими случайными цветами',
            'запомните, как это выглядит -- с этим будем сравнивать',
            lambda: send('random-colors', {
                'random-colors': protocol.EffectSettings(
                    brightness=protocol.MAX_BRIGHTNESS, speed=10),
            }),
        ),
        (
            'Шаг 2. Random colors с ПРИНУДИТЕЛЬНЫМ красным в байтах [1..3]',
            'если прошивка читает эти байты -- картинка станет красной или '
            'изменится; если нет -- останется как в шаге 1',
            'картинка изменилась по сравнению с шагом 1?',
            lambda: send('random-colors', {
                'random-colors': protocol.EffectSettings(
                    color=red, brightness=protocol.MAX_BRIGHTNESS, speed=10,
                    force_color=True),
            }),
        ),
        (
            'Шаг 3. Random colors с флагом random_color = 0 и красным цветом',
            'проверяем, не этот ли флаг (байт 8) переключает режим между '
            '"свои случайные цвета" и "заданный цвет"',
            'изменилось ли что-нибудь?',
            lambda: send('random-colors', {
                'random-colors': protocol.EffectSettings(
                    color=red, brightness=protocol.MAX_BRIGHTNESS, speed=10,
                    random_color=False, force_color=True),
            }),
        ),
        (
            'Шаг 4. Breathing с флагом random_color = 1',
            'у Breathing свой цвет есть; смотрим, что делает флаг случайного '
            'цвета на режиме, который цвет поддерживает',
            'дышит одним цветом или перебирает разные?',
            lambda: send('breathing', {
                'breathing': protocol.EffectSettings(
                    color=red, brightness=protocol.MAX_BRIGHTNESS, speed=8,
                    random_color=True),
            }),
        ),
        (
            'Шаг 5. Custom: каждая клавиша своим цветом из палитры',
            'статичная раскраска пятью разными цветами вперемешку',
            'видно ли пять разных цветов вразброс по клавишам?',
            lambda: send('custom', {
                'custom': protocol.EffectSettings(
                    brightness=protocol.MAX_BRIGHTNESS),
            }, per_led=[
                [(255, 0, 0), (0, 255, 0), (0, 0, 255),
                 (255, 255, 0), (255, 0, 255)][i % 5]
                for i in range(84)
            ]),
        ),
        (
            'Шаг 6. Custom-буфер задан, но включён аппаратный Random colors',
            'проверяем догадку: не берёт ли аппаратный эффект цвета из буфера '
            'пользовательских цветов, который мы шлём при каждой смене режима',
            'переливается ли она теперь только красным, зелёным и синим?',
            lambda: send('random-colors', {
                'random-colors': protocol.EffectSettings(
                    brightness=protocol.MAX_BRIGHTNESS, speed=10),
            }, per_led=[
                [(255, 0, 0), (0, 255, 0), (0, 0, 255)][i % 3]
                for i in range(84)
            ]),
        ),
    ]

    print(__doc__)
    for index, (title, expectation, question, action) in enumerate(experiments, 1):
        if args.only and index != args.only:
            continue
        step(f'{title}', expectation, question)
        action()
        print('отправлено.')
        if index != len(experiments):
            try:
                input('Посмотрите на клавиатуру и нажмите Enter для следующего шага...')
            except EOFError:
                break

    print()
    print('Готово. Ключевые вопросы: изменился ли шаг 2 относительно шага 1, '
          'и что показал шаг 6.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
