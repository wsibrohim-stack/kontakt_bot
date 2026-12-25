# -*- coding: utf-8 -*-
"""Kontakt botni kompyuterda ishlatish uchun oyna (GUI).

Ishlatish:
    python desktop.py            # yoki pythonw desktop.py — oyna ochiladi
    python desktop.py --resume   # Render'dagi botni qayta yoqish (zaxira usul)

Oyna ochilganda:
  1) Render'dagi nusxa to'xtatiladi (suspend) — ikki nusxa to'qnashmasligi uchun;
  2) bot shu kompyuterda (`python bot.py`) ishga tushadi;
  3) oyna yopilganda yoki «To'xtatish» bosilganda bot to'xtatilib, oxirgi
     ma'lumotlar GitHub zaxirasiga yoziladi va Render'dagi nusxa avtomatik
     qayta yoqiladi (resume).
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

BG = "#F8FAFC"
TEAL = "#0F766E"
INK = "#0F172A"
MUTED = "#475569"

# Bir vaqtda faqat bitta oyna ochiq bo'lishi uchun qulf (fayl ochiq turishi kerak)
_LOCK_HANDLE = None
LOG_PATH = BASE_DIR / "data" / "desktop.log"


def _short(exc: BaseException | str) -> str:
    return str(exc).replace("\r", " ").replace("\n", " ")[:200]


def _file_log(line: str) -> None:
    """Oynadagi jurnal qatorini data/desktop.log fayliga ham yozadi."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {line}\n")
    except OSError:
        pass


def _trim_log_file() -> None:
    """Jurnal fayli juda kattalashsa, eskisini .old ga almashtiradi."""
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > 1_000_000:
            old = LOG_PATH.with_suffix(".log.old")
            if old.exists():
                old.unlink()
            LOG_PATH.replace(old)
    except OSError:
        pass


def _acquire_single_instance() -> bool:
    """Windows'da bir vaqtda faqat bitta oyna ishlashini ta'minlaydi."""
    global _LOCK_HANDLE
    if os.name != "nt":
        return True
    try:
        import msvcrt

        lock_path = BASE_DIR / "data" / "desktop.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(lock_path, "a+", encoding="utf-8")
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write("0")
            handle.flush()
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            handle.close()
            return False
        _LOCK_HANDLE = handle
        return True
    except Exception:  # noqa: BLE001
        # Qulfni tekshirib bo'lmasa — ishlashga to'sqinlik qilmaymiz
        return True


def _window_is_open() -> bool:
    """Kompyuterda bot oynasi ochiq turibdimi (qulf bandmi) — tekshiradi."""
    if os.name != "nt":
        return False
    try:
        import msvcrt

        lock_path = BASE_DIR / "data" / "desktop.lock"
        if not lock_path.exists() or lock_path.stat().st_size == 0:
            return False
        handle = open(lock_path, "a+", encoding="utf-8")
        try:
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                return True
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            return False
        finally:
            handle.close()
    except Exception:  # noqa: BLE001
        return False


def cli_resume() -> int:
    """Render'dagi botni qayta yoqish (kompyuterdagi oyna kutilmaganda yopilganda)."""
    import renderctl

    if not renderctl.configured():
        print("⚠️ RENDER_API_KEY yoki RENDER_SERVICE_ID .env faylida kiritilmagan.")
        return 1
    if _window_is_open():
        print(
            "⚠️ Kompyuterda bot oynasi ochiq. Avval o'sha oynani yoping — "
            "u Render'dagi botni o'zi qayta yoqadi."
        )
        return 1
    try:
        print("🌐 Render'dagi bot qayta yoqilmoqda...")
        ok = renderctl.resume_and_wait()
    except Exception as exc:  # noqa: BLE001
        print(f"❌ Xatolik: {_short(exc)}")
        return 1
    if ok:
        print("✅ Render'dagi bot qayta yoqildi va ishlayapti.")
        return 0
    print(
        "⚠️ Render'dagi bot yoqildi, lekin hali javob bermayapti. "
        "Bir oz kutib, qayta urinib ko'ring."
    )
    return 2


