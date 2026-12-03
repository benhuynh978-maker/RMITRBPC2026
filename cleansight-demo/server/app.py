"""
CleanSight – máy chủ trình diễn (chạy trên laptop, chỉ nghe 127.0.0.1, cổng mặc định 8150).

Chạy:  run.ps1   (hoặc: cd server && python -m uvicorn app:app --host 127.0.0.1 --port 8150)
Mở:    http://127.0.0.1:8150/

API (JSON; lỗi dạng {"ok": false, "error": "<tiếng Việt>"}):
  POST /api/cam/ingest                 camera/cầu nối gửi ảnh: thân = bytes JPEG, header X-Cam-Key = khoá thiết bị,
                                       X-Captured-At (tuỳ chọn) = giờ chụp. Cùng địa chỉ và header với Camera lab cũ.
  GET  /api/state                      trạng thái chung (model AI, hiệu chỉnh, ảnh cuối của camera)
  GET  /api/pipeline                   các ảnh gần nhất cùng trạng thái TỪNG BƯỚC (kể cả ảnh đang xử lý)
  GET  /api/frames, /api/frames/{id}   lịch sử; chi tiết một ảnh kèm vùng rác trên bản đồ (theo hiệu chỉnh hiện tại)
  GET  /api/frames/{id}/image?kind=original|ai
  POST /api/upload                     ban giám khảo gửi một FILE BẤT KỲ qua đúng 4 bước (X-File-Name, X-As-Device: demo|unknown)
  GET  /api/calibration ; DELETE /api/calibration
  POST /api/calibration/preview        xem trước vùng camera thấy (giả định hoặc ArUco chưa lưu)
  POST /api/calibration/assumed        lưu thông số giả định
  POST /api/calibration/aruco/detect   dò bảng trong ảnh mới nhất của camera
  POST /api/calibration/aruco/save     lưu hiệu chỉnh ArUco (vị trí tâm bảng + hướng cạnh +Y)
  GET  /tiles/{z}/{x}/{y}.png          ô bản đồ nền (lấy từ OpenStreetMap France, giữ lại trên đĩa để dùng khi mất mạng)
"""
from __future__ import annotations

import hmac
import math
import os
import secrets
import sys
import threading
import time
import urllib.request
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("YOLO_VERBOSE", "False")
os.environ.setdefault("YOLO_AUTOINSTALL", "False")

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from fastapi import Body, FastAPI, Query, Request  # noqa: E402
from fastapi.concurrency import run_in_threadpool  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, Response  # noqa: E402
from starlette.exceptions import HTTPException as StarletteHTTPException  # noqa: E402

import ai  # noqa: E402
import geo  # noqa: E402
import pipeline  # noqa: E402
import store  # noqa: E402

WEB_DIR = HERE.parent / "web"
TILE_URL = os.environ.get("CLEANSIGHT_TILE_URL") or "https://{s}.tile.openstreetmap.fr/osmfr/{z}/{x}/{y}.png"
USER_AGENT = "CleanSight-demo/1.0 (local tile cache for a school project demo)"
DEFAULT_SIZE = (1920, 1080)        # cỡ ảnh dùng để xem trước hiệu chỉnh khi camera chưa gửi ảnh nào


class ApiError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra


def device_key() -> str:
    return (os.environ.get("CLEANSIGHT_DEVICE_KEY") or "").strip()


@asynccontextmanager
async def lifespan(_app):
    if not device_key():
        print("[CleanSight] CHU Y: chua dat khoa thiet bi (CLEANSIGHT_DEVICE_KEY trong cau_hinh.env): moi anh camera se bi tu choi.", flush=True)
    if os.environ.get("CLEANSIGHT_NO_WARMUP") != "1":
        threading.Thread(target=ai.warm_up, daemon=True).start()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ApiError)
async def _api_error(_r, exc: ApiError):
    return JSONResponse(status_code=exc.status, content={"ok": False, "error": exc.message, **exc.extra})


@app.exception_handler(geo.CalibError)
async def _calib_error(_r, exc: geo.CalibError):
    return JSONResponse(status_code=422, content={"ok": False, "error": str(exc), **exc.extra})


