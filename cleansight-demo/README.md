# CleanSight – bản trình diễn hệ thống (chạy trên laptop)

Thư mục **độc lập**: tải về là chạy được, không cần phần nào khác của repo.

Luồng trình diễn đúng 4 bước của sổ tay kỹ thuật (Hình 4):

**Camera IMOU chụp ảnh → Máy chủ kiểm tra và lưu → AI nhận diện, khoanh vùng rác → Bản đồ cập nhật vị trí và diện tích rác**

Trang web (tiếng Việt) có hai bước:

- **A · Hiệu chỉnh** (bắt buộc làm trước). Chọn một trong hai cách:
  - **Bảng ArUco** (chính xác hơn): dò bảng trong ảnh camera, rồi đặt bảng lên bản đồ.
  - **Thông số giả định** (nhanh, không cần bảng, chỉ là ước lượng): nhập vị trí, hướng, độ cao, góc chúc của camera.
- **B · Chạy hệ thống**:
  - 4 ô luồng xử lý sáng lên theo **sự kiện thật** của từng ảnh.
  - **Chế độ từng bước** để giải thích từng bước.
  - Ô **Ban giám khảo gửi ảnh**: ban giám khảo tự chọn **một file bất kỳ**, file đi nguyên vẹn qua đúng 4 bước như ảnh camera. Máy chủ tự từ chối file sai (không phải JPEG, lớn hơn 5 MB, thiết bị không có khoá), AI loại ảnh quá tối. Ảnh tải lên được AI phân tích nhưng **không đặt lên bản đồ**, vì không biết vị trí chụp.
  - Bản đồ vùng rác có đánh số, khớp số trên ảnh AI.
  - Ảnh gốc và ảnh AI, các chỉ số (mức rác, % rác, số vùng, diện tích m², độ tin cậy, độ sáng, thời gian xử lý).
  - Nhật ký sự kiện và lịch sử ảnh.

Không có phần cống hay ngập: báo cáo đã bỏ tính năng đó (mục 5.3).

## Cài đặt (một lần, cần Internet)

Cần **Windows**, **Python 3.10–3.13** (khi cài nhớ tick "Add python.exe to PATH") và khoảng 3 GB trống (thư viện AI).

```powershell
cd cleansight-demo
powershell -ExecutionPolicy Bypass -File setup.ps1
```

Script sẽ:
- tạo `.venv`;
- cài thư viện trong `requirements.txt`;
- tạo `cau_hinh.env` với khoá thiết bị ngẫu nhiên.

Sau đó **mở `cau_hinh.env` và điền `CAMERA_RTSP_URL`**: địa chỉ IP của camera và **mã an toàn** in trên tem camera IMOU. File này **không lên Git**.

## Chạy

Mở 2 cửa sổ PowerShell trong thư mục `cleansight-demo`:

```powershell
powershell -ExecutionPolicy Bypass -File run.ps1          # cửa sổ 1: máy chủ + tự mở trình duyệt http://127.0.0.1:8150/
```

```powershell
powershell -ExecutionPolicy Bypass -File run_camera.ps1   # cửa sổ 2: cầu nối camera, gửi ảnh mỗi 30 giây
```

- `run_camera.ps1 --once`: gửi đúng 1 ảnh rồi thoát, dùng để thử kết nối camera.
- `run_camera.ps1 --file anh.jpg`: gửi một ảnh có sẵn thay cho camera, dùng để tập dượt khi không có camera.
- Dừng: bấm `Ctrl+C` ở mỗi cửa sổ.

**Điều kiện mạng:**
- Laptop và camera IMOU phải **cùng một mạng** (cùng Wi-Fi, hoặc điểm phát từ điện thoại).
- Bản đồ nền cần Internet khi xem lần đầu. Ô bản đồ đã xem được lưu trong `data/tiles`, nên khi mất mạng các vùng đã xem vẫn hiện.
- Nên mở trang một lần ở đúng chỗ đặt camera khi còn mạng (tập dượt), để lưu sẵn bản đồ khu vực đó.

## Cầu nối camera là gì

Camera IMOU **không tự gửi ảnh** lên máy chủ CleanSight. `camera_bridge/gui_anh_camera.py` chạy trên laptop làm việc này:
1. Đọc luồng RTSP của camera.
2. Cứ 30 giây lấy khung hình mới nhất, nén JPEG (thu nhỏ nếu cạnh dài hơn 2560 px).
3. Gửi về `POST /api/cam/ingest`, kèm khoá thiết bị và giờ chụp.

Mật khẩu camera không bao giờ in ra màn hình.

## Cấu trúc

