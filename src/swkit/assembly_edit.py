"""既存組立を編集し，保存前に配置と診断を照合する．"""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import math

import pythoncom
from win32com.client import VARIANT

from .core import Asm, M, _byref_int, _dbl_array, call0
from .inspection import Snapshot, _walk, compare, component, snapshot


def mates_for(doc, names):
    """直下部品の完全名に関係する合致を，フィーチャと参照名の組で返す．"""
    names = set(names)
    for name in names:
        component(doc, name, direct=True)
    result = []
    for feature in _walk(call0(doc, "FirstFeature"), "GetNextFeature"):
        if call0(feature, "GetTypeName2") != "MateGroup":
            continue
        for mate_feature in _walk(call0(feature, "GetFirstSubFeature"), "GetNextSubFeature"):
            mate = call0(mate_feature, "GetSpecificFeature2")
            refs = []
            for index in range(call0(mate, "GetMateEntityCount")):
                ref = mate.MateEntity(index).ReferenceComponent
                if ref is not None:
                    refs.append(ref.Name2)
            if names.intersection(refs):
                result.append((mate_feature, tuple(refs)))
    return result


def _select(doc, obj, append=False):
    return M(obj, "Select4", append, call0(doc.SelectionManager, "CreateSelectData"), False)


def _pose(app, comp, transform):
    comp.Transform2 = M(call0(app, "GetMathUtility"), "CreateTransform", _dbl_array(transform))


def rebind_locks(app, doc, anchor, transforms, mate_names):
    """指定した直下部品のみ合致を解除し，指定姿勢で基準部品へのロック合致を付ける．"""
    if anchor in transforms or not transforms:
        raise ValueError("基準部品と変更部品を区別する")
    host = component(doc, anchor, direct=True)
    targets = {name: component(doc, name, direct=True) for name in transforms}
    for values in transforms.values():
        if len(values) != 16 or values[12] != 1 or not all(math.isfinite(v) for v in values):
            raise ValueError("SOLIDWORKS の16成分姿勢（倍率1）を指定する")
    before = snapshot(doc, direct=True)
    mates = mates_for(doc, targets)
    if {f.Name for f, _ in mates} != set(mate_names):
        raise ValueError("解除する合致名が現行の対象合致と一致しない")
    if any(set(refs) - (set(targets) | {anchor}) for _, refs in mates):
        raise ValueError("対象外の部品を参照する合致がある")
    doc.ClearSelection2(True)
    try:
        for i, (f, _) in enumerate(mates):
            if not f.Select2(i > 0, 0):
                raise RuntimeError(f"合致を選べない: {f.Name}")
        if mates and not doc.Extension.DeleteSelection2(0):
            raise RuntimeError("合致を解除できない")
        for name, comp in targets.items():
            doc.ClearSelection2(True)
            if call0(comp, "IsFixed"):
                if not _select(doc, comp):
                    raise RuntimeError(f"固定解除対象を選べない: {name}")
                call0(doc, "UnfixComponent")
                doc.ClearSelection2(True)
            _pose(app, comp, transforms[name])
            if not (_select(doc, host) and _select(doc, comp, True)):
                raise RuntimeError(f"ロック合致対象を選べない: {name}")
            err = _byref_int()
            mate = M(doc, "AddMate5", 16, 0, False, 0., 0., 0., 0., 0., 0.,
                     0., 0., False, False, 0, err)
            if not mate or err.value != 1:
                raise RuntimeError(f"ロック合致失敗: {name}, {err.value}")
        if not call0(doc, "EditRebuild3"):
            raise RuntimeError("再構築失敗")
        expected = Snapshot(dict(before.parts), before.issues, True)
        for name, transform in transforms.items():
            expected.parts[name] = replace(expected.parts[name], transform=tuple(transform[:13]))
        changes = compare(expected, snapshot(doc, direct=True))
        if changes:
            raise RuntimeError(f"配置または診断不一致: {changes}")
        return snapshot(doc, direct=True)
    finally:
        doc.ClearSelection2(True)


