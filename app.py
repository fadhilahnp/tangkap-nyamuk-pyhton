#!/usr/bin/env python3
"""
Tangkap Nyamuk - Tkinter Desktop Edition
Aplikasi Game Pembelajaran Interaktif Berbasis Gestur Tangan.
Versi native Tkinter untuk performa tinggi, responsif, dan latensi 0ms.
"""

import os
import sys
import time
import math
import json
import types
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from typing import Optional, List, Dict, Any

# Pastikan sys.stdout / sys.stderr aman saat dijalankan dalam mode windowed (--noconsole) PyInstaller
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w', encoding='utf-8')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w', encoding='utf-8')

# Mencegah crash jika sounddevice/PortAudio tidak siap
try:
    import sounddevice
except Exception:
    sys.modules['sounddevice'] = types.ModuleType('sounddevice')

import cv2
import numpy as np

# Coba import PIL ImageTk, jika tidak tersedia gunakan fallback direct PPM
try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

# Import modul logika permainan
from game_engine import (
    QuestionManager,
    Mosquito,
    CameraThread,
    HandProcessor,
    FeedbackPopup,
    DEFAULT_QUESTIONS,
    get_app_dir
)


# ==============================================================================
# WARNA & TEMA (DARK THEME)
# ==============================================================================
THEME = {
    'bg': '#1e272e',           # Background gelap utama
    'card_bg': '#2f3542',      # Kartu & panel
    'card_dark': '#1e232a',    # Panel form gelap
    'text': '#f5f6fa',         # Teks putih terang
    'text_muted': '#a4b0be',   # Teks sekunder
    'primary': '#0984e3',      # Biru aksi utama
    'primary_hover': '#74b9ff',
    'success': '#2ed573',      # Hijau benar
    'success_hover': '#7bed9f',
    'warning': '#ffa502',      # Oranye / amber
    'warning_hover': '#eccc68',
    'danger': '#ff4757',       # Merah salah / hapus
    'danger_hover': '#ff6b81',
    'accent': '#feca57',       # Kuning keemasan
    'p1_color': '#00d2d3',     # Cyan Pemain 1
    'p2_color': '#ffa502',     # Amber Pemain 2
    'border': '#57606f',
}


# ==============================================================================
# HELPER KONVERSI FRAME KE TKINTER IMAGE
# ==============================================================================
def frame_to_tk_image(frame_bgr: np.ndarray, target_w: int, target_h: int):
    """
    Mengubah frame OpenCV BGR menjadi tk.PhotoImage dengan ukuran yang diskalakan.
    Mendukung PIL ImageTk dan fallback native PPM.
    """
    h, w = frame_bgr.shape[:2]
    if target_w != w or target_h != h:
        frame_resized = cv2.resize(frame_bgr, (target_w, target_h), interpolation=cv2.INTER_LINEAR)
    else:
        frame_resized = frame_bgr

    frame_rgb = cv2.cvtColor(frame_resized, cv2.COLOR_BGR2RGB)

    if HAS_PIL:
        img_pil = Image.fromarray(frame_rgb)
        return ImageTk.PhotoImage(image=img_pil)
    else:
        # Fallback PPM 700+ FPS jika Pillow ImageTk belum terinstall
        rh, rw = frame_rgb.shape[:2]
        header = f"P6 {rw} {rh} 255\n".encode('ascii')
        return tk.PhotoImage(data=header + frame_rgb.tobytes())


