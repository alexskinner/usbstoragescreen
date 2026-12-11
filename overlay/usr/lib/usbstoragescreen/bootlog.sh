#!/bin/bash
# Copy a diagnostic log to the SD card's boot partition (bootfs), which a Mac
# or PC can open by putting the card in a card reader. Runs once per boot.
OUT=/boot/firmware/usbstoragescreen-log.txt
{
	echo "usbstoragescreen diagnostic log - $(date -Is)"
	echo "image: $(cat /usr/share/usbstoragescreen/build-date 2>/dev/null)"
	echo "uptime: $(cut -d' ' -f1 /proc/uptime)s"
	echo; echo "== services"
	systemctl --no-pager status usbstoragescreen-firstboot usbstoragescreen-gadget usbstoragescreen-player 2>&1 | head -60
	echo; echo "== partitions"; lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL 2>&1
	echo; echo "== usb device controller"; ls /sys/class/udc 2>&1
	echo "state: $(cat /sys/class/udc/*/state 2>/dev/null)"
	echo; echo "== hdmi"
	for c in /sys/class/drm/card*-HDMI-A-*; do echo "$c: $(cat "$c/status" 2>/dev/null)"; done
	echo; echo "== undervoltage/throttling (0x0 is good)"; vcgencmd get_throttled 2>&1
	echo; echo "== failed units"; systemctl --no-pager --failed 2>&1
	echo; echo "== journal (this boot)"; journalctl -b --no-pager -o short-monotonic 2>&1 | tail -n 1500
} > "$OUT.tmp" 2>&1
mv -f "$OUT.tmp" "$OUT"
sync