@app.exception_handler(RequestValidationError)
async def _validation(_r, _exc):
    return JSONResponse(status_code=422, content={"ok": False, "error": "Dữ liệu gửi lên không hợp lệ."})


@app.exception_handler(StarletteHTTPException)
async def _http(_r, exc: StarletteHTTPException):
    msg = {404: "Không tìm thấy.", 405: "Không hỗ trợ thao tác này."}.get(exc.status_code, "Yêu cầu không hợp lệ.")
    return JSONResponse(status_code=exc.status_code, content={"ok": False, "error": msg})


@app.middleware("http")
async def _no_cache(request: Request, call_next):
    resp = await call_next(request)
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------- tiện ích
def _num(body: dict, key: str, lo: float, hi: float) -> float:
    v = body.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise ApiError(422, f"Giá trị '{key}' không hợp lệ (cần số từ {lo} đến {hi}).")
    return float(v)


def _cal_public(cal: Optional[dict]) -> Optional[dict]:
    if not cal:
        return None
    keep = ("mode", "created_at", "lat", "lon", "heading_deg", "height_m", "tilt_deg", "fov_deg", "marker_size_mm",
            "side_px_min", "camera_height_m_est", "image_size", "marker_latlon", "azimuth_deg", "frame_id")
    out = {k: cal[k] for k in keep if k in cal}
    w, h = cal.get("image_size") or _frame_size()
    calib, _ = geo.calib_for_frame(cal, w, h)
    if calib is not None:
        out.update(geo.footprint(calib, w, h))
    if cal["mode"] == "aruco":
        out["board"] = geo.board_ring(cal)
    return out


def _frame_size():
    f = store.latest_camera_frame()
    return (f["width"], f["height"]) if f and f.get("width") else DEFAULT_SIZE


def _frame_public(rec: dict, with_map: bool = True) -> dict:
    out = {k: v for k, v in rec.items() if k != "regions_px"}
    out["n_regions"] = len(rec.get("regions_px") or [])
    if with_map and rec.get("regions_px") is not None:
        cal = store.read_calibration()
        calib, why = geo.calib_for_frame(cal, rec["width"], rec["height"])
        if rec.get("source") == "upload":
            out["map"] = {"placed": False, "reason": pipeline.UPLOAD_MAP_NOTE}
        elif calib is None:
            out["map"] = {"placed": False, "reason": why}
        else:
            regions, dropped_board = rec["regions_px"], []
            paper = None if rec.get("paper_excluded") else geo.paper_pixels(cal, rec["width"], rec["height"])
            if paper is not None:    # ảnh xử lý TRƯỚC khi hiệu chỉnh ArUco: bỏ vùng nằm trên tờ bảng (AI hay khoanh nhầm tờ bảng)
                poly = np.asarray(paper, dtype=np.float32).reshape(-1, 1, 2)
                keep = []
                for r in regions:
                    (dropped_board if cv2.pointPolygonTest(poly, tuple(map(float, r["center_px"])), False) >= 0 else keep).append(r)
                regions = keep
            m = geo.map_regions(regions, calib, rec["width"], rec["height"])
            out["map"] = {"placed": True, "mode": cal["mode"], "board_regions_dropped": [r["num"] for r in dropped_board], **m}
    return out


# ---------------------------------------------------------------- camera gửi ảnh
async def _read_capped(request: Request, cap: int) -> tuple:
    chunks, total, over = [], 0, False
    async for c in request.stream():
        total += len(c)
        if total > cap:
            over = True
            continue                       # đọc hết để camera nhận được phản hồi, nhưng không giữ phần thừa
        chunks.append(c)
    return b"".join(chunks), total, over


@app.post("/api/cam/ingest")
async def cam_ingest(request: Request):
    given = request.headers.get("x-cam-key", "")
    key_ok = bool(device_key()) and hmac.compare_digest(given.encode(), device_key().encode())
    raw, total, over = await _read_capped(request, pipeline.MAX_BYTES)
    cap_at = (request.headers.get("x-captured-at") or "").strip()[:40] or None
    rec = await run_in_threadpool(pipeline.process, raw, key_ok=key_ok, source="camera", captured_at=cap_at,
                                  too_big=over, total_bytes=total)
    code = 200 if rec["status"] in ("ok", "too_dark") else (401 if not key_ok else 422)
    return JSONResponse(status_code=code, content={"ok": rec["status"] == "ok", "id": rec["id"], "status": rec["status"],
                                                   "reason": rec.get("reason"), "regions": len(rec.get("regions_px") or []),
                                                   "waste_pct": rec.get("waste_pct"), "level": rec.get("level_label")})


