"""Gera vídeos verticais (1080x1920, H.264 + AAC silencioso) a partir dos textos do pins.json.

Uso: python pinterest/videos.py previa   (grava em _previa/video/)
     python pinterest/videos.py valer    (grava em video/; exige o guia no site)
Precisa de Pillow e ffmpeg. Fica na mesma pasta do publicar.py.
"""
import json
import subprocess
import sys

from PIL import Image, ImageColor, ImageDraw, ImageFont

from publicar import (AMARELO, BRANCO, ESCURO, FONTE, FORTE, PESADA, RAIZ, VERMELHO,
                      ajustar, conferir_guia)

SLUGS = [
    "gelo-para-festa",
    "trocar-presente-de-natal",
    "taxa-para-liberar-encomenda",
    "lista-de-material-escolar",
    "guardar-enfeites-de-natal",
    "datas-de-promocao-2027",
]

L, A, FPS = 1080, 1920, 30
DURACAO = 19.0
PONTOS_EM = (4.0, 7.5, 11.0)  # segundo em que cada ponto entra
FINAL_EM = 15.0
X, LARGURA_UTIL = 100, 880
# Área segura: nada importante acima de y=288 (15%) nem abaixo de y=1536 (20%).
LIMITE_MB = 3.0
# No vídeo, o aviso abre a descrição e o fecho aponta para o perfil (compliance, 24/12).
AVISO_PIN = "Publicidade: a página convida para um canal com links de afiliado."
FECHO_VIDEO = ("Guia grátis pelo link no perfil do canal. "
               "A página do guia convida para um canal com links de afiliado.")


def bloco(texto, arquivo, altura, maior, menor, cor, fundo=None):
    """Camada transparente com o texto centralizado, opcionalmente sobre uma caixa."""
    # o fundo transparente já tem a cor do texto, para a borda das letras não escurecer
    camada = Image.new("RGBA", (LARGURA_UTIL, altura), ImageColor.getrgb(cor) + (0,))
    d = ImageDraw.Draw(camada)
    margem_x, margem_y = (40, 16) if fundo else (0, 0)
    if fundo:
        d.rounded_rectangle((0, 0, LARGURA_UTIL - 1, altura - 1), radius=40, fill=fundo)
    fonte, linhas, passo = ajustar(d, texto, arquivo, LARGURA_UTIL - 2 * margem_x,
                                   altura - 2 * margem_y, maior, menor)
    y = (altura - len(linhas) * passo) // 2
    for linha in linhas:
        d.text((LARGURA_UTIL / 2, y), linha, font=fonte, fill=cor, anchor="ma")
        y += passo
    return camada


def colar(quadro, camada, y, t, inicio, aparecer=True):
    """Entrada subindo em 0,4 s. Com aparecer=False o texto já está visível no primeiro quadro."""
    k = min(1.0, max(0.0, (t - inicio) / 0.4))
    suave = 1 - (1 - k) ** 3
    mascara = camada.getchannel("A")
    if aparecer and suave < 1:
        mascara = mascara.point(lambda a: int(a * suave))
    quadro.paste(camada, (X, y + int((1 - suave) * 70)), mascara)


def gerar(item, numero, destino):
    fundo, texto, caixa, texto_caixa = (
        (VERMELHO, BRANCO, AMARELO, ESCURO) if numero % 2 == 0 else (AMARELO, ESCURO, VERMELHO, BRANCO)
    )

    base = Image.new("RGB", (L, A), fundo)
    d = ImageDraw.Draw(base)
    d.rounded_rectangle((340, 300, 740, 380), radius=40, fill=BRANCO, outline=ESCURO, width=4)
    d.text((L / 2, 340), "Publicidade", font=ImageFont.truetype(PESADA, 46), fill=ESCURO, anchor="mm")
    d.text((L / 2, 420), "Achadinhos Baratos", font=ImageFont.truetype(FORTE, 36), fill=texto, anchor="mm")

    gancho = bloco(item["arte"], PESADA, 800, 130, 70, texto)
    titulo = bloco(item["arte"], PESADA, 250, 72, 40, texto)
    pontos = [bloco(p, FORTE, 200, 62, 38, texto_caixa, caixa) for p in item["pontos"]]
    final = bloco("Guia grátis: link no perfil", PESADA, 500, 96, 60, texto_caixa, caixa)

    arquivo = destino / f"{item['slug']}.mp4"
    ffmpeg = subprocess.Popen([
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{L}x{A}", "-r", str(FPS), "-i", "-",
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
        "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-preset", "medium", "-crf", "24", "-maxrate", "1100k", "-bufsize", "2200k",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k",
        "-t", str(DURACAO), "-movflags", "+faststart", str(arquivo),
    ], stdin=subprocess.PIPE)

    for n in range(int(DURACAO * FPS)):
        t = n / FPS
        quadro = base.copy()
        if t < PONTOS_EM[0]:
            colar(quadro, gancho, 520, t, 0, aparecer=False)
        elif t < FINAL_EM:
            colar(quadro, titulo, 470, t, PONTOS_EM[0])
            for i, (camada, inicio) in enumerate(zip(pontos, PONTOS_EM)):
                if t >= inicio:
                    colar(quadro, camada, 750 + i * 225, t, inicio)
        else:
            colar(quadro, final, 650, t, FINAL_EM)
        barra = ImageDraw.Draw(quadro)
        barra.rounded_rectangle((X, 1480, X + LARGURA_UTIL, 1502), radius=11, fill=BRANCO)
        barra.rounded_rectangle((X, 1480, X + 22 + int((LARGURA_UTIL - 22) * t / DURACAO), 1502),
                                radius=11, fill=ESCURO)
        ffmpeg.stdin.write(quadro.tobytes())

    ffmpeg.stdin.close()
    if ffmpeg.wait() != 0:
        raise SystemExit(f"ERRO: o ffmpeg falhou em {item['slug']}")
    tamanho = arquivo.stat().st_size / 1_000_000
    print(f"{arquivo.name}: {tamanho:.2f} MB")
    if tamanho > LIMITE_MB:
        raise SystemExit(f"ERRO: {arquivo.name} passou de {LIMITE_MB} MB")

    # texto para colar na publicação (título e descrição aprovados)
    if AVISO_PIN not in item["descricao"]:
        raise SystemExit(f"ERRO: a descrição de {item['slug']} não tem o aviso esperado")
    resumo = item["descricao"].replace(AVISO_PIN, "").strip()
    (destino / f"{item['slug']}.txt").write_text(
        f"{item['titulo']}\n\nPublicidade. {resumo} {FECHO_VIDEO}\n", encoding="utf-8")


def main():
    modo = sys.argv[1] if len(sys.argv) > 1 else "previa"
    if modo not in ("previa", "valer"):
        raise SystemExit("ERRO: modo deve ser previa ou valer")
    config = json.loads((FONTE / "pins.json").read_text(encoding="utf-8"))
    por_slug = {i["slug"]: i for i in config["itens"]}
    faltando = [s for s in SLUGS if s not in por_slug]
    if faltando:
        raise SystemExit(f"ERRO: não estão no pins.json: {', '.join(faltando)}")
    if modo == "valer":  # confere todos antes de gerar o primeiro
        for slug in SLUGS:
            conferir_guia(slug)

    destino = RAIZ / "_previa" / "video" if modo == "previa" else RAIZ / "video"
    destino.mkdir(parents=True, exist_ok=True)
    for numero, slug in enumerate(SLUGS):
        gerar(por_slug[slug], numero, destino)


if __name__ == "__main__":
    main()
