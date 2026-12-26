"""Read a small video in every direction and count the seeks."""
from pathlib import Path
import random
import sys
import time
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

    def show(self, frame, step=0):
        '''What SEBASTES does at a change of frame, when the next ones will probably be `step` frames apart.'''
        self.video.request(frame, [frame + step * k for k in range(1, 17)] if step else ())
        return self.frameShown(frame)

    def readerDone(self):
        '''The frames there are once the reader has nothing left to read.'''
        with self.video.changed:
            self.assertTrue(self.video.changed.wait_for(lambda: not self.video.plan and self.video.reading is None, 20))
            return set(self.video.cache)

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

    def test_the_next_steps_are_read_while_the_user_looks_at_a_frame(self):
        for step in (1, 2, 7, 10, -1, -2, -7, -10, -30):
            with self.subTest(step=step):
                start = 5 if step > 0 else 85
                self.assertEqual(self.show(start, step), start)
                for frame in (start + step, start + 2 * step):
                    self.assertIn(frame, self.readerDone())
                    reads = self.video.cap.read.call_count
                    self.assertEqual(self.frameShown(frame), frame)
                    self.assertEqual(self.video.cap.read.call_count, reads)
                    self.show(frame, step)

    def test_sample_steps_back_need_a_seek_for_a_group_of_frames(self):
        self.show(89, -5)
        self.readerDone()
        before = self.seeks()
        for frame in range(84, 3, -5):
            self.assertEqual(self.show(frame, -5), frame)
            self.readerDone()
        self.assertLessEqual(self.seeks() - before, 5)

    def test_playback_goes_on_without_seeks_also_when_it_skips_frames(self):
        self.show(0, 1)
        before = self.seeks()
        for frame in (1, 2, 4, 5, 7, 8, 9, 20, 21, 22, 24, 25, 60, 61):
            self.assertEqual(self.show(frame, 1), frame)
        self.assertEqual(self.seeks(), before)

    def test_any_moves_give_the_right_frames(self):
        for seed in range(4):
            choice = random.Random(seed)
            frame, step = 45, 1
            for move in range(60):
                if choice.random() < 0.3:
                    step = choice.choice((1, -1, 3, -3, 10, -10, 25, -25))
                frame = choice.randrange(FRAMES) if choice.random() < 0.1 else min(FRAMES - 1, max(0, frame + step))
                self.assertEqual(self.show(frame, choice.choice((step, step, 0))), frame, (seed, move))
                self.assertLessEqual(len(self.video.cache), 10)
                time.sleep(choice.choice((0, 0, 0.002)))

    def test_little_room_is_enough_for_the_frame_to_show(self):
        for room in (1, 2, 3, 4):
            with self.subTest(room=room), patch.object(videoSource, 'CACHE_BYTES', room * 160 * 80 * 3):
                for step in (1, 10, -1, -10):
                    for frame in range(45, 45 + 4 * step, step):
                        self.assertEqual(self.show(frame, step), frame)
                        self.assertLessEqual(len(self.readerDone()), room)
                        self.assertIn(frame, self.video.cache)

    def test_an_error_of_the_reader_loses_only_its_frame(self):
        self.video.cap.read.side_effect = cv2.error('damaged')
        self.assertIsNone(self.video.getFrame(5))
        self.video.cap.read.side_effect = None
        self.assertEqual([self.show(6), self.show(5)], [6, 5])

    def test_frames_that_cant_be_read_in_advance_dont_stop_the_others(self):
        # some files have fewer frames than they say
        self.video.frameCount = FRAMES + 3
        self.assertEqual(self.show(FRAMES - 2, 1), FRAMES - 2)
        self.assertIn(FRAMES - 1, self.readerDone())
        self.assertEqual(self.video.failed, {FRAMES, FRAMES + 1, FRAMES + 2})
        self.assertIsNone(self.video.getFrame(FRAMES))
        self.assertEqual(self.show(FRAMES - 1, 1), FRAMES - 1)

    def test_a_frame_on_the_way_is_left_when_the_user_goes_elsewhere(self):
        self.show(10)
        grab = self.video.cap.grab
        before = grab.call_count
        grab.side_effect = lambda: (self.video.request(5), setattr(grab, 'side_effect', None))[0] or True
        self.video.request(40)
        self.assertEqual(self.readerDone(), {5, 10})
        self.assertEqual(grab.call_count - before, 1)
        self.assertEqual([self.frameShown(frame) for frame in (5, 40)], [5, 40])

    def test_a_frame_asked_again_while_it_was_being_left_is_read(self):
        image = self.video.getFrame(40)
        self.video.cache.clear()
        with patch.object(self.video, 'decode', side_effect=[videoSource.GIVEN_UP, image]):
            self.assertEqual(self.frameShown(40), 40)

    def test_release_stops_the_reader_at_once(self):
        for asked in (False, True):
            video = videoSource.videoSource(str(self.file))
            if asked:
                video.request(80, range(79, -1, -1))
            video.release()
            self.assertFalse(video.reader.is_alive())
            self.assertIsNone(video.getFrame(3))
            video.release()


if __name__ == '__main__':
    unittest.main()
