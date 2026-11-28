import cv2
import math
import numpy as np
import os
import time
import json
import threading
import urllib.request
import serial
import serial.tools.list_ports
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

# ==========================================
# 1. ข้อมูลเชื่อมต่อ Supabase
# ==========================================
SUPABASE_URL = "https://kitebildipagzfklqlct.supabase.co/rest/v1/led_logs"
SUPABASE_KEY = "sb_publishable_K8rlszW-JoHCGy-0mQy35A_QmmVfVdV"

# ตัวแปรสำหรับส่งข้อมูลขึ้น Cloud
last_upload_time = 0
last_sent_data = None
sync_status = "Ready"

def send_to_supabase(data):
    """ฟังก์ชันส่งข้อมูลขึ้น Supabase ทำงานใน Background Thread เพื่อไม่ให้กล้องกระตุก"""
    global sync_status
    try:
        json_data = json.dumps(data).encode('utf-8')
        req = urllib.request.Request(
            SUPABASE_URL,
            data=json_data,
            headers={
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}",
                "Content-Type": "application/json",
                "Prefer": "return=minimal"
            },
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            if resp.status in [200, 201]:
                sync_status = "Synced OK"
            else:
                sync_status = f"HTTP {resp.status}"
    except Exception as e:
        sync_status = "Sync Error"

# ==========================================
# 2. เชื่อมต่อ Arduino Uno R3
# ==========================================
arduino_port = None
ports = list(serial.tools.list_ports.comports())
for p in ports:
    if "Arduino" in p.description or "CH340" in p.description or "USB-SERIAL" in p.description:
        arduino_port = p.device
        break

if arduino_port is None and len(ports) > 0:
    arduino_port = ports[0].device

ser = None
if arduino_port:
    try:
        ser = serial.Serial(arduino_port, 115200, timeout=0.1)
        print(f"✅ เชื่อมต่อ Arduino ที่พอร์ต {arduino_port} สำเร็จ!")
    except Exception as e:
        print(f"⚠️ ไม่สามารถเปิด {arduino_port}: {e}")
else:
    print("⚠️ ไม่พบบอร์ด Arduino -> รันในโหมดจำลอง")

# ==========================================
# 3. เตรียมโมเดล AI MediaPipe (2 มือ)
# ==========================================
MODEL_PATH = "hand_landmarker.task"
MODEL_URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task"

if not os.path.exists(MODEL_PATH):
    print("กำลังดาวน์โหลดโมเดล MediaPipe...")
    urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)

base_options = python.BaseOptions(model_asset_path=MODEL_PATH)
options = vision.HandLandmarkerOptions(
    base_options=base_options,
    running_mode=vision.RunningMode.IMAGE,
    num_hands=2,
    min_hand_detection_confidence=0.5,
    min_tracking_confidence=0.5
)
detector = vision.HandLandmarker.create_from_options(options)

HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),           # โป้ง
    (0, 5), (5, 6), (6, 7), (7, 8),           # ชี้
    (5, 9), (9, 10), (10, 11), (11, 12),      # กลาง
    (9, 13), (13, 14), (14, 15), (15, 16),    # นาง
    (13, 17), (17, 18), (18, 19), (19, 20),   # ก้อย
    (0, 17)
]

FINGER_NAMES = ["โป้ง (ขา2)", "ชี้ (ขา3)", "กลาง (ขา4)", "นาง (ขา5)", "ก้อย (ขา6)"]

# ==========================================
# 4. เริ่มกล้องและประมวลผล
# ==========================================
cap = cv2.VideoCapture(0)

fingers_status = [False, False, False, False, False]
master_brightness = 200

print("ระบบพร้อมทำงาน! กด 'q' เพื่อออกจากโปรแกรม")

