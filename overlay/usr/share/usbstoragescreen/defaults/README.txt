USB STORAGE SCREEN
==========

Put pictures and videos in the "media" folder, edit config.json if you want
to change how they are shown, then EJECT the drive. The screen reloads a few
seconds after you eject it (or a few seconds after you stop copying files).
After an eject the drive reappears on your computer by itself.

What gets played
----------------
Everything in the "media" folder (including sub-folders) plays in name order,
looping forever:
  * one picture        -> shown permanently
  * several pictures   -> slideshow
  * a video            -> plays on a loop
  * pictures + videos  -> each picture for the slideshow interval, each video
                          plays to the end
Name files 01-..., 02-... to control the order.

Pictures: jpg, jpeg, png, bmp, gif, webp, tif
Videos:   mp4, m4v, mov, mkv, webm, avi, ts, mpg, wmv
          H.264 (.mp4) plays in hardware, up to 1080p. Other formats
          (H.265/HEVC, VP9, AV1) play in software and may stutter.

config.json settings
--------------------
"resolution"        "auto" (what the screen prefers), or e.g. "1920x1080",
                    "1280x720", "3840x2160@30". If the screen does not
                    support it, "auto" is used and a note is shown.
"orientation"       "landscape", "portrait", "landscape-flipped" or
                    "portrait-flipped". Use portrait when the screen is
                    mounted on its side; try portrait-flipped if upside down.
"fit"               "contain" - whole picture visible, bars if needed
                    "cover"   - fill the screen, crop the edges
                    "stretch" - fill the screen, distort if needed
"mode"              "auto"      - play everything (see above)
                    "image"     - show only the first picture
                    "slideshow" - pictures only
                    "video"     - videos only
"file"              Name of one file in the media folder to show on its own,
                    e.g. "welcome.png" or "promo/intro.mp4". "" = off.
"slideshow_interval_seconds"
                    How long each picture is shown (0.5 - 86400).
"shuffle"           true = random order.
"audio"             false = mute.
"volume"            0 - 130.
"background_color"  Colour around pictures that do not fill the screen,
                    e.g. "#000000" (black) or "#FFFFFF" (white).
"hardware_decoding" Leave true. Set false only if videos show glitches.
"extra_mpv_options" For experts: extra mpv player options, e.g.
                    ["--video-zoom=0.1"].

If config.json has a mistake, the screen shows what is wrong for a few
seconds and then plays using the default for that setting. If you break the
file completely, delete it: defaults are used when it is missing.

Keep the drive formatted as exFAT (or FAT32). Do not reformat it as NTFS or
APFS - the screen cannot read those.
