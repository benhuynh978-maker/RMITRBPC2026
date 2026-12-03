"""
AI nhận diện rác (YOLO26s-seg, model `baseline_v1_rev2`, lớp 0 = Trash) cho bản trình diễn.

Cấu hình chạy model và công thức lấy từ hệ thống (ssc-v2/inference/analysis.py), chỉ giữ phần RÁC:
  - predict: imgsz 1024, conf 0.25, retina_masks, mask > 0.5
  - % rác = diện tích hợp (union) các mask Trash / diện tích ảnh × 100
  - cổng chất lượng ảnh: độ sáng trung bình ảnh xám < 40 -> ảnh quá tối, KHÔNG chạy model
Không có phần cống / ngập (báo cáo đã bỏ tính năng đó, mục 5.3).
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
MODEL_PATH = Path(os.environ.get("CLEANSIGHT_MODEL") or (HERE.parent / "model" / "best.pt"))
PREDICT_IMGSZ = 1024
DETECT_CONF = 0.25
MASK_THRESHOLD = 0.5
TRASH_CLASS = 0
MIN_BRIGHTNESS = 40.0

_model = None
_lock = threading.Lock()
_state = {"ready": False, "error": None}


def status() -> dict:
    return dict(_state)


def _get_model():
    global _model
    if _model is None:
        if not MODEL_PATH.is_file():
            raise RuntimeError(f"Không thấy file model: {MODEL_PATH}")
        from ultralytics import YOLO
        _model = YOLO(str(MODEL_PATH))
    return _model


def warm_up() -> None:
    """Nạp model và chạy thử một ảnh đen (gọi trong luồng nền khi khởi động)."""
    try:
        detect(np.zeros((480, 640, 3), dtype=np.uint8))
        _state.update(ready=True, error=None)
    except Exception as exc:  # noqa: BLE001
        _state.update(ready=False, error=f"{type(exc).__name__}: {exc}")


def brightness(bgr: np.ndarray) -> float:
    return float(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).mean())


def detect(bgr: np.ndarray) -> Tuple[np.ndarray, List[dict]]:
    """Trả (mask hợp các vùng rác (H,W) bool, danh sách instance {conf, box})."""
    h, w = bgr.shape[:2]
    with _lock:
        r = _get_model().predict(source=bgr, imgsz=PREDICT_IMGSZ, conf=DETECT_CONF, retina_masks=True, verbose=False)[0]
    union = np.zeros((h, w), dtype=bool)
    inst: List[dict] = []
    if r.masks is not None and r.boxes is not None and len(r.boxes) > 0:
        masks = r.masks.data.cpu().numpy()
        classes = r.boxes.cls.cpu().numpy().astype(int)
        confs = r.boxes.conf.cpu().numpy()
        boxes = r.boxes.xyxy.cpu().numpy()
        for i in range(masks.shape[0]):
            if int(classes[i]) != TRASH_CLASS:
                continue
            m = masks[i] > MASK_THRESHOLD
            if m.shape != (h, w):
                m = cv2.resize(m.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0
            union |= m
            inst.append({"conf": float(confs[i]), "box": [float(v) for v in boxes[i]]})
    return union, inst


def annotate(bgr: np.ndarray, union: np.ndarray, instances: List[dict], numbered: List[Tuple[int, Tuple[float, float]]],
             excluded_px: Optional[np.ndarray] = None) -> np.ndarray:
    """Ảnh AI: tô đỏ vùng rác, viền, độ tin cậy từng vật, SỐ VÙNG (khớp số trên bản đồ); viền xanh tờ bảng nếu đã loại."""
    out = bgr.copy()
    h, w = out.shape[:2]
    th = max(2, round(max(h, w) / 500))
    if union.any():
        layer = out.copy()
        layer[union] = (40, 40, 230)
        out = cv2.addWeighted(layer, 0.45, out, 0.55, 0)
        cnts, _ = cv2.findContours(union.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(out, cnts, -1, (20, 20, 200), th, cv2.LINE_AA)
    fs = max(0.5, max(h, w) / 1600)
    for it in instances:
        x1, y1, _x2, _y2 = (int(v) for v in it["box"])
        label = f"rac {it['conf']:.2f}"
        (tw, tht), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, fs * 0.8, max(1, th - 1))
        y = max(tht + 4, y1 - 4)
        cv2.rectangle(out, (x1, y - tht - 4), (x1 + tw + 6, y + 3), (20, 20, 200), -1)
        cv2.putText(out, label, (x1 + 3, y), cv2.FONT_HERSHEY_SIMPLEX, fs * 0.8, (255, 255, 255), max(1, th - 1), cv2.LINE_AA)
    r = int(14 * fs + 6)
    for num, (cx, cy) in numbered:
        c = (int(cx), int(cy))
        cv2.circle(out, c, r, (255, 255, 255), -1, cv2.LINE_AA)
        cv2.circle(out, c, r, (20, 20, 200), th, cv2.LINE_AA)
        t = str(num)
        (tw, tht), _ = cv2.getTextSize(t, cv2.FONT_HERSHEY_SIMPLEX, fs, th)
        cv2.putText(out, t, (c[0] - tw // 2, c[1] + tht // 2), cv2.FONT_HERSHEY_SIMPLEX, fs, (20, 20, 200), th, cv2.LINE_AA)
    if excluded_px is not None:
        cv2.polylines(out, [np.round(excluded_px).astype(np.int32).reshape(-1, 1, 2)], True, (0, 190, 0), th, cv2.LINE_AA)
    return out
