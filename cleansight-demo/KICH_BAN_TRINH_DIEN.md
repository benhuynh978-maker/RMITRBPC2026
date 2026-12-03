# Kịch bản trình diễn trước ban giám khảo

Thứ tự: thuyết trình (slide) → **Bước A: hiệu chỉnh** → **Bước B: chạy hệ thống**. Phần trình diễn khoảng 6–8 phút.

## Chuẩn bị (trước giờ thi, tại địa điểm)

1. Dựng cột camera IMOU. Laptop và camera **cùng một mạng** (Wi-Fi hoặc điểm phát từ điện thoại).
2. Cửa sổ 1: `run.ps1`. Đợi chip **"AI: sẵn sàng"** chuyển xanh.
3. Cửa sổ 2: `run_camera.ps1 --once`. Phải thấy dòng "Đã gửi … KB -> …". Sau đó chạy `run_camera.ps1` (30 giây/lần).
4. Khi còn mạng: mở trang, dán toạ độ chỗ đặt camera vào ô "Đến toạ độ", phóng to vùng đó để **lưu sẵn bản đồ nền**.
5. Tập dượt một lần cả Bước A và B. Muốn bắt đầu lại sạch sẽ: tắt máy chủ, xoá thư mục `data/frames` (giữ `data/tiles`), rồi chạy lại.
6. Phương án dự phòng nếu camera trục trặc: cầu nối có thể gửi ảnh chụp sẵn: `run_camera.ps1 --file anh.jpg`. Ảnh này **phải chụp từ chính camera đó, cùng cỡ ảnh**.

## Bước A · Hiệu chỉnh (khoảng 2 phút)

**Nói:** "Để đưa rác trong ảnh lên đúng vị trí trên bản đồ và tính được diện tích, hệ thống cần biết camera đứng ở đâu và nhìn mặt đất thế nào. Chúng em dùng một tờ bảng ArUco cạnh 250 mm."

1. Chọn **Bảng ArUco**. Đặt tờ bảng phẳng trên mặt đất trong khung hình camera.
2. Đợi ảnh mới (tối đa 30 giây). Ảnh hiện ở mục 1.
3. Bấm **"Dò bảng trong ảnh mới nhất"**.
   - Chỉ vào ảnh: viền xanh lá là bảng, mũi tên xanh dương là cạnh trên.
   - Đọc to: "bảng X px, **≥ 50 px nên đạt** (tiêu chí C3)", "độ cao camera ước lượng Y m" (so với thước đo thật, tiêu chí C4).
4. **Bấm lên bản đồ** đúng chỗ đặt bảng. Chỉnh **hướng cạnh trên** bằng ⟲/⟳ cho vùng xanh (vùng camera thấy) khớp thực tế.
5. Bấm **"Lưu hiệu chỉnh ArUco"**, rồi **"Sang Bước B ▶"**. Bước B chỉ mở khi đã hiệu chỉnh xong.
6. (Nếu được hỏi) Cách **Thông số giả định**: không cần bảng, nhập độ cao, góc chúc, hướng. Nhanh hơn nhưng chỉ là ước lượng.

Sau khi lưu có thể **cất tờ bảng đi**. Nếu để lại, hệ thống tự loại vùng trùng tờ bảng.

## Bước B · Chạy hệ thống (khoảng 4 phút)

### 1. Đi từng bước với một ảnh (bật "Chế độ từng bước")

Bật **Chế độ từng bước** trước khi ảnh tiếp theo tới. Có thể đặt thêm vài mẩu rác trong khung hình. Ảnh mới sẽ dừng ở bước 1. Bấm **Tiếp ▶** sau mỗi lời giải thích:

| Ô | Nói gì |
|---|---|
| 1 · Camera gửi ảnh | "Camera chụp định kỳ 30 giây/lần và gửi về máy chủ: đây là dung lượng ảnh, giờ chụp, giờ máy chủ nhận." |
| 2 · Máy chủ kiểm tra & lưu | "Máy chủ kiểm tra **thiết bị có quyền**, **dung lượng ≤ 5 MB**, **đúng JPEG**, rồi mới lưu ảnh gốc." (Ảnh gốc hiện bên phải.) |
| 3 · AI phân tích | "AI kiểm tra ảnh đủ sáng, rồi nhận diện và khoanh vùng rác: số vùng, tỉ lệ rác trong ảnh, **mức rác**, độ tin cậy, thời gian chạy." (Ảnh AI hiện, vùng đỏ có số.) |
| 4 · Cập nhật bản đồ | "Mỗi vùng được chiếu xuống mặt đất: **vị trí** và **diện tích m²** hiện trên bản đồ. **Số vùng trên ảnh khớp số trên bản đồ**." Bấm một dòng trong bảng vùng để mở chi tiết trên bản đồ. |

