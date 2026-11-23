let questions = [];
let currentQIndex = 0;
let score = 0, p1Score = 0, p2Score = 0;
let gameMode = 'single';
let mosquitoes = [];
let gameRunning = false;
let versusTransitioning = false;
let prevFist = { left: false, right: false };
let pendingImport = null;

const SAMPLE_QUESTIONS = [
  { q:"Berapa hasil dari 7 + 5?", a:["10","11","12","13"], correct:2 },
  { q:"Ibukota Indonesia adalah?", a:["Surabaya","Jakarta","Bandung","Medan"], correct:1 },
  { q:"Hewan yang berkokok adalah?", a:["Sapi","Kucing","Ayam","Bebek"], correct:2 },
  { q:"Warna bendera Indonesia?", a:["Merah Putih","Biru Putih","Hijau Kuning","Merah Kuning"], correct:0 },
  { q:"Planet terdekat dari Matahari?", a:["Venus","Bumi","Merkurius","Mars"], correct:2 },
  { q:"Bahasa resmi Brasil?", a:["Spanyol","Portugis","Inggris","Prancis"], correct:1 },
  { q:"1 tahun ada berapa hari?", a:["360","365","370","355"], correct:1 },
  { q:"Siapa penemu lampu pijar?", a:["Newton","Einstein","Edison","Tesla"], correct:2 }
];

const canvas = document.getElementById('gameCanvas');
const ctx = canvas.getContext('2d');

function resizeCanvas() {
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
}
window.addEventListener('resize', resizeCanvas);

function showScreen(id) {
    document.querySelectorAll('.screen').forEach(s => s.classList.remove('active'));
    document.getElementById(id).classList.add('active');
    if (id === 'questionScreen') fetchQuestions();
}

async function fetchQuestions() {
    try {
        const res = await fetch('/api/questions');
        questions = await res.json();
        renderQuestionList();
    } catch (e) {
        console.error("Gagal mengambil soal:", e);
    }
}

function renderQuestionList() {
    const qList = document.getElementById('qList');
    const qCount = document.getElementById('qCount');
    if (qCount) qCount.textContent = questions.length;
    if (!qList) return;

    if (questions.length === 0) {
        qList.innerHTML = '<div class="no-questions">Belum ada soal. Silakan buat soal atau import dari file JSON.</div>';
        return;
    }

    qList.innerHTML = questions.map((q, i) => `
        <div class="q-item">
            <div style="flex:1;">
                <b>${i + 1}. ${escapeHtml(q.q)}</b><br>
                <small style="opacity:.8;">
                    ${q.a.map((ans, j) => `<span style="color:${j === q.correct ? '#2ed573' : '#fff'}">${String.fromCharCode(65 + j)}. ${escapeHtml(ans)}${j === q.correct ? ' ✓' : ''}</span>`).join(' · ')}
                </small>
            </div>
            <button class="btn-delete" onclick="deleteQuestion(${i})">🗑️ Hapus</button>
        </div>
    `).join('');
}

function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}

async function syncQuestionsToServer() {
    await fetch('/api/questions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(questions)
    });
    fetchQuestions();
}

async function addQuestion() {
    const q = document.getElementById('qText').value.trim();
    const a = [0, 1, 2, 3].map(i => document.getElementById('a' + i).value.trim());
    const correct = document.querySelector('input[name=correct]:checked');

    if (!q || a.some(x => !x) || !correct) return alert('Lengkapi semua field dan pilih jawaban yang benar!');

    questions.push({ q, a, correct: parseInt(correct.value) });
    await syncQuestionsToServer();
    document.getElementById('qText').value = '';
    [0, 1, 2, 3].forEach(i => document.getElementById('a' + i).value = '');
    document.querySelectorAll('input[name=correct]').forEach(r => r.checked = false);
    alert('✅ Soal berhasil ditambahkan!');
}

async function deleteQuestion(i) {
    if (!confirm(`Hapus soal nomor ${i + 1}?\n\n"${questions[i].q}"`)) return;
    questions.splice(i, 1);
    await syncQuestionsToServer();
}

