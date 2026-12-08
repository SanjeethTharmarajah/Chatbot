"""
Floating Alien Voice Assistant for Windows 10/11.
Transparent, frameless, always-on-top desktop avatar; click to pause/resume listening,
right-click for controls. Uses local Whisper, Ollama and Kokoro.
"""
import os, sys
base = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else __file__)
python_exe = os.path.join(base, "python_embed", "python.exe")
from pathlib import Path
os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")

# Windowed (no-console) EXEs have sys.stdout/sys.stderr == None, which makes tqdm,
# huggingface_hub, torch and kokoro crash with TypeError. Send both to a log file.
if sys.stdout is None or sys.stderr is None or getattr(sys, "frozen", False):
    try:
        _log_dir = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
        _log_file = open(_log_dir / "sanjaybot.log", "a", buffering=1, encoding="utf-8", errors="replace")
    except Exception:
        import tempfile
        _log_file = open(Path(tempfile.gettempdir()) / "sanjaybot.log", "a", buffering=1, encoding="utf-8", errors="replace")
    sys.stdout = _log_file
    sys.stderr = _log_file


def resource_path(*parts):
    """Return a resource path for both normal Python and PyInstaller builds."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return root.joinpath(*parts)


# These MUST be set before huggingface_hub / transformers / kokoro are imported
# (it reads them once at import time). Setting them later, as the old code did
# inside load_models(), is silently ignored, so the bundled Kokoro files were
# never found in the built EXE.
if getattr(sys, "frozen", False):
    _bundled_cache = str(resource_path("kokoro_cache"))
    os.environ["HF_HOME"] = _bundled_cache
    os.environ["HF_HUB_CACHE"] = _bundled_cache
    os.environ["HUGGINGFACE_HUB_CACHE"] = _bundled_cache
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

import time, queue, threading, re, webbrowser, urllib.parse, subprocess, shutil, traceback
from datetime import datetime

import numpy as np
import requests
import sounddevice as sd
import webrtcvad
import pyautogui

from PySide6.QtCore import Qt, QTimer, Signal, QObject, QPoint
from PySide6.QtGui import QPainter, QPixmap, QColor, QPen, QBrush, QRadialGradient
from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QMenu
import librosa


def detach_windows_console():
    """Detach only this process from an attached console; cannot close its parent shell."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.FreeConsole()
        except Exception:
            pass
AVATAR_IMAGE = resource_path("babyallien.png")
WHISPER_MODEL_PATH = resource_path("whisper_model")

OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
OLLAMA_MODEL = "llama3.2:3b"
WHISPER_MODEL = str(WHISPER_MODEL_PATH)
WHISPER_DEVICE = "cpu"
WHISPER_COMPUTE = "int8"
MIC_RATE = 16000
FRAME_MS = 20
FRAME_SAMPLES = MIC_RATE * FRAME_MS // 1000
SILENCE_END_MS = 900
MIN_SPEECH_MS = 300
MAX_UTTERANCE_SECONDS = 18
TTS_RATE = 24000
TTS_VOICE = "af_sky"
TTS_SPEED = 1.12
SYSTEM_PROMPT = (
    "You are MILO, a helpful, friendly desktop AI assistant. "
    "Speak naturally and conversationally. Keep spoken answers concise unless "
    "the user asks for detail. Never claim to have performed an action unless "
    "this program actually did it. "
    "For current facts, recent events, or facts you cannot confidently answer, "
    "respond with [NEED_WEB_SEARCH] followed by a short search query. "
    "Never pretend you searched the internet if no search was performed."
)

def log(*args):
    """print() that never raises, even when no console/stdout is attached."""
    try:
        print(*args, flush=True)
    except Exception:
        pass


def find_kokoro_files():
    """Locate the bundled Kokoro config, weights and voice; None if not found."""
    for cache in (resource_path("kokoro_cache"), resource_path(".build_hf_cache")):
        snaps = cache / "models--hexgrad--Kokoro-82M" / "snapshots"
        if not snaps.is_dir():
            continue
        for snap in sorted(snaps.iterdir()):
            cfg = snap / "config.json"
            mdl = snap / "kokoro-v1_0.pth"
            voice = snap / "voices" / (TTS_VOICE + ".pt")
            if cfg.is_file() and mdl.is_file() and voice.is_file():
                return cfg, mdl, voice
    return None


def find_ollama_exe():
    exe = shutil.which("ollama")
    if exe:
        return exe
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", "")):
        if not base:
            continue
        for sub_path in (("Programs", "Ollama"), ("Ollama",)):
            candidate = Path(base).joinpath(*sub_path, "ollama.exe")
            if candidate.is_file():
                return str(candidate)
    return None


