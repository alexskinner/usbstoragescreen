#!/usr/bin/env python3
"""usbstoragescreen player.

Mounts the USB media partition read-only, reads config.json, builds a playlist
from the media folder and plays it full screen on HDMI with mpv. Watches for
the PC writing to the drive (or ejecting it) and reloads when it goes quiet.

The PC has read/write access to the partition through the USB gadget; this
side only ever mounts it read-only. A read-only mount still caches what it has
read, so after the PC changes something the partition is unmounted and
mounted again before the new content is used.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path

MEDIA_DEV = Path("/dev/usbstoragescreen-media")  # udev symlink to the media partition
RUN_DIR = Path("/run/usbstoragescreen")
MOUNT_DIR = RUN_DIR / "drive"
PROBE_DIR = RUN_DIR / "probe"
IMAGE_CACHE = Path("/var/cache/usbstoragescreen/images")
LUN_FILE = Path("/sys/kernel/config/usb_gadget/usbstoragescreen/functions/mass_storage.usb0/lun.0/file")
DRM_DIR = Path("/sys/class/drm")

CONFIG_NAME = "config.json"
MEDIA_DIR_NAME = "media"

POLL_SECONDS = 1.0
QUIET_SECONDS = 4.0          # PC must stop writing for this long before we reload
FAST_FAIL_SECONDS = 8.0      # mpv dying sooner than this counts as a failed start

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff"}
VIDEO_EXTS = {".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".ts", ".m2ts",
              ".mpg", ".mpeg", ".wmv", ".flv", ".3gp"}
IGNORED_NAMES = {"system volume information", "$recycle.bin", ".trashes",
                 ".spotlight-v100", ".fseventsd", ".ds_store", "thumbs.db"}

ORIENTATIONS = {
    "landscape": 0,
    "portrait": 90,
    "landscape-flipped": 180,
    "portrait-flipped": 270,
}
FITS = {"contain", "cover", "stretch"}
MODES = {"auto", "image", "slideshow", "video"}

DEFAULT_CONFIG: dict = {
    "resolution": "auto",
    "orientation": "landscape",
    "fit": "contain",
    "mode": "auto",
    "file": "",
    "slideshow_interval_seconds": 10,
    "shuffle": False,
    "audio": True,
    "volume": 100,
    "background_color": "#000000",
    "hardware_decoding": True,
    "extra_mpv_options": [],
}

RESOLUTION_RE = re.compile(r"^(\d{3,5})x(\d{3,5})(?:@(\d{2,3}(?:\.\d+)?))?$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def log(msg: str) -> None:
    print(f"usbstoragescreen: {msg}", flush=True)


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

@dataclass
class Config:
    values: dict
    warnings: list[str] = field(default_factory=list)

    def __getitem__(self, key: str):
        return self.values[key]


def parse_config(text: str | None) -> Config:
    """Merge user JSON over the defaults, replacing invalid values with the
    default and recording a human-readable warning for each problem."""
    values = dict(DEFAULT_CONFIG)
    warnings: list[str] = []
    if text is None:
        return Config(values, ["config.json not found - using defaults"])

    try:
        user = json.loads(text)
    except json.JSONDecodeError as e:
        return Config(values, [f"config.json is not valid JSON (line {e.lineno}, column {e.colno}: {e.msg}) - using defaults"])
    if not isinstance(user, dict):
        return Config(values, ["config.json must contain a { ... } object - using defaults"])

    def bad(key, why):
        warnings.append(f'"{key}": {why} - using {json.dumps(DEFAULT_CONFIG[key])}')

    for key, val in user.items():
        if key.startswith("_") or key.startswith("//"):
            continue  # allow "_comment" style keys
        if key not in DEFAULT_CONFIG:
            warnings.append(f'unknown setting "{key}" ignored')
            continue

        if key == "resolution":
            if not isinstance(val, str) or not (val.lower() == "auto" or RESOLUTION_RE.match(val.strip())):
                bad(key, 'must be "auto" or like "1920x1080" / "1920x1080@60"')
                continue
            val = val.strip().lower()
        elif key == "orientation":
            if not isinstance(val, str) or val.strip().lower() not in ORIENTATIONS:
                bad(key, "must be one of " + ", ".join(ORIENTATIONS))
                continue
            val = val.strip().lower()
        elif key == "fit":
            if not isinstance(val, str) or val.strip().lower() not in FITS:
                bad(key, "must be one of " + ", ".join(sorted(FITS)))
                continue
            val = val.strip().lower()
        elif key == "mode":
            if not isinstance(val, str) or val.strip().lower() not in MODES:
                bad(key, "must be one of " + ", ".join(sorted(MODES)))
                continue
            val = val.strip().lower()
        elif key == "file":
            if not isinstance(val, str):
                bad(key, "must be a file name in the media folder, or empty")
                continue
            val = val.strip()
        elif key == "slideshow_interval_seconds":
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not (0.5 <= val <= 86400):
                bad(key, "must be a number of seconds between 0.5 and 86400")
                continue
        elif key == "volume":
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not (0 <= val <= 130):
                bad(key, "must be a number from 0 to 130")
                continue
        elif key in ("shuffle", "audio", "hardware_decoding"):
            if not isinstance(val, bool):
                bad(key, "must be true or false")
                continue
        elif key == "background_color":
            if not isinstance(val, str) or not COLOR_RE.match(val.strip()):
                bad(key, 'must be a colour like "#000000"')
                continue
            val = val.strip()
        elif key == "extra_mpv_options":
            if not isinstance(val, list) or not all(isinstance(o, str) and o.startswith("--") for o in val):
                bad(key, 'must be a list like ["--option=value"]')
                continue
        values[key] = val

    return Config(values, warnings)


# --------------------------------------------------------------------------
# Media discovery
# --------------------------------------------------------------------------

def natural_key(path: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", path)]


def media_kind(name: str) -> str | None:
    ext = os.path.splitext(name)[1].lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    return None


def scan_media(media_dir: Path) -> list[tuple[Path, str]]:
    """All playable files under media_dir (recursively), in natural name order,
    skipping hidden files and the junk macOS/Windows leave on USB drives."""
    found: list[tuple[str, Path, str]] = []
    if not media_dir.is_dir():
        return []
    for root, dirs, files in os.walk(media_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in IGNORED_NAMES]
        for name in files:
            if name.startswith(".") or name.lower() in IGNORED_NAMES:
                continue  # includes macOS "._foo.jpg" AppleDouble files
            kind = media_kind(name)
            if kind:
                p = Path(root) / name
                found.append((str(p.relative_to(media_dir)), p, kind))
    found.sort(key=lambda t: natural_key(t[0]))
    return [(p, kind) for _, p, kind in found]


@dataclass
class Playlist:
    items: list[Path]
    single: bool          # one item that should be held/looped forever
    note: str = ""        # explanation when nothing can be played


def build_playlist(cfg: Config, media_dir: Path) -> Playlist:
    media = scan_media(media_dir)

    if cfg["file"]:
        target = (media_dir / cfg["file"]).resolve()
        try:
            target.relative_to(media_dir.resolve())
        except ValueError:
            return Playlist([], True, f'"file" must be inside the {MEDIA_DIR_NAME} folder')
        if not target.is_file():
            return Playlist([], True, f'"file": {cfg["file"]} was not found in the {MEDIA_DIR_NAME} folder')
        if media_kind(target.name) is None:
            return Playlist([], True, f'"file": {cfg["file"]} is not a supported image or video')
        return Playlist([Path(os.path.normpath(media_dir / cfg["file"]))], True)

    mode = cfg["mode"]
    if mode == "image":
        images = [p for p, k in media if k == "image"]
        if not images:
            return Playlist([], True, f"no images in the {MEDIA_DIR_NAME} folder")
        return Playlist([images[0]], True)
    if mode == "slideshow":
        items = [p for p, k in media if k == "image"]
        what = "images"
    elif mode == "video":
        items = [p for p, k in media if k == "video"]
        what = "videos"
    else:
        items = [p for p, _ in media]
        what = "images or videos"
    if not items:
        return Playlist([], False, f"no {what} in the {MEDIA_DIR_NAME} folder")
    return Playlist(items, len(items) == 1)


# --------------------------------------------------------------------------
# Picture preparation
# --------------------------------------------------------------------------

def prepare_image(src: Path, cache_dir: Path, max_edge: int) -> Path:
    """Return a picture that mpv can show as-is: turned the right way up
    (phones store photos sideways plus an EXIF "rotate" tag) and no bigger than
    max_edge on either side (the Pi's GPU can't draw over 2048 px). Pictures
    that already qualify are returned unchanged; converted copies are cached,
    keyed on the file's path, size and modification time."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return src
    try:
        st = src.stat()
        key = hashlib.sha1(f"{src}|{st.st_size}|{st.st_mtime_ns}|{max_edge}".encode()).hexdigest()
        for ext in (".jpg", ".png"):
            cached = cache_dir / (key + ext)
            if cached.exists():
                return cached
        Image.MAX_IMAGE_PIXELS = 250_000_000
        with Image.open(src) as im:
            # Leave animated GIF/WebP/PNG to mpv. (iPhone JPEGs open as
            # multi-frame "MPO" because of their HDR gain map; those are
            # still photos and use the first frame.)
            if im.format in ("GIF", "WEBP", "PNG") and getattr(im, "is_animated", False):
                return src
            orientation = im.getexif().get(0x0112, 1)
            if orientation in (0, 1) and max(im.size) <= max_edge:
                return src
            im.draft("RGB", (max_edge, max_edge))  # fast reduced-size JPEG decode
            out = ImageOps.exif_transpose(im)
            out.thumbnail((max_edge, max_edge), Image.LANCZOS)
            has_alpha = out.mode in ("RGBA", "LA", "PA") or "transparency" in out.info
            cache_dir.mkdir(parents=True, exist_ok=True)
            if has_alpha:
                dst = cache_dir / (key + ".png")
                tmp = dst.with_suffix(".tmp")
                out.convert("RGBA").save(tmp, "PNG")
            else:
                dst = cache_dir / (key + ".jpg")
                tmp = dst.with_suffix(".tmp")
                out.convert("RGB").save(tmp, "JPEG", quality=92)
            os.replace(tmp, dst)
            return dst
    except Exception as e:  # unreadable or unusual file: let mpv try the original
        log(f"could not prepare {src.name}: {e}")
        return src


