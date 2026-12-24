"""The Fish tracks panel: boxes on the left image, the list of the fish and the Draw mode."""
from types import SimpleNamespace
import unittest

import test_project_setup as setup
import numpy as np
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QCheckBox, QDockWidget
from QImageViewer.QImageViewer import QImageViewer
from trackoverlay import TrackOverlay


class OverlayPaintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        setup.ProjectSetupTests.setUpClass()

    def test_boxes_are_painted_over_the_image(self):
        view = QImageViewer()
        view.resize(400, 300)
        view.setImageFromCvImage(np.zeros((200, 300, 3), dtype=np.uint8))
        track = SimpleNamespace(id=1, name='Fish 1', species='', uncertain=False)
        dock = QDockWidget()
        dock.show()
        dock.drawing, dock.selected = False, None
        dock.store = SimpleNamespace(visible=lambda frame: [(track, (60, 60, 200, 150), 'key')])
        dock.frame = lambda: 0
        dock.color = lambda species: QColor(255, 0, 0)
        dock.window = SimpleNamespace(labelCheck=QCheckBox())
        TrackOverlay(dock, view)

        def redPixels():
            image = view.grab().toImage()
            return sum(1 for x in range(image.width()) for y in range(0, image.height(), 3)
                       if image.pixelColor(x, y).red() > 90 and image.pixelColor(x, y).green() < 60)

        self.assertGreater(redPixels(), 50)
        dock.hide()
        self.assertEqual(redPixels(), 0)
        view.deleteLater()
        dock.deleteLater()


if __name__ == '__main__':
    unittest.main()
