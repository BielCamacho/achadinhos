"""Imagem: leitura dos clipes, movimento, transições, textos animados e legenda."""
import glob
import json
import math
import subprocess

from PIL import Image, ImageDraw, ImageFont

L, A, FPS = 1080, 1920, 30
SL, SA = 1296, 2304  # folga de 20% para zoom e panorâmica sem perder nitidez
AMARELO, VERMELHO, BRANCO, ESCURO = (255, 212, 0), (229, 37, 42), (255, 255, 255), (24, 20, 20)
TRANSICAO = 6  # quadros
CENTRO_X = 500  # um pouco à esquerda: os botões do Shorts ficam à direita
LARGURA_TEXTO = 800


def _fonte(peso):
    achados = glob.glob(f"/usr/share/fonts/**/Montserrat-{peso}.[ot]tf", recursive=True)
    if not achados:
        raise SystemExit(f"ERRO: fonte Montserrat-{peso} não encontrada (apt install fonts-montserrat)")
    return achados[0]


def fonte(tamanho, peso="Black"):
    return ImageFont.truetype(_fonte(peso), tamanho)


# ---------- clipes ----------
def duracao_de(arquivo):
    saida = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json",
                            str(arquivo)], capture_output=True, text=True, check=True).stdout
    return float(json.loads(saida)["format"].get("duration") or 0)


def quadros(arquivo, inicio, total, foco_x=0.5, foco_y=0.5):
    """Gera 'total' quadros SLxSA do clipe (ou foto)."""
    foto = arquivo.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
    entrada = ["-loop", "1"] if foto else []
    if not foto:
        sobra = duracao_de(arquivo) - total / FPS - 0.2
        if sobra > 0:
            entrada = ["-ss", f"{inicio % sobra:.3f}"]
        else:
            entrada = ["-stream_loop", "-1"]
    filtro = (f"fps={FPS},scale={SL}:{SA}:force_original_aspect_ratio=increase:flags=lanczos,"
              f"crop={SL}:{SA}:(iw-ow)*{float(foco_x)}:(ih-oh)*{float(foco_y)},"
              "eq=contrast=1.07:saturation=1.2,unsharp=5:5:0.5,setsar=1")
    proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", *entrada, "-i", str(arquivo), "-an",
                             "-vf", filtro, "-frames:v", str(total), "-f", "rawvideo",
                             "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    ultimo = None
    for _ in range(total):
        bruto = proc.stdout.read(SL * SA * 3)
        if len(bruto) == SL * SA * 3:
            ultimo = Image.frombytes("RGB", (SL, SA), bruto)
        if ultimo is None:
            raise SystemExit(f"ERRO: não consegui ler o clipe {arquivo}")
        yield ultimo
    proc.stdout.close()
    proc.wait()


def saida_suave(k):
    return 1 - (1 - min(1.0, max(0.0, k))) ** 3


def elastico(k):
    k = min(1.0, max(0.0, k))
    return 1 + 2.7 * (k - 1) ** 3 + 1.7 * (k - 1) ** 2


def mover(img, tipo, k, n):
    """k: 0..1 dentro do corte; n: número do quadro no corte."""
    z, dx, dy = 1.08, 0.0, 0.0
    if tipo == "zoom_in":
        z = 1.0 + 0.18 * k
    elif tipo == "zoom_out":
        z = 1.2 - 0.18 * k
    elif tipo == "punch":
        z = 1.0 + 0.14 * saida_suave(n / 6) + 0.05 * k
    elif tipo == "pan_dir":
        z, dx = 1.15, 2 * k - 1
    elif tipo == "pan_esq":
        z, dx = 1.15, 1 - 2 * k
    elif tipo == "pan_cima":
        z, dy = 1.15, 1 - 2 * k
    elif tipo == "tremor":
        z = 1.14
        forca = max(0.0, 1 - n / 12)
        dx, dy = math.sin(n * 2.7) * forca, math.cos(n * 3.4) * forca
    w, h = SL / z, SA / z
    x = (SL - w) / 2 * (1 + dx)
    y = (SA - h) / 2 * (1 + dy)
    return img.resize((L, A), Image.BILINEAR, box=(x, y, x + w, y + h))


