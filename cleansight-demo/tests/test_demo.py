"""
Kiểm thử máy chủ trình diễn CleanSight. Chạy (trong thư mục cleansight-demo):
    .venv\\Scripts\\python.exe -B tests\\test_demo.py          (Windows)
    .venv/bin/python -B tests/test_demo.py                     (Linux/macOS)
Dữ liệu ghi vào thư mục tạm, không đụng data/. Có chạy model AI thật (vài giây).
"""
from __future__ import annotations

import io
import math
import os
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="cleansight_test_"))
os.environ.update({"CLEANSIGHT_DATA": str(TMP), "CLEANSIGHT_DEVICE_KEY": "khoa-thu-123", "CLEANSIGHT_NO_WARMUP": "1"})
sys.path.insert(0, str(ROOT / "server"))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import ai  # noqa: E402
import app as appmod  # noqa: E402
import geo  # noqa: E402
import pipeline  # noqa: E402
import project_mask as pm  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    PASS, FAIL = (PASS + 1, FAIL) if cond else (PASS, FAIL + 1)
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  {detail}"))


c = TestClient(appmod.app)
K = {"X-Cam-Key": "khoa-thu-123"}


def scene(board=True, w=1920, h=1080, dark=False):
    """Ảnh thử: nền xám, (tuỳ chọn) bảng ArUco id 0 ở dưới giữa ảnh."""
    img = np.full((h, w, 3), 25 if dark else 150, np.uint8)
    if board:
        d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
        m = cv2.aruco.generateImageMarker(d, 0, 240)
        pad = np.full((300, 300), 255, np.uint8)
        pad[30:270, 30:270] = m
        y0, x0 = h - 360, w // 2 - 150
        img[y0:y0 + 300, x0:x0 + 300] = cv2.cvtColor(pad, cv2.COLOR_GRAY2BGR)
    return img


def jpg(img, q=90):
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()


# ------------------------------------------------------------------------------------------------
print("1. Hình học hiệu chỉnh giả định")
p = dict(lat=10.98, lon=106.67, heading_deg=0, height_m=2.0, tilt_deg=30, fov_deg=66)
cal = geo.assumed_calib(p, 1920, 1080)
Km, R, t = np.array(cal["camera_matrix"]), np.array(cal["R"]), np.array(cal["t"])
pt, _ = pm.pixels_to_ground_xy(np.array([[Km[0, 2], Km[1, 2]]]), Km, R, t)
check("tâm ảnh rơi đúng h / tan(góc chúc) phía trước camera", abs(pt[0, 1] - 2 / math.tan(math.radians(30))) < 1e-6 and abs(pt[0, 0]) < 1e-9, str(pt))
fp = geo.footprint(cal, 1920, 1080)
check("độ cao camera suy ra = độ cao nhập", abs(fp["camera_height_m"] - 2.0) < 1e-6)
check("vùng camera thấy nằm phía Bắc camera khi hướng 0°", all(la >= p["lat"] - 1e-7 for la, _ in fp["footprint"]))
sq = np.array([[-0.5, 3, 0], [0.5, 3, 0], [0.5, 4, 0], [-0.5, 4, 0]], float)
rv, _ = cv2.Rodrigues(R)
px, _ = cv2.projectPoints(sq, rv, t.reshape(3, 1), Km, np.zeros(5))
mask = np.zeros((1080, 1920), np.uint8)
cv2.fillPoly(mask, [np.round(px.reshape(-1, 2)).astype(np.int32)], 1)
mr = geo.map_regions(geo.pixel_regions(mask > 0), cal, 1920, 1080)
check("ô 1 m² trên mặt đất đo ra ≈ 1 m² (±3 %)", abs(mr["total_m2"] - 1.0) < 0.03, str(mr["total_m2"]))
check("khoảng cách vùng tới camera ≈ 3,5 m", abs(mr["regions"][0]["dist_m"] - 3.5) < 0.1, str(mr["regions"][0]["dist_m"]))
p90 = dict(p, heading_deg=90)
mr90 = geo.map_regions(geo.pixel_regions(mask > 0), geo.assumed_calib(p90, 1920, 1080), 1920, 1080)
check("hướng 90°: vùng nằm phía Đông camera", mr90["regions"][0]["center"][1] > p["lon"] and abs(mr90["regions"][0]["center"][0] - p["lat"]) < 2e-6)