### 2. Để ban giám khảo tự thử (ô "Ban giám khảo gửi ảnh")

Tắt "Chế độ từng bước". Bấm **Ban giám khảo gửi ảnh ▾**, mời ban giám khảo **tự chọn một file bất kỳ trên laptop** rồi bấm **Gửi file này**. File đi **nguyên vẹn** qua đúng 4 bước như ảnh camera, không có kết quả dựng sẵn.

Gợi ý nên chuẩn bị sẵn vài file trong một thư mục trên laptop để ban giám khảo chọn:
- một file **PDF hoặc PNG**: máy chủ chặn ở bước 2, "không phải JPEG";
- một **ảnh rất lớn** (trên 5 MB, ví dụ ảnh gốc từ điện thoại đời mới): chặn ở bước 2;
- một **ảnh chụp tối** (che ống kính khi chụp): qua bước 2, bị loại ở bước 3;
- **ảnh rác thật** (ảnh ban giám khảo chụp, chép qua cáp hoặc Zalo): AI khoanh vùng rác. Ô 4 báo **không đặt lên bản đồ**, vì ảnh không chụp từ camera đã hiệu chỉnh nên không biết vị trí.

Tick **"Gửi như thiết bị lạ"** để thấy file bị chặn ở bước 2 vì thiết bị không có khoá.

**Nói:** "File không hợp lệ bị chặn ngay ở máy chủ; ảnh không rõ nguồn gốc vẫn được phân tích nhưng không bị đặt bừa lên bản đồ."

### 3. Chạy liên tục

Để **"Tự hiện ảnh mới nhất"** bật. Mỗi 30 giây ảnh mới đi qua 4 ô. Có thể thêm hoặc bớt rác trước camera để ban giám khảo thấy kết quả đổi theo. **Nhật ký sự kiện** và **Lịch sử ảnh** ở dưới cùng; bấm một ảnh cũ để xem lại.

## Nói trung thực (nên chủ động nói)

- "Hệ thống cập nhật mỗi khi camera gửi ảnh, khoảng 30 giây một lần, xử lý mất vài giây; không phải video liên tục."
- "AI còn bỏ sót rác (Recall 0,357); kết quả là ước tính."
- "Diện tích còn lớn hơn thực tế. Ở thử nghiệm thực địa, tiêu chí diện tích chưa đạt; chúng em đang cải thiện."
- "Đèn LED trên cột chưa nối với máy chủ, là phần làm tiếp."

## Xử lý sự cố

| Hiện tượng | Làm gì |
|---|---|
| Chip "Camera: chưa gửi ảnh", hoặc cửa sổ cầu nối báo "Không mở được camera" | Kiểm tra laptop và camera cùng mạng, IP và mã an toàn trong `cau_hinh.env`. Dùng ảnh dự phòng `--file`. |
| Cầu nối báo "Không gửi được tới máy chủ" | Cửa sổ `run.ps1` đã chạy chưa? |
| Ô 2 đỏ "không có quyền" với ảnh thật | Khoá thiết bị khác nhau: cả hai cửa sổ phải đọc cùng `cau_hinh.env`. |
| "Không thấy bảng ArUco" | Bảng phải lọt trọn trong khung, không chói, không che. Đưa bảng gần camera hơn. |
| "Bảng quá nhỏ" (< 50 px) | Đưa bảng lại gần camera. |
| Ô 4 vàng "khác cỡ ảnh lúc hiệu chỉnh" | Ảnh không cùng cỡ với ảnh lúc hiệu chỉnh: hiệu chỉnh lại bằng ảnh của camera này. |
| Bản đồ nền trống | Mất mạng và vùng đó chưa được lưu. Vùng rác, camera, bảng vẫn vẽ được. |
| Chip "AI: đang nạp…" lâu | Lần đầu nạp model mất vài chục giây; đợi chip xanh rồi mới bắt đầu. |
