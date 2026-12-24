"""Motor do Estúdio de Shorts: roteiro JSON -> MP4 1080x1920, folha de quadros e relatório.

Uso: python estudio/motor.py estudio/roteiros/demo-cozinha.json --saida saida [--voz pm_alex]
Não publica em rede nenhuma.
"""
import argparse
import json
import math
import subprocess
import tempfile
from pathlib import Path

import numpy as np

import audio
import material
import visual
from visual import A, FPS, L

VOZES = ("pf_dora", "pm_alex", "pm_santa")
MOVIMENTOS = ("zoom_in", "pan_dir", "punch", "zoom_out", "pan_esq")
MEIO_TEMPO = 0.25  # cortes no ritmo da música (120 bpm)


def carregar_fontes(roteiro, avisos):
    """Baixa cada fonte uma vez. Falha de uma não derruba o vídeo se houver outra."""
    boas, creditos = {}, []
    for nome, opcoes in roteiro["fontes"].items():
        for opcao in opcoes if isinstance(opcoes, list) else [opcoes]:
            try:
                caminho, licenca = material.obter(opcao)
                boas[nome] = caminho
                creditos.append({"nome": nome, **licenca})
                break
            except (OSError, ValueError) as erro:
                avisos.append(f"fonte '{nome}' recusada: {erro}")
    if not boas:
        for aviso in avisos:
            print("AVISO:", aviso)
        raise SystemExit("ERRO: nenhuma fonte de imagem passou. Veja os avisos acima.")
    return boas, creditos


