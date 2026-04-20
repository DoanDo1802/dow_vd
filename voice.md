Chi Tiết Endpoints
1. Text to Speech
Endpoint: POST /text-to-speech
Mô tả: Chuyển đổi văn bản thành audio dựa trên các thông số đầu vào.

Tham số Request Body:

audio_name (bắt buộc): Tên của đoạn audio.
text (bắt buộc): Văn bản cần chuyển đổi.
voice_id (bắt buộc): ID của giọng nói mong muốn. Xem trang Voice Library để lấy ID giọng nói.
speed (tùy chọn): Tốc độ nói (từ 0.75 đến 1.25).
model_name (tùy chọn): Model dùng để chuyển đổi (myna-1 hoặc myna-1-turbo hoặc myna-2). Mặc định là myna-1. Điểm nổi bật của từng loại model:
myna-1 (Myna v1 Legacy): Mô hình khởi tạo, thiết kế và tối ưu chuyên sâu cho tiếng Việt. Mỗi ký tự được xử lý sẽ tiêu tốn 1 credit.
myna-1-turbo (Myna v1 Pro Fast): Sự kết hợp hoàn hảo giữa độ tự nhiên chuẩn v1 và công nghệ tăng tốc 10x, giúp tiết kiệm đến 50% chi phí. Mỗi ký tự được xử lý sẽ tiêu tốn 0.5 credit.
myna-2 (Myna v2): Mô hình nâng cao, tối ưu xử lý đa ngôn ngữ, tự nhiên hơn và chính xác hơn trên cùng một audio. Mỗi ký tự được xử lý sẽ tiêu tốn 1 credit.
language (tùy chọn): Ngôn ngữ chuyển đổi. Các ngôn ngữ được hỗ trợ:
en: Tiếng Anh (English)
vi: Tiếng Việt (Vietnamese)
de: Tiếng Đức (German)
fr: Tiếng Pháp (French)
ko: Tiếng Hàn (Korean)
ja: Tiếng Nhật (Japanese)
zh: Tiếng Trung (Chinese)
it: Tiếng Ý (Italian)
pt: Tiếng Bồ Đào Nha (Portuguese)
pl: Tiếng Ba Lan (Polish)
es: Tiếng Tây Ban Nha (Spanish)
nl: Tiếng Hà Lan (Dutch)
th: Tiếng Thái (Thai)
ms: Tiếng Mã Lai (Malay)
hi: Tiếng Hindi (Hindi)
ar: Tiếng Ả Rập (Arabic)
he: Tiếng Do Thái (Hebrew)
callback_url (bắt buộc): URL sẽ được gọi khi Text-to-speech job hoàn thành. Xem mục Callback Payload để tìm hiểu thêm.
CURL:

curl -X 'POST' \
  'https://api.ausynclab.io/api/v1/speech/text-to-speech' \
  -H 'accept: application/json' \
  -H 'X-API-Key: your_api_key' \
  -H 'Content-Type: application/json' \
  -d '{
    "audio_name": "Demo Audio",
    "text": "Xin chào, đây là Text-to-Speech API",
    "voice_id": 1,
    "speed": 1.0,
    "model_name": "myna-2",
    "language": "vi"
    "callback_url": "https://your-callback-url.com"
}'
Phản hồi:

200 OK
{
  "status": 200,
  "result": {
    "audio_id": 123
  }
}
2. Lấy Danh Sách Audio
URL: https://api.ausynclab.io/api/v1/speech
Phương thức: GET
Mô tả: Lấy danh sách các audio đã tạo.

CURL:

curl -X 'GET' \
  'https://api.ausynclab.io/api/v1/speech/' \
  -H 'accept: application/json' \
  -H 'X-API-Key: your_api_key'
Phản hồi:

200 OK
{
  "status": null,
  "result": [
    {
      "id": 123,
      "name": "Demo Audio",
      "voice_id": 1,
      "voice_name": "Demo Voice",
      "speed": 1,
      "created_at": "2025-01-04T07:05:24.040000",
      "audio_url": "https://ausync-h8f7gketarb6a2dt.z01.azurefd.net/audio/sample_audio.wav",
      "audio_url_stream": "https://ausync-h8f7gketarb6a2dt.z01.azurefd.net/audio/sample_audio.m3u8",
      "state": "SUCCEED"
    },
    ...
  ]
}
3. Lấy Thông Tin Chi Tiết Audio
URL: https://api.ausynclab.io/api/v1/speech/{audio_id}
Phương thức: GET
Mô tả: Lấy thông tin chi tiết của một audio đã tạo.

Tham số:

audio_id (bắt buộc): ID của audio (kiểu integer).
CURL:

curl -X 'GET' \
  'https://api.ausynclab.io/api/v1/speech/123' \
  -H 'accept: application/json' \
  -H 'X-API-Key: your_api_key'
Phản hồi:

200 OK
{
  "status": 200,
  "result": {
    "id": 123,
    "name": "Demo Audio",
    "voice_id": 1,
    "voice_name": "Demo Voice",
    "speed": 1,
    "created_at": "2025-01-04T07:05:24.040000",
    "audio_url": "https://ausync-h8f7gketarb6a2dt.z01.azurefd.net/audio/sample_audio.wav",
    "audio_url_stream": "https://ausync-h8f7gketarb6a2dt.z01.azurefd.net/audio/sample_audio.m3u8",
    "state": "SUCCEED"
  }
}
404 Not Found: Không tìm thấy audio.
4. Xóa Audio
URL: https://api.ausynclab.io/api/v1/speech/{id}
Phương thức: DELETE
Mô tả: Xóa một audio khỏi hệ thống.

Tham số:

id (bắt buộc): ID của audio cần xóa (kiểu integer).
CURL:

curl -X 'DELETE' \
  'https://api.ausynclab.io/api/v1/speech/123' \
  -H 'accept: application/json' \
  -H 'X-API-Key: your_api_key'
Phản hồi:

200 OK
{
  "status": 200,
  "result": {
    "id": 123
  }
}
404 Not Found: Không tìm thấy audio.
Callback Payload
Khi Text-to-speech job hoàn thành, API sẽ gửi thông báo đến callback_url với payload:

Nội dung Payload:

audio_id : ID của audio được tạo.
credits_used : Số lượng tín dụng đã sử dụng để tạo âm thanh.
voice_id : ID của giọng nói đã sử dụng.
speed : Tốc độ nói của âm thanh.
sample_rate : Tần số mẫu của âm thanh.
created_at : Thời gian tạo âm thanh (ISO 8601).
status: Trạng thái của request ("SUCCEED", "FAILED").
audio_url : URL để tải xuống tệp âm thanh đã tạo.
message : Thông báo về kết quả xử lý (ví dụ: "Your audio is generated successfully.").
Ví dụ

{
  "audio_id": 12345,
  "credits_used": 10,
  "voice_id": 1,
  "speed": 1.0,
  "sample_rate": 24000,
  "created_at": "2024-12-30T10:00:00Z",
  "status": "SUCCEEDED",
  "audio_url": "https://ausync-h8f7gketarb6a2dt.z01.azurefd.net/audio/sample_audio.wav",
  "message": "Your audio is generated successfully."
}
Lưu ý: Người dùng cần triển khai endpoint để nhận và xử lý payload này.