"""
Buscador de lotes en Wallapop (v3).
Instalación:
 python3 -m pip install playwright
 python3 -m playwright install chromium

 Ejecución:   python3 wallapop_lotes.py    

Flujo:
  1. Busca BUSQUEDA_PRINCIPAL, hace scroll, pulsa "Cargar más" y se detiene
     al llegar a "Similares a tu búsqueda".
  2. Por cada anuncio entra en la ficha. Ahí mira las valoraciones del vendedor:
     si tiene menos de MIN_VALORACIONES, lo descarta sin entrar en su perfil.
  3. Si pasa el filtro, abre el perfil y usa el BUSCADOR del propio perfil
     para buscar BUSQUEDA_2 y BUSQUEDA_3 (una a una).
  4. Con una coincidencia -> PACK DE 2. Con las dos -> PACK DE 3.
"""

import csv
import json
import random
import re
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote_plus

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

# ============================ CONFIGURACIÓN ============================

BUSQUEDA_PRINCIPAL = "forro polar hombre M"   # lo que quieres comprar sí o sí
BUSQUEDA_2 = "abrigo M"      # lo que debe tener el vendedor para hacer pack
BUSQUEDA_3 = ""                          # opcional (déjalo "" para desactivarlo)

# Filtros opcionales de la búsqueda principal (None para no usarlos)
PRECIO_MAX = 20        # euros, solo para la búsqueda principal
PRECIO_MIN = None
ORDEN = "most_relevance"        # "newest" | "price_low_to_high" | "most_relevance"
LATITUD = None          # opcional: coordenadas para limitar por zona
LONGITUD = None

SOLO_CON_ENVIO = True              # en la búsqueda principal, ignora anuncios sin "Envío disponible"
MIN_VALORACIONES = 2               # vendedores con menos valoraciones se descartan
DESCARTAR_SI_DESCONOCIDO = False   # True = descarta también si no se detectan las valoraciones

MAX_ANUNCIOS_PRINCIPAL = 240    # pon un número muy alto para agotar los resultados
MAX_ANUNCIOS_POR_PERFIL = 100
PACIENCIA_PERFIL = 2           # intentos de scroll sin novedades antes de dar por acabado un perfil
FILTRAR_TITULO_EN_PERFIL = True  # exige que el título contenga todas las palabras buscadas
PAUSA_MIN, PAUSA_MAX = 3, 5
HEADLESS = False               # sin mostrar el navegador
ARCHIVO_CSV = "lotes_wallapop.csv"
CARPETA_DEBUG = "debug"        # aquí se guardan capturas si falla algo

# ======================================================================

BASE = "https://es.wallapop.com"
fallos_debug = {}

PATRON_BOTON = re.compile(r"cargar m[aá]s|ver m[aá]s (productos|resultados|anuncios)", re.I)

# Buscador DEL PERFIL (no confundir con el general, "searchbox-form-input")
SELECTOR_BUSCADOR_PERFIL = "#public-profile-search-input"

JS_RECOGER = """
(soloEnvio) => {
  const re = /^(similares a tu b[uú]squeda|productos parecidos|art[ií]culos similares|productos similares|anuncios similares|te puede interesar)/i;
  let marker = null;
  for (const el of document.querySelectorAll('h1,h2,h3,h4,h5,h6,span,p,div')) {
    if (el.closest('a')) continue;
    if (el.children.length > 1) continue;
    const t = (el.textContent || '').trim();
    if (t.length < 60 && re.test(t)) { marker = el; break; }
  }
  const out = [];
  for (const a of document.querySelectorAll("a[href*='/item/']")) {
    if (marker && !(marker.compareDocumentPosition(a) & Node.DOCUMENT_POSITION_PRECEDING)) continue;
    if (soloEnvio) {
      const cont = a.closest('article') || a.closest('section') || a;
      const envio = cont.querySelector(
        'wallapop-badge[badge-type="shippingAvailable"], wallapop-badge[aria-label*="Envío disponible" i], wallapop-badge[text*="Envío disponible" i]'
      );
      if (!envio && !/env[ií]o disponible/i.test(cont.innerHTML)) continue;
    }
    out.push([a.href, a.innerText || a.getAttribute('aria-label') || a.getAttribute('title') || '']);
  }
  return { fin: !!marker, items: out };
}
"""


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in texto if unicodedata.category(c) != "Mn")


def coincide(texto: str, consulta: str) -> bool:
    t = normalizar(texto)
    return all(p in t for p in normalizar(consulta).split())


def pausa(a=PAUSA_MIN, b=PAUSA_MAX):
    time.sleep(random.uniform(a, b))


def esperar_carga(page, timeout=10000):
    try:
        page.wait_for_load_state("networkidle", timeout=timeout)
    except PWTimeout:
        pass


