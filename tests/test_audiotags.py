"""Round-trip tests for the tag reader/writer, against real bytes from ffmpeg."""
import os
import shutil
import subprocess
import struct
import tempfile
import unittest

from rommarcade import audiotags


def ffmpeg() -> str:
    return shutil.which("ffmpeg") or ""


def make(kind: str, path: str, tags: dict[str, str]) -> bool:
    """A short tone in the requested format, tagged as asked (needs ffmpeg)."""
    binary = ffmpeg()
    if not binary:
        return False
    args = [binary, "-y", "-loglevel", "error", "-f", "lavfi",
            "-i", "sine=frequency=440:duration=0.6"]
    for key, value in tags.items():
        args += ["-metadata", f"{key}={value}"]
    if kind == "mp3":
        args += ["-c:a", "libmp3lame", "-b:a", "64k"]
    else:
        args += ["-c:a", "flac"]
    args.append(path)
    try:
        subprocess.run(args, check=True, capture_output=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


class TagTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rommarcade-tags-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _file(self, kind: str, tags: dict[str, str]) -> bytes:
        name = os.path.join(self.tmp, f"sample.{kind}")
        if not make(kind, name, tags):
            self.skipTest("ffmpeg with libmp3lame/flac is not available")
        with open(name, "rb") as handle:
            return handle.read()

    def test_mp3_tags_are_read(self):
        data = self._file("mp3", {"title": "Green Hill", "artist": "Sega",
                                  "album": "Sonic OST", "date": "1991", "track": "3/12"})
        tags = audiotags.read_tags("sample.mp3", data)
        self.assertEqual(tags["title"], "Green Hill")
        self.assertEqual(tags["artist"], "Sega")
        self.assertEqual(tags["album"], "Sonic OST")
        self.assertEqual(tags["year"], "1991")
        self.assertEqual(tags["track"], "3/12")

    def test_mp3_tags_are_rewritten_and_the_audio_survives(self):
        data = self._file("mp3", {"title": "Wrong", "artist": "Someone", "album": "Nope"})
        fixed = audiotags.write_tags("sample.mp3", data, {
            "title": "Hyrule Field", "artist": "RomMArcade Test Tones",
            "album": "The Legend of Zelda: A Link to the Past", "year": "1991", "track": "1",
        })
        tags = audiotags.read_tags("sample.mp3", fixed)
        self.assertEqual(tags["title"], "Hyrule Field")
        self.assertEqual(tags["album"], "The Legend of Zelda: A Link to the Past")
        self.assertEqual(tags["track"], "1")
        self.assertEqual(tags["artist"], "RomMArcade Test Tones")
        # The audio after the tag is untouched: same length, same first bytes.
        self.assertGreater(len(fixed), 1000)
        self.assertEqual(fixed[-4096:], data[-4096:])

    def test_an_mp3_without_a_tag_gains_one(self):
        # A bare MPEG frame followed by audio: no ID3 tag at all, which is what an
        # older rip or a renamed stream looks like.
        bare = b"\xff\xfb\x90\x00" + bytes(range(256)) * 8
        fixed = audiotags.write_tags("sample.mp3", bare, {"title": "New", "track": "2"})
        self.assertTrue(fixed.startswith(b"ID3"))
        self.assertEqual(audiotags.read_tags("sample.mp3", fixed)["title"], "New")
        self.assertTrue(fixed.endswith(bare), "the audio is kept byte for byte")

    def test_flac_tags_are_read_and_rewritten(self):
        data = self._file("flac", {"title": "Temple", "artist": "Koji Kondo",
                                   "album": "Ocarina", "date": "1998", "tracknumber": "4"})
        tags = audiotags.read_tags("sample.flac", data)
        self.assertEqual(tags["title"], "Temple")
        self.assertEqual(tags["track"], "4")
        fixed = audiotags.write_tags("sample.flac", data, {
            "title": "Temple of Time", "album": "The Legend of Zelda: Ocarina of Time",
            "year": "1998", "track": "1", "artist": "RomMArcade Test Tones",
        })
        got = audiotags.read_tags("sample.flac", fixed)
        self.assertEqual(got["title"], "Temple of Time")
        self.assertEqual(got["track"], "1")
        self.assertEqual(got["album"], "The Legend of Zelda: Ocarina of Time")
        self.assertTrue(fixed.startswith(b"fLaC"))
        self.assertEqual(fixed[-4096:], data[-4096:], "the audio frames are untouched")

    def test_a_broken_file_is_left_alone(self):
        self.assertEqual(audiotags.write_tags("x.mp3", b"not audio", {"title": "y"}), b"not audio")
        self.assertEqual(audiotags.read_tags("x.mp3", b"\xff" * 40), {})

    def test_unknown_formats_are_not_rewritten(self):
        data = b"OggS" + b"\x00" * 200
        self.assertEqual(audiotags.write_tags("x.ogg", data, {"title": "y"}), data)
        self.assertEqual(audiotags.read_tags("x.ogg", data), {})

    def test_naming_follows_track_and_title(self):
        self.assertEqual(audiotags.cleaned_name("whatever.mp3", 3, "Ride Out"),
                         "03 - Ride Out.mp3")
        self.assertEqual(audiotags.cleaned_name("a.FLAC", "2/9", "Two: Part One"),
                         "02 - Two- Part One.flac")
        self.assertEqual(audiotags.cleaned_name("a.spc", 0, "  spaced  "), "spaced.spc")
        self.assertEqual(audiotags.cleaned_name("a.mp3", None, ""), "Track.mp3")


if __name__ == "__main__":
    unittest.main()
