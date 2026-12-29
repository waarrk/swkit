"""購入品のローカル照合と参照調査。ファイルの移動やネットワーク取得は行わない。"""
import csv
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Match:
    """照合結果、候補パス、管理表の根拠行。"""
    status: str
    candidates: tuple
    evidence: tuple

    @property
    def path(self):
        """一致が一意のときだけファイルパスを返す。"""
        return self.candidates[0] if self.status == "unique" else None


def lookup(tables, maker, spec):
    """UTF-8 の管理表（Maker, SpecNumber, ファイル）を基にローカル CAD を完全一致で探す。"""
    if not maker.strip() or not spec.strip():
        raise ValueError("メーカーと型番を指定してください")
    records = {}
    for table in map(Path, tables):
        with table.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if not {"Maker", "SpecNumber", "ファイル"}.issubset(reader.fieldnames or ()):
                raise ValueError(f"管理表の列が不足しています: {table}")
            for row in reader:
                filename = (row["ファイル"] or "").strip()
                if not filename:
                    raise ValueError(f"ファイル欄が空です: {table}:{reader.line_num}")
                file = (table.parent / filename).resolve()
                key = ((row["Maker"] or "").strip(), (row["SpecNumber"] or "").strip())
                records.setdefault(file, []).append((key, table, reader.line_num))
    wanted = (maker.strip(), spec.strip())
    paths = tuple(p for p, rows in records.items() if any(k == wanted for k, _, _ in rows))
    evidence = tuple((p, *row) for p in paths for row in records[p])
    if not paths:
        status = "missing"
    elif any(key != wanted for _, key, _, _ in evidence):
        status = "conflict"
    elif len(paths) > 1:
        status = "ambiguous"
    elif not paths[0].is_file():
        status = "missing"
    else:
        status = "unique"
    return Match(status, paths, evidence)


def references(app, documents, targets):
    """保存済み図面・組立の直接参照を調べる。結果は削除可否を保証しない。"""
    targets = {Path(p).resolve() for p in targets}
    names = {p.name.casefold() for p in targets}
    results = []
    for raw in documents:
        doc = Path(raw).resolve()
        if not doc.is_file():
            results.append((doc, "unknown", None))
            continue
        deps = app.GetDocumentDependencies2(str(doc), False, False, False)
        if not deps or len(deps) % 2:
            results.append((doc, "unknown", None))
            continue
        for name, ref in zip(deps[::2], deps[1::2]):
            path = Path(ref or name or "")
            if not ref or not path.is_absolute():
                results.append((doc, "unknown", path))
            elif path.resolve() in targets:
                results.append((doc, "exact", path))
            elif path.name.casefold() in names:
                results.append((doc, "same_name", path))
    return results
