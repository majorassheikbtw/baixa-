"""Na versão instalada, ffmpeg/ffprobe/deno ficam em <instalação>\\bin (ao lado de app\\).
Isso roda antes de qualquer módulo do core, então todos acham as ferramentas do pacote."""
import os
from pathlib import Path

_BIN = Path(__file__).resolve().parent.parent.parent / "bin"
if (_BIN / "ffmpeg.exe").exists() and str(_BIN) not in os.environ.get("PATH", "").split(os.pathsep):
    os.environ["PATH"] = str(_BIN) + os.pathsep + os.environ.get("PATH", "")