| Đường dẫn | Việc |
|---|---|
| `server/app.py` | Máy chủ FastAPI (chỉ nghe 127.0.0.1): API, trang web, bộ đệm ô bản đồ |
| `server/pipeline.py` | 4 bước xử lý một ảnh, ghi lại từng bước ngay khi xảy ra |
| `server/ai.py` | Chạy model YOLO, % rác, kiểm tra độ sáng, vẽ ảnh AI có số vùng |
| `server/geo.py` | Hiệu chỉnh (ArUco / giả định), chiếu vùng rác xuống mặt đất, diện tích m², vùng camera thấy |
| `server/store.py` | Lưu ảnh, kết quả, hiệu chỉnh vào `data/` (không lên Git) |
| `server/lib/` | **Bản chép** các module đã kiểm chứng: `calibrate_aruco`, `calib_quality`, `camera_model`, `config`, `project_mask` (từ `research/exp02_ve_rac_len_ban_do`) và `imaging` (từ webtest) |
| `model/best.pt` | Model AI: YOLO26s-seg `try5_round`, 1 lớp Trash (phiên bản 3 trong sổ tay). Xem `model/THONG_TIN_MODEL.md` |
| `web/` | Trang trình diễn; thư viện bản đồ Leaflet 1.9.4 để cục bộ |
| `camera_bridge/` | Cầu nối camera IMOU → máy chủ |
| `tests/test_demo.py` | 55 kiểm tra (hình học, kiểm tra ảnh, file ban giám khảo gửi, 4 bước, hiệu chỉnh, bản đồ nền, model thật) |
| `KICH_BAN_TRINH_DIEN.md` | Kịch bản trình diễn trước ban giám khảo |

## Cách tính

Phần cách tính đọc thẳng từ mã, khớp với sổ tay.

- **Bước 2:**
  - khoá thiết bị đúng (`X-Cam-Key`);
  - dung lượng ≤ 5 MB;
  - đúng JPEG và giải mã được;
  - lưu ảnh gốc nguyên bytes.
- **Bước 3:**
  - Độ sáng trung bình ảnh xám < 40 thì ảnh **quá tối**, không chạy AI.
  - YOLO (ảnh 1024, ngưỡng tin cậy 0,25, mask > 0,5) chỉ lấy lớp rác.
  - % rác = diện tích hợp các mask rác / diện tích ảnh.
  - **Mức rác:** Thấp < 5 %, Trung bình 5–10 %, Cao ≥ 10 % (cùng ngưỡng mức rác của backend hệ thống). "Không phát hiện" khi AI không thấy vật nào.
- **Bước 4:**
  - Từng vùng liên thông của mask được chiếu xuống mặt phẳng đất theo hiệu chỉnh.
  - Diện tích tính từ viền pixel chính xác.
  - Kèm toạ độ tâm vùng và khoảng cách tới camera.
  - Ở chế độ ArUco, phần nằm trên tờ bảng bị loại (AI có thể khoanh nhầm tờ bảng).

## Đã kiểm và chưa kiểm

**Đã kiểm** (Linux, Python 3.13, CPU):
- `tests/test_demo.py`: 55/55 đạt.
  - Ô 1 m² trên đất đo ra ≈ 1 m².
  - Ô 0,25×0,25 m đo ra ≈ 0,0625 m², vị trí lệch ≤ 2 cm.
  - File ban giám khảo gửi (PNG, PDF, JPEG 17 MB, ảnh tối, thiết bị lạ) bị chặn đúng bước.
  - Model thật chạy được.
- Trình duyệt thật (Chromium), 56 kiểm tra ở 1366×768 và 1920×1080. Gồm cầu nối `--file` gửi ảnh, hiệu chỉnh ArUco và giả định, 4 ô sáng đủ, chế độ từng bước, gửi file qua ô "Ban giám khảo gửi ảnh", lịch sử, không lỗi console, không tràn ngang.

**Chưa kiểm:**
- Các script `.ps1` chưa chạy trên Windows.
- Cầu nối **chưa nối với camera IMOU thật** (chỉ thử chế độ `--file`). Địa chỉ RTSP mẫu theo kiểu thường gặp của camera IMOU; nếu không mở được, xem lại địa chỉ trong app IMOU.
- **Góc nhìn ống kính** mặc định 66° (giá trị chung của exp02) chưa đúng cho camera IMOU của bạn. Hãy nhập theo thông số camera, vì sai góc nhìn làm sai vị trí và diện tích.
- Thời gian xử lý trên laptop Windows của bạn chưa đo. Trên máy thử (CPU), AI mất vài trăm ms đến vài giây mỗi ảnh; lần đầu lâu hơn vì nạp model.
- Sai số diện tích ngoài thực địa: sổ tay đã ghi **chưa đạt** (diện tích báo lớn hơn thực tế 1,7–2,9 lần). Bản demo này dùng cùng thuật toán nên không khắc phục điều đó.

## Giới hạn cần nói rõ khi trình diễn

- AI còn bỏ sót rác: Recall 0,357 trên bộ kiểm tra. Trang có ghi rõ.
- Vị trí đúng nhất khi mặt đất phẳng và rác gần bảng. Vật cao bị vẽ phình ra.
- Chế độ "thông số giả định" chỉ cho **ước lượng**. Trang có hiện cảnh báo.
- Hệ thống cập nhật **mỗi khi camera gửi ảnh (30 giây/lần)**, không phải video liên tục.
- Chưa có phần đèn LED trên cột camera. Phần này sẽ làm sau: máy chủ gửi lệnh cho ESP32.
