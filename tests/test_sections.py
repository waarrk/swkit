from unittest import SkipTest, TestCase

try:
    import numpy as np
except ImportError:
    raise SkipTest("swkit[sections] が要る")

from swkit import sections
from test_measurement import part


class SectionTests(TestCase):
    def test_mesh(self):
        c = part(0.1)
        c.GetModelDoc2.GetTessTriangles = lambda visible: [0.01, 0, 0]*3
        np.testing.assert_allclose(sections.mesh_mm(c)[0, 0], [100, 10, 0])

    def test_cube_section(self):
        base = [(0, 0), (2, 0), (2, 2), (0, 2)]
        triangles = []
        for a, b in zip(base, base[1:] + base[:1]):
            triangles.extend([[(*a, 0), (*b, 0), (*b, 2)], [(*a, 0), (*a, 2), (*b, 2)]])
        for z in (0, 1):
            lines = sections.section_lines(triangles, z, 2)
            polys, cuts, dangling, invalid = sections.regions(lines)
            self.assertEqual([p.area for p in polys], [4])
            self.assertFalse(cuts or dangling or invalid)
            self.assertTrue(sections.regions(lines[:-1])[2])
        self.assertEqual(sections.section_lines(triangles, 2, 2).shape, (0, 2, 2))
