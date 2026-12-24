"""Gera as artes 1000x1500 dos Pins e libera itens nos feeds RSS.

Uso: python pinterest/publicar.py previa    (tudo em _previa/, não libera nada)
     python pinterest/publicar.py montar    (imagens e feeds do que já foi liberado)
     python pinterest/publicar.py publicar  (montar + libera o próximo item, até por_dia por dia)
Precisa de Pillow. Usa Montserrat se existir; senão DejaVu.
"""
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

FONTE = Path(__file__).resolve().parent
RAIZ = FONTE.parent
VERMELHO, AMARELO, BRANCO, ESCURO = "#B91C1C", "#FDE047", "#FFFFFF", "#111827"
LARGURA, ALTURA, MARGEM = 1000, 1500, 80


def arquivo_da_fonte(estilo):
    try:
        saida = subprocess.run(
            ["fc-match", "-f", "%{file}", f"Montserrat:style={estilo}"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        if saida:
            return saida
    except (OSError, subprocess.CalledProcessError):
        pass
    return "DejaVuSans-Bold.ttf"


PESADA = arquivo_da_fonte("Black")
FORTE = arquivo_da_fonte("Bold")


def quebrar(desenho, texto, fonte, largura):
    linhas, atual = [], ""
    for palavra in texto.split():
        teste = f"{atual} {palavra}".strip()
        if atual and desenho.textlength(teste, font=fonte) > largura:
            linhas.append(atual)
            atual = palavra
        else:
            atual = teste
    linhas.append(atual)
    return linhas


def ajustar(desenho, texto, arquivo, largura, altura, maior, menor):
    """Maior corpo de letra em que o texto cabe na caixa."""
    for corpo in range(maior, menor - 1, -2):
        fonte = ImageFont.truetype(arquivo, corpo)
        linhas = quebrar(desenho, texto, fonte, largura)
        passo = int(corpo * 1.18)
        larga = max(desenho.textlength(l, font=fonte) for l in linhas)
        if len(linhas) * passo <= altura and larga <= largura:
            return fonte, linhas, passo
    raise SystemExit(f"ERRO: texto não cabe na arte: {texto}")


def centralizar(desenho, linhas, fonte, passo, y, cor):
    for linha in linhas:
        desenho.text((LARGURA / 2, y), linha, font=fonte, fill=cor, anchor="ma")
        y += passo


def desenhar(item, numero, destino):
    # alterna o fundo para os Pins não ficarem todos iguais
    fundo, texto, caixa, texto_caixa = (
        (VERMELHO, BRANCO, AMARELO, ESCURO) if numero % 2 == 0 else (AMARELO, ESCURO, VERMELHO, BRANCO)
    )
    img = Image.new("RGB", (LARGURA, ALTURA), fundo)
    d = ImageDraw.Draw(img)
    util = LARGURA - 2 * MARGEM

    d.text((LARGURA / 2, 70), "Achadinhos Baratos · Publicidade",
           font=ImageFont.truetype(FORTE, 36), fill=texto, anchor="ma")

    fonte, linhas, passo = ajustar(d, item["arte"], PESADA, util, 520, 112, 60)
    centralizar(d, linhas, fonte, passo, 180 + (520 - len(linhas) * passo) // 2, texto)

    d.rounded_rectangle((MARGEM, 750, LARGURA - MARGEM, 1250), radius=40, fill=caixa)
    y = 780
    for ponto in item["pontos"]:
        fonte, linhas, passo = ajustar(d, ponto, FORTE, util - 80, 140, 52, 34)
        centralizar(d, linhas, fonte, passo, y + (140 - len(linhas) * passo) // 2, texto_caixa)
        y += 150

    d.rounded_rectangle((200, 1300, 800, 1410), radius=55, fill=BRANCO, outline=ESCURO, width=5)
    d.text((LARGURA / 2, 1355), "Leia o guia grátis",
           font=ImageFont.truetype(PESADA, 46), fill=ESCURO, anchor="mm")
    img.save(destino, "PNG", optimize=True)


def conferir_guia(slug):
    pagina = RAIZ / "pin" / f"{slug}.html"
    if not pagina.exists():
        raise SystemExit(f"ERRO: o guia pin/{slug}.html não está no site. Suba os guias primeiro.")
    if re.search(r"""href=["']https?://[^"']*shopee""", pagina.read_text(encoding="utf-8"), re.I):
        raise SystemExit(f"ERRO: pin/{slug}.html tem link da Shopee. Pin não pode levar a essa página.")


def escrever_feeds(config, publicados, destino):
    por_slug = {i["slug"]: i for i in config["itens"]}
    base = config["base"]
    for nome in sorted(set(config["pastas"].values())):  # várias pastas podem usar o mesmo feed
        entradas = []
        for p in reversed(publicados):
            item = por_slug.get(p["slug"])  # item retirado do pins.json sai do feed
            if not item or config["pastas"][item["pasta"]] != nome:
                continue
            pagina = f"{base}pin/{item['slug']}.html"
            imagem = f"{base}img/pin/{item['slug']}.png"
            tamanho = (destino / "img" / "pin" / f"{item['slug']}.png").stat().st_size
            data = format_datetime(datetime.fromisoformat(p["momento"]).astimezone(timezone.utc), usegmt=True)
            entradas.append(
                "    <item>\n"
                f"      <title>{escape(item['titulo'])}</title>\n"
                f"      <link>{escape(pagina)}</link>\n"
                f"      <guid isPermaLink=\"true\">{escape(pagina)}</guid>\n"
                f"      <description>{escape(item['descricao'])}</description>\n"
                f"      <pubDate>{data}</pubDate>\n"
                f"      <enclosure url=\"{escape(imagem)}\" length=\"{tamanho}\" type=\"image/png\"/>\n"
                "    </item>\n"
            )
        arquivo = destino / nome
        if not entradas and not arquivo.exists():
            continue
        arquivo.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0">\n  <channel>\n'
            "    <title>Achadinhos Baratos: guias de casa e compras</title>\n"
            f"    <link>{escape(base)}</link>\n"
            "    <description>Guias curtos de casa e compras. Publicidade.</description>\n"
            "    <language>pt-BR</language>\n" + "".join(entradas) + "  </channel>\n</rss>\n",
            encoding="utf-8",
        )


def main():
    modo = sys.argv[1] if len(sys.argv) > 1 else "previa"
    if modo not in ("previa", "montar", "publicar"):
        raise SystemExit("ERRO: modo deve ser previa, montar ou publicar")
    config = json.loads((FONTE / "pins.json").read_text(encoding="utf-8"))
    for item in config["itens"]:
        if len(item["titulo"]) > 100 or len(item["descricao"]) > 800 or item["pasta"] not in config["pastas"]:
            raise SystemExit(f"ERRO: título, descrição ou pasta inválidos em {item['slug']}")

    destino = RAIZ / "_previa" if modo == "previa" else RAIZ
    (destino / "img" / "pin").mkdir(parents=True, exist_ok=True)
    for numero, item in enumerate(config["itens"]):
        desenhar(item, numero, destino / "img" / "pin" / f"{item['slug']}.png")

    arquivo_estado = FONTE / "estado.json"
    estado = json.loads(arquivo_estado.read_text(encoding="utf-8")) if arquivo_estado.exists() else {"publicados": []}
    publicados = estado["publicados"]
    agora = datetime.now(ZoneInfo("America/Sao_Paulo"))
    hoje = agora.date().isoformat()

    if modo == "publicar":
        limite = min(int(config.get("por_dia", 1)), 2)  # teto da primeira fase: 2 por dia
        feitos = {p["slug"] for p in publicados}
        proximo = next((i for i in config["itens"] if i["slug"] not in feitos), None)
        if sum(p["data"] == hoje for p in publicados) >= limite:
            print("Limite de hoje já atingido.")
        elif not proximo:
            print("Acabaram os itens. Acrescente novos em pins.json.")
        else:
            conferir_guia(proximo["slug"])
            publicados.append({"slug": proximo["slug"], "data": hoje, "momento": agora.isoformat(timespec="seconds")})
            print("Novo item no feed:", proximo["slug"])

    if modo == "previa":
        publicados = [{"slug": i["slug"], "data": hoje, "momento": agora.isoformat(timespec="seconds")}
                      for i in config["itens"]]
    else:
        for p in publicados:
            conferir_guia(p["slug"])
    escrever_feeds(config, publicados, destino)
    if modo != "previa":
        arquivo_estado.write_text(json.dumps(estado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
