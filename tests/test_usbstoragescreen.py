"""Unit tests for the player's pure logic. Run with: python3 -m unittest -v"""

import importlib.util
import json
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("usbstoragescreen", ROOT / "overlay/usr/lib/usbstoragescreen/usbstoragescreen.py")
us = importlib.util.module_from_spec(spec)
sys.modules["usbstoragescreen"] = us
spec.loader.exec_module(us)

DEFAULTS_JSON = ROOT / "overlay/usr/share/usbstoragescreen/defaults/config.json"


def touch(root: Path, *names: str) -> None:
    for n in names:
        p = root / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")


class ConfigTests(unittest.TestCase):
    def test_shipped_default_config_is_clean(self):
        cfg = us.parse_config(DEFAULTS_JSON.read_text())
        self.assertEqual(cfg.warnings, [])
        self.assertEqual(cfg.values, us.DEFAULT_CONFIG)

    def test_missing_file_uses_defaults_with_note(self):
        cfg = us.parse_config(None)
        self.assertEqual(cfg.values, us.DEFAULT_CONFIG)
        self.assertEqual(len(cfg.warnings), 1)

    def test_invalid_json_reports_position(self):
        cfg = us.parse_config('{"resolution": "auto",}')
        self.assertIn("line 1", cfg.warnings[0])
        self.assertEqual(cfg.values, us.DEFAULT_CONFIG)

    def test_valid_values_are_normalised(self):
        cfg = us.parse_config(json.dumps({
            "resolution": " 1920x1080@60 ", "orientation": "Portrait", "fit": "COVER",
            "mode": "Slideshow", "slideshow_interval_seconds": 2.5, "shuffle": True,
            "audio": False, "volume": 50, "background_color": "#ffffff",
            "extra_mpv_options": ["--video-zoom=0.1"], "_comment": "ignored",
        }))
        self.assertEqual(cfg.warnings, [])
        self.assertEqual(cfg["resolution"], "1920x1080@60")
        self.assertEqual(cfg["orientation"], "portrait")
        self.assertEqual(cfg["fit"], "cover")
        self.assertEqual(cfg["mode"], "slideshow")

    def test_bad_values_fall_back_individually(self):
        cfg = us.parse_config(json.dumps({
            "resolution": "big", "orientation": "sideways", "slideshow_interval_seconds": 0,
            "volume": True, "shuffle": "yes", "extra_mpv_options": "--foo",
            "background_color": "red", "nonsense": 1, "fit": "cover",
        }))
        for key in ("resolution", "orientation", "slideshow_interval_seconds", "volume",
                    "shuffle", "extra_mpv_options", "background_color"):
            self.assertEqual(cfg[key], us.DEFAULT_CONFIG[key], key)
        self.assertEqual(cfg["fit"], "cover")
        self.assertEqual(len(cfg.warnings), 8)
        self.assertTrue(any("nonsense" in w for w in cfg.warnings))

    def test_non_object_json(self):
        cfg = us.parse_config("[1,2]")
        self.assertEqual(cfg.values, us.DEFAULT_CONFIG)
        self.assertTrue(cfg.warnings)


class PlaylistTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.media = Path(self.tmp.name) / "media"
        self.media.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def names(self, pl):
        return [str(p.relative_to(self.media)) for p in pl.items]

    def test_natural_order_and_junk_skipped(self):
        touch(self.media, "img10.jpg", "img2.JPG", "img1.png", "notes.txt", "._img1.png",
              ".DS_Store", "Thumbs.db", ".Trashes/x.jpg", "System Volume Information/y.jpg",
              "sub/a.mp4")
        pl = us.build_playlist(us.parse_config("{}"), self.media)
        self.assertEqual(self.names(pl), ["img1.png", "img2.JPG", "img10.jpg", "sub/a.mp4"])
        self.assertFalse(pl.single)

    def test_single_image_is_held(self):
        touch(self.media, "only.jpg")
        pl = us.build_playlist(us.parse_config("{}"), self.media)
        self.assertTrue(pl.single)

    def test_modes_filter(self):
        touch(self.media, "a.jpg", "b.png", "c.mp4", "d.mkv")
        get = lambda mode: self.names(us.build_playlist(us.parse_config(json.dumps({"mode": mode})), self.media))
        self.assertEqual(get("slideshow"), ["a.jpg", "b.png"])
        self.assertEqual(get("video"), ["c.mp4", "d.mkv"])
        self.assertEqual(get("image"), ["a.jpg"])
        self.assertEqual(get("auto"), ["a.jpg", "b.png", "c.mp4", "d.mkv"])

    def test_file_setting(self):
        touch(self.media, "a.jpg", "promo/intro.mp4")
        pl = us.build_playlist(us.parse_config('{"file": "promo/intro.mp4"}'), self.media)
        self.assertEqual(self.names(pl), ["promo/intro.mp4"])
        self.assertTrue(pl.single)

    def test_file_setting_errors(self):
        touch(self.media, "a.jpg", "notes.txt")
        for f, frag in (("missing.jpg", "not found"), ("../config.json", "inside"), ("notes.txt", "not a supported")):
            pl = us.build_playlist(us.parse_config(json.dumps({"file": f})), self.media)
            self.assertEqual(pl.items, [])
            self.assertIn(frag, pl.note)

    def test_empty_and_missing_folder(self):
        self.assertIn("no images or videos", us.build_playlist(us.parse_config("{}"), self.media).note)
        self.assertEqual(us.build_playlist(us.parse_config("{}"), self.media / "nope").items, [])


class MpvArgsTests(unittest.TestCase):
    def args(self, cfg_json="{}", single=False, profile=0, drm_mode="preferred"):
        cfg = us.parse_config(cfg_json)
        pl = us.Playlist([Path("/m/a.jpg")], single)
        return us.playback_args(cfg, pl, Path("/run/usbstoragescreen/playlist.m3u"), drm_mode, profile)

    def test_defaults(self):
        a = self.args()
        for expected in ("--drm-mode=preferred", "--video-rotate=0", "--hwdec=v4l2m2m-copy", "--vo=gpu",
                         "--image-display-duration=10", "--loop-playlist=inf", "--ao=alsa", "--volume=100"):
            self.assertIn(expected, a)
        self.assertEqual(a[-1], "--playlist=/run/usbstoragescreen/playlist.m3u")

    def test_portrait_cover_mute_shuffle(self):
        a = self.args('{"orientation": "portrait-flipped", "fit": "cover", "audio": false, "shuffle": true}')
        for expected in ("--video-rotate=270", "--panscan=1.0", "--no-audio", "--shuffle"):
            self.assertIn(expected, a)

    def test_large_pictures_capped_for_pi_gpu(self):
        a = self.args()
        self.assertIn(r"--vf=lavfi=[scale=w=min(iw\,1920):h=min(ih\,1920):force_original_aspect_ratio=decrease]", a)

    def test_single_item_holds_forever(self):
        a = self.args(single=True)
        self.assertIn("--image-display-duration=inf", a)
        self.assertIn("--loop-file=inf", a)
        self.assertNotIn("--loop-playlist=inf", a)

    def test_hardware_decoding_off_and_fallback_profiles(self):
        self.assertIn("--hwdec=no", self.args('{"hardware_decoding": false}'))
        self.assertNotIn("--hwdec=v4l2m2m-copy", self.args('{"hardware_decoding": false}'))
        self.assertIn("--vo=drm", self.args(profile=2))

    def test_extra_options_before_playlist(self):
        a = self.args('{"extra_mpv_options": ["--video-zoom=0.1"]}')
        self.assertEqual(a[-2:], ["--video-zoom=0.1", "--playlist=/run/usbstoragescreen/playlist.m3u"])

    def test_resolution_validation_against_display(self):
        w = []
        self.assertEqual(us.resolve_drm_mode("1920x1080@60", {"1920x1080", "1280x720"}, w), "1920x1080@60")
        self.assertEqual(us.resolve_drm_mode("3840x2160", {"1920x1080"}, w), "preferred")
        self.assertEqual(len(w), 1)
        self.assertEqual(us.resolve_drm_mode("3840x2160", set(), []), "3840x2160")  # unknown: trust user
        self.assertEqual(us.resolve_drm_mode("auto", {"1920x1080"}, []), "preferred")

    def test_status_screen_args(self):
        cfg = us.parse_config('{"orientation": "portrait"}')
        a = us.status_args(cfg, "hello\nworld", Path("/run/black.png"), "preferred", 0, None)
        self.assertIn("--osd-msg1=hello\nworld", a)
        self.assertIn("--image-display-duration=inf", a)
        self.assertNotIn("--video-rotate=90", a)
        self.assertEqual(a[-1], "/run/black.png")


