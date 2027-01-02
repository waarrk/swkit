"""合成データを利用して既存CADの編集補助を検証する．"""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swkit import assembly_edit as a, lifecycle, part_edit, relocate
from swkit.inspection import Placement, Snapshot

IDENTITY = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)


class AssemblyTests(unittest.TestCase):
    def test_reorganize_checks_unchanged_placements(self):
        bolt = Placement("bolt.sldprt", "Default", False, IDENTITY[:13])
        unit = Placement("unit.sldasm", "Default", False, IDENTITY[:13])
        before = Snapshot({"Bolt-1": bolt, "Unit-1": unit}, [])
        after = Snapshot({"Unit-1/Bolt-2": bolt, "Unit-1": unit}, [])
        target = NS(GetModelDoc2=NS(GetType=2))
        with patch.object(a, "component", side_effect=[target, object()]), \
                patch.object(a, "snapshot", side_effect=[before, after]), \
                patch.object(a, "M", return_value=True):
            self.assertEqual(a.reorganize(NS(EditRebuild3=True), ["Bolt-1"], "Unit-1"),
                             {"Bolt-1": "Unit-1/Bolt-2"})
        shifted = replace(bolt, transform=IDENTITY[:9]+(.001, 0, 0, 1))
        after.parts["Unit-1/Bolt-2"] = shifted
        with patch.object(a, "component", side_effect=[target, object()]), \
                patch.object(a, "snapshot", side_effect=[before, after]), \
                patch.object(a, "M", return_value=True):
            with self.assertRaises(RuntimeError):
                a.reorganize(NS(EditRebuild3=True), ["Bolt-1"], "Unit-1")

    def test_rebind_refuses_external_mate_before_edit(self):
        doc = NS(ClearSelection2=Mock())
        with patch.object(a, "component", return_value=object()), \
                patch.object(a, "snapshot", return_value=Snapshot({}, [], True)), \
                patch.object(a, "mates_for", return_value=[(NS(Name="Mate"), ("A", "Other"))]):
            with self.assertRaisesRegex(ValueError, "対象外"):
                a.rebind_locks(object(), doc, "Host", {"A": IDENTITY}, ["Mate"])
            doc.ClearSelection2.assert_not_called()

    def test_rebind_applies_expected_pose(self):
        p = Placement("part.sldprt", "Default", False, IDENTITY[:13])
        target = NS(IsFixed=False)
        host = object()
        moved = IDENTITY[:9]+(.001, 0, 0, 1, 0, 0, 0)
        before = Snapshot({"Host": p, "A": p}, [], True)
        after = Snapshot({"Host": p, "A": replace(p, transform=moved[:13])}, [], True)
        def mate(*args):
            args[-1].value = 1
            return object()
        with patch.object(a, "component", side_effect=[host, target]), \
                patch.object(a, "snapshot", side_effect=[before, after, after]), \
                patch.object(a, "mates_for", return_value=[]), \
                patch.object(a, "_pose") as pose, patch.object(a, "_select", return_value=True), \
                patch.object(a, "M", side_effect=mate):
            self.assertEqual(a.rebind_locks(object(), NS(ClearSelection2=Mock(), EditRebuild3=True),
                                            "Host", {"A": moved}, []), after)
            pose.assert_called_once()

    def test_fixture_leaves_source_placement_unchanged(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"part.sldprt"
            path.touch()
            source = NS(GetPathName=str(path), ReferencedConfiguration="Default",
                        Transform2=NS(ArrayData=IDENTITY),
                        GetModelDoc2=NS(GetSaveFlag=False, ConfigurationManager=NS(
                            ActiveConfiguration=NS(Name="Default"))))
            comp = NS(Name2="Part-1", ReferencedConfiguration="Default", IsFixed=False,
                      Transform2=NS(ArrayData=IDENTITY))
            fixture = NS(AddComponent5=Mock(return_value=comp), ClearSelection2=Mock(),
                         FixComponent=True, EditRebuild3=True, GetTitle="Fixture")
            app = NS(NewDocument=Mock(return_value=fixture), CloseDoc=Mock(), ActivateDoc3=Mock())
            doc = NS(GetSaveFlag=False, GetTitle="Source")
            before = Snapshot({"A": Placement(str(path), "Default", False, IDENTITY[:13])}, [])
            with patch.object(a, "snapshot", return_value=before), \
                    patch.object(a, "component", return_value=source), \
                    patch.object(a, "_pose"), patch.object(a, "_select", return_value=True), \
                    patch.object(a.Asm, "interference", return_value=[]):
                self.assertEqual(a.fixture_interference(app, doc, ["A"], "template"), [])
                app.CloseDoc.assert_called_once_with("Fixture")


class ReferenceTests(unittest.TestCase):
    def test_retarget_rolls_back_on_failure(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp).resolve()
            old, new = d/"old.sldprt", d/"new.sldprt"
            parents = [d/"a.sldasm", d/"b.sldasm"]
            old.write_text("solid")
            for parent in parents:
                parent.write_text(str(old))
            def deps(path, *args):
                return ["part", Path(path).read_text()]
            def change(path, old_path, new_path):
                Path(path).write_text(new_path)
                return Path(path) != parents[1]
            app = NS(GetOpenDocumentByName=lambda p: None, GetDocumentDependencies2=deps,
                     ReplaceReferencedDocument=change)
            with self.assertRaises(RuntimeError):
                relocate.copy_and_retarget(app, old, new, parents)
            self.assertTrue(old.exists())
            self.assertFalse(new.exists())
            self.assertTrue(all(p.read_text() == str(old) for p in parents))
            app.ReplaceReferencedDocument = lambda path, old_path, new_path: Path(path).write_text(new_path) > 0
            self.assertEqual(relocate.copy_and_retarget(app, old, new, parents), new)
            self.assertTrue(old.exists())
            self.assertTrue(all(p.read_text() == str(new) for p in parents))


class PartTests(unittest.TestCase):
    def test_hole_position_and_depth(self):
        face = NS(GetSurface=NS(IsCylinder=True, CylinderParams=(.02,.03,0,0,0,1,.002)),
                  GetBox=(.018,.028,0,.022,.032,.005))
        f = NS(GetFaces=[face])
        self.assertEqual(part_edit.check_holes(f, 2, [((20,30),4,(0,5))]), [])
        self.assertEqual(len(part_edit.check_holes(f,2,[((20,30),4,(0,6)),((30,30),4,(0,5))])),2)

    def test_replace_checks_body_count_and_dependencies(self):
        feature = NS(GetChildren=[], Select2=Mock(return_value=True))
        new = NS(Name="Imported")
        doc = NS(FeatureByName=lambda n: feature, GetBodies2=lambda *args: [object()],
                 ClearSelection2=Mock(), Extension=NS(DeleteSelection2=lambda x: True),
                 CreateFeatureFromBody3=lambda *args: new, EditRebuild3=True)
        self.assertIs(part_edit.replace_body_feature(doc, "Imported", NS(Copy=object())), new)
        feature.GetChildren = [object()]
        with self.assertRaises(ValueError):
            part_edit.replace_body_feature(doc, "Imported", NS(Copy=object()))


class LifecycleTests(unittest.TestCase):
    def test_exit_refuses_dirty_documents(self):
        with patch.object(lifecycle, "attach", return_value=object()), \
                patch.object(lifecycle, "open_documents", return_value=[("unsaved", True)]), \
                patch.object(lifecycle.win32api, "OpenProcess") as op:
            with self.assertRaisesRegex(RuntimeError, "未保存"):
                lifecycle.exit_session(1, 2024)
            op.assert_not_called()

    def test_restart_checks_registered_executable(self):
        with TemporaryDirectory() as tmp:
            executable = Path(tmp).resolve()/"SLDWORKS.exe"
            executable.touch()
            with patch("swkit.cli.installed_solidworks", return_value=[("progid", 2024, str(executable))]), \
                    patch.object(lifecycle, "exit_session") as terminate, \
                    patch.object(lifecycle.subprocess, "Popen", return_value=NS(pid=42, poll=lambda: None)), \
                    patch.object(lifecycle.subprocess, "run", return_value=NS(returncode=0)):
                with self.assertRaises(ValueError):
                    lifecycle.restart_session(1, 2025, executable)
                terminate.assert_not_called()
                self.assertEqual(lifecycle.restart_session(1, 2024, executable), 42)
                terminate.assert_called_once_with(1, 2024, 60.0)

    def test_save_existing_document(self):
        class Doc:
            def __init__(self, path):
                self.GetPathName = str(path)
                self.GetSaveFlag = True
            def Save3(self, flags, error, warning):
                self.GetSaveFlag = False
                warning.value = 2
                return True
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"part.sldprt"
            path.touch()
            doc = Doc(path)
            app = NS(GetOpenDocumentByName=lambda p: doc)
            self.assertEqual(lifecycle.save_documents(app, [path]), [(path.resolve(), 2)])


if __name__ == "__main__":
    unittest.main()
