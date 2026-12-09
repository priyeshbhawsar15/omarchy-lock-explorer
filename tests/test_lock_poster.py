"""lock-poster.sh: one cached still of a video background for the lock."""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "lock-poster.sh"


class LockPoster(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.video = self.root / "clip.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=320x180:r=30:d=2",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(self.video)], check=True)
        self.env = dict(os.environ, XDG_CACHE_HOME=str(self.root / "cache"))

    def poster(self):
        result = subprocess.run(["bash", str(SCRIPT), str(self.video)], env=self.env,
                                capture_output=True, text=True, check=True)
        return Path(result.stdout.strip())

    def test_poster_created(self):
        poster = self.poster()
        self.assertTrue(poster.is_file())
        self.assertEqual(poster.read_bytes()[:3], b"\xff\xd8\xff", "a JPEG")
        self.assertEqual(poster.parent, self.root / "cache/lock-explorer/poster")

    def test_poster_cached(self):
        first = self.poster()
        made = first.stat().st_mtime_ns
        time.sleep(0.05)
        second = self.poster()
        self.assertEqual(first, second)
        self.assertEqual(second.stat().st_mtime_ns, made, "not made again")

    def test_poster_replaced(self):
        first = self.poster()
        time.sleep(1.1)
        os.utime(self.video)
        second = self.poster()
        self.assertNotEqual(first, second)
        self.assertTrue(second.is_file())
        self.assertFalse(first.exists(), "only the newest poster is kept")


if __name__ == "__main__":
    unittest.main()
