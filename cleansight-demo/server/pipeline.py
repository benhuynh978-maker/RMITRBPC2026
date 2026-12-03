"""
Luồng xử lý MỘT ảnh, đúng 4 bước của Hình 4 trong sổ tay kỹ thuật:

  1. Camera gửi ảnh        (nhận ảnh, dung lượng, giờ chụp camera gửi kèm nếu có)
  2. Máy chủ kiểm tra, lưu  (thiết bị có khoá đúng, dung lượng <= 5 MB, đúng JPEG đọc được, lưu ảnh gốc)
  3. AI phân tích          (ảnh đủ sáng, nhận diện + khoanh vùng rác, % rác, mức rác, độ tin cậy)
  4. Cập nhật bản đồ       (chiếu vùng rác xuống mặt đất theo hiệu chỉnh: vị trí, diện tích m²)

Mỗi bước được ghi lại NGAY KHI XẢY RA (giờ bắt đầu/kết thúc, các mục kiểm tra, kết quả) vào bộ nhớ dùng chung, để trang
trình diễn thấy từng bước sáng lên theo thời gian thật; xong thì ghi ra đĩa. Ảnh bị từ chối cũng được ghi, kèm lý do.
"""
from __future__ import annotations

import copy
import io
import threading
import time
from collections import OrderedDict
from datetime import datetime
from typing import Optional

import cv2
import numpy as np
from PIL import Image, UnidentifiedImageError

import ai
import geo
import store

MAX_BYTES = 5 * 1024 * 1024          # sổ tay kỹ thuật, bước 2: "không quá 5MB"
MAX_PIXELS = 24_000_000
MIN_SIDE_PX = 64
# Mức rác theo % diện tích ảnh có rác, cùng ngưỡng mức rác của backend hệ thống (medium >= 5 %, high >= 10 %).
LEVELS = ((10.0, "cao", "Cao"), (5.0, "tb", "Trung bình"), (0.0, "thap", "Thấp"))
UPLOAD_MAP_NOTE = "Ảnh tải lên không chụp từ camera đã hiệu chỉnh: không biết vị trí chụp nên không đặt lên bản đồ."
STEP_TITLES = ("Camera gửi ảnh", "Máy chủ kiểm tra & lưu", "AI phân tích", "Cập nhật bản đồ")
SOURCE_LABEL = {"camera": "Camera IMOU", "upload": "Ảnh ban giám khảo tải lên"}

_live: "OrderedDict[str, dict]" = OrderedDict()
_live_lock = threading.Lock()
_seq = {"n": 0}
_proc_lock = threading.Lock()


def vn(x: float, nd: int) -> str:
    """Số kiểu Việt Nam (dấu phẩy thập phân), làm tròn như trang web."""
    return f"{x:.{nd}f}".replace(".", ",")


def area_txt(m2: float) -> str:
    """Diện tích: m² 4 chữ số; vùng nhỏ (< 0,1 m²) ghi thêm cm² cho dễ hình dung."""
    return f"{vn(m2, 4)} m²" + (f" ({m2 * 10000:.0f} cm²)" if m2 < 0.1 else "")


def level_of(pct: float, n_inst: int):
    if n_inst == 0:
        return "none", "Không phát hiện"
    for th, key, label in LEVELS:
        if pct >= th:
            return key, label
    return "thap", "Thấp"


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def _publish(rec: dict) -> None:
    with _live_lock:
        _seq["n"] += 1
        rec["seq"] = _seq["n"]
        _live[rec["id"]] = copy.deepcopy(rec)
        _live.move_to_end(rec["id"])
        while len(_live) > 20:
            _live.popitem(last=False)


def live(n: int = 8) -> dict:
    with _live_lock:
        recs = list(_live.values())[-n:]
        return {"seq": _seq["n"], "frames": copy.deepcopy(recs)}


def _start(rec: dict, i: int) -> None:
    rec["steps"][i].update(status="running", started=_now_iso())
    _publish(rec)


def _end(rec: dict, i: int, status: str, note: Optional[str] = None) -> None:
    rec["steps"][i].update(status=status, ended=_now_iso(), note=note)
    _publish(rec)


def _item(rec: dict, i: int, label: str, value, ok: Optional[bool] = None) -> None:
    rec["steps"][i]["items"].append({"label": label, "value": value, "ok": ok})


def _skip_rest(rec: dict, frm: int, why: str) -> None:
    for j in range(frm, 4):
        rec["steps"][j].update(status="skip", note=why)