def prepare_playlist(items: list[Path], cache_dir: Path, max_edge: int) -> list[Path]:
    """Prepare every picture in the playlist and delete cached copies that are
    no longer used."""
    out = [prepare_image(p, cache_dir, max_edge) if media_kind(p.name) == "image" else p
           for p in items]
    keep = {p for p in out if p.parent == cache_dir}
    if cache_dir.is_dir():
        for f in cache_dir.iterdir():
            if f not in keep:
                f.unlink(missing_ok=True)
    return out


# --------------------------------------------------------------------------
# Display
# --------------------------------------------------------------------------

def hdmi_connectors() -> list[Path]:
    return sorted(DRM_DIR.glob("card*-HDMI-A-*"))


def connected_hdmi() -> Path | None:
    for c in hdmi_connectors():
        try:
            if (c / "status").read_text().strip() == "connected":
                return c
        except OSError:
            pass
    return None


def supported_modes(connector: Path | None) -> set[str]:
    if connector is None:
        return set()
    try:
        return {m.strip() for m in (connector / "modes").read_text().split() if m.strip()}
    except OSError:
        return set()


def resolve_drm_mode(resolution: str, modes: set[str], warnings: list[str]) -> str:
    """Turn the configured resolution into an mpv --drm-mode value, falling
    back to the display's preferred mode if the display doesn't offer it."""
    if resolution == "auto":
        return "preferred"
    m = RESOLUTION_RE.match(resolution)
    wh = f"{m.group(1)}x{m.group(2)}"
    if modes and wh not in modes:
        warnings.append(f'display does not support {wh} (it offers {", ".join(sorted(modes, key=natural_key, reverse=True)[:6])}) - using its preferred mode')
        return "preferred"
    return resolution


