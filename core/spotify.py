"""Spotify: lê os metadados (sem login, pelo player embutido) e acha a faixa no YouTube Music.

O áudio do Spotify é protegido (DRM), então o arquivo vem do YouTube Music; título, artista,
álbum, número da faixa e capa vêm do Spotify.
"""
import json
import re
import urllib.parse
import urllib.request

from . import media

SP_RE = re.compile(
    r"(?:open\.spotify\.com/(?:intl-[\w-]+/)?(?:embed/)?|spotify:)(track|album|playlist|artist)[/:]([A-Za-z0-9]{22})")
EMBED = "https://open.spotify.com/embed/{kind}/{id}"


def is_spotify(url: str) -> bool:
    return bool(re.search(r"(^spotify:|//([\w-]+\.)?spotify\.(com|link)/|spotify\.app\.link)", url or "", re.I))


def _parse(url):
    m = SP_RE.search(url or "")
    return (m.group(1), m.group(2)) if m else None


def _resolve_short(url):
    req = urllib.request.Request(url, headers={"User-Agent": media.UA})
    with urllib.request.urlopen(req, timeout=15) as r:
        final = r.geturl()
        if _parse(final):
            return final
        body = r.read(200000).decode("utf-8", "replace")
    m = re.search(r"https://open\.spotify\.com/[^\"'<>\s]+", body)
    return m.group(0) if m else final


def _embed_entity(kind, sid):
    raw = media.fetch_bytes(EMBED.format(kind=kind, id=sid), timeout=20).decode("utf-8", "replace")
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.+?)</script>', raw, re.S)
    if not m:
        raise RuntimeError("Não consegui ler esse link do Spotify (a página mudou ou o item é privado).")
    data = json.loads(m.group(1))
    try:
        return data["props"]["pageProps"]["state"]["data"]["entity"]
    except (KeyError, TypeError):
        raise RuntimeError("Esse item do Spotify não está disponível (privado ou removido).")


def _best_image(ent):
    imgs = []
    vi = ent.get("visualIdentity") or {}
    for im in vi.get("image") or []:
        imgs.append((im.get("maxWidth") or 0, im.get("url")))
    for im in (ent.get("coverArt") or {}).get("sources") or []:
        imgs.append((im.get("width") or 640, im.get("url")))
    imgs = [i for i in imgs if i[1]]
    return max(imgs)[1] if imgs else ""


def _year(ent):
    iso = ((ent.get("releaseDate") or {}).get("isoString") or "")[:4]
    return iso if iso.isdigit() else ""


def track_details(uri_or_id):
    """Capa e ano de uma faixa (o trackList de playlists não traz isso)."""
    sid = (uri_or_id or "").split(":")[-1]
    if not re.fullmatch(r"[A-Za-z0-9]{22}", sid):
        return {}
    try:
        ent = _embed_entity("track", sid)
    except Exception:
        return {}
    return {"cover": _best_image(ent), "year": _year(ent),
            "artists": [a.get("name") for a in ent.get("artists") or [] if a.get("name")]}


def fetch(url: str) -> dict:
    p = _parse(url)
    if not p and re.search(r"spotify\.(link|app\.link)", url):
        p = _parse(_resolve_short(url))
    if not p:
        raise ValueError("Link do Spotify não reconhecido. Use o link de uma música, álbum, playlist ou artista.")
    kind, sid = p
    ent = _embed_entity(kind, sid)
    cover = _best_image(ent)
    name = ent.get("name") or ent.get("title") or ""
    if kind == "track":
        artists = [a.get("name") for a in ent.get("artists") or [] if a.get("name")]
        tracks = [{
            "title": name, "artists": artists, "duration": (ent.get("duration") or 0) / 1000,
            "cover": cover, "year": _year(ent), "album": "", "number": 0, "uri": ent.get("uri", ""),
        }]
        owner = ", ".join(artists)
    else:
        tracks = []
        for t in ent.get("trackList") or []:
            if t.get("entityType", "track") != "track":
                continue
            tracks.append({
                "title": t.get("title") or "",
                "artists": [a.strip() for a in (t.get("subtitle") or "").split(",") if a.strip()],
                "duration": (t.get("duration") or 0) / 1000,
                "cover": cover if kind == "album" else "",
                "year": _year(ent) if kind == "album" else "",
                "album": name if kind == "album" else "",
                "number": len(tracks) + 1 if kind == "album" else 0,
                "uri": t.get("uri", ""),
            })
        owner = ent.get("subtitle") or ""
        if not tracks:
            raise RuntimeError("Não encontrei faixas nesse link do Spotify.")
    return {
        "kind": kind, "id": sid, "title": name, "owner": owner, "cover": cover, "tracks": tracks,
        "duration": sum(t["duration"] for t in tracks),
    }