def reorganize(doc, names, target_name):
    """直下部品を既存の直下サブアセンブリに移し，全構成の姿勢を照合する．"""
    names = tuple(names)
    if not names or len(set(names)) != len(names) or target_name in names:
        raise ValueError("移動元と移動先を別々に指定する")
    target = component(doc, target_name, direct=True)
    target_doc = call0(target, "GetModelDoc2")
    if not target_doc or call0(target_doc, "GetType") != 2:
        raise ValueError("解決済みのサブアセンブリを指定する")
    items = [component(doc, name, direct=True) for name in names]
    before = snapshot(doc)
    if not M(doc, "ReorganizeComponents", VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, items), target):
        raise RuntimeError("階層移動失敗")
    if not call0(doc, "EditRebuild3"):
        raise RuntimeError("再構築失敗")
    after = snapshot(doc)
    mapped = dict(after.parts)
    moved = {}
    new_paths = set(mapped) - set(before.parts)
    for name in names:
        # Instance suffixes can change when a component enters another assembly.
        candidates = []
        for path in new_paths:
            if not path.startswith(target_name + "/") or path.count("/") != 1:
                continue
            old_placement = Snapshot({name: before.parts[name]}, [])
            new_placement = Snapshot({name: mapped[path]}, [])
            if not compare(old_placement, new_placement):
                candidates.append(path)
        if len(candidates) != 1:
            raise RuntimeError(f"移動後の構成部品を一意に照合できない: {name}, {candidates}")
        new_root = candidates[0]
        for old in before.parts:
            if old == name or old.startswith(name + "/"):
                new = new_root + old[len(name):]
                if new not in mapped:
                    raise RuntimeError(f"移動後の階層を照合できない: {new}")
                moved[old] = new
        new_paths.remove(new_root)
    for old, new in moved.items():
        if old in mapped:
            raise RuntimeError(f"旧階層に部品が残っている: {old}")
        mapped[old] = mapped.pop(new)
    changes = compare(before, Snapshot(mapped, after.issues))
    if changes:
        raise RuntimeError(f"階層移動後に配置または診断が変化した: {changes}")
    return moved


def fixture_interference(app, doc, names, template=None):
    """保存済みの解決済み部品を検査用組立に再現し，元組立を変更せず干渉を求める．"""
    names = tuple(names)
    if not names or len(set(names)) != len(names):
        raise ValueError("重複のない部品名を指定する")
    if call0(doc, "GetSaveFlag"):
        raise ValueError("元組立を保存してから実行する")
    before = snapshot(doc)
    if any(not p.suppressed and (not p.resolved or p.transform is None) for p in before.parts.values()):
        raise ValueError("元組立に未解決の構成部品がある")
    sources = []
    for name in names:
        c = component(doc, name)
        model = call0(c, "GetModelDoc2")
        path = call0(c, "GetPathName")
        if not model or not path or not Path(path).is_file() or call0(model, "GetSaveFlag"):
            raise ValueError(f"保存済みの解決済み部品を指定する: {name}")
        if model.ConfigurationManager.ActiveConfiguration.Name != c.ReferencedConfiguration:
            raise ValueError(f"参照構成が異なる: {name}")
        sources.append((name, path, c.ReferencedConfiguration, tuple(c.Transform2.ArrayData)))
    fixture = app.NewDocument(template or app.GetUserPreferenceStringValue(9), 0, 0., 0.)
    if not fixture:
        raise RuntimeError("検査組立の作成失敗")
    try:
        aliases = {}
        for name, path, config, transform in sources:
            c = fixture.AddComponent5(path, 0, "", False, "", 0., 0., 0.)
            if not c or c.ReferencedConfiguration != config:
                raise RuntimeError(f"挿入または参照構成不一致: {name}")
            if call0(c, "IsFixed"):
                if not _select(fixture, c):
                    raise RuntimeError("固定解除対象を選べない")
                call0(fixture, "UnfixComponent")
            fixture.ClearSelection2(True)
            _pose(app, c, transform)
            if not _select(fixture, c):
                raise RuntimeError("検査部品を選べない")
            call0(fixture, "FixComponent")
            fixture.ClearSelection2(True)
            aliases[c.Name2] = name
            if any(abs(a-b) > 1e-8 for a, b in zip(c.Transform2.ArrayData[:13], transform[:13])):
                raise RuntimeError(f"検査配置不一致: {name}")
        if not call0(fixture, "EditRebuild3"):
            raise RuntimeError("検査組立の再構築失敗")
        # interference() needs only the underlying document.
        report = Asm.interference(SimpleNamespace(doc=fixture))
        return [(aliases.get(a.split("/")[0], a), aliases.get(b.split("/")[0], b), volume)
                for a, b, volume in report]
    finally:
        app.CloseDoc(call0(fixture, "GetTitle"))
        app.ActivateDoc3(call0(doc, "GetTitle"), False, 2, _byref_int())
        changes = compare(before, snapshot(doc))
        if changes:
            raise RuntimeError(f"元組立の配置が変化した: {changes}")
