#!/bin/bash
# First boot: create the media partition in the free space after the root
# filesystem (whatever size the SD card is), format it and copy in the default
# config.json + README. Also generates this device's SSH host keys.
set -euo pipefail

MEDIA_DEV=/dev/usbstoragescreen-media   # udev symlink to mmcblk0p3
FSLABEL=USBSTORSCRN
DEFAULTS=/usr/share/usbstoragescreen/defaults
STAMP=/var/lib/usbstoragescreen/firstboot-done

log() { echo "usbstoragescreen-firstboot: $*"; }

wait_for() {
	local path=$1 tries=${2:-50}
	while [ ! -e "$path" ] && [ "$tries" -gt 0 ]; do
		udevadm settle -t 1 || true
		sleep 0.2
		tries=$((tries - 1))
	done
	[ -e "$path" ]
}

create_media_partition() {
	local rootpart disk
	rootpart=$(findmnt -no SOURCE /)
	disk=/dev/$(lsblk -no PKNAME "$rootpart")
	log "root is $rootpart on $disk; creating media partition"

	# MBR card (the Pi Zero 2 W boot ROM needs MBR): add partition 3, type 7
	# (exFAT), from the end of the root partition to the end of the card. The
	# start must be explicit: sfdisk would otherwise use the small gap that
	# sits before the boot partition.
	local name start size
	name=$(basename "$(readlink -f "$rootpart")")
	start=$(( $(cat "/sys/class/block/$name/start") + $(cat "/sys/class/block/$name/size") ))
	start=$(( (start + 2047) / 2048 * 2048 ))   # 1 MiB aligned
	echo "${start},,7" | sfdisk --append --no-reread --no-tell-kernel "$disk"
	partx -a -n 3 "$disk" 2>/dev/null || partx -u "$disk"

	wait_for "$MEDIA_DEV" || { log "media partition did not appear"; return 1; }
}

format_media_partition() {
	local dev=$1
	if modprobe exfat 2>/dev/null && command -v mkfs.exfat >/dev/null; then
		log "formatting $dev as exFAT"
		mkfs.exfat -L "$FSLABEL" "$dev"
	else
		log "exFAT unavailable; formatting $dev as FAT32 (4 GB max file size)"
		mkfs.vfat -F 32 -n "$FSLABEL" "$dev"
	fi

	local mnt; mnt=$(mktemp -d)
	mount "$dev" "$mnt"
	cp -r "$DEFAULTS"/. "$mnt"/
	mkdir -p "$mnt/media"
	sync
	umount "$mnt"
	rmdir "$mnt"
}

main() {
	local dev="$MEDIA_DEV"
	if [ ! -e "$dev" ]; then
		create_media_partition
		format_media_partition "$(readlink -f "$dev")"
	else
		log "media partition already present"
	fi

	if ! ls /etc/ssh/ssh_host_*_key >/dev/null 2>&1; then
		log "generating SSH host keys"
		ssh-keygen -A
	fi

	mkdir -p "$(dirname "$STAMP")"
	touch "$STAMP"
	sync
	log "done"
}

main "$@"
