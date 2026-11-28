#!/usr/bin/env python3
"""Диагностика USB E1000 Pro и пробная печать."""

import argparse
import ctypes as C
import os
from pathlib import Path
import struct
import sys
import time


USB_ID = bytes.fromhex('28 0d dd cc')
IO_TIMEOUT_MS = 1200
USB_ERROR_NOT_FOUND = -5
USB_ERROR_TIMEOUT = -7
USB_ERROR_PIPE = -9
ESC_POS_WIDTH_BYTES = 12
ESC_POS_DPI = 180
ESC_POS_LEADING_ROWS = 14
ESC_POS_DEFAULT_FEED_MM = 5
ESC_POS_JOB_INTERVAL_S = 1.0


def find_device():
    matches = []
    for device in Path('/sys/bus/usb/devices').iterdir():
        try:
            vendor = (device / 'idVendor').read_text().strip()
            product = (device / 'idProduct').read_text().strip()
            if (vendor, product) != ('0d28', 'ccdd'):
                continue
            bus = int((device / 'busnum').read_text())
            address = int((device / 'devnum').read_text())
        except FileNotFoundError:
            continue
        matches.append(Path(f'/dev/bus/usb/{bus:03}/{address:03}'))
    if len(matches) != 1:
        raise RuntimeError(f'Ожидался один USB 0d28:ccdd. Найдено {len(matches)}.')
    return matches[0]


def load_libusb():
    usb = C.CDLL('libusb-1.0.so.0')
    handle = C.c_void_p
    signatures = {
        'init': (C.c_int, [C.POINTER(handle)]),
        'exit': (None, [handle]),
        'wrap_sys_device': (C.c_int, [handle, C.c_ssize_t, C.POINTER(handle)]),
        'close': (None, [handle]),
        'reset_device': (C.c_int, [handle]),
        'get_configuration': (C.c_int, [handle, C.POINTER(C.c_int)]),
        'set_configuration': (C.c_int, [handle, C.c_int]),
        'claim_interface': (C.c_int, [handle, C.c_int]),
        'release_interface': (C.c_int, [handle, C.c_int]),
        'control_transfer': (C.c_int, [handle, C.c_uint8, C.c_uint8, C.c_uint16,
                                       C.c_uint16, handle, C.c_uint16, C.c_uint]),
        'bulk_transfer': (C.c_int, [handle, C.c_uint8, handle, C.c_int,
                                    C.POINTER(C.c_int), C.c_uint]),
        'error_name': (C.c_char_p, [C.c_int]),
    }
    for name, (result_type, argument_types) in signatures.items():
        function = getattr(usb, f'libusb_{name}')
        function.restype = result_type
        function.argtypes = argument_types
    return usb


def check(usb, result, operation):
    if result < 0:
        description = usb.libusb_error_name(result).decode('ascii')
        raise RuntimeError(f'{operation}: {description}')


def control(usb, handle, name, request_type, request, value, buffer, size):
    result = usb.libusb_control_transfer(
        handle, request_type, request, value, 0, buffer, size, IO_TIMEOUT_MS,
    )
    if result == USB_ERROR_PIPE:
        print(f'{name}: устройство вернуло STALL')
        return False
    check(usb, result, name)
    if result != size:
        raise RuntimeError(f'{name}: {result} из {size} байт')
    return True


def bulk_out(usb, handle, payload):
    sent = C.c_int()
    buffer = C.create_string_buffer(payload)
    result = usb.libusb_bulk_transfer(
        handle, 0x02, buffer, len(payload), C.byref(sent), IO_TIMEOUT_MS,
    )
    check(usb, result, f'USB Bulk OUT 0x02 ({sent.value} из {len(payload)} байт)')
    if sent.value != len(payload):
        raise RuntimeError(f'USB Bulk OUT 0x02: {sent.value} из {len(payload)} байт')
    print(f'USB Bulk OUT 0x02: передано {sent.value} байт')


def bulk_in(usb, handle, timeout=IO_TIMEOUT_MS):
    response = C.create_string_buffer(64)
    received = C.c_int()
    result = usb.libusb_bulk_transfer(
        handle, 0x82, response, len(response), C.byref(received), timeout,
    )
    if result == USB_ERROR_TIMEOUT and received.value == 0:
        return b''
    if result != USB_ERROR_TIMEOUT:
        check(usb, result, 'USB Bulk IN 0x82')
    return response.raw[:received.value]


def report_reply(usb, handle):
    data = bulk_in(usb, handle)
    print(f'USB Bulk IN 0x82: {data.hex(" ") if data else "ответа нет"}')


def identify(usb, handle):
    queries = [('Phomemo P12', b'\x1f\x11\x38'), ('Brother P-touch', b'\x1biS'),
               ('ESC/POS status', b'\x10\x04\x01')]
    for name, request in queries:
        print(name, flush=True)
        bulk_out(usb, handle, request)
        report_reply(usb, handle)


