from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch

from swkit import local_cad as cad, measurement as m


def part(x=0):
    doc = NS(GetType=1, ConfigurationManager=NS(ActiveConfiguration=NS(Name="A")),
             Extension=NS(CreateMassProperty=NS(Mass=2, CenterOfMass=(0.01, 0, 0))))
    t = (0, 1, 0, -1, 0, 0, 0, 0, 1, x, 0, 0, 1, 0, 0, 0)
    return NS(Name2=str(x), GetModelDoc2=doc, ReferencedConfiguration="A",
              Transform2=NS(ArrayData=t), IsSuppressed=False)


class MeasureTests(TestCase):
    def test_catalog(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("a", "b"):
                (root / name).touch()
            table = root / "parts.csv"
            def search(rows):
                table.write_text("Maker,SpecNumber,ファイル\n" + rows, encoding="utf-8-sig")
                return cad.lookup([table], "X", "1")
            self.assertEqual(search("Y,1,a").status, "missing")
            self.assertEqual(search("X,1,c").status, "missing")
            self.assertEqual(search("X,1,a\nY,1,b").path, root.resolve() / "a")
            self.assertEqual(search("X,1,a\nY,1,a").status, "conflict")
            self.assertEqual(search("X,1,a\nX,1,b").status, "ambiguous")
            self.assertEqual(search("X,1,a\nX,2,").path, root.resolve() / "a")
            self.assertEqual(search("X,1,").status, "missing")

    def test_reference_paths(self):
        with TemporaryDirectory() as tmp:
            doc = Path(tmp) / "a"
            doc.touch()
            ref = Path(tmp) / "b"
            deps = ["b", str(ref), "b", str(ref.parent/"sub"/"b"), "b", "b"]
            app = NS(GetDocumentDependencies2=lambda *args: deps)
            self.assertEqual([r[1] for r in cad.references(app, [doc], [ref])],
                             ["exact", "same_name", "unknown"])

    def test_mass(self):
        a, b = part(), part(0.1)
        self.assertEqual(m.mass_groups({"x": [a, b]})["x"], (4, (50, 10, 0)))
        with self.assertRaises(ValueError):
            m.mass_groups({"x": [a], "y": [a]})
        b.ReferencedConfiguration = "B"
        with self.assertRaises(ValueError):
            m.mass_groups({"x": [b]})
        a.GetModelDoc2 = None
        with self.assertRaises(ValueError):
            m.mass_groups({"x": [a]})

    def test_intersection(self):
        a, b = part(), part(0.1)
        original = a.Transform2.ArrayData
        seen = []
        for c in (a, b):
            copy = NS(ApplyTransform=lambda t: seen.append(t) or True)
            c.GetModelDoc2.GetBodies2 = lambda *args, body=copy: [NS(Copy=body)]
        def method(obj, name, *args):
            if name == "CreateTransform":
                return args[0].value
            self.assertEqual(args[0], 15901)
            args[-1].value = error
            if not error and intersects:
                return [NS(GetMassProperties=lambda density: (0, 0, 0, 2e-9))]
        with patch.object(m, "M", method):
            def measure():
                return m.interference_at(NS(GetMathUtility=True), a, b, (0, 2, 0))
            error, intersects = 0, True
            self.assertEqual(measure(), 2)
            self.assertEqual(seen[0][10], 0.002)
            self.assertEqual(a.Transform2.ArrayData, original)
            intersects = False
            self.assertEqual(measure(), 0)
            error = 1067
            self.assertEqual(measure(), 0)
            error = 1058
            with self.assertRaises(RuntimeError):
                measure()

    def test_filter(self):
        faces = [NS(GetSurface=NS(IsCylinder=i == 0, IsCone=i == 1), GetBox=(0,)*6)
                 for i in range(3)]
        self.assertEqual([r[1] for r in m.port_faces(NS(GetFaces=faces))], ["cylinder", "cone"])
        edge = NS(GetCurve=NS(IsLine=True), GetStartVertex=NS(GetPoint=(0, 0, 0)),
                  GetEndVertex=NS(GetPoint=(0, 0, 0.002)))
        body = NS(GetEdges=[edge, NS(GetCurve=NS(IsLine=False))])
        self.assertEqual(m.corner_edges(body, 2, (0, 0, 1)), [edge])
        self.assertEqual(m.corner_edges(body, 2, (1, 0, 1)), [])
