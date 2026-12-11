#!/bin/bash
# Turn Raspberry Pi OS Lite (64-bit) into the usbstoragescreen image:
#   - grow the root partition to ROOT_MIB so mpv fits, and stop Pi OS from
#     growing it to fill the card (the rest of the card becomes the USB drive
#     on first boot)
#   - install mpv + the usbstoragescreen overlay inside a chroot
#   - enable USB device mode (dwc2) and set up config.txt / cmdline.txt
set -euo pipefail

BASE_URL=https://downloads.raspberrypi.com/raspios_lite_arm64/images/raspios_lite_arm64-2026-12-11/2026-12-11-raspios-trixie-arm64-lite.img.xz
BASE_SHA256=90ecad90745ae6eaaed5d3ae1641496ad076d77a9117a752ed98afbbd6ad92d4
ROOT_MIB=3072
CACHE=/work/cache
OUT=/work/dist
NAME=usbstoragescreen-pi-zero2w-$(date +%Y%m%d)
IMG=$CACHE/$NAME.img
R=/mnt/root

log() { echo "== $*"; }

cleanup() {
	set +e
	for m in boot/firmware dev/pts dev proc sys run; do umount "$R/$m" 2>/dev/null; done
	umount "$R" 2>/dev/null
	[ -n "${LOOP:-}" ] && losetup -d "$LOOP" 2>/dev/null
	[ -n "${BLOOP:-}" ] && losetup -d "$BLOOP" 2>/dev/null
}
trap cleanup EXIT

log "base image"
if ! echo "$BASE_SHA256  $CACHE/base.img.xz" | sha256sum -c --status 2>/dev/null; then
	curl -fL -o "$CACHE/base.img.xz" "$BASE_URL"
	echo "$BASE_SHA256  $CACHE/base.img.xz" | sha256sum -c
fi
xz -dc "$CACHE/base.img.xz" > "$IMG"

log "grow root partition to $ROOT_MIB MiB"
read -r BOOT_START BOOT_SIZE < <(sfdisk -d "$IMG" | awk -F'[=,]' '/img1 :/{gsub(/ /,"");print $2, $4}')
read -r ROOT_START < <(sfdisk -d "$IMG" | awk -F'[=,]' '/img2 :/{gsub(/ /,"");print $2}')
ROOT_SECTORS=$((ROOT_MIB * 2048))
truncate -s $(( (ROOT_START + ROOT_SECTORS) * 512 )) "$IMG"
echo "$ROOT_START,$ROOT_SECTORS" | sfdisk -N 2 --no-reread -q "$IMG"
LOOP=$(losetup -f --show -o $((ROOT_START * 512)) --sizelimit $((ROOT_SECTORS * 512)) "$IMG")
BLOOP=$(losetup -f --show -o $((BOOT_START * 512)) --sizelimit $((BOOT_SIZE * 512)) "$IMG")
e2fsck -fy "$LOOP" >/dev/null || [ $? -le 1 ]
resize2fs "$LOOP"

log "chroot customisation"
mkdir -p "$R"
mount "$LOOP" "$R"
mount "$BLOOP" "$R/boot/firmware"
mount -t proc proc "$R/proc"; mount -t sysfs sys "$R/sys"
mount --bind /dev "$R/dev"; mount --bind /dev/pts "$R/dev/pts"; mount -t tmpfs tmpfs "$R/run"
cp /work/build/customize.sh "$R/tmp/customize.sh"
tar -C /work/overlay --exclude=__pycache__ --exclude=.DS_Store -cf - . | tar -C "$R/tmp" --one-top-level=overlay -xf - --no-same-owner
mv "$R/etc/resolv.conf" "$R/etc/resolv.conf.usbstoragescreen-orig" 2>/dev/null || true
cp /etc/resolv.conf "$R/etc/resolv.conf"
chroot "$R" /bin/bash /tmp/customize.sh
rm -f "$R/etc/resolv.conf"
mv "$R/etc/resolv.conf.usbstoragescreen-orig" "$R/etc/resolv.conf" 2>/dev/null || true
rm -rf "$R/tmp/customize.sh" "$R/tmp/overlay"

log "boot partition"
B=$R/boot/firmware
# No " resize": Pi OS would otherwise grow the root partition over the whole
# card (and change the disk ID) on first boot.
sed -i 's/ resize//; s/$/ consoleblank=0 logo.nologo vt.global_cursor_default=0/' "$B/cmdline.txt"
cat >> "$B/config.txt" <<'CFG'

# --- usbstoragescreen ---
# USB device mode on the "USB" micro-USB port, so the PC sees a drive.
dtoverlay=dwc2,dr_mode=peripheral
# Green LED blinks a heartbeat once Linux is running.
dtparam=act_led_trigger=heartbeat
camera_auto_detect=0
disable_splash=1
CFG
sed -i 's/^camera_auto_detect=1/#camera_auto_detect=1/' "$B/config.txt"
rm -f "$B/user-data" "$B/meta-data" "$B/network-config"
cat > "$B/usbstoragescreen-readme.txt" <<'TXT'
This is the usbstoragescreen SD card for a Raspberry Pi Zero 2 W.
After the Pi has booted, usbstoragescreen-log.txt appears here with diagnostics.
Media and config.json live on the USBSTORSCRN drive the Pi shows over USB.
TXT
echo "--- cmdline.txt"; cat "$B/cmdline.txt"

cleanup; trap - EXIT
LOOP=$(losetup -f --show -o $((ROOT_START * 512)) --sizelimit $((ROOT_SECTORS * 512)) "$IMG")
e2fsck -fy "$LOOP" >/dev/null || [ $? -le 1 ]
zerofree "$LOOP"
losetup -d "$LOOP"

log "compress"
mkdir -p "$OUT"
xz -T0 -6 -c "$IMG" > "$OUT/$NAME.img.xz"
(cd "$OUT" && sha256sum "$NAME.img.xz" > "$NAME.img.xz.sha256")
rm -f "$IMG"
ls -la "$OUT/$NAME.img.xz"; cat "$OUT/$NAME.img.xz.sha256"