def url_busqueda() -> str:
    url = f"{BASE}/search?keywords={quote_plus(BUSQUEDA_PRINCIPAL)}&order_by={ORDEN}"
    if PRECIO_MAX is not None:
        url += f"&max_sale_price={PRECIO_MAX}"
    if PRECIO_MIN is not None:
        url += f"&min_sale_price={PRECIO_MIN}"
    if LATITUD is not None and LONGITUD is not None:
        url += f"&latitude={LATITUD}&longitude={LONGITUD}"
    return url


def guardar_debug(page, nombre: str):
    """Guarda captura + HTML (máximo 3 por tipo de fallo)."""
    tipo = nombre.split("_")[0]
    if fallos_debug.get(tipo, 0) >= 3:
        return
    fallos_debug[tipo] = fallos_debug.get(tipo, 0) + 1
    Path(CARPETA_DEBUG).mkdir(exist_ok=True)
    try:
        page.screenshot(path=f"{CARPETA_DEBUG}/{nombre}.png", full_page=False)
        Path(f"{CARPETA_DEBUG}/{nombre}.html").write_text(page.content(), encoding="utf-8")
        print(f"   · guardada captura en {CARPETA_DEBUG}/{nombre}.png / .html")
    except Exception:
        pass


# ---------------------------- Scroll y anuncios ----------------------------

def recoger_anuncios(page, solo_envio: bool = False):
    """Devuelve ({url: texto}, fin). `fin` es True si ya se ve 'Similares a tu búsqueda'.
    Solo se recogen los anuncios que aparecen ANTES de esa sección.
    Con solo_envio=True se omiten los que no muestran 'Envío disponible'."""
    r = page.evaluate(JS_RECOGER, solo_envio)
    resultado = {}
    for href, texto in r["items"]:
        href = href.split("?")[0]
        texto = " ".join(texto.split())
        if len(texto) >= len(resultado.get(href, "")):
            resultado[href] = texto
    return resultado, r["fin"]


def pulsar_cargar_mas(page) -> bool:
    try:
        # Nuevo frontend: <walla-button text="Cargar más"> con el botón en shadow DOM
        boton_walla = page.locator('walla-button[text="Cargar más"]').first
        if boton_walla.count() and boton_walla.is_visible():
            boton_walla.scroll_into_view_if_needed()
            try:
                page.locator('walla-button[text="Cargar más"] >>> button').first.click(timeout=3000)
            except PWTimeout:
                boton_walla.evaluate("el => el.shadowRoot?.querySelector('button')?.click()")
            print("   (pulsado 'Cargar más')")
            return True

        boton = page.locator("button, a, [role=button]").filter(has_text=PATRON_BOTON).first
        if boton.count() and boton.is_visible():
            boton.scroll_into_view_if_needed()
            boton.click(timeout=3000)
            print("   (pulsado 'Cargar más')")
            return True
    except Exception:
        pass
    return False


def scroll_y_recoger(page, maximo: int, paciencia: int = 6, solo_envio: bool = False) -> dict:
    anuncios = {}
    sin_cambios = 0
    while len(anuncios) < maximo and sin_cambios < paciencia:
        antes = len(anuncios)
        nuevos, fin = recoger_anuncios(page, solo_envio)
        anuncios.update(nuevos)
        if fin:
            break  # llegamos a "Similares a tu búsqueda"

        pulsado = pulsar_cargar_mas(page)
        page.mouse.wheel(0, 5000)
        page.keyboard.press("End")
        pausa(1.2, 2.2)

        if len(anuncios) == antes and not pulsado:
            sin_cambios += 1
        else:
            sin_cambios = 0

    nuevos, _ = recoger_anuncios(page, solo_envio)
    anuncios.update(nuevos)
    return anuncios


# ------------------------------ Valoraciones ------------------------------

def parsear_valoraciones(texto: str):
    """Saca el nº de valoraciones de un texto corto como '12 valoraciones', '(12)' o '12'."""
    texto = " ".join(texto.split())
    if not texto:
        return None
    if re.search(r"\bsin\b|no tiene|a[uú]n no", texto, re.I):
        return 0
    m = re.search(r"(\d[\d\.]*)\s*(valoraci|rese[ñn]a|opini)", texto, re.I)
    if m:
        return int(m.group(1).replace(".", ""))
    m = re.search(r"\(\s*(\d[\d\.]*)\s*\)", texto)
    if m:
        return int(m.group(1).replace(".", ""))
    if re.fullmatch(r"\d[\d\.]*", texto):
        return int(texto.replace(".", ""))
    return None


