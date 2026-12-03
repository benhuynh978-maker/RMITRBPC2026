"""
Cầu nối camera IMOU -> máy chủ CleanSight (chạy trên laptop, cùng mạng với camera).

Camera IMOU không tự gửi ảnh lên máy chủ của mình. Chương trình này:
  1. mở luồng video RTSP của camera (đọc liên tục để luôn có khung hình mới nhất),
  2. cứ CHU_KY_GUI_GIAY giây (mặc định 30) lấy khung hình mới nhất, nén JPEG,
  3. gửi về POST /api/cam/ingest kèm khoá thiết bị (X-Cam-Key) và giờ chụp (X-Captured-At),
  4. in kết quả máy chủ trả về (mức rác, số vùng, hoặc lý do bị từ chối).

Cấu hình đọc từ ../cau_hinh.env (KHÔNG lên Git): CAMERA_RTSP_URL, CLEANSIGHT_DEVICE_KEY, CLEANSIGHT_PORT, CHU_KY_GUI_GIAY.

Chạy:
  python gui_anh_camera.py                 # chạy mãi, Ctrl+C để dừng
  python gui_anh_camera.py --once          # gửi đúng 1 ảnh rồi thoát (thử kết nối)
  python gui_anh_camera.py --file anh.jpg  # gửi 1 ảnh có sẵn thay cho camera (tập dượt khi chưa có camera)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

import cv2

HERE = Path(__file__).resolve().parent
MAX_SIDE = 2560          # ảnh lớn hơn thì thu nhỏ (giữ tỉ lệ) để chắc chắn dưới 5 MB
JPEG_QUALITY = 90


def load_env(path: Path) -> dict:
    env = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"')
    return {**env, **{k: v for k, v in os.environ.items() if k in env or k.startswith(("CLEANSIGHT_", "CAMERA_", "CHU_KY"))}}


def hide(url: str) -> str:
    """Không in mật khẩu ra màn hình."""
    if "@" in url and "://" in url:
        scheme, rest = url.split("://", 1)
        return scheme + "://***@" + rest.split("@", 1)[1]
    return url


class Grabber:
    """Đọc RTSP liên tục trong luồng nền, giữ khung hình mới nhất; tự kết nối lại khi mất."""

    def __init__(self, url: str):
        self.url, self.frame, self.at, self.lock, self.stop = url, None, None, threading.Lock(), False
        os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while not self.stop:
            cap = cv2.VideoCapture(self.url, cv2.CAP_FFMPEG)
            if not cap.isOpened():
                print(f"[{now()}] Không mở được camera ({hide(self.url)}). Thử lại sau 5 giây…", flush=True)
                time.sleep(5)
                continue
            print(f"[{now()}] Đã kết nối camera.", flush=True)
            fails = 0
            while not self.stop:
                ok, frame = cap.read()
                if not ok:
                    fails += 1
                    if fails > 50:
                        print(f"[{now()}] Mất hình từ camera, kết nối lại…", flush=True)
                        break
                    time.sleep(0.05)
                    continue
                fails = 0
                with self.lock:
                    self.frame, self.at = frame, datetime.now()
            cap.release()

    def latest(self, max_age_s: float = 10.0):
        with self.lock:
            if self.frame is None or (datetime.now() - self.at).total_seconds() > max_age_s:
                return None, None
            return self.frame.copy(), self.at


def now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def encode(frame) -> bytes:
    h, w = frame.shape[:2]
    if max(h, w) > MAX_SIDE:
        s = MAX_SIDE / max(h, w)
        frame = cv2.resize(frame, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise RuntimeError("không nén được JPEG")
    return buf.tobytes()


def send(server: str, key: str, data: bytes, captured: datetime) -> None:
    req = urllib.request.Request(server.rstrip("/") + "/api/cam/ingest", data=data, method="POST", headers={
        "Content-Type": "image/jpeg", "X-Cam-Key": key, "X-Captured-At": captured.strftime("%Y-%m-%d %H:%M:%S")})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            j = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            j = {"status": f"HTTP {e.code}", "reason": None}
    except urllib.error.URLError as e:
        print(f"[{now()}] Không gửi được tới máy chủ {server} ({e.reason}). Máy chủ đã chạy chưa (run.ps1)?", flush=True)
        return
    if j.get("status") == "ok":
        print(f"[{now()}] Đã gửi {len(data) // 1024} KB -> mức rác {j.get('level')}, {j.get('regions')} vùng, {j.get('waste_pct')} %", flush=True)
    else:
        print(f"[{now()}] Đã gửi {len(data) // 1024} KB -> {j.get('status')}: {j.get('reason')}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Cầu nối camera IMOU -> máy chủ CleanSight")
    ap.add_argument("--once", action="store_true", help="gửi 1 ảnh rồi thoát")
    ap.add_argument("--file", help="gửi ảnh có sẵn (JPEG) thay cho camera")
    a = ap.parse_args()
    env = load_env(HERE.parent / "cau_hinh.env")
    key = env.get("CLEANSIGHT_DEVICE_KEY", "")
    server = f"http://127.0.0.1:{env.get('CLEANSIGHT_PORT', '8150')}"
    interval = max(5.0, float(env.get("CHU_KY_GUI_GIAY", "30") or 30))
    if not key:
        print("Thiếu CLEANSIGHT_DEVICE_KEY trong cau_hinh.env (chạy setup.ps1).")
        return 1
    if a.file:
        frame = cv2.imread(a.file)
        if frame is None:
            print(f"Không đọc được ảnh {a.file}")
            return 1
        send(server, key, encode(frame), datetime.now())
        return 0
    url = env.get("CAMERA_RTSP_URL", "")
    if not url or "MA_AN_TOAN" in url:
        print("Chưa điền CAMERA_RTSP_URL trong cau_hinh.env (địa chỉ và mã an toàn của camera).")
        return 1
    print(f"Cầu nối: camera {hide(url)} -> {server}, mỗi {interval:.0f} giây. Ctrl+C để dừng.", flush=True)
    g = Grabber(url)
    try:
        while True:
            t0 = time.monotonic()
            frame, at = g.latest()
            if frame is None:
                print(f"[{now()}] Chưa có hình từ camera, đợi…", flush=True)
                time.sleep(2)
                continue
            send(server, key, encode(frame), at)
            if a.once:
                return 0
            time.sleep(max(0.0, interval - (time.monotonic() - t0)))
    except KeyboardInterrupt:
        print("Dừng.")
        return 0
    finally:
        g.stop = True


if __name__ == "__main__":
    sys.exit(main())