def escpos_raster(width_bytes, raster):
    rows = len(raster) // width_bytes
    return b'\x1b@\x1dv0\x00' + struct.pack('<HH', width_bytes, rows) + raster


def escpos_stripes():
    # Two bands, 3 and 6 rows thick. Alternate dots to keep head load modest.
    rows = [0xaa] * 3 + [0] * 7 + [0xaa] * 6 + [0] * 4
    width_bytes = 12
    raster = b''.join(bytes([row]) * width_bytes for row in rows)
    return escpos_raster(width_bytes, raster)


def escpos_marker():
    # Keep the header and width of the two-band job. Vary band length and thickness.
    width_bytes = 12
    raster = bytearray()
    for span, thickness in ((2, 3), (4, 6), (6, 9)):
        row = bytes([0xaa] * span).center(width_bytes, b'\x00')
        raster.extend(row * thickness)
        raster.extend(bytes(width_bytes * 8))
    return escpos_raster(width_bytes, raster)


def escpos_usb_label():
    # The USB test uses the same 96-bit raster rows as the printed stripe pairs.
    glyphs = (
        '#   #  ####  #### ',
        '#   #  #     #   #',
        '#   #  #     #   #',
        '#   #  ###   #### ',
        '#   #     #  #   #',
        '#   #     #  #   #',
        ' ###   ####  #### ',
    )
    width_bytes = ESC_POS_WIDTH_BYTES
    blank_row = bytes(width_bytes)
    raster = bytearray(blank_row * ESC_POS_LEADING_ROWS)
    for column in zip(*glyphs, strict=True):
        pixels = ''.join('11111' if pixel == '#' else '00000' for pixel in column)
        centered = int(pixels, 2) << ((width_bytes * 8 - len(pixels)) // 2)
        raster.extend(centered.to_bytes(width_bytes, 'big') * 5)
    raster.extend(blank_row * round(ESC_POS_DEFAULT_FEED_MM * ESC_POS_DPI / 25.4))
    return escpos_raster(width_bytes, raster)


def escpos_text_label(text, tape_width, feed_mm=ESC_POS_DEFAULT_FEED_MM):
    from PIL import Image, ImageDraw, ImageFont

    printable_height = {'3.5': 12, '6': 23, '9': 30, '12': 36}[tape_width]
    font_path = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
    font_size = printable_height
    while True:
        font = ImageFont.truetype(font_path, font_size)
        left, top, right, bottom = font.getbbox(text)
        if bottom - top <= printable_height:
            break
        font_size -= 1

    head_dots = ESC_POS_WIDTH_BYTES * 8
    text_rows = right - left
    trailing_rows = round(feed_mm * ESC_POS_DPI / 25.4)
    label_rows = ESC_POS_LEADING_ROWS + text_rows + trailing_rows
    if label_rows > 0xffff:
        raise RuntimeError('Надпись слишком длинная для одного растрового задания.')
    image = Image.new('1', (label_rows, head_dots))
    origin = (ESC_POS_LEADING_ROWS - left, (head_dots - (bottom - top)) // 2 - top)
    ImageDraw.Draw(image).text(origin, text, font=font, fill=1)
    raster = image.transpose(Image.Transpose.TRANSPOSE)
    return escpos_raster(ESC_POS_WIDTH_BYTES, raster.tobytes())


def pt1230_label():
    # Short PT-1230PC compatibility test. Four reserved bytes precede 64 dots.
    letters = (
        '####   ###',
        '#   # #   ',
        '#   # #   ',
        '####  #   ',
        '#     #   ',
        '#     #   ',
        '#      ###',
    )
    job = bytearray(b'\x1b@\x1biR\x01')
    for column in zip(*letters, strict=True):
        dots = ''.join('1111' if pixel == '#' else '0000' for pixel in column)
        centered = int(dots, 2) << 18
        line = b'G\x0c\x00' + bytes(4) + centered.to_bytes(8, 'big')
        job.extend(line * 4)
    job.append(0x1a)  # Print the buffered label and feed it to the cutter.
    return bytes(job)


def d480_label():
    from PIL import Image, ImageDraw, ImageFont

    # D480BT uses a 128-dot raster at 180 dpi. Put the mark near the leading edge.
    image = Image.new('1', (190, 128), 0)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 21)
    draw.text((9, 64), 'USB', fill=1, font=font, anchor='lm')
    draw.line((4, 16, 4, 111), fill=1, width=2)
    raster = image.transpose(Image.Transpose.ROTATE_270)
    # Continuous media, first-page padding, GS v 0 image, page and chain feeds.
    return (b'\x1f\x11\x0b' + bytes(3072) + b'\x1dv0\x00'
            + struct.pack('<HH', 16, raster.height) + raster.tobytes() + b'\n' * 6)


def bitmap_test():
    glyphs = (
        '##### #####  #### #####',
        '  #   #     #       #  ',
        '  #   #     #       #  ',
        '  #   ####   ###    #  ',
        '  #   #         #   #  ',
        '  #   #         #   #  ',
        '  #   ##### ####    #  ',
    )
    pixels = bytearray()
    # Rotate along the tape and scale twofold. TSPL uses zero for a dark dot.
    for column in zip(*glyphs, strict=True):
        bits = '1' + ''.join('00' if dot == '#' else '11' for dot in reversed(column)) + '1'
        pixels.extend(int(bits, 2).to_bytes(2, 'big') * 2)
    return b'BITMAP 8,12,2,46,0,' + pixels + b'\r\nBAR 8,68,16,3\r\n'


def label_setup(width):
    return (
        f'\r\nSIZE {width} mm,25 mm\r\n'
        'GAP 0,0\r\n'
        'CLS\r\n'
    ).encode('ascii')


def test_label(width, mode):
    content = bitmap_test() if mode == 'bitmap' else b'TEXT 8,8,"3",0,1,1,"T"\r\n'
    return label_setup(width) + content + b'PRINT 1,1\r\n'


def send_raster_jobs(usb, handle, jobs):
    next_send = time.monotonic()
    for payload in jobs:
        remaining = next_send - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)
        next_send = time.monotonic() + ESC_POS_JOB_INTERVAL_S
        bulk_out(usb, handle, payload)
    time.sleep(2)
    report_reply(usb, handle)