# The Pi Zero 2 W GPU (VideoCore IV) can't draw anything wider or taller than
# 2048 px, so phone photos (e.g. 5712x4284) would show black. Shrink anything
# bigger than this in software first; smaller pictures and 1080p video pass
# through the filter untouched.
MAX_EDGE = 1920
SIZE_CAP_VF = (f"--vf=lavfi=[scale=w=min(iw\\,{MAX_EDGE}):h=min(ih\\,{MAX_EDGE})"
               ":force_original_aspect_ratio=decrease]")

# mpv output profiles, tried in order until one starts successfully.
PROFILES = [
    ("gpu+hwdec", ["--vo=gpu", "--gpu-context=drm", "--hwdec=v4l2m2m-copy"]),
    ("gpu", ["--vo=gpu", "--gpu-context=drm", "--hwdec=no"]),
    ("drm", ["--vo=drm", "--hwdec=no"]),
]


def base_mpv_args(cfg: Config, drm_mode: str) -> list[str]:
    args = [
        "mpv",
        "--no-config",
        "--fullscreen",
        "--no-terminal",
        "--msg-level=all=warn",
        "--no-input-default-bindings",
        "--input-terminal=no",
        "--no-osc",
        "--osd-level=0",
        "--cursor-autohide=always",
        f"--drm-mode={drm_mode}",
        f"--video-rotate={ORIENTATIONS[cfg['orientation']]}",
        f"--background-color={cfg['background_color']}",
        SIZE_CAP_VF,
    ]
    if cfg["fit"] == "cover":
        args.append("--panscan=1.0")
    elif cfg["fit"] == "stretch":
        args.append("--keepaspect=no")
    if cfg["audio"]:
        args += ["--ao=alsa", f"--volume={cfg['volume']}"]
    else:
        args.append("--no-audio")
    return args


