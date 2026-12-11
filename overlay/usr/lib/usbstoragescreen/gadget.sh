#!/bin/bash
# Present the media partition to the host PC as a USB mass-storage drive using
# the Linux USB gadget configfs interface on the OTG port.
set -euo pipefail

MEDIA_DEV=/dev/usbstoragescreen-media   # udev symlink to mmcblk0p3
G=/sys/kernel/config/usb_gadget/usbstoragescreen
FUNC=mass_storage.usb0

log() { echo "usbstoragescreen-gadget: $*"; }

serial_number() {
	local s=""
	if [ -r /proc/device-tree/serial-number ]; then
		s=$(tr -d '\0' < /proc/device-tree/serial-number)
	fi
	[ -n "$s" ] || s=$(head -c 16 /etc/machine-id 2>/dev/null || true)
	echo "${s:-0000000000000001}"
}

stop() {
	[ -d "$G" ] || return 0
	echo "" > "$G/UDC" 2>/dev/null || true
	rm -f "$G/configs/c.1/$FUNC"
	rmdir "$G/configs/c.1/strings/0x409" 2>/dev/null || true
	rmdir "$G/configs/c.1" 2>/dev/null || true
	rmdir "$G/functions/$FUNC" 2>/dev/null || true
	rmdir "$G/strings/0x409" 2>/dev/null || true
	rmdir "$G" 2>/dev/null || true
}

start() {
	local dev="$MEDIA_DEV" tries=50
	while [ ! -e "$dev" ] && [ $tries -gt 0 ]; do sleep 0.2; tries=$((tries - 1)); done
	[ -e "$dev" ] || { log "no media partition ($dev)"; exit 1; }
	dev=$(readlink -f "$dev")

	modprobe libcomposite
	modprobe usb_f_mass_storage 2>/dev/null || true
	mountpoint -q /sys/kernel/config || mount -t configfs none /sys/kernel/config

	stop
	mkdir -p "$G"
	echo 0x1d6b > "$G/idVendor"    # Linux Foundation
	echo 0x0104 > "$G/idProduct"   # Multifunction Composite Gadget
	echo 0x0100 > "$G/bcdDevice"
	echo 0x0200 > "$G/bcdUSB"

	mkdir -p "$G/strings/0x409"
	echo "usbstoragescreen"      > "$G/strings/0x409/manufacturer"
	echo "USB Storage Screen"      > "$G/strings/0x409/product"
	serial_number          > "$G/strings/0x409/serialnumber"

	mkdir -p "$G/configs/c.1/strings/0x409"
	echo "USB Storage Screen storage" > "$G/configs/c.1/strings/0x409/configuration"
	echo 0x80 > "$G/configs/c.1/bmAttributes"   # bus powered
	echo 500  > "$G/configs/c.1/MaxPower"       # mA

	mkdir -p "$G/functions/$FUNC"
	local lun="$G/functions/$FUNC/lun.0"
	echo 1 > "$G/functions/$FUNC/stall"
	echo 1 > "$lun/removable"   # lets the PC "eject" it; also makes Windows write through
	echo 0 > "$lun/cdrom"
	echo 0 > "$lun/ro"
	echo 0 > "$lun/nofua"
	# 8-char vendor, 16-char product, 4-char revision
	printf '%-8s%-16s%-4s' "USBSTOR" "Storage Screen" "1.0" > "$lun/inquiry_string"
	echo "$dev" > "$lun/file"
	ln -s "$G/functions/$FUNC" "$G/configs/c.1/"

	tries=50
	while [ -z "$(ls /sys/class/udc 2>/dev/null)" ] && [ $tries -gt 0 ]; do sleep 0.2; tries=$((tries - 1)); done
	local udc; udc=$(ls /sys/class/udc | head -n1)
	[ -n "$udc" ] || { log "no USB device controller found (is dtoverlay=dwc2,dr_mode=peripheral in config.txt?)"; exit 1; }
	echo "$udc" > "$G/UDC"
	log "exposing $dev via $udc"
}

case "${1:-start}" in
	start) start ;;
	stop) stop ;;
	*) echo "usage: $0 start|stop" >&2; exit 2 ;;
esac