MAX_UPLOAD_READ = 64 * 1024 * 1024     # đọc tối đa 64 MB rồi dừng (file lớn hơn 5 MB vẫn bị từ chối ở bước 2 như mọi ảnh)


@app.post("/api/upload")
async def upload(request: Request):
    """
    Ban giám khảo gửi MỘT FILE BẤT KỲ (thân yêu cầu = nguyên bytes của file) qua đúng 4 bước như ảnh camera.
    Header: X-File-Name (tên file, đã mã hoá URL), X-As-Device: "demo" (trang trình diễn, được máy chủ cấp quyền)
    hoặc "unknown" (giả làm thiết bị lạ không có khoá -> bị từ chối ở bước 2).
    """
    from urllib.parse import unquote
    name = unquote(request.headers.get("x-file-name", "") or "")[:120] or "không tên"
    name = "".join(ch for ch in name if ch.isprintable())
    unknown = request.headers.get("x-as-device", "demo") == "unknown"
    chunks, total, over = [], 0, False
    async for c in request.stream():
        total += len(c)
        if total > pipeline.MAX_BYTES:
            over = True
            if total > MAX_UPLOAD_READ:
                break
            continue
        chunks.append(c)
    rec = await run_in_threadpool(
        pipeline.process, b"".join(chunks), key_ok=not unknown, source="upload", file_name=name, too_big=over, total_bytes=total,
        key_text="thiết bị lạ, không có khoá" if unknown else "trang trình diễn (được máy chủ cấp quyền)")
    return {"ok": True, "id": rec["id"], "status": rec["status"], "reason": rec.get("reason")}


# ---------------------------------------------------------------- đọc
@app.get("/api/state")
def api_state():
    f = store.latest_camera_frame(ok_only=False)
    v = store.latest_camera_frame(ok_only=True)
    return {"ok": True, "ai": ai.status(), "device_key_set": bool(device_key()),
            "calibration": _cal_public(store.read_calibration()),
            "last_camera_frame": None if not f else {"id": f["id"], "received_at": f["received_at"], "status": f["status"]},
            "latest_valid_frame": None if not v else {"id": v["id"], "received_at": v["received_at"], "width": v.get("width"), "height": v.get("height")},
            "now": datetime.now().isoformat(timespec="seconds"), "frame_size": list(_frame_size())}


@app.get("/api/pipeline")
def api_pipeline():
    lv = pipeline.live(8)
    for f in lv["frames"]:                     # bỏ đa giác pixel (nặng) khỏi lượt hỏi 0,7 giây/lần
        f["n_regions"] = len(f.pop("regions_px", None) or [])
    return {"ok": True, **lv}


@app.get("/api/frames")
def api_frames(limit: int = Query(30, ge=1, le=200)):
    return {"ok": True, "frames": [_frame_public(f, with_map=False) for f in store.list_frames(limit)]}


@app.get("/api/frames/{fid}")
def api_frame(fid: str):
    rec = store.read_frame(fid)
    if not rec:
        raise ApiError(404, "Không tìm thấy ảnh này.")
    return {"ok": True, "frame": _frame_public(rec)}


@app.get("/api/frames/{fid}/image")
def api_frame_image(fid: str, kind: str = Query("original")):
    data = store.read_image(fid, kind)
    if data is None:
        raise ApiError(404, "Không có ảnh.")
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


# ---------------------------------------------------------------- hiệu chỉnh
_pending: dict = {}


def _assumed_params(body: dict) -> dict:
    return {"lat": _num(body, "lat", -85, 85), "lon": _num(body, "lon", -180, 180), "heading_deg": _num(body, "heading_deg", -720, 720) % 360,
            "height_m": _num(body, "height_m", 0.2, 30), "tilt_deg": _num(body, "tilt_deg", 5, 89), "fov_deg": _num(body, "fov_deg", 20, 160)}


