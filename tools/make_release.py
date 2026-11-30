"""Gera uma versão nova do Baixaí para publicar.

Uso (na pasta do projeto):
    .venv\\Scripts\\python.exe tools\\make_release.py 1.1.0 --notes "Spotify mais rápido; correções"

O que faz:
  1. grava a versão em core/version.py
  2. cria dist/Baixai-1.1.0.zip com app.py, core/, ui/ e requirements.txt
  3. cria dist/latest.json (versão, notas, data, nome do zip, SHA-256 e tamanho)

Depois é só criar uma release no GitHub com a tag v1.1.0 e anexar OS DOIS arquivos de dist/.
Quem tem o Baixaí aberto vê o aviso de atualização na próxima vez que abrir.
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANAGED = ("app.py", "core", "ui", "requirements.txt")
VERSION_FILE = ROOT / "core" / "version.py"


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4])


def main():
    ap = argparse.ArgumentParser(description="Empacota uma versão nova do Baixaí")
    ap.add_argument("version", help="ex.: 1.1.0")
    ap.add_argument("--notes", default="", help="o que mudou (aparece no aviso de atualização)")
    ap.add_argument("--out", default=str(ROOT / "dist"), help="pasta de saída (padrão: dist)")
    ap.add_argument("--url", default="", help="URL absoluta do zip (padrão: relativa ao latest.json)")
    ap.add_argument("--no-bump", action="store_true",
                    help="empacota a versão que já está em core/version.py (usado pelo build do instalador)")
    a = ap.parse_args()

    if not re.fullmatch(r"\d+(\.\d+){1,3}", a.version):
        sys.exit("Versão inválida. Use algo como 1.1.0")
    src = VERSION_FILE.read_text(encoding="utf-8")
    cur = re.search(r'VERSION\s*=\s*"([^"]+)"', src).group(1)
    if a.no_bump:
        if vtuple(a.version) != vtuple(cur):
            sys.exit(f"--no-bump: a versão pedida ({a.version}) é diferente da atual ({cur}).")
    elif vtuple(a.version) <= vtuple(cur):
        sys.exit(f"A versão nova ({a.version}) precisa ser maior que a atual ({cur}).")
    else:
        VERSION_FILE.write_text(re.sub(r'VERSION\s*=\s*"[^"]+"', f'VERSION = "{a.version}"', src, count=1),
                                encoding="utf-8")

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    zname = f"Baixai-{a.version}.zip"
    zpath = out / zname
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for name in MANAGED:
            p = ROOT / name
            if p.is_file():
                z.write(p, name)
            elif p.is_dir():
                for f in sorted(p.rglob("*")):
                    if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                        z.write(f, f.relative_to(ROOT).as_posix())
    data = zpath.read_bytes()
    manifest = {
        "version": a.version,
        "date": dt.date.today().isoformat(),
        "notes": a.notes,
        "url": a.url or zname,
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
    }
    (out / "latest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK: {zpath} ({len(data) / 1024:.0f} KB)")
    print(f"OK: {out / 'latest.json'}")
    print(f"\nAgora publique uma release com a tag v{a.version} e anexe os dois arquivos acima.")


if __name__ == "__main__":
    main()