def montar_linha(roteiro, voz, pasta, avisos):
    """Define os tempos: a duração de cada bloco vem da narração; os cortes dividem o bloco."""
    velocidade = float(roteiro.get("velocidade", 1.12))
    blocos, t = [], 0.0
    for i, bloco in enumerate(roteiro["blocos"]):
        som, wav = audio.narrar(bloco["narracao"], voz, velocidade, pasta, f"fala{i}")
        fala = len(som) / audio.SR
        ultimo = i == len(roteiro["blocos"]) - 1
        sobra = 1.0 if ultimo and not roteiro.get("loop") else 0.1
        dur = math.ceil((fala + sobra) / MEIO_TEMPO) * MEIO_TEMPO
        dur = max(1.0, dur)
        palavras = [(p, t + a, t + b) for p, a, b in audio.tempos(bloco["narracao"], wav, fala, avisos)]

        pedidos = bloco["cortes"]
        minimo, maximo = math.ceil(dur / 2.5), max(1, int(dur / 1.0))
        n = min(max(len(pedidos), minimo), maximo)
        if n != len(pedidos):
            avisos.append(f"bloco {i + 1}: {len(pedidos)} cortes pedidos, usei {n} para ficar entre 1 e 2,5 s")
        cortes = []
        for c in range(n):
            corte = dict(pedidos[c % len(pedidos)])
            if c >= len(pedidos):  # corte extra: mesma fonte, outro trecho e outro movimento
                corte["inicio"] = corte.get("inicio", 0) + 3.7 * (c // len(pedidos))
                corte["movimento"] = MOVIMENTOS[c % len(MOVIMENTOS)]
                corte.pop("efeito", None)
            corte["de"] = round((t + c * dur / n) * FPS)
            corte["ate"] = round((t + (c + 1) * dur / n) * FPS)
            cortes.append(corte)
        blocos.append({"t": t, "dur": dur, "som": som, "palavras": palavras, "cortes": cortes,
                       "titulo": bloco.get("titulo"), "efeito": bloco.get("efeito")})
        t += dur
    return blocos, t


def som_do_clipe(arquivo, corte, avisos):
    """Som natural do próprio clipe no trecho do corte, com entrada e saída suaves."""
    dur = (corte["ate"] - corte["de"]) / FPS
    try:
        som = audio.ler_audio(arquivo)
    except subprocess.CalledProcessError:
        avisos.append(f"clipe sem som: {arquivo.name}")
        return np.zeros(1)
    sobra = visual.duracao_de(arquivo) - dur - 0.2  # mesma conta de visual.quadros
    ini = int((float(corte.get("inicio", 0)) % sobra if sobra > 0 else 0) * audio.SR)
    trecho = som[ini:ini + int(dur * audio.SR)].copy()
    borda = min(int(0.03 * audio.SR), len(trecho) // 2)
    if borda:
        trecho[:borda] *= np.linspace(0, 1, borda)
        trecho[-borda:] *= np.linspace(1, 0, borda)
    return trecho


def montar_audio(roteiro, blocos, fontes, total, pasta, creditos, avisos):
    n = int(total * audio.SR)
    voz, efeitos = np.zeros(n), np.zeros(n)
    drop = blocos[1]["t"] if len(blocos) > 1 else 0.0

    faixa = None
    pedido = roteiro.get("musica", "original")
    if pedido != "original":
        try:
            caminho, licenca = material.obter(pedido)
            faixa = np.resize(audio.ler_audio(caminho), n)
            faixa *= 0.9 / (np.abs(faixa).max() or 1.0)
            creditos.append({"nome": "música", **licenca})
        except (OSError, ValueError, subprocess.CalledProcessError) as erro:
            avisos.append(f"música pedida falhou, usei a original: {erro}")
    if faixa is None:
        faixa = audio.musica(total, drop)[:n]
        creditos.append({"nome": "música e efeitos", "fonte": "gerados por estudio/audio.py",
                         "arquivo": "-", "licenca": "obra própria"})

    if drop > 1.3:
        audio.somar(efeitos, audio.efeito("riser"), drop - 1.2, 0.20)
    for i, bloco in enumerate(blocos):
        audio.somar(voz, bloco["som"], bloco["t"])
        if bloco["efeito"]:
            audio.somar(efeitos, audio.efeito(bloco["efeito"]), bloco["t"], 0.45)
        for j, corte in enumerate(bloco["cortes"]):
            quando = corte["de"] / FPS
            if corte.get("som") and corte["fonte"] in fontes:
                audio.somar(efeitos, som_do_clipe(fontes[corte["fonte"]], corte, avisos),
                            quando, float(corte["som"]))
            if corte.get("efeito"):
                audio.somar(efeitos, audio.efeito(corte["efeito"]), quando, 0.40)
            elif i or j:
                audio.somar(efeitos, audio.efeito("whoosh"), quando - 0.12, 0.30)

    musica = faixa[:n] * audio.abaixar_sob_voz(voz)[:n] * 0.34
    fim = int((0.03 if roteiro.get("loop") else 0.5) * audio.SR)  # em loop a música não some no fim
    musica[-fim:] *= np.linspace(1, 0, fim)
    mistura = np.tanh((voz + musica + efeitos) * 1.5) * 0.9  # limitador suave
    audio.salvar_wav(pasta / "mistura.wav", np.stack([mistura, mistura], axis=1))
    audio.normalizar(pasta / "mistura.wav", pasta / "final.wav")


def renderizar(blocos, fontes, total_quadros, pasta, destino, aviso=""):
    codificador = subprocess.Popen([
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{L}x{A}", "-r", str(FPS), "-i", "-",
        "-i", str(pasta / "final.wav"), "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-maxrate", "6M", "-bufsize", "12M",
        "-profile:v", "high", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-frames:v", str(total_quadros), "-shortest", "-movflags", "+faststart", str(destino),
    ], stdin=subprocess.PIPE)

    sombra, selo = visual.sombra_fixa(), visual.selo_publicidade()
    faixa_aviso = visual.faixa_aviso(aviso) if aviso else None
    reserva = list(fontes.values())
    anterior, contador = None, 0
    for i, bloco in enumerate(blocos):
        titulo = visual.Titulo(bloco["titulo"], i == 0) if bloco["titulo"] else None
        legenda = visual.Legenda(bloco["palavras"])
        inicio_bloco = bloco["cortes"][0]["de"]
        for corte in bloco["cortes"]:
            n_quadros = corte["ate"] - corte["de"]
            fonte = fontes.get(corte["fonte"], reserva[contador % len(reserva)])
            tipo = corte.get("movimento", MOVIMENTOS[contador % len(MOVIMENTOS)])
            entrada = corte.get("transicao", "corte")
            base = None
            clipe = visual.quadros(fonte, float(corte.get("inicio", 0)), n_quadros,
                                   corte.get("foco_x", 0.5), corte.get("foco_y", 0.5))
            for n, bruto in enumerate(clipe):
                base = visual.mover(bruto, tipo, n / max(1, n_quadros - 1), n)
                quadro = visual.transicao(entrada, anterior, base, n).convert("RGB")
                quadro.paste(sombra, (0, 0), sombra)
                if titulo:
                    titulo.desenhar(quadro, corte["de"] + n - inicio_bloco)
                quadro.paste(selo, (48, 290), selo)
                if faixa_aviso:
                    visual.colar(quadro, faixa_aviso, visual.CENTRO_X, 1310)
                legenda.desenhar(quadro, (corte["de"] + n) / FPS)
                codificador.stdin.write(quadro.tobytes())
            anterior = base
            contador += 1
    codificador.stdin.close()
    if codificador.wait() != 0:
        raise SystemExit("ERRO: o ffmpeg falhou ao gravar o vídeo")


def conferir(destino, total, blocos, creditos, avisos, voz, saida):
    folha = saida / f"{destino.stem}-folha.png"
    audio.rodar(["ffmpeg", "-y", "-loglevel", "error", "-i", str(destino), "-vf",
                 f"fps=16/{total:.3f},scale=360:640,tile=4x4:padding=6:color=white",
                 "-frames:v", "1", str(folha)])
    medida = audio.medir(destino)
    lufs, pico = float(medida["input_i"]), float(medida["input_tp"])
    cortes = [(c["ate"] - c["de"]) / FPS for b in blocos for c in b["cortes"]]
    if abs(lufs + 14) > 1:
        avisos.append(f"volume fora do alvo: {lufs} LUFS")
    if pico > -1:
        avisos.append(f"pico alto demais: {pico} dBTP")
    if total > 60:
        avisos.append("passou de 60 s")
    real = visual.duracao_de(destino)
    linhas = [
        f"# Relatório: {destino.name}", "",
        f"- Duração: {real:.2f} s (planejado {total:.2f} s)",
        f"- Volume: {lufs:.1f} LUFS (alvo -14), pico {pico:.1f} dBTP",
        f"- Voz: {voz}",
        f"- Cortes: {len(cortes)}, de {min(cortes):.2f} a {max(cortes):.2f} s",
        f"- Tamanho: {destino.stat().st_size / 1e6:.1f} MB",
        "", "## Narração e tempos",
        *[f"- {b['t']:.2f} s: {' '.join(p[0] for p in b['palavras'])}" for b in blocos],
        "", "## Avisos", *([f"- {a}" for a in avisos] or ["- nenhum"]),
    ]
    (saida / f"{destino.stem}-relatorio.md").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    texto = [f"{c['nome']}: {c['fonte']} | {c['arquivo']} | {c['licenca']}" for c in creditos]
    texto += [
        "voz: Kokoro-82M, Apache-2.0 https://huggingface.co/hexgrad/Kokoro-82M",
        "fonte das letras: Montserrat, SIL OFL 1.1 https://openfontlicense.org",
    ]
    (saida / f"{destino.stem}-creditos.txt").write_text("\n".join(texto) + "\n", encoding="utf-8")
    print("\n".join(linhas))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("roteiro", type=Path)
    p.add_argument("--saida", type=Path, default=Path("saida"))
    p.add_argument("--voz", default="")
    args = p.parse_args()
    roteiro = json.loads(args.roteiro.read_text(encoding="utf-8"))
    voz = args.voz or roteiro.get("voz", "pf_dora")
    if voz not in VOZES:
        raise SystemExit(f"ERRO: voz deve ser uma de {VOZES}")
    args.saida.mkdir(parents=True, exist_ok=True)
    destino = args.saida / f"{args.roteiro.stem}.mp4"
    avisos = []

    fontes, creditos = carregar_fontes(roteiro, avisos)
    with tempfile.TemporaryDirectory() as tmp:
        pasta = Path(tmp)
        blocos, total = montar_linha(roteiro, voz, pasta, avisos)
        montar_audio(roteiro, blocos, fontes, total, pasta, creditos, avisos)
        renderizar(blocos, fontes, round(total * FPS), pasta, destino, roteiro.get("aviso", ""))
    conferir(destino, total, blocos, creditos, avisos, voz, args.saida)


if __name__ == "__main__":
    main()