# ------------------------------------------------------------------------------------------------
print("2. Bước 2: máy chủ kiểm tra ảnh")
good = jpg(scene())
r = c.post("/api/cam/ingest", content=good, headers={"X-Cam-Key": "sai"})
check("sai khoá thiết bị -> 401, bị từ chối ở bước 2", r.status_code == 401 and r.json()["status"] == "rejected" and "quyền" in r.json()["reason"])
r = c.post("/api/cam/ingest", content=good)
check("thiếu khoá -> từ chối", r.status_code == 401)
r = c.post("/api/cam/ingest", content=cv2.imencode(".png", scene())[1].tobytes(), headers=K)
check("PNG (không phải JPEG) -> 422 từ chối", r.status_code == 422 and "JPEG" in r.json()["reason"])
r = c.post("/api/cam/ingest", content=good + b"\0" * (5 * 1024 * 1024), headers=K)
check("ảnh > 5 MB -> từ chối, không lưu", r.status_code == 422 and "5 MB" in r.json()["reason"])
r = c.post("/api/cam/ingest", content=b"\xff\xd8\xff" + b"rac" * 100, headers=K)
check("JPEG hỏng -> từ chối", r.status_code == 422)
recs = {f["id"]: f for f in c.get("/api/frames").json()["frames"]}
check("ảnh bị từ chối không lưu ảnh gốc", all(not f["has_original"] for f in recs.values()))
r = c.post("/api/cam/ingest", content=jpg(scene(dark=True)), headers=K).json()
check("ảnh quá tối -> qua bước 2, bị loại ở bước 3, không chạy AI", r["status"] == "too_dark")
fr = c.get(f"/api/frames/{r['id']}").json()["frame"]
check("  các bước: 1 ok, 2 ok, 3 fail, 4 bỏ qua", [s["status"] for s in fr["steps"]] == ["ok", "ok", "fail", "skip"], str([s["status"] for s in fr["steps"]]))


def upload(data: bytes, name: str, unknown: bool = False):
    from urllib.parse import quote
    j = c.post("/api/upload", content=data, headers={"X-File-Name": quote(name), "X-As-Device": "unknown" if unknown else "demo"}).json()
    return j, c.get(f"/api/frames/{j['id']}").json()["frame"]


rng = np.random.default_rng(0)
big = cv2.imencode(".jpg", rng.integers(0, 255, (2600, 3400, 3), dtype=np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 100])[1].tobytes()
cases = [
    ("anh_qua_toi.jpg", jpg(scene(board=False, dark=True)), False, 2, "quá tối"),
    ("hinh.png", cv2.imencode(".png", scene())[1].tobytes(), False, 1, "JPEG"),
    ("bao_cao.pdf", b"%PDF-1.7\n" + b"x" * 5000, False, 1, "JPEG"),
    ("anh_rat_lon.jpg", big, False, 1, "5 MB"),
    ("anh_tot.jpg", good, True, 1, "quyền"),
]
check("(file thử 'ảnh rất lớn' thật sự là JPEG > 5 MB)", len(big) > 5 * 1024 * 1024, str(len(big)))
for name, data, unk, step, why in cases:
    j, f = upload(data, name, unk)
    check(f"ban giám khảo gửi '{name}'{' như thiết bị lạ' if unk else ''}: bị chặn ở bước {step + 1}, lý do có '{why}'",
          f["steps"][step]["status"] == "fail" and why in (f.get("reason") or "") and f["source"] == "upload" and f["file_name"] == name,
          f"{[x['status'] for x in f['steps']]} {f.get('reason')}")
j, f = upload(good, "rac_that.jpg")
check("gửi ảnh JPEG tốt: qua bước 2-3 (lưu, AI phân tích), tên file ghi ở bước 1", f["steps"][1]["status"] == "ok" and f["steps"][2]["status"] == "ok"
      and any(i["label"] == "Tên file" and i["value"] == "rac_that.jpg" for i in f["steps"][0]["items"]))
check("  bước 4: KHÔNG đặt lên bản đồ vì không phải ảnh của camera đã hiệu chỉnh", f["steps"][3]["status"] == "wait" and f["map"]["placed"] is False
      and "camera đã hiệu chỉnh" in f["map"]["reason"])
check("ảnh tải lên không bị dùng làm ảnh camera để dò bảng", appmod.store.latest_camera_frame()["source"] == "camera")
check("bộ ảnh lỗi dựng sẵn đã bỏ (/api/test-frame không còn)", c.post("/api/test-frame", json={"kind": "dark"}).status_code in (404, 405))

# ------------------------------------------------------------------------------------------------
print("3. Bước 3-4 với AI giả (xác định)")
real_detect = ai.detect
FAKE = {"poly": None}


