#!/usr/bin/env bash
set -euo pipefail

if (($#)); then
    echo 'Использование: ./install.sh' >&2
    exit 2
fi

if ! command -v apt-get >/dev/null || ! command -v udevadm >/dev/null; then
    echo 'Установщик рассчитан на Debian или Ubuntu с udev.' >&2
    exit 1
fi

source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
test -f "$source_dir/e1000_usb.py"
test -f "$source_dir/70-e1000-pro-linux.rules"

admin=()
if ((EUID != 0)); then
    admin=(sudo)
fi

"${admin[@]}" apt-get install -y python3 python3-pil libusb-1.0-0 fonts-dejavu-core usbutils
"${admin[@]}" install -d -m 0755 /usr/local/lib/e1000-pro-linux /usr/local/bin /etc/udev/rules.d
"${admin[@]}" install -m 0644 "$source_dir/e1000_usb.py" /usr/local/lib/e1000-pro-linux/e1000_usb.py

"${admin[@]}" tee /usr/local/bin/e1000-print >/dev/null <<'WRAPPER'
#!/bin/sh
exec /usr/bin/python3 /usr/local/lib/e1000-pro-linux/e1000_usb.py print "$@"
WRAPPER
"${admin[@]}" chmod 0755 /usr/local/bin/e1000-print

# Load before systemd's 73-seat-late.rules applies uaccess.
"${admin[@]}" install -m 0644 "$source_dir/70-e1000-pro-linux.rules" /etc/udev/rules.d/70-e1000-pro-linux.rules
"${admin[@]}" udevadm control --reload-rules

echo 'Переподключите принтер из активного локального сеанса.'
echo "Печать: e1000-print --text 'Первая' --text 'Вторая'"
