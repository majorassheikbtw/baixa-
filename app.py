"""Baixaí — baixador de vídeos, áudios e imagens (YouTube, TikTok, X, Instagram e +)."""
import ctypes
import os
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))  # core/__init__.py põe a pasta bin do pacote no PATH

import webview  # noqa: E402

from core import media, updater, ytlogin  # noqa: E402
from core.analyze import analyze, analyze_images  # noqa: E402
from core.jobs import JobManager, cleanup_work_dirs  # noqa: E402
from core.settings import APP_DIR, Settings  # noqa: E402
from core.version import VERSION  # noqa: E402

APP_NAME = "Baixaí"
ICON = ROOT / "ui" / "icon.ico"


def _clipboard_text() -> str:
    if os.name != "nt":
        return ""
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    if not user32.OpenClipboard(None):
        return ""
    try:
        h = user32.GetClipboardData(13)  # CF_UNICODETEXT
        if not h:
            return ""
        p = kernel32.GlobalLock(h)
        if not p:
            return ""
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def _pkg_version(name):
    try:
        from importlib.metadata import version
        return version(name)
    except Exception:
        return "?"


class Api:
    def __init__(self):
        self._settings = Settings()
        cleanup_work_dirs(self._settings["out_dir"])
        updater.cleanup_leftovers()
        ytlogin.cleanup_temp(0)
        self._jobs = JobManager(self._settings)
        self._updater = updater.Updater(self._settings)
        self._yt = ytlogin.LoginFlow()
        self._window = None

    # ---------------------------------------------------------------- estado
    def get_state(self):
        return {
            "app": APP_NAME, "version": VERSION,
            "settings": self._settings.snapshot(),
            "tools": {
                "yt_dlp": _pkg_version("yt-dlp"),
                "gallery_dl": _pkg_version("gallery-dl"),
                "ffmpeg": bool(media.FFMPEG),
            },
        }

    def gpu_status(self):
        return {"nvenc": media.nvenc_available()}

    def save_settings(self, values):
        self._settings.update(values or {})
        return self._settings.snapshot()

    # --------------------------------------------------------------- análise
    def analyze(self, url):
        return analyze((url or "").strip(), self._settings.snapshot())

    def analyze_images(self, url):
        return analyze_images((url or "").strip(), self._settings.snapshot())

    # -------------------------------------------------------------- downloads
    def start_download(self, url, opts):
        url = (url or "").strip()
        if not url:
            return {"ok": False, "message": "Cole um link primeiro."}
        job = self._jobs.add(url, opts or {})
        return {"ok": True, "id": job.id}

    def list_jobs(self):
        return self._jobs.list()

    def cancel(self, job_id):
        return self._jobs.cancel(job_id)

    def remove_job(self, job_id):
        self._jobs.remove(job_id)
        return True

    def clear_finished(self):
        self._jobs.clear_finished()
        return True

    # -------------------------------------------------------------- arquivos
    def open_file(self, path):
        if path and Path(path).exists():
            os.startfile(path)  # noqa: S606
            return True
        return False

    def reveal(self, path):
        if path and Path(path).exists():
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            return True
        return self.open_folder()

    def open_folder(self, path=None):
        folder = Path(path or self._settings["out_dir"])
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(str(folder))  # noqa: S606
        return True

    def choose_folder(self):
        res = self._window.create_file_dialog(webview.FileDialog.FOLDER,
                                              directory=self._settings["out_dir"])
        if res:
            path = res[0] if isinstance(res, (list, tuple)) else res
            self._settings.update({"out_dir": path})
            return path
        return None

    def choose_cookies_file(self):
        res = self._window.create_file_dialog(webview.FileDialog.OPEN,
                                              file_types=("Cookies (*.txt)", "Todos os arquivos (*.*)"))
        if res:
            path = res[0] if isinstance(res, (list, tuple)) else res
            self._settings.update({"cookies_file": path})
            return path
        return None

    def clipboard(self):
        try:
            return _clipboard_text()
        except Exception:
            return ""

    # ------------------------------------------------------- conta do YouTube
    def youtube_status(self):
        return self._yt.snapshot()

    def youtube_login(self):
        def create(url):
            # sem js_api: a página do Google não enxerga nenhuma função do Baixaí
            return webview.create_window(
                "Entrar no YouTube — Baixaí", url, width=520, height=760, min_size=(420, 560),
                background_color="#ffffff")
        ok = self._yt.start(create, _style_window)
        return {"ok": ok, **self._yt.snapshot()}

    def youtube_logout(self):
        ytlogin.logout()
        self._yt.state, self._yt.message = "idle", ""
        try:
            self._window.clear_cookies()  # sessão guardada na janela de login (o app não usa cookies)
        except Exception:
            pass
        return self._yt.snapshot()

    # -------------------------------------------------- atualização do app
    def check_update(self):
        return updater.check(self._settings.snapshot())

    def start_update(self):
        if self._jobs.active_count():
            return {"ok": False, "message": "Espere os downloads terminarem (ou cancele) para atualizar."}
        return {"ok": self._updater.start()}

    def update_status(self):
        return self._updater.status()

    def restart_app(self):
        if self._jobs.active_count():
            return {"ok": False, "message": "Ainda tem download rodando."}
        flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0  # DETACHED_PROCESS | NEW_PROCESS_GROUP
        subprocess.Popen(updater.restart_command(), cwd=str(ROOT), creationflags=flags, close_fds=True)
        threading.Timer(0.3, self._window.destroy).start()
        return {"ok": True}

    # ----------------------------------------------------------- atualização
    def update_tools(self):
        cmd = [sys.executable, "-m", "pip", "install", "-U", "--disable-pip-version-check",
               "yt-dlp[default,curl-cffi]", "gallery-dl"]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=media.NO_WINDOW)
        if r.returncode != 0:
            return {"ok": False, "message": (r.stderr or r.stdout).strip().splitlines()[-1:]}
        # versões novas valem a partir do próximo início do programa
        from importlib import metadata
        try:
            metadata.distributions.cache_clear()  # type: ignore[attr-defined]
        except Exception:
            pass
        out = subprocess.run([sys.executable, "-c",
                              "from importlib.metadata import version as v;"
                              "print(v('yt-dlp'), v('gallery-dl'))"],
                             capture_output=True, text=True, creationflags=media.NO_WINDOW).stdout.split()
        return {"ok": True, "yt_dlp": out[0] if out else "?", "gallery_dl": out[1] if len(out) > 1 else "?",
                "changed": "Successfully installed" in r.stdout}


