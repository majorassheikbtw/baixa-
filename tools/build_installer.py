"""Monta o pacote do Baixaí para distribuir: instalador, versão portátil e pacote de atualização.

Uso (na pasta do projeto):
    .venv\\Scripts\\python.exe tools\\build_installer.py

Gera em dist\\:
    Baixai-Setup-X.Y.Z.exe        instalador (não pede administrador; instala em %LOCALAPPDATA%\\Programs\\Baixai)
    Baixai-X.Y.Z-portatil.zip     mesma coisa, só descompactar e abrir o Baixai.exe
    Baixai-X.Y.Z.zip + latest.json  pacote do atualizador interno

O pacote leva junto: Python 3.12 embutido + bibliotecas, ffmpeg/ffprobe (build "shared" do BtbN),
deno (o YouTube exige um runtime JavaScript) e o Baixai.exe (lançador em C#).
"""
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
CACHE = BUILD / "cache"
STAGE = BUILD / "Baixai"
DIST = ROOT / "dist"
MANAGED = ("app.py", "core", "ui", "requirements.txt")

PY_VERSION = "3.12.10"
PY_URL = f"https://www.python.org/ftp/python/{PY_VERSION}/python-{PY_VERSION}-embed-amd64.zip"
FFMPEG_URL = ("https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
              "ffmpeg-n9.1-latest-win64-gpl-shared-9.1.zip")
DENO_URL = "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip"
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
VC_DLLS = ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll")


def log(msg):
    print(f"==> {msg}", flush=True)


def version():
    src = (ROOT / "core" / "version.py").read_text(encoding="utf-8")
    return re.search(r'VERSION\s*=\s*"([^"]+)"', src).group(1)


def download(url, name):
    CACHE.mkdir(parents=True, exist_ok=True)
    dest = CACHE / name
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    log(f"baixando {name}")
    req = urllib.request.Request(url, headers={"User-Agent": "Baixai-build"})
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as out:
        shutil.copyfileobj(r, out, 1 << 20)
    os.replace(tmp, dest)
    return dest


def run(cmd, **kw):
    r = subprocess.run(cmd, **kw)
    if r.returncode != 0:
        sys.exit(f"falhou: {' '.join(map(str, cmd))}")


def clean_stage():
    assert STAGE.parent == BUILD and STAGE.name == "Baixai"
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)


def build_python():
    log("Python embutido")
    pydir = STAGE / "python"
    with zipfile.ZipFile(download(PY_URL, f"python-{PY_VERSION}-embed-amd64.zip")) as z:
        z.extractall(pydir)
    pth = next(pydir.glob("python3*._pth"))
    zipname = next(pydir.glob("python3*.zip")).name
    pth.write_text(f"{zipname}\n.\nLib\\site-packages\nimport site\n", encoding="ascii")
    site = pydir / "Lib" / "site-packages"
    site.mkdir(parents=True)

    log("bibliotecas (pip --target)")
    run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-warn-script-location",
         "--target", str(site), "-r", str(ROOT / "requirements.txt"), "pip"])
    for junk in ("bin", "Scripts"):
        shutil.rmtree(site / junk, ignore_errors=True)  # .exe de console que apontam pro Python do build

    sys32 = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32"
    for dll in VC_DLLS:  # runtime do Visual C++ junto (instalação app-local)
        if not (pydir / dll).exists() and (sys32 / dll).exists():
            shutil.copy2(sys32 / dll, pydir / dll)