def print_session(usb, handle, width, feed_mm):
    print('USB-сеанс открыт. Введите надпись и нажмите Enter. Ctrl+D завершает сеанс.',
          flush=True)
    while True:
        try:
            text = input('Текст> ')
        except EOFError:
            return
        if text.strip():
            send_raster_jobs(usb, handle, (escpos_text_label(text, width, feed_mm),))


def reconfigure_usb(usb, handle):
    current = C.c_int()
    check(usb, usb.libusb_get_configuration(handle, C.byref(current)), 'Чтение конфигурации USB')
    if current.value == 0:
        raise RuntimeError('У принтера уже нет активной USB-конфигурации.')
    check(usb, usb.libusb_set_configuration(handle, -1), 'Снятие конфигурации USB')
    try:
        print('USB-конфигурация снята на две секунды.', flush=True)
        time.sleep(2)
    finally:
        check(usb, usb.libusb_set_configuration(handle, current.value), 'Возврат конфигурации USB')
    print(f'Восстановлена USB-конфигурация {current.value}.')


def communicate(usb, handle, mode, width, baud, text_jobs=(), feed_mm=ESC_POS_DEFAULT_FEED_MM):
    if mode == 'resume-print':
        check(usb, usb.libusb_claim_interface(handle, 1), 'Захват интерфейса CDC 1')
        try:
            send_raster_jobs(usb, handle, text_jobs)
        finally:
            usb.libusb_release_interface(handle, 1)
        return
    if mode == 'reset-usb':
        result = usb.libusb_reset_device(handle)
        if result == USB_ERROR_NOT_FOUND:  # libusb also uses this for re-enumeration.
            print('USB-адрес мог измениться после сброса.')
            return
        check(usb, result, 'Сброс USB-подключения')
        print('USB-подключение переинициализировано.')
        return
    if mode == 'reconfigure-usb':
        reconfigure_usb(usb, handle)
        return
    check(usb, usb.libusb_claim_interface(handle, 0), 'Захват интерфейса CDC 0')
    try:
        check(usb, usb.libusb_claim_interface(handle, 1), 'Захват интерфейса CDC 1')
        restore_lines = False
        try:
            if mode == 'finish':
                if control(usb, handle, 'Снять DTR/RTS', 0x21, 0x22, 0, None, 0):
                    print('Устройство приняло SET_CONTROL_LINE_STATE(0).')
                return
            if mode == 'feed':
                bulk_out(usb, handle, b'\x1b\x64\x0d')
                report_reply(usb, handle)
                return
            if mode == 'listen':
                deadline = time.monotonic() + 45
                total = 0
                print('Читаю только USB IN, 45 с.', flush=True)
                while time.monotonic() < deadline:
                    data = bulk_in(usb, handle, timeout=500)
                    if data:
                        total += len(data)
                        print(data.hex(' '), flush=True)
                print(f'Получено {total} байт.')
                return
            current = C.create_string_buffer(7)
            if control(usb, handle, 'GET_LINE_CODING', 0xA1, 0x21, 0, current, 7):
                print(f'CDC GET_LINE_CODING: {current.raw.hex(" ")}')
            coding = C.create_string_buffer(struct.pack('<IBBB', baud, 0, 0, 8))
            control(usb, handle, 'SET_LINE_CODING', 0x21, 0x20, 0, coding, 7)
            print(f'Запрошен режим CDC {baud} 8N1')
            restore_lines = True
            control(usb, handle, 'SET_CONTROL_LINE_STATE', 0x21, 0x22, 3, None, 0)
            if mode == 'probe':
                bulk_out(usb, handle, b'~!T')
                report_reply(usb, handle)
            elif mode == 'identify':
                identify(usb, handle)
            elif mode == 'd480':
                bulk_out(usb, handle, d480_label())
                report_reply(usb, handle)
            elif mode == 'pt1230':
                bulk_out(usb, handle, pt1230_label())
                report_reply(usb, handle)
            elif mode in ('escpos-usb', 'print'):
                jobs = (escpos_usb_label(),) if mode == 'escpos-usb' else text_jobs
                send_raster_jobs(usb, handle, jobs)
            elif mode == 'print-session':
                print_session(usb, handle, width, feed_mm)
            elif mode in ('escpos', 'escpos-feed', 'escpos-mark'):
                payload = escpos_marker() if mode == 'escpos-mark' else escpos_stripes()
                if mode == 'escpos-feed':
                    payload += b'\n' * 5
                bulk_out(usb, handle, payload)
                report_reply(usb, handle)
            elif mode == 'prepare-bar':
                bulk_out(usb, handle, label_setup(width) + b'BAR 0,35,60,10\r\n')
                print('Команды настройки и рисования отправлены. Команда PRINT не передавалась.')
            else:
                bulk_out(usb, handle, test_label(width, mode))
                print('Передано задание на одну пробную этикетку. Проверьте ленту.')
        finally:
            try:
                if restore_lines:
                    if control(usb, handle, 'Снять DTR/RTS', 0x21, 0x22, 0, None, 0):
                        print('Устройство приняло SET_CONTROL_LINE_STATE(0).')
            finally:
                usb.libusb_release_interface(handle, 1)
    finally:
        usb.libusb_release_interface(handle, 0)


