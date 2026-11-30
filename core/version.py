"""Versão do Baixaí e de onde ele procura atualizações.

Para publicar uma versão nova, use:  python tools/make_release.py 1.1.0 --notes "o que mudou"
(o script atualiza o VERSION abaixo sozinho).
"""

VERSION = "1.0.0"

# Endereço do manifesto latest.json, publicado em cada release do GitHub.
# Vazio = o app não procura atualizações.
UPDATE_MANIFEST = "https://github.com/majorassheikbtw/baixa-/releases/latest/download/latest.json"
