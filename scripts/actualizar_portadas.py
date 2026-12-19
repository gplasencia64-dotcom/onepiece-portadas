import json
import os
import re
from datetime import datetime, timezone
from io import BytesIO
from urllib.parse import unquote
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from curl_cffi import requests
from PIL import Image, ImageEnhance

REC_TOP = 0.29
REC_BOTTOM = 0.935
REC_LEFT = 0.05
REC_RIGHT = 0.975
TAMANO = (440, 480)

WIKI_ES = "https://onepiece.fandom.com/es/api.php"
IMG_HEADERS = {"Referer": "https://onepiece.fandom.com/", "Accept": "image/webp,image/png,*/*"}
IGNORA_LIMPIO = ("nodisponible", "imagennodisponible", "noimagen", "sinimagen", "noimage", "placeholder", "sinportada")
MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12
}

os.makedirs("out", exist_ok=True)
sesion = requests.Session(impersonate="chrome")


def limpiar(t: str) -> str:
    t = re.sub(r"\[[^\]]*\]", "", t)
    t = re.sub(r"\([^)]*[\u3040-\u30FF\u4E00-\u9FFF]+[^)]*\)", "", t)
    t = re.sub(r"[\u3000-\u303F\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\uFF00-\uFFEF]+", "", t)
    return re.sub(r"\s+", " ", t).strip()


def parsear_fecha_es(txt: str):
    m = re.search(r"(\d{1,2})\s+de\s+([a-záéíóú]+)\s+de\s+(\d{4})", txt.lower())
    if not m:
        return None
    mes = MESES.get(m.group(2))
    return datetime(int(m.group(3)), mes, int(m.group(1))).date() if mes else None


def obtener_ultimos_capitulos():
    r = sesion.get(
        WIKI_ES,
        params={"action": "query", "list": "allpages", "apfrom": "Capítulo 1100", "apprefix": "Capítulo ", "aplimit": 500, "format": "json"},
        timeout=20,
    ).json()
    nums = []
    for p in r.get("query", {}).get("allpages", []):
        m = re.fullmatch(r"Capítulo (\d+)", p["title"])
        if m:
            nums.append((int(m.group(1)), p["title"]))
    nums.sort(reverse=True)
    return nums[:12]


