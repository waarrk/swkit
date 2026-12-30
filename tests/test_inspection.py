"""COM を起動せず，公開できる合成データで照合する．"""
from dataclasses import replace
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swkit import inspection as api
from swkit import session

IDENTITY = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1)


class InspectionTests(unittest.TestCase):
    @patch("swkit.session.sessions")
    def test_explicit_session(self, sessions):
        a = session.Session(10, "32.0.1", "", object())
        b = session.Session(11, "33.0.0", "", object())
        sessions.return_value = []
        with self.assertRaises(LookupError):
            session.attach()
        sessions.return_value = [a]
        self.assertIs(session.attach(), a.app)
        sessions.return_value = [a, b]
        self.assertIs(session.attach(pid=10, year=2024), a.app)
        for kwargs in ({}, {"pid": 10, "year": 2025}, {"pid": 12}):
            with self.assertRaises(LookupError):
                session.attach(**kwargs)

    def test_sessions_skip_broken_entries(self):
        class ComError(Exception):
            pass

        def moniker(pid):
            return NS(GetDisplayName=lambda ctx, _: f"!SolidWorks_PID_{pid}", pid=pid)

        def get_object(mon):
            if mon.pid == 1:
                raise ComError
            return NS(QueryInterface=lambda iid: mon)
        rot = NS(EnumRunning=lambda: [moniker(1), moniker(2), moniker(3)], GetObject=get_object)
        com = NS(GetRunningObjectTable=lambda: rot, CreateBindCtx=lambda _: None,
                 IID_IDispatch=None, com_error=ComError)
        apps = {2: NS(GetProcessID=9, ActiveDoc=None, RevisionNumber="32.0.1"),
                3: NS(GetProcessID=3, ActiveDoc=None, RevisionNumber="32.0.1")}
        with patch.object(session, "pythoncom", com), \
                patch.object(session, "dynamic", NS(Dispatch=lambda mon: apps[mon.pid])):
            self.assertEqual([s.pid for s in session.sessions()], [3])
            self.assertIs(session.attach(year=2024), apps[3])

    def test_duplicate_leaf(self):
        a, b = NS(Name2="Bolt-1"), NS(Name2="Unit-1/Bolt-1")
        doc = NS(GetComponents=lambda direct: [b, a])
        self.assertIs(api.component(doc, a.Name2, True), a)
        self.assertIs(api.component(doc, b.Name2), b)
        with self.assertRaisesRegex(LookupError, "Unit-1/Bolt-1"):
            api.component(doc, a.Name2)

    def test_snapshot(self):
        c = NS(Name2="A", GetPathName="a", ReferencedConfiguration="x",
               IsSuppressed=False, GetModelDoc2=True, Transform2=NS(ArrayData=IDENTITY))
        doc = NS(GetComponents=lambda direct: [c], FirstFeature=None)
        first = api.snapshot(doc)
        self.assertEqual(api.compare(first, api.snapshot(doc)), {})
        c.GetModelDoc2 = None
        self.assertEqual(api.compare(first, api.snapshot(doc)), {"unresolved": ["A"]})
        c.Transform2 = NS(ArrayData=IDENTITY[:9] + (0.01, 0, 0, 1))
        self.assertEqual(api.compare(first, api.snapshot(doc))["moved"]["A"], (10, 0))

    def test_delta(self):
        p = api.Placement("a", "x", False, IDENTITY)
        t = (0, 1, 0, -1, 0, 0, 0, 0, 1, 0.003, 0.004, 0, 1)
        q = replace(p, transform=t, config="y", file="b")
        a = api.Snapshot({"A": p, "B": p, "D": p}, [])
        b = api.Snapshot({"A": q, "C": p, "D": replace(p, suppressed=True, transform=None)},
                         [("mate", "MateLock", 1, False)])
        diff = api.compare(a, b)
        self.assertEqual(diff["moved"]["A"], (5, 90))
        self.assertEqual(diff["added"], ["C"])
        self.assertEqual(diff["removed"], ["B"])
        self.assertEqual(diff["file"]["A"], ("a", "b"))
        self.assertEqual(diff["config"]["A"], ("x", "y"))
        self.assertIn("D", diff["suppressed"])
        self.assertNotIn("moved", api.compare(a, b, 5, 90))
        self.assertEqual(api.compare(a, b, exclude=a.parts.keys() | b.parts.keys()),
                         {"new_issues": b.issues})

    def test_diagnostics(self):
        def warn(flag):
            flag.value = True
            return 7
        mate = NS(Name="m", GetTypeName2="MateLock", GetErrorCode2=warn, GetNextSubFeature=None)
        group = NS(GetTypeName2="MateGroup", GetErrorCode2=lambda w: 0,
                   GetFirstSubFeature=mate, GetNextFeature=None)
        self.assertEqual(api.diagnostics(NS(FirstFeature=group)), [("m", "MateLock", 7, True)])

    def test_group_and_postcheck(self):
        target = NS(Name2="B", Select4=Mock(return_value=True))
        child = NS(Name2="U/B", Select4=Mock())
        folder = NS(GetFeatures=[NS(Name="B")])
        manager = NS(CreateSelectData=None, GetSelectedObjectCount2=lambda _: 1,
                     GetSelectedObjectsComponent4=lambda i, mark: target)
        doc = NS(FeatureByName=lambda n: None, GetComponents=lambda d: [target, child],
                 ClearSelection2=Mock(), SelectionManager=manager,
                 FeatureManager=NS(InsertFeatureTreeFolder2=lambda t: NS(GetSpecificFeature2=folder)))
        self.assertEqual(api.group_components(doc, "Parts", ["B"]).Name, "Parts")
        child.Select4.assert_not_called()
        with self.assertRaises(LookupError):
            api.group_components(doc, "Parts", ["U/B"])
        for label in ("", " Parts", "Parts ", "A@B", "A/B"):
            with self.assertRaises(ValueError):
                api.group_components(doc, label, ["B"])
        folder.GetFeatures = []
        with self.assertRaises(RuntimeError):
            api.group_components(doc, "Parts", ["B"])