def process(raw: bytes, *, key_ok: bool, source: str = "camera", captured_at: Optional[str] = None,
            file_name: Optional[str] = None, too_big: bool = False, total_bytes: Optional[int] = None,
            key_text: Optional[str] = None) -> dict:
    """Chạy cả 4 bước cho một ảnh. Trả bản ghi cuối cùng (cũng được ghi ra đĩa)."""
    t0 = time.perf_counter()
    rec = {
        "id": store.new_id(), "source": source, "file_name": file_name, "received_at": _now_iso(),
        "captured_at": captured_at, "bytes": total_bytes or len(raw), "status": "processing", "reason": None,
        "has_original": False, "has_ai": False,
        "steps": [{"n": i + 1, "title": t, "status": "waiting", "items": [], "note": None, "started": None, "ended": None}
                  for i, t in enumerate(STEP_TITLES)],
    }
    # ---- 1. camera gửi ảnh
    _start(rec, 0)
    _item(rec, 0, "Nguồn", SOURCE_LABEL.get(source, source))
    if file_name:
        _item(rec, 0, "Tên file", file_name)
    nb = rec["bytes"]
    _item(rec, 0, "Dung lượng ảnh", f"{nb / 1024:.0f} KB" if nb < 1024 * 1024 else f"{nb / 1048576:.2f} MB")
    if source == "camera":
        _item(rec, 0, "Giờ camera chụp", captured_at or "camera không gửi kèm")
    _item(rec, 0, "Giờ máy chủ nhận", rec["received_at"][11:19])
    _end(rec, 0, "ok")

    with _proc_lock:
        return _process_locked(rec, raw, key_ok, too_big, t0, key_text)


