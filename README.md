# VieNeu Dubber

Repository: `vieneu-dubbe`

Ứng dụng Windows/local để đọc phụ đề SRT bằng VieNeu-TTS, trộn giọng đọc vào video và điều chỉnh âm lượng âm thanh gốc. File video và phụ đề được xử lý trên máy đang chạy ứng dụng.

## Dùng bản Windows

Tải artifact `VieNeuDubber-Windows` từ tab **Actions** của GitHub, giải nén toàn bộ ZIP rồi mở `VieNeuDubber.exe`. Lần đầu nạp giọng cần kết nối Internet để VieNeu tải model và các thành phần còn thiếu. Sau khi tải xong, các file đã cache dùng được offline; bản phát hành không đóng gói model vì dung lượng và giấy phép model chưa được xác minh.

## Cài đặt

1. Cài Python 3.10 trở lên và FFmpeg (bao gồm `ffprobe`), đảm bảo cả hai lệnh có trong `PATH`.
2. Tạo môi trường và cài package:

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. Chạy ứng dụng:

   ```bash
   python app.py
   ```

4. Mở địa chỉ local Gradio in ra, nạp model, chọn video và SRT, chỉnh âm lượng rồi tạo video.

Mặc định app dùng `pnnbao-ump/VieNeu-TTS-0.3B-lora-ngoc-huyen` và tên giọng `Ngọc Huyền`. Có thể đổi model trong giao diện hoặc đặt `VIENEU_MODEL_REPO`. Lần đầu nạp model cần kết nối Hugging Face và đủ dung lượng lưu model. Nếu repository là LoRA adapter chưa merge, cần dùng checkpoint đã merge theo hướng dẫn của model/VieNeu-TTS; adapter thô không phải lúc nào cũng nạp được trực tiếp bằng `backbone_repo`.

Giọng đọc bắt đầu theo timestamp của từng câu SRT; câu đọc dài hơn khoảng trống sẽ chồng lên câu kế tiếp. Video giữ nguyên độ dài và hình ảnh; nếu video không có âm thanh, app chỉ thêm track giọng đọc.
