"""Configurações persistentes do Baixaí (ficam em %APPDATA%\\Baixai)."""
import copy
import json
import os
import threading
from pathlib import Path

APP_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "Baixai"
SETTINGS_FILE = APP_DIR / "settings.json"
HISTORY_FILE = APP_DIR / "history.json"


def _downloads_dir() -> Path:
    """Pasta Downloads real do Windows (respeita redirecionamento)."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            import uuid

            guid = uuid.UUID("{374DE290-123F-4565-9164-39C4925E467B}")  # FOLDERID_Downloads

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                            ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

            g = GUID(guid.fields[0], guid.fields[1], guid.fields[2],
                     (ctypes.c_ubyte * 8).from_buffer_copy(guid.bytes[8:]))
            p = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0:
                path = Path(p.value)
                ctypes.windll.ole32.CoTaskMemFree(p)
                return path
        except Exception:
            pass
    return Path.home() / "Downloads"


DEFAULTS = {
    "out_dir": str(_downloads_dir() / "Baixai"),
    "cookies_browser": "",      # '', firefox, edge, chrome, brave, opera, vivaldi
    "cookies_file": "",
    "name_template": "title",   # title | title_id | uploader_title
    "max_parallel": 3,
    "use_gpu": True,
    "auto_update": True,        # procura versão nova ao abrir
    "update_url": "",           # sobrescreve o UPDATE_MANIFEST (testes)
    "last": {
        "mode": "video", "vfmt": "mp4", "quality": "best", "compat": True,
        "afmt": "mp3", "abr": "320", "ifmt": "original", "isrc": "post", "meta": True,
    },
}


class Settings:
    def __init__(self):
        self._lock = threading.Lock()
        self.data = copy.deepcopy(DEFAULTS)
        try:
            saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            for k, v in saved.items():
                if k == "last" and isinstance(v, dict):
                    self.data["last"].update(v)
                elif k in self.data:
                    self.data[k] = v
        except Exception:
            pass

    def __getitem__(self, key):
        return self.data[key]

    def get(self, key, default=None):
        return self.data.get(key, default)

    def update(self, values: dict):
        with self._lock:
            for k, v in (values or {}).items():
                if k == "last" and isinstance(v, dict):
                    self.data["last"].update(v)
                elif k in DEFAULTS:
                    self.data[k] = v
            self._save()

    def _save(self):
        APP_DIR.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, SETTINGS_FILE)

    def snapshot(self) -> dict:
        with self._lock:
            return copy.deepcopy(self.data)
