"""
Tangkap Nyamuk - Game Engine
Modul logika permainan, pelacakan gestur MediaPipe, fisika nyamuk, dan manajemen soal.
"""

import os
import sys
import json
import math
import time
import random
import threading
from typing import List, Dict, Optional, Tuple, Any

# Mencegah crash jika PulseAudio/PortAudio belum aktif pada environment tertentu
try:
    import sounddevice
except Exception:
    import types
    sys.modules['sounddevice'] = types.ModuleType('sounddevice')

import cv2
import numpy as np

# MediaPipe Tasks API
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

QUESTIONS_FILENAME = 'questions.json'
MODEL_FILENAME = 'hand_landmarker.task'


def get_bundle_dir() -> str:
    """Mengembalikan direktori tempat aset ter-bundle berada (sys._MEIPASS saat frozen, atau folder skrip)."""
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def get_app_dir() -> str:
    """Mengembalikan direktori aplikasi (lokasi executable saat frozen, atau folder skrip)."""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def get_user_data_dir() -> str:
    """Mengembalikan direktori data pengguna yang selalu dapat ditulis (fallback jika folder exe read-only)."""
    if os.name == 'nt':
        base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
        return os.path.join(base, 'TangkapNyamuk')
    return os.path.join(os.path.expanduser('~'), '.tangkap_nyamuk')


def get_resource_path(relative_path: str) -> str:
    """
    Mencari file aset secara otomatis:
    1. Di sebelah executable / folder aplikasi (override eksternal opsional)
    2. Di dalam bundle PyInstaller (sys._MEIPASS)
    """
    app_candidate = os.path.join(get_app_dir(), relative_path)
    if os.path.exists(app_candidate):
        return app_candidate
    return os.path.join(get_bundle_dir(), relative_path)


QUESTIONS_FILE = get_resource_path(QUESTIONS_FILENAME)
MODEL_PATH = get_resource_path(MODEL_FILENAME)

DEFAULT_QUESTIONS = [
    {"q": "Berapa hasil dari 7 + 5?", "a": ["10", "11", "12", "13"], "correct": 2},
    {"q": "Ibukota Indonesia adalah?", "a": ["Surabaya", "Jakarta", "Bandung", "Medan"], "correct": 1},
    {"q": "Hewan yang berkokok adalah?", "a": ["Sapi", "Kucing", "Ayam", "Bebek"], "correct": 2},
    {"q": "Warna bendera Indonesia?", "a": ["Merah Putih", "Biru Putih", "Hijau Kuning", "Merah Kuning"], "correct": 0},
    {"q": "Planet terdekat dari Matahari?", "a": ["Venus", "Bumi", "Merkurius", "Mars"], "correct": 2},
    {"q": "Bahasa resmi Brasil?", "a": ["Spanyol", "Portugis", "Inggris", "Prancis"], "correct": 1},
    {"q": "1 tahun ada berapa hari?", "a": ["360", "365", "370", "355"], "correct": 1},
    {"q": "Siapa penemu lampu pijar?", "a": ["Newton", "Einstein", "Edison", "Tesla"], "correct": 2}
]