while cap.isOpened():
    success, frame = cap.read()
    if not success:
        continue

    frame = cv2.flip(frame, 1)
    h, w, _ = frame.shape

    frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
    results = detector.detect(mp_image)

    if results.hand_landmarks:
        hands_data = []
        for hand_landmarks in results.hand_landmarks:
            pts = [(int(lm.x * w), int(lm.y * h)) for lm in hand_landmarks]
            avg_x = sum([p[0] for p in pts]) // len(pts)
            hands_data.append({"points": pts, "avg_x": avg_x})

        hands_data.sort(key=lambda item: item["avg_x"])

        for hand in hands_data:
            pts = hand["points"]
            avg_x = hand["avg_x"]

            # วาดกระดูกมือ
            for start_idx, end_idx in HAND_CONNECTIONS:
                cv2.line(frame, pts[start_idx], pts[end_idx], (200, 200, 200), 2)
            for p in pts:
                cv2.circle(frame, p, 3, (220, 220, 220), -1)

            is_selector_hand = (avg_x < w // 2) if len(hands_data) == 1 else (hand == hands_data[0])

            if is_selector_hand:
                # --- มือเลือกนิ้ว (ซ้ายของจอ) ---
                cv2.putText(frame, "HAND: SELECT FINGERS", (pts[0][0] - 80, pts[0][1] + 35),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)

                dist_thumb = math.hypot(pts[4][0] - pts[9][0], pts[4][1] - pts[9][1])
                dist_base = math.hypot(pts[2][0] - pts[9][0], pts[2][1] - pts[9][1])
                thumb_up = dist_thumb > dist_base * 1.15

                index_up  = pts[8][1] < pts[6][1]
                middle_up = pts[12][1] < pts[10][1]
                ring_up   = pts[16][1] < pts[14][1]
                pinky_up  = pts[20][1] < pts[18][1]

                fingers_status = [thumb_up, index_up, middle_up, ring_up, pinky_up]

                tips = [4, 8, 12, 16, 20]
                for i, is_up in enumerate(fingers_status):
                    color = (0, 255, 0) if is_up else (0, 0, 255)
                    cv2.circle(frame, pts[tips[i]], 9, color, cv2.FILLED)

            else:
                # --- มือปรับระดับความสว่าง (ขวาของจอ) ---
                cv2.putText(frame, "HAND: BRIGHTNESS", (pts[0][0] - 65, pts[0][1] + 35),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 100, 255), 2)

                x1, y1 = pts[4]
                x2, y2 = pts[8]
                cx, cy = (x1 + x2) // 2, (y1 + y2) // 2

                cv2.circle(frame, (x1, y1), 8, (255, 0, 255), cv2.FILLED)
                cv2.circle(frame, (x2, y2), 8, (255, 0, 255), cv2.FILLED)
                cv2.line(frame, (x1, y1), (x2, y2), (255, 0, 255), 3)
                cv2.circle(frame, (cx, cy), 6, (0, 255, 255), cv2.FILLED)

                dist = math.hypot(x2 - x1, y2 - y1)
                master_brightness = int(np.interp(dist, [25, 180], [0, 255]))
                master_brightness = max(0, min(255, master_brightness))

    # ส่งคำสั่ง Serial ไป Arduino
    out_b = [master_brightness if is_up else 0 for is_up in fingers_status]
    if ser and ser.is_open:
        try:
            ser.write(f"{out_b[0]},{out_b[1]},{out_b[2]},{out_b[3]},{out_b[4]}\n".encode('utf-8'))
        except Exception:
            pass

    # ==========================================
    # 5. ซิงค์ข้อมูลขึ้น Supabase Cloud (ทุก 1 วินาที หรือเมื่อสถานะเปลี่ยน)
    # ==========================================
    curr_t = time.time()
    current_payload = {
        "thumb": bool(fingers_status[0]),
        "index_finger": bool(fingers_status[1]),
        "middle": bool(fingers_status[2]),
        "ring": bool(fingers_status[3]),
        "pinky": bool(fingers_status[4]),
        "brightness": master_brightness
    }

    if (curr_t - last_upload_time >= 1.0) or (current_payload != last_sent_data and curr_t - last_upload_time >= 0.3):
        last_upload_time = curr_t
        last_sent_data = current_payload.copy()
        # ส่งผ่าน Thread เพื่อไม่ให้ภาพกระตุก
        threading.Thread(target=send_to_supabase, args=(current_payload,), daemon=True).start()

    # ==========================================
    # 6. วาด Dashboard บนหน้าจอ
    # ==========================================
    # สถานะนิ้ว 5 ขา
    cv2.rectangle(frame, (20, 20), (270, 210), (30, 30, 30), cv2.FILLED)
    cv2.rectangle(frame, (20, 20), (270, 210), (100, 100, 100), 2)
    cv2.putText(frame, "FINGERS STATUS (LED):", (30, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)

    for i, name in enumerate(FINGER_NAMES):
        y_pos = 75 + i * 26
        is_on = fingers_status[i]
        color = (0, 255, 0) if is_on else (80, 80, 80)
        cv2.circle(frame, (40, y_pos - 5), 7, color, -1)
        cv2.putText(frame, f"{name}: {'ON' if is_on else 'OFF'}", (55, y_pos),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (230, 230, 230), 1)

    # ป้าย Supabase Status
    sync_color = (0, 255, 0) if "OK" in sync_status else (0, 165, 255)
    cv2.rectangle(frame, (20, 220), (270, 255), (30, 30, 30), cv2.FILLED)
    cv2.putText(frame, f"Supabase: {sync_status}", (30, 243),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, sync_color, 2)

    # แถบ Brightness Slider ฝั่งขวา
    bar_y = int(np.interp(master_brightness, [0, 255], [380, 150]))
    percent = int((master_brightness / 255) * 100)
    cv2.rectangle(frame, (w - 70, 150), (w - 35, 380), (255, 255, 255), 2)
    cv2.rectangle(frame, (w - 70, bar_y), (w - 35, 380), (255, 128, 0), cv2.FILLED)
    cv2.putText(frame, f"{percent}%", (w - 75, 415), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 128, 0), 2)
    cv2.putText(frame, "BRIGHTNESS", (w - 130, 130), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)

    cv2.imshow("Hand Tracking + Arduino + Supabase", frame)

    if cv2.waitKey(1) & 0xFF == ord('q'):
        break

if ser and ser.is_open:
    try:
        ser.write(b"0,0,0,0,0\n")
        ser.close()
    except Exception:
        pass

cap.release()
cv2.destroyAllWindows()
print("ปิดโปรแกรมเรียบร้อยแล้ว")