def fake_detect(bgr):
    h, w = bgr.shape[:2]
    m = np.zeros((h, w), np.uint8)
    inst = []
    if FAKE["poly"] is not None:
        cv2.fillPoly(m, [np.round(FAKE["poly"]).astype(np.int32).reshape(-1, 1, 2)], 1)
        inst = [{"conf": 0.66, "box": [0, 0, 10, 10]}]
    return m > 0, inst


ai.detect = fake_detect
r = c.post("/api/cam/ingest", content=good, headers=K, params={}).json()
check("ảnh tốt chưa hiệu chỉnh: phân tích xong, chờ hiệu chỉnh ở bước 4", r["status"] == "ok")
f = c.get(f"/api/frames/{r['id']}").json()["frame"]
check("  bước 4 'chờ hiệu chỉnh', chưa đặt lên bản đồ", f["steps"][3]["status"] == "wait" and f["map"]["placed"] is False)
check("  AI không thấy rác -> mức 'Không phát hiện', có ghi chú AI còn bỏ sót", f["level"] == "none" and "bỏ sót" in (f["steps"][2]["note"] or ""))
check("chưa hiệu chỉnh -> tab B không mở được (calibration = null)", c.get("/api/state").json()["calibration"] is None)
# dò bảng
d = c.post("/api/calibration/aruco/detect", json={"marker_size_mm": 250, "fov_deg": 66}).json()
check("dò bảng ArUco trong ảnh mới nhất của camera", d.get("ok") and d["side_px_min"] > 200, str(d)[:200])
check("  trả ảnh có vẽ trục bảng và độ cao camera ước lượng", len(d["overlay_jpg_b64"]) > 1000 and d["camera_height_m_est"] is not None)
bad = c.post("/api/calibration/aruco/save", json={"pending_id": "khong-co", "lat": 10, "lon": 106, "heading_deg": 0})
check("lưu với kết quả dò không tồn tại -> 404", bad.status_code == 404)
pv = c.post("/api/calibration/preview", json={"mode": "aruco", "pending_id": d["pending_id"], "lat": 10.98, "lon": 106.67, "heading_deg": 0}).json()
check("xem trước ArUco: có vùng camera thấy, viền bảng, vị trí camera", pv["ok"] and len(pv["preview"]["footprint"]) >= 3 and len(pv["preview"]["board"]) >= 4)
s = c.post("/api/calibration/aruco/save", json={"pending_id": d["pending_id"], "lat": 10.98, "lon": 106.67, "heading_deg": 0}).json()
check("lưu hiệu chỉnh ArUco", s["ok"] and s["calibration"]["mode"] == "aruco")
calA = appmod.store.read_calibration()
# vùng rác giả: ô 0,25 x 0,25 m, từ 0,2 đến 0,45 m phía trước tâm bảng (trong khung hình)
sqm = np.array([[-0.125, 0.2, 0], [0.125, 0.2, 0], [0.125, 0.45, 0], [-0.125, 0.45, 0]], float)
rv, _ = cv2.Rodrigues(np.array(calA["R"]))
FAKE["poly"], _ = cv2.projectPoints(sqm, rv, np.array(calA["t"]).reshape(3, 1), np.array(calA["camera_matrix"]), np.zeros(5))
FAKE["poly"] = FAKE["poly"].reshape(-1, 2)
r = c.post("/api/cam/ingest", content=good, headers=K).json()
f = c.get(f"/api/frames/{r['id']}").json()["frame"]
check("sau hiệu chỉnh: cả 4 bước 'ok'", [x["status"] for x in f["steps"]] == ["ok"] * 4, str([x["status"] for x in f["steps"]]))
check("vùng 0,25×0,25 m đo ra ≈ 0,0625 m² (±5 %)", abs(f["map"]["total_m2"] - 0.0625) < 0.0032, str(f["map"]["total_m2"]))
cen = f["map"]["regions"][0]["center"]
dn = (cen[0] - 10.98) * 111320
check("vị trí vùng: tâm cách tâm bảng ≈ 0,325 m về phía Bắc (hướng 0°), lệch ≤ 2 cm", abs(dn - 0.325) < 0.02, f"{dn:.3f}")
check("mức rác + % + độ tin cậy có trong kết quả", f["level"] in ("thap", "tb", "cao") and f["waste_pct"] > 0 and f["mean_conf"] == 0.66)
check("ảnh gốc và ảnh AI tải được", c.get(f"/api/frames/{r['id']}/image?kind=original").status_code == 200 and c.get(f"/api/frames/{r['id']}/image?kind=ai").status_code == 200)
check("loại ảnh lạ / id lạ -> 404", c.get(f"/api/frames/{r['id']}/image?kind=x").status_code == 404 and c.get("/api/frames/..%2f..%2fx").status_code == 404)
# AI khoanh nhầm tờ bảng
paper = geo.paper_pixels(calA, 1920, 1080)
FAKE["poly"] = paper
r = c.post("/api/cam/ingest", content=good, headers=K).json()
check("đã hiệu chỉnh ArUco: vùng AI trùng tờ bảng bị loại, không thành rác", r["regions"] == 0, str(r))
# ảnh cỡ khác
FAKE["poly"] = None
r = c.post("/api/cam/ingest", content=jpg(scene(w=1000, h=1000)), headers=K).json()
f = c.get(f"/api/frames/{r['id']}").json()["frame"]
check("ảnh khác tỉ lệ ảnh hiệu chỉnh: không đặt lên bản đồ, nói rõ lý do", f["map"]["placed"] is False and "tỉ lệ" in f["map"]["reason"])
# giả định
for bad_body in ({"lat": 100, "lon": 1, "heading_deg": 0, "height_m": 2, "tilt_deg": 30, "fov_deg": 66},
                 {"lat": 10, "lon": 106, "heading_deg": 0, "height_m": 2, "tilt_deg": 95, "fov_deg": 66},
                 {"lat": 10, "lon": 106, "heading_deg": "a", "height_m": 2, "tilt_deg": 30, "fov_deg": 66}):
    check(f"thông số giả định sai bị từ chối: {list(bad_body.values())[:6]}", c.post("/api/calibration/assumed", json=bad_body).status_code == 422)
