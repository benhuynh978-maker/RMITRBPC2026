"""
Lưu trữ trên đĩa, trong thư mục data/ của cleansight-demo (đổi bằng biến CLEANSIGHT_DATA). Không lên Git.
  data/frames/<id>.json      kết quả + các bước xử lý của một ảnh
  data/frames/<id>.jpg       ảnh gốc (nguyên bytes camera gửi)
  data/frames/<id>.ai.jpg    ảnh AI đã khoanh vùng rác
  data/calibration.json      hiệu chỉnh đang dùng
  data/tiles/z/x/y.png       ô bản đồ nền đã tải (dùng lại khi mất mạng)
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Optional

HERE = Path(__file__).resolve().parent
_ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
_lock = threading.Lock()


def data_dir() -> Path:
    return Path(os.environ.get("CLEANSIGHT_DATA") or (HERE.parent / "data"))


def frames_dir() -> Path:
    return data_dir() / "frames"


def tiles_dir() -> Path:
    return data_dir() / "tiles"


def is_id(x) -> bool:
    return isinstance(x, str) and bool(_ID_RE.match(x))


def new_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def write_json(path: Path, obj) -> None:
    write_bytes(path, json.dumps(obj, ensure_ascii=False).encode("utf-8"))


def read_json(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- ảnh
def save_frame(rec: dict) -> None:
    with _lock:
        write_json(frames_dir() / f"{rec['id']}.json", rec)


def save_image(fid: str, kind: str, data: bytes) -> None:
    write_bytes(frames_dir() / (f"{fid}.jpg" if kind == "original" else f"{fid}.ai.jpg"), data)


def read_image(fid: str, kind: str) -> Optional[bytes]:
    if not is_id(fid) or kind not in ("original", "ai"):
        return None
    try:
        return (frames_dir() / (f"{fid}.jpg" if kind == "original" else f"{fid}.ai.jpg")).read_bytes()
    except OSError:
        return None


def read_frame(fid: str) -> Optional[dict]:
    return read_json(frames_dir() / f"{fid}.json") if is_id(fid) else None


def list_frames(limit: int = 30) -> List[dict]:
    d = frames_dir()
    if not d.is_dir():
        return []
    ids = sorted((p.name[:-5] for p in d.glob("*.json") if is_id(p.name[:-5])), reverse=True)[:limit]
    return [f for f in (read_frame(i) for i in ids) if f]


def latest_camera_frame(ok_only: bool = True) -> Optional[dict]:
    """Ảnh mới nhất do CAMERA gửi (không tính ảnh ban giám khảo tải lên) đã qua bước máy chủ (có ảnh gốc)."""
    for f in list_frames(200):
        if f.get("source") == "camera" and f.get("has_original") and (not ok_only or f.get("status") != "rejected"):
            return f
    return None


# ---------------------------------------------------------------- hiệu chỉnh
def read_calibration() -> Optional[dict]:
    return read_json(data_dir() / "calibration.json")


def write_calibration(cal: Optional[dict]) -> None:
    p = data_dir() / "calibration.json"
    if cal is None:
        try:
            p.unlink()
        except OSError:
            pass
    else:
        write_json(p, cal)
