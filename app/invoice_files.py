"""Local copies of original invoice files, shared by invoices from the same file."""
from hashlib import file_digest
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
import re

MAX_INPUT_BYTES = 100 * 1024 * 1024


def check_input_size(path: Path):
    if path.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError("文件超过一百兆字节，请拆分后再导入。")


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def archived_path(data_dir: Path, digest: str, name: str) -> Path | None:
    suffix = Path(name).suffix.lower()
    if re.fullmatch(r"[0-9a-f]{64}", digest or "") and re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
        return data_dir / "originals" / f"{digest}{suffix}"
    return None


def archive_copy(data_dir: Path, source: Path, digest: str) -> Path:
    dest = archived_path(data_dir, digest, source.name)
    if dest is None:
        raise ValueError("无法归档此文件格式")
    if dest.is_file() and file_hash(dest) == digest:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=dest.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            with source.open("rb") as original:
                copyfileobj(original, stream)
            stream.close()
            if file_hash(temp) != digest:
                raise ValueError("复制期间原件发生变动")
            temp.replace(dest)
        finally:
            stream.close()
            temp.unlink(missing_ok=True)
    return dest


def invoice_source(data_dir: Path, invoice: dict) -> Path | None:
    copy = archived_path(data_dir, invoice["source_hash"], invoice["file_name"])
    if copy and copy.is_file():
        return copy
    source = invoice["file_path"]
    return Path(source) if source and Path(source).is_file() else None