def run_usb(mode, width, baud, text_jobs=(), feed_mm=ESC_POS_DEFAULT_FEED_MM):
    device = find_device()
    print(f'USB 0d28:ccdd: {device}', flush=True)
    usb = load_libusb()
    with device.open('r+b', buffering=0) as node:
        descriptor = node.read(18)
        if not descriptor or descriptor[8:12] != USB_ID:
            raise RuntimeError('USB-устройство сменилось перед открытием.')
        context = C.c_void_p()
        handle = C.c_void_p()
        check(usb, usb.libusb_init(C.byref(context)), 'Инициализация libusb')
        try:
            fd = node.fileno()
            os.lseek(fd, 0, os.SEEK_SET)
            check(usb, usb.libusb_wrap_sys_device(context, fd, C.byref(handle)),
                  'Открытие USB-узла в libusb')
            try:
                communicate(usb, handle, mode, width, baud, text_jobs, feed_mm)
            finally:
                usb.libusb_close(handle)
        finally:
            usb.libusb_exit(context)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        'mode', choices=('probe', 'test', 'bitmap', 'prepare-bar', 'escpos', 'escpos-feed',
                         'escpos-mark', 'escpos-usb', 'print', 'identify', 'd480', 'pt1230',
                         'listen', 'feed', 'finish', 'reset-usb', 'reconfigure-usb', 'resume-print',
                         'print-session'),
    )
    parser.add_argument('--width', choices=('3.5', '6', '9', '12'), default='12',
                        help='ширина установленной ленты в мм (по умолчанию 12)')
    parser.add_argument('--baud', type=int, choices=(9600, 115200), default=115200,
                        help='настройка скорости USB CDC (по умолчанию 115200)')
    parser.add_argument('--text', action='append',
                        help='строка для печати. Повторите для нескольких надписей.')
    parser.add_argument('--feed-mm', type=int, default=ESC_POS_DEFAULT_FEED_MM,
                        help='подача после текста в мм (по умолчанию 5)')
    args = parser.parse_args()
    if args.feed_mm < 0:
        parser.error('--feed-mm должен быть неотрицательным')
    text_jobs = ()
    if args.mode in ('print', 'resume-print'):
        if not args.text or any(not text.strip() or text.splitlines() != [text] for text in args.text):
            parser.error('для печати передайте одну непустую строку в каждом --text')
        text_jobs = tuple(escpos_text_label(text, args.width, args.feed_mm) for text in args.text)
    elif args.text is not None:
        parser.error('--text используется с print или resume-print')
    run_usb(args.mode, args.width, args.baud, text_jobs, args.feed_mm)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, RuntimeError) as exc:
        print(f'Ошибка: {exc}', file=sys.stderr)
        sys.exit(1)