# --------------------------------------------------------------- busca no YT
def search_candidates(track, ydl_factory, limit=5):
    """Links candidatos no YouTube Music/YouTube, do mais provável pro menos."""
    artist = track["artists"][0] if track["artists"] else ""
    q = f"{artist} {track['title']}".strip()
    dur = track.get("duration") or 0
    out = []
    try:
        with ydl_factory({"extract_flat": True, "playlistend": 3}) as ydl:
            info = ydl.extract_info("https://music.youtube.com/search?q=" + urllib.parse.quote(q) + "#songs",
                                    download=False)
        out += [e.get("url") for e in (info.get("entries") or [])[:2] if e and e.get("url")]
    except Exception:
        pass
    try:
        with ydl_factory({"extract_flat": True, "playlistend": 6}) as ydl:
            info = ydl.extract_info(f"ytsearch6:{artist} - {track['title']}", download=False)
        ents = [e for e in (info.get("entries") or []) if e and e.get("url")]
        if dur:
            ents = sorted(ents, key=lambda e: abs((e.get("duration") or 1e9) - dur))
            ents = [e for e in ents if abs((e.get("duration") or 1e9) - dur) <= max(15, dur * 0.08)] or ents[:1]
        out += [e["url"] for e in ents[:3]]
    except Exception:
        pass
    seen, uniq = set(), []
    for u in out:
        vid = re.search(r"v=([\w-]{11})", u)
        key = vid.group(1) if vid else u
        if key not in seen:
            seen.add(key)
            uniq.append(u)
    return uniq[:limit]


def duration_filter(target):
    tol = max(12, target * 0.07)

    def _f(info, *, incomplete=False):
        d = info.get("duration")
        if not target or d is None or abs(d - target) <= tol:
            return None
        return "duração diferente"
    return _f


# --------------------------------------------------------------------- tags
def write_tags(path, track, cover_bytes=b""):
    """Grava título/artista/álbum/faixa/ano/capa no arquivo de áudio (mutagen)."""
    from pathlib import Path
    path = Path(path)
    ext = path.suffix.lower()
    title, artist = track.get("title", ""), ", ".join(track.get("artists") or [])
    album, year, num = track.get("album", ""), track.get("year", ""), track.get("number") or 0
    mime = "image/png" if cover_bytes[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
    try:
        if ext in (".mp3", ".wav"):
            from mutagen.id3 import APIC, ID3, TALB, TDRC, TIT2, TPE1, TRCK
            if ext == ".wav":
                from mutagen.wave import WAVE
                audio = WAVE(path)
                if audio.tags is None:
                    audio.add_tags()
                tags = audio.tags
            else:
                try:
                    tags = ID3(path)
                except Exception:
                    tags = ID3()
            tags.delall("APIC")
            tags.add(TIT2(encoding=3, text=title))
            tags.add(TPE1(encoding=3, text=artist))
            if album:
                tags.add(TALB(encoding=3, text=album))
            if year:
                tags.add(TDRC(encoding=3, text=year))
            if num:
                tags.add(TRCK(encoding=3, text=str(num)))
            if cover_bytes:
                tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=cover_bytes))
            if ext == ".wav":
                audio.save()
            else:
                tags.save(path, v2_version=3)
        elif ext == ".m4a":
            from mutagen.mp4 import MP4, MP4Cover
            a = MP4(path)
            a["\xa9nam"], a["\xa9ART"] = [title], [artist]
            if album:
                a["\xa9alb"] = [album]
            if year:
                a["\xa9day"] = [year]
            if num:
                a["trkn"] = [(num, 0)]
            if cover_bytes:
                a["covr"] = [MP4Cover(cover_bytes, MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG)]
            a.save()
        elif ext in (".flac", ".opus", ".ogg"):
            import base64
            from mutagen import File
            from mutagen.flac import Picture
            a = File(path)
            if a is None:
                return
            if a.tags is None:
                a.add_tags()
            a["title"], a["artist"] = [title], [artist]
            if album:
                a["album"] = [album]
            if year:
                a["date"] = [year]
            if num:
                a["tracknumber"] = [str(num)]
            if cover_bytes:
                pic = Picture()
                pic.type, pic.mime, pic.data = 3, mime, cover_bytes
                if ext == ".flac":
                    a.clear_pictures()
                    a.add_picture(pic)
                else:
                    a["metadata_block_picture"] = [base64.b64encode(pic.write()).decode()]
            a.save()
    except Exception:
        pass  # tag é bônus: o áudio já está salvo
