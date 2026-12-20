"""Análise de links: metadados, qualidades disponíveis e contagem de imagens."""
import re
import subprocess
import sys

import yt_dlp

from . import media, ytlogin
from .errors import translate


class YDL(yt_dlp.YoutubeDL):
    """YoutubeDL que, ao fechar, apaga a cópia temporária dos cookies do login do YouTube."""

    def close(self):
        try:
            super().close()
        finally:
            ytlogin.release(self.params.get("cookiefile"))


class QuietLogger:
    def __init__(self, sink=None):
        self.sink = sink
        self.errors = []
        self.warnings = []

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        self.warnings.append(msg)

    def error(self, msg):
        self.errors.append(msg)
        if self.sink:
            self.sink(msg)


def common_opts(settings: dict) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "windowsfilenames": True,
        "retries": 10,
        "fragment_retries": 10,
        "socket_timeout": 30,
        "color": {"stdout": "never", "stderr": "never"},
    }
    if media.FFMPEG:
        opts["ffmpeg_location"] = media.FFMPEG
    browser = (settings.get("cookies_browser") or "").strip()
    cfile = (settings.get("cookies_file") or "").strip()
    if cfile:
        opts["cookiefile"] = cfile
    elif browser:
        opts["cookiesfrombrowser"] = (browser,)
    # login do YouTube feito dentro do app: cópia temporária (junto com o cookies.txt do usuário, se houver)
    yt = ytlogin.run_cookiefile(cfile)
    if yt:
        opts["cookiefile"] = yt
    return opts


def gallery_cookie_args(settings: dict) -> list:
    cfile = (settings.get("cookies_file") or "").strip()
    browser = (settings.get("cookies_browser") or "").strip()
    if cfile:
        return ["--cookies", cfile]
    if browser:
        return ["--cookies-from-browser", browser]
    return []