def playback_args(cfg: Config, playlist: Playlist, playlist_file: Path, drm_mode: str, profile: int) -> list[str]:
    args = base_mpv_args(cfg, drm_mode)
    args += PROFILES[profile][1]
    if not cfg["hardware_decoding"]:
        args = [a for a in args if not a.startswith("--hwdec=")] + ["--hwdec=no"]
    if playlist.single:
        args += ["--image-display-duration=inf", "--loop-file=inf"]
    else:
        args += [f"--image-display-duration={cfg['slideshow_interval_seconds']}", "--loop-playlist=inf"]
        if cfg["shuffle"]:
            args.append("--shuffle")
    args += cfg["extra_mpv_options"]
    args.append(f"--playlist={playlist_file}")
    return args


def status_args(cfg: Config, message: str, image: Path, drm_mode: str, profile: int, seconds: float | None) -> list[str]:
    args = base_mpv_args(cfg, drm_mode) + PROFILES[profile][1]
    args = [a for a in args if not a.startswith(("--video-rotate", "--osd-level", "--panscan", "--keepaspect"))]
    args += [
        "--no-audio",
        "--keepaspect=no",
        "--osd-level=1",
        "--osd-font-size=36",
        "--osd-align-x=center",
        "--osd-align-y=center",
        "--osd-border-size=0",
        f"--osd-msg1={message}",
        f"--image-display-duration={'inf' if seconds is None else seconds}",
        str(image),
    ]
    return args


def solid_png(rgb: tuple[int, int, int], size: int = 16) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    row = b"\x00" + bytes(rgb) * size
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(row * size))
            + chunk(b"IEND", b""))


def ip_addresses() -> list[str]:
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr", "show", "scope", "global"],
                             capture_output=True, text=True, timeout=2).stdout
        return [line.split()[3].split("/")[0] for line in out.splitlines() if len(line.split()) > 3]
    except Exception:
        return []


def status_message(headline: str, details: list[str]) -> str:
    lines = [headline, ""] + details
    ips = ip_addresses()
    lines += ["", f"{socket.gethostname()}.local" + (f"  ({', '.join(ips)})" if ips else "")]
    # mpv's OSD treats "\n" in the option value literally; it wants real newlines.
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Drive handling
# --------------------------------------------------------------------------

def run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def block_name(dev: Path) -> str:
    return dev.resolve().name


def sectors_written(dev: Path) -> int:
    """Sectors written to the partition so far (field 7 of the block stat file).
    The PC's writes through the USB gadget land here once flushed."""
    try:
        fields = (Path("/sys/class/block") / block_name(dev) / "stat").read_text().split()
        return int(fields[6])
    except (OSError, IndexError, ValueError):
        return -1


def lun_attached() -> bool | None:
    try:
        return LUN_FILE.read_text().strip() != ""
    except OSError:
        return None  # gadget not configured


def reattach_lun(dev: Path) -> None:
    try:
        LUN_FILE.write_text(str(dev.resolve()))
        log("drive re-presented to the PC after eject")
    except OSError as e:
        log(f"could not re-attach drive: {e}")


def unmount() -> None:
    if os.path.ismount(MOUNT_DIR):
        if run(["umount", str(MOUNT_DIR)], check=False).returncode != 0:
            run(["umount", "-l", str(MOUNT_DIR)], check=False)


def mount_ro(dev: Path) -> str | None:
    """(Re)mount the media partition read-only. Returns an error string or None."""
    unmount()
    os.sync()
    run(["blockdev", "--flushbufs", str(dev.resolve())], check=False)
    MOUNT_DIR.mkdir(parents=True, exist_ok=True)
    r = run(["mount", "-o", "ro,noatime", str(dev.resolve()), str(MOUNT_DIR)], check=False)
    if r.returncode != 0:
        return (r.stderr or r.stdout).strip() or "mount failed"
    return None