# ==============================================================================
# MANAJEMEN SOAL (QUESTION MANAGER)
# ==============================================================================
class QuestionManager:
    """Mengelola pemuatan, penyimpanan, import, dan export soal."""

    @staticmethod
    def _read_questions_file(path: str) -> Optional[List[Dict[str, Any]]]:
        if not os.path.exists(path):
            return None
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
                if isinstance(data, dict) and isinstance(data.get("questions"), list):
                    return data["questions"]
        except Exception as e:
            print(f"Error loading questions from {path}: {e}")
        return None

    @staticmethod
    def load_questions() -> List[Dict[str, Any]]:
        candidates = [
            os.path.join(get_app_dir(), QUESTIONS_FILENAME),
            os.path.join(get_user_data_dir(), QUESTIONS_FILENAME),
            os.path.join(get_bundle_dir(), QUESTIONS_FILENAME),
        ]
        for path in candidates:
            loaded = QuestionManager._read_questions_file(path)
            if loaded is not None:
                return loaded
        return list(DEFAULT_QUESTIONS)

    @staticmethod
    def save_questions(data: List[Dict[str, Any]]) -> bool:
        targets = [
            os.path.join(get_app_dir(), QUESTIONS_FILENAME),
            os.path.join(get_user_data_dir(), QUESTIONS_FILENAME),
        ]
        for path in targets:
            try:
                parent = os.path.dirname(path)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                with open(path, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                return True
            except Exception as e:
                print(f"Error saving questions to {path}: {e}")
        return False

    @staticmethod
    def validate_questions_data(data: Any) -> Tuple[List[Dict[str, Any]], List[str]]:
        """Memvalidasi struktur data JSON untuk import soal."""
        raw_list = []
        if isinstance(data, dict) and "questions" in data and isinstance(data["questions"], list):
            raw_list = data["questions"]
        elif isinstance(data, list):
            raw_list = data
        else:
            return [], ["Format JSON harus berupa array soal atau object dengan properti 'questions'."]

        validated = []
        errors = []
        for idx, item in enumerate(raw_list):
            num = idx + 1
            if not isinstance(item, dict):
                errors.append(f"Soal #{num}: Harus berupa object JSON.")
                continue

            q = item.get("q")
            if not q or not isinstance(q, str) or not q.strip():
                errors.append(f"Soal #{num}: Pertanyaan tidak boleh kosong.")
                continue

            a = item.get("a")
            if not isinstance(a, list) or len(a) != 4:
                errors.append(f"Soal #{num}: Harus memiliki tepat 4 opsi jawaban.")
                continue

            if any(not str(opt).strip() for opt in a):
                errors.append(f"Soal #{num}: Semua pilihan jawaban harus diisi.")
                continue

            correct = item.get("correct")
            if correct not in [0, 1, 2, 3]:
                errors.append(f"Soal #{num}: Jawaban benar (correct) harus bernilai 0, 1, 2, atau 3.")
                continue

            validated.append({
                "q": str(q).strip(),
                "a": [str(opt).strip() for opt in a],
                "correct": int(correct)
            })

        return validated, errors


# ==============================================================================
# PELACAKAN GESTUR & SUDUT SENDI (MEDIAPIPE TASKS)
# ==============================================================================
def calculate_angle(a: Tuple[int, int], b: Tuple[int, int], c: Tuple[int, int]) -> float:
    """Menghitung sudut sendi antara 3 titik landmark."""
    ang = math.degrees(math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(a[1] - b[1], a[0] - b[0]))
    return abs(ang) if abs(ang) <= 180 else 360 - abs(ang)


def is_fist_precise(landmarks, img_w: int, img_h: int) -> bool:
    """
    Deteksi Kepalan Tangan Presisi Tinggi & Responsif.
    Memeriksa artikulasi PIP dan rasio jarak ujung jari ke pergelangan tangan.
    """
    pts = [(int(lm.x * img_w), int(lm.y * img_h)) for lm in landmarks]
    wrist = pts[0]
    palm_base = pts[5]
    palm_size = math.hypot(palm_base[0] - wrist[0], palm_base[1] - wrist[1])
    if palm_size <= 1:
        return False

    finger_tips = [8, 12, 16, 20]
    finger_pips = [6, 10, 14, 18]
    finger_mcps = [5, 9, 13, 17]

    folded_count = 0
    for tip, pip, mcp in zip(finger_tips, finger_pips, finger_mcps):
        d_tip_wrist = math.hypot(pts[tip][0] - wrist[0], pts[tip][1] - wrist[1])
        angle = calculate_angle(pts[mcp], pts[pip], pts[tip])

        # Ambang batas responsif: rasio jarak < 1.30 atau sudut sendi < 115 derajat
        if (d_tip_wrist / palm_size) < 1.30 or angle < 115:
            folded_count += 1

    # Periksa jempol (Landmark 4) terhadap pangkal telunjuk atau telapak
    d_thumb = math.hypot(pts[4][0] - pts[9][0], pts[4][1] - pts[9][1])
    thumb_folded = (d_thumb / palm_size) < 1.15

    # Terdeteksi kepalan jika 3 jari terlipat, atau 2 jari + jempol terlipat
    return (folded_count >= 3) or (folded_count >= 2 and thumb_folded)


class AdaptiveTracker:
    """
    Filter Pelacakan Adaptif (Adaptive EMA):
    - Responsif instan (alpha tinggi) ketika tangan bergerak cepat menyambar nyamuk.
    - Halus dan stabil tanpa jitter (alpha rendah) ketika tangan diam melayang di atas target.
    """
    def __init__(self, min_alpha: float = 0.50, max_alpha: float = 0.90, speed_threshold: float = 35.0):
        self.min_alpha = min_alpha
        self.max_alpha = max_alpha
        self.speed_threshold = speed_threshold
        self.smooth_x: Optional[float] = None
        self.smooth_y: Optional[float] = None

    def update(self, x: float, y: float) -> Tuple[int, int]:
        if self.smooth_x is None:
            self.smooth_x, self.smooth_y = float(x), float(y)
            return int(self.smooth_x), int(self.smooth_y)

        dx = x - self.smooth_x
        dy = y - self.smooth_y
        dist = math.hypot(dx, dy)

        # Hitung alpha dinamis berdasarkan kecepatan
        t = min(1.0, dist / self.speed_threshold)
        alpha = self.min_alpha + (self.max_alpha - self.min_alpha) * (t ** 1.5)

        self.smooth_x += alpha * dx
        self.smooth_y += alpha * dy
        return int(self.smooth_x), int(self.smooth_y)

    def reset(self):
        self.smooth_x = None
        self.smooth_y = None


# ==============================================================================
# KELAS NYAMUK (MOSQUITO)
# ==============================================================================
class Mosquito:
    """
    Entitas Nyamuk Terbang dengan animasi sayap dan label jawaban.
    """
    def __init__(self, label: str, choice_index: int, side: str = 'center', width: int = 1280, height: int = 720):
        self.label = label
        self.choice_index = choice_index
        self.side = side
        self.width = width
        self.height = height

        # Posisi awal sesuai sisi permainan
        if side == 'left':
            self.x = random.uniform(width * 0.08, width * 0.42)
            self.min_x = 40
            self.max_x = int(width * 0.47)
        elif side == 'right':
            self.x = random.uniform(width * 0.58, width * 0.92)
            self.min_x = int(width * 0.53)
            self.max_x = width - 40
        else:
            self.x = random.uniform(width * 0.12, width * 0.88)
            self.min_x = 40
            self.max_x = width - 40

        self.y = random.uniform(height * 0.25, height * 0.75)
        self.min_y = int(height * 0.18)
        self.max_y = int(height * 0.82)

        # Kecepatan acak alami
        speed = random.uniform(1.8, 3.2)
        angle = random.uniform(0, 2 * math.pi)
        self.vx = math.cos(angle) * speed
        self.vy = math.sin(angle) * speed

        self.wing_phase = random.uniform(0, 2 * math.pi)
        self.caught = False
        self.caught_timer = 0.0
        self.target_radius = 28

    def update(self, dt: float = 0.016):
        if self.caught:
            self.caught_timer += dt
            return

        # Animasi kepakan sayap
        self.wing_phase += 0.55

        # Sedikit variasi acak agar gerakan seperti serangga asli
        self.vx += random.uniform(-0.15, 0.15)
        self.vy += random.uniform(-0.15, 0.15)

        # Batasi kecepatan maksimum
        max_speed = 3.5
        curr_speed = math.hypot(self.vx, self.vy)
        if curr_speed > max_speed:
            self.vx = (self.vx / curr_speed) * max_speed
            self.vy = (self.vy / curr_speed) * max_speed

        self.x += self.vx
        self.y += self.vy

        # Pantulan dinding batas
        if self.x < self.min_x:
            self.x = self.min_x
            self.vx = abs(self.vx)
        elif self.x > self.max_x:
            self.x = self.max_x
            self.vx = -abs(self.vx)

        if self.y < self.min_y:
            self.y = self.min_y
            self.vy = abs(self.vy)
        elif self.y > self.max_y:
            self.y = self.max_y
            self.vy = -abs(self.vy)

    def draw(self, frame: np.ndarray, hovered: bool = False):
        """Menggambar nyamuk dan lencana label langsung pada frame OpenCV."""
        if self.caught:
            # Animasi ledakan kecil saat tertangkap
            t = min(1.0, self.caught_timer / 0.5)
            r = int(self.target_radius * (1.0 + t * 0.8))
            alpha = max(0.0, 1.0 - t)
            if alpha > 0:
                cv2.circle(frame, (int(self.x), int(self.y)), r, (100, 255, 100), 2)
            return

        cx, cy = int(self.x), int(self.y)

        # Warna highlight jika sedang diarahkan oleh tangan
        badge_border_color = (0, 230, 255) if hovered else (87, 202, 254)  # BGR
        badge_bg_color = (25, 30, 40)

        # 1. Gambar Sayap Nyamuk (Flapping Wings)
        wing_offset_y = int(math.sin(self.wing_phase) * 9)
        # Sayap kiri
        cv2.ellipse(frame, (cx - 7, cy - 12 + wing_offset_y), (16, 7), -25, 0, 360, (240, 230, 210), -1)
        cv2.ellipse(frame, (cx - 7, cy - 12 + wing_offset_y), (16, 7), -25, 0, 360, (150, 140, 120), 1)
        # Sayap kanan
        cv2.ellipse(frame, (cx + 7, cy - 12 - wing_offset_y), (16, 7), 25, 0, 360, (240, 230, 210), -1)
        cv2.ellipse(frame, (cx + 7, cy - 12 - wing_offset_y), (16, 7), 25, 0, 360, (150, 140, 120), 1)

        # 2. Gambar Kaki Nyamuk (6 garis tipis)
        legs = [
            ((cx - 4, cy), (cx - 16, cy + 12)),
            ((cx + 4, cy), (cx + 16, cy + 12)),
            ((cx - 8, cy - 2), (cx - 20, cy - 8)),
            ((cx + 8, cy - 2), (cx + 20, cy - 8)),
            ((cx - 2, cy + 4), (cx - 12, cy + 18)),
            ((cx + 2, cy + 4), (cx + 12, cy + 18))
        ]
        for p1, p2 in legs:
            cv2.line(frame, p1, p2, (40, 40, 40), 1, cv2.LINE_AA)

        # 3. Tubuh Nyamuk (Toraks & Abdomen)
        # Abdomen (belakang)
        cv2.ellipse(frame, (cx, cy + 2), (6, 14), 0, 0, 360, (40, 40, 40), -1)
        # Garis loreng abdomen nyamuk (Aedes aegypti stripes)
        cv2.line(frame, (cx - 4, cy + 2), (cx + 4, cy + 2), (220, 220, 220), 1)
        cv2.line(frame, (cx - 3, cy + 7), (cx + 3, cy + 7), (220, 220, 220), 1)

        # Toraks & Kepala
        cv2.circle(frame, (cx, cy - 6), 5, (25, 25, 25), -1)
        # Jarum belalai (Proboscis)
        cv2.line(frame, (cx, cy - 10), (cx, cy - 18), (30, 30, 30), 2, cv2.LINE_AA)
        # Mata merah
        cv2.circle(frame, (cx - 2, cy - 7), 1, (0, 0, 220), -1)
        cv2.circle(frame, (cx + 2, cy - 7), 1, (0, 0, 220), -1)

        # 4. Kotak Label Jawaban (Pill Badge)
        label_text = self.label
        font = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = 0.65
        thickness = 2
        (text_w, text_h), baseline = cv2.getTextSize(label_text, font, font_scale, thickness)

        pad_x, pad_y = 12, 8
        bx1 = cx - text_w // 2 - pad_x
        by1 = cy - 35 - text_h - pad_y
        bx2 = cx + text_w // 2 + pad_x
        by2 = cy - 35 + pad_y

        # Gambar rounded box untuk badge jawaban
        cv2.rectangle(frame, (bx1, by1), (bx2, by2), badge_bg_color, -1)
        cv2.rectangle(frame, (bx1, by1), (bx2, by2), badge_border_color, 2, cv2.LINE_AA)

        # Gambar teks label di atas nyamuk
        text_x = cx - text_w // 2
        text_y = cy - 35
        cv2.putText(frame, label_text, (text_x, text_y), font, font_scale, (255, 255, 255), thickness, cv2.LINE_AA)


# ==============================================================================
# ITEM FEEDBACK ANIMASI POPUP
# ==============================================================================
class FeedbackPopup:
    def __init__(self, text: str, color_bgr: Tuple[int, int, int], x: int, y: int, duration: float = 0.85):
        self.text = text
        self.color = color_bgr
        self.x = float(x)
        self.y = float(y)
        self.duration = duration
        self.elapsed = 0.0

    def update(self, dt: float = 0.016) -> bool:
        self.elapsed += dt
        self.y -= 35 * dt  # Melayang perlahan ke atas
        return self.elapsed < self.duration

    def draw(self, frame: np.ndarray):
        alpha = max(0.0, 1.0 - (self.elapsed / self.duration))
        if alpha <= 0:
            return

        cx, cy = int(self.x), int(self.y)
        font = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = 1.0
        thickness = 3
        (w, h), _ = cv2.getTextSize(self.text, font, font_scale, thickness)

        # Background gelap transparan/kotak
        bx1, by1 = cx - w // 2 - 14, cy - h - 10
        bx2, by2 = cx + w // 2 + 14, cy + 10
        cv2.rectangle(frame, (bx1, by1), (bx2, by2), (20, 20, 20), -1)
        cv2.rectangle(frame, (bx1, by1), (bx2, by2), self.color, 2, cv2.LINE_AA)

        # Teks utama
        cv2.putText(frame, self.text, (cx - w // 2, cy), font, font_scale, self.color, thickness, cv2.LINE_AA)


# ==============================================================================
# THREAD PEREKAM KAMERA (CAMERA CAPTURE THREAD)
# ==============================================================================
class CameraThread:
    """
    Merekam frame kamera dalam thread terpisah dengan buffer = 1.
    Menghilangkan latensi buffer V4L2 pada Linux sehingga tanggapan kamera selalu instan.
    """
    def __init__(self, camera_index: int = 0, width: int = 1280, height: int = 720):
        self.camera_index = camera_index
        self.width = width
        self.height = height
        self.cap: Optional[cv2.VideoCapture] = None
        self.frame: Optional[np.ndarray] = None
        self.running = False
        self.lock = threading.Lock()
        self.thread: Optional[threading.Thread] = None

    def start(self) -> bool:
        if self.running:
            return True

        self.cap = cv2.VideoCapture(self.camera_index)
        if not self.cap.isOpened():
            print(f"Gagal membuka kamera index {self.camera_index}")
            return False

        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        self.running = True
        self.thread = threading.Thread(target=self._capture_loop, daemon=True)
        self.thread.start()
        return True

    def _capture_loop(self):
        while self.running:
            if not self.cap or not self.cap.isOpened():
                time.sleep(0.05)
                continue

            success, raw = self.cap.read()
            if success and raw is not None:
                # Mirroring frame agar gerakan terasa intuitif seperti cermin
                flipped = cv2.flip(raw, 1)
                with self.lock:
                    self.frame = flipped
            else:
                time.sleep(0.01)

    def get_latest_frame(self) -> Optional[np.ndarray]:
        with self.lock:
            if self.frame is not None:
                return self.frame.copy()
            return None

    def stop(self):
        self.running = False
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=0.5)
        if self.cap:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None


# ==============================================================================
# PENGOLAH GESTUR MEDIAPIPE (HAND DETECTOR)
# ==============================================================================
class HandProcessor:
    """
    Mendeteksi posisi tangan, memisahkan pemain kiri/kanan, dan mendeteksi kepalan (fist).
    """
    def __init__(self, model_path: Optional[str] = None):
        resolved_path = (
            model_path if (model_path and os.path.exists(model_path))
            else get_resource_path(MODEL_FILENAME)
        )
        if not os.path.exists(resolved_path):
            raise FileNotFoundError(f"File model '{resolved_path}' tidak ditemukan!")

        # Muat model ke buffer memori agar aman terhadap path Unicode/spasi (terutama di Windows _MEIPASS)
        try:
            with open(resolved_path, 'rb') as f:
                model_bytes = f.read()
            base_options = python.BaseOptions(model_asset_buffer=model_bytes)
        except Exception:
            base_options = python.BaseOptions(model_asset_path=resolved_path)

        options = vision.HandLandmarkerOptions(
            base_options=base_options,
            running_mode=vision.RunningMode.IMAGE,
            num_hands=2,
            min_hand_detection_confidence=0.55,
            min_hand_presence_confidence=0.55
        )
        self.detector = vision.HandLandmarker.create_from_options(options)

        self.tracker_p1 = AdaptiveTracker()
        self.tracker_p2 = AdaptiveTracker()

        self.prev_fist_left = False
        self.prev_fist_right = False
        self.last_fist_time_left = 0.0
        self.last_fist_time_right = 0.0

    def reset(self):
        """Mereset tracker dan state fist saat game baru dimulai."""
        self.tracker_p1.reset()
        self.tracker_p2.reset()
        self.prev_fist_left = False
        self.prev_fist_right = False
        self.last_fist_time_left = 0.0
        self.last_fist_time_right = 0.0

    def process(self, frame_bgr: np.ndarray, mode: str = 'single') -> List[Dict[str, Any]]:
        h, w = frame_bgr.shape[:2]
        rgb_frame = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)

        detection_result = self.detector.detect(mp_image)
        hand_states = []

        if not detection_result.hand_landmarks:
            return hand_states

        detected_hands = []
        for landmarks in detection_result.hand_landmarks:
            cx = int(landmarks[9].x * w)
            cy = int(landmarks[9].y * h)
            fist = is_fist_precise(landmarks, w, h)
            detected_hands.append({'x': cx, 'y': cy, 'fist': fist})

        now = time.time()

        # ======================================================================
        # MODE 1 PEMAIN (SINGLE PLAYER):
        # Hanya lacak tepat 1 tangan utama (tidak menampilkan 2 kursor / P1 P2).
        # ======================================================================
        if mode == 'single':
            # Jika ada tangan yang sedang mengepal (fist), prioritaskan tangan tersebut
            chosen_hand = None
            for h in detected_hands:
                if h['fist']:
                    chosen_hand = h
                    break

            if chosen_hand is None:
                # Jika tidak ada yang mengepal, pilih tangan yang paling dekat dengan posisi tracker sebelumnya (kontinuitas)
                if self.tracker_p1.smooth_x is not None:
                    chosen_hand = min(
                        detected_hands,
                        key=lambda h: math.hypot(h['x'] - self.tracker_p1.smooth_x, h['y'] - self.tracker_p1.smooth_y)
                    )
                else:
                    chosen_hand = detected_hands[0]

            sx, sy = self.tracker_p1.update(chosen_hand['x'], chosen_hand['y'])
            just_closed = chosen_hand['fist'] and not self.prev_fist_left and (now - self.last_fist_time_left > 0.2)
            if just_closed:
                self.last_fist_time_left = now
            self.prev_fist_left = chosen_hand['fist']

            hand_states.append({
                'player': 'single',
                'x': sx,
                'y': sy,
                'fist': chosen_hand['fist'],
                'just_closed': just_closed
            })
            return hand_states

        # ======================================================================
        # MODE VERSUS (1 VS 1):
        # Memisahkan Pemain 1 (sisi kiri) dan Pemain 2 (sisi kanan).
        # ======================================================================
        detected_hands.sort(key=lambda item: item['x'])

        if len(detected_hands) == 1:
            hand = detected_hands[0]
            if hand['x'] < w / 2:
                sx, sy = self.tracker_p1.update(hand['x'], hand['y'])
                just_closed = hand['fist'] and not self.prev_fist_left and (now - self.last_fist_time_left > 0.2)
                if just_closed:
                    self.last_fist_time_left = now
                self.prev_fist_left = hand['fist']

                hand_states.append({
                    'player': 'left',
                    'x': sx,
                    'y': sy,
                    'fist': hand['fist'],
                    'just_closed': just_closed
                })
            else:
                sx, sy = self.tracker_p2.update(hand['x'], hand['y'])
                just_closed = hand['fist'] and not self.prev_fist_right and (now - self.last_fist_time_right > 0.2)
                if just_closed:
                    self.last_fist_time_right = now
                self.prev_fist_right = hand['fist']

                hand_states.append({
                    'player': 'right',
                    'x': sx,
                    'y': sy,
                    'fist': hand['fist'],
                    'just_closed': just_closed
                })
        elif len(detected_hands) >= 2:
            p1_raw = detected_hands[0]
            p2_raw = detected_hands[-1]

            sx1, sy1 = self.tracker_p1.update(p1_raw['x'], p1_raw['y'])
            sx2, sy2 = self.tracker_p2.update(p2_raw['x'], p2_raw['y'])

            just_closed_1 = p1_raw['fist'] and not self.prev_fist_left and (now - self.last_fist_time_left > 0.2)
            if just_closed_1:
                self.last_fist_time_left = now
            self.prev_fist_left = p1_raw['fist']

            just_closed_2 = p2_raw['fist'] and not self.prev_fist_right and (now - self.last_fist_time_right > 0.2)
            if just_closed_2:
                self.last_fist_time_right = now
            self.prev_fist_right = p2_raw['fist']

            hand_states.append({
                'player': 'left',
                'x': sx1,
                'y': sy1,
                'fist': p1_raw['fist'],
                'just_closed': just_closed_1
            })
            hand_states.append({
                'player': 'right',
                'x': sx2,
                'y': sy2,
                'fist': p2_raw['fist'],
                'just_closed': just_closed_2
            })

        return hand_states
