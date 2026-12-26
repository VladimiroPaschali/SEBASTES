"""The videos are told which frame is about to be shown and which ones the next steps will show."""
import unittest
from unittest.mock import Mock, patch

import test_annotation_undo as annotation_fixture

FRAMES = 1000


class ReadAheadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        annotation_fixture.AnnotationUndoTests.setUpClass()

    tearDown = annotation_fixture.AnnotationUndoTests.tearDown

    def setUp(self):
        annotation_fixture.AnnotationUndoTests.setUp(self)
        window = self.window
        window.recordBtn.setChecked(False)
        window.toggleRecord()
        window.videoMode = True
        window.LPath, window.RPath = 'left/', 'right/'
        window.leftImageFrames = list(range(FRAMES))
        window.leftImageDict = {frame: (None, 'left.mp4') for frame in range(FRAMES)}
        window.rightImageDict = {frame: (None, 'right.mp4') for frame in range(FRAMES - 100)}
        window.videoSources = {path: Mock(fps=30) for path in (window.LPath, window.RPath)}
        window.imageSlider.setMaximum(FRAMES - 1)
        window.sampleRateEdit.setText('10')
        window.rateOffsetEdit.setText('0')
        for target in (patch.object(window, 'readImage', return_value='test-image'), patch.object(window, 'showAnnotations')):
            target.start()
            self.addCleanup(target.stop)
        window.goToIndex(500)

    def asked(self, side='left/'):
        """The last frame asked, with the first three of the following ones."""
        frame, following = self.window.videoSources[side].request.call_args.args
        return frame, list(following)[:3]

    def test_sample_steps_follow_the_grid(self):
        window = self.window
        window.goToIndex(123)
        window.stepFrame(1, False)
        self.assertEqual(self.asked(), (130, [140, 150, 160]))
        self.assertEqual(self.asked('right/'), (130, [140, 150, 160]))
        window.goToIndex(123)
        window.stepFrame(-1, False)
        self.assertEqual(self.asked(), (120, [110, 100, 90]))
        window.rateOffsetEdit.setText('4')
        window.stepFrame(1, False)
        self.assertEqual(self.asked(), (124, [134, 144, 154]))

    def test_a_step_that_is_not_a_whole_number_of_frames_never_stops(self):
        window = self.window
        window.sampleRateEdit.setText('29.97')
        for start, direction, last in ((0, 1, FRAMES - 1), (FRAMES - 1, -1, 0)):
            window.goToIndex(start)
            shown, foreseen = [start], []
            while window.imageSlider.value() != last and len(shown) < 40:
                window.stepFrame(direction, False)
                shown.append(window.imageSlider.value())
                foreseen.append(self.asked()[1][:1])
            self.assertEqual((shown[-1], len(shown)), (last, 35))
            # one second each, 30 frames or 29 once in a while: only the first and the last can be shorter
            self.assertEqual({abs(b - a) for a, b in zip(shown[1:-2], shown[2:-1])}, {29, 30})
            # the frames foreseen are those of the steps (the last one is cut at the end of the slider)
            self.assertEqual([frame for frame, in foreseen[:-2]], shown[2:-1])

    def test_single_steps_and_the_ends_of_the_video(self):
        window = self.window
        window.stepFrame(-1, True)
        self.assertEqual(self.asked(), (499, [498, 497, 496]))
        window.goToIndex(FRAMES - 3)
        window.stepFrame(1, True)
        self.assertEqual(self.asked(), (FRAMES - 2, [FRAMES - 1]))
        window.goToIndex(1)
        window.stepFrame(-1, True)
        self.assertEqual(self.asked(), (0, []))

    def test_after_a_jump_only_the_next_frame_is_foreseen(self):
        self.window.goToIndex(700)
        self.assertEqual(self.asked(), (700, [701]))

    def test_playback_foresees_the_next_frames_until_it_has_to_skip(self):
        window = self.window
        window.playBtn.setChecked(True)
        window.goToIndex(501)
        self.assertEqual(self.asked(), (501, [502, 503, 504]))
        window.goToIndex(503)
        self.assertEqual(self.asked(), (503, [504, 505, 506]))
        window.goToIndex(510)
        self.assertEqual(self.asked(), (510, []))
        window.playBtn.setChecked(False)

    def test_drawing_the_same_frame_again_leaves_the_plan_of_the_reader(self):
        window = self.window
        window.stepFrame(-1, False)
        calls = window.videoSources['left/'].request.call_count
        window._SEBASTES__changeImage()
        self.assertEqual(window.videoSources['left/'].request.call_count, calls)

    def test_a_shorter_video_is_not_asked_for_frames_it_does_not_have(self):
        window = self.window
        calls = window.videoSources['right/'].request.call_count
        window.goToIndex(FRAMES - 50)
        self.assertEqual(self.asked()[0], FRAMES - 50)
        self.assertEqual(window.videoSources['right/'].request.call_count, calls)

    def test_the_videos_are_released_with_the_window_and_the_deployment(self):
        videos = list(self.window.videoSources.values())
        self.window.releaseVideos()
        for video in videos:
            video.release.assert_called_once_with()
        self.assertEqual((self.window.videoSources, self.window.requestedIndex), ({}, None))


if __name__ == '__main__':
    unittest.main()
