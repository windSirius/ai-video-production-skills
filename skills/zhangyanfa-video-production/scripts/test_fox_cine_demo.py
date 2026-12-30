import os
import unittest
from unittest.mock import Mock, patch

try:
    import numpy as np
    from fox_cine_demo import tower_moves, state, minimum, _context, HanoiStage
    from fox_cine_photo import reveal_light, PhotoCamera
except ModuleNotFoundError as e:
    if e.name not in ("cv2", "numpy"):
        raise
    np = None


@unittest.skipIf(np is None, "requires video environment")
class TestDemo(unittest.TestCase):
    @patch("fox_cine_demo.sys.platform", "linux")
    @patch.dict(os.environ, {}, clear=True)
    def test_headless_egl(self):
        gl = Mock()
        self.assertIs(_context(gl), gl.create_standalone_context.return_value)
        gl.create_standalone_context.assert_called_once_with(require=330, backend="egl")
        gl.create_standalone_context.side_effect = Exception("no display")
        with self.assertRaisesRegex(RuntimeError, "libegl1"):
            _context(gl)

    @patch("fox_cine_demo.sys.platform", "linux")
    @patch.dict(os.environ, {"DISPLAY": ":0"})
    def test_desktop_fallback(self):
        gl = Mock()
        ctx = object()
        gl.create_standalone_context.side_effect = [Exception("no EGL"), ctx]
        self.assertIs(_context(gl), ctx)
        gl.create_standalone_context.assert_called_with(require=330)

    def test_transparent_render(self):
        try:
            stage = HanoiStage(320, 180)
        except ModuleNotFoundError as exc:
            if exc.name != "moderngl":
                raise
            self.skipTest("requires ModernGL")
        self.addCleanup(stage.close)
        first = stage.render(3)
        moved = stage.render(3, 3.5)
        self.assertEqual(first.shape, (180, 320, 4))
        self.assertEqual(first.dtype, np.uint8)
        self.assertEqual(first[0, 0, 3], 0)
        self.assertGreater(np.count_nonzero(first[..., 3] == 255), 500)
        self.assertFalse(np.array_equal(first, moved))

    def test_legal_moves(self):
        for n in range(1, 9):
            moves = list(tower_moves(n))
            self.assertEqual(len(moves), minimum(n))
            expected = [list(range(n, 0, -1)), [], []]
            for j, (d, a, b) in enumerate(moves):
                self.assertEqual(expected[a].pop(), d)
                if expected[b]:
                    self.assertGreater(expected[b][-1], d)
                expected[b].append(d)
                p = state(n, j + 0.5)
                self.assertGreater(p[d][1] * 1.23 / n, 1.70)
                self.assertEqual(sum(v[2] > 0 for v in p.values()), 1)
            self.assertEqual(expected[2], list(range(n, 0, -1)))
            self.assertEqual({v[0] for v in state(n, len(moves)).values()}, {2.0})
        self.assertEqual(minimum(29), 536870911)

    def test_limits(self):
        for n in [0, True, -1, 65]:
            with self.assertRaises(ValueError):
                minimum(n)
        with self.assertRaises(ValueError):
            state(3, 8)
        with self.assertRaises(ValueError):
            state(29, 0)

    def test_light(self):
        a, b, c = [reveal_light(k, 36, 23, 124) for k in [0, 18, 36]]
        self.assertTrue((b >= a).all() and (c >= b).all() and (c == 255).all())
        self.assertGreater(a[81, 240], a[1, 1])


@unittest.skipIf(np is None, "requires video environment")
class TestCamera(unittest.TestCase):
    def setUp(self):
        self.src = np.zeros((64, 64, 3), np.uint8)
        self.src[:, :32, 0] = 220
        self.src[:, 32:, 1] = 212
        self.keys = [
            dict(frame=0, x=0.25, y=0.5, span=0.4, angle=0),
            dict(frame=40, x=0.75, y=0.5, span=0.4, angle=0),
        ]

    def test_seek(self):
        c = PhotoCamera(self.src, 128, 72, self.keys)
        self.assertEqual(c.pose(20)[0], 0.5)
        a = c.render(0)
        b = c.render(40)
        self.assertTrue(a[:, :, 0].mean() > 215 and b[:, :, 1].mean() > 207)
        self.assertTrue(np.array_equal(a, c.render(0)))
        self.assertEqual(a.shape, (72, 128, 3))
        self.assertEqual(c.pose(100), c.pose(40))

    def test_reject(self):
        for keys in [
            [],
            self.keys[::-1],
            self.keys + self.keys,
            [dict(frame=3, span=0.0)],
            [dict(frame=1, angle=float("inf"))],
        ]:
            with self.assertRaises(ValueError):
                PhotoCamera(self.src, 100, 100, keys)


if __name__ == "__main__":
    unittest.main()