def read_config_text(root: Path) -> str | None:
    p = root / CONFIG_NAME
    try:
        return p.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        return f"<<unreadable: {e}>>"


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------

def content_fingerprint(root: Path) -> str:
    """Hash of what affects playback: config.json and the name, size and
    modification time of every playable file. Housekeeping files the PC writes
    (Spotlight, .fseventsd, .DS_Store, ._*) are not included."""
    h = hashlib.sha1()
    try:
        h.update((root / CONFIG_NAME).read_bytes())
    except OSError:
        h.update(b"<no config>")
    for path, _kind in scan_media(root / MEDIA_DIR_NAME):
        try:
            st = path.stat()
        except OSError:
            continue
        h.update(f"{path.relative_to(root)}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def probe_fingerprint(dev: Path) -> str | None:
    """Fingerprint the drive as it is now, without disturbing playback.

    The playback mount caches directory contents, so it can't see the PC's
    changes. A read-only loop device over the same partition is a separate
    filesystem instance with its own fresh caches; it is mounted briefly at
    PROBE_DIR, fingerprinted and released. Returns None if that fails."""
    os.sync()
    run(["blockdev", "--flushbufs", str(dev.resolve())], check=False)
    r = run(["losetup", "-r", "-f", "--show", str(dev.resolve())], check=False)
    loop = r.stdout.strip()
    if r.returncode != 0 or not loop:
        return None
    try:
        PROBE_DIR.mkdir(parents=True, exist_ok=True)
        if run(["mount", "-o", "ro,noatime", loop, str(PROBE_DIR)], check=False).returncode != 0:
            return None
        try:
            return content_fingerprint(PROBE_DIR)
        finally:
            run(["umount", str(PROBE_DIR)], check=False)
    finally:
        run(["losetup", "-d", loop], check=False)


class Player:
    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.started_at = 0.0
        self.profile = 0
        self.args: list[str] = []
        self.kind = ""              # "playback" or "status"
        self.cfg = parse_config("{}")
        self.retry_at = 0.0
        self.drm_mode = "preferred"
        self.playlist: Playlist | None = None
        self.fingerprint: str | None = None   # drive content when last loaded
        self.pending_playback = False   # play after the current status screen
        self.status: tuple[str, list[str], float | None] | None = None
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        self.black_png = RUN_DIR / "black.png"
        self.black_png.write_bytes(solid_png((0, 0, 0)))
        self.playlist_file = RUN_DIR / "playlist.m3u"

    # -- process control -------------------------------------------------
    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.proc = None

    def spawn(self, args: list[str], kind: str) -> None:
        self.stop()
        self.args, self.kind = args, kind
        log(f"starting mpv ({kind}, profile {PROFILES[self.profile][0]})")
        self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL)
        self.started_at = time.monotonic()

    # -- what to show ----------------------------------------------------
    def load(self, dev: Path) -> None:
        """Remount the drive, re-read config + media and start playing."""
        self.stop()
        self.profile = 0
        self.retry_at = 0.0
        self.pending_playback = False

        if not dev.exists():
            self.cfg = parse_config("{}")
            self.show_status("USB Storage Screen: media partition missing",
                             ["The first-boot setup did not complete.", "Re-flash the SD card image."])
            return

        self.fingerprint = None
        err = mount_ro(dev)
        if not err:
            self.fingerprint = content_fingerprint(MOUNT_DIR)
        if err:
            self.cfg = parse_config("{}")
            log(f"mount failed: {err}")
            self.show_status("USB Storage Screen: cannot read the USBSTORSCRN drive",
                             ["Format it as exFAT or FAT32 on your PC,", "then copy your media into a folder named 'media'."])
            return

        text = read_config_text(MOUNT_DIR)
        if text is not None and text.startswith("<<unreadable"):
            self.cfg = parse_config("{}")
            self.cfg.warnings.append("config.json " + text.strip("<>"))
        else:
            self.cfg = parse_config(text)

        connector = connected_hdmi()
        self.drm_mode = resolve_drm_mode(self.cfg["resolution"], supported_modes(connector), self.cfg.warnings)
        for w in self.cfg.warnings:
            log(f"config: {w}")

        playlist = build_playlist(self.cfg, MOUNT_DIR / MEDIA_DIR_NAME)
        if not playlist.items:
            self.show_status("USB Storage Screen is ready",
                             [f"Nothing to show: {playlist.note}.",
                              "Copy images or videos into the 'media' folder",
                              "on the USBSTORSCRN drive, then eject it.",
                              *[f"Note: {w}" for w in self.cfg.warnings]])
            return

        log(f"playlist: {len(playlist.items)} item(s), single={playlist.single}")
        n_images = sum(1 for p in playlist.items if media_kind(p.name) == "image")
        if n_images > 3:
            self.show_status("USB Storage Screen: preparing pictures", [f"{n_images} pictures - this can take a little while."])
        started = time.monotonic()
        playlist.items = prepare_playlist(playlist.items, IMAGE_CACHE, MAX_EDGE)
        if n_images:
            log(f"prepared {n_images} picture(s) in {time.monotonic() - started:.1f}s")
        self.playlist_file.write_text("#EXTM3U\n" + "".join(f"{p}\n" for p in playlist.items))
        self.playlist = playlist
        if self.cfg.warnings:
            # Show problems for a few seconds, then play anyway.
            self.pending_playback = True
            self.show_status("USB Storage Screen: check config.json", self.cfg.warnings, seconds=8)
        else:
            self.start_playback()

    def start_playback(self) -> None:
        self.pending_playback = False
        self.spawn(playback_args(self.cfg, self.playlist, self.playlist_file, self.drm_mode, self.profile), "playback")

    def show_status(self, headline: str, details: list[str], seconds: float | None = None) -> None:
        msg = status_message(headline, details)
        log(msg.replace("\n", " | "))
        self.status = (headline, details, seconds)
        self.spawn(status_args(self.cfg, msg, self.black_png, self.drm_mode, self.profile, seconds), "status")

    # -- supervision -----------------------------------------------------
    def check(self) -> None:
        if self.proc is None:
            if self.retry_at and time.monotonic() >= self.retry_at:
                self.retry_at = 0.0
                self.respawn()
            return
        code = self.proc.poll()
        if code is None:
            return
        ran_for = time.monotonic() - self.started_at
        self.proc = None

        if self.kind == "status" and code == 0 and self.pending_playback:
            self.start_playback()
            return
        if connected_hdmi() is None:
            log("mpv exited and no HDMI display is connected; waiting for one")
            self.retry_at = time.monotonic() + 3
            return
        if code != 0 and ran_for < FAST_FAIL_SECONDS and self.profile + 1 < len(PROFILES):
            self.profile += 1
            log(f"mpv failed quickly (exit {code}); falling back to profile {PROFILES[self.profile][0]}")
            self.respawn()
            return
        log(f"mpv exited (code {code}) after {ran_for:.0f}s; restarting shortly")
        self.retry_at = time.monotonic() + 5

    def respawn(self) -> None:
        if self.kind == "playback" or self.pending_playback:
            self.start_playback()
        elif self.status:
            h, d, s = self.status
            self.show_status(h, d, s)