def extraer_valoraciones(page):
    """Devuelve el nº de valoraciones del vendedor (0 si no tiene) o None si no se detecta."""
    # Método principal: el span de valoraciones del bloque del vendedor.
    # La primera parte de la clase es aleatoria, así que se busca por "contiene".
    for selector in (
        '[class*="ItemDetailSellerProfile__rating--underline"]',
        '[class*="ItemDetailSellerProfile__rating"]',
    ):
        try:
            for el in page.locator(selector).all():
                n = parsear_valoraciones(el.inner_text(timeout=2000))
                if n is not None:
                    return n
        except Exception:
            continue

    # Respaldo: buscar en el texto de toda la página
    try:
        texto = page.inner_text("body")
    except Exception:
        texto = ""

    if re.search(r"sin (valoraciones|rese[ñn]as|opiniones)|no tiene (valoraciones|rese[ñn]as)|a[uú]n no (tiene|hay) (valoraciones|rese[ñn]as)", texto, re.I):
        return 0

    m = re.search(r"(\d[\d\.]*)\s*(valoraci(?:ón|on|ones)|rese[ñn]as?|opiniones?)", texto, re.I)
    if m:
        return int(m.group(1).replace(".", ""))
    m = re.search(r"(valoraciones|rese[ñn]as|opiniones)\s*\(?\s*(\d+)\s*\)?", texto, re.I)
    if m:
        return int(m.group(2))

    # Respaldo: datos embebidos en el HTML
    try:
        html = page.content()
        m = re.search(r'"(?:reviewsCount|reviewCount|reviews_count|ratingsCount|numReviews)"\s*:\s*(\d+)', html)
        if m:
            return int(m.group(1))
    except Exception:
        pass
    return None


# ------------------------------- Vendedor -------------------------------

