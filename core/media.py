"""Utilitários de mídia: ffprobe/ffmpeg, conversão final de vídeo e de imagens."""
import base64
import io
import json
import os
import shutil
import subprocess
import threading
import urllib.request
from pathlib import Path

NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif", ".heic", ".tif", ".tiff"}


class Cancelled(Exception):
    pass


def run_quiet(cmd, timeout=None):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=NO_WINDOW, timeout=timeout)


# ---------------------------------------------------------------- probe / gpu
def probe(path) -> dict:
    if not FFPROBE:
        return {}
    r = run_quiet([FFPROBE, "-v", "error", "-show_entries",
                   "stream=index,codec_type,codec_name,width,height,pix_fmt,bit_rate:format=duration,bit_rate",
                   "-of", "json", str(path)], timeout=60)
    try:
        data = json.loads(r.stdout or "{}")
    except json.JSONDecodeError:
        return {}
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"
              and s.get("codec_name") not in ("mjpeg", "png")), None)
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    fmt = data.get("format", {})
    try:
        dur = float(fmt.get("duration") or 0)
    except ValueError:
        dur = 0.0
    try:
        total_br = int(fmt.get("bit_rate") or 0)
    except ValueError:
        total_br = 0
    return {"video": v, "audio": a, "duration": dur, "bit_rate": total_br}


def _video_bitrate(info) -> int:
    v, a = info.get("video") or {}, info.get("audio") or {}
    try:
        br = int(v.get("bit_rate") or 0)
    except ValueError:
        br = 0
    if not br and info.get("bit_rate"):
        try:
            ab = int(a.get("bit_rate") or 128000) if a else 0
        except ValueError:
            ab = 128000
        br = max(0, info["bit_rate"] - ab)
    return br


def _h264_maxrate(info) -> int:
    """Teto de bitrate pra recodificação: evita que um HEVC/VP9 de 1 MB vire um H.264 de 8 MB."""
    v = info.get("video") or {}
    p = min(v.get("width") or 0, v.get("height") or 0) or (v.get("height") or 720)
    floor = 16e6 if p >= 2000 else 10e6 if p >= 1400 else 6e6 if p >= 1000 else 3.5e6 if p >= 700 else 2e6
    factor = {"hevc": 1.8, "av1": 2.0, "vp9": 1.6, "vp8": 1.2}.get(v.get("codec_name"), 1.3)
    src = _video_bitrate(info)
    return int(max(src * factor, floor / 2) if src else floor)


_nvenc = None
_nvenc_lock = threading.Lock()


def nvenc_available() -> bool:
    global _nvenc
    with _nvenc_lock:
        if _nvenc is None:
            _nvenc = False
            if FFMPEG:
                try:
                    r = run_quiet([FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                                   "-i", "color=black:s=256x256:d=0.2", "-c:v", "h264_nvenc",
                                   "-f", "null", "-"], timeout=30)
                    _nvenc = r.returncode == 0
                except Exception:
                    _nvenc = False
        return _nvenc


# ------------------------------------------------------------- video finalize
# codecs aceitos sem recodificar, por contêiner
ACCEPT = {
    "mp4": ({"h264", "hevc", "av1", "vp9", "mpeg4"}, {"aac", "mp3", "opus", "alac", "flac", "ac3", "eac3"}),
    "mov": ({"h264", "hevc", "prores", "mpeg4", "mjpeg"}, {"aac", "mp3", "alac", "pcm_s16le", "pcm_s24le"}),
    "mkv": (None, None),
    "webm": ({"vp8", "vp9", "av1"}, {"opus", "vorbis"}),
}


def _codec_ok(stream, allowed, compat_set):
    if stream is None:
        return True
    name = stream.get("codec_name")
    if compat_set is not None:
        return name in compat_set
    return allowed is None or name in allowed


def plan_finalize(path: Path, target: str, compat: bool):
    """Decide o que fazer com o arquivo baixado: nada, remux ou recodificar."""
    info = probe(path)
    vset, aset = ACCEPT.get(target, (None, None))
    use_compat = compat and target in ("mp4", "mov", "mkv")
    v_ok = _codec_ok(info.get("video"), vset, {"h264"} if use_compat else None)
    if use_compat and info.get("video") and info["video"].get("pix_fmt") not in (None, "yuv420p", "yuvj420p"):
        v_ok = False
    a_ok = _codec_ok(info.get("audio"), aset, {"aac", "mp3"} if use_compat else None)
    same_ext = path.suffix.lower().lstrip(".") == target
    if v_ok and a_ok and same_ext:
        action = "none"
    elif v_ok and a_ok:
        action = "remux"
    else:
        action = "encode"
    return action, v_ok, a_ok, info


