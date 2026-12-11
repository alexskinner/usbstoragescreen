#!/bin/bash
# Build the usbstoragescreen SD card image for the Raspberry Pi Zero 2 W.
# Requires Docker. Output goes to ./dist.
set -euo pipefail
cd "$(dirname "$0")"
docker build -q -t usbstoragescreen-builder build >/dev/null
docker volume create usbstoragescreen-pi >/dev/null
mkdir -p dist
# --privileged: loop-mounts the image's partitions to modify them.
docker run --rm --privileged \
	-v "$PWD/build:/work/build:ro" \
	-v "$PWD/overlay:/work/overlay:ro" \
	-v usbstoragescreen-pi:/work/cache \
	-v "$PWD/dist:/work/dist" \
	usbstoragescreen-builder /work/build/build-image.sh
