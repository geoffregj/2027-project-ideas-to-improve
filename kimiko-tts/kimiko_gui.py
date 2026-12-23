#!/usr/bin/env python3
"""Kimiko GUI - type text, hear it with Kokoro, save the voice as MP3 or WAV.

Standalone - it does not need the old kimiko.py. Run it inside the try_world venv:

    python kimiko_gui.py

Needs: kokoro, numpy, espeak-ng, a player (aplay/paplay), and tkinter:
    sudo apt install python3-tk
"""
import gc
import os
import queue
import signal
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np

import re
import shutil
import wave

RATE = 24000
VOICES = {
    "American female": ["af_heart", "af_bella", "af_nicole", "af_sarah", "af_sky", "af_alloy",
                        "af_aoede", "af_jessica", "af_kore", "af_nova", "af_river"],
    "American male": ["am_adam", "am_michael", "am_echo", "am_eric", "am_fenrir", "am_liam",
                      "am_onyx", "am_puck"],
    "British female": ["bf_alice", "bf_emma", "bf_isabella", "bf_lily"],
    "British male": ["bm_daniel", "bm_fable", "bm_george", "bm_lewis"],
}
ALL_VOICES = [v for group in VOICES.values() for v in group]
PLAYER = next((p for p in ("aplay", "paplay") if shutil.which(p)), None)


def clean_markdown(text):
    """Strip Markdown symbols so they are not read out."""
    text = re.sub(r"^\s*#+\s*", "", text, flags=re.M)
    text = re.sub(r"[*_`]+", "", text)
    text = re.sub(r"-\s*\[[ xX]?\]", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\s[—–-]\s", ", ", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def to_numpy(audio):
    return audio.detach().cpu().numpy() if hasattr(audio, "detach") else np.asarray(audio)


def write_wav(path, samples):
    pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())

IDLE_SECONDS = 60  # free the Kokoro model after this long with no use (0 = never)