# ---------------------------------------------------------------- janela
def _style_window(window):
    """Barra de título escura + ícone (Windows 11)."""
    if os.name != "nt":
        return
    try:
        hwnd = window.native.Handle.ToInt64()
    except Exception:
        hwnd = ctypes.windll.user32.FindWindowW(None, window.title or APP_NAME)
    if not hwnd:
        return
    dwm = ctypes.windll.dwmapi
    on = ctypes.c_int(1)
    dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(on), 4)  # modo escuro
    color = ctypes.c_int(0x00140F0C)  # COLORREF 0x00BBGGRR -> #0c0f14
    dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 35, ctypes.byref(color), 4)
    if ICON.exists():
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        for size, which in ((16, 0), (32, 1)):  # ICON_SMALL, ICON_BIG
            h = user32.LoadImageW(None, str(ICON), 1, size * 2 if which else size,
                                  size * 2 if which else size, 0x10)
            if h:
                user32.SendMessageW(ctypes.c_void_p(hwnd), 0x80, which, ctypes.c_void_p(h))


def _initial_size(want=(1300, 940)):
    """Tamanho inicial que cabe na área útil da tela (descontando a barra de tarefas)."""
    if os.name != "nt":
        return want
    try:
        from ctypes import wintypes
        rect = wintypes.RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(rect), 0)  # SPI_GETWORKAREA
        scale = ctypes.windll.user32.GetDpiForSystem() / 96 if hasattr(ctypes.windll.user32, "GetDpiForSystem") else 1
        aw = (rect.right - rect.left) / scale
        ah = (rect.bottom - rect.top) / scale
        return int(min(want[0], aw - 40)), int(min(want[1], ah - 30))
    except Exception:
        return want


def main():
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Baixai.App")
        except Exception:
            pass
    APP_DIR.mkdir(parents=True, exist_ok=True)
    api = Api()
    width, height = _initial_size()
    window = webview.create_window(
        APP_NAME, str(ROOT / "ui" / "index.html"), js_api=api,
        width=width, height=height, min_size=(980, 660), background_color="#0c0f14",
        text_select=False,
    )
    api._window = window
    window.events.shown += lambda: threading.Timer(0.05, _style_window, args=(window,)).start()
    threading.Thread(target=media.nvenc_available, daemon=True).start()
    debug = "--debug" in sys.argv
    webview.start(debug=debug, storage_path=str(APP_DIR / "webview"), private_mode=False)


if __name__ == "__main__":
    main()
