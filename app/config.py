"""本地配置（config.json），纯本地、无网络。"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import paths


@dataclass
class Config:
    default_export_dir: str = ""
    template_path: str = ""
    data_dir: str = ""
    archive_originals: bool = True
    version: int = 1

    def resolved_export_dir(self) -> Path:
        p = Path(self.default_export_dir) if self.default_export_dir else paths.default_export_dir()
        return p

    def resolved_template_path(self) -> Path:
        p = Path(self.template_path) if self.template_path else paths.default_template_path()
        return p

    def resolved_data_dir(self) -> Path:
        p = Path(self.data_dir) if self.data_dir else paths.default_data_dir()
        return p


def config_file(data_dir: Path | None = None) -> Path:
    d = data_dir or paths.default_data_dir()
    return d / "config.json"


def load_config() -> Config:
    # 启动配置必须位于固定路径，才能定位迁移后的数据目录。
    for cand in (paths.app_root() / "config.json", config_file()):
        if cand.exists():
            try:
                data = json.loads(cand.read_text(encoding="utf-8"))
                cfg = Config(**{k: v for k, v in data.items() if k in Config.__annotations__})
                return cfg
            except Exception:
                pass
    return Config()


def save_config(cfg: Config) -> Path:
    path = paths.app_root() / "config.json"
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            json.dump(asdict(cfg), stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        except Exception:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return path