def extraer_portada_y_datos(titulo_pag, hoy_es):
    r = sesion.get(
        WIKI_ES,
        params={"action": "parse", "page": titulo_pag, "prop": "text", "redirects": 1, "format": "json"},
        timeout=15,
    ).json()
    html = r.get("parse", {}).get("text", {}).get("*", "")
    if not html:
        return None

    soup = BeautifulSoup(html, "html.parser")
    box = soup.select_one(".portable-infobox")
    if not box:
        return None

    titulo_cap = ""
    pi_tit = box.select_one(".pi-title")
    if pi_tit:
        t_cand = limpiar(pi_tit.get_text(" ", strip=True))
        if t_cand and not re.fullmatch(r"cap[ií]tulo\s+\d+", t_cand, re.I):
            titulo_cap = t_cand

    fecha_txt, fecha_dt = "", None
    for item in box.select(".pi-data"):
        lbl = (item.select_one(".pi-data-label").get_text(" ", strip=True).lower() if item.select_one(".pi-data-label") else "")
        val = item.select_one(".pi-data-value")
        if not val:
            continue
        txt = limpiar(val.get_text(" ", strip=True))
        if ("lanzamiento" in lbl or "fecha" in lbl or "publicaci" in lbl) and not fecha_txt:
            fecha_txt = txt
            fecha_dt = parsear_fecha_es(txt)
        elif "español" in lbl and not titulo_cap:
            titulo_cap = txt.strip("«»\"' ")

    cont = soup.find("div", class_="mw-parser-output")
    if not titulo_cap and cont:
        for p in cont.find_all("p", recursive=False):
            m = re.search(r"«([^»]{2,80})»", p.get_text(" ", strip=True))
            if m:
                titulo_cap = limpiar(m.group(1))
                break

    if fecha_dt and fecha_dt > hoy_es:
        return None

    subtitulo_portada = ""
    if cont:
        for h2 in cont.find_all(["h2", "h3"]):
            if "portada" in h2.get_text(" ", strip=True).lower():
                ini = h2.parent if (h2.parent and "mw-heading" in (h2.parent.get("class") or [])) else h2
                sib = ini.find_next_sibling()
                while sib and sib.name not in ("h2", "h3") and "mw-heading" not in " ".join(sib.get("class") or []):
                    if sib.name == "p":
                        raw_p = limpiar(sib.get_text(" ", strip=True))
                        if raw_p:
                            # Buscar texto entre comillas, sin límite de longitud
                            m_q = re.search(r"[:]\s*[\"«](.+?)[\"»]", raw_p, re.DOTALL)
                            if m_q:
                                subtitulo_portada = m_q.group(1).strip()
                            else:
                                subtitulo_portada = " ".join(raw_p.split()[:40])
                            break
                    sib = sib.find_next_sibling()
                break

    url_img = ""
    for img in box.select(".pi-image img, .pi-image-collection img"):
        u = img.get("data-src") or img.get("src") or ""
        alt = (img.get("alt") or "").lower()
        if not u or u.startswith("data:") or "static.wikia" not in u:
            continue
        solo_letras = re.sub(r"[^a-z]", "", unquote(u + alt).lower())
        if any(p in solo_letras for p in IGNORA_LIMPIO):
            continue
        if u.startswith("//"):
            u = "https:" + u
        url_img = re.sub(r"/scale-to-width-down/\d+", "", u)
        break

    if not url_img:
        return None

    resp = sesion.get(url_img, headers=IMG_HEADERS, timeout=20)
    if resp.status_code != 200:
        return None

    im = Image.open(BytesIO(resp.content)).convert("RGB")
    w, h = im.size
    im_crop = im.crop((int(w * REC_LEFT), int(h * REC_TOP), int(w * REC_RIGHT), int(h * REC_BOTTOM)))
    im_crop.thumbnail(TAMANO, Image.Resampling.LANCZOS)

    lienzo = Image.new("RGB", TAMANO, (255, 255, 255))
    lienzo.paste(im_crop, ((TAMANO[0] - im_crop.width) // 2, (TAMANO[1] - im_crop.height) // 2))
    gris = ImageEnhance.Contrast(lienzo.convert("L")).enhance(1.2)
    bn = gris.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
    # Invertir bits para Seeed_GFX::drawBitmap (1=negro, 0=blanco), 440x480 -> 26.400 bytes
    bin_bytes = bytes(b ^ 0xFF for b in bn.tobytes())
    return bin_bytes, fecha_txt, fecha_dt, titulo_cap, subtitulo_portada


def main():
    hoy_madrid = datetime.now(ZoneInfo("Europe/Madrid")).date()
    encontrados = []
    for num, pag in obtener_ultimos_capitulos():
        if len(encontrados) >= 3:
            break
        res = extraer_portada_y_datos(pag, hoy_madrid)
        if res:
            encontrados.append((num, *res))

    if not encontrados:
        raise RuntimeError("No se pudieron obtener portadas válidas.")

    portadas_json = []
    for idx, (num, bin_bytes, fecha_txt, fecha_dt, tit_cap, sub_p) in enumerate(encontrados, start=1):
        nombre_bin = f"cap_{idx}.bin"
        with open(os.path.join("out", nombre_bin), "wb") as f:
            f.write(bin_bytes)
        portadas_json.append({
            "cap": num,
            "titulo": tit_cap or f"Capítulo {num}",
            "subtitulo": sub_p,
            "fecha": fecha_txt,
            "fecha_iso": fecha_dt.isoformat() if fecha_dt else "",
            "archivo": nombre_bin,
        })

    ultimo_dt = encontrados[0][3]
    hay_novedad = bool(ultimo_dt and 0 <= (hoy_madrid - ultimo_dt).days <= 1)

    salida = {
        "ultimo_cap": encontrados[0][0],
        "hay_novedad": hay_novedad,
        "actualizado_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "portadas": portadas_json,
    }
    with open(os.path.join("out", "novedades.json"), "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, indent=2)

    print("Generado out/novedades.json | ultimo_cap=", salida["ultimo_cap"], "hay_novedad=", hay_novedad)


if __name__ == "__main__":
    main()