class App:
    def __init__(self, root):
        self.root = root
        root.title("Kimiko - Text to Voice")
        root.geometry("720x520")
        root.minsize(560, 400)

        self.pipelines = {}          # lang_code -> KPipeline (loading is slow, so reuse)
        self.cache = {}              # (text, voice, speed) -> full audio array
        self.stop_event = threading.Event()
        self.proc = None
        self.busy = False
        self.paused = False
        self.last_use = time.time()

        # ---- text box ----
        top = ttk.Frame(root, padding=(10, 10, 10, 0))
        top.pack(fill="both", expand=True)
        ttk.Label(top, text="Type or paste the text you want spoken:").pack(anchor="w")
        box = ttk.Frame(top)
        box.pack(fill="both", expand=True, pady=(4, 0))
        self.text = tk.Text(box, wrap="word", font=("TkDefaultFont", 12), undo=True, height=8)
        sb = ttk.Scrollbar(box, command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        self.text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.text.focus_set()

        # ---- voice + speed ----
        opts = ttk.Frame(root, padding=(10, 8, 10, 0))
        opts.pack(fill="x")
        ttk.Label(opts, text="Voice:").pack(side="left")
        self.voice = tk.StringVar(value="af_heart")
        ttk.Combobox(opts, textvariable=self.voice, values=ALL_VOICES,
                     state="readonly", width=14).pack(side="left", padx=(4, 16))
        ttk.Label(opts, text="Speed:").pack(side="left")
        self.speed = tk.DoubleVar(value=1.0)
        ttk.Scale(opts, from_=0.7, to=1.5, variable=self.speed, length=160,
                  command=lambda _=None: self.speed_lbl.config(
                      text=f"{self.speed.get():.2f}x")).pack(side="left", padx=4)
        self.speed_lbl = ttk.Label(opts, text="1.00x", width=6)
        self.speed_lbl.pack(side="left")

        # ---- buttons ----
        btns = ttk.Frame(root, padding=10)
        btns.pack(fill="x")
        self.b_speak = ttk.Button(btns, text="Speak  (Ctrl+Enter)", command=self.on_speak)
        self.b_pause = ttk.Button(btns, text="Pause", command=self.on_pause, state="disabled")
        self.b_stop = ttk.Button(btns, text="Stop", command=self.on_stop, state="disabled")
        self.b_save = ttk.Button(btns, text="Save as MP3/WAV...", command=self.on_save)
        self.b_paste = ttk.Button(btns, text="Paste", command=self.on_paste)
        self.b_open = ttk.Button(btns, text="Open text file...", command=self.on_open)
        self.b_clear = ttk.Button(btns, text="Clear", command=lambda: self.text.delete("1.0", "end"))
        for b in (self.b_speak, self.b_pause, self.b_stop, self.b_save, self.b_paste, self.b_open, self.b_clear):
            b.pack(side="left", padx=(0, 6))

        # ---- status ----
        self.status = tk.StringVar(value="Ready.")
        ttk.Label(root, textvariable=self.status, relief="sunken", anchor="w",
                  padding=(8, 3)).pack(fill="x", side="bottom")

        root.bind("<Control-Return>", lambda e: self.on_speak())
        for seq in ("<Control-v>", "<Control-V>", "<Shift-Insert>"):
            self.text.bind(seq, self.on_paste)
        self.menu = tk.Menu(root, tearoff=0)
        self.menu.add_command(label="Cut", command=lambda: self.text.event_generate("<<Cut>>"))
        self.menu.add_command(label="Copy", command=lambda: self.text.event_generate("<<Copy>>"))
        self.menu.add_command(label="Paste", command=self.on_paste)
        self.menu.add_separator()
        self.menu.add_command(label="Select all",
                              command=lambda: self.text.tag_add("sel", "1.0", "end-1c"))
        self.text.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(5000, self.idle_check)

    # ---------- helpers ----------
    def set_status(self, msg):
        self.root.after(0, lambda: self.status.set(msg))

    def set_busy(self, busy, can_stop=False):
        def apply():
            self.busy = busy
            self.last_use = time.time()
            self.b_speak.config(state="disabled" if busy else "normal")
            self.b_save.config(state="disabled" if busy else "normal")
            self.b_stop.config(state="normal" if (busy and can_stop) else "disabled")
            self.b_pause.config(state="normal" if (busy and can_stop) else "disabled")
            if not busy:
                self.paused = False
                self.b_pause.config(text="Pause")
        self.root.after(0, apply)

    def get_job(self):
        raw = self.text.get("1.0", "end").strip()
        if not raw:
            messagebox.showinfo("Kimiko", "Type some text first.")
            return None
        return (clean_markdown(raw), self.voice.get(), round(self.speed.get(), 2))

    def generate(self, text, voice, speed):
        """Yield numpy audio chunks. Loads the Kokoro pipeline once per language."""
        from kokoro import KPipeline
        lang = voice[0]
        if lang not in self.pipelines:
            self.set_status("Loading Kokoro (first time takes a moment)...")
            # American and British voices share ONE model (like your server.py), not two copies
            shared = next((getattr(p, "model", None) for p in self.pipelines.values()
                           if getattr(p, "model", None) is not None), None)
            try:
                self.pipelines[lang] = (KPipeline(lang_code=lang, model=shared)
                                        if shared is not None else KPipeline(lang_code=lang))
            except Exception:
                self.pipelines[lang] = KPipeline(lang_code=lang)
        for r in self.pipelines[lang](text, voice=voice, speed=speed):
            audio = getattr(r, "audio", None)
            if audio is None:
                audio = r[2]
            if audio is not None:
                yield to_numpy(audio)

    # ---------- speak ----------
    def on_speak(self):
        if self.busy:
            return
        if not PLAYER:
            messagebox.showerror("Kimiko", "No audio player found.\n"
                                 "Install one: sudo apt install alsa-utils\n"
                                 "(You can still use 'Save as WAV'.)")
            return
        job = self.get_job()
        if not job:
            return
        self.stop_event.clear()
        self.set_busy(True, can_stop=True)
        threading.Thread(target=self.speak_worker, args=(job,), daemon=True).start()

    def play_loop(self, q):
        while True:
            samples = q.get()
            if samples is None:
                return
            if self.stop_event.is_set():
                continue  # drain the queue so the producer never blocks
            while self.paused and not self.stop_event.is_set():
                time.sleep(0.1)  # paused between chunks: hold the next one
            if self.stop_event.is_set():
                continue
            with tempfile.NamedTemporaryFile(suffix=".wav") as tmp:
                write_wav(tmp.name, samples)
                self.proc = subprocess.Popen([PLAYER, tmp.name],
                                             stderr=subprocess.DEVNULL)
                self.proc.wait()
                self.proc = None

    def speak_worker(self, job):
        text, voice, speed = job
        q = queue.Queue(maxsize=3)
        player = threading.Thread(target=self.play_loop, args=(q,), daemon=True)
        player.start()
        parts = []
        try:
            for samples in self.generate(text, voice, speed):
                if self.stop_event.is_set():
                    break
                parts.append(samples)
                self.set_status(f"Speaking... ({len(parts)} chunk{'s' if len(parts) != 1 else ''} made)")
                q.put(samples)
            q.put(None)
            player.join()
            if self.stop_event.is_set():
                self.set_status("Stopped.")
            else:
                if parts:
                    self.cache[job] = np.concatenate(parts)  # so Save doesn't redo the work
                self.set_status("Done. Click 'Save as MP3/WAV...' to download it.")
        except Exception as e:
            q.put(None)
            self.set_status(f"Error: {e}")
        finally:
            self.set_busy(False)

    def on_pause(self):
        """Pause/Resume: freezes the player where it is, so Resume continues mid-sentence."""
        p = self.proc
        if not self.paused:
            self.paused = True
            if p and p.poll() is None:
                os.kill(p.pid, signal.SIGSTOP)
            self.b_pause.config(text="Resume")
            self.status.set("Paused. Click Resume to continue where it stopped.")
        else:
            self.paused = False
            if p and p.poll() is None:
                os.kill(p.pid, signal.SIGCONT)
            self.b_pause.config(text="Pause")
            self.status.set("Speaking...")

    def on_stop(self):
        self.stop_event.set()
        self.paused = False
        p = self.proc
        if p and p.poll() is None:
            try:
                os.kill(p.pid, signal.SIGCONT)  # a frozen process can't hear terminate
            except Exception:
                pass
            p.terminate()
        self.b_pause.config(text="Pause")
        self.set_status("Stopping...")

    # ---------- save ----------
    def on_save(self):
        if self.busy:
            return
        job = self.get_job()
        if not job:
            return
        have_ffmpeg = bool(shutil.which("ffmpeg"))
        types = ([("MP3 audio", "*.mp3")] if have_ffmpeg else []) + [("WAV audio", "*.wav")]
        path = filedialog.asksaveasfilename(defaultextension=".mp3" if have_ffmpeg else ".wav",
                                            filetypes=types,
                                            initialfile="voice.mp3" if have_ffmpeg else "voice.wav")
        if not path:
            return
        self.stop_event.clear()
        self.set_busy(True)
        threading.Thread(target=self.save_worker, args=(job, path), daemon=True).start()

    def save_worker(self, job, path):
        try:
            audio = self.cache.get(job)
            if audio is None:
                parts = []
                for samples in self.generate(*job):
                    parts.append(samples)
                    self.set_status(f"Generating audio... ({len(parts)} chunks)")
                if not parts:
                    self.set_status("Kokoro made no audio.")
                    return
                audio = np.concatenate(parts)
                self.cache[job] = audio
            if path.lower().endswith(".mp3"):
                self.set_status("Converting to MP3...")
                with tempfile.NamedTemporaryFile(suffix=".wav") as tmp:
                    write_wav(tmp.name, audio)
                    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp.name,
                                        "-codec:a", "libmp3lame", "-q:a", "2", path],
                                       capture_output=True, text=True)
                if r.returncode != 0:
                    raise RuntimeError("ffmpeg failed: " + r.stderr.strip()[:200])
            else:
                write_wav(path, audio)
            self.set_status(f"Saved: {path}")
        except Exception as e:
            self.set_status(f"Error: {e}")
        finally:
            self.set_busy(False)

    # ---------- free memory when idle ----------
    def idle_check(self):
        if (IDLE_SECONDS > 0 and self.pipelines and not self.busy
                and time.time() - self.last_use > IDLE_SECONDS):
            self.pipelines.clear()
            self.cache.clear()
            gc.collect()
            try:
                import ctypes
                ctypes.CDLL("libc.so.6").malloc_trim(0)  # give freed RAM back to the OS
            except Exception:
                pass
            self.status.set("Kokoro unloaded to free memory (reloads on next Speak/Save).")
        self.root.after(5000, self.idle_check)

    # ---------- paste (works even when Tk's own paste doesn't) ----------
    def on_paste(self, event=None):
        txt = ""
        try:
            txt = self.root.clipboard_get()
        except tk.TclError:
            for cmd in (["xclip", "-selection", "clipboard", "-o"], ["xsel", "-b", "-o"],
                        ["wl-paste", "-n"]):
                if shutil.which(cmd[0]):
                    try:
                        txt = subprocess.run(cmd, capture_output=True, text=True,
                                             timeout=3).stdout
                        if txt:
                            break
                    except Exception:
                        pass
        if not txt:
            self.status.set("Clipboard is empty (or couldn't be read). Copy the text again first.")
            return "break"
        try:
            self.text.delete("sel.first", "sel.last")  # replace the selection, like normal
        except tk.TclError:
            pass
        self.text.insert("insert", txt)
        self.text.focus_set()
        return "break"

    # ---------- misc ----------
    def on_open(self):
        path = filedialog.askopenfilename(filetypes=[("Text / Markdown", "*.txt *.md"),
                                                     ("All files", "*.*")])
        if path:
            with open(path, encoding="utf-8", errors="replace") as f:
                self.text.delete("1.0", "end")
                self.text.insert("1.0", f.read())

    def on_close(self):
        self.on_stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
