"""Fila de downloads: cada item roda em uma thread, com progresso e cancelamento."""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import yt_dlp
from yt_dlp.postprocessor import PostProcessor
from yt_dlp.utils import download_range_func

from . import media, spotify
from .analyze import QuietLogger, common_opts, gallery_cookie_args
from .errors import translate
from .settings import APP_DIR, HISTORY_FILE

NAME_TEMPLATES = {
    "title": "%(title).170B",
    "title_id": "%(title).150B [%(id)s]",
    "uploader_title": "%(uploader,channel,uploader_id).50B - %(title).140B",
}
WORK_DIRNAME = ".baixai-temp"


def _hide(path: Path):
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x02)  # FILE_ATTRIBUTE_HIDDEN
        except Exception:
            pass


def _move_out(p: Path, work: Path, out_dir: Path) -> Path:
    """Move um arquivo pronto da pasta de trabalho para o destino, sem sobrescrever nada."""
    try:
        rel = p.relative_to(work)
    except ValueError:
        return p
    dest = out_dir / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest = media._unique(dest)
    try:
        os.replace(p, dest)
    except OSError:
        shutil.move(str(p), str(dest))
    return dest


def _safe_name(text, limit=150):
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", text or "").strip()
    name = re.sub(r"\s{2,}", " ", name)[:limit].rstrip(" .")
    return name or "sem nome"


def cleanup_work_dirs(out_dir):
    """Apaga sobras de downloads interrompidos (programa fechado no meio)."""
    shutil.rmtree(Path(out_dir) / WORK_DIRNAME, ignore_errors=True)
AUDIO_CODEC = {"mp3": "mp3", "wav": "wav", "flac": "flac", "m4a": "m4a", "opus": "opus", "ogg": "vorbis"}
PP_NAMES = {
    "Merger": "Juntando vídeo e áudio",
    "FFmpegMerger": "Juntando vídeo e áudio",
    "ExtractAudio": "Convertendo áudio",
    "FFmpegExtractAudio": "Convertendo áudio",
    "EmbedThumbnail": "Colocando a capa",
    "Metadata": "Gravando metadados",
    "FFmpegMetadata": "Gravando metadados",
    "ThumbnailsConvertor": "Preparando a capa",
    "FFmpegThumbnailsConvertor": "Preparando a capa",
    "FixupM3u8": "Corrigindo arquivo",
    "FFmpegFixupM3u8": "Corrigindo arquivo",
    "FixupStretched": "Corrigindo arquivo",
    "FixupDuplicateMoov": "Corrigindo arquivo",
    "FixupTimestamp": "Corrigindo arquivo",
    "MoveFiles": "Finalizando",
    "MoveFilesAfterDownload": "Finalizando",
}


def parse_time(text):
    """'1:23', '01:02:03', '83', '1:23.5' -> segundos (float) | None."""
    text = (text or "").strip().replace(",", ".")
    if not text:
        return None
    parts = text.split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        raise ValueError(f"Tempo inválido: {text}")
    sec = 0.0
    for n in nums:
        sec = sec * 60 + n
    return sec


def _stamp(sec):
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h{m:02d}m{s:02d}s" if h else f"{m}m{s:02d}s"


def human_bytes(n):
    if not n:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def human_eta(s):
    if s is None or s < 0 or s > 86400 * 2:
        return ""
    s = int(s)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}h{m:02d}m" if h else (f"{m}m{s:02d}s" if m else f"{s}s")


class BaixaiCapturePP(PostProcessor):
    """Roda antes do download: guarda quais formatos (vídeo/áudio) foram escolhidos e o tamanho."""

    def __init__(self, job):
        super().__init__(None)
        self.job = job

    def run(self, info):
        self.job._req = [{"id": f.get("format_id"), "vcodec": f.get("vcodec") or "none",
                          "size": f.get("filesize") or f.get("filesize_approx") or 0}
                         for f in (info.get("requested_formats") or [])]
        return [], info


