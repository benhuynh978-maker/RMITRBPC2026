"""
Hiệu chỉnh camera và chiếu vùng rác từ ảnh xuống bản đồ.

Hai chế độ hiệu chỉnh:
  - "aruco":   dò bảng ArUco trong một khung hình của camera (solvePnP) -> vị trí + góc nhìn thật của camera.
               Bạn đặt vị trí tâm bảng trên bản đồ và hướng cạnh +Y của bảng.
  - "assumed": THÔNG SỐ GIẢ ĐỊNH, không cần bảng: vị trí camera trên bản đồ, hướng nhìn, độ cao, góc chúc xuống, góc nhìn ống kính.
               Dựng camera lý tưởng từ các số đó. Nhanh nhưng vị trí/diện tích chỉ là ước lượng (sai bao nhiêu tuỳ số nhập).

Phép chiếu, diện tích, vùng camera thấy dùng NGUYÊN các module đã kiểm chứng của exp02 (thư mục lib/, bản chép):
project_mask, camera_model, calibrate_aruco, calib_quality.
"""
from __future__ import annotations

import math
import sys
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

HERE = Path(__file__).resolve().parent
if str(HERE / "lib") not in sys.path:
    sys.path.insert(0, str(HERE / "lib"))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import calib_quality  # noqa: E402
import calibrate_aruco  # noqa: E402
import camera_model  # noqa: E402
import config  # noqa: E402
import imaging  # noqa: E402
import project_mask as pm  # noqa: E402

MIN_AREA_PX_FLOOR = 20.0
MIN_AREA_FRAC = 0.00003
EPS_FRAC_PERIMETER = 0.002
MAX_REGIONS = 60
FOOTPRINT_RANGE_M = 15.0
ASPECT_TOLERANCE = 0.01


class CalibError(Exception):
    """Lỗi hiệu chỉnh; str(exc) là câu tiếng Việt cho người dùng."""

    def __init__(self, message: str, **extra):
        super().__init__(message)
        self.extra = extra


# ---------------------------------------------------------------- dựng hiệu chỉnh
def assumed_calib(p: dict, w: int, h: int) -> dict:
    """
    Camera lý tưởng từ thông số giả định. Hệ toạ độ: gốc = chân camera trên mặt đất, +Y = hướng nhìn (heading),
    +X = bên phải, +Z = lên trời. Camera ở (0, 0, height), nhìn theo +Y, chúc xuống `tilt` độ so với phương ngang.
    """
    tilt = math.radians(float(p["tilt_deg"]))
    x_cam = np.array([1.0, 0.0, 0.0])                                # phải
    z_cam = np.array([0.0, math.cos(tilt), -math.sin(tilt)])        # hướng nhìn
    y_cam = np.cross(z_cam, x_cam)                                   # xuống dưới trong ảnh
    R = np.stack([x_cam, y_cam, z_cam])                              # thế giới -> camera
    C = np.array([0.0, 0.0, float(p["height_m"])])
    t = -R @ C
    K = camera_model.build_camera_matrix(int(w), int(h), float(p["fov_deg"]))
    return {"camera_id": "DEMO", "R": R.tolist(), "t": t.tolist(), "camera_matrix": np.asarray(K).tolist(),
            "image_size": [int(w), int(h)], "marker_latlon": [float(p["lat"]), float(p["lon"])],
            "azimuth_deg": float(p["heading_deg"]) % 360.0}


def calib_for_frame(cal: Optional[dict], w: int, h: int) -> Tuple[Optional[dict], Optional[str]]:
    """Hiệu chỉnh dùng cho một ảnh cỡ w×h. Trả (calib | None, lý do nếu không dùng được)."""
    if not cal:
        return None, "Chưa hiệu chỉnh."
    if cal["mode"] == "assumed":
        return assumed_calib(cal, w, h), None
    cw, ch = cal["image_size"]
    if abs((w / h) / (cw / ch) - 1.0) > ASPECT_TOLERANCE:
        return None, f"Ảnh {w}×{h} khác tỉ lệ ảnh lúc hiệu chỉnh ({cw}×{ch}): hãy hiệu chỉnh lại bằng ảnh của camera này."
    return {k: cal[k] for k in ("R", "t", "camera_matrix", "image_size", "marker_latlon", "azimuth_deg")} | {"camera_id": "DEMO"}, None