def _python_exe() -> str:
    """Konsol uchun python.exe (pythonw ichidan ishga tushirilganda ham)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        cand = exe.with_name("python.exe")
        if cand.exists():
            return str(cand)
    return str(exe)


def run_gui() -> int:
    import tkinter as tk
    from tkinter import messagebox, scrolledtext, ttk

    import renderctl

    class DesktopApp:
        def __init__(self, root: tk.Tk):
            self.root = root
            self.events: queue.Queue = queue.Queue()
            self.cmds: queue.Queue = queue.Queue()
            self.stop_ev = threading.Event()
            self.proc: subprocess.Popen | None = None
            self.state = "idle"
            self.use_render = False
            self.close_when_stopped = False
            self.closed = False

            root.title("Kontakt bot — kompyuterda")
            root.configure(bg=BG)
            root.geometry("700x470")
            root.minsize(580, 400)

            header = tk.Frame(root, bg=BG, padx=18, pady=12)
            header.pack(fill="x")
            tk.Label(
                header, text="🤖 Kontakt bot — kompyuterda",
                font=("Segoe UI", 14, "bold"), bg=BG, fg=TEAL,
            ).pack(anchor="w")
            self.status_var = tk.StringVar(value="⏳ Tayyorlanmoqda...")
            tk.Label(
                header, textvariable=self.status_var, font=("Segoe UI", 11, "bold"),
                bg=BG, fg=INK,
            ).pack(anchor="w", pady=(6, 0))
            tk.Label(
                header,
                text=(
                    "Oyna ochiq turganda bot shu kompyuterda ishlaydi (Render'dagi nusxa "
                    "vaqtincha to'xtatiladi). Oynani yopsangiz yoki «To'xtatish»ni "
                    "bossangiz, ma'lumotlar saqlanib, Render'dagi bot avtomatik qayta "
                    "yoqiladi."
                ),
                font=("Segoe UI", 9), bg=BG, fg=MUTED, justify="left", wraplength=640,
            ).pack(anchor="w", pady=(4, 0))

            self.log_box = scrolledtext.ScrolledText(
                root, height=14, bg=INK, fg="#E2E8F0", insertbackground="#E2E8F0",
                font=("Consolas", 9), relief="flat", padx=10, pady=8,
                state="disabled", wrap="word",
            )
            self.log_box.pack(fill="both", expand=True, padx=18, pady=(0, 10))

            footer = tk.Frame(root, bg=BG, padx=18)
            footer.pack(fill="x", pady=(0, 14))
            self.btn = ttk.Button(
                footer, text="⏳ Ishga tushmoqda...", command=self.on_button,
            )
            self.btn.configure(state="disabled")
            self.btn.pack(side="right")

            root.protocol("WM_DELETE_WINDOW", self.on_close)
            threading.Thread(
                target=self._controller, daemon=True, name="controller",
            ).start()
            self.root.after(120, self._poll)
            self.root.after(250, self._request_start)

        # ---------------- UI yordamchilari ----------------

        def _emit(self, kind: str, payload: object = None) -> None:
            self.events.put((kind, payload))

        def _append_log(self, line: str) -> None:
            _file_log(line)
            self.log_box.configure(state="normal")
            self.log_box.insert("end", line + "\n")
            try:
                rows = int(self.log_box.index("end-1c").split(".")[0])
            except Exception:  # noqa: BLE001
                rows = 0
            if rows > 700:
                self.log_box.delete("1.0", "150.0")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")

        def _apply_state(self, state: str) -> None:
            self.state = state
            if state == "starting":
                self.btn.configure(text="⏳ Ishga tushmoqda...", state="disabled")
            elif state == "running":
                self.btn.configure(
                    text="⏹ To'xtatish (Render'ni qaytarish)", state="normal",
                )
            elif state == "stopping":
                self.btn.configure(text="⏳ To'xtatilmoqda...", state="disabled")
            elif state == "failed":
                self.btn.configure(text="🔁 Qayta urinish", state="normal")
            elif state == "stopped":
                self.btn.configure(text="🔁 Yana ishga tushirish", state="normal")
            if state in ("failed", "stopped") and self.close_when_stopped:
                self.closed = True
                self.root.destroy()

        def _poll(self) -> None:
            try:
                while True:
                    kind, payload = self.events.get_nowait()
                    if kind == "log":
                        self._append_log(str(payload))
                    elif kind == "status":
                        self.status_var.set(str(payload))
                    elif kind == "state":
                        self._apply_state(str(payload))
                        if self.closed:
                            return
            except queue.Empty:
                pass
            if not self.closed:
                self.root.after(120, self._poll)

        # ---------------- Foydalanuvchi harakatlari ----------------

        def _request_start(self) -> None:
            if self.state not in ("idle", "failed", "stopped"):
                return
            self.use_render = renderctl.configured()
            if not self.use_render:
                ok = messagebox.askyesno(
                    "Render boshqaruvi sozlanmagan",
                    "RENDER_API_KEY yoki RENDER_SERVICE_ID .env faylida yo'q.\n\n"
                    "Agar Render'dagi bot ham ishlayotgan bo'lsa, ikkala nusxa bir vaqtda "
                    "ishlamaydi (Conflict xatosi).\n\n"
                    "Baribir kompyuterda ishga tushirilsinmi?",
                    parent=self.root,
                )
                if not ok:
                    self._apply_state("stopped")
                    self.status_var.set("⏸ Ishga tushirilmadi")
                    return
            self._apply_state("starting")
            self._emit("status", "⏳ Ishga tushmoqda...")
            self.cmds.put("start")

        def _begin_stop(self) -> None:
            if self.state != "running":
                return
            self.stop_ev.set()
            self._apply_state("stopping")
            self._emit(
                "status",
                "⏳ Kompyuterdagi bot to'xtatilmoqda, so'ng Render'dagi bot qayta yoqiladi...",
            )

        def on_button(self) -> None:
            if self.state == "running":
                self._begin_stop()
            elif self.state in ("failed", "stopped"):
                self._request_start()

        def on_close(self) -> None:
            if self.state == "running":
                self.close_when_stopped = True
                self._begin_stop()
            elif self.state in ("starting", "stopping"):
                self.close_when_stopped = True
                self.stop_ev.set()
                self._emit("state", "stopping")
                self._emit(
                    "status",
                    "⏳ To'xtatilmoqda va Render'dagi bot qayta yoqilmoqda...",
                )
            else:
                self.closed = True
                self.root.destroy()

        # ---------------- Botni boshqarish (controller thread) ----------------

        def _controller(self) -> None:
            while True:
                cmd = self.cmds.get()
                if cmd == "quit":
                    return
                if cmd == "start":
                    self._run_session()

        def _run_session(self) -> None:
            stop = self.stop_ev
            stop.clear()
            use_render = self.use_render

            if use_render:
                self._emit("state", "starting")
                self._emit("status", "🛑 Render'dagi bot to'xtatilmoqda...")
                try:
                    ok = renderctl.suspend_and_wait(timeout=60)
                except Exception as exc:  # noqa: BLE001
                    ok = False
                    self._emit("log", f"❌ Render'ni to'xtatish xatosi: {_short(exc)}")
                if not ok:
                    self._emit("log", (
                        "Render'dagi botni to'xtatib bo'lmadi. Internet aloqasini va "
                        "RENDER_API_KEY / RENDER_SERVICE_ID sozlamalarini tekshiring."
                    ))
                    # Ehtiyot uchun: to'xtatish buyrug'i yetib borgan bo'lsa, qayta yoqamiz
                    try:
                        acted = renderctl.resume()
                        if acted:
                            self._emit("log", "Render'dagi bot holati tiklanmoqda (resume).")
                        else:
                            self._emit(
                                "log", "Render'dagi bot avvalgidek ishlashda davom etmoqda.",
                            )
                    except Exception:  # noqa: BLE001
                        pass
                    self._emit("status", "❌ Render'dagi botni to'xtatib bo'lmadi")
                    self._emit("state", "failed")
                    return
                self._emit("log", "✅ Render'dagi bot to'xtatildi (suspend).")

            if stop.is_set():
                self._finish_session(
                    use_render, stop_requested=True, code=None, spawned=False,
                )
                return

            self._emit("state", "starting")
            self._emit("status", "🚀 Bot kompyuterda ishga tushmoqda...")
            try:
                self.proc = self._spawn_bot()
            except Exception as exc:  # noqa: BLE001
                self._emit("log", f"❌ Botni ishga tushirish xatosi: {_short(exc)}")
                self._finish_session(
                    use_render, stop_requested=True, code=None, spawned=False,
                )
                return

            self._emit("log", f"Bot ishga tushdi (PID {self.proc.pid}).")
            reader = threading.Thread(
                target=self._read_bot_output, args=(self.proc,), daemon=True,
                name="bot-reader",
            )
            reader.start()
            self._emit("state", "running")
            self._emit("status", "🚀 Bot ishga tushdi, tayyor bo'lishi kutilmoqda...")

            proc = self.proc
            while proc.poll() is None:
                if stop.is_set():
                    self._emit("state", "stopping")
                    self._emit("status", "⏳ Bot to'xtatilmoqda (ma'lumotlar saqlanmoqda)...")
                    time.sleep(2.5)  # botning o'zi bulutli zaxiraga ulgurishi uchun
                    self._terminate(proc)
                    break
                time.sleep(0.2)

            code = proc.wait()
            self.proc = None
            reader.join(timeout=2)
            if stop.is_set():
                self._emit("log", "Kompyuterdagi bot to'xtatildi.")
            else:
                self._emit(
                    "log",
                    f"⚠️ Bot o'zi to'xtadi (kod {code}). Jurnalni tekshiring.",
                )
            self._finish_session(
                use_render, stop_requested=stop.is_set(), code=code, spawned=True,
            )

        def _finish_session(self, use_render: bool, *, stop_requested: bool,
                            code: int | None, spawned: bool) -> None:
            render_ok: bool | None = None
            self._emit("state", "stopping")
            if spawned:
                # Bot yopilishidan oldin oxirgi o'zgarishlar GitHub zaxirasiga yozilsin —
                # Render qayta yoqilganda ularni o'sha yerdan o'qiydi.
                self._flush_backup_to_cloud()
            if use_render:
                self._emit("status", "🌐 Render'dagi bot qayta yoqilmoqda...")
                render_ok = self._resume_render()
            if stop_requested:
                self._emit("state", "stopped")
                if render_ok is False:
                    msg = "⚠️ To'xtatildi, lekin Render'dagi botni tekshirish kerak"
                elif render_ok:
                    msg = "✅ To'xtatildi. Render'dagi bot qayta yoqildi va ishlayapti"
                else:
                    msg = "✅ To'xtatildi"
                self._emit("status", msg)
            else:
                self._emit("state", "failed")
                if render_ok is False:
                    msg = (
                        f"⚠️ Bot kutilmaganda to'xtadi (kod {code}). "
                        "Render'dagi botni ham tekshirish kerak"
                    )
                elif render_ok:
                    msg = (
                        f"⚠️ Bot kutilmaganda to'xtadi (kod {code}). "
                        "Render'dagi bot qayta yoqildi"
                    )
                else:
                    msg = f"⚠️ Bot kutilmaganda to'xtadi (kod {code})"
                self._emit("status", msg)

        def _flush_backup_to_cloud(self) -> None:
            try:
                import cloud

                if not cloud.enabled():
                    return
            except Exception as exc:  # noqa: BLE001
                self._emit("log", f"⚠️ Bulutli zaxira moduli yuklanmadi: {_short(exc)}")
                return
            self._emit("status", "💾 Ma'lumotlar GitHub zaxirasiga saqlanmoqda...")
            try:
                import asyncio

                import db

                db.init_db()
                asyncio.run(cloud.push(db.export_all()))
                self._emit("log", "💾 Oxirgi ma'lumotlar GitHub zaxirasiga saqlandi.")
            except Exception as exc:  # noqa: BLE001
                self._emit("log", f"⚠️ Bulutli zaxiraga saqlash xatosi: {_short(exc)}")

        def _resume_render(self) -> bool:
            try:
                ok = renderctl.resume_and_wait(timeout=90)
            except Exception as exc:  # noqa: BLE001
                ok = False
                self._emit("log", f"❌ Render'ni qayta yoqish xatosi: {_short(exc)}")
            if ok:
                self._emit("log", "✅ Render'dagi bot qayta yoqildi va ishlayapti.")
            else:
                self._emit("log", (
                    "⚠️ Render'dagi bot yoqildi, lekin health-check hali javob bermadi. "
                    "Darhol tekshirish uchun: render_qaytarish.bat yoki Render dashboard."
                ))
            return ok

        def _spawn_bot(self) -> subprocess.Popen:
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUNBUFFERED"] = "1"
            kwargs: dict = {}
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            return subprocess.Popen(
                [_python_exe(), "-u", str(BASE_DIR / "bot.py")],
                cwd=str(BASE_DIR), env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                **kwargs,
            )

        def _read_bot_output(self, proc: subprocess.Popen) -> None:
            try:
                for line in proc.stdout:
                    text = line.rstrip()
                    if not text:
                        continue
                    self._emit("log", text)
                    if "Bot tayyor" in text:
                        self._emit(
                            "status", "✅ Bot tayyor — kompyuterda ishlayapti",
                        )
                    elif "Conflict" in text:
                        self._emit(
                            "status",
                            "⚠️ 409 Conflict: boshqa nusxa ham ishlayapti. "
                            "To'xtatib, qayta urinib ko'ring.",
                        )
            except Exception:  # noqa: BLE001
                pass

        @staticmethod
        def _terminate(proc: subprocess.Popen) -> None:
            try:
                proc.terminate()
                proc.wait(timeout=6)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass

    if not _acquire_single_instance():
        root = tk.Tk()
        root.withdraw()
        messagebox.showwarning(
            "Kontakt bot",
            "Kontakt bot oynasi allaqachon ochiq.\n"
            "Ikkita nusxa bir vaqtda ishlamasligi uchun ochiq oynadan foydalaning.",
        )
        root.destroy()
        return 0

    _trim_log_file()
    root = tk.Tk()
    DesktopApp(root)
    root.mainloop()
    return 0


def _log_startup_error(detail: str) -> None:
    try:
        path = BASE_DIR / "data" / "desktop_error.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(detail, encoding="utf-8")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--resume" in args:
        return cli_resume()
    try:
        return run_gui()
    except Exception as exc:  # noqa: BLE001
        import traceback

        _log_startup_error(traceback.format_exc())
        try:
            from tkinter import messagebox

            messagebox.showerror("Kontakt bot", f"Oynani ochib bo'lmadi:\n{_short(exc)}")
        except Exception:  # noqa: BLE001
            pass
        print(f"❌ Oynani ochib bo'lmadi: {_short(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
