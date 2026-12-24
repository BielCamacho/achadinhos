"""Narração (Kokoro), tempo de cada palavra (faster-whisper), música e efeitos originais e mixagem.

A música e os efeitos são gerados aqui por código: não há arquivo de terceiro para reivindicar.
"""
import difflib
import json
import re
import subprocess
import unicodedata
import wave

import numpy as np

from material import CACHE, baixar

SR = 48000
MODELOS = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/"
_voz = _ouvido = None


def rodar(comando):
    feito = subprocess.run(comando, capture_output=True, text=True, errors="replace")
    if feito.returncode != 0:
        raise SystemExit(f"ERRO no {comando[0]}:\n{feito.stderr[-2000:]}")
    return feito.stderr


def salvar_wav(caminho, dados, taxa=SR):
    pcm = (np.clip(dados, -1, 1) * 32767).astype("<i2")
    with wave.open(str(caminho), "wb") as w:
        w.setnchannels(1 if pcm.ndim == 1 else pcm.shape[1])
        w.setsampwidth(2)
        w.setframerate(taxa)
        w.writeframes(pcm.tobytes())


def ler_audio(caminho, canais=1, taxa=SR):
    bruto = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", str(caminho), "-f", "f32le",
         "-ac", str(canais), "-ar", str(taxa), "-"], capture_output=True, check=True).stdout
    dados = np.frombuffer(bruto, dtype="<f4").copy()
    return dados if canais == 1 else dados.reshape(-1, canais)


# ---------- voz ----------
def narrar(texto, voz, velocidade, pasta, nome):
    global _voz
    if _voz is None:
        from kokoro_onnx import Kokoro
        _voz = Kokoro(str(baixar(MODELOS + "kokoro-v1.0.onnx", "kokoro-v1.0.onnx")),
                      str(baixar(MODELOS + "voices-v1.0.bin", "voices-v1.0.bin")))
    amostras, taxa = _voz.create(texto, voice=voz, speed=velocidade, lang="pt-br")
    salvar_wav(pasta / f"{nome}.wav", amostras, taxa)
    dados = ler_audio(pasta / f"{nome}.wav")
    pico = float(np.abs(dados).max()) or 1.0
    return dados * (0.89 / pico), pasta / f"{nome}.wav"


def _limpa(palavra):
    sem = unicodedata.normalize("NFD", palavra.lower())
    return re.sub(r"[^a-z0-9]", "", sem)


def tempos(texto, wav, duracao, avisos):
    """Devolve [(palavra do roteiro, inicio, fim)]. A grafia vem do roteiro, o tempo vem do áudio."""
    global _ouvido
    palavras = texto.split()
    ouvidas = []
    try:
        if _ouvido is None:
            from faster_whisper import WhisperModel
            _ouvido = WhisperModel("small", device="cpu", compute_type="int8",
                                   download_root=str(CACHE / "whisper"))
        # manda as amostras prontas (16 kHz): a leitura de arquivo da biblioteca quebra com o PyAV novo
        trechos, _ = _ouvido.transcribe(ler_audio(wav, taxa=16000), language="pt",
                                        word_timestamps=True, beam_size=5)
        ouvidas = [(w.word, w.start, w.end) for t in trechos for w in (t.words or [])]
    except Exception as erro:  # sem o alinhador o vídeo ainda sai; o relatório avisa
        avisos.append(f"alinhador falhou, tempo estimado: {erro}")

    marcas = [None] * len(palavras)
    casador = difflib.SequenceMatcher(
        a=[_limpa(p) for p in palavras], b=[_limpa(o[0]) for o in ouvidas], autojunk=False)
    for bloco in casador.get_matching_blocks():
        for k in range(bloco.size):
            _, ini, fim = ouvidas[bloco.b + k]
            marcas[bloco.a + k] = (ini, fim)
    acertos = sum(m is not None for m in marcas)
    if acertos < 0.7 * len(palavras):
        avisos.append(f"legenda: só {acertos}/{len(palavras)} palavras alinhadas em '{texto[:40]}'")

    # preenche os buracos proporcionalmente ao tamanho das palavras
    i = 0
    while i < len(palavras):
        if marcas[i]:
            i += 1
            continue
        j = i
        while j < len(palavras) and not marcas[j]:
            j += 1
        ini = marcas[i - 1][1] if i else 0.0
        fim = max(marcas[j][0] if j < len(palavras) else duracao, ini + 0.05 * (j - i))
        pesos = np.cumsum([0] + [len(p) + 1 for p in palavras[i:j]])
        for k in range(j - i):
            marcas[i + k] = (ini + (fim - ini) * pesos[k] / pesos[-1],
                             ini + (fim - ini) * pesos[k + 1] / pesos[-1])
        i = j
    return [(p, float(m[0]), float(m[1])) for p, m in zip(palavras, marcas)]


# ---------- síntese ----------
rng = np.random.default_rng(7)


def _t(seg):
    return np.arange(int(seg * SR)) / SR


def _ruido(seg):
    return rng.uniform(-1, 1, int(seg * SR))


def _varredura(f0, f1, seg):
    """Seno com frequência deslizando de f0 para f1."""
    t = _t(seg)
    freq = f0 * (f1 / f0) ** (t / seg)
    return np.sin(2 * np.pi * np.cumsum(freq) / SR)


def somar(faixa, som, quando, ganho=1.0):
    i = int(quando * SR)
    if i < 0:
        som, i = som[-i:], 0
    n = min(len(som), len(faixa) - i)
    if n > 0:
        faixa[i:i + n] += som[:n] * ganho


