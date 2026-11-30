"""Atualização interna do Baixaí.

Fluxo: lê o manifesto (latest.json) -> se a versão for maior, baixa o .zip -> confere o SHA-256 ->
extrai numa pasta temporária -> troca app.py/core/ui/requirements.txt (guardando backup) ->
instala dependências novas se o requirements mudou -> pede pra reiniciar.
Se qualquer passo falhar, os arquivos antigos voltam pro lugar.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from . import media
from .version import UPDATE_MANIFEST, VERSION

ROOT = Path(__file__).resolve().parent.parent
MANAGED = ("app.py", "core", "ui", "requirements.txt")
UPD = ROOT / ".update"


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:4]) or (0,)


def manifest_url(settings) -> str:
    return (settings.get("update_url") or UPDATE_MANIFEST or "").strip()


def _check_url(url):
    u = urllib.parse.urlparse(url)
    if u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")):
        return
    raise ValueError("Endereço de atualização inseguro (precisa ser https).")


def _open(url, timeout=20):
    _check_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": f"Baixai/{VERSION}", "Cache-Control": "no-cache"})
    return urllib.request.urlopen(req, timeout=timeout)


def check(settings) -> dict:
    url = manifest_url(settings)
    base = {"current": VERSION, "configured": bool(url)}
    if not url:
        return {"ok": True, "available": False, **base}
    try:
        with _open(url, timeout=12) as r:
            data = json.loads(r.read(1_000_000).decode("utf-8"))
        latest = str(data.get("version", "")).strip()
        if not latest:
            raise ValueError("manifesto sem versão")
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "available": False, "message": "Não consegui verificar atualizações agora.",
                "raw": str(e)[:200], **base}
    return {"ok": True, "available": vtuple(latest) > vtuple(VERSION), "latest": latest,
            "notes": str(data.get("notes", ""))[:2000], "date": data.get("date", ""),
            "size": data.get("size", 0), **base}


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _rm(p: Path):
    if p.is_dir():
        shutil.rmtree(p, ignore_errors=True)
    elif p.exists():
        p.unlink()


def _move(src: Path, dst: Path):
    """os.replace com novas tentativas (antivírus/indexador às vezes seguram arquivos por um instante)."""
    for i in range(8):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            time.sleep(0.25 * (i + 1))
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
        shutil.rmtree(src, ignore_errors=True)
    else:
        shutil.copy2(src, dst)
        src.unlink()


def _extract_safe(zpath: Path, dest: Path):
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            top = name.split("/", 1)[0]
            if top not in MANAGED or name.startswith("/") or ".." in name.split("/"):
                continue  # ignora qualquer coisa fora dos arquivos do programa
            target = (dest / name).resolve()
            if root not in target.parents and target != root:
                continue
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def _python_console():
    exe = Path(sys.executable)
    py = exe.with_name("python.exe")
    return str(py if py.exists() else exe)


def cleanup_leftovers():
    """Na abertura: apaga downloads/staging de atualizações (o backup da versão anterior fica)."""
    if UPD.exists():
        for p in UPD.iterdir():
            if not p.name.startswith("backup-"):
                _rm(p)


class Updater:
    def __init__(self, settings):
        self.settings = settings
        self.state = "idle"          # idle | downloading | installing | ready | error
        self.progress = 0.0
        self.message = ""
        self.version = ""
        self._lock = threading.Lock()

    def status(self):
        return {"state": self.state, "progress": round(self.progress, 1), "message": self.message,
                "version": self.version, "current": VERSION}

    def start(self):
        with self._lock:
            if self.state in ("downloading", "installing", "ready"):
                return False
            self.state, self.progress, self.message = "downloading", 0.0, "Procurando a versão nova…"
        threading.Thread(target=self._run, daemon=True).start()
        return True

    # ------------------------------------------------------------------ passos
    def _run(self):
        try:
            s = self.settings.snapshot()
            murl = manifest_url(s)
            if not murl:
                raise RuntimeError("Canal de atualização não configurado.")
            with _open(murl, timeout=15) as r:
                m = json.loads(r.read(1_000_000).decode("utf-8"))
            ver = str(m.get("version", "")).strip()
            sha = str(m.get("sha256", "")).lower().strip()
            if vtuple(ver) <= vtuple(VERSION):
                raise RuntimeError("Você já está na versão mais recente.")
            if not m.get("url") or not re.fullmatch(r"[0-9a-f]{64}", sha):
                raise RuntimeError("O manifesto da atualização está incompleto.")
            self.version = ver
            url = urllib.parse.urljoin(murl, m["url"])
            UPD.mkdir(exist_ok=True)
            if os.name == "nt":
                import ctypes
                ctypes.windll.kernel32.SetFileAttributesW(str(UPD), 0x02)
            zpath = UPD / f"Baixai-{ver}.zip"
            self._download(url, zpath)

            self.message = "Conferindo o arquivo…"
            if _sha256(zpath) != sha:
                zpath.unlink(missing_ok=True)
                raise RuntimeError("O arquivo baixado não confere (SHA-256 diferente). Nada foi alterado.")

            self.state, self.progress, self.message = "installing", 0.0, "Instalando…"
            staging = UPD / "staging"
            _rm(staging)
            _extract_safe(zpath, staging)
            for need in ("app.py", "core/version.py", "ui/index.html"):
                if not (staging / need).exists():
                    raise RuntimeError("O pacote da atualização está incompleto. Nada foi alterado.")
            staged = re.search(r'VERSION\s*=\s*"([^"]+)"', (staging / "core/version.py").read_text(encoding="utf-8"))
            if not staged or vtuple(staged.group(1)) != vtuple(ver):
                raise RuntimeError("O pacote não é da versão anunciada. Nada foi alterado.")

            req_old = (ROOT / "requirements.txt").read_text(encoding="utf-8") if (ROOT / "requirements.txt").exists() else ""
            backup = UPD / f"backup-{VERSION}"
            self._swap(staging, backup)
            req_new = (ROOT / "requirements.txt").read_text(encoding="utf-8") if (ROOT / "requirements.txt").exists() else ""
            if req_new.strip() and req_new != req_old:
                self.message = "Instalando dependências novas…"
                r = subprocess.run([_python_console(), "-m", "pip", "install", "--disable-pip-version-check",
                                    "-r", str(ROOT / "requirements.txt")], capture_output=True, text=True,
                                   encoding="utf-8", errors="replace", creationflags=media.NO_WINDOW)
                if r.returncode != 0:
                    self._restore(backup)
                    raise RuntimeError("Falha ao instalar dependências; voltei para a versão anterior.")
            _rm(staging)
            zpath.unlink(missing_ok=True)
            self.state, self.progress = "ready", 100.0
            self.message = f"Versão {ver} instalada. Reinicie o Baixaí para usar."
        except Exception as e:  # noqa: BLE001
            self.state = "error"
            self.message = str(e) or "Falha na atualização."

    def _download(self, url, dest: Path):
        self.message = "Baixando atualização…"
        tmp = dest.with_suffix(".part")
        with _open(url, timeout=30) as r, open(tmp, "wb") as out:
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if total:
                    self.progress = done / total * 100
                if done > 500 * 1024 * 1024:
                    raise RuntimeError("Pacote de atualização grande demais.")
        os.replace(tmp, dest)

    def _swap(self, staging: Path, backup: Path):
        _rm(backup)
        backup.mkdir(parents=True)
        try:
            for name in MANAGED:
                src, dst = staging / name, ROOT / name
                if not src.exists():
                    continue
                if dst.exists():
                    _move(dst, backup / name)
                _move(src, dst)
        except Exception:
            self._restore(backup)
            raise

    def _restore(self, backup: Path):
        for name in MANAGED:
            b = backup / name
            if b.exists():
                _rm(ROOT / name)
                _move(b, ROOT / name)


def restart_command():
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return [str(pyw if pyw.exists() else exe), str(ROOT / "app.py")]