def main() -> int:
    if os.geteuid() != 0:
        print("usbstoragescreen.py must run as root (it mounts the media partition)", file=sys.stderr)
        return 1

    player = Player()
    running = True

    def on_signal(signum, _frame):
        nonlocal running
        running = False
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    dev = MEDIA_DEV
    # Wait for an HDMI display before the first start; mpv can't open DRM without one.
    for _ in range(20):
        if connected_hdmi():
            break
        time.sleep(0.5)

    player.load(dev)
    last_written = sectors_written(dev)
    last_change = 0.0
    dirty = False
    was_attached = lun_attached()
    hdmi_was = connected_hdmi() is not None

    while running:
        time.sleep(POLL_SECONDS)
        now = time.monotonic()

        written = sectors_written(dev)
        if written != last_written:
            last_written, last_change, dirty = written, now, True

        attached = lun_attached()
        ejected = was_attached is True and attached is False
        was_attached = attached

        hdmi_now = connected_hdmi() is not None
        hotplugged = hdmi_now and not hdmi_was
        hdmi_was = hdmi_now

        if ejected:
            log("PC ejected the drive; reloading now")
            player.load(dev)
            dirty = False
            reattach_lun(dev)
            was_attached = lun_attached()
            last_written = sectors_written(dev)
        elif dirty and now - last_change >= QUIET_SECONDS:
            dirty = False
            fp = probe_fingerprint(dev)
            if fp is not None and fp == player.fingerprint:
                log("PC wrote to the drive but config.json and media are unchanged; still playing")
            else:
                log("PC changed the drive; reloading")
                player.load(dev)
            last_written = sectors_written(dev)
        elif hotplugged:
            log("HDMI display connected; reloading")
            player.load(dev)
        else:
            player.check()

    player.stop()
    unmount()
    return 0


if __name__ == "__main__":
    sys.exit(main())
