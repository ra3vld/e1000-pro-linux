# E1000 Pro on Linux

[Русская версия](#e1000-pro-под-linux)

This utility prints text labels on the E1000 Pro over USB using libusb. It was tested on a unit that identifies itself as Megahunt MH-DISK/VCP (`0d28:ccdd`).

## Installation

On Debian or Ubuntu, run this command from the repository directory:

```sh
./install.sh
```

The installer installs the dependencies, the `e1000-print` command, and a udev rule that grants USB access to the user of the active local session. Reconnect the printer after installation.

```sh
e1000-print --text 'First label' --text 'Second label'
```

### Manual installation

Install Python 3.10 or newer, Pillow, libusb, and the DejaVu Sans font:

```sh
sudo apt install python3 python3-pil libusb-1.0-0 fonts-dejavu-core usbutils acl
```

To install only the udev rule, run these commands from the repository directory and reconnect the printer:

```sh
sudo install -m 0644 70-e1000-pro-linux.rules /etc/udev/rules.d/70-e1000-pro-linux.rules
sudo udevadm control --reload-rules
```

For a headless or SSH-only session, use `lsusb -d 0d28:ccdd` to find the Bus and Device numbers. Substitute them for `BBB` and `DDD`, including leading zeros:

```sh
sudo setfacl -m "u:$(id -u):rw" /dev/bus/usb/BBB/DDD
```

If exactly one matching device is connected, this command looks up the path for you:

```sh
usb=$(lsusb -d 0d28:ccdd | awk 'NR == 1 {printf "/dev/bus/usb/%s/%s", $2, substr($4,1,3)} END {if (NR != 1) exit 1}') &&
  sudo setfacl -m "u:$(id -u):rw" "$usb"
```

If you grant access manually, look up the new Device number and reapply the ACL after reconnecting.

## Printing

```sh
python3 e1000_usb.py print --text 'First label' --text 'Second label'
```

Each `--text` adds one line of text. The defaults are 12 mm tape and 5 mm of feed after the text. Use `--width` to specify the tape width and `--feed-mm` to adjust the feed. The cutter is manual.

## Tested behavior

The utility sends monochrome raster data using ESC/POS `GS v 0`. Latin text, Cyrillic text, and multi-label batches were tested on the printer. Batch mode sends jobs one second apart. In a test with the same pair of short labels, both printed at a two-second interval. At three seconds, only the first printed. USB continued to accept data after printing stopped.

The display may remain on “Data transfer,” and the keypad may stop responding. No tested software command restored keypad input. Turn the printer off and on to return to the input screen. Sending small printed marks every half second kept printing active in a test and used about 4 mm of tape per mark.

Run `python3 e1000_usb.py --help` for the command list. Use `print` for routine printing. The other modes include experimental diagnostic commands.

---

# E1000 Pro под Linux

Утилита печатает текстовые этикетки через libusb на E1000 Pro с USB ID `0d28:ccdd`. Проверено на экземпляре, который определяется как Megahunt MH-DISK/VCP.

## Установка

На Debian или Ubuntu запустите из каталога репозитория:

```sh
./install.sh
```

Скрипт устанавливает зависимости и команду `e1000-print`. Правило udev даёт доступ к принтеру пользователю активного локального сеанса. После установки переподключите принтер.

```sh
e1000-print --text 'Первая' --text 'Вторая'
```

### Ручная установка

Для Debian и Ubuntu установите Python 3.10 или новее, Pillow, libusb и шрифт DejaVu Sans.

```sh
sudo apt install python3 python3-pil libusb-1.0-0 fonts-dejavu-core usbutils acl
```

Чтобы установить только правило доступа, выполните из каталога репозитория:

```sh
sudo install -m 0644 70-e1000-pro-linux.rules /etc/udev/rules.d/70-e1000-pro-linux.rules
sudo udevadm control --reload-rules
```

После переподключения принтера udev автоматически выдаст права активному локальному пользователю. Для сеанса без локального рабочего места можно выдать доступ вручную.

Узнайте текущие номера Bus и Device.

```sh
lsusb -d 0d28:ccdd
```

Подставьте эти номера с ведущими нулями вместо `BBB` и `DDD`.

```sh
sudo setfacl -m "u:$(id -u):rw" /dev/bus/usb/BBB/DDD
```
или просто

```sh
usb=$(lsusb -d 0d28:ccdd | awk 'NR == 1 {printf "/dev/bus/usb/%s/%s", $2, substr($4,1,3)} END {if (NR != 1) exit 1}') &&
  sudo setfacl -m "u:$(id -u):rw" "$usb"
```

При ручной выдаче прав после переподключения проверьте новый номер Device и повторите `setfacl`.

## Печать

```sh
python3 e1000_usb.py print --text 'Первая' --text 'Вторая'
```

Каждый `--text` задаёт одну строку. По умолчанию используется лента 12 мм и подача после текста 5 мм. Ширина задаётся через `--width`, подача через `--feed-mm`. Резак ручной.

## Проверка на принтере

Утилита передаёт монохромный растр ESC/POS `GS v 0`. На принтере проверены латиница, кириллица и последовательная печать нескольких меток. Пакетный режим передаёт задания с секундным интервалом. Для одинаковых коротких меток двухсекундный интервал сработал, трёхсекундный привёл к пропуску второй метки. USB мог принимать данные и после остановки печати.

Экран может остаться в режиме «Передача данных», а клавиатура перестать реагировать. Проверенные способы программного выхода не сработали. Для возврата к вводу используется выключение и включение принтера. Микрометки с интервалом 0,5 секунды удерживали печать, расходуя около 4 мм ленты на отметку.

`python3 e1000_usb.py --help` показывает доступные команды. Для обычной печати используйте `print`. Остальные режимы включают экспериментальные команды диагностики.