def _fmt_duration(sec):
    if not sec:
        return ""
    sec = int(round(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _quality_label(p):
    tag = {4320: "8K", 2160: "4K", 1440: "2K", 1080: "Full HD", 720: "HD"}.get(p, "")
    return f"{p}p", tag


def _qualities(formats):
    best_audio = 0
    for f in formats:
        if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none"):
            best_audio = max(best_audio, f.get("filesize") or f.get("filesize_approx") or 0)
    groups = {}
    for f in formats:
        if f.get("vcodec") == "none":
            continue
        if f.get("ext") in ("mhtml",) or "storyboard" in (f.get("format_note") or ""):
            continue
        w, h = f.get("width"), f.get("height")
        if not (w or h):
            continue
        p = min(w, h) if (w and h) else (h or w)
        if p < 100:
            continue
        g = groups.setdefault(p, {"p": p, "fps": 0, "size": 0, "audio_in": False})
        g["fps"] = max(g["fps"], int(round(f.get("fps") or 0)))
        size = f.get("filesize") or f.get("filesize_approx") or 0
        g["size"] = max(g["size"], size)
        if f.get("acodec") not in (None, "none"):
            g["audio_in"] = True
    out = []
    for p in sorted(groups, reverse=True):
        g = groups[p]
        label, tag = _quality_label(p)
        size = g["size"] + (0 if g["audio_in"] else best_audio) if g["size"] else 0
        out.append({"p": p, "label": label, "tag": tag, "fps": g["fps"], "size": size})
    return out


def _best_thumb(info):
    if info.get("thumbnail"):
        return info["thumbnail"]
    thumbs = info.get("thumbnails") or []
    if thumbs:
        return thumbs[-1].get("url")
    entries = info.get("entries") or []
    for e in entries:
        if not e:
            continue
        if e.get("thumbnail"):
            return e["thumbnail"]
        if e.get("thumbnails"):
            return e["thumbnails"][-1].get("url")
    return ""


def analyze_spotify(url: str) -> dict:
    from . import spotify
    try:
        data = spotify.fetch(url)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, **translate(str(e))}
    single = data["kind"] == "track"
    kinds = {"track": "Música", "album": "Álbum", "playlist": "Playlist", "artist": "Mais tocadas do artista"}
    return {
        "ok": True, "spotify": True,
        "kind": "single" if single else "playlist",
        "sp_kind": kinds.get(data["kind"], data["kind"]),
        "id": data["id"], "title": data["title"], "uploader": data["owner"],
        "duration": data["duration"], "duration_str": _fmt_duration(data["duration"]),
        "extractor": "Spotify", "webpage_url": url,
        "thumbnail": data["cover"], "thumb_data": media.preview_data_url(data["cover"]),
        "qualities": [], "has_video": False, "has_audio": True,
        "count": len(data["tracks"]), "has_list": False, "view_count": 0, "upload_date": "",
        "tracks_preview": [f"{', '.join(t['artists'])} — {t['title']}" for t in data["tracks"][:6]],
    }


def analyze(url: str, settings: dict) -> dict:
    from .spotify import is_spotify
    if is_spotify(url):
        return analyze_spotify(url)
    logger = QuietLogger()
    opts = common_opts(settings)
    opts.update({
        "skip_download": True,
        "extract_flat": "in_playlist",
        "noplaylist": True,
        "logger": logger,
    })
    try:
        with YDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            info = ydl.sanitize_info(info)
    except Exception as e:  # noqa: BLE001
        err = translate(str(e) or (logger.errors[-1] if logger.errors else ""))
        return {"ok": False, **err}

    is_playlist = info.get("_type") == "playlist"
    entries = [e for e in (info.get("entries") or []) if e] if is_playlist else []
    formats = info.get("formats") or []
    if is_playlist and not formats and entries and entries[0].get("formats"):
        formats = entries[0].get("formats")  # posts com vários vídeos (ex.: X)

    qualities = _qualities(formats)
    has_video = bool(qualities) or (is_playlist and not formats)
    has_audio = any(f.get("acodec") not in (None, "none") for f in formats) or not formats
    if info.get("extractor_key", "").lower().startswith("soundcloud"):
        has_video = False
    thumb = _best_thumb(info)

    return {
        "ok": True,
        "kind": "playlist" if is_playlist else "single",
        "id": info.get("id"),
        "title": info.get("title") or info.get("fulltitle") or url,
        "uploader": info.get("uploader") or info.get("channel") or info.get("uploader_id") or "",
        "duration": info.get("duration") or 0,
        "duration_str": _fmt_duration(info.get("duration")),
        "extractor": info.get("extractor_key") or info.get("extractor") or "",
        "webpage_url": info.get("webpage_url") or url,
        "thumbnail": thumb or "",
        "thumb_data": media.preview_data_url(thumb, referer=info.get("webpage_url")),
        "qualities": qualities,
        "has_video": has_video,
        "has_audio": has_audio,
        "count": len(entries) if is_playlist else 1,
        "has_list": (not is_playlist) and bool(re.search(r"[?&]list=", url)),
        "view_count": info.get("view_count") or 0,
        "upload_date": info.get("upload_date") or "",
    }


def analyze_images(url: str, settings: dict) -> dict:
    """Usa o gallery-dl para descobrir quantas imagens o post tem."""
    cmd = [sys.executable, "-m", "gallery_dl", "-g", "--no-colors", "--range", "1-200"]
    cmd += gallery_cookie_args(settings)
    cmd.append(url)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=90, creationflags=media.NO_WINDOW)
    except subprocess.TimeoutExpired:
        return {"ok": False, "message": "Demorou demais para ler o post.", "hint": "", "raw": ""}
    urls = [ln.strip() for ln in r.stdout.splitlines() if ln.strip().startswith("http")]
    videos = [ln for ln in r.stdout.splitlines() if ln.strip().startswith("ytdl:")]
    images = [u for u in urls if not re.search(r"\.(mp4|m3u8|webm|mov)(\?|$)", u, re.I)]
    if not urls and not videos:
        err = translate(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "")
        if not err["raw"]:
            err = {"message": "Não encontrei imagens nesse link.", "hint": "", "raw": ""}
        elif "Unsupported URL" in r.stderr or "No suitable extractor" in r.stderr:
            err = {"message": "Esse site não tem suporte para baixar as fotos do post. Tente 'Capa / miniatura'.",
                   "hint": "", "raw": err["raw"]}
        return {"ok": False, **err}
    return {
        "ok": True,
        "count": len(images),
        "videos": len(urls) - len(images) + len(videos),
        "preview": media.preview_data_url(images[0], referer=url) if images else "",
        "previews": [media.preview_data_url(u, referer=url, max_w=200) for u in images[1:5]],
    }