def kill_process_tree(proc):
    """Kill a process we started AND everything it spawned (ollama runner etc.)."""
    if proc is None or proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            proc.terminate()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


class Bus(QObject):
    status = Signal(str)
    user = Signal(str)
    assistant = Signal(str)
    error = Signal(str)
    audio_level = Signal(float)
    listening = Signal(bool)
    speaking = Signal(bool)
    ready = Signal()
    quit_requested = Signal()
    resume_requested = Signal()

class FloatingAlien(QWidget):
    """Transparent image-only desktop avatar with audio-reactive mouth."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(245, 250)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.pixmap = QPixmap(str(AVATAR_IMAGE))
        self.level = 0.0
        self.target_level = 0.0
        self.talking = False
        self.listening = False
        self.blink = 0.0
        self._press_pos = None
        self._dragging = False
        self.anim = QTimer(self)
        self.anim.timeout.connect(self.animate)
        self.anim.start(25)
        if self.pixmap.isNull():
            raise FileNotFoundError(
                f"Alien image not found: {AVATAR_IMAGE}. Keep the PNG beside app.py."
            )

    def set_state(self, listening=None, talking=None):
        if listening is not None:
            self.listening = listening
        if talking is not None:
            self.talking = talking
            if not talking:
                self.target_level = 0.0
        self.update()

    def set_level(self, value):
        self.target_level = float(np.clip(value, 0.0, 1.0))

    def animate(self):
        self.level += (self.target_level - self.level) * 0.48
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        fitted = self.pixmap.scaled(
            self.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation
        )
        x = (self.width() - fitted.width()) / 2
        y = (self.height() - fitted.height()) / 2
        p.drawPixmap(int(x), int(y), fitted)

        # Mouth overlay sits over the alien's original small smile.
        # It opens in sync with the actual Kokoro playback audio level.
        w, h = fitted.width(), fitted.height()
        cx, cy = x + w * 0.508, y + h * 0.480
        mouth_w = w * 0.12
        openness = 3.0 + self.level * h * 0.14

        if self.talking and self.level > 0.015:
            p.setPen(QPen(QColor(27, 25, 38, 225), max(1.0, w * 0.004)))
            p.setBrush(QColor(34, 13, 26, 245))
            p.drawEllipse(int(cx-mouth_w/2), int(cy-openness/2),
                          int(mouth_w), max(2, int(openness)))
            if self.level > 0.22:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(155, 67, 86, 210))
                p.drawEllipse(int(cx-mouth_w*0.22), int(cy+openness*0.12),
                              max(2, int(mouth_w*0.44)), max(2, int(openness*0.22)))

        # A faint cyan halo indicates active listening without adding a window.
        if self.listening:
            p.setPen(QPen(QColor(65, 225, 255, 115), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(4, 4, self.width()-8, self.height()-8)
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            self._dragging = False
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            self.window().show_context_menu(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event):
        if self._press_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            delta = event.globalPosition().toPoint() - self._press_pos
            if delta.manhattanLength() > 5:
                self._dragging = True
                self.window().move(self.window().pos() + delta)
                self._press_pos = event.globalPosition().toPoint()
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if not self._dragging:
                self.window().toggle_listening()
            self._press_pos = None
            self._dragging = False
            event.accept()

class ContinuousListener(threading.Thread):
    """Collect 20 ms microphone frames and detect completed speech with WebRTC VAD."""
    def __init__(self, on_utterance, on_level, stop_event):
        super().__init__(daemon=True)
        self.on_utterance, self.on_level, self.stop_event = on_utterance, on_level, stop_event
        self.vad = webrtcvad.Vad(2)
        self.frames = queue.Queue(maxsize=100)

    def run(self):
        def callback(indata, frames, time_info, status):
            pcm = np.clip(indata[:, 0] * 32767, -32768, 32767).astype(np.int16)
            try: self.frames.put_nowait(pcm.tobytes())
            except queue.Full: pass
        try:
            with sd.InputStream(samplerate=MIC_RATE, channels=1, dtype="float32",
                                blocksize=FRAME_SAMPLES, callback=callback):
                self._consume()
        except Exception as e:
            self.on_utterance(None, str(e))

    def _consume(self):
        active, speech_frames, silence_frames = False, [], 0
        max_frames = int(MAX_UTTERANCE_SECONDS * 1000 / FRAME_MS)
        silence_limit, min_frames = SILENCE_END_MS // FRAME_MS, MIN_SPEECH_MS // FRAME_MS
        while not self.stop_event.is_set():
            try: frame = self.frames.get(timeout=0.2)
            except queue.Empty: continue
            audio = np.frombuffer(frame, dtype=np.int16).astype(np.float32) / 32768
            rms = float(np.sqrt(np.mean(audio*audio) + 1e-10))
            self.on_level(min(1.0, rms*8))
            voiced = self.vad.is_speech(frame, MIC_RATE)
            if voiced:
                active = True
                speech_frames.append(frame)
                silence_frames = 0
            elif active:
                speech_frames.append(frame)
                silence_frames += 1
            if active and (silence_frames >= silence_limit or len(speech_frames) >= max_frames):
                if len(speech_frames) >= min_frames:
                    pcm = b"".join(speech_frames)
                    self.on_utterance(np.frombuffer(pcm, dtype=np.int16).astype(np.float32)/32768, None)
                active, speech_frames, silence_frames = False, [], 0


class StatusBalloon(QWidget):
    """Small floating speech balloon shown above the alien for status updates."""
    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Tool |
                         Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint |
                         Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.message = "Starting SANJAYBOT..."
        self.setFixedSize(300, 76)
        self.hide()

        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.hide)

    def show_message(self, message, duration=4200):
        self.message = str(message)
        self.adjustSize()
        self.update()
        self.show()
        self.raise_()
        self.hide_timer.start(duration)

    def adjustSize(self):
        # Keep the balloon compact while allowing longer status messages.
        fm = self.fontMetrics()
        rect = fm.boundingRect(0, 0, 270, 1000,
                               Qt.TextFlag.TextWordWrap, self.message)
        height = max(68, min(190, rect.height() + 34))
        self.setFixedSize(300, height)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        body = self.rect().adjusted(2, 2, -2, -13)
        painter.setPen(QPen(QColor(76, 224, 255, 235), 1.6))
        painter.setBrush(QColor(5, 22, 43, 238))
        painter.drawRoundedRect(body, 15, 15)

        # Small speech-balloon pointer at the bottom centre.
        cx = self.width() // 2
        tail = [
            QPoint(cx - 9, body.bottom() - 1),
            QPoint(cx, self.height() - 2),
            QPoint(cx + 9, body.bottom() - 1),
        ]
        painter.setPen(QPen(QColor(76, 224, 255, 235), 1.4))
        painter.setBrush(QColor(5, 22, 43, 245))
        from PySide6.QtGui import QPolygon
        painter.drawPolygon(QPolygon(tail))

        painter.setPen(QColor(235, 250, 255))
        text_rect = body.adjusted(13, 8, -13, -6)
        painter.drawText(text_rect,
                         int(Qt.AlignmentFlag.AlignCenter |
                             Qt.TextFlag.TextWordWrap),
                         self.message)
        painter.end()

class Assistant(QMainWindow):
    def __init__(self):
        super().__init__()
        self._closing = False
        self._shutdown_done = False
        self._owned_procs = []      # processes this app started (ollama serve/pull)
        self.setup_error = None
        self.tts_voice = TTS_VOICE
        self.setWindowTitle("SANJAYBOT Floating Alien")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.Tool |
            Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.robot = FloatingAlien()
        self.balloon = StatusBalloon()
        self.setCentralWidget(self.robot)
        self.setFixedSize(self.robot.size())

        self.bus = Bus()
        self.bus.status.connect(self.set_status)
        self.bus.user.connect(lambda s: log("YOU:", s))
        self.bus.assistant.connect(lambda s: log("ALIEN:", s))
        self.bus.error.connect(self.add_error)
        self.bus.audio_level.connect(self.robot.set_level)
        self.bus.listening.connect(lambda active: self.robot.set_state(listening=active))
        self.bus.speaking.connect(lambda active: self.robot.set_state(talking=active))
        self.bus.ready.connect(self.on_models_ready)
        self.bus.quit_requested.connect(self.close)
        self.bus.resume_requested.connect(self.start_listener)

        self.whisper = None
        self.kokoro = None
        self.history = [{"role": "system", "content": SYSTEM_PROMPT}]
        self.stop_event = threading.Event()
        self.listener = None
        self.busy = threading.Event()
        self.stop_requested = False
        self.tts_stream = None

        self.set_status("Loading local speech and AI models...")
        self._place_bottom_right()
        threading.Thread(target=self.load_models, daemon=True).start()

    def _place_bottom_right(self):
        screen = QApplication.primaryScreen()
        if screen:
            area = screen.availableGeometry()
            self.move(area.right() - self.width() - 28,
                      area.bottom() - self.height() - 38)

    def show_context_menu(self, point):
        menu = QMenu()
        toggle = menu.addAction("Pause listening" if self.listener and self.listener.is_alive()
                                else "Start listening")
        stop_voice = menu.addAction("Stop speaking")
        menu.addSeparator()
        quit_action = menu.addAction("Exit assistant")
        chosen = menu.exec(point)
        if chosen == toggle:
            self.toggle_listening()
        elif chosen == stop_voice:
            self.stop_speaking()
        elif chosen == quit_action:
            self.close()

    def set_status(self, value):
        if getattr(self, "_closing", False):
            return
        value = str(value)
        self.setToolTip(value)
        self.robot.setToolTip(value)
        if hasattr(self, "balloon"):
            self._position_balloon()
            sticky = value.startswith(("Setup required", "Problem"))
            self.balloon.show_message(value, 60000 if sticky else 4200)

    def _position_balloon(self):
        if not hasattr(self, "balloon"):
            return
        self.balloon.adjustSize()
        screen = QApplication.screenAt(self.frameGeometry().center())
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        x = self.x() + (self.width() - self.balloon.width()) // 2
        y = self.y() - self.balloon.height() - 12
        x = max(area.left() + 8, min(x, area.right() - self.balloon.width() - 8))
        if y < area.top() + 8:
            y = self.y() + self.height() + 8
        self.balloon.move(x, y)

    def moveEvent(self, event):
        super().moveEvent(event)
        self._position_balloon()

    def add_error(self, value):
        log("ASSISTANT ERROR:", value)
        self.set_status("Problem: " + str(value))

    def on_models_ready(self):
        self.set_status("Ready — listening. Left-click alien to pause/resume; right-click for menu.")
        self.start_listener()

    def load_models(self):
        try:
            self.bus.status.emit("Loading local Whisper...")
            if not (Path(WHISPER_MODEL) / "model.bin").is_file():
                raise FileNotFoundError("Whisper model not found at " + WHISPER_MODEL)
            from faster_whisper import WhisperModel
            self.whisper = WhisperModel(WHISPER_MODEL, device=WHISPER_DEVICE,
                                        compute_type=WHISPER_COMPUTE)
            if self._closing:
                return
            self.bus.status.emit("Loading Kokoro voice...")
            self.kokoro = self.load_kokoro()
            if self._closing:
                return
            self.ensure_ollama_ready()
            if self._closing:
                return
            self.bus.ready.emit()
        except Exception as e:
            if self._closing:
                return
            # Full traceback goes to sanjaybot.log; the balloon shows the real reason
            # instead of a bare "Setup required".
            log("SETUP ERROR:")
            try:
                traceback.print_exc()
            except Exception:
                pass
            reason = (type(e).__name__ + ": " + str(e)).strip()[:230]
            self.setup_error = "Setup required - " + reason + "  (full details: sanjaybot.log)"
            self.bus.status.emit(self.setup_error)

    def load_kokoro(self):
        """Load Kokoro from the files bundled in the EXE (no network, no cache lookup)."""
        from kokoro import KPipeline
        files = find_kokoro_files()
        if files:
            try:
                from kokoro import KModel
                cfg, mdl, voice = files
                kmodel = KModel(config=str(cfg), model=str(mdl)).eval()
                pipeline = KPipeline(lang_code="a", model=kmodel)
                if "," not in str(voice):      # kokoro splits voice names on commas
                    self.tts_voice = str(voice)
                log("Kokoro loaded from bundled files:", mdl)
                return pipeline
            except Exception:
                log("Loading bundled Kokoro files failed, falling back to default loader:")
                traceback.print_exc()
        return KPipeline(lang_code="a")

    def ensure_ollama_ready(self):
        """Start Ollama quietly if needed and pull the configured model on first run.
        Anything started here is remembered so it can be shut down when the GUI exits."""
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.bus.status.emit("Checking Ollama...")
        try:
            response = requests.get("http://127.0.0.1:11434/api/tags", timeout=3)
            response.raise_for_status()
        except Exception:
            ollama_exe = find_ollama_exe()
            if not ollama_exe:
                raise RuntimeError(
                    "Ollama is not installed. Install Ollama for Windows, then restart SANJAYBOT."
                )
            serve = subprocess.Popen(
                [ollama_exe, "serve"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True
            )
            self._owned_procs.append(serve)
            last_error = None
            for _ in range(45):
                if self._closing:
                    return
                try:
                    response = requests.get("http://127.0.0.1:11434/api/tags", timeout=2)
                    response.raise_for_status()
                    break
                except Exception as exc:
                    last_error = exc
                    time.sleep(1)
            else:
                raise RuntimeError("Ollama did not start. " + str(last_error))

        available = [m.get("name", "") for m in response.json().get("models", [])]
        if not any(name == OLLAMA_MODEL or name.startswith(OLLAMA_MODEL + ":") for name in available):
            ollama_exe = find_ollama_exe()
            if not ollama_exe:
                raise RuntimeError("Ollama is running, but its command-line program could not be found.")
            self.bus.status.emit("Downloading AI model " + OLLAMA_MODEL + " (first run)...")
            pull = subprocess.Popen(
                [ollama_exe, "pull", OLLAMA_MODEL],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                errors="replace", creationflags=flags
            )
            self._owned_procs.append(pull)
            try:
                output, _ = pull.communicate(timeout=1800)
            except subprocess.TimeoutExpired:
                kill_process_tree(pull)
                raise RuntimeError("Downloading the AI model took too long.")
            finally:
                if pull in self._owned_procs:
                    self._owned_procs.remove(pull)
            if self._closing:
                return
            if pull.returncode != 0:
                raise RuntimeError("Could not download Ollama model: " + (output or "")[-1200:])
        self.bus.status.emit("Ollama is ready.")

    def toggle_listening(self):
        if self.listener and self.listener.is_alive():
            self.stop_event.set()
            self.bus.listening.emit(False)
            self.bus.status.emit("Listening paused")
        else:
            self.start_listener()

    def start_listener(self):
        if self.whisper is None:
            self.bus.status.emit(self.setup_error or "Speech models are still loading")
            return
        self.stop_event.clear()
        self.listener = ContinuousListener(self.handle_utterance, self.handle_level, self.stop_event)
        self.listener.start()
        self.bus.listening.emit(True)
        self.bus.status.emit("Listening — speak naturally")

    def handle_level(self, level):
        # Listening meter is deliberately not used for mouth movement.
        pass

    def handle_utterance(self, audio, error):
        if error:
            self.bus.error.emit(error)
            return
        if audio is None or self.busy.is_set():
            return
        self.busy.set()
        threading.Thread(target=self.process_audio, args=(audio,), daemon=True).start()

    def process_audio(self, audio):
        try:
            self.bus.status.emit("Transcribing...")
            segments, _ = self.whisper.transcribe(audio, language="en", vad_filter=True)
            phrase = " ".join(s.text.strip() for s in segments).strip()
            if not phrase:
                return
            self.bus.user.emit(phrase)
            cmd = phrase.lower().strip(" .!?")
            if cmd in ("stop speaking", "stop talking", "be quiet"):
                self.stop_speaking()
                return
            if cmd in ("stop listening", "pause listening"):
                self.stop_event.set()
                self.bus.listening.emit(False)
                return
            if cmd in ("start listening", "resume listening"):
                self.bus.resume_requested.emit()
                return
            if cmd in ("goodbye", "exit assistant", "shut down assistant"):
                self.bus.quit_requested.emit()
                return
            if self.handle_computer_command(phrase):
                return

            # Search the internet when explicitly requested or when the local
            # model says it needs up-to-date information.
            search_query = self.extract_web_search_query(phrase)
            if search_query:
                answer = self.answer_from_web(search_query)
            else:
                self.bus.status.emit("Thinking locally...")
                answer = self.ask_local_llm(phrase)
                marker = "[NEED_WEB_SEARCH]"
                if marker in answer:
                    search_query = answer.split(marker, 1)[1].strip() or phrase
                    answer = self.answer_from_web(search_query)
                elif self.answer_is_uncertain(answer):
                    answer = self.answer_from_web(phrase)

            self.bus.assistant.emit(answer)
            self.speak(answer)
        except Exception as e:
            self.bus.error.emit(str(e))
        finally:
            self.busy.clear()
            if not self.stop_event.is_set() and not self._closing:
                self.bus.status.emit("Listening — speak naturally")


    @staticmethod
    def extract_web_search_query(phrase):
        """Return a query only for explicit spoken web-search requests."""
        text = phrase.strip()
        patterns = (
            r"^(?:search (?:the )?(?:web|internet|google) for|google search for|"
            r"look up|find (?:this )?online|search online for)\s+(.+)$",
            r"^(?:what is the latest on|latest news about|news about)\s+(.+)$",
        )
        for pattern in patterns:
            match = re.match(pattern, text, re.I)
            if match:
                return match.group(1).strip().rstrip(" .!?")
        # Freshness-sensitive questions should be checked online automatically.
        if re.search(r"\b(latest|today|right now|currently|this week|recent news|current price|2026 news)\b", text, re.I):
            return text
        return None

    @staticmethod
    def answer_is_uncertain(answer):
        """Catch common local-model fallback phrases and try a web search."""
        return bool(re.search(
            r"\b(i (?:don't|do not) know|i am not sure|i'm not sure|"
            r"i cannot verify|i can't verify|i don't have access to|"
            r"my knowledge (?:is|may be) limited|i cannot provide current)\b",
            answer, re.I
        ))

    def answer_from_web(self, query):
        """Search public web results and ask Ollama to summarize them."""
        self.bus.status.emit("Searching the internet for: " + query[:70])
        try:
            from ddgs import DDGS
        except ImportError:
            raise RuntimeError("Internet search package is missing. Install it with: python -m pip install -U ddgs")

        try:
            results = list(DDGS().text(query, max_results=6))
        except Exception as exc:
            raise RuntimeError("Internet search failed: " + str(exc))

        if not results:
            return "I searched the internet but could not find useful results. Please try rephrasing your question."

        snippets = []
        for i, item in enumerate(results, 1):
            title = str(item.get("title", "Untitled"))[:240]
            body = str(item.get("body", ""))[:900]
            url = str(item.get("href", ""))[:500]
            snippets.append(f"{i}. {title}\n{body}\nSource: {url}")
        context = "\n\n".join(snippets)
        prompt = (
            "Answer the user's question using the web search results below. "
            "Be concise and speak naturally. Prioritize agreement between sources. "
            "If the results do not support an answer, say so; do not invent facts. "
            "Mention the source website names in the answer.\n\n"
            f"User question: {query}\n\nWEB SEARCH RESULTS:\n{context}"
        )
        self.bus.status.emit("Reading search results and preparing an answer...")
        return self.ask_local_llm(prompt)

    def ask_local_llm(self, prompt):
        self.history.append({"role": "user", "content": prompt})
        self.history = [self.history[0]] + self.history[-12:]
        response = requests.post(OLLAMA_URL, json={
            "model": OLLAMA_MODEL, "messages": self.history, "stream": False,
            "options": {"temperature": 0.7, "num_ctx": 4096}
        }, timeout=180)
        response.raise_for_status()
        answer = response.json()["message"]["content"].strip()
        self.history.append({"role": "assistant", "content": answer})
        return answer
    def handle_computer_command(self, phrase):
        """Execute explicit, allow-listed desktop and browser commands."""
        original = phrase.strip()
        cmd = re.sub(r"\s+", " ", original.lower()).strip(" .!?")
        reply = None

        # Launch only known applications; never pass dictated text to a shell.
        app_aliases = {
            "notepad": ["notepad.exe"],
            "calculator": ["calc.exe"],
            "paint": ["mspaint.exe"],
            "file explorer": ["explorer.exe"],
            "explorer": ["explorer.exe"],
            "task manager": ["taskmgr.exe"],
            "command prompt": ["cmd.exe"],
            "powershell": ["powershell.exe"],
            "settings": ["cmd.exe", "/c", "start", "", "ms-settings:"],
        }
        browser_aliases = {
            "chrome": ["chrome", "chrome.exe"],
            "google chrome": ["chrome", "chrome.exe"],
            "edge": ["msedge", "msedge.exe"],
            "microsoft edge": ["msedge", "msedge.exe"],
            "firefox": ["firefox", "firefox.exe"],
        }

        launch_match = re.fullmatch(r"(?:open|launch|start) (.+)", cmd)
        if launch_match:
            requested = launch_match.group(1)
            if requested in app_aliases:
                try:
                    subprocess.Popen(app_aliases[requested], shell=False)
                    reply = f"Opening {requested}."
                except Exception as exc:
                    reply = f"I couldn't open {requested}: {exc}"
            elif requested in browser_aliases:
                try:
                    subprocess.Popen(browser_aliases[requested], shell=False)
                    reply = f"Opening {requested}."
                except Exception:
                    # Fallback to the system's default browser if a named
                    # browser executable is not on PATH.
                    if requested in ("chrome", "google chrome"):
                        url = "https://www.google.com"
                    else:
                        url = "https://www.google.com"
                    webbrowser.open(url)
                    reply = f"Trying to open {requested} in your default browser."

        # Browser launch / navigation / web search.
        if reply is None and cmd in (
            "open browser", "launch browser", "start browser",
            "open internet", "open web browser"
        ):
            webbrowser.open("https://www.google.com")
            reply = "Opening your default web browser."

        website_match = re.match(r"^(?:open website|go to|navigate to) (.+)$", original, re.I)
        if reply is None and website_match:
            website = website_match.group(1).strip().rstrip(".,!?")
            if website and " " not in website:
                if not website.startswith(("http://", "https://")):
                    website = "https://" + website
                parsed = urllib.parse.urlparse(website)
                if parsed.scheme in ("http", "https") and parsed.netloc:
                    webbrowser.open(website)
                    reply = f"Opening {website}."
                else:
                    reply = "That website address doesn't look valid."

        sites = {
            "open youtube": ("https://www.youtube.com", "Opening YouTube."),
            "open google": ("https://www.google.com", "Opening Google."),
            "open facebook": ("https://www.facebook.com", "Opening Facebook."),
            "open gmail": ("https://mail.google.com", "Opening Gmail."),
            "open wikipedia": ("https://www.wikipedia.org", "Opening Wikipedia."),
            "open chatgpt": ("https://chatgpt.com", "Opening ChatGPT."),
        }
        if reply is None and cmd in sites:
            url, reply = sites[cmd]
            webbrowser.open(url)


        # Browser tab controls (Chrome, Edge, Firefox and most Chromium browsers).
        browser_hotkeys = {
            "new tab": ("ctrl", "t"),
            "open new tab": ("ctrl", "t"),
            "close tab": ("ctrl", "w"),
            "close current tab": ("ctrl", "w"),
            "reopen closed tab": ("ctrl", "shift", "t"),
            "next tab": ("ctrl", "tab"),
            "previous tab": ("ctrl", "shift", "tab"),
            "go back": ("alt", "left"),
            "browser back": ("alt", "left"),
            "go forward": ("alt", "right"),
            "browser forward": ("alt", "right"),
            "refresh page": ("ctrl", "r"),
            "reload page": ("ctrl", "r"),
            "stop page loading": ("esc",),
            "focus address bar": ("ctrl", "l"),
            "open downloads": ("ctrl", "j"),
            "open bookmarks": ("ctrl", "shift", "o"),
            "zoom in": ("ctrl", "+"),
            "zoom out": ("ctrl", "-"),
            "reset zoom": ("ctrl", "0"),
            "full screen": ("f11",),
        }
        if reply is None and cmd in browser_hotkeys:
            pyautogui.hotkey(*browser_hotkeys[cmd])
            reply = "Browser shortcut completed."

        # Mouse movement and clicks.
        if reply is None:
            match = re.fullmatch(r"move mouse to (\d+) (\d+)", cmd)
            if match:
                x, y = map(int, match.groups())
                screen_w, screen_h = pyautogui.size()
                if 0 <= x < screen_w and 0 <= y < screen_h:
                    pyautogui.moveTo(x, y, duration=0.3)
                    reply = f"Moving mouse to {x}, {y}."
                else:
                    reply = "Those coordinates are outside the screen."
        if reply is None and cmd in ("click", "click mouse", "left click"):
            pyautogui.click()
            reply = "Clicking."
        elif reply is None and cmd in ("double click", "double click mouse"):
            pyautogui.doubleClick()
            reply = "Double clicking."
        elif reply is None and cmd in ("right click", "right click mouse"):
            pyautogui.rightClick()
            reply = "Right clicking."
        elif reply is None and cmd == "scroll down":
            pyautogui.scroll(-5)
            reply = "Scrolling down."
        elif reply is None and cmd == "scroll up":
            pyautogui.scroll(5)
            reply = "Scrolling up."

        # Dictation: text after "type" is entered into the currently focused app.
        if reply is None and original.lower().startswith("type "):
            text_to_type = original[5:].strip()
            if text_to_type:
                pyautogui.write(text_to_type, interval=0.02)
                reply = "Typing."

        # Keyboard shortcuts and individual keys.
        keys = {
            "press enter": ("enter",), "press space": ("space",),
            "press tab": ("tab",), "press escape": ("esc",),
            "press backspace": ("backspace",), "press delete": ("delete",),
            "press up": ("up",), "press down": ("down",),
            "press left": ("left",), "press right": ("right",),
            "press home": ("home",), "press end": ("end",),
            "press page up": ("pageup",), "press page down": ("pagedown",),
            "copy": ("ctrl", "c"), "paste": ("ctrl", "v"),
            "cut": ("ctrl", "x"), "select all": ("ctrl", "a"),
            "undo": ("ctrl", "z"), "redo": ("ctrl", "y"),
            "save": ("ctrl", "s"), "print": ("ctrl", "p"),
            "find": ("ctrl", "f"),
        }
        if reply is None and cmd in keys:
            pyautogui.hotkey(*keys[cmd])
            reply = "Done."

        # Windows desktop and window management shortcuts.
        desktop_keys = {
            "show desktop": ("win", "d"),
            "minimize all windows": ("win", "m"),
            "restore windows": ("win", "shift", "m"),
            "switch window": ("alt", "tab"),
            "switch application": ("alt", "tab"),
            "close window": ("alt", "f4"),
            "lock computer": ("win", "l"),
        }
        if reply is None and cmd in desktop_keys:
            pyautogui.hotkey(*desktop_keys[cmd])
            reply = "Done."

        volume_commands = {
            "increase volume": "volumeup", "volume up": "volumeup",
            "decrease volume": "volumedown", "volume down": "volumedown",
            "mute volume": "volumemute", "unmute volume": "volumemute",
        }
        if reply is None and cmd in volume_commands:
            pyautogui.press(volume_commands[cmd])
            reply = "Volume command completed."

        if reply is None and cmd in ("take screenshot", "capture screen", "screenshot"):
            folder = Path.home() / "Pictures"
            folder.mkdir(parents=True, exist_ok=True)
            filename = folder / ("SANJAYBOT_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".png")
            pyautogui.screenshot().save(str(filename))
            reply = f"Screenshot saved as {filename.name} in your Pictures folder."

        if reply is None and cmd in ("what time is it", "tell me the time"):
            reply = "The time is " + datetime.now().strftime("%I:%M %p")

        if reply is None:
            return False

        self.bus.assistant.emit(reply)
        self.speak(reply)
        return True

    def speak(self, text):
        if self.kokoro is None:
            self.bus.status.emit("Kokoro voice model not ready")
            return

        try:
            self.stop_requested = False
            self.bus.speaking.emit(True)
            self.bus.status.emit("Generating speech...")

            audio_parts = []
            for _, _, audio_chunk in self.kokoro(
                text, voice=self.tts_voice, speed=TTS_SPEED
            ):
                audio_parts.append(
                    np.asarray(audio_chunk, dtype=np.float32).reshape(-1)
                )

            if not audio_parts:
                self.bus.status.emit("No speech audio generated")
                return

            audio = np.concatenate(audio_parts)
            audio = librosa.effects.pitch_shift(
                audio.astype("float32"),
                sr=24000,
                n_steps=4
            )
            self.bus.status.emit("Speaking...")

            # Stream the generated voice and send its RMS level to the avatar.
            # The mouth therefore follows the actual Kokoro audio, not the mic.
            position = [0]

            def audio_callback(outdata, frames, time_info, status):
                if self.stop_requested:
                    outdata.fill(0)
                    raise sd.CallbackStop

                start = position[0]
                end = min(start + frames, len(audio))
                chunk = audio[start:end]

                outdata.fill(0)
                if len(chunk):
                    outdata[:len(chunk), 0] = chunk
                    rms = float(np.sqrt(np.mean(chunk * chunk) + 1e-10))
                    self.bus.audio_level.emit(min(1.0, rms * 12.0))

                position[0] = end
                if end >= len(audio):
                    raise sd.CallbackStop

            self.tts_stream = sd.OutputStream(
                samplerate=TTS_RATE,
                channels=1,
                dtype="float32",
                callback=audio_callback
            )

            with self.tts_stream:
                while self.tts_stream.active and not self.stop_requested:
                    time.sleep(0.02)

        except Exception as e:
            self.bus.error.emit("Speech error: " + str(e))

        finally:
            self.bus.audio_level.emit(0.0)
            self.tts_stream = None
            self.stop_requested = False
            self.bus.speaking.emit(False)


    def stop_speaking(self):
        self.stop_requested = True
        if self.tts_stream is not None:
            try:
                self.tts_stream.stop()
            except Exception:
                pass
        sd.stop()


    def shutdown_background(self):
        """Stop everything that could outlive the window (idempotent)."""
        if self._shutdown_done:
            return
        self._shutdown_done = True
        self._closing = True
        self.stop_event.set()
        self.stop_requested = True
        for proc in list(self._owned_procs):      # ollama serve / pull started by us
            kill_process_tree(proc)
        self._owned_procs.clear()

    def closeEvent(self, event):
        self._closing = True

        # Stop the microphone loop before the Qt application disappears.
        self.stop_event.set()

        # Stop audio playback and release the PortAudio stream/device.
        self.stop_speaking()
        stream = getattr(self, "tts_stream", None)
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
        self.tts_stream = None

        # Give the listener a moment to leave its InputStream context.
        listener = getattr(self, "listener", None)
        if listener is not None and listener.is_alive():
            try:
                listener.join(timeout=1.0)
            except Exception:
                pass

        if hasattr(self, "balloon"):
            self.balloon.hide()
            self.balloon.close()

        if hasattr(self, "robot") and hasattr(self.robot, "anim"):
            self.robot.anim.stop()

        event.accept()
        # The status balloon is a separate window; make sure it cannot keep Qt alive.
        QTimer.singleShot(0, lambda: QApplication.instance().quit())


if __name__ == "__main__":
    detach_windows_console()
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(True)
    win = Assistant()
    win.show()
    exit_code = app.exec()

    # GUI is gone: stop anything we launched, then terminate the process outright so
    # no hidden background threads (model loading, audio, torch) can keep it alive.
    win.shutdown_background()
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    os._exit(exit_code)