def finalize_video(path, target, compat, use_gpu, on_progress=None, cancel_event=None):
    """Garante que o arquivo final está no contêiner/codec pedido. Retorna o caminho final."""
    path = Path(path)
    if not FFMPEG or not path.exists():
        return path
    action, v_ok, a_ok, info = plan_finalize(path, target, compat)
    if action == "none":
        return path

    final = path.with_suffix("." + target)
    tmp = path.with_name(path.stem + ".baixai-tmp." + target)
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(path),
           "-map", "0:v:0?", "-map", "0:a:0?"]
    gpu = False
    if v_ok:
        cmd += ["-c:v", "copy"]
    elif target == "webm":
        cmd += ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "31", "-deadline", "realtime",
                "-cpu-used", "8", "-row-mt", "1", "-pix_fmt", "yuv420p"]
    elif use_gpu and nvenc_available():
        gpu = True
        mr = _h264_maxrate(info)
        cmd += ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", "21",
                "-b:v", "0", "-maxrate", str(mr), "-bufsize", str(mr * 2),
                "-profile:v", "high", "-pix_fmt", "yuv420p"]
    else:
        mr = _h264_maxrate(info)
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-maxrate", str(mr),
                "-bufsize", str(mr * 2), "-pix_fmt", "yuv420p"]
    if a_ok:
        cmd += ["-c:a", "copy"]
    elif target == "webm":
        cmd += ["-c:a", "libopus", "-b:a", "160k"]
    else:
        cmd += ["-c:a", "aac", "-b:a", "192k"]
    if target in ("mp4", "mov"):
        cmd += ["-movflags", "+faststart"]
    cmd += ["-progress", "pipe:1", "-nostats", str(tmp)]

    if on_progress:
        label = "Ajustando contêiner" if action == "remux" else (
            "Convertendo p/ H.264 (GPU)" if gpu else "Convertendo vídeo")
        on_progress(label, 0.0 if action == "encode" else None)

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    err_lines = []
    t = threading.Thread(target=lambda: err_lines.extend(proc.stderr.readlines()), daemon=True)
    t.start()
    dur = info.get("duration") or 0
    try:
        for line in proc.stdout:
            if cancel_event is not None and cancel_event.is_set():
                proc.kill()
                raise Cancelled()
            if line.startswith("out_time_us=") and dur and on_progress and action == "encode":
                try:
                    us = int(line.split("=", 1)[1])
                    on_progress(None, max(0.0, min(99.0, us / 1e6 / dur * 100)))
                except ValueError:
                    pass
        proc.wait()
    except Cancelled:
        proc.wait()
        tmp.unlink(missing_ok=True)
        raise
    t.join(timeout=2)
    if proc.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("Falha ao converter com ffmpeg: " + "".join(err_lines[-3:]).strip())
    if final != path and final.exists():
        final = _unique(final)
    path.unlink(missing_ok=True)
    os.replace(tmp, final)
    return final


def _unique(p: Path) -> Path:
    i = 2
    while True:
        cand = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not cand.exists():
            return cand
        i += 1


# -------------------------------------------------------------------- images
def fetch_bytes(url, referer=None, timeout=20, limit=40 * 1024 * 1024) -> bytes:
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit)


def preview_data_url(url, referer=None, max_w=640) -> str:
    """Baixa uma imagem e devolve um data: URL JPEG pequeno, para a prévia na interface."""
    if not url:
        return ""
    try:
        from PIL import Image
        raw = fetch_bytes(url, referer=referer, timeout=12)
        im = Image.open(io.BytesIO(raw))
        im.thumbnail((max_w, max_w))
        if im.mode not in ("RGB", "L"):
            bg = Image.new("RGB", im.size, (18, 20, 28))
            im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1])
            im = bg
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=82)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return ""


PIL_FORMATS = {"jpg": "JPEG", "png": "PNG", "webp": "WEBP"}


def convert_image(path, target: str) -> Path:
    """Converte uma imagem para jpg/png/webp. 'original' não mexe."""
    path = Path(path)
    if target == "original" or path.suffix.lower() not in IMAGE_EXTS:
        return path
    cur = path.suffix.lower().lstrip(".").replace("jpeg", "jpg")
    if cur == target:
        return path
    out = path.with_suffix("." + target)
    if out.exists():
        out = _unique(out)
    try:
        from PIL import Image
        with Image.open(path) as im:
            if getattr(im, "is_animated", False) and target == "webp":
                im.save(out, "WEBP", save_all=True, quality=92)
            else:
                im.seek(0)
                frame = im
                if target == "jpg":
                    if frame.mode in ("RGBA", "LA", "P"):
                        rgba = frame.convert("RGBA")
                        bg = Image.new("RGB", rgba.size, (255, 255, 255))
                        bg.paste(rgba, mask=rgba.split()[-1])
                        frame = bg
                    else:
                        frame = frame.convert("RGB")
                    frame.save(out, "JPEG", quality=95, subsampling=0)
                elif target == "png":
                    frame.save(out, "PNG", optimize=True)
                else:
                    frame.save(out, "WEBP", quality=92)
    except Exception:
        if not FFMPEG:
            return path
        r = run_quiet([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(path),
                       "-frames:v", "1", str(out)], timeout=120)
        if r.returncode != 0 or not out.exists():
            return path
    path.unlink(missing_ok=True)
    return out


def sniff_image_ext(raw: bytes) -> str:
    if raw[:3] == b"\xff\xd8\xff":
        return "jpg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if raw[4:12] in (b"ftypavif", b"ftypavis"):
        return "avif"
    return "jpg"
