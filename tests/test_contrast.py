"""The texts drawn in colour reach the WCAG AA contrast in both themes."""
import unittest

import test_project_setup  # noqa: F401  puts application/ on the path
import theme


class ContrastTests(unittest.TestCase):
    def test_text_on_a_species_colour_is_the_more_readable_one(self):
        self.assertEqual(theme.contrast('black', 'white'), 21)
        self.assertEqual([theme.textOn(color) for color in ('#ff0000', '#00ff00', '#0000ff', '#ffff00', '#800000')],
                         ['black', 'black', 'white', 'black', 'white'])

    def test_chip_record_and_timeline_colours(self):
        for dark in (False, True):
            c = theme.tokens(dark)
            texts = [(c[level], c[level + 'Bg']) for level in ('success', 'warning', 'error')]
            texts += [(c['recordSoft'], c['window']), (c['recordSoft'], c['recordTint']),
                      ('white', c['record']), ('white', c['recordHover'])]
            for text, background in texts:
                self.assertGreaterEqual(theme.contrast(text, background), 4.5, (dark, text, background))
            for mark in (c['warning'], c['text']):
                for background in (c['surface'], c['border']):
                    self.assertGreaterEqual(theme.contrast(mark, background), 3, (dark, mark, background))


if __name__ == '__main__':
    unittest.main()
