#!/bin/sh
# A lancer avec : sudo sh uninstall.sh
systemctl disable --now klipper-mini.service
rm -f /etc/systemd/system/klipper-mini.service /etc/modules-load.d/stmpe-ts.conf
rm -rf /opt/klipper-mini /var/lib/klipper-mini
systemctl daemon-reload
systemctl enable --now getty@tty1.service
echo "Désinstallé. La ligne dtoverlay de config.txt est à retirer à la main."