def detect_board(bgr: np.ndarray, marker_size_mm: float, fov_deg: float) -> dict:
    """Dò bảng ArUco (DICT_4X4_50, id 0) trong ảnh, giải vị trí camera. Lỗi -> CalibError tiếng Việt."""
    h, w = bgr.shape[:2]
    ok, buf = cv2.imencode(".png", bgr)
    with tempfile.TemporaryDirectory(prefix="cleansight_calib_") as td:
        path = Path(td) / "frame.png"
        path.write_bytes(buf.tobytes())
        try:
            res = calibrate_aruco.detect_and_solve_pnp(path, config.MARKER_ID, marker_size_mm, diagonal_fov_deg=fov_deg)
        except RuntimeError as exc:
            msg = str(exc)
            if "Không tìm thấy marker" in msg:
                raise CalibError("Không thấy bảng ArUco trong ảnh. Đặt trọn tờ bảng trong khung hình camera, không bị che, không chói.") from None
            if "không có id" in msg:
                raise CalibError("Có mã ArUco nhưng không phải bảng hiệu chỉnh (cần ID 0 của DICT_4X4_50).") from None
            raise CalibError("Không giải được vị trí camera từ bảng. Thử lại với ảnh rõ hơn.") from None
    q = res["quality"]
    side = float(q["marker_side_px_min"])
    overlay = imaging.encode_jpg_b64(imaging.draw_overlay(bgr, res["R"], res["t"], res["camera_matrix"], marker_size_mm / 1000.0))
    if calib_quality.is_too_small(side):
        raise CalibError(f"Bảng quá nhỏ trong ảnh: cạnh ngắn nhất {math.floor(side * 10) / 10:.1f} px, cần ≥ {calib_quality.MIN_SIDE_PX:.0f} px. "
                         f"Đưa bảng lại gần camera hoặc dùng bảng lớn hơn.", side_px_min=round(side, 1), overlay_jpg_b64=overlay)
    return {
        "R": np.asarray(res["R"]).tolist(), "t": np.asarray(res["t"]).reshape(3).tolist(),
        "camera_matrix": np.asarray(res["camera_matrix"]).tolist(), "image_size": [int(w), int(h)],
        "side_px_min": round(side, 1), "camera_height_m_est": None if q.get("camera_height_m_est") is None else round(float(q["camera_height_m_est"]), 2),
        "reproj_error_px": round(float(res["reproj_error_rms_px"]), 3), "fov_deg": float(fov_deg), "marker_size_mm": float(marker_size_mm),
        "overlay_jpg_b64": overlay,
    }


def paper_polygon_m(marker_size_mm: float) -> np.ndarray:
    """Tờ giấy in bảng (khổ A3, bảng ở trên, chữ in bên dưới) trong hệ bảng, có dư 2 cm (như công cụ khảo sát exp03)."""
    s = marker_size_mm / 1000.0
    hw, top, bot = s / 2 + 0.045, s / 2 + 0.055, -(s / 2 + 0.17)
    return np.array([[-hw, top], [hw, top], [hw, bot], [-hw, bot]], dtype=np.float64)


def paper_pixels(cal: dict, w: int, h: int) -> Optional[np.ndarray]:
    """Đa giác tờ bảng trên ảnh w×h (chỉ chế độ ArUco)."""
    if not cal or cal.get("mode") != "aruco":
        return None
    calib, _ = calib_for_frame(cal, w, h)
    if calib is None:
        return None
    K = pm._scaled_camera_matrix(calib, (w, h))
    pts = np.zeros((4, 3))
    pts[:, :2] = paper_polygon_m(cal["marker_size_mm"])
    rvec, _ = cv2.Rodrigues(np.asarray(calib["R"], dtype=np.float64))
    px, _ = cv2.projectPoints(pts, rvec, np.asarray(calib["t"], dtype=np.float64).reshape(3, 1), K, np.zeros((5, 1)))
    return px.reshape(-1, 2)


# ---------------------------------------------------------------- vùng trên ảnh -> bản đồ
def pixel_regions(mask: np.ndarray) -> List[dict]:
    """Mask -> các vùng liên thông theo BIÊN PIXEL (chính xác), bỏ nhiễu rất nhỏ, sắp theo diện tích giảm dần, đánh số 1..n."""
    h, w = mask.shape
    polys = pm.mask_to_pixel_boundary_polygons(np.asarray(mask) > 0)
    min_area = max(MIN_AREA_PX_FLOOR, MIN_AREA_FRAC * h * w)
    out = []
    for p in polys:
        if abs(pm._ring_area(p["outer"])) < min_area:
            continue
        outer = np.asarray(p["outer"], dtype=np.float64)
        out.append({"area_px": int(p["area_px"]), "outer": outer.round(1).tolist(),
                    "holes": [np.asarray(hh).round(1).tolist() for hh in p["holes"]],
                    "center_px": [float(outer[:, 0].mean()), float(outer[:, 1].mean())]})
    out.sort(key=lambda r: -r["area_px"])
    out = out[:MAX_REGIONS]
    for i, r in enumerate(out, 1):
        r["num"] = i
    return out