def _reject(rec: dict, reason: str, t0: float) -> dict:
    _end(rec, 1, "fail", reason)
    rec.update(status="rejected", reason=reason)
    _skip_rest(rec, 2, "Ảnh bị máy chủ từ chối ở bước 2.")
    rec["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    store.save_frame(rec)
    _publish(rec)
    return rec


def _process_locked(rec: dict, raw: bytes, key_ok: bool, too_big: bool, t0: float, key_text: Optional[str] = None) -> dict:
    # ---- 2. máy chủ kiểm tra và lưu
    _start(rec, 1)
    _item(rec, 1, "Thiết bị có quyền gửi (khoá thiết bị)", key_text or ("hợp lệ" if key_ok else "sai hoặc thiếu khoá"), key_ok)
    if not key_ok:
        return _reject(rec, "Thiết bị không có quyền gửi ảnh (sai khoá thiết bị).", t0)
    size_ok = (not too_big) and len(raw) <= MAX_BYTES
    _item(rec, 1, "Dung lượng ≤ 5 MB", "đạt" if size_ok else "vượt 5 MB", size_ok)
    if not size_ok:
        return _reject(rec, "Ảnh lớn hơn 5 MB.", t0)
    fmt_ok, bgr, why = False, None, "không phải JPEG"
    if raw[:3] == b"\xff\xd8\xff":
        try:
            im = Image.open(io.BytesIO(raw))
            fmt, (w0, h0) = im.format, im.size
            if fmt == "JPEG" and w0 * h0 <= MAX_PIXELS and min(w0, h0) >= MIN_SIDE_PX:
                bgr = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
                fmt_ok, why = bgr is not None, "ảnh JPEG hỏng"
            else:
                why = "kích thước ảnh không hợp lệ" if fmt == "JPEG" else "không phải JPEG"
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
            why = "ảnh hỏng, không đọc được"
    _item(rec, 1, "Định dạng JPEG, đọc được", "đạt" if fmt_ok else why, fmt_ok)
    if not fmt_ok:
        return _reject(rec, f"Ảnh không hợp lệ: {why}.", t0)
    h, w = bgr.shape[:2]
    store.save_image(rec["id"], "original", raw)
    rec.update(has_original=True, width=int(w), height=int(h))
    _item(rec, 1, "Lưu ảnh gốc", f"đã lưu ({w}×{h})", True)
    _end(rec, 1, "ok")

    # ---- 3. AI phân tích
    _start(rec, 2)
    b = ai.brightness(bgr)
    bright_ok = b >= ai.MIN_BRIGHTNESS
    _item(rec, 2, "Chất lượng ảnh (độ sáng)", f"{b:.0f} / tối thiểu {ai.MIN_BRIGHTNESS:.0f}", bright_ok)
    rec["brightness"] = round(b, 1)
    if not bright_ok:
        _end(rec, 2, "fail", "Ảnh quá tối: không chạy AI (loại ảnh không dùng được).")
        rec.update(status="too_dark", reason="Ảnh quá tối, AI không phân tích.")
        _skip_rest(rec, 3, "Ảnh bị loại ở bước AI.")
        rec["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        store.save_frame(rec)
        _publish(rec)
        return rec
    cal = store.read_calibration()
    try:
        t1 = time.perf_counter()
        union, inst = ai.detect(bgr)
        infer_ms = (time.perf_counter() - t1) * 1000
    except Exception as exc:  # noqa: BLE001
        _end(rec, 2, "fail", f"AI lỗi: {type(exc).__name__}")
        rec.update(status="error", reason="AI không chạy được.")
        _skip_rest(rec, 3, "AI lỗi.")
        store.save_frame(rec)
        _publish(rec)
        return rec
    paper = geo.paper_pixels(cal, w, h) if rec["source"] == "camera" else None
    if paper is not None:        # chế độ ArUco: bỏ phần tờ bảng (model hay khoanh nhầm tờ bảng thành rác)
        pm_ = np.zeros((h, w), np.uint8)
        cv2.fillPoly(pm_, [np.round(paper).astype(np.int32).reshape(-1, 1, 2)], 1)
        union = union & (pm_ == 0)
    regions = geo.pixel_regions(union)
    pct = round(float(union.sum()) / (w * h) * 100.0, 2)
    lvl_key, lvl_label = level_of(pct, len(inst))
    confs = [i["conf"] for i in inst]
    mean_conf = round(float(np.mean(confs)), 3) if confs else None
    annotated = ai.annotate(bgr, union, inst, [(r["num"], r["center_px"]) for r in regions], paper)
    store.save_image(rec["id"], "ai", cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes())
    rec.update(has_ai=True, regions_px=regions, n_instances=len(inst), waste_pct=pct, level=lvl_key, level_label=lvl_label,
               mean_conf=mean_conf, inference_ms=round(infer_ms, 1), paper_excluded=paper is not None)
    _item(rec, 2, "Vật thể rác nhận diện", len(inst), None)
    _item(rec, 2, "Vùng rác (đã khoanh, đánh số)", len(regions), None)
    _item(rec, 2, "Tỉ lệ rác trong ảnh", f"{vn(pct, 2)} %", None)
    _item(rec, 2, "Mức rác", lvl_label, None)
    _item(rec, 2, "Độ tin cậy trung bình", "—" if mean_conf is None else vn(mean_conf, 2), None)
    _item(rec, 2, "Thời gian chạy AI", f"{vn(infer_ms / 1000, 1)} s", None)
    _end(rec, 2, "ok", None if inst else "AI không thấy rác (AI còn bỏ sót, không có nghĩa chắc chắn sạch).")

    # ---- 4. cập nhật bản đồ
    _start(rec, 3)
    calib, why = geo.calib_for_frame(cal, w, h)
    if rec["source"] == "upload":     # chỉ ảnh của camera đã hiệu chỉnh mới có vị trí thật trên mặt đất
        calib, why = None, "ảnh không phải từ camera đã hiệu chỉnh"
        _item(rec, 3, "Nguồn ảnh", why, False)
        _end(rec, 3, "wait", UPLOAD_MAP_NOTE)
        rec["status"] = "ok"
    elif calib is None:
        _item(rec, 3, "Hiệu chỉnh", why, False)
        _end(rec, 3, "wait", "Ảnh đã phân tích; sẽ hiện trên bản đồ khi hiệu chỉnh xong." if not cal
             else "Ảnh đã phân tích nhưng khác cỡ ảnh lúc hiệu chỉnh: chưa đặt lên bản đồ.")
        rec["status"] = "ok"
    else:
        m = geo.map_regions(regions, calib, w, h)
        _item(rec, 3, "Chế độ hiệu chỉnh", "Bảng ArUco" if cal["mode"] == "aruco" else "Thông số giả định", None)
        _item(rec, 3, "Vùng rác đặt lên bản đồ", len(m["regions"]), None)
        _item(rec, 3, "Tổng diện tích rác", area_txt(m["total_m2"]), None)
        _item(rec, 3, "Bản đồ cập nhật lúc", _now_iso()[11:19], True)
        _end(rec, 3, "ok")
        rec["status"] = "ok"
    rec["total_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    store.save_frame(rec)
    _publish(rec)
    return rec