def efeito(nome):
    if nome == "whoosh":
        r = _ruido(0.32)
        janela = np.sin(np.pi * np.linspace(0, 1, len(r))) ** 2
        curto = np.convolve(r, np.ones(6) / 6, "same")
        longo = np.convolve(r, np.ones(48) / 48, "same")
        mistura = np.linspace(0, 1, len(r))
        return (longo * 3 * (1 - mistura) + (curto - longo) * mistura) * janela
    if nome == "pop":
        return _varredura(350, 1100, 0.09) * np.exp(-_t(0.09) * 35)
    if nome == "impacto":
        t = _t(0.5)
        return _varredura(150, 38, 0.5) * np.exp(-t * 7) + 0.4 * _ruido(0.5) * np.exp(-t * 40)
    if nome == "ding":
        t = _t(0.7)
        return sum(np.sin(2 * np.pi * f * t) * a for f, a in ((1568, 0.6), (2349, 0.3), (3136, 0.15))) \
            * np.exp(-t * 6)
    if nome == "riser":
        t = _t(1.2)
        return (0.5 * _varredura(200, 1600, 1.2) + 0.5 * np.diff(_ruido(1.2), prepend=0)) * (t / 1.2) ** 2
    if nome == "clique":
        return np.diff(_ruido(0.02), prepend=0) * np.exp(-_t(0.02) * 250)
    raise SystemExit(f"ERRO: efeito desconhecido: {nome}")


def _nota(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def _timbre(midi, seg, harmonicos, queda):
    t = _t(seg)
    f = _nota(midi)
    onda = sum(np.sin(2 * np.pi * f * h * t) / h for h in harmonicos)
    ataque = np.minimum(1, t / 0.005) * np.minimum(1, (seg - t) / 0.01)
    return onda * ataque * np.exp(-t * queda)


def musica(duracao, drop, bpm=120):
    """Pop eletrônico original em dó maior (I V vi IV). Antes do 'drop' toca leve."""
    faixa = np.zeros(int(duracao * SR) + SR)
    base = faixa.copy()  # parte que "respira" com o bumbo
    tempo = 60 / bpm
    acordes = [(48, (60, 64, 67)), (43, (59, 62, 67)), (45, (60, 64, 69)), (41, (60, 65, 69))]
    arpejo = (0, 1, 2, 1, 2, 0, 2, 1)

    bumbo = _varredura(130, 45, 0.28) * np.exp(-_t(0.28) * 13)
    chimbal = np.diff(np.diff(_ruido(0.06), prepend=0), prepend=0) * np.exp(-_t(0.06) * 70) * 0.5
    palma = np.zeros(int(0.2 * SR))
    for atraso in (0.0, 0.012, 0.024):
        somar(palma, np.diff(_ruido(0.15), prepend=0) * np.exp(-_t(0.15) * 30), atraso)

    for b in range(int(duracao / tempo) + 1):
        quando = b * tempo
        grave, notas = acordes[(b // 4) % 4]
        cheio = quando >= drop - 1e-3
        if b % 4 == 0:
            for n in notas:
                somar(base, _timbre(n, 4 * tempo, (1, 2), 0.5), quando, 0.07)
        for s in range(4):  # semicolcheias
            n = notas[arpejo[(b * 4 + s) % 8] % 3] + 12
            somar(base, _timbre(n, tempo / 4, (1, 3, 5), 14), quando + s * tempo / 4, 0.16 if cheio else 0.10)
        somar(faixa, chimbal, quando + tempo / 2, 0.30)
        if cheio:
            somar(faixa, bumbo, quando, 0.75)
            somar(faixa, chimbal, quando + 3 * tempo / 4, 0.15)
            if b % 2 == 1:
                somar(faixa, palma, quando, 0.28)
            for s in range(2):
                somar(base, _timbre(grave - 12 + 12 * s, tempo / 2, (1, 2, 3), 5), quando + s * tempo / 2, 0.30)

    agora = np.arange(len(base)) / SR
    fase = (agora % tempo) / tempo
    base *= np.where(agora >= drop, 0.35 + 0.65 * np.minimum(1, fase * 2.2), 1.0)
    faixa = (faixa + base)[:int(duracao * SR)]
    return faixa * (0.9 / (np.abs(faixa).max() or 1.0))


# ---------- mixagem ----------
def abaixar_sob_voz(voz):
    """Ganho da música: 1 sem fala, 0,3 com fala (antecipa 60 ms e solta em ~250 ms)."""
    passo = SR // 100
    blocos = voz[:len(voz) // passo * passo].reshape(-1, passo)
    fala = (np.sqrt((blocos ** 2).mean(axis=1)) > 0.02).astype(float)
    nivel, atual = np.zeros_like(fala), 0.0
    for i in range(len(fala)):
        alvo = fala[min(i + 6, len(fala) - 1)]
        atual += (alvo - atual) * (0.5 if alvo > atual else 0.04)
        nivel[i] = atual
    ganho = 1.0 - 0.7 * nivel
    return np.interp(np.arange(len(voz)), np.arange(len(ganho)) * passo, ganho)


def medir(arquivo):
    saida = rodar(["ffmpeg", "-hide_banner", "-i", str(arquivo), "-af",
                   "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"])
    return json.loads(saida[saida.rindex("{"):saida.rindex("}") + 1])


def normalizar(entrada, saida):
    m = medir(entrada)
    filtro = ("loudnorm=I=-14:TP=-2.5:LRA=11:linear=true:"  # folga: o AAC sobe o pico em ~1 dB
              f"measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
              f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:"
              f"offset={m['target_offset']}")
    rodar(["ffmpeg", "-y", "-loglevel", "error", "-i", str(entrada), "-af", filtro,
           "-ar", str(SR), str(saida)])
