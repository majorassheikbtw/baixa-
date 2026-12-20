"""Conta do YouTube dentro do Baixaí.

Quando um IP baixa muito, o YouTube passa a responder "Sign in to confirm you're not a bot" e só
libera o vídeo para uma conta logada. Ler os cookies do Chrome/Edge não resolve no Windows (o
navegador criptografa e bloqueia o arquivo), e exportar um cookies.txt é complicado para quem
recebeu o programa de um amigo. Então o Baixaí abre uma janela própria de login do Google
(WebView2), espera a pessoa entrar e guarda só os cookies do YouTube em
%APPDATA%\\Baixai\\youtube-cookies.txt, que ficam só neste PC.

Detalhes que seguem a receita do yt-dlp para cookies do YouTube:
- depois do login a janela vai para youtube.com/robots.txt e só então os cookies são copiados e a
  janela fechada. Nenhuma aba do YouTube fica aberta "girando" os cookies e invalidando a cópia.
- cada execução do yt-dlp recebe uma cópia temporária: o yt-dlp regrava o cookiefile ao terminar,
  e downloads em paralelo escrevendo no mesmo arquivo podiam corrompê-lo.
"""
import email.utils
import json
import os
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote, urlparse

from .settings import APP_DIR

COOKIE_FILE = APP_DIR / "youtube-cookies.txt"
META_FILE = APP_DIR / "youtube-login.json"
TEMP_DIR = APP_DIR / "cookies-tmp"
HEADER = "# Netscape HTTP Cookie File\n# Gerado pelo Baixaí (login do YouTube). Não compartilhe este arquivo.\n"

# cookies que só existem com uma conta logada
AUTH_COOKIES = ("SAPISID", "__Secure-3PAPISID", "__Secure-1PAPISID", "LOGIN_INFO")

_next = "https://www.youtube.com/"
LOGIN_URL = (
    "https://accounts.google.com/ServiceLogin?service=youtube&uilel=3&passive=true&hl=pt-BR&continue="
    + quote("https://www.youtube.com/signin?action_handle_signin=true&app=desktop&hl=pt-BR&next=" + quote(_next, safe=""),
            safe="")
)
PARK_URL = "https://www.youtube.com/robots.txt"

# JS rodado na página do YouTube logo após o login: nome da conta (só para mostrar "Conectado como …")
ACCOUNT_JS = r"""
(async () => {
  try {
    const r = await fetch('/getAccountSwitcherEndpoint', {credentials: 'include'});
    const j = JSON.parse((await r.text()).replace(/^\)\]\}'\s*/, ''));
    let found = '';
    const walk = (o) => {
      if (found || !o || typeof o !== 'object') return;
      if (o.accountName && o.isSelected) {
        const n = o.accountName.simpleText || (o.accountName.runs || []).map((x) => x.text).join('');
        const h = o.channelHandle ? (o.channelHandle.simpleText || '') : '';
        found = [n, h].filter(Boolean).join(' · ');
        return;
      }
      for (const k in o) walk(o[k]);
    };
    walk(j);
    return found;
  } catch (e) { return ''; }
})()
"""

_lock = threading.Lock()


# ------------------------------------------------------------------ cookies
def is_youtube_domain(domain: str) -> bool:
    d = (domain or "").lstrip(".").lower()
    return d == "youtube.com" or d.endswith(".youtube.com")


def _expires_ts(raw) -> int:
    """'Sat, 19 Dec 2027 15:00:00 GMT' -> epoch. Cookies de sessão (sem data ou data no passado) -> 0."""
    if raw in (None, "", 0):
        return 0
    if isinstance(raw, (int, float)):
        return max(0, int(raw))
    try:
        ts = int(email.utils.parsedate_to_datetime(str(raw)).timestamp())
    except Exception:
        return 0
    return ts if ts > 86400 * 365 else 0


