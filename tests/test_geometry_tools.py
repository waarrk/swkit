"""合成形状による掃引，管経路，画像の検証．"""
import importlib.util
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy unavailable")
class GeometryTests(unittest.TestCase):
    def test_sweep_intervals(self):
        from swkit.sweep import swept_bounds, sweep_intervals
        box = ((0,0,0),(1,1,1))
        self.assertEqual(swept_bounds(box,(0,0,0),(4,0,0)).tolist(), [[0,0,0],[5,1,1]])
        self.assertEqual(sweep_intervals(box, {"hit": ((2,0,0),(3,1,1)),
                                              "touch": ((2,1,0),(3,2,1))}, (0,0,0),(4,0,0)),
                         {"hit": (.25,.75)})

    def test_pipe_bends_and_length(self):
        from swkit.tube import fillet_route
        route = fillet_route([(0,0,0),(10,0,0),(10,10,0)], 2)
        self.assertAlmostEqual(route.length, 16+math.pi)
        self.assertEqual([s[0] for s in route.segments], ["line","arc","line"])
        self.assertEqual(route.segments[0][-1], (8,0,0))
        with self.assertRaises(ValueError):
            fillet_route([(0,0,0),(1,0,0),(1,1,0)], 2)

    @unittest.skipUnless(importlib.util.find_spec("OCP"), "OCP unavailable")
    def test_hollow_step(self):
        from swkit.tube import fillet_route, export_hollow_step
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"tube.step"
            route = fillet_route([(0,0,0),(12,0,0),(12,12,0)], 4)
            volume = export_hollow_step(route, 3, 2, path)
            self.assertTrue(path.is_file())
            self.assertAlmostEqual(volume, math.pi*5/4*route.length, places=4)


@unittest.skipUnless(importlib.util.find_spec("PIL"), "Pillow unavailable")
class ImageTests(unittest.TestCase):
    def test_blank_image_is_rejected(self):
        from PIL import Image
        from swkit.image_check import check_image
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"test.png"
            im = Image.new("RGB", (20,20), "white")
            im.save(path)
            with self.assertRaises(ValueError):
                check_image(path)
            im.paste((0,0,0),(0,0,10,20))
            im.save(path)
            size, deviation = check_image(path)
            self.assertEqual(size,(20,20))
            self.assertGreater(deviation,4)


if __name__ == "__main__":
    unittest.main()
