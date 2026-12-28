"""The pill's live words go up in the format of the take: VOICE_PASTE_UPLOAD=opus covers both."""
from __future__ import annotations

import os
import shutil
import subprocess
import unittest
from pathlib import Path

from stubs import tmpdir

PILL = Path(__file__).resolve().parent.parent / "bin" / "voice-flow-pill"
SECOND = b"\x10\x00\xf0\xff" * 8000  # 1 s of 16 kHz mono


class PillUpload(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("VOICE_")}
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        (self.tmp / "ormus-voice").mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def audio(self, conf: str = "", **env) -> bytes:
        (self.tmp / "ormus-voice" / "voice-flow.conf").write_text(conf)
        r = subprocess.run([str(PILL), "--encode"], input=SECOND * 6, env={**self.env, **env}, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.sent_as = r.stderr.decode()
        return r.stdout

    def test_wav_is_the_default(self):
        self.assertEqual(self.audio()[:4], b"RIFF")

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_opus_in_the_conf_makes_the_live_words_small(self):
        wav, opus = self.audio(), self.audio("VOICE_PASTE_UPLOAD=opus\n")
        self.assertEqual(opus[:4], b"OggS")
        self.assertEqual(self.sent_as, "p.ogg audio/ogg")
        self.assertLess(len(opus) * 4, len(wav))

    def test_without_ffmpeg_the_wav_goes_up(self):
        python = Path(shutil.which("python3")).resolve()
        only = self.tmp / "bin"
        only.mkdir()
        (only / "python3").symlink_to(python)
        self.assertEqual(self.audio("VOICE_PASTE_UPLOAD=opus\n", PATH=str(only))[:4], b"RIFF")


if __name__ == "__main__":
    unittest.main()