def _simplify(ring: np.ndarray) -> np.ndarray:
    perim = float(np.abs(np.diff(np.vstack([ring, ring[:1]]), axis=0)).sum())
    eps = max(1.0, EPS_FRAC_PERIMETER * perim)
    ap = cv2.approxPolyDP(ring.astype(np.float32).reshape(-1, 1, 2), eps, True).reshape(-1, 2).astype(np.float64)
    return ap if len(ap) >= 3 else ring


def map_regions(regions: List[dict], calib: dict, w: int, h: int) -> dict:
    """Chiếu các vùng (pixel) xuống mặt đất: diện tích m² (từ viền chính xác), đa giác lat/lon để vẽ, tâm, khoảng cách tới camera."""
    lat0, lon0 = calib["marker_latlon"]
    setup = pm._projection_setup(calib, (w, h), False)
    cam = pm.camera_position_geojson(calib)
    cam_lon, cam_lat = cam["geometry"]["coordinates"][:2]
    feats, total, dropped = [], 0.0, 0
    for r in regions:
        outer = np.asarray(r["outer"], dtype=np.float64)
        om, nd = pm.project_pixel_polygon_to_ground_m(outer, (w, h), calib, _setup=setup)
        dropped += nd
        if om is None:
            continue
        holes_m = []
        for hh in r["holes"]:
            hm, ndh = pm.project_pixel_polygon_to_ground_m(np.asarray(hh, dtype=np.float64), (w, h), calib, _setup=setup)
            dropped += ndh
            if hm is not None:
                holes_m.append(hm)
        area = float(pm.polygon_area_m2(om, holes_m))
        if not math.isfinite(area) or area <= 0:
            continue
        sm, _ = pm.project_pixel_polygon_to_ground_m(_simplify(outer), (w, h), calib, _setup=setup)
        draw = sm if sm is not None else om
        ring = pm._ring_m_to_lonlat(pm._oriented(draw, True), lat0, lon0)
        ce, cn = float(om[:, 0].mean()), float(om[:, 1].mean())
        clat, clon = pm.meters_to_latlon(lat0, lon0, ce, cn)
        dist = math.hypot((clat - cam_lat) * 111320.0, (clon - cam_lon) * 111320.0 * math.cos(math.radians(cam_lat)))
        feats.append({"num": r["num"], "area_m2": round(area, 4), "ring": [[round(la, 8), round(lo, 8)] for lo, la in ring],
                      "center": [round(clat, 7), round(clon, 7)], "dist_m": round(dist, 2)})
        total += area
    return {"regions": feats, "total_m2": round(total, 4), "dropped_points": int(dropped)}


def footprint(calib: dict, w: int, h: int, rng: float = FOOTPRINT_RANGE_M) -> dict:
    """Vùng mặt đất camera nhìn thấy (trong bán kính rng m), vị trí camera, độ cao camera."""
    lat0, lon0 = calib["marker_latlon"]
    poly = pm.ground_footprint_polygon(calib, (w, h), rng)
    ring = []
    if len(poly) >= 3:
        e, n = pm.marker_xy_to_enu(poly[:, 0], poly[:, 1], calib["azimuth_deg"])
        ring = [[round(la, 8), round(lo, 8)] for lo, la in pm._ring_m_to_lonlat(pm._oriented(np.stack([e, n], axis=1), True), lat0, lon0)]
    cam = pm.camera_position_geojson(calib)
    lon, lat = cam["geometry"]["coordinates"][:2]
    return {"footprint": ring, "camera": [round(lat, 8), round(lon, 8)], "camera_height_m": round(float(cam["properties"]["height_m"]), 2),
            "origin": [lat0, lon0]}


def board_ring(cal: dict) -> List[List[float]]:
    """Viền bảng ArUco trên bản đồ (chế độ ArUco)."""
    s = cal["marker_size_mm"] / 2000.0
    sq = np.array([[-s, s], [s, s], [s, -s], [-s, -s]])
    e, n = pm.marker_xy_to_enu(sq[:, 0], sq[:, 1], cal["azimuth_deg"])
    lat0, lon0 = cal["marker_latlon"]
    return [[round(la, 8), round(lo, 8)] for lo, la in pm._ring_m_to_lonlat(np.stack([e, n], axis=1), lat0, lon0)]