def build_bin():
    log("ffmpeg + deno")
    bindir = STAGE / "bin"
    bindir.mkdir()
    lic = STAGE / "licencas"
    lic.mkdir(exist_ok=True)
    with zipfile.ZipFile(download(FFMPEG_URL, "ffmpeg-gpl-shared.zip")) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            base = name.rsplit("/", 1)[-1]
            if "/bin/" in name and (base.endswith(".dll") or base in ("ffmpeg.exe", "ffprobe.exe")):
                with z.open(info) as src, open(bindir / base, "wb") as out:
                    shutil.copyfileobj(src, out)
            elif base == "LICENSE.txt":
                with z.open(info) as src, open(lic / "ffmpeg-LICENSE.txt", "wb") as out:
                    shutil.copyfileobj(src, out)
    with zipfile.ZipFile(download(DENO_URL, "deno-x86_64-pc-windows-msvc.zip")) as z:
        with z.open("deno.exe") as src, open(bindir / "deno.exe", "wb") as out:
            shutil.copyfileobj(src, out)
    (lic / "LEIA-ME.txt").write_text(
        "Componentes incluídos no Baixaí:\n"
        "- Python (PSF License): python\\LICENSE.txt\n"
        "- FFmpeg (GPL v3, build BtbN): https://github.com/BtbN/FFmpeg-Builds - código-fonte em https://ffmpeg.org\n"
        "- Deno (MIT): https://github.com/denoland/deno\n"
        "- yt-dlp (Unlicense), gallery-dl (GPL v2), pywebview (BSD), Pillow (MIT-CMU), mutagen (GPL v2)\n",
        encoding="utf-8")


def build_app():
    log("arquivos do app")
    appdir = STAGE / "app"
    appdir.mkdir()
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for name in MANAGED:
        src = ROOT / name
        if src.is_dir():
            shutil.copytree(src, appdir / name, ignore=ignore)
        else:
            shutil.copy2(src, appdir / name)


def build_launcher():
    log("Baixai.exe")
    run([str(CSC), "/nologo", "/target:winexe", "/optimize+", "/codepage:65001",
         f"/win32icon:{ROOT / 'ui' / 'icon.ico'}", "/r:System.Windows.Forms.dll",
         f"/out:{STAGE / 'Baixai.exe'}", str(ROOT / "tools" / "launcher" / "Launcher.cs")])


def smoke_test():
    log("teste rápido do Python embutido")
    code = ("import webview, clr, yt_dlp, yt_dlp_ejs, gallery_dl, PIL, mutagen, curl_cffi, pip; "
            "import shutil; print('ok', yt_dlp.version.__version__)")
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONPATH", "PYTHONHOME")}
    run([str(STAGE / "python" / "python.exe"), "-c", code], env=env)


def iscc_path():
    for p in (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
              Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
              Path(r"C:\Program Files\Inno Setup 6\ISCC.exe")):
        if p.exists():
            return p
    found = shutil.which("ISCC")
    if found:
        return Path(found)
    sys.exit("Inno Setup não encontrado (winget install JRSoftware.InnoSetup).")


def build_installer(ver):
    log("instalador (Inno Setup)")
    wv2 = download(WEBVIEW2_URL, "MicrosoftEdgeWebview2Setup.exe")
    iss = BUILD / "installer.iss"
    # Inno lê UTF-8 com BOM; o .iss do repositório fica sem BOM
    iss.write_text((ROOT / "tools" / "installer.iss").read_text(encoding="utf-8"), encoding="utf-8-sig")
    DIST.mkdir(exist_ok=True)
    run([str(iscc_path()), "/Q", f"/DAppVersion={ver}", f"/DSourceDir={STAGE}", f"/DOutputDir={DIST}",
         f"/DIconFile={ROOT / 'ui' / 'icon.ico'}", f"/DWebView2Setup={wv2}", str(iss)])


def build_portable(ver):
    log("versão portátil (.zip)")
    out = DIST / f"Baixai-{ver}-portatil.zip"
    if out.exists():
        out.unlink()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(STAGE.rglob("*")):
            if f.is_file():
                z.write(f, "Baixai/" + f.relative_to(STAGE).as_posix())


def build_update_package(ver):
    log("pacote do atualizador")
    run([sys.executable, str(ROOT / "tools" / "make_release.py"), ver, "--no-bump", "--out", str(DIST),
         "--notes", os.environ.get("BAIXAI_NOTES", "")])


def main():
    ver = version()
    log(f"Baixaí {ver}")
    clean_stage()
    build_python()
    build_bin()
    build_app()
    build_launcher()
    smoke_test()
    build_installer(ver)
    build_portable(ver)
    build_update_package(ver)
    for f in sorted(DIST.glob(f"*{ver}*")) + [DIST / "latest.json"]:
        print(f"   {f.name:40s} {f.stat().st_size / 1048576:8.1f} MB")


if __name__ == "__main__":
    main()
