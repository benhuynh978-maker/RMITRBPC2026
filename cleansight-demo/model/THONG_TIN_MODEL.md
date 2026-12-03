# Model AI đang dùng

| | |
|---|---|
| File | `best.pt` |
| Kiến trúc | YOLO26s-seg (phân đoạn ảnh) |
| Lớp | 1 lớp: `0 = Trash` (rác) |
| Lần huấn luyện | `try5_round` (dữ liệu `Try5`), ngày 24/11/2026, Ultralytics 8.4.126 |
| Thông số huấn luyện | ảnh 1024 px, 80 epoch, batch 4, seed 42 |
| Trong sổ tay kỹ thuật | Phiên bản 3 (1471 ảnh train): mAP50 0,320; Precision 0,473; Recall 0,357 (bộ 199 ảnh kiểm tra) |
| SHA-256 (đầu) | `bba48e631701fc98ff5ef4f9` |

Đổi model: thay file `best.pt` (giữ tên), hoặc đặt biến môi trường `CLEANSIGHT_MODEL` trỏ tới file khác trong `cau_hinh.env`.
Model phải là YOLO-seg có lớp 0 là rác.
