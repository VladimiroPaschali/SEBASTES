"""Read a small video in every direction and count the seeks."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'application'))

import cv2
import numpy as np
import videoSource

FRAMES = 90
BARS = 8


class VideoSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = ROOT / '.venv/tmp'
        folder.mkdir(parents=True, exist_ok=True)
        cls.file = folder / ('test-' + uuid4().hex + '.avi')
        writer = cv2.VideoWriter(str(cls.file), cv2.VideoWriter_fourcc(*'mp4v'), 30, (160, 80))
        for frame in range(FRAMES):
            # the frame number in binary, a white or black bar for each digit
            bars = [255 * (frame >> bit & 1) for bit in range(BARS)]
            writer.write(np.repeat(np.repeat(np.array(bars, np.uint8), 20)[None, :, None], 80, 0).repeat(3, 2))
        writer.release()

    @classmethod
    def tearDownClass(cls):
        cls.file.unlink()

    def setUp(self):
        # room for ten frames
        patcher = patch.object(videoSource, 'CACHE_BYTES', 10 * 160 * 80 * 3)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.video = videoSource.videoSource(str(self.file))
        self.addCleanup(self.video.release)
        self.video.cap = Mock(wraps=self.video.cap)

    def frameShown(self, frame):
        image = self.video.getFrame(frame)
        return sum((image[40, 20 * bit + 10].mean() > 127) << bit for bit in range(BARS))

    def seeks(self):
        return self.video.cap.set.call_count

    def test_frames_in_any_order(self):
        order = [0, 1, 2, 30, 31, 29, 28, 20, 45, 44, 43, 89, 0, 88, 87, 60, 61, 59, 5, 80, 79, 81]
        self.assertEqual([self.frameShown(frame) for frame in order], order)
        self.assertLessEqual(len(self.video.cache), 10)

    def test_stepping_back_seeks_once_for_a_group_of_frames(self):
        self.frameShown(60)
        before = self.seeks()
        self.assertEqual([self.frameShown(frame) for frame in range(59, 29, -1)], list(range(59, 29, -1)))
        self.assertLessEqual(self.seeks() - before, 4)

    def test_a_long_step_back_reads_only_its_frame(self):
        self.frameShown(80)
        reads = self.video.cap.read.call_count
        self.assertEqual([self.frameShown(frame) for frame in (60, 40, 30, 25)], [60, 40, 30, 25])
        self.assertEqual(self.video.cap.read.call_count - reads, 4)

    def test_back_and_forth_does_not_read_the_file_again(self):
        for frame in range(40, 50):
            self.frameShown(frame)
        reads = self.video.cap.read.call_count
        for frame in (48, 47, 46, 47, 48, 49):
            self.assertEqual(self.frameShown(frame), frame)
        self.assertEqual(self.video.cap.read.call_count, reads)
        # and the next new frame goes on without a seek
        before = self.seeks()
        self.assertEqual(self.frameShown(50), 50)
        self.assertEqual(self.seeks(), before)

    def test_a_missing_frame_does_not_spoil_the_next_ones(self):
        self.assertIsNone(self.video.getFrame(FRAMES + 5))
        self.assertEqual(self.frameShown(FRAMES - 1), FRAMES - 1)
        self.assertEqual(self.frameShown(FRAMES - 2), FRAMES - 2)

    def test_a_frame_bigger_than_the_cache_can_still_be_read(self):
        with patch.object(videoSource, 'CACHE_BYTES', 1):
            self.assertEqual([self.frameShown(frame) for frame in (10, 9, 8, 9)], [10, 9, 8, 9])
            self.assertEqual(len(self.video.cache), 1)


if __name__ == '__main__':
    unittest.main()
