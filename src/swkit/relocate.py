"""保存済みCADファイルの参照変更を支援する．"""
from pathlib import Path
import shutil
from tempfile import mkdtemp


def _dependencies(app, path):
    values = app.GetDocumentDependencies2(str(path), False, True, False)
    if not values or len(values) % 2:
        raise RuntimeError(f"参照を読み出せない: {path}")
    result = []
    for ref in values[1::2]:
        if not ref or not Path(ref).is_absolute():
            raise RuntimeError(f"参照パスが不明: {path}, {ref}")
        result.append(Path(ref).resolve())
    return result


def copy_and_retarget(app, old_path, new_path, referring_documents):
    """明示された閉じた参照元を複製先へ切り替える．旧ファイルは保持し，失敗時は参照元を復元する．"""
    old = Path(old_path).resolve()
    new = Path(new_path).resolve()
    parents = tuple(Path(path).resolve() for path in referring_documents)
    if not old.is_file() or new.exists() or old.suffix.lower() != new.suffix.lower():
        raise ValueError("既存の元ファイルと未使用の同形式の複製先を指定する")
    if not parents or len(set(parents)) != len(parents) or old in parents or new in parents:
        raise ValueError("重複のない参照元ファイルを指定する")
    if not new.parent.is_dir() or any(not p.is_file() for p in parents):
        raise ValueError("保存先・参照元が存在しない")
    for path in (old, new, *parents):
        if app.GetOpenDocumentByName(str(path)):
            raise ValueError(f"変更対象を閉じてから実行する: {path}")
    for parent in parents:
        if old not in _dependencies(app, parent):
            raise ValueError(f"参照元に旧ファイルへの直接参照がない: {parent}")

    backup = Path(mkdtemp(prefix="swkit-reference-"))
    backups = {}
    retain_backup = False
    try:
        for i, parent in enumerate(parents):
            saved = backup / f"{i}{parent.suffix}"
            shutil.copy2(parent, saved)
            backups[parent] = saved
        created = False
        changed = []
        try:
            # Exclusive creation prevents overwriting a file created after validation.
            with new.open("xb") as dst:
                created = True
                with old.open("rb") as src:
                    shutil.copyfileobj(src, dst)
            for parent in parents:
                changed.append(parent)
                if not app.ReplaceReferencedDocument(str(parent), str(old), str(new)):
                    raise RuntimeError(f"参照変更失敗: {parent}")
                deps = _dependencies(app, parent)
                if old in deps or new not in deps:
                    raise RuntimeError(f"参照変更結果不一致: {parent}")
        except Exception:
            try:
                for parent in changed:
                    shutil.copy2(backups[parent], parent)
                if created:
                    new.unlink()
            except OSError as exc:
                retain_backup = True
                raise RuntimeError(f"復元に失敗したためバックアップを保持: {backup}") from exc
            raise
    finally:
        if not retain_backup:
            shutil.rmtree(backup)
    return new
