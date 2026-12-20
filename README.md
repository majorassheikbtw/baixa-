# Baixaí

Baixador de vídeo, áudio e imagem: YouTube, TikTok, X/Twitter, Instagram, Spotify, Facebook,
Reddit, Twitch, Kick, SoundCloud, Vimeo, Pinterest, Bluesky e mais de mil outros sites
(o motor é o yt-dlp; as fotos de posts saem pelo gallery-dl).

## Abrir
- Atalho **Baixaí** na área de trabalho.
- `Baixai-debug.bat` abre com console + DevTools, para ver erros.
- Código: https://github.com/majorassheikbtw/baixa-

## O que dá pra fazer
- **Vídeo**: MP4, MKV, WEBM, MOV · qualidade até 8K/60fps · modo "Compatível com tudo"
  (H.264 + AAC, convertido na GPU via NVENC quando precisa).
- **Áudio**: MP3, WAV, FLAC, M4A, OPUS, OGG · 128–320 kbps · capa e metadados.
- **Imagem**: fotos do post (X, Instagram, TikTok, Reddit, Pinterest, Bluesky) ou a capa/miniatura,
  em formato original, JPG, PNG ou WEBP.
- Cortar trecho, baixar playlist inteira, vários links de uma vez, fila com 3 downloads simultâneos.

### Spotify
O Spotify não libera o áudio (DRM). O Baixaí lê título, artista, álbum e capa do Spotify (sem
login), procura a mesma faixa no YouTube Music conferindo a duração e salva o arquivo com as tags
e a capa do Spotify. Funciona com música, álbum, playlist e "mais tocadas" do artista.

### YouTube pedindo login ("confirme que você não é um robô")
Quando a mesma conexão baixa muitos vídeos, o YouTube passa a exigir uma conta logada. Em
Configurações → Conta do YouTube (ou no botão **Entrar no YouTube** que aparece junto do erro), o
Baixaí abre uma janela de login do Google. Depois que você entra, ele guarda só os cookies do
YouTube em `%APPDATA%\Baixai\youtube-cookies.txt`, fecha a janela e tenta de novo os downloads que
tinham falhado. O acesso fica só neste PC; "Sair" apaga tudo. Dá pra usar uma conta secundária.
Basta entrar uma vez: os próximos downloads usam esse login sozinhos.

O bloqueio é por conexão, não pelo programa. Operadoras que dividem o mesmo IP entre muitos
clientes (CGNAT, comum em internet móvel e fibra no Brasil) caem nele com mais frequência. Sem
login, só outra conexão resolve.

### Outros sites (cookies)
Instagram e conteúdo privado/+18 pedem login. Em Configurações → Outros sites, escolha o navegador
onde você está logado (o Firefox é o mais confiável; no Windows, Chrome, Edge e Brave costumam
bloquear a leitura) ou um arquivo `cookies.txt`.

## Publicar atualizações
O app procura versões novas em
`https://github.com/majorassheikbtw/baixa-/releases/latest/download/latest.json`
(configurado em `core/version.py`). Para lançar uma versão:

1. Na pasta do projeto, rode:
   ```
   .venv\Scripts\python.exe tools\make_release.py 1.1.0 --notes "o que mudou"
   ```
   Isso grava a versão e cria `dist\Baixai-1.1.0.zip` + `dist\latest.json`.
2. Faça o commit e o push, e publique a release com os **dois** arquivos de `dist\`:
   ```
   gh release create v1.1.0 dist\Baixai-1.1.0.zip dist\latest.json --title "Baixaí 1.1.0" --notes "o que mudou"
   ```

Quem abrir o Baixaí vê "Baixaí 1.1.0 disponível → Atualizar agora". O app baixa o pacote, confere
o SHA-256, troca os arquivos (guardando backup da versão anterior em `.update\backup-*`), instala
dependências novas se o `requirements.txt` mudou e pede para reiniciar. Se algo falhar, volta tudo
como estava.

Os motores (yt-dlp e gallery-dl) se atualizam à parte, em Configurações → Motores de download.

## Estrutura
- `app.py` — janela (pywebview) e a ponte com a interface
- `core/` — análise de links, fila de downloads, Spotify, conversão (ffmpeg), login do YouTube, atualizador
- `ui/` — interface (HTML/CSS/JS)
- `tools/make_release.py` — empacota uma versão nova
- Configurações e histórico ficam em `%APPDATA%\Baixai`
