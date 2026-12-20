"""Traduz erros do yt-dlp / gallery-dl para mensagens claras em português."""
import re

# (padrão, mensagem, dica) — dica: 'youtube' | 'cookies' | 'image' | 'update' | ''
RULES = [
    (r"confirm you.?re not a bot|Sign in to confirm|cookies are no longer valid",
     "O YouTube pediu login para confirmar que você não é um robô.", "youtube"),
    (r"no video could be found in this tweet|There'?s no video in this post|No video formats found|"
     r"This post does not contain a video|only images|No video could be found",
     "Esse post não tem vídeo — parece ter só imagens. Use a aba Imagem.", "image"),
    (r"login required|rate-?limit reached|requires? (?:a )?log ?in|Requested content is not available|"
     r"login_required|use --cookies|authentication|age.?restricted|confirm your age|inappropriate for some users|"
     r"401 Unauthorized|HTTP Error 401|AuthRequired|AuthorizationError|blocked by network security|"
     r"NSFW tweet|sensitive content",
     "Esse conteúdo exige login (privado, +18 ou bloqueado sem conta).", "cookies"),
    (r"Private video|This video is private|is private",
     "O vídeo é privado.", "cookies"),
    (r"Unsupported URL|is not a valid URL|No suitable extractor",
     "Esse link não é suportado (ou não é um link de vídeo/post).", ""),
    (r"Video unavailable|has been removed|This video is no longer available|404: Not Found|HTTP Error 404|"
     r"does not exist|deleted",
     "O conteúdo não existe mais ou foi removido.", ""),
    (r"not available in your country|geo.?restrict|blocked it in your country",
     "Conteúdo bloqueado na sua região.", ""),
    (r"HTTP Error 403|Forbidden|Unable to extract|Unable to download (?:JSON|webpage)|nsig|signature|"
     r"Failed to parse|KeyError",
     "O site recusou ou mudou algo. Atualize o yt-dlp nas Configurações e tente de novo.", "update"),
    (r"HTTP Error 429|Too Many Requests",
     "Muitas requisições em pouco tempo. Espere alguns minutos (ou use cookies).", "cookies"),
    (r"could not (?:find|copy) .*cookie|Failed to decrypt|cookie database|Permission denied.*Cookies|"
     r"Could not copy Chrome cookie",
     "Não consegui ler os cookies do navegador. Feche o navegador ou use um arquivo cookies.txt.", "cookies"),
    (r"Live event will begin|This live event|Premieres in",
     "A live/estreia ainda não começou.", ""),
    (r"timed out|Connection reset|getaddrinfo failed|Network is unreachable|Temporary failure",
     "Falha de conexão. Verifique a internet e tente de novo.", ""),
    (r"ffmpeg.*not (?:found|installed)",
     "ffmpeg não encontrado no PATH.", ""),
]


def clean(msg: str) -> str:
    msg = re.sub(r"\x1b\[[0-9;]*m", "", str(msg or ""))
    msg = re.sub(r"^(?:ERROR|WARNING):\s*", "", msg.strip())
    msg = re.sub(r"^(?:\[[\w:.-]+\]\s*)+(?:[\w-]+:(?=\s))?\s*", "", msg)
    msg = re.sub(r";?\s*please report this issue.*$", "", msg, flags=re.I | re.S)
    msg = re.sub(r"\s*\(caused by .*$", "", msg, flags=re.S)
    return msg.strip()[:400]


def translate(msg: str) -> dict:
    raw = clean(msg)
    for pat, text, hint in RULES:
        if re.search(pat, str(msg or ""), re.I):
            return {"message": text, "hint": hint, "raw": raw}
    return {"message": raw or "Erro desconhecido.", "hint": "", "raw": raw}