# ==============================================================================
# APLIKASI UTAMA (MAIN TKINTER APP)
# ==============================================================================
class TangkapNyamukApp(tk.Tk):
    def __init__(self):
        super().__init__()

        self.title("🦟 Tangkap Nyamuk - Desktop Edition")
        self.geometry("1280x820")
        self.minsize(1024, 680)
        self.configure(bg=THEME['bg'])

        # Data & Pengaturan
        self.questions = QuestionManager.load_questions()
        self.camera_index = 0
        self.hit_radius = 115
        self.is_fullscreen = False

        # Inisialisasi Detektor Gestur (MediaPipe Tasks)
        try:
            self.hand_processor = HandProcessor()
        except Exception as e:
            messagebox.showerror(
                "Error Inisialisasi Model",
                f"Gagal memuat model hand_landmarker.task:\n\n{e}\n\n"
                "Pastikan file hand_landmarker.task tersedia di dalam bundle atau di folder aplikasi."
            )
            sys.exit(1)

        # Thread Kamera
        self.camera_thread: Optional[CameraThread] = None

        # State Permainan
        self.game_mode = 'single'  # 'single' atau 'versus'
        self.current_q_idx = 0
        self.score_p1 = 0
        self.score_p2 = 0
        self.mosquitoes: List[Mosquito] = []
        self.feedback_popups: List[FeedbackPopup] = []
        self.game_running = False
        self.versus_transitioning = False
        self.transition_timer = 0.0
        self._loop_after_id = None
        self.canvas_img_id = None

        # Ukuran frame virtual game
        self.game_w = 1280
        self.game_h = 720
        self.tk_image_cache = None

        # Konfigurasi Style ttk
        self._setup_styles()

        # Keyboard shortcuts
        self.bind("<Escape>", self._on_escape_pressed)
        self.bind("<F11>", self._toggle_fullscreen)

        # Container Frame untuk multi-screen
        self.container = tk.Frame(self, bg=THEME['bg'])
        self.container.pack(fill=tk.BOTH, expand=True)
        self.container.grid_rowconfigure(0, weight=1)
        self.container.grid_columnconfigure(0, weight=1)

        # Inisialisasi Layar
        self.screens = {}
        self._init_screens()

        # Tampilkan Menu Utama pertama kali
        self.show_screen("MenuScreen")

        # Protokol saat window ditutup
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _setup_styles(self):
        style = ttk.Style(self)
        style.theme_use('clam')

        # Treeview styling untuk daftar soal
        style.configure(
            "Treeview",
            background=THEME['card_bg'],
            foreground=THEME['text'],
            fieldbackground=THEME['card_bg'],
            rowheight=32,
            font=('Segoe UI', 10)
        )
        style.configure(
            "Treeview.Heading",
            background=THEME['card_dark'],
            foreground=THEME['accent'],
            font=('Segoe UI', 10, 'bold')
        )
        style.map('Treeview', background=[('selected', THEME['primary'])])

    def _init_screens(self):
        # Buat instansiasi setiap layar
        self.screens["MenuScreen"] = self._create_menu_screen()
        self.screens["GameScreen"] = self._create_game_screen()
        self.screens["QuestionsScreen"] = self._create_questions_screen()
        self.screens["SettingsScreen"] = self._create_settings_screen()

        for screen in self.screens.values():
            screen.grid(row=0, column=0, sticky="nsew")

    def show_screen(self, screen_name: str):
        # Jika meninggalkan layar permainan, hentikan kamera
        if screen_name != "GameScreen" and self.game_running:
            self._stop_game()

        screen = self.screens.get(screen_name)
        if screen:
            screen.tkraise()
            if screen_name == "QuestionsScreen":
                self._refresh_question_tree()
            elif screen_name == "MenuScreen":
                self.focus_set()

    def _on_escape_pressed(self, event=None):
        if self.game_running:
            self._stop_game()
            self.show_screen("MenuScreen")

    def _toggle_fullscreen(self, event=None):
        self.is_fullscreen = not self.is_fullscreen
        self.attributes("-fullscreen", self.is_fullscreen)

    def _on_close(self):
        self._stop_game()
        self.destroy()

    # ==========================================================================
    # LAYAR 1: MENU UTAMA
    # ==========================================================================
    def _create_menu_screen(self) -> tk.Frame:
        frame = tk.Frame(self.container, bg=THEME['bg'])

        content = tk.Frame(frame, bg=THEME['bg'])
        content.place(relx=0.5, rely=0.5, anchor=tk.CENTER)

        # Header Title
        title_label = tk.Label(
            content,
            text="🦟 TANGKAP NYAMUK",
            font=('Segoe UI', 32, 'bold'),
            fg=THEME['text'],
            bg=THEME['bg']
        )
        title_label.pack(pady=(0, 5))

        subtitle = tk.Label(
            content,
            text="Game Edukasi Interaktif Berbasis Gestur Tangan (Tkinter Desktop Edition)",
            font=('Segoe UI', 13),
            fg=THEME['accent'],
            bg=THEME['bg']
        )
        subtitle.pack(pady=(0, 25))

        # Card Menu
        card = tk.Frame(content, bg=THEME['card_bg'], padx=30, pady=30, relief=tk.FLAT)
        card.pack(fill=tk.X, expand=True)

        btn_font = ('Segoe UI', 12, 'bold')

        # Tombol Mulai Single Player
        btn_single = tk.Button(
            card,
            text="🎮 Mulai Permainan (1 Pemain)",
            font=btn_font,
            fg="#ffffff",
            bg=THEME['primary'],
            activebackground=THEME['primary_hover'],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=20,
            pady=12,
            cursor="hand2",
            command=lambda: self._start_game('single')
        )
        btn_single.pack(fill=tk.X, pady=6)

        # Tombol Mulai Versus
        btn_versus = tk.Button(
            card,
            text="⚔️ Mode Versus (1 vs 1)",
            font=btn_font,
            fg="#000000",
            bg=THEME['warning'],
            activebackground=THEME['warning_hover'],
            activeforeground="#000000",
            relief=tk.FLAT,
            padx=20,
            pady=12,
            cursor="hand2",
            command=lambda: self._start_game('versus')
        )
        btn_versus.pack(fill=tk.X, pady=6)

        # Tombol Kelola Soal
        btn_questions = tk.Button(
            card,
            text="📝 Kelola Soal",
            font=btn_font,
            fg="#ffffff",
            bg=THEME['success'],
            activebackground=THEME['success_hover'],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=20,
            pady=12,
            cursor="hand2",
            command=lambda: self.show_screen("QuestionsScreen")
        )
        btn_questions.pack(fill=tk.X, pady=6)

        # Tombol Pengaturan
        btn_settings = tk.Button(
            card,
            text="⚙️ Pengaturan Kamera & Sensitivitas",
            font=('Segoe UI', 11),
            fg=THEME['text'],
            bg=THEME['card_dark'],
            activebackground=THEME['border'],
            activeforeground=THEME['text'],
            relief=tk.FLAT,
            padx=20,
            pady=10,
            cursor="hand2",
            command=lambda: self.show_screen("SettingsScreen")
        )
        btn_settings.pack(fill=tk.X, pady=6)

        # Tombol Keluar
        btn_exit = tk.Button(
            card,
            text="✖ Keluar",
            font=('Segoe UI', 11),
            fg=THEME['text_muted'],
            bg=THEME['card_bg'],
            activebackground=THEME['danger'],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=20,
            pady=8,
            cursor="hand2",
            command=self._on_close
        )
        btn_exit.pack(fill=tk.X, pady=(6, 0))

        # Kotak Info Cara Main & Versus
        info_box = tk.Frame(content, bg=THEME['card_dark'], padx=20, pady=15)
        info_box.pack(fill=tk.X, pady=(20, 0))

        info_text = (
            "💡 CARA MAIN:\n"
            "• Gerakkan tangan di depan webcam untuk mengarahkan retikel ke nyamuk.\n"
            "• ✊ Kepalkan tangan untuk menangkap nyamuk dengan jawaban yang benar.\n\n"
            "ℹ️ MODE VERSUS (1 VS 1):\n"
            "• 1 Kamera untuk 2 Pemain! Pemain 1 di sisi KIRI, Pemain 2 di sisi KANAN.\n"
            "• Siapa cepat dan tepat menangkap jawaban, dia yang mendapat poin!"
        )
        lbl_info = tk.Label(
            info_box,
            text=info_text,
            font=('Segoe UI', 9),
            fg=THEME['text_muted'],
            bg=THEME['card_dark'],
            justify=tk.LEFT
        )
        lbl_info.pack(anchor=tk.W)

        return frame

    # ==========================================================================
    # LAYAR 2: PERMAINAN (GAME SCREEN)
    # ==========================================================================
    def _create_game_screen(self) -> tk.Frame:
        frame = tk.Frame(self.container, bg=THEME['bg'])

        # Top HUD (Pertanyaan & Skor) - Ukuran terkunci agar canvas tidak berubah ukuran
        self.hud_frame = tk.Frame(frame, bg=THEME['card_bg'], height=96)
        self.hud_frame.pack(fill=tk.X, side=tk.TOP)
        self.hud_frame.pack_propagate(False)

        # Tombol Keluar di kanan atas
        btn_exit_game = tk.Button(
            self.hud_frame,
            text="✖ Kembali ke Menu",
            font=('Segoe UI', 10, 'bold'),
            fg="#ffffff",
            bg=THEME['danger'],
            activebackground=THEME['danger_hover'],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=14,
            pady=6,
            cursor="hand2",
            command=lambda: self.show_screen("MenuScreen")
        )
        btn_exit_game.pack(side=tk.RIGHT, padx=15, pady=15)

        # Kontainer teks pertanyaan & skor
        hud_left = tk.Frame(self.hud_frame, bg=THEME['card_bg'])
        hud_left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(20, 10), pady=8)

        self.hud_question_lbl = tk.Label(
            hud_left,
            text="Pertanyaan akan muncul di sini...",
            font=('Segoe UI', 14, 'bold'),
            fg=THEME['accent'],
            bg=THEME['card_bg'],
            wraplength=900,
            justify=tk.LEFT
        )
        self.hud_question_lbl.pack(anchor=tk.W)

        # Baris statistik (Skor / Soal / Pemain)
        self.hud_stats_row = tk.Frame(hud_left, bg=THEME['card_bg'])
        self.hud_stats_row.pack(anchor=tk.W, pady=(4, 0))

        self.hud_p1_lbl = tk.Label(
            self.hud_stats_row,
            text="Skor: 0",
            font=('Segoe UI', 11, 'bold'),
            fg=THEME['success'],
            bg=THEME['card_bg']
        )
        self.hud_p1_lbl.pack(side=tk.LEFT, padx=(0, 25))

        self.hud_p2_lbl = tk.Label(
            self.hud_stats_row,
            text="Pemain 2: 0",
            font=('Segoe UI', 11, 'bold'),
            fg=THEME['p2_color'],
            bg=THEME['card_bg']
        )

        self.hud_prog_lbl = tk.Label(
            self.hud_stats_row,
            text="Soal: 1/8",
            font=('Segoe UI', 11),
            fg=THEME['text_muted'],
            bg=THEME['card_bg']
        )
        self.hud_prog_lbl.pack(side=tk.LEFT)

        # Dynamic wraplength adjustment saat ukuran window berubah
        def _on_hud_configure(event):
            new_wrap = max(500, event.width - 240)
            self.hud_question_lbl.configure(wraplength=new_wrap)

        self.hud_frame.bind("<Configure>", _on_hud_configure)

        # Canvas Game untuk menampilkan Video & Nyamuk
        self.game_canvas = tk.Canvas(frame, bg="#000000", highlightthickness=0)
        self.game_canvas.pack(fill=tk.BOTH, expand=True)

        # Bottom Status Bar - Ukuran terkunci
        bottom_bar = tk.Frame(frame, bg=THEME['card_dark'], height=34, padx=15)
        bottom_bar.pack(fill=tk.X, side=tk.BOTTOM)
        bottom_bar.pack_propagate(False)

        lbl_instruct = tk.Label(
            bottom_bar,
            text="✋ Gerakkan tangan untuk mengarahkan retikel · ✊ Kepalkan tangan untuk menangkap · Tekan [ESC] untuk keluar",
            font=('Segoe UI', 9),
            fg=THEME['text_muted'],
            bg=THEME['card_dark']
        )
        lbl_instruct.pack(side=tk.LEFT, pady=6)

        self.lbl_fps = tk.Label(
            bottom_bar,
            text="FPS: 0",
            font=('Segoe UI', 9),
            fg=THEME['accent'],
            bg=THEME['card_dark']
        )
        self.lbl_fps.pack(side=tk.RIGHT, pady=6)

        return frame

    # ==========================================================================
    # LOGIKA MULAI & LOOP PERMAINAN
    # ==========================================================================
    def _start_game(self, mode: str):
        self.questions = QuestionManager.load_questions()
        if not self.questions:
            messagebox.showwarning("Belum Ada Soal", "Daftar soal kosong! Silakan isi soal di menu Kelola Soal.")
            return

        # Batalkan timer loop sebelumnya jika ada
        if self._loop_after_id:
            try:
                self.after_cancel(self._loop_after_id)
            except Exception:
                pass
            self._loop_after_id = None

        self.game_mode = mode
        self.current_q_idx = 0
        self.score_p1 = 0
        self.score_p2 = 0
        self.versus_transitioning = False
        self.transition_timer = 0.0
        self.feedback_popups.clear()
        self.hand_processor.reset()
        self.canvas_img_id = None

        # Update HUD layout berdasarkan mode
        self.hud_p2_lbl.pack_forget()
        if mode == 'versus':
            self.hud_p1_lbl.configure(text="👤 Pemain 1: 0", fg=THEME['p1_color'])
            self.hud_p2_lbl.configure(text="👤 Pemain 2: 0", fg=THEME['p2_color'])
            self.hud_p2_lbl.pack(side=tk.LEFT, padx=(0, 25), after=self.hud_p1_lbl)
        else:
            self.hud_p1_lbl.configure(text="Skor: 0", fg=THEME['success'])

        # Buka kamera jika belum aktif (jika sudah aktif dari ronde sebelumnya, jangan restart agar tidak freeze)
        if not self.camera_thread or not self.camera_thread.running:
            self.camera_thread = CameraThread(camera_index=self.camera_index, width=self.game_w, height=self.game_h)
            if not self.camera_thread.start():
                messagebox.showerror(
                    "Error Kamera",
                    f"Tidak dapat membuka kamera pada index {self.camera_index}.\nPastikan webcam terpasang dan izin kamera aktif."
                )
                return

        self._spawn_mosquitoes()
        self._update_hud()

        self.game_running = True
        self.last_frame_time = time.time()
        self.fps_counter = 0
        self.fps_timer = time.time()

        self.show_screen("GameScreen")
        self._loop_after_id = self.after(16, self._game_loop)

    def _stop_game(self):
        self.game_running = False
        if self._loop_after_id:
            try:
                self.after_cancel(self._loop_after_id)
            except Exception:
                pass
            self._loop_after_id = None

        self.canvas_img_id = None

        if self.camera_thread:
            self.camera_thread.stop()
            self.camera_thread = None

    def _spawn_mosquitoes(self):
        self.mosquitoes.clear()
        if self.current_q_idx >= len(self.questions):
            return

        q = self.questions[self.current_q_idx]
        labels = ['A', 'B', 'C', 'D']

        if self.game_mode == 'versus':
            for i, L in enumerate(labels):
                text_label = f"{L}. {q['a'][i]}"
                self.mosquitoes.append(Mosquito(text_label, i, side='left', width=self.game_w, height=self.game_h))
                self.mosquitoes.append(Mosquito(text_label, i, side='right', width=self.game_w, height=self.game_h))
        else:
            for i, L in enumerate(labels):
                text_label = f"{L}. {q['a'][i]}"
                self.mosquitoes.append(Mosquito(text_label, i, side='center', width=self.game_w, height=self.game_h))

    def _update_hud(self):
        if self.current_q_idx < len(self.questions):
            q = self.questions[self.current_q_idx]
            self.hud_question_lbl.configure(text=f"Q{self.current_q_idx + 1}: {q['q']}")
            self.hud_prog_lbl.configure(text=f"Soal: {self.current_q_idx + 1} / {len(self.questions)}")

            if self.game_mode == 'versus':
                self.hud_p1_lbl.configure(text=f"👤 Pemain 1: {self.score_p1}")
                self.hud_p2_lbl.configure(text=f"👤 Pemain 2: {self.score_p2}")
            else:
                self.hud_p1_lbl.configure(text=f"Skor: {self.score_p1}")

    def _game_loop(self):
        if not self.game_running:
            return

        now = time.time()
        dt = max(0.001, min(0.1, now - self.last_frame_time))
        self.last_frame_time = now

        # Hitung FPS
        self.fps_counter += 1
        if now - self.fps_timer >= 1.0:
            self.lbl_fps.configure(text=f"FPS: {self.fps_counter}")
            self.fps_counter = 0
            self.fps_timer = now

        # Ambil frame terbaru dari CameraThread
        frame = self.camera_thread.get_latest_frame() if self.camera_thread else None
        if frame is None:
            # Placeholder jika kamera sedang menyiapkan frame
            frame = np.zeros((self.game_h, self.game_w, 3), dtype=np.uint8)
            cv2.putText(
                frame, "Menghubungkan ke Webcam...",
                (self.game_w // 2 - 250, self.game_h // 2),
                cv2.FONT_HERSHEY_SIMPLEX, 1.0, (200, 200, 200), 2, cv2.LINE_AA
            )

        # Proses Gestur Tangan (MediaPipe Tasks) dengan mode aktif ('single' atau 'versus')
        hand_states = self.hand_processor.process(frame, mode=self.game_mode)

        # Update Fisika Nyamuk
        for m in self.mosquitoes:
            m.update(dt)

        # Garis pembagi tengah untuk Mode Versus
        if self.game_mode == 'versus':
            cv2.line(frame, (self.game_w // 2, 0), (self.game_w // 2, self.game_h), (87, 202, 254), 2)
            cv2.putText(
                frame, "PEMAIN 1", (40, 45),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (211, 210, 0), 2, cv2.LINE_AA
            )
            cv2.putText(
                frame, "PEMAIN 2", (self.game_w - 170, 45),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (2, 165, 255), 2, cv2.LINE_AA
            )

        # Deteksi Hover dan Gambar Nyamuk
        hovered_mosquitoes = set()
        for hand in hand_states:
            hx, hy = hand['x'], hand['y']
            for m in self.mosquitoes:
                if m.caught:
                    continue
                if self.game_mode == 'versus':
                    if hand['player'] == 'left' and m.side != 'left':
                        continue
                    if hand['player'] == 'right' and m.side != 'right':
                        continue
                dist = math.hypot(m.x - hx, m.y - hy)
                if dist <= self.hit_radius:
                    hovered_mosquitoes.add(m)

        for m in self.mosquitoes:
            m.draw(frame, hovered=(m in hovered_mosquitoes))

        # Interaksi Tangkap Gestur (Hit Detection saat Fist Just Closed)
        if not self.versus_transitioning:
            for hand in hand_states:
                hx, hy = hand['x'], hand['y']
                player = hand['player']

                # Batasi area pemain pada Mode Versus
                if self.game_mode == 'versus':
                    if player == 'left' and hx > self.game_w // 2:
                        continue
                    if player == 'right' and hx < self.game_w // 2:
                        continue

                if hand['just_closed']:
                    closest_m = None
                    min_d = float('inf')

                    for m in self.mosquitoes:
                        if m.caught:
                            continue
                        if self.game_mode == 'versus':
                            if player == 'left' and m.side != 'left':
                                continue
                            if player == 'right' and m.side != 'right':
                                continue

                        d = math.hypot(m.x - hx, m.y - hy)
                        if d <= self.hit_radius and d < min_d:
                            min_d = d
                            closest_m = m

                    if closest_m:
                        self._handle_catch(closest_m, player, hx, hy)

        # Render Retikel Kursor Tangan
        for hand in hand_states:
            hx, hy = hand['x'], hand['y']
            is_fist = hand['fist']
            player = hand['player']

            # Warna retikel: Merah saat mengepal, Cyan (P1/Single) / Oranye (P2) saat terbuka
            if is_fist:
                reticle_color = (87, 71, 255)  # Merah BGR
            else:
                if player == 'single' or player == 'left':
                    reticle_color = (211, 210, 0)  # Cyan
                else:
                    reticle_color = (2, 165, 255)  # Oranye (P2)

            # Lingkaran luar & titik tengah
            cv2.circle(frame, (hx, hy), 36, reticle_color, 3, cv2.LINE_AA)
            cv2.circle(frame, (hx, hy), 4, reticle_color, -1)

            # Garis bidik (crosshairs)
            cv2.line(frame, (hx - 45, hy), (hx - 36, hy), reticle_color, 2)
            cv2.line(frame, (hx + 36, hy), (hx + 45, hy), reticle_color, 2)
            cv2.line(frame, (hx, hy - 45), (hx, hy - 36), reticle_color, 2)
            cv2.line(frame, (hx, hy + 36), (hx, hy + 45), reticle_color, 2)

            # Badge teks status:
            # Pada mode 1 pemain (single), TIDAK menampilkan teks P1/P2
            if is_fist:
                status_text = "✊ TANGKAP!"
            else:
                if player == 'single':
                    status_text = ""  # Bersih tanpa teks P1/P2
                elif player == 'left':
                    status_text = "P1"
                else:
                    status_text = "P2"

            if status_text:
                cv2.putText(
                    frame, status_text, (hx - 35, hy + 55),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, reticle_color, 2, cv2.LINE_AA
                )

        # Update & Gambar Feedback Popups
        self.feedback_popups = [fb for fb in self.feedback_popups if fb.update(dt)]
        for fb in self.feedback_popups:
            fb.draw(frame)

        # Transisi soal berikutnya jika sedang delay
        if self.versus_transitioning:
            self.transition_timer -= dt
            if self.transition_timer <= 0:
                self.versus_transitioning = False
                self._advance_question()
                # Jika soal telah habis, hentikan loop dan tampilkan Game Over dialog
                if self.current_q_idx >= len(self.questions):
                    self.game_running = False
                    if self._loop_after_id:
                        try:
                            self.after_cancel(self._loop_after_id)
                        except Exception:
                            pass
                        self._loop_after_id = None
                    self.after(50, self._show_game_over_dialog)
                    return

        # Tampilkan Frame ke Tkinter Canvas secara efisien (persistent canvas image item)
        canvas_w = self.game_canvas.winfo_width()
        canvas_h = self.game_canvas.winfo_height()

        # Tunggu sampai Tkinter menyelesaikan layout geometri canvas
        if canvas_w < 200 or canvas_h < 200:
            if self.game_running:
                self._loop_after_id = self.after(16, self._game_loop)
            return

        scale = min(canvas_w / self.game_w, canvas_h / self.game_h)
        disp_w = int(self.game_w * scale)
        disp_h = int(self.game_h * scale)
        pos_x = (canvas_w - disp_w) // 2
        pos_y = (canvas_h - disp_h) // 2

        self.tk_image_cache = frame_to_tk_image(frame, disp_w, disp_h)
        if self.canvas_img_id is None:
            self.game_canvas.delete("all")
            self.canvas_img_id = self.game_canvas.create_image(pos_x, pos_y, anchor=tk.NW, image=self.tk_image_cache)
        else:
            self.game_canvas.coords(self.canvas_img_id, pos_x, pos_y)
            self.game_canvas.itemconfig(self.canvas_img_id, image=self.tk_image_cache)

        # Lanjutkan loop frame berikutnya (60 FPS target)
        if self.game_running:
            self._loop_after_id = self.after(16, self._game_loop)

    def _handle_catch(self, mosquito: Mosquito, player: str, hx: int, hy: int):
        q = self.questions[self.current_q_idx]
        is_correct = (mosquito.choice_index == q['correct'])

        mosquito.caught = True

        if is_correct:
            # Suara bell bawaan sistem
            try:
                self.bell()
            except Exception:
                pass

            if self.game_mode == 'versus':
                if player == 'left':
                    self.score_p1 += 1
                    txt = "✓ PEMAIN 1 BENAR! (+1)"
                else:
                    self.score_p2 += 1
                    txt = "✓ PEMAIN 2 BENAR! (+1)"
            else:
                self.score_p1 += 1
                txt = "✓ BENAR! (+1)"

            self.feedback_popups.append(FeedbackPopup(txt, (115, 213, 46), hx, hy - 40))  # Hijau
            self._update_hud()

            # Delay transisi 0.85 detik
            self.versus_transitioning = True
            self.transition_timer = 0.85
        else:
            if self.game_mode == 'versus':
                if player == 'left':
                    self.score_p1 = max(0, self.score_p1 - 1)
                    txt = "✗ PEMAIN 1 SALAH! (-1)"
                else:
                    self.score_p2 = max(0, self.score_p2 - 1)
                    txt = "✗ PEMAIN 2 SALAH! (-1)"
                self.feedback_popups.append(FeedbackPopup(txt, (87, 71, 255), hx, hy - 40))  # Merah
                self._update_hud()
            else:
                txt = "✗ SALAH!"
                self.feedback_popups.append(FeedbackPopup(txt, (87, 71, 255), hx, hy - 40))  # Merah
                self._update_hud()
                self.versus_transitioning = True
                self.transition_timer = 0.85

    def _advance_question(self):
        self.current_q_idx += 1
        if self.current_q_idx < len(self.questions):
            self._spawn_mosquitoes()
            self._update_hud()

    def _show_game_over_dialog(self):
        """Menampilkan dialog hasil permainan modern tanpa blocking loop utama."""
        dialog = tk.Toplevel(self)
        dialog.title("Permainan Selesai")
        dialog.configure(bg=THEME['card_bg'])
        dialog.resizable(False, False)
        dialog.transient(self)
        dialog.grab_set()

        # Posisi di tengah jendela utama
        dialog.geometry("500x380")
        self.update_idletasks()
        rx = self.winfo_x() + (self.winfo_width() - 500) // 2
        ry = self.winfo_y() + (self.winfo_height() - 380) // 2
        dialog.geometry(f"+{max(0, rx)}+{max(0, ry)}")

        content = tk.Frame(dialog, bg=THEME['card_bg'], padx=30, pady=25)
        content.pack(fill=tk.BOTH, expand=True)

        if self.game_mode == 'versus':
            if self.score_p1 > self.score_p2:
                winner_title = "🏆 PEMAIN 1 MENANG!"
                winner_color = THEME['p1_color']
            elif self.score_p2 > self.score_p1:
                winner_title = "🏆 PEMAIN 2 MENANG!"
                winner_color = THEME['p2_color']
            else:
                winner_title = "🤝 PERMAINAN SERI!"
                winner_color = THEME['accent']

            lbl_title = tk.Label(
                content, text=winner_title,
                font=('Segoe UI', 18, 'bold'),
                fg=winner_color, bg=THEME['card_bg']
            )
            lbl_title.pack(pady=(0, 15))

            scores_frame = tk.Frame(content, bg=THEME['card_dark'], padx=20, pady=18)
            scores_frame.pack(fill=tk.X, pady=(0, 20))

            lbl_p1 = tk.Label(
                scores_frame, text=f"👤 Pemain 1: {self.score_p1} poin",
                font=('Segoe UI', 14, 'bold'),
                fg=THEME['p1_color'], bg=THEME['card_dark']
            )
            lbl_p1.pack(pady=4)

            lbl_p2 = tk.Label(
                scores_frame, text=f"👤 Pemain 2: {self.score_p2} poin",
                font=('Segoe UI', 14, 'bold'),
                fg=THEME['p2_color'], bg=THEME['card_dark']
            )
            lbl_p2.pack(pady=4)
        else:
            total = len(self.questions)
            pct = int((self.score_p1 / total) * 100) if total > 0 else 0
            if pct == 100:
                praise = "🎉 Sempurna! Anda menjawab semua soal dengan benar!"
            elif pct >= 75:
                praise = "👏 Hebat! Skor Anda sangat memuaskan!"
            else:
                praise = "💪 Usaha yang bagus! Tingkatkan lagi!"

            lbl_title = tk.Label(
                content, text="🎉 Permainan Selesai!",
                font=('Segoe UI', 18, 'bold'),
                fg=THEME['accent'], bg=THEME['card_bg']
            )
            lbl_title.pack(pady=(0, 10))

            scores_frame = tk.Frame(content, bg=THEME['card_dark'], padx=20, pady=18)
            scores_frame.pack(fill=tk.X, pady=(0, 15))

            lbl_score = tk.Label(
                scores_frame, text=f"Skor Akhir: {self.score_p1} / {total} ({pct}%)",
                font=('Segoe UI', 15, 'bold'),
                fg=THEME['success'], bg=THEME['card_dark']
            )
            lbl_score.pack(pady=4)

            lbl_praise = tk.Label(
                scores_frame, text=praise,
                font=('Segoe UI', 10),
                fg=THEME['text_muted'], bg=THEME['card_dark'], wraplength=420
            )
            lbl_praise.pack(pady=4)

        # Tombol aksi Main Lagi & Menu Utama
        btn_box = tk.Frame(content, bg=THEME['card_bg'])
        btn_box.pack(fill=tk.X, pady=(10, 0))

        def on_replay():
            dialog.destroy()
            self._start_game(self.game_mode)

        def on_menu():
            dialog.destroy()
            self.show_screen("MenuScreen")

        btn_replay = tk.Button(
            btn_box, text="🔁 Main Lagi",
            font=('Segoe UI', 11, 'bold'),
            fg="#ffffff", bg=THEME['primary'],
            activebackground=THEME['primary_hover'],
            activeforeground="#ffffff",
            relief=tk.FLAT, padx=18, pady=10, cursor="hand2",
            command=on_replay
        )
        btn_replay.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 8))

        btn_menu = tk.Button(
            btn_box, text="🏠 Menu Utama",
            font=('Segoe UI', 11),
            fg=THEME['text'], bg=THEME['card_dark'],
            activebackground=THEME['border'],
            activeforeground=THEME['text'],
            relief=tk.FLAT, padx=18, pady=10, cursor="hand2",
            command=on_menu
        )
        btn_menu.pack(side=tk.RIGHT, expand=True, fill=tk.X, padx=(8, 0))

        dialog.protocol("WM_DELETE_WINDOW", on_menu)

    # ==========================================================================
    # LAYAR 3: KELOLA SOAL (QUESTIONS SCREEN)
    # ==========================================================================
    def _create_questions_screen(self) -> tk.Frame:
        frame = tk.Frame(self.container, bg=THEME['bg'], padx=20, pady=15)

        # Header Toolbar
        top_bar = tk.Frame(frame, bg=THEME['bg'])
        top_bar.pack(fill=tk.X, pady=(0, 10))

        lbl_header = tk.Label(
            top_bar,
            text="📝 Manajemen Soal",
            font=('Segoe UI', 18, 'bold'),
            fg=THEME['text'],
            bg=THEME['bg']
        )
        lbl_header.pack(side=tk.LEFT)

        btn_back = tk.Button(
            top_bar,
            text="← Kembali ke Menu",
            font=('Segoe UI', 10, 'bold'),
            fg=THEME['text'],
            bg=THEME['card_dark'],
            activebackground=THEME['border'],
            activeforeground=THEME['text'],
            relief=tk.FLAT,
            padx=14,
            pady=6,
            cursor="hand2",
            command=lambda: self.show_screen("MenuScreen")
        )
        btn_back.pack(side=tk.RIGHT)

        # Toolbar Tombol Aksi (Import, Export, Template, Sample, Hapus)
        toolbar = tk.Frame(frame, bg=THEME['card_bg'], padx=12, pady=10)
        toolbar.pack(fill=tk.X, pady=(0, 15))

        btn_export = tk.Button(
            toolbar,
            text="💾 Export ke JSON",
            font=('Segoe UI', 9, 'bold'),
            fg="#ffffff",
            bg=THEME['primary'],
            activebackground=THEME['primary_hover'],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=10,
            pady=6,
            cursor="hand2",
            command=self._export_questions_dialog
        )
        btn_export.pack(side=tk.LEFT, padx=4)

        btn_import = tk.Button(
            toolbar,
            text="📥 Import dari JSON",
            font=('Segoe UI', 9, 'bold'),
            fg="#ffffff",
            bg=THEME['success'],
            activebackground=THEME['success_hover'],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=10,
            pady=6,
            cursor="hand2",
            command=self._import_questions_dialog
        )
        btn_import.pack(side=tk.LEFT, padx=4)

        btn_template = tk.Button(
            toolbar,
            text="📄 Simpan Template",
            font=('Segoe UI', 9),
            fg="#000000",
            bg=THEME['warning'],
            activebackground=THEME['warning_hover'],
            activeforeground="#000000",
            relief=tk.FLAT,
            padx=10,
            pady=6,
            cursor="hand2",
            command=self._save_template_dialog
        )
        btn_template.pack(side=tk.LEFT, padx=4)

        btn_samples = tk.Button(
            toolbar,
            text="🎲 Muat Contoh Soal",
            font=('Segoe UI', 9),
            fg=THEME['text'],
            bg=THEME['card_dark'],
            activebackground=THEME['border'],
            activeforeground=THEME['text'],
            relief=tk.FLAT,
            padx=10,
            pady=6,
            cursor="hand2",
            command=self._load_sample_questions
        )
        btn_samples.pack(side=tk.LEFT, padx=4)

        btn_clear_all = tk.Button(
            toolbar,
            text="🗑️ Hapus Semua",
            font=('Segoe UI', 9),
            fg="#ffffff",
            bg=THEME['danger'],
            activebackground=THEME['danger_hover'],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=10,
            pady=6,
            cursor="hand2",
            command=self._clear_all_questions
        )
        btn_clear_all.pack(side=tk.RIGHT, padx=4)

        # Kontainer Utama Terbagi 2 Kolom (Kiri: Form Input, Kanan: Tabel Soal)
        body = tk.Frame(frame, bg=THEME['bg'])
        body.pack(fill=tk.BOTH, expand=True)

        # KOLOM KIRI: Form Tambah Soal
        form_card = tk.LabelFrame(
            body,
            text="➕ Tambah Soal Manual",
            font=('Segoe UI', 11, 'bold'),
            fg=THEME['accent'],
            bg=THEME['card_bg'],
            padx=15,
            pady=15
        )
        form_card.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 15))

        lbl_q = tk.Label(form_card, text="Pertanyaan:", font=('Segoe UI', 10, 'bold'), fg=THEME['text'], bg=THEME['card_bg'])
        lbl_q.pack(anchor=tk.W)

        self.form_q_text = tk.Text(form_card, height=4, width=36, font=('Segoe UI', 10), bg=THEME['card_dark'], fg=THEME['text'], insertbackground="#ffffff")
        self.form_q_text.pack(fill=tk.X, pady=(2, 10))

        lbl_opts = tk.Label(
            form_card,
            text="Pilihan Jawaban (Pilih radio untuk jawaban benar):",
            font=('Segoe UI', 9, 'bold'),
            fg=THEME['text'],
            bg=THEME['card_bg']
        )
        lbl_opts.pack(anchor=tk.W, pady=(5, 5))

        self.correct_var = tk.IntVar(value=0)
        self.opt_entries = []

        labels = ['A', 'B', 'C', 'D']
        for i, L in enumerate(labels):
            row = tk.Frame(form_card, bg=THEME['card_bg'])
            row.pack(fill=tk.X, pady=3)

            rb = tk.Radiobutton(
                row,
                text=f"{L}.",
                variable=self.correct_var,
                value=i,
                font=('Segoe UI', 10, 'bold'),
                fg=THEME['accent'],
                bg=THEME['card_bg'],
                activebackground=THEME['card_bg'],
                activeforeground=THEME['accent'],
                selectcolor=THEME['card_dark']
            )
            rb.pack(side=tk.LEFT)

            ent = tk.Entry(
                row,
                font=('Segoe UI', 10),
                bg=THEME['card_dark'],
                fg=THEME['text'],
                insertbackground="#ffffff"
            )
            ent.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(5, 0))
            self.opt_entries.append(ent)

        btn_add = tk.Button(
            form_card,
            text="➕ Tambahkan Soal",
            font=('Segoe UI', 11, 'bold'),
            fg="#ffffff",
            bg=THEME['primary'],
            activebackground=THEME['primary_hover'],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            pady=8,
            cursor="hand2",
            command=self._add_question_from_form
        )
        btn_add.pack(fill=tk.X, pady=(15, 0))

        # KOLOM KANAN: Tabel Daftar Soal
        table_card = tk.LabelFrame(
            body,
            text="📚 Daftar Soal",
            font=('Segoe UI', 11, 'bold'),
            fg=THEME['accent'],
            bg=THEME['card_bg'],
            padx=12,
            pady=12
        )
        table_card.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        cols = ("no", "q", "a", "b", "c", "d", "correct")
        self.q_tree = ttk.Treeview(table_card, columns=cols, show="headings", selectmode="browse")

        self.q_tree.heading("no", text="#")
        self.q_tree.heading("q", text="Pertanyaan")
        self.q_tree.heading("a", text="Opsi A")
        self.q_tree.heading("b", text="Opsi B")
        self.q_tree.heading("c", text="Opsi C")
        self.q_tree.heading("d", text="Opsi D")
        self.q_tree.heading("correct", text="Kunci")

        self.q_tree.column("no", width=35, anchor=tk.CENTER)
        self.q_tree.column("q", width=240, anchor=tk.W)
        self.q_tree.column("a", width=90, anchor=tk.W)
        self.q_tree.column("b", width=90, anchor=tk.W)
        self.q_tree.column("c", width=90, anchor=tk.W)
        self.q_tree.column("d", width=90, anchor=tk.W)
        self.q_tree.column("correct", width=55, anchor=tk.CENTER)

        scroll_y = ttk.Scrollbar(table_card, orient=tk.VERTICAL, command=self.q_tree.yview)
        self.q_tree.configure(yscrollcommand=scroll_y.set)

        self.q_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll_y.pack(side=tk.RIGHT, fill=tk.Y)

        # Baris Bawah Tabel: Info jumlah dan Hapus Soal Terpilih
        table_bottom = tk.Frame(frame, bg=THEME['bg'])
        table_bottom.pack(fill=tk.X, pady=(10, 0))

        self.lbl_q_count = tk.Label(
            table_bottom,
            text="Total Soal: 0",
            font=('Segoe UI', 10, 'bold'),
            fg=THEME['accent'],
            bg=THEME['bg']
        )
        self.lbl_q_count.pack(side=tk.LEFT)

        btn_delete_sel = tk.Button(
            table_bottom,
            text="🗑️ Hapus Soal Terpilih",
            font=('Segoe UI', 10),
            fg="#ffffff",
            bg=THEME['danger'],
            activebackground=THEME['danger_hover'],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=12,
            pady=6,
            cursor="hand2",
            command=self._delete_selected_question
        )
        btn_delete_sel.pack(side=tk.RIGHT)

        return frame

    def _refresh_question_tree(self):
        for item in self.q_tree.get_children():
            self.q_tree.delete(item)

        labels = ['A', 'B', 'C', 'D']
        for i, q in enumerate(self.questions):
            corr_idx = q.get('correct', 0)
            corr_label = labels[corr_idx] if 0 <= corr_idx < 4 else '?'
            self.q_tree.insert(
                "",
                tk.END,
                iid=str(i),
                values=(
                    i + 1,
                    q.get('q', ''),
                    q['a'][0] if len(q.get('a', [])) > 0 else '',
                    q['a'][1] if len(q.get('a', [])) > 1 else '',
                    q['a'][2] if len(q.get('a', [])) > 2 else '',
                    q['a'][3] if len(q.get('a', [])) > 3 else '',
                    corr_label
                )
            )

        self.lbl_q_count.configure(text=f"Total Soal: {len(self.questions)}")

    def _add_question_from_form(self):
        q_text = self.form_q_text.get("1.0", tk.END).strip()
        opts = [e.get().strip() for e in self.opt_entries]
        corr = self.correct_var.get()

        if not q_text:
            messagebox.showwarning("Peringatan", "Pertanyaan tidak boleh kosong!")
            return
        if any(not opt for opt in opts):
            messagebox.showwarning("Peringatan", "Semua 4 pilihan jawaban harus diisi!")
            return

        self.questions.append({
            "q": q_text,
            "a": opts,
            "correct": corr
        })
        QuestionManager.save_questions(self.questions)
        self._refresh_question_tree()

        # Reset form
        self.form_q_text.delete("1.0", tk.END)
        for e in self.opt_entries:
            e.delete(0, tk.END)
        self.correct_var.set(0)

        messagebox.showinfo("Sukses", "✅ Soal baru berhasil ditambahkan!")

    def _delete_selected_question(self):
        sel = self.q_tree.selection()
        if not sel:
            messagebox.showinfo("Info", "Pilih soal yang ingin dihapus pada tabel terlebih dahulu.")
            return

        idx = int(sel[0])
        q_title = self.questions[idx]['q']
        if messagebox.askyesno("Konfirmasi Hapus", f"Hapus soal nomor {idx + 1}?\n\n\"{q_title}\""):
            del self.questions[idx]
            QuestionManager.save_questions(self.questions)
            self._refresh_question_tree()

    def _clear_all_questions(self):
        if not self.questions:
            messagebox.showinfo("Info", "Daftar soal sudah kosong.")
            return

        if messagebox.askyesno("Konfirmasi Hapus Semua", f"⚠️ Hapus SEMUA {len(self.questions)} soal yang ada?\nTindakan ini tidak dapat dibatalkan!"):
            self.questions.clear()
            QuestionManager.save_questions(self.questions)
            self._refresh_question_tree()
            messagebox.showinfo("Sukses", "Semua soal berhasil dihapus.")

    def _load_sample_questions(self):
        if self.questions:
            if not messagebox.askyesno("Muat Contoh Soal", "Ganti soal saat ini dengan 8 contoh soal bawaan?"):
                return
        self.questions = list(DEFAULT_QUESTIONS)
        QuestionManager.save_questions(self.questions)
        self._refresh_question_tree()
        messagebox.showinfo("Sukses", "✅ 8 contoh soal berhasil dimuat!")

    def _export_questions_dialog(self):
        if not self.questions:
            messagebox.showwarning("Peringatan", "Tidak ada soal untuk diexport!")
            return

        file_path = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON Files", "*.json")],
            initialfile=f"soal_tangkap_nyamuk_{int(time.time())}.json"
        )
        if file_path:
            try:
                with open(file_path, 'w', encoding='utf-8') as f:
                    json.dump({"questions": self.questions}, f, ensure_ascii=False, indent=2)
                messagebox.showinfo("Sukses", f"✅ {len(self.questions)} soal berhasil diexport ke:\n{file_path}")
            except Exception as e:
                messagebox.showerror("Error Export", f"Gagal mengexport file:\n{e}")

    def _save_template_dialog(self):
        file_path = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON Files", "*.json")],
            initialfile="template_soal.json"
        )
        if file_path:
            template_data = {
                "questions": [
                    {
                        "q": "Contoh pertanyaan matematika: 5 + 3 = ?",
                        "a": ["6", "7", "8", "9"],
                        "correct": 2
                    },
                    {
                        "q": "Contoh pertanyaan ibukota Indonesia?",
                        "a": ["Jakarta", "Surabaya", "Bandung", "Medan"],
                        "correct": 0
                    }
                ]
            }
            try:
                with open(file_path, 'w', encoding='utf-8') as f:
                    json.dump(template_data, f, ensure_ascii=False, indent=2)
                messagebox.showinfo("Sukses", f"✅ File template berhasil disimpan ke:\n{file_path}\n\nSilakan edit file tersebut lalu import kembali.")
            except Exception as e:
                messagebox.showerror("Error Simpan Template", f"Gagal menyimpan template:\n{e}")

    def _import_questions_dialog(self):
        file_path = filedialog.askopenfilename(
            filetypes=[("JSON Files", "*.json"), ("All Files", "*.*")]
        )
        if not file_path:
            return

        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)

            validated, errors = QuestionManager.validate_questions_data(data)
            if not validated:
                err_msg = "\n".join(errors[:5])
                messagebox.showerror("Import Gagal", f"Tidak ada soal valid yang ditemukan:\n\n{err_msg}")
                return

            # Tampilkan dialog konfirmasi mode import
            replace_or_append = messagebox.askyesno(
                "Opsi Import Soal",
                f"Ditemukan {len(validated)} soal valid.\n\n"
                f"Klik [YES] untuk GANTI SEMUA soal yang ada ({len(self.questions)} soal saat ini).\n"
                f"Klik [NO] untuk MENAMBAHKAN ke soal yang sudah ada."
            )

            if replace_or_append:
                self.questions = validated
            else:
                self.questions.extend(validated)

            QuestionManager.save_questions(self.questions)
            self._refresh_question_tree()
            messagebox.showinfo("Import Sukses", f"✅ Berhasil mengimport {len(validated)} soal!")

        except Exception as e:
            messagebox.showerror("Error Import", f"Gagal membaca file JSON:\n{e}")

    # ==========================================================================
    # LAYAR 4: PENGATURAN (SETTINGS SCREEN)
    # ==========================================================================
    def _create_settings_screen(self) -> tk.Frame:
        frame = tk.Frame(self.container, bg=THEME['bg'], padx=40, pady=30)

        # Header
        top = tk.Frame(frame, bg=THEME['bg'])
        top.pack(fill=tk.X, pady=(0, 20))

        lbl = tk.Label(
            top,
            text="⚙️ Pengaturan Kamera & Sensitivitas",
            font=('Segoe UI', 18, 'bold'),
            fg=THEME['text'],
            bg=THEME['bg']
        )
        lbl.pack(side=tk.LEFT)

        btn_back = tk.Button(
            top,
            text="← Kembali ke Menu",
            font=('Segoe UI', 10, 'bold'),
            fg=THEME['text'],
            bg=THEME['card_dark'],
            activebackground=THEME['border'],
            activeforeground=THEME['text'],
            relief=tk.FLAT,
            padx=14,
            pady=6,
            cursor="hand2",
            command=lambda: self.show_screen("MenuScreen")
        )
        btn_back.pack(side=tk.RIGHT)

        card = tk.Frame(frame, bg=THEME['card_bg'], padx=30, pady=25)
        card.pack(fill=tk.BOTH, expand=True)

        # 1. Pilihan Index Kamera
        lbl_cam = tk.Label(
            card,
            text="Index Kamera Webcam:",
            font=('Segoe UI', 11, 'bold'),
            fg=THEME['accent'],
            bg=THEME['card_bg']
        )
        lbl_cam.pack(anchor=tk.W, pady=(0, 5))

        cam_row = tk.Frame(card, bg=THEME['card_bg'])
        cam_row.pack(anchor=tk.W, pady=(0, 20))

        self.cam_var = tk.IntVar(value=self.camera_index)
        for i in [0, 1, 2]:
            rb = tk.Radiobutton(
                cam_row,
                text=f"Kamera {i}",
                variable=self.cam_var,
                value=i,
                font=('Segoe UI', 10),
                fg=THEME['text'],
                bg=THEME['card_bg'],
                activebackground=THEME['card_bg'],
                activeforeground=THEME['accent'],
                selectcolor=THEME['card_dark']
            )
            rb.pack(side=tk.LEFT, padx=(0, 15))

        # 2. Radius Tangkapan (Hit Radius)
        lbl_rad = tk.Label(
            card,
            text=f"Radius Tangkap (Jangkauan Kepalan ke Nyamuk): {self.hit_radius} px",
            font=('Segoe UI', 11, 'bold'),
            fg=THEME['accent'],
            bg=THEME['card_bg']
        )
        lbl_rad.pack(anchor=tk.W, pady=(0, 5))

        self.lbl_rad_val = lbl_rad
        self.slider_rad = tk.Scale(
            card,
            from_=80,
            to=160,
            orient=tk.HORIZONTAL,
            font=('Segoe UI', 9),
            bg=THEME['card_bg'],
            fg=THEME['text'],
            highlightthickness=0,
            troughcolor=THEME['card_dark'],
            command=self._on_radius_slider_change
        )
        self.slider_rad.set(self.hit_radius)
        self.slider_rad.pack(fill=tk.X, pady=(0, 25))

        # 3. Info Fitur Responsif
        info_card = tk.Frame(card, bg=THEME['card_dark'], padx=20, pady=15)
        info_card.pack(fill=tk.X, pady=(10, 20))

        txt = (
            "🚀 PENINGKATAN RESPONSIF VERSI TKINTER:\n\n"
            "• Thread Kamera Buffer-1: Menghilangkan latensi buffer V4L2 pada Linux.\n"
            "• Zero HTTP Overhead: Tidak ada HTTP polling bolak-balik seperti di Flask.\n"
            "• Adaptive Smoothing: Pelacakan tangan instan saat gerakan cepat, bebas jitter saat diam.\n"
            "• Deteksi Kepalan Presisi: Menganalisis sudut sendi artikulasi jari secara real-time."
        )
        tk.Label(info_card, text=txt, font=('Segoe UI', 9), fg=THEME['text_muted'], bg=THEME['card_dark'], justify=tk.LEFT).pack(anchor=tk.W)

        # Tombol Simpan
        btn_save = tk.Button(
            card,
            text="💾 Simpan Pengaturan",
            font=('Segoe UI', 11, 'bold'),
            fg="#ffffff",
            bg=THEME['primary'],
            activebackground=THEME['primary_hover'],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=25,
            pady=10,
            cursor="hand2",
            command=self._save_settings
        )
        btn_save.pack(anchor=tk.W)

        return frame

    def _on_radius_slider_change(self, val):
        self.hit_radius = int(val)
        self.lbl_rad_val.configure(text=f"Radius Tangkap (Jangkauan Kepalan ke Nyamuk): {self.hit_radius} px")

    def _save_settings(self):
        self.camera_index = self.cam_var.get()
        self.hit_radius = int(self.slider_rad.get())
        messagebox.showinfo("Sukses", "✅ Pengaturan berhasil disimpan!")
        self.show_screen("MenuScreen")


# ==============================================================================
# MAIN ENTRY POINT
# ==============================================================================
if __name__ == '__main__':
    # Pastikan direktori kerja mengarah ke folder aplikasi (bukan temp _MEIPASS saat frozen)
    os.chdir(get_app_dir())

    app = TangkapNyamukApp()
    app.mainloop()
