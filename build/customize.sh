#!/bin/bash
# Runs inside the Raspberry Pi OS root filesystem (chroot).
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8

# Don't start services inside the chroot.
printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d; chmod +x /usr/sbin/policy-rc.d

echo "-- packages"
apt-get update
apt-get install -y --no-install-recommends mpv exfatprogs dosfstools fonts-dejavu-core python3-pil
# cloud-init / userconf: we create the user ourselves; they slow the first
# boot and would prompt for a user on HDMI. rpi-usb-gadget configures a USB
# network gadget that would fight ours for the port.
apt-get purge -y cloud-init rpi-cloud-init-mods userconf-pi rpi-usb-gadget rpi-connect-lite || true
apt-get clean
rm -rf /var/lib/apt/lists/* /etc/cloud /var/lib/cloud

echo "-- overlay"
tar -C /tmp/overlay -cf - . | tar -C / -xf - --no-same-owner --no-overwrite-dir
chmod 755 /usr/lib/usbstoragescreen/*.sh /usr/lib/usbstoragescreen/usbstoragescreen.py

echo "-- system"
echo usbstoragescreen > /etc/hostname
sed -i 's/\braspberrypi\b/usbstoragescreen/g' /etc/hosts
grep -q usbstoragescreen /etc/hosts || echo "127.0.1.1	usbstoragescreen" >> /etc/hosts
if ! id usbstoragescreen >/dev/null 2>&1; then
	useradd -m -s /bin/bash -G sudo,video,render,audio,plugdev,netdev usbstoragescreen
fi
echo usbstoragescreen:usbstoragescreen | chpasswd

systemctl enable usbstoragescreen-firstboot.service usbstoragescreen-gadget.service \
	usbstoragescreen-player.service usbstoragescreen-bootlog.timer ssh.service
systemctl mask userconfig.service getty@tty1.service \
	apt-daily.timer apt-daily-upgrade.timer man-db.timer e2scrub_all.timer \
	hciuart.service bluetooth.service rpi-eeprom-update.service

date -u +%Y-%m-%dT%H:%MZ > /usr/share/usbstoragescreen/build-date
dpkg-query -W -f='${Package} ${Version}\n' > /usr/share/usbstoragescreen/manifest.txt
mpv --version | head -1
mpv --hwdec=help 2>/dev/null | grep -i v4l2 || echo "WARNING: mpv has no v4l2m2m hwdec"
rm -f /usr/sbin/policy-rc.d
