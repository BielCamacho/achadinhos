"""Baixa o material de cada corte e confere a licença. Nada de chave no código."""
import hashlib
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

CACHE = Path(os.environ.get("ESTUDIO_CACHE", Path.home() / ".cache" / "estudio"))
AGENTE = "estudio-shorts/1.0"


def abrir(url, cabecalhos=None):
    if not url.startswith("https://"):
        raise ValueError(f"só aceito endereço https: {url}")
    pedido = urllib.request.Request(url, headers={"User-Agent": AGENTE, **(cabecalhos or {})})
    return urllib.request.urlopen(pedido, timeout=120)


def baixar(url, nome=None):
    """Baixa para o cache (fora da pasta dos scripts) e devolve o caminho."""
    CACHE.mkdir(parents=True, exist_ok=True)
    extensao = Path(urllib.parse.urlparse(url).path).suffix.lower()[:5]
    destino = CACHE / (nome or hashlib.sha256(url.encode()).hexdigest()[:20] + extensao)
    if destino.exists() and destino.stat().st_size > 10_000:
        return destino
    parcial = destino.with_name(destino.name + ".parcial")
    with abrir(url) as resposta, open(parcial, "wb") as saida:
        while bloco := resposta.read(1 << 20):
            saida.write(bloco)
    if parcial.stat().st_size <= 10_000:
        raise ValueError(f"arquivo pequeno demais: {url}")
    parcial.replace(destino)
    return destino


def commons(titulo):
    """Wikimedia Commons pela API oficial. Só CC0, domínio público ou CC BY (com crédito)."""
    consulta = urllib.parse.urlencode({
        "action": "query", "format": "json", "titles": titulo, "prop": "videoinfo",
        "viprop": "url|size|extmetadata", "viextmetadatafilter": "LicenseShortName|Artist|LicenseUrl"})
    with abrir(f"https://commons.wikimedia.org/w/api.php?{consulta}") as resposta:
        pagina = next(iter(json.load(resposta)["query"]["pages"].values()))
    if not pagina.get("videoinfo"):
        raise ValueError(f"vídeo não encontrado no Commons: {titulo}")
    info = pagina["videoinfo"][0]
    meta = {k: v.get("value", "") for k, v in info["extmetadata"].items()}
    nome = meta.get("LicenseShortName", "")
    if not re.fullmatch(r"CC0( 1\.0)?|Public domain|CC BY \d\.\d", nome):
        raise ValueError(f"licença não aceita ({nome or 'ausente'}): {titulo}")
    autor = re.sub(r"<[^>]+>", "", meta.get("Artist", "")).strip()
    credito = f" | CRÉDITO OBRIGATÓRIO na descrição, avisando que o clipe foi editado: {autor}" \
        if nome.startswith("CC BY") else f" | autor: {autor}"
    url = info["url"].split("?")[0]
    return baixar(url), {"fonte": info["descriptionurl"], "arquivo": url,
                         "licenca": f"{nome} {meta.get('LicenseUrl', '')}{credito}"}


def pexels(busca):
    """Opcional: exige o Secret PEXELS_API_KEY (chave grátis, sem cartão)."""
    chave = os.environ.get("PEXELS_API_KEY")
    if not chave:
        raise ValueError("sem PEXELS_API_KEY")
    consulta = urllib.parse.urlencode({"query": busca, "orientation": "portrait", "per_page": 5})
    with abrir(f"https://api.pexels.com/videos/search?{consulta}", {"Authorization": chave}) as r:
        dados = json.load(r)
    for video in dados.get("videos", []):
        arquivos = sorted((a for a in video["video_files"]
                           if a.get("file_type") == "video/mp4" and 1280 <= (a.get("height") or 0) <= 2560),
                          key=lambda a: abs(a["height"] - 1920))
        if arquivos:
            return baixar(arquivos[0]["link"]), {
                "fonte": video["url"], "arquivo": arquivos[0]["link"],
                "licenca": "Pexels License https://www.pexels.com/license/"}
    raise ValueError(f"o Pexels não devolveu vídeo para: {busca}")


def obter(fonte):
    """fonte: {"commons": "File:..."} | {"pexels": busca} | {"url"|"arquivo": x, "licenca": texto}."""
    if "commons" in fonte:
        return commons(fonte["commons"])
    if "pexels" in fonte:
        return pexels(fonte["pexels"])
    if not fonte.get("licenca"):
        raise ValueError(f"fonte sem licença declarada: {fonte}")
    if "url" in fonte:
        return baixar(fonte["url"]), {"fonte": fonte["url"], "arquivo": fonte["url"],
                                      "licenca": fonte["licenca"]}
    caminho = Path(fonte["arquivo"]).resolve()
    if not caminho.is_relative_to(Path.cwd()) or not caminho.is_file():
        raise ValueError(f"arquivo fora do repositório ou inexistente: {fonte['arquivo']}")
    return caminho, {"fonte": fonte["arquivo"], "arquivo": fonte["arquivo"], "licenca": fonte["licenca"]}