def transicao(tipo, anterior, novo, n):
    if anterior is None or n >= TRANSICAO or tipo == "corte":
        return novo
    p = saida_suave((n + 1) / (TRANSICAO + 1))
    if tipo == "flash":
        return Image.blend(novo, Image.new("RGB", (L, A), BRANCO), 0.85 * (1 - n / TRANSICAO))
    if tipo == "zoom":
        z = 1 + 0.45 * (1 - p)
        w, h = L / z, A / z
        return novo.resize((L, A), Image.BILINEAR, box=((L - w) / 2, (A - h) / 2, (L + w) / 2, (A + h) / 2))
    if tipo == "whip":
        tela = Image.new("RGB", (L, A))
        tela.paste(anterior, (int(-p * L), 0))
        tela.paste(novo, (int(L - p * L), 0))
        borrao = 1 + int(18 * math.sin(math.pi * p))
        return tela.resize((L // borrao, A), Image.BOX).resize((L, A), Image.BILINEAR)
    mascara = Image.new("L", (L, A), 0)
    d = ImageDraw.Draw(mascara)
    if tipo == "circulo":
        r = p * 1150
        d.ellipse((L / 2 - r, A / 2 - r, L / 2 + r, A / 2 + r), fill=255)
        return Image.composite(novo, anterior, mascara)
    if tipo == "faixa":
        borda = p * (L + 700) - 350
        d.polygon([(0, 0), (borda + 300, 0), (borda - 300, A), (0, A)], fill=255)
        tela = Image.composite(novo, anterior, mascara)
        ImageDraw.Draw(tela).line([(borda + 300, 0), (borda - 300, A)], fill=AMARELO, width=70)
        return tela
    raise SystemExit(f"ERRO: transição desconhecida: {tipo}")


# ---------- textos ----------
def sombra_fixa():
    """Escurece de leve o topo e a faixa da legenda para o texto ler bem."""
    coluna = Image.new("L", (1, A), 0)
    for y in range(A):
        topo = max(0, 1 - y / 560) * 110
        meio = max(0, 1 - abs(y - 1270) / 260) * 100
        coluna.putpixel((0, y), int(max(topo, meio)))
    camada = Image.new("RGBA", (L, A), (0, 0, 0, 0))
    camada.putalpha(coluna.resize((L, A)))
    return camada


def _quebrar(d, texto, f, largura):
    linhas = []
    for palavra in texto.split():
        if linhas and d.textlength(f"{linhas[-1]} {palavra}", font=f) <= largura:
            linhas[-1] += " " + palavra
        else:
            linhas.append(palavra)
    return linhas


def caixas(texto, maior, fundo, cor, giro=0):
    """Cada linha numa caixa própria, estilo adesivo."""
    d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    for tamanho in range(maior, 30, -4):
        f = fonte(tamanho)
        linhas = _quebrar(d, texto.upper(), f, LARGURA_TEXTO - 80)
        if len(linhas) <= 3 and all(d.textlength(l, font=f) <= LARGURA_TEXTO - 80 for l in linhas):
            break
    passo = int(tamanho * 1.45)
    camada = Image.new("RGBA", (LARGURA_TEXTO, passo * len(linhas) + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(camada)
    for i, linha in enumerate(linhas):
        w = d.textlength(linha, font=f) + 60
        x, y = (LARGURA_TEXTO - w) / 2, i * passo + 10
        d.rounded_rectangle((x + 8, y + 10, x + w + 8, y + passo), radius=24, fill=(0, 0, 0, 110))
        d.rounded_rectangle((x, y, x + w, y + passo - 10), radius=24, fill=fundo)
        d.text((LARGURA_TEXTO / 2, y + (passo - 10) / 2), linha, font=f, fill=cor, anchor="mm")
    return camada.rotate(giro, resample=Image.BICUBIC, expand=True) if giro else camada


def circulo_numero(numero):
    camada = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    d = ImageDraw.Draw(camada)
    d.ellipse((6, 6, 194, 194), fill=VERMELHO, outline=BRANCO, width=10)
    d.text((100, 100), str(numero), font=fonte(110), fill=BRANCO, anchor="mm")
    return camada


def colar(quadro, camada, cx, cy, escala=1.0):
    if escala <= 0.02:
        return
    if abs(escala - 1) > 0.005:
        camada = camada.resize((max(1, int(camada.width * escala)), max(1, int(camada.height * escala))),
                               Image.BILINEAR)
    quadro.paste(camada, (int(cx - camada.width / 2), int(cy - camada.height / 2)), camada)


class Titulo:
    """Texto grande do bloco, com entrada 'pulando'."""

    def __init__(self, dados, primeiro):
        estilo = dados.get("estilo", "selo")
        self.primeiro = primeiro
        self.itens = []  # (camada, cy, atraso em quadros)
        if estilo == "gancho":
            camada = caixas(dados["texto"], int(dados.get("tamanho", 120)), AMARELO, ESCURO, giro=3)
            self.itens.append((camada, int(dados.get("y", 600)), 0))
        elif estilo == "selo":
            if dados.get("numero") is not None:
                self.itens.append((circulo_numero(dados["numero"]), 420, 0))
            camada = caixas(dados["texto"], 92, BRANCO, ESCURO, giro=-2)
            self.itens.append((camada, 520 + camada.height / 2, 4))  # sempre abaixo do número
        elif estilo == "cta":
            self.itens.append((caixas(dados["texto"], 100, VERMELHO, BRANCO, giro=2), 560, 0))
        else:
            raise SystemExit(f"ERRO: estilo de texto desconhecido: {estilo}")
        if dados.get("rodape"):
            self.itens.append((caixas(dados["rodape"], 40, ESCURO, BRANCO), 820, 8))

    def desenhar(self, quadro, n):
        for camada, cy, atraso in self.itens:
            if n < atraso:
                continue
            k = (n - atraso) / 8
            if self.primeiro and atraso == 0:  # o quadro 0 é a capa: já aparece escrito
                escala = 0.85 + 0.15 * elastico(k)
            else:
                escala = elastico(k)
            colar(quadro, camada, CENTRO_X, cy, escala)


class Legenda:
    """Até 3 palavras por vez, a falada em destaque."""
    Y = 1270  # abaixo do assunto, que fica no meio da tela

    def __init__(self, palavras):
        self.grupos, atual = [], []
        for p in palavras:
            atual.append(p)
            letras = sum(len(x[0]) for x in atual)
            if len(atual) == 3 or letras >= 14 or p[0][-1] in ".,!?:;":
                self.grupos.append(atual)
                atual = []
        if atual:
            self.grupos.append(atual)
        self.cache = {}

    def _palavra(self, texto, tamanho, cor):
        f = fonte(tamanho)
        w = int(f.getlength(texto)) + 30
        camada = Image.new("RGBA", (w, int(tamanho * 1.5)), (0, 0, 0, 0))
        ImageDraw.Draw(camada).text((w / 2, camada.height / 2), texto, font=f, fill=cor, anchor="mm",
                                    stroke_width=max(6, tamanho // 9), stroke_fill=ESCURO)
        return camada

    def _grupo(self, g):
        if g not in self.cache:
            textos = [p[0].upper().strip(".,:;") for p in self.grupos[g]]
            for tamanho in range(92, 40, -4):
                f = fonte(tamanho)
                largura = sum(f.getlength(t) for t in textos) + 34 * (len(textos) - 1)
                if largura <= LARGURA_TEXTO - 60:
                    break
            self.cache[g] = [(self._palavra(t, tamanho, BRANCO), self._palavra(t, tamanho, AMARELO),
                              f.getlength(t)) for t in textos]
        return self.cache[g]

    def desenhar(self, quadro, t):
        g = None
        for i, grupo in enumerate(self.grupos):
            if grupo[0][1] - 0.05 <= t:
                g = i
        if g is None or t > self.grupos[g][-1][2] + 0.35:
            return
        itens = self._grupo(g)
        entrada = 0.8 + 0.2 * elastico((t - self.grupos[g][0][1] + 0.05) / 0.15)
        total = sum(i[2] for i in itens) + 34 * (len(itens) - 1)
        x = CENTRO_X - total * entrada / 2
        for i, (branca, amarela, largura) in enumerate(itens):
            _, ini, _fim = self.grupos[g][i]
            proximo = self.grupos[g][i + 1][1] if i + 1 < len(itens) else 1e9
            ativa = ini <= t < proximo
            colar(quadro, amarela if ativa else branca, x + largura * entrada / 2, self.Y,
                  entrada * (1.1 if ativa else 1.0))
            x += (largura + 34) * entrada


def faixa_aviso(texto):
    """Aviso fixo e discreto (ex.: cena feita com IA), logo abaixo da legenda."""
    f = fonte(30, "Bold")
    d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    linhas = _quebrar(d, texto, f, LARGURA_TEXTO - 60)
    largura = int(max(d.textlength(l, font=f) for l in linhas)) + 50
    camada = Image.new("RGBA", (largura, 40 * len(linhas) + 24), (0, 0, 0, 0))
    d = ImageDraw.Draw(camada)
    d.rounded_rectangle((0, 0, camada.width - 1, camada.height - 1), radius=22, fill=(0, 0, 0, 165))
    for i, linha in enumerate(linhas):
        d.text((camada.width / 2, 32 + 40 * i), linha, font=f, fill=BRANCO, anchor="mm")
    return camada


def selo_publicidade():
    f = fonte(32, "Bold")
    camada = Image.new("RGBA", (260, 60), (0, 0, 0, 0))
    d = ImageDraw.Draw(camada)
    d.rounded_rectangle((0, 0, 259, 59), radius=30, fill=(0, 0, 0, 165))
    d.text((130, 30), "Publicidade", font=f, fill=BRANCO, anchor="mm")
    return camada