class Job:
    def __init__(self, url, opts):
        self.id = uuid.uuid4().hex[:10]
        self.url = url
        self.opts = opts
        self.mode = opts.get("mode", "video")
        self.platform = opts.get("platform", "auto")
        self.title = opts.get("title") or url
        self.label = opts.get("label", "")
        self.status = "queued"          # queued | running | done | error | canceled
        self.stage = "Na fila"
        self.progress = 0.0             # 0..100, None = indeterminado
        self.speed = ""
        self.eta = ""
        self.size = ""
        self.error = None
        self.notes = []
        self.files = []
        self.created = time.time()
        self.finished = None
        self.cancel = threading.Event()
        self._temps = set()
        self._finals = []
        self._req = []
        self._item = None

    def to_dict(self):
        return {
            "id": self.id, "url": self.url, "mode": self.mode, "platform": self.platform,
            "title": self.title, "label": self.label, "status": self.status, "stage": self.stage,
            "progress": None if self.progress is None else round(self.progress, 1),
            "speed": self.speed, "eta": self.eta, "size": self.size, "error": self.error,
            "notes": self.notes[-3:], "files": [str(f) for f in self.files],
            "created": self.created, "finished": self.finished,
        }


class JobManager:
    def __init__(self, settings):
        self.settings = settings
        self.jobs = {}
        self.lock = threading.Lock()
        self._sem_size = max(1, int(settings["max_parallel"]))
        self.sem = threading.BoundedSemaphore(self._sem_size)
        self._load_history()

    # ------------------------------------------------------------ public api
    def add(self, url, opts):
        job = Job(url, opts)
        with self.lock:
            self.jobs[job.id] = job
        threading.Thread(target=self._run, args=(job,), daemon=True).start()
        return job

    def list(self):
        with self.lock:
            return [j.to_dict() for j in sorted(self.jobs.values(), key=lambda j: j.created, reverse=True)]

    def cancel(self, job_id):
        j = self.jobs.get(job_id)
        if j and j.status in ("queued", "running"):
            j.cancel.set()
            if j.status == "queued":
                j.status, j.stage = "canceled", "Cancelado"
            else:
                j.stage = "Cancelando…"
            return True
        return False

    def remove(self, job_id):
        with self.lock:
            j = self.jobs.get(job_id)
            if j and j.status not in ("queued", "running"):
                del self.jobs[job_id]
        self._save_history()

    def clear_finished(self):
        with self.lock:
            for k in [k for k, j in self.jobs.items() if j.status not in ("queued", "running")]:
                del self.jobs[k]
        self._save_history()

    def active_count(self):
        return sum(1 for j in self.jobs.values() if j.status in ("queued", "running"))

    # ------------------------------------------------------------- execution
    def _run(self, job):
        with self.sem:
            if job.cancel.is_set():
                job.status, job.stage = "canceled", "Cancelado"
                self._finish(job)
                return
            job.status, job.stage, job.progress = "running", "Conectando…", None
            s = self.settings.snapshot()
            try:
                Path(s["out_dir"]).mkdir(parents=True, exist_ok=True)
                if job.mode == "audio" and spotify.is_spotify(job.url):
                    self._run_spotify(job, s)
                elif job.mode in ("video", "audio"):
                    self._run_ytdlp(job, s)
                elif job.opts.get("isrc") == "thumb":
                    self._run_thumb(job, s)
                else:
                    self._run_gallery(job, s)
                if job.cancel.is_set():
                    raise media.Cancelled()
                if not job.files:
                    raise RuntimeError(job.notes[-1] if job.notes else "Nada foi baixado.")
                job.status, job.stage, job.progress = "done", "Concluído", 100.0
                job.speed = job.eta = ""
                total = sum(Path(f).stat().st_size for f in job.files if Path(f).exists())
                job.size = human_bytes(total)
            except Exception as e:  # noqa: BLE001
                if job.cancel.is_set() or isinstance(e, media.Cancelled):
                    job.status, job.stage = "canceled", "Cancelado"
                    self._cleanup_temps(job)
                else:
                    job.status, job.stage = "error", "Erro"
                    job.error = translate(str(e))
                job.speed = job.eta = ""
            finally:
                self._finish(job)

    def _finish(self, job):
        job.finished = time.time()
        self._save_history()

    def _cleanup_temps(self, job):
        for t in list(job._temps):
            for cand in (t, t + ".part", t + ".ytdl"):
                try:
                    p = Path(cand)
                    if p.exists() and p.is_file() and str(p) not in map(str, job.files):
                        p.unlink()
                except OSError:
                    pass

    # ---------------------------------------------------------------- yt-dlp
    def _run_ytdlp(self, job, s):
        o = job.opts
        name = NAME_TEMPLATES.get(s.get("name_template"), NAME_TEMPLATES["title"])
        start = parse_time(o.get("start")) if o.get("trim") else None
        end = parse_time(o.get("end")) if o.get("trim") else None
        if start is not None and end is not None and end <= start:
            raise ValueError("No corte, o fim precisa ser depois do início.")
        if start is not None or end is not None:
            name += f" (corte {_stamp(start or 0)}-{_stamp(end) if end is not None else 'fim'})"
        if o.get("playlist"):
            name = "%(playlist_title,playlist_id|Playlist).60B/%(playlist_index|0)03d - " + name.replace(".170B", ".120B")
        logger = QuietLogger(sink=lambda m: job.notes.append(translate(m)["message"]))

        # cada download trabalha numa pasta própria (mesmo disco do destino) e só no fim
        # move o resultado — assim dois downloads do mesmo vídeo não se atropelam.
        out_dir = Path(s["out_dir"])
        work = out_dir / WORK_DIRNAME / job.id
        work.mkdir(parents=True, exist_ok=True)
        _hide(work.parent)
        job._work = work
        try:
            self._ytdlp_in(job, s, o, name, logger, work, start, end)
            job.files = [str(_move_out(Path(p), work, out_dir)) for p in job.files]
        finally:
            shutil.rmtree(work, ignore_errors=True)
            try:
                work.parent.rmdir()  # só some se estiver vazia
            except OSError:
                pass

    def _ytdlp_in(self, job, s, o, name, logger, work, start, end):
        mode = job.mode
        ydl_opts = common_opts(s)
        ydl_opts.update({
            "outtmpl": {"default": name + ".%(ext)s"},
            "paths": {"home": str(work)},
            "noplaylist": not o.get("playlist"),
            "ignoreerrors": "only_download" if o.get("playlist") else False,
            "logger": logger,
            "progress_hooks": [lambda d: self._hook(job, d)],
            "postprocessor_hooks": [lambda d: self._pphook(job, d)],
            "post_hooks": [lambda p: job._finals.append(p)],
            "concurrent_fragment_downloads": 4,
            "continuedl": True,
        })
        if start is not None or end is not None:
            ydl_opts["download_ranges"] = download_range_func(None, [(start or 0, end if end is not None else math.inf)])
            ydl_opts["force_keyframes_at_cuts"] = True

        if mode == "video":
            vfmt = o.get("vfmt", "mp4")
            q = o.get("quality", "best")
            compat = bool(o.get("compat")) and vfmt != "webm"
            sort = ["res" if q in (None, "", "best") else f"res:{int(q)}", "fps"]
            if vfmt == "webm":
                sort += ["vcodec:vp9", "acodec:opus"]
            elif compat or vfmt == "mov":
                sort += ["hdr:sdr", "vcodec:h264", "acodec:aac"]
            ydl_opts["format"] = "bv*+ba/b"
            ydl_opts["format_sort"] = sort
            ydl_opts["merge_output_format"] = vfmt if vfmt in ("mp4", "mkv") else None
        else:
            afmt = o.get("afmt", "mp3")
            ydl_opts["format"] = "ba/b"
            pps = [{"key": "FFmpegExtractAudio", "preferredcodec": AUDIO_CODEC.get(afmt, "mp3"),
                    "preferredquality": str(o.get("abr") or "320") if afmt in ("mp3", "m4a", "opus", "ogg") else None,
                    "nopostoverwrites": False}]
            if o.get("meta", True):
                pps.append({"key": "FFmpegMetadata", "add_metadata": True, "add_chapters": False})
                if afmt in ("mp3", "m4a", "flac", "opus", "ogg"):
                    ydl_opts["writethumbnail"] = True
                    pps.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})
            ydl_opts["postprocessors"] = pps

        job.stage = "Lendo o link…"
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.add_post_processor(BaixaiCapturePP(job), when="before_dl")
            ydl.download([job.url])

        finals = []
        for p in job._finals:
            if p and Path(p).exists() and p not in finals:
                finals.append(p)
        if mode == "video":
            vfmt = o.get("vfmt", "mp4")
            out = []
            for i, p in enumerate(finals):
                def prog(stage, pct, i=i):
                    if stage:
                        job.stage = stage + (f" · {i + 1}/{len(finals)}" if len(finals) > 1 else "")
                    job.progress = pct
                    job.speed = job.eta = ""
                out.append(media.finalize_video(p, vfmt, bool(o.get("compat")), s.get("use_gpu", True),
                                                on_progress=prog, cancel_event=job.cancel))
            finals = out
        job.files = [str(p) for p in finals]
        if o.get("playlist") and logger.errors:
            job.notes.append(f"{len(logger.errors)} item(ns) falharam na playlist.")

    def _hook(self, job, d):
        if job.cancel.is_set():
            raise media.Cancelled()
        info = d.get("info_dict") or {}
        for key in ("tmpfilename", "filename"):
            if d.get(key):
                job._temps.add(d[key])
        if job.title == job.url and info.get("title") and not job._item:
            job.title = info["title"]

        status = d.get("status")
        # partes (vídeo + áudio separados) e itens de playlist
        req = job._req or []
        part_idx, weights = 0, [1.0]
        if len(req) > 1:
            sizes = [f["size"] for f in req]
            if all(sizes):
                weights = [x / sum(sizes) for x in sizes]
            else:
                weights = [0.85 if f["vcodec"] != "none" else 0.15 for f in req]
                weights = [w / sum(weights) for w in weights]
            fid = info.get("format_id")
            for i, f in enumerate(req):
                if f["id"] == fid:
                    part_idx = i
                    break
        if job._item:  # Spotify: a fila de faixas é controlada por nós
            item, n_items = job._item
            prefix = f"Faixa {item}/{n_items} · " if n_items > 1 else ""
        else:
            n_items = info.get("n_entries") or info.get("playlist_count") or 0
            item = info.get("playlist_autonumber") or info.get("playlist_index") or 0
            prefix = ""
            if n_items and n_items > 1 and item:
                prefix = f"Item {item}/{n_items} · "
                if info.get("title"):
                    job.title = info.get("playlist_title") or job.title

        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            done = d.get("downloaded_bytes") or 0
            frac = None
            if total:
                frac = min(1.0, done / total)
            elif d.get("fragment_count"):
                frac = min(1.0, (d.get("fragment_index") or 0) / d["fragment_count"])
            what = ""
            if len(req) > 1:
                what = " áudio" if req[part_idx]["vcodec"] == "none" else " vídeo"
            job.stage = f"{prefix}Baixando{what}"
            if frac is None:
                job.progress = None
            else:
                part_frac = sum(weights[:part_idx]) + weights[part_idx] * frac if len(req) > 1 else frac
                if n_items and n_items > 1 and item:
                    job.progress = ((item - 1) + part_frac) / n_items * 100
                else:
                    job.progress = part_frac * 100
            sp = d.get("speed")
            job.speed = (human_bytes(sp) + "/s") if sp else ""
            job.eta = human_eta(d.get("eta"))
            if total:
                job.size = human_bytes(total)
        elif status == "finished":
            job.speed = job.eta = ""
            job.stage = f"{prefix}Processando…"

    def _pphook(self, job, d):
        if job.cancel.is_set():
            raise media.Cancelled()
        if d.get("status") == "started":
            name = d.get("postprocessor") or ""
            if name.startswith("Baixai"):
                return
            job.stage = PP_NAMES.get(name, "Processando…")
            job.progress = None
            job.speed = job.eta = ""

    # ---------------------------------------------------------------- spotify
    def _run_spotify(self, job, s):
        o = job.opts
        job.stage = "Lendo o Spotify…"
        data = spotify.fetch(job.url)
        tracks = data["tracks"] if (o.get("playlist") or data["kind"] == "track") else data["tracks"][:1]
        many = len(tracks) > 1
        if not job.opts.get("title"):
            job.title = data["title"]
        out_dir = Path(s["out_dir"])
        dest_dir = out_dir / _safe_name(data["title"], 80) if many else out_dir
        work = out_dir / WORK_DIRNAME / job.id
        work.mkdir(parents=True, exist_ok=True)
        _hide(work.parent)
        afmt = o.get("afmt", "mp3")
        failed, files, covers = [], [], {}
        try:
            for i, t in enumerate(tracks, 1):
                if job.cancel.is_set():
                    raise media.Cancelled()
                job._item = (i, len(tracks))
                pre = f"Faixa {i}/{len(tracks)} · " if many else ""
                job.stage = pre + "Procurando no YouTube Music"
                job.progress = (i - 1) / len(tracks) * 100 if many else None
                job.speed = job.eta = ""
                artist = ", ".join(t["artists"])
                base = f"{artist} - {t['title']}" if artist else t["title"]
                if many:
                    base = f"{i:02d} - {base}"
                path = self._spotify_track(job, s, t, work, _safe_name(base, 150), afmt, o)
                if not path:
                    failed.append(f"{artist} - {t['title']}")
                    continue
                if o.get("meta", True):
                    if not t.get("cover") and t.get("uri"):
                        extra = spotify.track_details(t["uri"])
                        t["cover"] = t.get("cover") or extra.get("cover", "")
                        t["year"] = t.get("year") or extra.get("year", "")
                    cover = b""
                    if t.get("cover"):
                        if t["cover"] not in covers:
                            try:
                                covers[t["cover"]] = media.fetch_bytes(t["cover"])
                            except Exception:
                                covers[t["cover"]] = b""
                        cover = covers[t["cover"]]
                    job.stage = pre + "Gravando capa e tags"
                    spotify.write_tags(path, t, cover)
                files.append(str(_move_out(Path(path), work, dest_dir)))
                job.files = list(files)
        finally:
            job._item = None
            shutil.rmtree(work, ignore_errors=True)
            try:
                work.parent.rmdir()
            except OSError:
                pass
        job.files = files
        if failed:
            job.notes.append(f"{len(failed)} faixa(s) não encontrada(s): " + "; ".join(failed[:3])
                             + ("…" if len(failed) > 3 else ""))
        if not files:
            raise RuntimeError("Não achei essa música no YouTube Music.")

    def _spotify_track(self, job, s, track, work, base, afmt, o):
        """Procura a faixa no YouTube Music e baixa a primeira com duração compatível."""
        def factory(extra):
            opts = common_opts(s)
            opts.update({"skip_download": True, "logger": QuietLogger()})
            opts.update(extra)
            return yt_dlp.YoutubeDL(opts)

        cands = spotify.search_candidates(track, factory)
        if not cands:
            return None
        attempts = [(u, True) for u in cands] + [(cands[0], False)]
        for url, strict in attempts:
            if job.cancel.is_set():
                raise media.Cancelled()
            job._finals = []
            ydl_opts = common_opts(s)
            ydl_opts.update({
                "outtmpl": {"default": base.replace("%", "%%") + ".%(ext)s"},
                "paths": {"home": str(work)},
                "noplaylist": True,
                "overwrites": True,
                "logger": QuietLogger(),
                "progress_hooks": [lambda d: self._hook(job, d)],
                "postprocessor_hooks": [lambda d: self._pphook(job, d)],
                "post_hooks": [lambda p: job._finals.append(p)],
                "format": "ba/b",
                "postprocessors": [{
                    "key": "FFmpegExtractAudio", "preferredcodec": AUDIO_CODEC.get(afmt, "mp3"),
                    "preferredquality": str(o.get("abr") or "320") if afmt in ("mp3", "m4a", "opus", "ogg") else None,
                    "nopostoverwrites": False,
                }],
            })
            if strict:
                ydl_opts["match_filter"] = spotify.duration_filter(track.get("duration") or 0)
            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.add_post_processor(BaixaiCapturePP(job), when="before_dl")
                    ydl.download([url])
            except Exception:  # noqa: BLE001
                if job.cancel.is_set():
                    raise media.Cancelled()
                continue
            finals = [p for p in job._finals if p and Path(p).exists()]
            if finals:
                if not strict:
                    job.notes.append(f"Duração diferente da do Spotify: {track['title']}")
                return finals[-1]
        return None

    # -------------------------------------------------------------- thumbnail
    def _run_thumb(self, job, s):
        url = job.opts.get("thumbnail")
        title = job.opts.get("title") or ""
        if not url:
            job.stage = "Lendo o link…"
            opts = common_opts(s)
            opts.update({"skip_download": True, "noplaylist": True, "logger": QuietLogger()})
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(job.url, download=False)
            url = info.get("thumbnail") or ((info.get("thumbnails") or [{}])[-1].get("url"))
            title = info.get("title") or title
            if not url:
                raise RuntimeError("Esse link não tem capa/miniatura.")
        job.stage, job.progress = "Baixando capa", None
        raw = media.fetch_bytes(url, referer=job.url)
        ext = media.sniff_image_ext(raw)
        safe = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", title).strip()[:150] or "capa"
        out = Path(s["out_dir"]) / f"{safe} (capa).{ext}"
        if out.exists():
            out = media._unique(out)
        out.write_bytes(raw)
        target = job.opts.get("ifmt", "original")
        job.stage = "Convertendo imagem" if target != "original" else job.stage
        job.files = [str(media.convert_image(out, target))]

    # -------------------------------------------------------------- gallery-dl
    def _run_gallery(self, job, s):
        expected = int(job.opts.get("img_count") or 0)
        cmd = [sys.executable, "-m", "gallery_dl", "--no-colors", "-d", s["out_dir"]]
        cmd += gallery_cookie_args(s)
        cmd.append(job.url)
        job.stage, job.progress = "Baixando imagens", (0.0 if expected else None)
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace", creationflags=media.NO_WINDOW)
        errs = []
        t = threading.Thread(target=lambda: errs.extend(proc.stderr.readlines()), daemon=True)
        t.start()
        got = []
        for line in proc.stdout:
            if job.cancel.is_set():
                proc.kill()
                raise media.Cancelled()
            line = line.strip()
            if not line:
                continue
            path = line[2:].strip() if line.startswith("# ") else line
            if os.path.isabs(path) and Path(path).exists():
                got.append(path)
                if expected:
                    job.progress = min(99.0, len(got) / expected * 100)
                job.stage = f"Baixando imagens · {len(got)}" + (f"/{expected}" if expected else "")
        proc.wait()
        t.join(timeout=2)
        if not got:
            msg = errs[-1] if errs else "Nenhuma imagem encontrada."
            raise RuntimeError(msg)
        if job.title == job.url:
            n = len(got)
            job.title = f"{Path(got[0]).parent.name} · {n} {'imagem' if n == 1 else 'imagens'}"
        target = job.opts.get("ifmt", "original")
        out = []
        if target != "original":
            job.stage, job.progress = "Convertendo imagens", None
        for p in got:
            out.append(str(media.convert_image(p, target)))
        job.files = out

    # ----------------------------------------------------------------- history
    def _save_history(self):
        try:
            with self.lock:
                done = [j.to_dict() for j in self.jobs.values() if j.status in ("done", "error")]
            done = sorted(done, key=lambda d: d["created"], reverse=True)[:60]
            APP_DIR.mkdir(parents=True, exist_ok=True)
            tmp = HISTORY_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, HISTORY_FILE)
        except Exception:
            pass

    def _load_history(self):
        try:
            items = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            return
        for d in items:
            j = Job(d.get("url", ""), {"mode": d.get("mode"), "platform": d.get("platform"),
                                       "title": d.get("title"), "label": d.get("label")})
            j.id = d.get("id") or j.id
            j.status = d.get("status", "done")
            j.stage = "Concluído" if j.status == "done" else "Erro"
            j.progress = 100.0 if j.status == "done" else 0
            j.error = d.get("error")
            j.files = d.get("files") or []
            j.size = d.get("size", "")
            j.created = d.get("created") or time.time()
            j.finished = d.get("finished")
            self.jobs[j.id] = j