def _aruco_cal(body: dict) -> dict:
    p = _pending.get(body.get("pending_id"))
    if not p:
        raise ApiError(404, "Kết quả dò bảng đã hết hạn. Hãy dò lại.")
    return {"mode": "aruco", **{k: p[k] for k in ("R", "t", "camera_matrix", "image_size", "side_px_min", "camera_height_m_est",
                                                   "fov_deg", "marker_size_mm", "frame_id")},
            "marker_latlon": [_num(body, "lat", -85, 85), _num(body, "lon", -180, 180)], "azimuth_deg": _num(body, "heading_deg", -720, 720) % 360}


@app.get("/api/calibration")
def api_calibration():
    return {"ok": True, "calibration": _cal_public(store.read_calibration())}


@app.delete("/api/calibration")
def api_calibration_reset():
    store.write_calibration(None)
    return {"ok": True}


@app.post("/api/calibration/preview")
def api_calibration_preview(body: dict = Body(...)):
    if body.get("mode") == "assumed":
        cal = {"mode": "assumed", **_assumed_params(body)}
    elif body.get("mode") == "aruco":
        cal = _aruco_cal(body)
    else:
        raise ApiError(422, "Chế độ hiệu chỉnh không hợp lệ.")
    return {"ok": True, "preview": _cal_public(cal)}


@app.post("/api/calibration/assumed")
def api_calibration_assumed(body: dict = Body(...)):
    cal = {"mode": "assumed", **_assumed_params(body), "created_at": datetime.now().isoformat(timespec="seconds")}
    store.write_calibration(cal)
    return {"ok": True, "calibration": _cal_public(cal)}


@app.post("/api/calibration/aruco/detect")
def api_aruco_detect(body: dict = Body(default={})):
    size = _num(body, "marker_size_mm", 50, 3000) if "marker_size_mm" in body else 250.0
    fov = _num(body, "fov_deg", 20, 160) if "fov_deg" in body else 66.0
    f = store.read_frame(body["frame_id"]) if body.get("frame_id") else store.latest_camera_frame()
    if not f or not f.get("has_original"):
        raise ApiError(409, "Chưa có ảnh nào từ camera. Hãy để camera gửi một ảnh có tờ bảng trong khung hình.")
    raw = store.read_image(f["id"], "original")
    bgr = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    res = geo.detect_board(bgr, size, fov)
    pid = secrets.token_hex(8)
    _pending.clear()
    _pending[pid] = {**res, "frame_id": f["id"]}
    out = {k: v for k, v in res.items() if k not in ("R", "t", "camera_matrix")}
    return {"ok": True, "pending_id": pid, "frame_id": f["id"], **out}


@app.post("/api/calibration/aruco/save")
def api_aruco_save(body: dict = Body(...)):
    cal = _aruco_cal(body) | {"created_at": datetime.now().isoformat(timespec="seconds")}
    store.write_calibration(cal)
    return {"ok": True, "calibration": _cal_public(cal)}


# ---------------------------------------------------------------- bản đồ nền (bộ đệm)
_tile_lock = threading.Lock()


@app.get("/tiles/{z}/{x}/{y}.png")
def tile(z: int, x: int, y: int):
    if not (0 <= z <= 20 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise ApiError(404, "Ô bản đồ không hợp lệ.")
    p = store.tiles_dir() / str(z) / str(x) / f"{y}.png"
    if not p.is_file():
        url = TILE_URL.replace("{s}", "abc"[(x + y) % 3]).replace("{z}", str(z)).replace("{x}", str(x)).replace("{y}", str(y))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=8) as r:
                data = r.read()
            if len(data) < 100:
                raise OSError("tile rỗng")
            with _tile_lock:
                store.write_bytes(p, data)
        except Exception:  # noqa: BLE001
            raise ApiError(404, "Không tải được ô bản đồ (mất mạng?).") from None
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


# ---------------------------------------------------------------- trang
def _static(rel: str):
    p = (WEB_DIR / rel).resolve()
    if not str(p).startswith(str(WEB_DIR.resolve())) or not p.is_file():
        raise ApiError(404, "Không tìm thấy.")
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


@app.get("/")
def index():
    return _static("index.html")


@app.get("/web/{path:path}")
def web(path: str):
    return _static(path)