class PngTests(unittest.TestCase):
    def test_solid_png_is_valid(self):
        data = us.solid_png((0, 0, 0), 4)
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        # IDAT decompresses to 4 rows of filter byte + 4 RGB pixels
        idat_len = int.from_bytes(data[33:37], "big")
        raw = zlib.decompress(data[41:41 + idat_len])
        self.assertEqual(len(raw), 4 * (1 + 4 * 3))


if __name__ == "__main__":
    unittest.main()


try:
    from PIL import Image
except ImportError:
    Image = None


@unittest.skipIf(Image is None, "Pillow not installed (it is in the image)")
class PrepareImageTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = Path(tempfile.mkdtemp())
        self.cache = self.tmp / "cache"

    def make(self, name, size, orientation=None, mode="RGB"):
        p = self.tmp / name
        im = Image.new(mode, size, (200, 30, 30) if mode == "RGB" else (200, 30, 30, 128))
        exif = Image.Exif()
        if orientation:
            exif[0x0112] = orientation
        im.save(p, exif=exif.tobytes()) if p.suffix == ".jpg" else im.save(p)
        return p

    def test_small_upright_unchanged(self):
        p = self.make("a.jpg", (800, 600))
        self.assertEqual(us.prepare_image(p, self.cache, 1920), p)

    def test_iphone_sideways_photo_rotated_and_shrunk(self):
        p = self.make("b.jpg", (5712, 4284), orientation=6)
        out = us.prepare_image(p, self.cache, 1920)
        self.assertNotEqual(out, p)
        with Image.open(out) as im:
            self.assertEqual(im.size, (1440, 1920))
            self.assertIn(im.getexif().get(0x0112, 1), (0, 1))
        self.assertEqual(us.prepare_image(p, self.cache, 1920), out)  # cached

    def test_large_png_with_alpha_stays_png(self):
        p = self.make("c.png", (4000, 1000), mode="RGBA")
        out = us.prepare_image(p, self.cache, 1920)
        self.assertEqual(out.suffix, ".png")
        with Image.open(out) as im:
            self.assertEqual(im.size, (1920, 480))

    def test_playlist_prunes_unused_cache(self):
        big = self.make("d.jpg", (3000, 3000))
        self.cache.mkdir()
        (self.cache / "stale.jpg").write_bytes(b"x")
        video = self.tmp / "v.mp4"
        out = us.prepare_playlist([big, video], self.cache, 1920)
        self.assertEqual(out[1], video)
        self.assertEqual(sorted(self.cache.iterdir()), [out[0]])

    def test_unreadable_file_passed_through(self):
        p = self.tmp / "bad.jpg"
        p.write_bytes(b"not a jpeg")
        self.assertEqual(us.prepare_image(p, self.cache, 1920), p)


class FingerprintTests(unittest.TestCase):
    def test_ignores_pc_housekeeping_but_sees_real_changes(self):
        root = Path(tempfile.mkdtemp())
        (root / "media").mkdir()
        (root / "config.json").write_text("{}")
        (root / "media" / "a.mp4").write_bytes(b"x" * 10)
        base = us.content_fingerprint(root)
        for junk in (".fseventsd/0001", ".Spotlight-V100/store", "media/.DS_Store", "media/._a.mp4", "notes.txt"):
            (root / junk).parent.mkdir(parents=True, exist_ok=True)
            (root / junk).write_text("junk")
        self.assertEqual(us.content_fingerprint(root), base)
        (root / "media" / "b.jpg").write_bytes(b"y")
        self.assertNotEqual(us.content_fingerprint(root), base)
        (root / "media" / "b.jpg").unlink()
        (root / "config.json").write_text('{"orientation": "portrait"}')
        self.assertNotEqual(us.content_fingerprint(root), base)