def from_simple_cookies(items) -> list:
    """Converte o que o pywebview devolve (lista de http.cookies.SimpleCookie) em dicts simples."""
    out = []
    for sc in items or []:
        morsels = sc.values() if hasattr(sc, "values") else []
        for m in morsels:
            out.append({
                "name": m.key, "value": m.value,
                "domain": m["domain"] or "", "path": m["path"] or "/",
                "secure": bool(m["secure"]), "httponly": bool(m["httponly"]),
                "expires": _expires_ts(m["expires"]),
            })
    return out


def has_auth(cookies) -> bool:
    names = {c["name"] for c in cookies if is_youtube_domain(c.get("domain"))}
    return any(n in names for n in AUTH_COOKIES)


def to_netscape(cookies) -> str:
    lines = []
    for c in cookies:
        name, value = str(c["name"]), str(c.get("value") or "")
        if not name or any(ch in name + value for ch in "\t\r\n"):
            continue
        domain = c["domain"]
        sub = "TRUE" if domain.startswith(".") else "FALSE"
        prefix = "#HttpOnly_" if c.get("httponly") else ""
        lines.append("\t".join([prefix + domain, sub, c.get("path") or "/", "TRUE" if c.get("secure") else "FALSE",
                                str(int(c.get("expires") or 0)), name, value]))
    return "\n".join(lines) + "\n"


def save(cookies, account: str = "") -> int:
    """Grava só os cookies do YouTube. Devolve quantos foram salvos."""
    yt = [c for c in cookies if is_youtube_domain(c.get("domain"))]
    if not has_auth(yt):
        raise ValueError("A conta ainda não está logada no YouTube.")
    APP_DIR.mkdir(parents=True, exist_ok=True)
    with _lock:
        tmp = COOKIE_FILE.with_suffix(".tmp")
        tmp.write_text(HEADER + to_netscape(yt), encoding="utf-8")
        os.replace(tmp, COOKIE_FILE)
        META_FILE.write_text(json.dumps({"since": time.time(), "account": account or "", "count": len(yt)},
                                        ensure_ascii=False), encoding="utf-8")
    return len(yt)