def buscar_slug_usuario(obj):
    """Busca recursivamente un dict 'user'/'seller'/'owner' con webSlug."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("user", "seller", "owner") and isinstance(v, dict):
                slug = v.get("webSlug") or v.get("web_slug")
                if slug:
                    return slug
            r = buscar_slug_usuario(v)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = buscar_slug_usuario(v)
            if r:
                return r
    return None


def extraer_vendedor(page):
    """Intenta varios métodos para obtener la URL del perfil del vendedor."""
    try:
        hrefs = page.eval_on_selector_all("a[href*='/user/']", "els => els.map(e => e.href)")
        for h in hrefs:
            if "/user/" in h:
                return h.split("?")[0]
    except Exception:
        pass

    html = page.content()

    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if m:
        try:
            slug = buscar_slug_usuario(json.loads(m.group(1)))
            if slug:
                return f"{BASE}/user/{slug}"
        except Exception:
            pass

    m = re.search(r'(?:/|\\u002F)user(?:/|\\u002F)([A-Za-z0-9\-_%]+)', html)
    if m:
        return f"{BASE}/user/{m.group(1)}"

    try:
        elemento = page.get_by_text(re.compile(r"ver perfil|perfil", re.I)).first
        if elemento.count():
            elemento.click(timeout=3000)
            page.wait_for_url("**/user/**", timeout=6000)
            return page.url.split("?")[0]
    except Exception:
        pass

    return None


def analizar_ficha(page, url_item: str, indice: int):
    """Entra en la ficha y devuelve (url_perfil, nº_valoraciones)."""
    page.goto(url_item, wait_until="domcontentloaded")
    esperar_carga(page)
    page.mouse.wheel(0, 600)  # algunos bloques cargan al bajar un poco
    pausa(1.0, 2.0)

    valoraciones = extraer_valoraciones(page)
    if valoraciones is None:
        guardar_debug(page, f"valoraciones_{indice}")

    perfil = extraer_vendedor(page)
    if not perfil:
        guardar_debug(page, f"ficha_{indice}")
    return perfil, valoraciones


# --------------------------- Búsqueda en el perfil ---------------------------

def buscar_en_perfil(page, consulta: str):
    """Usa el buscador del propio perfil. Devuelve {url: texto} o None si no hay buscador."""
    caja = page.locator(SELECTOR_BUSCADOR_PERFIL).first
    try:
        caja.wait_for(state="visible", timeout=6000)
    except PWTimeout:
        return None
    try:
        caja.click()
        caja.fill(consulta)
        caja.press("Enter")
    except Exception:
        return None
    esperar_carga(page)
    pausa(1.5, 2.5)
    if "/user/" not in page.url:
        print(f"   ! la página salió del perfil ({page.url}); se ignora esta búsqueda")
        return {}
    return scroll_y_recoger(page, MAX_ANUNCIOS_POR_PERFIL, paciencia=PACIENCIA_PERFIL)


def buscar_coincidencias_en_perfil(page, perfil: str, consultas: list, url_item: str) -> dict:
    """Devuelve {consulta: [(url, texto), ...]} con lo que el vendedor tiene."""
    encontrados = {}
    todos_cache = None  # respaldo si no se encuentra el buscador

    for n, consulta in enumerate(consultas):
        if n == 0:
            page.goto(perfil, wait_until="domcontentloaded")
        else:
            page.goto(perfil, wait_until="domcontentloaded")  # perfil limpio para cada búsqueda
        esperar_carga(page)
        pausa(1.0, 2.0)

        resultados = buscar_en_perfil(page, consulta)
        if resultados is None:
            print("   · no se encontró el buscador del perfil; se recorre el perfil completo")
            guardar_debug(page, f"buscador_{n}")
            if todos_cache is None:
                todos_cache = scroll_y_recoger(page, MAX_ANUNCIOS_POR_PERFIL, paciencia=PACIENCIA_PERFIL)
            resultados = todos_cache
            filtrar = True
        else:
            filtrar = FILTRAR_TITULO_EN_PERFIL

        resultados = {u: t for u, t in resultados.items() if u != url_item}
        if filtrar:
            hits = [(u, t) for u, t in resultados.items() if coincide(t, consulta)]
        else:
            hits = list(resultados.items())

        print(f"   · '{consulta}': {len(hits)} coincidencia(s)")
        if hits:
            encontrados[consulta] = hits
        pausa(1.0, 2.0)

    return encontrados


# --------------------------------- Main ---------------------------------

def main():
    consultas_extra = [c for c in (BUSQUEDA_2, BUSQUEDA_3) if c.strip()]
    if not consultas_extra:
        raise SystemExit("Define al menos BUSQUEDA_2.")

    nuevo = not Path(ARCHIVO_CSV).exists()
    csv_file = open(ARCHIVO_CSV, "a", newline="", encoding="utf-8-sig")
    writer = csv.writer(csv_file, delimiter=";")
    if nuevo:
        writer.writerow(["tipo_pack", "vendedor", "valoraciones", "anuncio_principal", "otros_anuncios"])

    vendedores_vistos = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=HEADLESS)
        context = browser.new_context(locale="es-ES", viewport={"width": 1280, "height": 900})
        page = context.new_page()

        # --- 1. Búsqueda principal ---
        page.goto(url_busqueda(), wait_until="domcontentloaded")
        if not HEADLESS:
            input("Acepta las cookies en el navegador y pulsa Enter aquí para continuar... ")
        pausa(1, 2)
        resultados = scroll_y_recoger(page, MAX_ANUNCIOS_PRINCIPAL, solo_envio=SOLO_CON_ENVIO)
        # Wallapop ya filtra por BUSQUEDA_PRINCIPAL; no se aplica un filtro extra de título
        lista = list(resultados.items())[:MAX_ANUNCIOS_PRINCIPAL]
        print(f"\nAnuncios principales a revisar: {len(lista)}\n")

        # --- 2. Revisar cada anuncio ---
        for i, (url_item, texto) in enumerate(lista, 1):
            print(f"[{i}/{len(lista)}] {texto[:70]}")
            try:
                perfil, valoraciones = analizar_ficha(page, url_item, i)

                # Filtro por valoraciones (se decide en la ficha, sin entrar al perfil)
                if valoraciones is None:
                    print("   · valoraciones no detectadas")
                    if DESCARTAR_SI_DESCONOCIDO:
                        continue
                elif valoraciones < MIN_VALORACIONES:
                    print(f"   · descartado: {valoraciones} valoración(es)")
                    if perfil:
                        vendedores_vistos.add(perfil)
                    continue
                else:
                    print(f"   · {valoraciones} valoraciones")

                if not perfil:
                    print("   · no se encontró vendedor")
                    continue
                if perfil in vendedores_vistos:
                    print("   · vendedor ya revisado")
                    continue
                vendedores_vistos.add(perfil)
                pausa()

                # --- 3. Buscar dentro del perfil ---
                encontrados = buscar_coincidencias_en_perfil(page, perfil, consultas_extra, url_item)

                if encontrados:
                    es_de_3 = len(consultas_extra) == 2 and len(encontrados) == 2
                    tipo = "PACK DE 3" if es_de_3 else "PACK DE 2"
                    print(f"   ★ {tipo} -> {perfil}")
                    detalle = []
                    for consulta, hits in encontrados.items():
                        for u, t in hits:
                            print(f"       [{consulta}] {t[:60]}  {u}")
                            detalle.append(f"{t[:80]} | {u}")
                    writer.writerow([
                        tipo, perfil, valoraciones if valoraciones is not None else "?",
                        f"{texto[:80]} | {url_item}", " || ".join(detalle),
                    ])
                    csv_file.flush()
                pausa()

            except Exception as e:
                print(f"   ! error: {e}")
                pausa(3, 5)

        browser.close()
    csv_file.close()
    print(f"\nTerminado. Resultados en {ARCHIVO_CSV}")


if __name__ == "__main__":
    main()