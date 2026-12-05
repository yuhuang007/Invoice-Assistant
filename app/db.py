"""SQLite 本地数据层。数据库文件随数据目录，可整体迁移。"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable

from .invoice_files import archived_path
from .parse_invoice import normalize_invoice_number

STATUS_UNPAID = "未报销"
STATUS_EXPORTED = "已导出"
STATUS_PAID = "已报销"


@dataclass(frozen=True)
class InvoiceCleanupPreview:
    start: date
    end: date
    statuses: tuple[str, ...]
    include_duplicates: bool
    invoices: tuple[tuple[int, str, str], ...]
    duplicates: tuple[int, ...]


class ImportPreviewChanged(Exception):
    pass


def _invoice_keys(fields):
    number = normalize_invoice_number(fields.get("invoice_no", ""))
    code = fields.get("invoice_code", "")
    digest = fields.get("source_hash")
    return (
        (digest, fields.get("source_page", 0), fields.get("source_part", 0)) if digest else None,
        (number, "" if len(number) == 20 else code) if number and (len(number) == 20 or code) else None,
    )


_SCHEMA = """
CREATE TABLE IF NOT EXISTS persons(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  student_no TEXT NOT NULL DEFAULT '',
  bank_card TEXT NOT NULL DEFAULT '',
  studio TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_persons ON persons(name, studio);

CREATE TABLE IF NOT EXISTS categories(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_categories ON categories(name);

CREATE TABLE IF NOT EXISTS batches(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  label TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  exported_at TEXT
);

CREATE TABLE IF NOT EXISTS invoices(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  file_path TEXT NOT NULL DEFAULT '',
  file_name TEXT NOT NULL DEFAULT '',
  source_page INTEGER NOT NULL DEFAULT 0,
  source_part INTEGER NOT NULL DEFAULT 0,
  source_hash TEXT NOT NULL DEFAULT '',
  invoice_no TEXT NOT NULL DEFAULT '',
  invoice_code TEXT NOT NULL DEFAULT '',
  invoice_date TEXT NOT NULL DEFAULT '',
  amount REAL,
  amount_raw TEXT NOT NULL DEFAULT '',
  amount_needs_review INTEGER NOT NULL DEFAULT 0,
  seller TEXT NOT NULL DEFAULT '',
  project_name TEXT NOT NULL DEFAULT '',
  item_spec TEXT NOT NULL DEFAULT '',
  quantity TEXT NOT NULL DEFAULT '',
  unit TEXT NOT NULL DEFAULT '',
  unit_price TEXT,
  person_name TEXT NOT NULL DEFAULT '',
  bank_card TEXT NOT NULL DEFAULT '',
  studio TEXT NOT NULL DEFAULT '',
  category_id INTEGER,
  status TEXT NOT NULL DEFAULT '未报销',
  batch_id INTEGER,
  lines_json TEXT NOT NULL DEFAULT '[]',
  manual_fields TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_invoices_status ON invoices(status);
CREATE INDEX IF NOT EXISTS ix_invoices_batch ON invoices(batch_id);

CREATE TABLE IF NOT EXISTS duplicate_imports(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  original_id INTEGER NOT NULL,
  payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reimbursement_reports(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  file_name TEXT NOT NULL,
  content BLOB NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reimbursement_items(
  invoice_id INTEGER PRIMARY KEY REFERENCES invoices(id),
  report_id INTEGER NOT NULL REFERENCES reimbursement_reports(id)
);
"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Database:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(_SCHEMA)
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(invoices)")}
        for column, definition in (
            ("lines_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("source_page", "INTEGER NOT NULL DEFAULT 0"),
            ("source_part", "INTEGER NOT NULL DEFAULT 0"),
            ("source_hash", "TEXT NOT NULL DEFAULT ''"),
            ("invoice_code", "TEXT NOT NULL DEFAULT ''"),
            ("manual_fields", "TEXT NOT NULL DEFAULT '[]'"),
            ("amount_needs_review", "INTEGER NOT NULL DEFAULT 0"),
            ("deleted_at", "TEXT NOT NULL DEFAULT ''"),
            ("paid_at", "TEXT NOT NULL DEFAULT ''"),
        ):
            if column not in cols:
                self.conn.execute(f"ALTER TABLE invoices ADD COLUMN {column} {definition}")
        self.conn.execute("CREATE INDEX IF NOT EXISTS ix_invoices_number ON invoices(invoice_no)")
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_invoices_source ON invoices(source_hash, source_page, source_part)"
        )
        pcols = {r[1] for r in self.conn.execute("PRAGMA table_info(persons)")}
        if "student_no" not in pcols:
            self.conn.execute(
                "ALTER TABLE persons ADD COLUMN student_no TEXT NOT NULL DEFAULT ''"
            )
        self.conn.commit()

    def close(self):
        self.conn.close()

    def change_token(self) -> tuple[int, int]:
        external = self.conn.execute("PRAGMA data_version").fetchone()[0]
        return self.conn.total_changes, external

    # ---------- persons ----------
    def add_person(self, name: str, student_no: str, bank_card: str, studio: str) -> int:
        name = name.strip()
        student_no = (student_no or "").strip()
        if student_no:
            row = self.conn.execute(
                "SELECT id FROM persons WHERE student_no=?", (student_no,)
            ).fetchone()
            if row:
                raise ValueError(f"学号已存在：{student_no}")
        cur = self.conn.execute(
            "INSERT INTO persons(name, student_no, bank_card, studio, created_at) VALUES(?,?,?,?,?)",
            (name, student_no, bank_card.strip(), studio.strip(), _now()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def update_person(self, pid: int, name: str, student_no: str, bank_card: str, studio: str):
        student_no = (student_no or "").strip()
        if student_no:
            row = self.conn.execute(
                "SELECT id FROM persons WHERE student_no=? AND id!=?", (student_no, pid)
            ).fetchone()
            if row:
                raise ValueError(f"学号已被其他人员占用：{student_no}")
        self.conn.execute(
            "UPDATE persons SET name=?, student_no=?, bank_card=?, studio=? WHERE id=?",
            (name.strip(), student_no, bank_card.strip(), studio.strip(), pid),
        )
        self.conn.commit()

    def delete_person(self, pid: int):
        self.conn.execute("DELETE FROM persons WHERE id=?", (pid,))
        self.conn.commit()

    def list_persons(self, keyword: str = "") -> list[dict]:
        if keyword:
            like = f"%{keyword.strip()}%"
            rows = self.conn.execute(
                "SELECT * FROM persons WHERE name LIKE ? OR bank_card LIKE ? OR studio LIKE ? "
                "OR student_no LIKE ? ORDER BY student_no, name, id",
                (like, like, like, like),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM persons ORDER BY student_no, name, id"
            ).fetchall()
        return [dict(r) for r in rows]

    def count_persons(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM persons").fetchone()[0])

    def persons_by_name(self, name: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM persons WHERE name=? ORDER BY id", (name.strip(),)
        ).fetchall()
        return [dict(r) for r in rows]

    # ---------- categories ----------
    def add_category(self, name: str, note: str = "") -> int:
        cur = self.conn.execute(
            "INSERT INTO categories(name, note, created_at) VALUES(?,?,?)",
            (name.strip(), note.strip(), _now()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def update_category(self, cid: int, name: str, note: str = ""):
        self.conn.execute(
            "UPDATE categories SET name=?, note=? WHERE id=?", (name.strip(), note.strip(), cid)
        )
        self.conn.commit()

    def delete_category(self, cid: int):
        self.conn.execute("DELETE FROM categories WHERE id=?", (cid,))
        self.conn.commit()

    def list_categories(self, keyword: str = "") -> list[dict]:
        if keyword:
            like = f"%{keyword.strip()}%"
            rows = self.conn.execute(
                "SELECT * FROM categories WHERE name LIKE ? OR note LIKE ? ORDER BY id DESC",
                (like, like),
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM categories ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]

    def get_category(self, cid: int | None) -> dict | None:
        if cid is None:
            return None
        row = self.conn.execute("SELECT * FROM categories WHERE id=?", (cid,)).fetchone()
        return dict(row) if row else None

    # ---------- invoices ----------
    def add_invoice(self, **fields) -> int:
        with self.conn:
            return self._insert_invoice(fields)

    def _insert_invoice(self, fields: dict) -> int:
        if "lines" in fields:
            fields["lines_json"] = json.dumps(fields.pop("lines") or [], ensure_ascii=False)
        fields.setdefault("created_at", _now())
        fields.setdefault("status", STATUS_UNPAID)
        fields.setdefault("lines_json", "[]")
        cols = ",".join(fields.keys())
        marks = ",".join("?" * len(fields))
        cur = self.conn.execute(
            f"INSERT INTO invoices({cols}) VALUES({marks})", tuple(fields.values())
        )
        return int(cur.lastrowid)

    def add_imported_invoice(self, *, single_source_invoice=False, **fields) -> tuple[int | None, dict | None]:
        """Check and insert atomically without rewriting historical rows."""
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            return self._add_imported_invoice(fields, single_source_invoice)

    def _add_imported_invoice(self, fields, single_source_invoice):
        duplicate = self._match_imported_invoice(fields, single_source_invoice)
        if duplicate:
            return None, duplicate
        number = normalize_invoice_number(fields.get("invoice_no", ""))
        if number:
            fields = dict(fields, invoice_no=number)
        return self._insert_invoice(fields.copy()), None

    def _match_imported_invoice(self, fields, single_source_invoice):
        number = normalize_invoice_number(fields.get("invoice_no", ""))
        digest = fields.get("source_hash")
        if digest:
            match = self.conn.execute(
                "SELECT id, file_name, invoice_no FROM invoices "
                "WHERE source_hash=? AND source_page=? AND source_part=? ORDER BY id LIMIT 1",
                (digest, fields.get("source_page", 0), fields.get("source_part", 0)),
            ).fetchone()
            if match:
                return dict(match)
        duplicate = self.find_invoice_duplicate(number, fields.get("invoice_code", ""))
        if duplicate:
            return duplicate
        if digest and (number or single_source_invoice):
            from .invoice_files import file_hash

            legacy = self.conn.execute(
                "SELECT id, invoice_no, file_name, file_path FROM invoices "
                "WHERE source_hash='' AND length(invoice_no)<>20 "
                "AND (invoice_no=? OR (? AND invoice_no='')) AND file_path<>''",
                (number, single_source_invoice),
            )
            for row in legacy:
                try:
                    if file_hash(Path(row["file_path"])) == digest:
                        return dict(row)
                except OSError:
                    continue
        return None

    def preview_import(self, candidates):
        sources, numbers, matches = {}, {}, {}
        for index, (fields, single_source) in enumerate(candidates):
            source, number = _invoice_keys(fields)
            if original := self._match_imported_invoice(fields, single_source):
                matches[index] = original["id"]
            elif prior := (sources.get(source) or numbers.get(number)):
                matches[index] = prior
            else:
                if source:
                    sources[source] = -(index + 1)
                if number:
                    numbers[number] = -(index + 1)
        return matches

    def commit_import(self, candidates, *, keep_duplicates=False, preview=None):
        ids, repeats, inserted = [], {}, {}
        created_at = _now()
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            matches = self.preview_import(candidates)
            if preview is not None and preview != matches:
                raise ImportPreviewChanged
            for index, (fields, _) in enumerate(candidates):
                match = matches.get(index)
                if match is None:
                    number = normalize_invoice_number(fields.get("invoice_no", ""))
                    iid = self._insert_invoice(dict(fields, invoice_no=number) if number else fields.copy())
                    ids.append(iid)
                    inserted[-(index + 1)] = iid
                else:
                    original_id = inserted.get(match, match)
                    repeats[index] = dict(self.conn.execute(
                        "SELECT id, file_name, invoice_no FROM invoices WHERE id=?", (original_id,),
                    ).fetchone())
                    if keep_duplicates:
                        self.conn.execute(
                            "INSERT INTO duplicate_imports(original_id, payload_json, created_at) VALUES(?,?,?)",
                            (original_id, json.dumps(fields, ensure_ascii=False), created_at),
                        )
            if ids:
                self._create_batch(ids, f"导入批次 {created_at[5:]}")
        return ids, repeats

    def list_duplicate_imports(self):
        rows = self.conn.execute(
            "SELECT d.*, i.status AS original_status, i.person_name, i.bank_card, i.studio, "
            "i.file_name AS original_name FROM duplicate_imports d "
            "LEFT JOIN invoices i ON i.id=d.original_id AND i.deleted_at='' ORDER BY d.id DESC"
        )
        return [
            {"file_name": "", "file_path": "", "source_hash": "", "source_page": 0, "source_part": 0}
            | json.loads(row["payload_json"])
            | {k: row[k] for k in row.keys() if k != "payload_json"}
            for row in rows
        ]

    def duplicate_import_count(self):
        return self.conn.execute("SELECT COUNT(*) FROM duplicate_imports").fetchone()[0]

    def delete_duplicate_imports(self, ids):
        with self.conn:
            self.conn.executemany("DELETE FROM duplicate_imports WHERE id=?", [(iid,) for iid in ids])

    def assign_duplicate_imports(self, ids, *, person_name, bank_card, studio):
        ids = list(dict.fromkeys(ids))
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            originals = set()
            for iid in ids:
                row = self.conn.execute(
                    "SELECT d.original_id, d.payload_json, i.status, i.source_hash, i.source_page, "
                    "i.source_part, i.invoice_no, i.invoice_code, i.file_path FROM duplicate_imports d "
                    "LEFT JOIN invoices i ON i.id=d.original_id AND i.deleted_at='' WHERE d.id=?",
                    (iid,),
                ).fetchone()
                if not row or not row["status"]:
                    raise ValueError("原票已删除或不存在，只能删除重复件。")
                if row["status"] != STATUS_UNPAID:
                    raise ValueError("原票已导出或已报销，不能从重复件更改归属。")
                original = dict(row)
                repeated = json.loads(row["payload_json"])
                source, number = _invoice_keys(repeated)
                original_source, original_number = _invoice_keys(original)
                linked = (source and source == original_source) or (number and number == original_number)
                if (not linked and source and not original_source and original["file_path"]
                        and (not original["invoice_no"] or original["invoice_no"] == repeated.get("invoice_no", ""))):
                    from .invoice_files import file_hash

                    try:
                        linked = source[0] == file_hash(Path(original["file_path"]))
                    except OSError:
                        pass
                if not linked:
                    raise ValueError("重复件与当前原票不再匹配，只能删除重复件。")
                originals.add(row["original_id"])
            self.conn.executemany(
                "UPDATE invoices SET person_name=?, bank_card=?, studio=? WHERE id=?",
                [(person_name, bank_card, studio, iid) for iid in originals],
            )
            self.conn.executemany("DELETE FROM duplicate_imports WHERE id=?", [(iid,) for iid in ids])

    def find_invoice_duplicate(self, number: str, code: str = "", exclude: int = 0):
        number = normalize_invoice_number(number)
        if not number or (len(number) != 20 and not code):
            return None
        row = self.conn.execute(
            "SELECT id, invoice_no, file_name FROM invoices "
            "WHERE invoice_no=? AND id<>? AND (?=20 OR invoice_code=?) ORDER BY id LIMIT 1",
            (number, exclude, len(number), code),
        ).fetchone()
        return dict(row) if row else None

    def update_invoice(self, iid: int, **fields):
        if not fields:
            return
        sets = ",".join(f"{k}=?" for k in fields)
        self.conn.execute(f"UPDATE invoices SET {sets} WHERE id=?", (*fields.values(), iid))
        self.conn.commit()

    def update_invoice_details(self, iid: int, **fields):
        if number := normalize_invoice_number(fields.get("invoice_no", "")):
            fields["invoice_no"] = number
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self.get_invoice(iid)
            if not row:
                return
            changes = {name: value for name, value in fields.items() if value != row[name]}
            if not changes:
                return
            if "invoice_no" in changes or "invoice_code" in changes:
                if row["status"] != STATUS_UNPAID:
                    raise ValueError("已导出或已报销的发票不能修改票号或发票代码。")
                duplicate = self.find_invoice_duplicate(
                    fields.get("invoice_no", row["invoice_no"]),
                    fields.get("invoice_code", row["invoice_code"]), exclude=iid,
                )
                if duplicate:
                    label = duplicate["file_name"] or f"记录 #{duplicate['id']}"
                    raise ValueError(f"该发票号码已存在：{label}")
            manual = set(json.loads(row["manual_fields"])) | changes.keys()
            if "amount" in changes or changes.get("amount_needs_review") == 0:
                changes["amount_needs_review"] = 0
                manual.add("amount")
            self.update_invoice(iid, **changes, manual_fields=json.dumps(sorted(manual)))

    def associate_invoices(self, ids: Iterable[int], **values):
        params = [values["person_name"], values["bank_card"], values["studio"]]
        sql = "UPDATE invoices SET person_name=?, bank_card=?, studio=?"
        if "category_id" in values:
            sql += ", category_id=?"
            params.append(values["category_id"])
        with self.conn:
            self.conn.executemany(sql + " WHERE id=?", [(*params, iid) for iid in ids])

    def delete_invoices(self, ids: Iterable[int], *, confirmed_processed: bool = False):
        ids = list(ids)
        if not ids:
            return
        marks = ",".join("?" * len(ids))
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            protected = self.conn.execute(
                f"SELECT 1 FROM invoices WHERE id IN ({marks}) AND deleted_at='' AND status<>? LIMIT 1",
                (*ids, STATUS_UNPAID),
            ).fetchone()
            if protected and not confirmed_processed:
                raise ValueError("删除已导出或已报销的发票需要再次确认。")
            self.conn.execute(
                f"UPDATE invoices SET deleted_at=? WHERE id IN ({marks}) AND status<>? AND deleted_at=''",
                (_now(), *ids, STATUS_UNPAID),
            )
            self.conn.execute(f"DELETE FROM invoices WHERE id IN ({marks}) AND status=?", (*ids, STATUS_UNPAID))

    def preview_invoice_cleanup(
        self, start: date, end: date, *, statuses: Iterable[str] = (STATUS_UNPAID,),
        include_duplicates: bool = True,
    ) -> InvoiceCleanupPreview:
        if start > end or end == date.max:
            raise ValueError("请选择有效的导入日期范围，起始日期不能晚于结束日期。")
        bounds = (start.isoformat(), (end + timedelta(days=1)).isoformat())
        requested = set(statuses)
        allowed = (STATUS_UNPAID, STATUS_EXPORTED, STATUS_PAID)
        if requested.difference(allowed) or not (requested or include_duplicates):
            raise ValueError("请至少选择一种有效的记录类型。")
        selected = tuple(status for status in allowed if status in requested)
        invoices = ()
        if selected:
            marks = ",".join("?" for _ in selected)
            invoices = tuple(tuple(row) for row in self.conn.execute(
                "SELECT id, status, deleted_at FROM invoices WHERE created_at>=? AND created_at<? "
                f"AND status IN ({marks}) AND (status<>? OR deleted_at='') ORDER BY id",
                (*bounds, *selected, STATUS_UNPAID),
            ))
        duplicates = tuple(
            row[0] for row in self.conn.execute(
                "SELECT id FROM duplicate_imports WHERE created_at>=? AND created_at<? ORDER BY id", bounds,
            )
        ) if include_duplicates else ()
        return InvoiceCleanupPreview(start, end, selected, include_duplicates, invoices, duplicates)

    def clear_invoice_records(self, preview: InvoiceCleanupPreview):
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            current = self.preview_invoice_cleanup(
                preview.start, preview.end, statuses=preview.statuses, include_duplicates=preview.include_duplicates,
            )
            if current != preview:
                raise ValueError("待清空的记录已变化，请重新查看数量后确认。")
            ids = [(iid,) for iid, _, _ in current.invoices]
            # Remove the links before deleting invoices, but retain the saved report itself.
            self.conn.executemany("DELETE FROM reimbursement_items WHERE invoice_id=?", ids)
            self.conn.executemany("DELETE FROM invoices WHERE id=?", ids)
            self.conn.executemany("DELETE FROM duplicate_imports WHERE id=?", [(iid,) for iid in current.duplicates])

    def unused_originals(self) -> list[Path]:
        folder = self.db_path.parent / "originals"
        if not folder.is_dir() or folder.is_symlink() or folder.is_junction():
            return []
        rows = self.conn.execute(
            "SELECT source_hash, file_name, file_path FROM invoices UNION "
            "SELECT json_extract(payload_json, '$.source_hash'), json_extract(payload_json, '$.file_name'), "
            "json_extract(payload_json, '$.file_path') FROM duplicate_imports"
        )
        used = set()
        for digest, name, source in rows:
            if expected := archived_path(self.db_path.parent, digest, name):
                used.add(expected.name.lower())
            if source:
                src = Path(source).resolve()
                if src.parent == folder.resolve():
                    used.add(src.name.lower())
        candidates = []
        for path in folder.iterdir():
            if (path.name.lower() not in used and
                archived_path(self.db_path.parent, path.stem, path.name) == path
                and path.is_file() and not path.is_symlink()):
                candidates.append(path)
        return sorted(candidates)

    def cleanup_originals(self, paths: Iterable[Path]) -> tuple[int, list[str]]:
        removed, failed = 0, []
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            still_unused = set(self.unused_originals())
            for path in set(paths) & still_unused:
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    failed.append(f"{path.name}：无法删除。")
        return removed, failed

    def record_reimbursement(self, ids: Iterable[int], file: Path, *, destination: Path | None = None):
        ids = list(dict.fromkeys(ids))
        if not ids:
            raise ValueError("未选发票。")
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            marks = ",".join("?" * len(ids))
            rows = self.conn.execute(
                f"SELECT id, status FROM invoices WHERE id IN ({marks}) AND deleted_at=''", ids,
            ).fetchall()
            if len(rows) != len(ids) or any(row["status"] != STATUS_UNPAID for row in rows):
                raise ValueError("所选发票已处理或不存在，不能重复生成。")
            report = self.conn.execute(
                "INSERT INTO reimbursement_reports(file_name, content, created_at) VALUES (?, ?, ?)",
                ((destination or file).name, file.read_bytes(), _now()),
            ).lastrowid
            self.conn.executemany(
                "INSERT INTO reimbursement_items(invoice_id, report_id) VALUES (?, ?)",
                [(iid, report) for iid in ids],
            )
            self.conn.executemany(
                "UPDATE invoices SET status=? WHERE id=?",
                [(STATUS_EXPORTED, iid) for iid in ids],
            )
            if destination is not None:
                file.replace(destination)

    def list_reimbursements(self):
        return [dict(row) for row in self.conn.execute(
            "SELECT id, file_name, created_at FROM reimbursement_reports ORDER BY id DESC"
        )]

    def reimbursement_content(self, report_id: int) -> bytes | None:
        row = self.conn.execute(
            "SELECT content FROM reimbursement_reports WHERE id=?", (report_id,),
        ).fetchone()
        return row[0] if row else None

    def invoice_reimbursement(self, invoice_id: int):
        row = self.conn.execute(
            "SELECT r.id, r.file_name FROM reimbursement_items i "
            "JOIN reimbursement_reports r ON r.id=i.report_id WHERE i.invoice_id=?", (invoice_id,),
        ).fetchone()
        return dict(row) if row else None

    def get_invoice(self, iid: int) -> dict | None:
        row = self.conn.execute(
            "SELECT i.*, c.name AS category_name, c.note AS category_note "
            "FROM invoices i LEFT JOIN categories c ON i.category_id=c.id WHERE i.id=? AND i.deleted_at=''",
            (iid,),
        ).fetchone()
        return dict(row) if row else None

    def list_invoices(
        self,
        keyword: str = "",
        status: str = "",
        date_from: str = "",
        date_to: str = "",
    ) -> list[dict]:
        sql = (
            "SELECT i.*, c.name AS category_name, c.note AS category_note, b.label AS batch_label, "
            "r.id AS report_id, r.created_at AS report_at "
            "FROM invoices i "
            "LEFT JOIN categories c ON c.id = i.category_id "
            "LEFT JOIN batches b ON b.id = i.batch_id "
            "LEFT JOIN reimbursement_items ri ON ri.invoice_id=i.id "
            "LEFT JOIN reimbursement_reports r ON r.id=ri.report_id WHERE i.deleted_at=''"
        )
        params: list = []
        if keyword:
            like = f"%{keyword.strip()}%"
            sql += " AND (i.person_name LIKE ? OR i.studio LIKE ? OR i.invoice_no LIKE ? OR i.seller LIKE ?)"
            params += [like, like, like, like]
        if status:
            sql += " AND i.status=?"
            params.append(status)
        if date_from:
            sql += " AND i.created_at >= ?"
            params.append(date_from + " 00:00:00" if len(date_from) == 10 else date_from)
        if date_to:
            sql += " AND i.created_at <= ?"
            params.append(date_to + " 23:59:59" if len(date_to) == 10 else date_to)
        sql += " ORDER BY (i.batch_id IS NULL), i.batch_id DESC, i.created_at DESC, i.id DESC"
        rows = self.conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def list_invoices_for_export(
        self,
        keyword: str = "",
        status: str = "",
        date_from: str = "",
        date_to: str = "",
    ) -> list[dict]:
        """导出用顺序：按导入批次升序 → 导入时间升序。"""
        rows = self.list_invoices(keyword, status, date_from, date_to)
        rows.sort(
            key=lambda r: (
                r.get("batch_id") is None,
                r.get("batch_id") or 0,
                r.get("created_at") or "",
                r.get("id") or 0,
            )
        )
        return rows

    def invoice_stats(self) -> dict:
        counts = dict(self.conn.execute("SELECT status, COUNT(*) FROM invoices WHERE deleted_at='' GROUP BY status"))
        return {"total": sum(counts.values()), "paid": counts.get(STATUS_PAID, 0),
                "exported": counts.get(STATUS_EXPORTED, 0), "unpaid": counts.get(STATUS_UNPAID, 0)}

    # ---------- batches ----------
    def create_batch(self, invoice_ids: list[int], label: str = "") -> int:
        with self.conn:
            return self._create_batch(invoice_ids, label)

    def _create_batch(self, invoice_ids: list[int], label: str) -> int:
        if not invoice_ids:
            raise ValueError("未选择发票")
        cur = self.conn.execute(
            "INSERT INTO batches(label, created_at) VALUES(?,?)", (label or _now(), _now())
        )
        bid = int(cur.lastrowid)
        marks = ",".join("?" * len(invoice_ids))
        self.conn.execute(
            f"UPDATE invoices SET batch_id=? WHERE id IN ({marks})", [bid, *invoice_ids]
        )
        return bid

    def batch_invoices(self, batch_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT i.*, c.name AS category_name, c.note AS category_note "
            "FROM invoices i LEFT JOIN categories c ON c.id=i.category_id "
            "WHERE i.batch_id=? AND i.deleted_at='' ORDER BY i.created_at, i.id",
            (batch_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def mark_invoices_paid(self, ids: Iterable[int]):
        ids = list(ids)
        if not ids:
            return
        marks = ",".join("?" * len(ids))
        self.conn.execute(
            f"UPDATE invoices SET status=?, paid_at=? WHERE id IN ({marks}) AND deleted_at='' AND status<>?",
            (STATUS_PAID, datetime.now().isoformat(sep=" ", timespec="microseconds"), *ids, STATUS_PAID),
        )
        self.conn.commit()

    def mark_invoices_exported(self, ids: Iterable[int]):
        with self.conn:
            self.conn.executemany(
                "UPDATE invoices SET status=? WHERE id=? AND status<>?",
                [(STATUS_EXPORTED, iid, STATUS_PAID) for iid in ids],
            )

    def mark_batch_exported(self, batch_id: int):
        self.conn.execute(
            "UPDATE batches SET exported_at=? WHERE id=?", (_now(), batch_id)
        )
        self.conn.commit()