/* ================= IMPORT / EXPORT JSON ================= */
function exportQuestions() {
    if (questions.length === 0) return alert('Belum ada soal untuk diexport!');
    const data = { questions: questions };
    const json = JSON.stringify(data, null, 2);
    const blob = new Blob([json], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `soal_tangkap_nyamuk_${Date.now()}.json`;
    a.click();
    URL.revokeObjectURL(url);
    alert(`✅ ${questions.length} soal berhasil diexport!`);
}

function downloadTemplate() {
    const template = {
        questions: [
            { q: "Contoh pertanyaan di sini?", a: ["Pilihan A", "Pilihan B", "Pilihan C", "Pilihan D"], correct: 0 },
            { q: "Pertanyaan kedua?", a: ["Jawaban 1", "Jawaban 2", "Jawaban 3", "Jawaban 4"], correct: 2 }
        ]
    };
    const json = JSON.stringify(template, null, 2);
    const blob = new Blob([json], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'template_soal.json';
    a.click();
    URL.revokeObjectURL(url);
    alert('✅ Template berhasil didownload! Edit file tersebut lalu import kembali.');
}

function importQuestions(event) {
    const file = event.target.files[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (e) => {
        try {
            const data = JSON.parse(e.target.result);
            if (!data.questions || !Array.isArray(data.questions)) {
                throw new Error('Format tidak valid: harus ada properti "questions" berupa array');
            }

            const validated = [];
            const errors = [];
            data.questions.forEach((q, i) => {
                if (!q.q || typeof q.q !== 'string') {
                    errors.push(`Soal ${i + 1}: pertanyaan tidak valid`);
                    return;
                }
                if (!Array.isArray(q.a) || q.a.length !== 4) {
                    errors.push(`Soal ${i + 1}: harus ada tepat 4 pilihan jawaban`);
                    return;
                }
                if (q.a.some(a => !a || typeof a !== 'string')) {
                    errors.push(`Soal ${i + 1}: pilihan jawaban tidak boleh kosong`);
                    return;
                }
                if (q.correct === undefined || ![0, 1, 2, 3].includes(q.correct)) {
                    errors.push(`Soal ${i + 1}: jawaban benar harus 0, 1, 2, atau 3`);
                    return;
                }
                validated.push({ q: String(q.q), a: q.a.map(String), correct: q.correct });
            });

            if (validated.length === 0) {
                throw new Error('Tidak ada soal valid yang bisa diimport\n\n' + errors.join('\n'));
            }

            showPreview(validated, errors);
        } catch (err) {
            alert('❌ Gagal membaca file JSON:\n\n' + err.message);
        }
    };
    reader.readAsText(file);
    event.target.value = '';
}

function showPreview(validated, errors) {
    pendingImport = validated;
    const modal = document.getElementById('previewModal');
    const title = document.getElementById('previewTitle');
    const msg = document.getElementById('previewMessage');
    const list = document.getElementById('previewList');

    title.textContent = `📥 Preview Import (${validated.length} soal)`;

    let msgHtml = '';
    if (errors.length > 0) {
        msgHtml += `<div class="preview-error">
      <b>⚠️ ${errors.length} soal dilewati karena tidak valid:</b><br>
      ${errors.slice(0, 5).map(e => '• ' + e).join('<br>')}
      ${errors.length > 5 ? `<br>... dan ${errors.length - 5} lainnya` : ''}
    </div>`;
    }
    msgHtml += `<div class="preview-success">
    ✅ <b>${validated.length} soal valid</b> siap diimport<br>
    <small>Soal saat ini: ${questions.length} buah</small>
  </div>`;
    msg.innerHTML = msgHtml;

    list.innerHTML = validated.slice(0, 10).map((q, i) => `
    <div class="preview-item">
      <b>${i + 1}. ${escapeHtml(q.q)}</b><br>
      <small style="opacity:.8;">
        Jawaban benar: <span style="color:#2ed573;">${String.fromCharCode(65 + q.correct)}. ${escapeHtml(q.a[q.correct])}</span>
      </small>
    </div>
  `).join('') + (validated.length > 10 ? `<p style="text-align:center; opacity:.7; margin-top:10px;">... dan ${validated.length - 10} soal lainnya</p>` : '');

    modal.classList.add('active');
}

async function confirmImport(mode) {
    if (!pendingImport) return;

    if (mode === 'replace') {
        if (!confirm(`⚠️ Ganti semua soal yang ada (${questions.length} soal) dengan ${pendingImport.length} soal baru?\n\nTindakan ini tidak bisa dibatalkan!`)) return;
        questions = pendingImport;
    } else {
        questions = questions.concat(pendingImport);
    }

    await syncQuestionsToServer();
    closePreview();
    alert(`✅ ${pendingImport.length} soal berhasil diimport!`);
    pendingImport = null;
}

function closePreview() {
    document.getElementById('previewModal').classList.remove('active');
    pendingImport = null;
}

async function loadSampleQuestions() {
    if (questions.length > 0) {
        if (!confirm(`⚠️ Ganti semua soal yang ada (${questions.length} soal) dengan contoh soal?\n\nTindakan ini tidak bisa dibatalkan!`)) return;
    }
    questions = [...SAMPLE_QUESTIONS];
    await syncQuestionsToServer();
    alert(`✅ ${SAMPLE_QUESTIONS.length} contoh soal berhasil dimuat!`);
}

async function clearAllQuestions() {
    if (questions.length === 0) return alert('Tidak ada soal untuk dihapus.');
    if (!confirm(`⚠️ Hapus SEMUA ${questions.length} soal?\n\nTindakan ini tidak bisa dibatalkan!`)) return;
    questions = [];
    await syncQuestionsToServer();
    alert('✅ Semua soal berhasil dihapus.');
}

/* ================= NYAMUK CLASS ================= */
class Mosquito {
    constructor(label, side = 'center') {
        this.label = label;
        this.side = side;
        const W = canvas.width;
        const H = canvas.height;

        if (side === 'left') {
            this.x = Math.random() * W * 0.42 + W * 0.03;
        } else if (side === 'right') {
            this.x = W * 0.55 + Math.random() * W * 0.42;
        } else {
            this.x = Math.random() * W * 0.8 + W * 0.1;
        }

        this.y = Math.random() * H * 0.5 + H * 0.25;
        this.vx = (Math.random() - 0.5) * 3;
        this.vy = (Math.random() - 0.5) * 2;
        this.wingPhase = 0;
        this.caught = false;
    }

    update() {
        if (this.caught) return;
        this.x += this.vx;
        this.y += this.vy;

        let minX = 30, maxX = canvas.width - 30;
        if (this.side === 'left') { minX = 30; maxX = canvas.width * 0.48; }
        else if (this.side === 'right') { minX = canvas.width * 0.52; maxX = canvas.width - 30; }

        if (this.x < minX || this.x > maxX) this.vx *= -1;
        if (this.y < canvas.height * 0.15 || this.y > canvas.height * 0.85) this.vy *= -1;

        this.wingPhase += 0.4;
    }

    draw() {
        if (this.caught) return;
        ctx.save();
        ctx.translate(this.x, this.y);

        ctx.fillStyle = '#2c2c2c';
        ctx.beginPath();
        ctx.ellipse(0, 0, 18, 10, 0, 0, Math.PI * 2);
        ctx.fill();

        const wingY = Math.sin(this.wingPhase) * 8;
        ctx.fillStyle = 'rgba(200,220,255,0.6)';
        ctx.beginPath();
        ctx.ellipse(-5, -10 + wingY, 18, 8, -0.3, 0, Math.PI * 2);
        ctx.fill();
        ctx.beginPath();
        ctx.ellipse(5, -10 - wingY, 18, 8, 0.3, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = '#feca57';
        ctx.font = 'bold 22px Segoe UI';
        ctx.textAlign = 'center';
        ctx.fillText(this.label, 0, -25);
        ctx.restore();
    }
}

function spawnMosquitoes() {
    mosquitoes = [];
    const q = questions[currentQIndex];
    if (!q) return;
    const labels = ['A', 'B', 'C', 'D'];

    if (gameMode === 'versus') {
        labels.forEach((L, i) => {
            mosquitoes.push(new Mosquito(L + '.' + q.a[i], 'left'));
            mosquitoes.push(new Mosquito(L + '.' + q.a[i], 'right'));
        });
    } else {
        labels.forEach((L, i) => {
            mosquitoes.push(new Mosquito(L + '.' + q.a[i], 'center'));
        });
    }
}

function showFeedback(text, type, x, y) {
    const el = document.createElement('div');
    el.className = `feedback ${type}`;
    el.textContent = text;
    el.style.left = x + 'px';
    el.style.top = y + 'px';
    document.getElementById('gameArea').appendChild(el);
    setTimeout(() => el.remove(), 800);
}

/* ================= GAME LOGIC ================= */
async function startGame(mode) {
    await fetchQuestions();
    if (questions.length === 0) return alert('Belum ada soal! Silakan buat soal terlebih dahulu.');

    gameMode = mode;
    currentQIndex = 0;
    score = 0; p1Score = 0; p2Score = 0;
    versusTransitioning = false;
    gameRunning = true;

    showScreen('gameScreen');
    resizeCanvas();

    const versusHud = document.getElementById('versusHud');
    const hudStats = document.getElementById('hudStats');

    if (mode === 'versus') {
        versusHud.style.display = 'block';
        hudStats.style.display = 'none';
    } else {
        versusHud.style.display = 'none'; // Sembunyikan Player 1 & Player 2 di mode Single
        hudStats.style.display = 'flex';
    }

    spawnMosquitoes();
    updateHUD();
    gameLoop();
}

function updateHUD() {
    const q = questions[currentQIndex];
    if (q) document.getElementById('qDisplay').textContent = q.q;

    if (gameMode === 'single') {
        document.getElementById('scoreDisplay').textContent = score;
        document.getElementById('qProg').textContent = `${currentQIndex + 1}/${questions.length}`;
    } else {
        document.getElementById('p1Score').textContent = p1Score;
        document.getElementById('p2Score').textContent = p2Score;
        document.getElementById('qProgVersus').textContent = `${currentQIndex + 1}/${questions.length}`;
    }
}

async function gameLoop() {
    if (!gameRunning) return;

    ctx.clearRect(0, 0, canvas.width, canvas.height);

    if (gameMode === 'versus') {
        ctx.strokeStyle = '#feca57';
        ctx.lineWidth = 4;
        ctx.beginPath();
        ctx.moveTo(canvas.width / 2, 0);
        ctx.lineTo(canvas.width / 2, canvas.height);
        ctx.stroke();
    }

    mosquitoes.forEach(m => { m.update(); m.draw(); });

    try {
        const res = await fetch('/api/gesture_data');
        const handStates = await res.json();

        handStates.forEach(hand => {
            const normX = (hand.x / 1280) * canvas.width;
            const normY = (hand.y / 720) * canvas.height;

            if (gameMode === 'versus') {
                if (hand.player === 'left' && normX > canvas.width / 2) return;
                if (hand.player === 'right' && normX < canvas.width / 2) return;
            }

            ctx.save();
            ctx.strokeStyle = hand.fist ? '#ff6b6b' : '#48dbfb';
            ctx.lineWidth = 4;
            ctx.fillStyle = hand.fist ? 'rgba(255,107,107,0.3)' : 'rgba(72,219,251,0.2)';
            ctx.beginPath();
            ctx.arc(normX, normY, 35, 0, Math.PI * 2);
            ctx.fill();
            ctx.stroke();

            if (hand.fist) {
                ctx.fillStyle = '#fff';
                ctx.font = 'bold 24px Segoe UI';
                ctx.textAlign = 'center';
                ctx.fillText('✊', normX, normY + 8);
            }
            ctx.restore();

            const isNewFist = hand.fist && !prevFist[hand.player];
            if (isNewFist && !versusTransitioning) {
                let closest = null, minD = 120;
                mosquitoes.forEach(m => {
                    if (m.caught) return;
                    if (gameMode === 'versus') {
                        if (hand.player === 'left' && m.side !== 'left') return;
                        if (hand.player === 'right' && m.side !== 'right') return;
                    }
                    const d = Math.hypot(m.x - normX, m.y - normY);
                    if (d < minD) { minD = d; closest = m; }
                });

                if (closest) {
                    handleAnswer(closest, hand.player, normX, normY);
                }
            }
            prevFist[hand.player] = hand.fist;
        });
    } catch (err) {
        console.error("Gagal mendapatkan koordinat tangan:", err);
    }

    requestAnimationFrame(gameLoop);
}

function handleAnswer(mosquito, player, px, py) {
    const q = questions[currentQIndex];
    if (!q) return;

    const letter = mosquito.label[0];
    const idx = letter.charCodeAt(0) - 65;
    const isCorrect = idx === q.correct;

    if (gameMode === 'single') {
        if (isCorrect) {
            score++;
            showFeedback('✓ BENAR!', 'correct', px, py);
        } else {
            showFeedback('✗ SALAH', 'wrong', px, py);
        }
        mosquito.caught = true;
        updateHUD();
        setTimeout(nextQuestion, 1000);
    } else {
        if (isCorrect) {
            versusTransitioning = true;
            if (player === 'left') p1Score++;
            else p2Score++;

            showFeedback('✓ BENAR!', 'correct', px, py);
            mosquito.caught = true;
            updateHUD();

            setTimeout(() => {
                currentQIndex++;
                if (currentQIndex >= questions.length) {
                    endGame();
                } else {
                    updateHUD();
                    spawnMosquitoes();
                    versusTransitioning = false;
                }
            }, 1000);
        } else {
            showFeedback('✗ SALAH', 'wrong', px, py);
            if (player === 'left') p1Score = Math.max(0, p1Score - 1);
            else p2Score = Math.max(0, p2Score - 1);
            updateHUD();
        }
    }
}

function nextQuestion() {
    currentQIndex++;
    if (currentQIndex >= questions.length) {
        endGame();
        return;
    }
    updateHUD();
    spawnMosquitoes();
}

function endGame() {
    gameRunning = false;
    if (gameMode === 'single') {
        alert(`🎉 Permainan Selesai!\nSkor Akhir: ${score}/${questions.length}`);
    } else {
        let winner = p1Score > p2Score ? '🏆 Pemain 1 Menang!' :
                     p2Score > p1Score ? '🏆 Pemain 2 Menang!' : '🤝 Seri!';
        alert(`⚔️ Hasil Versus:\n\nPemain 1: ${p1Score}\nPemain 2: ${p2Score}\n\n${winner}`);
    }
    exitGame();
}

function exitGame() {
    gameRunning = false;
    showScreen('menuScreen');
}
