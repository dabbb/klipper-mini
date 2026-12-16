#!/bin/sh
# A lancer avec : sudo sh install.sh
set -e
cd "$(dirname "$0")"
apt-get update
apt-get install -y python3-pil python3-numpy python3-evdev fonts-dejavu-core
# module tactile du PiTFT résistif
if grep -q "^dtoverlay=pitft28-resistive" /boot/firmware/config.txt 2>/dev/null; then
  echo stmpe_ts > /etc/modules-load.d/stmpe-ts.conf
  modprobe stmpe_ts
fi
install -D -m 755 klipper_mini.py /opt/klipper-mini/klipper_mini.py
cat > /etc/systemd/system/klipper-mini.service <<'UNIT'
[Unit]
Description=Mini interface tactile Klipper
After=moonraker.service
Conflicts=getty@tty1.service

[Service]
ExecStart=/usr/bin/python3 /opt/klipper-mini/klipper_mini.py
Restart=always
RestartSec=5
Nice=5

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl disable --now getty@tty1.service
systemctl enable klipper-mini.service
systemctl restart klipper-mini.service
echo "OK. Logs : journalctl -u klipper-mini -f"
