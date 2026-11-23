import cv2
import json
import math
import numpy as np
import os
from flask import Flask, render_template, Response, request, jsonify

# MediaPipe Tasks API Baru (Kompatibel dengan MediaPipe 0.10.30+ & 1.x)
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

app = Flask(__name__)

# Konfigurasi File Soal
QUESTIONS_FILE = 'questions.json'

DEFAULT_QUESTIONS = [
    {"q": "Berapa hasil dari 7 + 5?", "a": ["10", "11", "12", "13"], "correct": 2},
    {"q": "Ibukota Indonesia adalah?", "a": ["Surabaya", "Jakarta", "Bandung", "Medan"], "correct": 1},
    {"q": "Hewan yang berkokok adalah?", "a": ["Sapi", "Kucing", "Ayam", "Bebek"], "correct": 2},
    {"q": "Warna bendera Indonesia?", "a": ["Merah Putih", "Biru Putih", "Hijau Kuning", "Merah Kuning"], "correct": 0}
]

def load_questions():
    if not os.path.exists(QUESTIONS_FILE):
        save_questions(DEFAULT_QUESTIONS)
        return DEFAULT_QUESTIONS
    with open(QUESTIONS_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)

def save_questions(data):
    with open(QUESTIONS_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

# Inisialisasi HandLandmarker menggunakan MediaPipe Tasks
MODEL_PATH = 'hand_landmarker.task'
if not os.path.exists(MODEL_PATH):
    raise FileNotFoundError(
        f"File model '{MODEL_PATH}' tidak ditemukan!\n"
        "Jalankan perintah ini di terminal folder proyek Anda:\n"
        "wget -O hand_landmarker.task https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
    )

base_options = python.BaseOptions(model_asset_path=MODEL_PATH)
options = vision.HandLandmarkerOptions(
    base_options=base_options,
    running_mode=vision.RunningMode.IMAGE,
    num_hands=2,
    min_hand_detection_confidence=0.6,
    min_hand_presence_confidence=0.6
)
detector = vision.HandLandmarker.create_from_options(options)

# Smooth Tracker untuk Mencegah Jittering
class SmoothTracker:
    def __init__(self, alpha=0.35):
        self.alpha = alpha
        self.smooth_x = None
        self.smooth_y = None

    def update(self, x, y):
        if self.smooth_x is None:
            self.smooth_x, self.smooth_y = x, y
        else:
            self.smooth_x = self.alpha * x + (1 - self.alpha) * self.smooth_x
            self.smooth_y = self.alpha * y + (1 - self.alpha) * self.smooth_y
        return self.smooth_x, self.smooth_y

tracker_p1 = SmoothTracker()
tracker_p2 = SmoothTracker()

def calculate_angle(a, b, c):
    """Menghitung sudut antara 3 titik landmark (artikulasi sendi jari)"""
    ang = math.degrees(math.atan2(c[1]-b[1], c[0]-b[0]) - math.atan2(a[1]-b[1], a[0]-b[0]))
    return abs(ang) if abs(ang) <= 180 else 360 - abs(ang)

def is_fist_precise(landmarks, img_w, img_h):
    """
    Deteksi Gestur Kepalan Tangan Presisi Tinggi
    Mengombinasikan rasio jarak ujung jari ke telapak & sudut lipatan artikulasi PIP.
    """
    pts = [(int(lm.x * img_w), int(lm.y * img_h)) for lm in landmarks]
    
    # Titik acuan pangkal telapak tangan (Wrist #0 & MCP Telunjuk #5)
    wrist = pts[0]
    palm_base = pts[5]
    palm_size = math.hypot(palm_base[0] - wrist[0], palm_base[1] - wrist[1])
    if palm_size == 0:
        return False

    finger_tips = [8, 12, 16, 20]
    finger_pips = [6, 10, 14, 18]
    finger_mcps = [5, 9, 13, 17]

    folded_count = 0
    for tip, pip, mcp in zip(finger_tips, finger_pips, finger_mcps):
        d_tip_wrist = math.hypot(pts[tip][0] - wrist[0], pts[tip][1] - wrist[1])
        angle = calculate_angle(pts[mcp], pts[pip], pts[tip])

        if (d_tip_wrist / palm_size) < 1.25 or angle < 100:
            folded_count += 1

    return folded_count >= 3

current_hand_state = []

def generate_frames():
    global current_hand_state
    cap = cv2.VideoCapture(0)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)

    while True:
        success, frame = cap.read()
        if not success:
            break

        frame = cv2.flip(frame, 1)
        h, w, c = frame.shape
        rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        
        # Format gambar untuk MediaPipe Tasks API
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
        detection_result = detector.detect(mp_image)

        hand_states = []

        if detection_result.hand_landmarks:
            detected_hands = []
            for hand_landmarks in detection_result.hand_landmarks:
                # Landmark #9 = Telapak Tangan (Middle Finger MCP)
                cx, cy = int(hand_landmarks[9].x * w), int(hand_landmarks[9].y * h)
                fist = is_fist_precise(hand_landmarks, w, h)
                detected_hands.append({'x': cx, 'y': cy, 'fist': fist})

            # Urutkan posisi X dari kiri ke kanan (Pemain 1 & Pemain 2)
            detected_hands.sort(key=lambda item: item['x'])

            if len(detected_hands) == 1:
                hand = detected_hands[0]
                if hand['x'] < w / 2:
                    sx, sy = tracker_p1.update(hand['x'], hand['y'])
                    hand_states.append({'player': 'left', 'x': int(sx), 'y': int(sy), 'fist': hand['fist']})
                else:
                    sx, sy = tracker_p2.update(hand['x'], hand['y'])
                    hand_states.append({'player': 'right', 'x': int(sx), 'y': int(sy), 'fist': hand['fist']})
            elif len(detected_hands) >= 2:
                p1_h = detected_hands[0]
                p2_h = detected_hands[-1]
                
                sx1, sy1 = tracker_p1.update(p1_h['x'], p1_h['y'])
                sx2, sy2 = tracker_p2.update(p2_h['x'], p2_h['y'])

                hand_states.append({'player': 'left', 'x': int(sx1), 'y': int(sy1), 'fist': p1_h['fist']})
                hand_states.append({'player': 'right', 'x': int(sx2), 'y': int(sy2), 'fist': p2_h['fist']})

        current_hand_state = hand_states

        ret, buffer = cv2.imencode('.jpg', frame)
        frame_bytes = buffer.tobytes()
        yield (b'--frame\r\n'
               b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/video_feed')
def video_feed():
    return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route('/api/gesture_data')
def gesture_data():
    return jsonify(current_hand_state)

@app.route('/api/questions', methods=['GET', 'POST'])
def api_questions():
    if request.method == 'POST':
        data = request.json
        save_questions(data)
        return jsonify({"status": "success"})
    return jsonify(load_questions())

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