s = c.post("/api/calibration/assumed", json=dict(p)).json()
check("lưu thông số giả định", s["ok"] and s["calibration"]["mode"] == "assumed" and abs(s["calibration"]["camera_height_m"] - 2.0) < 1e-6)
check("xoá hiệu chỉnh -> quay về chưa hiệu chỉnh", c.delete("/api/calibration").json()["ok"] and c.get("/api/calibration").json()["calibration"] is None)
ai.detect = real_detect

# ------------------------------------------------------------------------------------------------
print("4. Luồng xử lý trực tiếp + bản đồ nền")
lv = c.get("/api/pipeline").json()
check("/api/pipeline trả các ảnh gần nhất kèm 4 bước, không kèm đa giác pixel", lv["ok"] and lv["frames"] and all(len(f["steps"]) == 4 and "regions_px" not in f for f in lv["frames"]))


class TileH(BaseHTTPRequestHandler):
    def do_GET(self):
        b = cv2.imencode(".png", np.full((256, 256, 3), 200, np.uint8))[1].tobytes()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def log_message(self, *a):
        pass


hs = HTTPServer(("127.0.0.1", 0), TileH)
threading.Thread(target=hs.serve_forever, daemon=True).start()
appmod.TILE_URL = f"http://127.0.0.1:{hs.server_address[1]}/{{z}}/{{x}}/{{y}}.png"
check("ô bản đồ: tải qua máy chủ và lưu lại", c.get("/tiles/18/100/100.png").status_code == 200 and (TMP / "tiles" / "18" / "100" / "100.png").is_file())
hs.shutdown()
check("ô bản đồ: mất mạng vẫn phục vụ ô đã lưu", c.get("/tiles/18/100/100.png").status_code == 200)
check("ô bản đồ chưa lưu + mất mạng -> 404, không treo", c.get("/tiles/18/100/101.png").status_code == 404)
check("ô bản đồ toạ độ sai -> 404", c.get("/tiles/30/1/1.png").status_code == 404)
check("trang chính và thư viện bản đồ phục vụ cục bộ", c.get("/").status_code == 200 and c.get("/web/vendor/leaflet/leaflet.js").status_code == 200)
check("không đọc được file ngoài thư mục web", c.get("/web/../server/app.py").status_code == 404)

# ------------------------------------------------------------------------------------------------
if os.environ.get("SKIP_MODEL") != "1":
    print("5. Model AI thật")
    sample = ROOT.parent / "research" / "cleansight_demo_api" / "lab_samples" / "board-near.jpg"
    raw = sample.read_bytes() if sample.is_file() else jpg(scene())
    r = c.post("/api/cam/ingest", content=raw, headers=K).json()
    check("model thật chạy được trên ảnh camera, trả mức rác", r["status"] == "ok" and r["level"] is not None, str(r))
    check("model là YOLO-seg 1 lớp 'Trash'", ai._get_model().names == {0: "Trash"}, str(ai._get_model().names))

print(f"\nKết quả: {PASS} đạt, {FAIL} lỗi")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if FAIL else 0)
