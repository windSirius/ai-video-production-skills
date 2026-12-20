import unittest
from overlay_geometry import check_connector, face_crop, focus_at, map_quote


class TestGeometry(unittest.TestCase):
    def test_crop_zoom_letterbox(self):
        crop, view = (100, 100, 300, 200), (500, 0, 900, 400)
        self.assertEqual(map_quote((120, 110, 250, 140), crop, view, 3), (537, 117, 803, 183))
        with self.assertRaises(ValueError):
            map_quote((99, 110, 250, 140), crop, view)
        with self.assertRaises(ValueError):
            map_quote(crop, crop, view, 3)

    def test_face_center_and_edge(self):
        view = (0, 0, 200, 200)
        self.assertEqual(face_crop((640, 480), (200, 120, 300, 220), view, .5), (150, 70, 350, 270))
        with self.assertRaises(ValueError):
            face_crop((640, 480), (0, 120, 100, 220), view, .5)

    def test_follow_speaking_and_hide(self):
        windows = [(3, 6, 'first'), (6, 8, 'second'), (12, 13, 'third')]
        self.assertEqual([focus_at(i, windows) for i in (2, 4, 5, 6, 8, 12, 13)],
                         [None, ('first', .5), ('first', 1), ('second', 0), None, ('third', 1), None])
        with self.assertRaises(ValueError):
            focus_at(3, windows + [(12, 14, 'overlap')])

    def test_line_alignment(self):
        anchors = [(0, 0), (20, 20)]
        check_connector([(0, 0), (5, 9), (20, 19)], anchors)
        with self.assertRaises(ValueError):
            check_connector([(0, 0), (20, 18)], anchors)

    def test_declared_fallback_only(self):
        from overlay_geometry import font_runs
        coverage = {"main": set(map(ord, "原文")), "second": set(map(ord, "Я"))}
        self.assertEqual(font_runs("原文Я原", coverage),
                         [(0, 2, "main"), (2, 3, "second"), (3, 4, "main")])
        with self.assertRaisesRegex(ValueError, "U\\+0414"):
            font_runs("原文Д", coverage)
