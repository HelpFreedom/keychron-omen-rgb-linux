# SPDX-License-Identifier: GPL-3.0-or-later
"""
Раскладка Keychron K3 v2 (K3E3), 84 клавиши, матрица 16x6.

Таблицы взяты из OpenRGB, Controllers/KeychronKeyboardController/
RGBController_KeychronKeyboard.cpp (структура k3_keychron), GPL-2.0-or-later.
"""

WIDTH = 16
HEIGHT = 6
LED_COUNT = 84

# matrix[row][col] -> индекс LED, либо None если в этой позиции клавиши нет
MATRIX = [
    [0, 6, 9, 15, 20, 25, 30, 36, 41, 46, 51, 57, 63, 69, 73, 78],
    [1, 7, 10, 16, 21, 26, 31, 37, 42, 47, 52, 58, 64, 70, None, 79],
    [2, None, 11, 17, 22, 27, 32, 38, 43, 48, 53, 59, 65, 71, 74, 80],
    [3, None, 12, 18, 23, 28, 33, 39, 44, 49, 54, 60, 66, None, 75, 81],
    [4, None, 13, 19, 24, 29, 34, 40, 45, 50, 55, 61, 67, None, 76, 82],
    [5, 8, 14, None, None, None, 35, None, None, None, 56, 62, 68, 72, 77, 83],
]

# LED_NAMES[i] -- имя клавиши для LED с индексом i
LED_NAMES = [
    'escape', 'back_tick', 'tab', 'caps_lock', 'left_shift', 'left_control',
    'f1', '1', 'left_windows', 'f2', '2', 'q',
    'a', 'z', 'left_alt', 'f3', '3', 'w',
    's', 'x', 'f4', '4', 'e', 'd',
    'c', 'f5', '5', 'r', 'f', 'v',
    'f6', '6', 't', 'g', 'b', 'space',
    'f7', '7', 'y', 'h', 'n', 'f8',
    '8', 'u', 'j', 'm', 'f9', '9',
    'i', 'k', 'comma', 'f10', '0', 'o',
    'l', 'period', 'right_alt', 'f11', 'minus', 'p',
    'semicolon', 'forward_slash', 'right_function', 'f12', 'numpad_plus', 'left_bracket',
    # LED 67 в таблице OpenRGB подписан как KEY_EN_LEFT_SHIFT, но по матрице это
    # позиция [4][12] -- правый шифт. Копипаста в исходнике, здесь имя исправлено.
    'quote', 'right_shift', 'right_control', 'print_screen', 'backspace', 'right_bracket',
    'left_arrow', 'delete', 'ansi_back_slash', 'iso_enter', 'up_arrow', 'down_arrow',
    'light', 'page_up', 'page_down', 'home', 'end', 'right_arrow',
]

# LED_SEQUENCE[i] -- позиция LED i в 144-элементном буфере цветов устройства
LED_SEQUENCE = [
    143, 18, 34, 50, 66, 81, 2, 19, 82, 3, 20, 35,
    51, 67, 83, 4, 21, 36, 52, 68, 5, 22, 37, 53,
    69, 6, 23, 38, 54, 70, 7, 24, 39, 55, 71, 84,
    8, 25, 40, 56, 72, 9, 26, 41, 57, 73, 10, 27,
    42, 58, 74, 11, 28, 43, 59, 75, 85, 12, 29, 44,
    60, 76, 86, 13, 30, 45, 61, 77, 87, 14, 31, 46,
    88, 15, 47, 63, 78, 89, 16, 32, 48, 64, 79, 90,
]

NAME_TO_LED = {name: i for i, name in enumerate(LED_NAMES)}
