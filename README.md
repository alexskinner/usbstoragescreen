# usbstoragescreen

Turn a **Raspberry Pi Zero 2 W** into a plug-in display player. Plug it into
any computer with one USB cable and it shows up as an ordinary USB drive.
Drop pictures or videos into its `media/` folder, eject, and it plays them on
whatever screen is connected to its HDMI port. A `config.json` on the same
drive controls resolution, orientation, slideshow timing and more.

There's nothing to install on the computer, it needs no network, and the
same cable powers the Pi.

```
 PC ──USB──▶ Pi Zero 2 W ──HDMI──▶ screen
   (power + "USBSTORSCRN" drive)
```

Typical uses: a picture frame, a looping video behind a counter, a small
status or info screen built into a PC case, or digital signage you update by
plugging in a laptop.

## Contents

- [What you need](#what-you-need)
- [Quick start](#quick-start)
- [Using the drive](#using-the-drive)
- [config.json reference](#configjson-reference)
- [Supported files](#supported-files)
- [Troubleshooting](#troubleshooting)
- [Building the image](#building-the-image)
- [How it works](#how-it-works)
- [Known limitations](#known-limitations)
- [Contributing](#contributing)
- [License](#license)

## What you need

| Item | Notes |
|---|---|
| Raspberry Pi Zero 2 W | Other Pis aren't supported. The Pi 3B and the USB ports on a Pi 4 or 5 can't act as a USB drive. |
| microSD card, 8 GB or larger | Everything beyond about 3.6 GB becomes the USB drive. |
| Micro-USB **data** cable | Some cheap cables are charge-only and won't work. Use one that has synced a phone. |
| Mini-HDMI to HDMI cable or adapter | |
| A computer with Docker | Only needed to build the image. |

## Quick start

1. **Get an image.** Build one with `./build.sh` (see
   [Building the image](#building-the-image)), or download one from this
   repository's Releases page if one is published there.
2. **Flash it** with [Raspberry Pi Imager](https://www.raspberrypi.com/software/)
   (choose "Use custom", and answer **No** to OS customisation) or
   [balenaEtcher](https://etcher.balena.io/). Both accept the `.img.xz` file
   directly.
3. **Connect HDMI** to the Pi's mini-HDMI port.
4. **Plug the PC into the port marked `USB`.** That's the middle of the three
   ports along the long edge, between the mini-HDMI port and `PWR IN`. That
   one port carries both power and data, so nothing else needs plugging in.
   Don't use `PWR IN`: it has no data lines, so the Pi will run but the
   computer won't see a drive.

   ```
   [ mini-HDMI ]   [ USB ] ◀── PC   [ PWR IN ]
   ```
5. **Wait.** The first boot takes about a minute, because the Pi creates the
   drive in the free space on the card. Later boots take 20–30 seconds.

When it's ready:

- the green LED blinks a heartbeat (two quick blinks, then a pause)
- the screen shows **"USB Storage Screen is ready"**
- a drive called **USBSTORSCRN** appears on the computer, containing
  `config.json`, `README.txt` and an empty `media/` folder

## Using the drive

1. Copy pictures and/or videos into `media/`. Sub-folders are fine.
2. Edit `config.json` if you want to change anything.
3. **Eject** the drive (Finder's eject button, or "Safely Remove" on
   Windows).

Playback starts within a few seconds of ejecting, and the drive reappears on
the computer so you can keep editing. If you don't eject, the Pi reloads
about 4 seconds after the computer stops writing to the drive.

Behaviour by content:

- **One picture:** shown permanently.
- **Several pictures:** a slideshow, changing every
  `slideshow_interval_seconds`.
- **One video:** loops forever.
- **A mix:** everything plays in order and the playlist loops.
- **An empty folder:** the "ready" screen is shown.

### Play order

- **Default (`"shuffle": false`): alphabetical, in natural order.** Numbers
  sort by value, so `2.jpg` comes before `10.jpg`, and upper and lower case
  are treated the same.
- **Sub-folders** are included and sorted by their full path, so everything
  in `media/a/` plays before `media/b/`.
- **Pictures and videos share one list.** After the last file it starts
  again from the first.
- **`"shuffle": true`** plays in random order. You get a new random order
  each time the playlist reloads: at boot, after an eject, or after a
  change.

To choose the order yourself, start the file names with numbers, for example
`01-intro.mp4`, `02-logo.png`, `03-photo.jpg`.

Writes that don't change anything, such as Spotlight indexing, `.DS_Store`
files and Windows thumbnail caches, are ignored. The screen only reloads when
`config.json` or a playable file actually changes.

> **Why eject matters:** the computer has read-write access and the Pi only
> ever reads. Ejecting makes the computer finish writing, so the Pi never
> sees a half-copied file.

## config.json reference

```json
{
  "resolution": "auto",
  "orientation": "landscape",
  "fit": "contain",
  "mode": "auto",
  "file": "",
  "slideshow_interval_seconds": 10,
  "shuffle": false,
  "audio": true,
  "volume": 100,
  "background_color": "#000000",
  "hardware_decoding": true,
  "extra_mpv_options": []
}
```

| Setting | Values | Default | What it does |
|---|---|---|---|
| `resolution` | `"auto"`, `"1920x1080"`, `"1280x720@60"`, … | `"auto"` | HDMI output mode. `"auto"` uses the screen's preferred mode. If the screen doesn't support the mode you ask for, its preferred mode is used instead. |
| `orientation` | `"landscape"`, `"portrait"`, `"landscape-flipped"`, `"portrait-flipped"` | `"landscape"` | Which way the **screen** is mounted. `portrait` rotates 90° clockwise, for a screen turned a quarter-turn anticlockwise. If the picture is upside down, use the `-flipped` variant. Leave `resolution` as the screen's normal mode; don't swap the width and height. |
| `fit` | `"contain"`, `"cover"`, `"stretch"` | `"contain"` | `contain` shows the whole picture with bars, `cover` fills the screen by cropping, and `stretch` fills it by distorting. |
| `mode` | `"auto"`, `"image"`, `"slideshow"`, `"video"` | `"auto"` | `auto` plays everything. `image` shows the first picture only, `slideshow` plays pictures only, and `video` plays videos only. |
| `file` | a path inside `media/`, e.g. `"promo/intro.mp4"` | `""` | Show just this one file and ignore the rest. |
| `slideshow_interval_seconds` | 0.5 – 86400 | `10` | How long each picture stays on screen. |
| `shuffle` | `true` / `false` | `false` | Random order. |
| `audio` | `true` / `false` | `true` | Send video sound to HDMI. |
| `volume` | 0 – 130 | `100` | HDMI audio volume. |
| `background_color` | `"#RRGGBB"` | `"#000000"` | Colour of the bars around pictures and videos. |
| `hardware_decoding` | `true` / `false` | `true` | Use the Pi's H.264 hardware decoder. Turn it off only when troubleshooting. |
| `extra_mpv_options` | list of strings, e.g. `["--video-zoom=0.1"]` | `[]` | Extra [mpv](https://mpv.io/manual/stable/) options, for advanced use. |

**What happens with mistakes:**

- An invalid value falls back to its default, and the screen shows what was
  wrong for 8 seconds.
- Unknown settings are ignored. Keys starting with `_` or `//` are ignored
  too, so you can use them for comments.
- A missing or unreadable `config.json` means all the defaults are used.

## Supported files

| Type | Extensions |
|---|---|
| Pictures | `.jpg` `.jpeg` `.png` `.bmp` `.gif` `.webp` `.tif` `.tiff` |
| Video | `.mp4` `.m4v` `.mov` `.mkv` `.webm` `.avi` `.ts` `.m2ts` `.mpg` `.mpeg` `.wmv` `.flv` `.3gp` |

- **Video:** H.264 (the usual `.mp4`) up to 1080p is decoded in hardware and
  plays smoothly. HEVC/H.265, VP9 and AV1 are decoded in software and will
  usually stutter. Convert them to H.264 first, for example with
  [HandBrake](https://handbrake.fr/) or
  `ffmpeg -i in.mov -c:v libx264 -crf 20 -c:a aac out.mp4`.
- **Pictures:** phone photos are turned upright using their rotation tag.
  Anything larger than 1920 px is shrunk on the Pi, and the shrunk copy is
  cached, so a large photo takes about a second to appear the first time
  only.
- **Ignored:** junk files that macOS and Windows leave on drives (`._*`,
  `.DS_Store`, `System Volume Information`, `$RECYCLE.BIN`, `Thumbs.db`, …).

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| No drive appears, but the screen says "ready" | The cable is in `PWR IN` instead of `USB`, or the cable is charge-only. |
| No drive and no picture, and the LED is solid or off | It didn't boot. Re-flash with verification on, and check the cable. |
| The LED heartbeat stops and restarts | The Pi is rebooting from lack of power. Use a different USB port (USB-C or USB 3 ports usually supply more), or a powered hub. |
| macOS says "disk not readable" | Click **Ignore**, never **Initialize**. The drive is exFAT with no partition table, which macOS handles, but initializing it would break the layout. |
| A video stutters | It's probably not H.264, or it's above 1080p. Convert it. |
| A picture or video is sideways | Set `orientation` to match how the screen is mounted. If only one file is wrong, rotate and re-save that file. |
| Changes don't appear | Eject the drive, or wait about 4 seconds after copying finishes. |

**The diagnostics log:** 90 seconds after every boot, the Pi writes
`usbstoragescreen-log.txt` to the card's small **bootfs** partition. It includes
service status, partitions, USB state, HDMI status, power warnings and the
recent system log. To read it, unplug the Pi and put the card in a
computer; bootfs mounts as a normal drive. Please attach this file to any
bug report.

**Maintenance login:** the image has a user `usbstoragescreen` with password
`usbstoragescreen` and SSH enabled. The board has no network out of the box (the
Zero 2 W has no Ethernet, and WiFi isn't configured), so this is reachable
only with a keyboard attached, or after you set up WiFi with
`sudo nmtui`. **If you connect it to a network, change the password**
(`passwd`).

## Building the image

Requirements: Docker, and about 6 GB of free disk space. It builds natively
on Apple Silicon and on arm64 Linux. On x86_64, Docker needs arm64 emulation
(QEMU/binfmt, which Docker Desktop includes).

```bash
git clone https://github.com/alexskinner/usbstoragescreen.git
cd usbstoragescreen
./build.sh
```

The output is `dist/usbstoragescreen-pi-zero2w-YYYYMMDD.img.xz`, plus a `.sha256`
file.

Everything third-party is fetched at build time. This repository contains
only scripts and configuration:

- The [Raspberry Pi OS Lite (64-bit)](https://www.raspberrypi.com/software/operating-systems/)
  base image is downloaded from `downloads.raspberrypi.com` and checked
  against the SHA-256 pinned in `build/build-image.sh`. It's cached in a
  Docker volume (`usbstoragescreen-pi`), so later builds don't download it again.
- mpv, exfatprogs, Pillow and fonts are installed from the Raspberry Pi OS
  and Debian apt repositories inside the build.

To move to a newer Raspberry Pi OS release, update `BASE_URL` and
`BASE_SHA256` in `build/build-image.sh`.

### Running the tests

```bash
python3 -m unittest discover -s tests -v
```

The image-handling tests need Pillow (`pip install pillow`) and are skipped
without it.

### Repository layout

```
build.sh                  entry point: builds the Docker image and runs the build
build/Dockerfile          Debian build environment
build/build-image.sh      download, resize partitions, chroot, finalise, compress
build/customize.sh        runs inside the image: packages, users, services
overlay/                  files copied into the image's root filesystem
  usr/lib/usbstoragescreen/      player (usbstoragescreen.py), first boot, USB gadget, boot log
  etc/systemd/system/     the services and timer
  usr/share/usbstoragescreen/defaults/   config.json and README.txt copied to the drive
tests/                    unit tests for the player
```

## How it works

- **Base:** Raspberry Pi OS Lite, 64-bit. The root partition is fixed at
  3 GiB, and Pi OS's own first-boot resize is removed, so the rest of the
  card is free for media. cloud-init, userconf and Pi OS's USB network
  gadget are removed.
- **USB device mode:** `dtoverlay=dwc2,dr_mode=peripheral` puts the Zero's
  USB port into device mode.
- **First boot** (`usbstoragescreen-firstboot`): adds partition 3 after the root
  partition and formats it exFAT with the label `USBSTORSCRN`. It copies in
  `config.json`, `README.txt` and `media/`, and generates the device's SSH
  host keys. udev links the partition as `/dev/usbstoragescreen-media`.
- **USB drive** (`usbstoragescreen-gadget`): uses configfs and `usb_f_mass_storage`
  to expose that partition to the computer as a removable drive. The
  computer reads and writes it.
- **Player** (`usbstoragescreen-player`, `usbstoragescreen.py`):
  - Mounts the partition **read-only**, builds the playlist from
    `config.json` and runs mpv directly on DRM/KMS. There's no desktop.
  - mpv is tried with GPU output and V4L2 hardware decoding first, then GPU
    output without hardware decoding, then plain DRM output.
  - **Change detection:** the player watches the partition's write counter.
    After 4 quiet seconds, or an eject, it fingerprints `config.json` and
    the media files through a separate read-only loop mount. It only
    reloads if something that matters changed.
  - It handles HDMI being connected or disconnected at any time.
- **Diagnostics:** `usbstoragescreen-bootlog.timer` writes the log to bootfs 90
  seconds after boot. The green LED uses the heartbeat trigger.

## Known limitations

- Pi Zero 2 W only.
- Hardware video decoding is H.264 only, up to 1080p.
- The "ready" and error screens aren't rotated in portrait mode, though your
  pictures and videos are.
- There's no network setup in the image yet, so there's no remote
  management.
- Only the computer writes to the drive. The Pi never does, by design.

## Contributing

Issues and pull requests are welcome. Please run the tests before opening a
pull request. For anything boot or hardware related, attach
`usbstoragescreen-log.txt`.

## License

[MIT](LICENSE).

Images built with this project contain Raspberry Pi OS and Debian packages,
which are distributed under their own licenses (mostly GPL and other open
source licenses). If you publish built images, you're redistributing that
software under those terms.
