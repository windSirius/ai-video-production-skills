import os
import unittest
from unittest.mock import patch

try:
    import numpy as np
    from fox_cine_flow import Flow
except ModuleNotFoundError as exc:
    if exc.name not in ("cv2", "numpy", "PIL"):
        raise
    Flow = None


def setup(labels=False):
    nodes = [
        dict(id=k, x=x, y=y, color=color, label=text if labels else "")
        for k, x, y, text, color in (
            ("a", 0.13, 0.27, "原初", "#edd58b"),
            ("b", 0.13, 0.69, "地脉", "#62d7c2"),
            ("c", 0.50, 0.46, "汇聚", "#dfb87d"),
            ("d", 0.86, 0.25, "分流", "#9dd8ff"),
            ("e", 0.86, 0.68, "封锁", "#ff8188"),
        )
    ]
    edges = [
        dict(a="a", b="c", start=8, end=70),
        dict(a="b", b="c", start=20, end=80),
        dict(a="c", b="d", start=80, end=125),
        dict(a="c", b="e", start=80, end=125, cut=149),
    ]
    return nodes, edges


@unittest.skipUnless(Flow, "requires cine environment")
class FlowTest(unittest.TestCase):
    def test_seek_and_alpha(self):
        f = Flow(640, 360, *setup())
        a = f.render(140)
        f.render(200)
        self.assertTrue(np.array_equal(a, f.render(140)))
        self.assertEqual(a.shape, (360, 640, 4))
        self.assertEqual(a.dtype, np.uint8)
        self.assertEqual(int(a[0, 0, 3]), 0)
        self.assertGreater(int(a[97, 83, 3]), 230)
        self.assertGreater(
            np.count_nonzero(a[:, :, 3] > 10),
            np.count_nonzero(f.render(28)[:, :, 3] > 10),
        )

    def test_cut_and_start(self):
        n, e = setup()
        n = n[:2]
        for x in n:
            x["start"] = 12
        f = Flow(640, 360, n, [dict(a="a", b="b", start=19, end=65, cut=90)])
        self.assertFalse(np.any(f.render(10)))
        self.assertTrue(np.any(f.render(70)[155:185]))
        self.assertFalse(np.any(f.render(127)[155:185]))

    @patch.dict(os.environ, {"FOX_CINE_FONT": ""})
    @patch("fox_cine_flow._FONTS", ())
    def test_missing_cjk_font(self):
        with self.assertRaisesRegex(ValueError, "FOX_CINE_FONT"):
            Flow(960, 540, *setup(labels=True))

    @patch.dict(os.environ, {"FOX_CINE_FONT": ""})
    @patch("fox_cine_flow._FONTS", ())
    def test_labels(self):
        n, e = setup()
        for x in n:
            x["label"] = "A"
        f = Flow(640, 360, n, e)
        self.assertEqual(len(f.labels), len(n))
        boxes = [k[0] for k in f.labels.values()]
        for j, (x, y, u, v) in enumerate(boxes):
            self.assertTrue(
                all(u < a or c < x or v < b or d < y for a, b, c, d in boxes[:j])
            )

    def test_invalid_input(self):
        n, e = setup()
        for bad in (
            dict(a="a", b="a", start=0, end=40),
            dict(a="a", b="b", start=18, end=15),
            dict(a="a", b="b", start=0, end=1.2),
        ):
            with self.assertRaises(ValueError):
                Flow(640, 360, n, [bad])
        with self.assertRaises(ValueError):
            Flow(640, 360, n + n, e)
        with self.assertRaises(ValueError):
            Flow(640, 360, n, e).render(-1)


if __name__ == "__main__":
    unittest.main()