def status() -> dict:
    if not COOKIE_FILE.exists():
        return {"logged": False}
    meta = {}
    try:
        meta = json.loads(META_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {"logged": True, "since": meta.get("since") or COOKIE_FILE.stat().st_mtime,
            "account": meta.get("account") or ""}


def logout():
    with _lock:
        for p in (COOKIE_FILE, META_FILE):
            try:
                p.unlink()
            except FileNotFoundError:
                pass
    cleanup_temp(0)


# --------------------------------------------------- cópia para cada execução
def cleanup_temp(max_age=6 * 3600):
    if not TEMP_DIR.exists():
        return
    now = time.time()
    for p in TEMP_DIR.glob("ck-*.txt"):
        try:
            if now - p.stat().st_mtime >= max_age:
                p.unlink()
        except OSError:
            pass


def run_cookiefile(user_file: str = ""):
    """Caminho de um cookiefile temporário com o login do YouTube (e o cookies.txt do usuário, se houver).

    Sem login salvo devolve None, e quem chama usa o cookies.txt do usuário como antes."""
    if not COOKIE_FILE.exists():
        return None
    try:
        with _lock:
            ours = COOKIE_FILE.read_text(encoding="utf-8")
    except OSError:
        return None
    theirs = ""
    if user_file:
        try:
            theirs = Path(user_file).read_text(encoding="utf-8", errors="replace")
        except OSError:
            theirs = ""
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    cleanup_temp()
    body = ours[len(HEADER):] if ours.startswith(HEADER) else ours
    # o cabeçalho Netscape precisa ser a 1ª linha; o login do YouTube vem por último e vale sobre o resto
    text = HEADER + (theirs.rstrip("\n") + "\n" if theirs.strip() else "") + body
    path = TEMP_DIR / f"ck-{uuid.uuid4().hex}.txt"
    path.write_text(text, encoding="utf-8")
    return str(path)


def release(path):
    """Apaga a cópia temporária criada por run_cookiefile (o login salvo não muda)."""
    if not path:
        return
    try:
        p = Path(path)
        if p.parent.resolve() == TEMP_DIR.resolve() and p.name.startswith("ck-"):
            p.unlink(missing_ok=True)
    except OSError:
        pass


# ------------------------------------------------------------- janela de login
class LoginFlow:
    """Abre a janela de login e acompanha até a conta aparecer logada no YouTube."""

    def __init__(self):
        self.state = "idle"      # idle | waiting | done | error | canceled
        self.message = ""
        self.window = None
        self._lock = threading.Lock()

    def snapshot(self):
        return {"login": self.state, "message": self.message, **status()}

    def start(self, create_window, style_window=None):
        with self._lock:
            if self.state == "waiting" and self.window is not None:
                win = self.window
                threading.Thread(target=lambda: (win.restore(), win.show()), daemon=True).start()
                return True
            self.state, self.message = "waiting", "Faça login na janela que abriu."
        try:
            win = create_window(LOGIN_URL)
        except Exception as e:  # noqa: BLE001
            self.state, self.message = "error", f"Não consegui abrir a janela de login: {e}"
            return False
        self.window = win
        closed = threading.Event()

        def on_closed():
            closed.set()
            # quem fecha a janela no X cancela na hora (o vigia pode estar preso numa chamada à janela)
            with self._lock:
                if self.window is win:
                    self.window = None
                    if self.state == "waiting":
                        self.state, self.message = "canceled", "Login cancelado."

        win.events.closed += on_closed
        if style_window:
            win.events.shown += lambda: threading.Timer(0.05, style_window, args=(win,)).start()
        threading.Thread(target=self._watch, args=(win, closed), daemon=True).start()
        return True

    def _finish(self, win, state, message):
        with self._lock:
            if self.window is win and self.state == "waiting":
                self.state, self.message = state, message
            if self.window is win:
                self.window = None

    def _watch(self, win, closed):
        deadline = time.time() + 20 * 60
        try:
            while not closed.is_set():
                if time.time() > deadline:
                    self._finish(win, "error", "O login demorou demais. Tente de novo.")
                    self._close(win, closed)
                    return
                time.sleep(1.0)
                if closed.is_set():
                    return
                try:
                    url = win.get_current_url() or ""
                except Exception:
                    continue
                u = urlparse(url)
                if not is_youtube_domain(u.hostname or "") or u.path.startswith("/signin"):
                    continue
                cookies = from_simple_cookies(win.get_cookies())
                if not has_auth(cookies):
                    continue
                time.sleep(1.5)  # deixa a página terminar de gravar os cookies da sessão
                account = self._account_name(win)
                # sai da página do YouTube antes de copiar (ver docstring do módulo)
                try:
                    if not url.startswith(PARK_URL):
                        win.load_url(PARK_URL)
                        for _ in range(40):
                            time.sleep(0.5)
                            if win.events.loaded.is_set() and (win.get_current_url() or "").startswith(PARK_URL):
                                break
                        time.sleep(0.5)
                    final = from_simple_cookies(win.get_cookies())
                    if has_auth(final):
                        cookies = final
                except Exception:
                    pass
                save(cookies, account)
                self._finish(win, "done", f"YouTube conectado{(' como ' + account) if account else ''}.")
                self._close(win, closed)
                return
        except Exception as e:  # noqa: BLE001
            if not closed.is_set():
                self._finish(win, "error", f"Não consegui salvar o login: {e}")
                self._close(win, closed)

    @staticmethod
    def _account_name(win) -> str:
        """Nome da conta logada (só para mostrar). Falhar aqui não atrapalha o login."""
        got, ev = {}, threading.Event()

        def cb(res):
            got["v"] = res
            ev.set()
        try:
            win.evaluate_js(ACCOUNT_JS, cb)  # com callback o pywebview espera a Promise
            ev.wait(8)
        except Exception:
            return ""
        v = got.get("v")
        return v.strip()[:120] if isinstance(v, str) else ""

    @staticmethod
    def _close(win, closed):
        if closed.is_set():
            return
        try:
            win.destroy()
        except Exception:
            pass
