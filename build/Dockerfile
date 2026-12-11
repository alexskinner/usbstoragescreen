# Build environment for the usbstoragescreen Raspberry Pi Zero 2 W image.
# Runs natively on arm64 hosts (Apple Silicon); on x86_64 hosts Docker needs
# binfmt/qemu emulation for the arm64 chroot step.
FROM --platform=linux/arm64 debian:trixie
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl xz-utils fdisk e2fsprogs dosfstools util-linux \
        zerofree file python3 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /work
