import argparse
import csv
import json
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

SCRIPT_DIR = Path(__file__).resolve().parent
MARCAS_CSV = SCRIPT_DIR / "marcas.csv"
BASE_CSV = SCRIPT_DIR / "empleos_base.csv"

BASE_COLUMNS = [
    "marca",
    "puesto",
    "ubicacion",
    "modalidad",
    "descripcion",
    "link",
    "postulado",
    "no_me_interesa",
    "fecha_deteccion",
]


def normalizar_url(url: str) -> str:
    """Elimina parámetros de tracking y fragmentos para evitar duplicados."""
    parsed = urlparse(url.strip())
    limpia = parsed._replace(query="", fragment="")
    return urlunparse(limpia).rstrip("/")


def asegurar_marcas_csv(ruta: Path) -> None:
    if not ruta.exists():
        with ruta.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["marca", "link"])
            writer.writeheader()
            writer.writerow({"marca": "LA NACION", "link": "https://lanacion.hiringroom.com/jobs"})
            writer.writerow({"marca": "Grupo Corven", "link": "https://grupocorven.hiringroom.com/jobs"})


def cargar_marcas(ruta: Path) -> list[dict[str, str]]:
    asegurar_marcas_csv(ruta)
    marcas = []
    with ruta.open("r", newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            marca = (row.get("marca") or "").strip()
            link = (row.get("link") or "").strip()
            if marca and link:
                marcas.append({"marca": marca, "link": link})
    return marcas


def filtrar_marcas(
    marcas: list[dict[str, str]],
    seleccionadas: list[str] | None,
) -> list[dict[str, str]]:
    if seleccionadas is None:
        return marcas
    if not isinstance(seleccionadas, list) or any(
        not isinstance(marca, str) for marca in seleccionadas
    ):
        raise ValueError("La selección de empresas debe contener solo nombres")
    if not seleccionadas:
        return marcas

    seleccion = {marca.strip().casefold() for marca in seleccionadas}
    disponibles = {item["marca"].casefold() for item in marcas}
    desconocidas = seleccion - disponibles
    if desconocidas:
        raise ValueError(f"Empresas no registradas: {', '.join(sorted(desconocidas))}")
    return [item for item in marcas if item["marca"].casefold() in seleccion]


def cargar_base_existente(ruta: Path) -> dict[str, dict[str, str]]:
    """Devuelve un diccionario indexado por link normalizado."""
    if not ruta.exists():
        return {}
    registros: dict[str, dict[str, str]] = {}
    with ruta.open("r", newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            link_raw = (row.get("link") or "").strip()
            if not link_raw:
                continue
            key = normalizar_url_empleo(link_raw)
            registros[key] = {col: (row.get(col) or "").strip() for col in BASE_COLUMNS}
            registros[key]["link"] = key
            if registros[key]["postulado"] not in {"si", "no"}:
                registros[key]["postulado"] = "no"
            if registros[key]["no_me_interesa"] not in {"si", "no"}:
                registros[key]["no_me_interesa"] = "no"
    return registros


def guardar_base(ruta: Path, registros: dict[str, dict[str, str]]) -> None:
    with ruta.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=BASE_COLUMNS)
        writer.writeheader()
        for row in registros.values():
            writer.writerow({col: row.get(col, "") for col in BASE_COLUMNS})


def extraer_links_vacantes(html: str, base_url: str) -> list[tuple[str, str]]:
    """Extrae (titulo_tentativo, url_absoluta) de los enlaces de vacantes en el tablero."""
    soup = BeautifulSoup(html, "html.parser")
    encontrados: list[tuple[str, str]] = []
    vistos: set[str] = set()
    host_base = (urlparse(base_url).hostname or "").lower()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        full_url = normalizar_url(urljoin(base_url, href))
        parsed = urlparse(full_url)
        host = (parsed.hostname or "").lower()
        path = parsed.path.lower()

        # Filtra enlaces internos de vacantes evitando el listado principal o filtros
        if host != "hiringroom.com" and not host.endswith(".hiringroom.com"):
            continue
        if host_base and host != host_base:
            continue
        if path.rstrip("/") in {"", "/jobs", "/portal/jobs"} or "/filtro" in path:
            continue
        if any(seg in path for seg in ["/job/", "/jobs/", "/vacante", "/vacantes", "/empleo", "/empleos", "/postulacion"]):
            if full_url not in vistos:
                vistos.add(full_url)
                titulo = " ".join(a.get_text(" ", strip=True).split())
                encontrados.append((titulo, full_url))

    return encontrados


def parsear_detalle_vacante(html: str, titulo_fallback: str) -> dict[str, str]:
    """Obtiene puesto, metadatos visibles y descripción completa de la página de la vacante."""
    soup = BeautifulSoup(html, "html.parser")

    # Elimina scripts, estilos y navegación común para limpiar el texto
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]):
        tag.decompose()

    h1 = soup.find("h1")
    puesto = " ".join(h1.get_text(" ", strip=True).split()) if h1 else titulo_fallback

    main = soup.find("main") or soup.body or soup
    lineas = [
        " ".join(line.split())
        for line in main.get_text("\n", strip=True).splitlines()
        if line.strip()
    ]

    # Intenta detectar ubicación o modalidad si aparecen en líneas cortas
    ubicacion = ""
    modalidad = ""
    for line in lineas[:15]:
        low = line.lower()
        if not modalidad and any(m in low for m in ["híbrido", "hibrido", "presencial", "remoto"]):
            modalidad = line
        elif not ubicacion and ("argentina" in low or "," in line) and len(line) < 90:
            ubicacion = line

    # Une la descripción compactando saltos excesivos
    descripcion = " | ".join(lineas)
    # Limita longitud si una página trae demasiado ruido (ajustable según necesidad)
    descripcion = descripcion[:4000]

    return {
        "puesto": puesto or "Sin título",
        "ubicacion": ubicacion,
        "modalidad": modalidad,
        "descripcion": descripcion,
    }


def extraer_links_vacantes_generico(html: str, base_url: str) -> list[tuple[str, str]]:
    """Busca enlaces de empleo en portales no soportados por un adaptador específico."""
    soup = BeautifulSoup(html, "html.parser")
    encontrados: list[tuple[str, str]] = []
    vistos: set[str] = set()
    host_base = (urlparse(base_url).hostname or "").lower()
    rutas_listado = {
        "/career", "/careers", "/empleo", "/empleos", "/job", "/jobs",
        "/vacante", "/vacantes", "/positions", "/openings", "/search",
    }
    indicadores = (
        "job", "career", "vacan", "emple", "position", "opening",
        "trabajo", "oportunidad", "apply", "postul", "oferta",
    )

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        full_url = normalizar_url_generica(urljoin(base_url, href))
        parsed = urlparse(full_url)
        if (parsed.hostname or "").lower() != host_base:
            continue

        path = parsed.path.lower().rstrip("/") or "/"
        parametros = {key.lower() for key, _ in parse_qsl(parsed.query)}
        query_identifica_puesto = any(
            indicador in parametro
            for parametro in parametros
            for indicador in ("job", "vacan", "emple", "position", "opening", "posting")
        )
        texto = " ".join(a.get_text(" ", strip=True).split())
        if (path in rutas_listado and not query_identifica_puesto) or not path.strip("/"):
            continue
        if not any(
            indicador in path or indicador in texto.lower() or indicador in parsed.query.lower()
            for indicador in indicadores
        ):
            continue
        if full_url not in vistos:
            vistos.add(full_url)
            encontrados.append((texto, full_url))

    return encontrados


def extraer_links_vacantes_pandape(html: str, base_url: str) -> list[tuple[str, str]]:
    """Obtiene las publicaciones Pandapé enlazadas como /Detail/<id>."""
    soup = BeautifulSoup(html, "html.parser")
    encontrados: list[tuple[str, str]] = []
    vistos: set[str] = set()
    host_base = (urlparse(base_url).hostname or "").lower()

    for enlace in soup.find_all("a", href=True):
        href = enlace["href"].strip()
        full_url = normalizar_url_generica(urljoin(base_url, href))
        parsed = urlparse(full_url)
        if (parsed.hostname or "").lower() != host_base:
            continue
        if not re.fullmatch(r"/detail/\d+", parsed.path.rstrip("/"), re.IGNORECASE):
            continue
        if full_url in vistos:
            continue

        titulo = enlace.find(["h1", "h2", "h3", "h4"])
        titulo_texto = " ".join(
            (titulo or enlace).get_text(" ", strip=True).split()
        )
        vistos.add(full_url)
        encontrados.append((titulo_texto, full_url))

    return encontrados


def parsear_detalle_pandape(html: str, titulo_fallback: str) -> dict[str, str]:
    """Lee título, ubicación, modalidad y descripción de una publicación Pandapé."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]):
        tag.decompose()

    main = soup.find("main") or soup.body or soup
    h1 = main.find("h1")
    puesto = " ".join(h1.get_text(" ", strip=True).split()) if h1 else titulo_fallback
    lineas = [
        " ".join(line.split())
        for line in main.get_text("\n", strip=True).splitlines()
        if line.strip()
    ]

    ubicacion = ""
    modalidad = ""
    despues_del_titulo = False
    for linea in lineas:
        if h1 and linea == puesto:
            despues_del_titulo = True
            continue
        low = linea.lower()
        if any(m in low for m in ["híbrid", "hibrid", "presencial", "remot", "hybrid", "remote"]):
            if not modalidad:
                modalidad = linea
            continue
        if re.search(r"\b\d+\s+(puesto|puestos|position|positions)\b", low):
            continue
        if any(term in low for term in ["contrato ", "jornada ", "full day", "part time"]):
            continue
        if despues_del_titulo and not ubicacion and len(linea) < 100:
            ubicacion = linea

    return {
        "puesto": puesto or "Sin título",
        "ubicacion": ubicacion,
        "modalidad": modalidad,
        "descripcion": " | ".join(lineas)[:4000],
    }


def extraer_valor_etiquetado(lineas: list[str], etiqueta: str) -> str:
    etiqueta_normalizada = etiqueta.casefold()
    for indice, linea in enumerate(lineas):
        if linea.casefold().startswith(etiqueta_normalizada):
            restante = linea[len(etiqueta):].strip().lstrip(":").strip()
            if restante:
                return restante
            if indice + 1 < len(lineas):
                return lineas[indice + 1].strip().lstrip(":").strip()
    return ""


def parsear_detalle_dia(html: str, titulo_fallback: str) -> dict[str, str]:
    detalle = parsear_detalle_generico(html, titulo_fallback)
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]):
        tag.decompose()
    main = soup.find("main") or soup.body or soup
    lineas = [
        " ".join(line.split())
        for line in main.get_text("\n", strip=True).splitlines()
        if line.strip()
    ]
    detalle["ubicacion"] = (
        extraer_valor_etiquetado(lineas, "Ubicación") or detalle["ubicacion"]
    )
    detalle["modalidad"] = (
        extraer_valor_etiquetado(lineas, "Estado remoto") or detalle["modalidad"]
    )
    return detalle


def parsear_detalle_ypf(html: str, titulo_fallback: str) -> dict[str, str]:
    detalle = parsear_detalle_generico(html, titulo_fallback)
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]):
        tag.decompose()
    main = soup.find("main") or soup.body or soup
    lineas = [
        " ".join(line.split())
        for line in main.get_text("\n", strip=True).splitlines()
        if line.strip()
    ]
    detalle["ubicacion"] = (
        extraer_valor_etiquetado(lineas, "Lugar de trabajo")
        or detalle["ubicacion"]
    )
    detalle["modalidad"] = (
        extraer_valor_etiquetado(lineas, "Modalidad") or detalle["modalidad"]
    )
    return detalle


def parsear_detalle_generico(html: str, titulo_fallback: str) -> dict[str, str]:
    """Extrae datos visibles con selectores comunes de páginas de empleo."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]):
        tag.decompose()

    h1 = soup.find("h1")
    titulo = " ".join(h1.get_text(" ", strip=True).split()) if h1 else ""
    if not titulo and titulo_fallback:
        titulo = titulo_fallback
    elif not titulo and soup.title:
        titulo = " ".join(soup.title.get_text(" ", strip=True).split())

    main = soup.find("main") or soup.body or soup
    lineas = [
        " ".join(line.split())
        for line in main.get_text("\n", strip=True).splitlines()
        if line.strip()
    ]

    ubicacion = ""
    modalidad = ""
    for elemento in soup.select('[itemprop="jobLocation"], [class*="location"], [class*="ubicacion"]'):
        ubicacion = " ".join(elemento.get_text(" ", strip=True).split())
        if ubicacion:
            break
    for linea in lineas[:20]:
        low = linea.lower()
        if not modalidad and any(m in low for m in ["híbr", "hibr", "presencial", "remoto", "hybrid", "remote"]):
            modalidad = linea
        if not ubicacion and ("argentina" in low or "," in linea) and len(linea) < 90:
            ubicacion = linea

    descripcion = " | ".join(lineas)[:4000]
    return {
        "puesto": titulo or titulo_fallback or "Sin título",
        "ubicacion": ubicacion,
        "modalidad": modalidad,
        "descripcion": descripcion,
    }


def extraer_links_vacantes_loginter(html: str, base_url: str) -> list[tuple[str, str]]:
    """Extrae las búsquedas que Loginter publica directamente en su página Wix."""
    soup = BeautifulSoup(html, "html.parser")
    encontrados: list[tuple[str, str]] = []
    vistos: set[str] = set()

    for h2 in soup.find_all("h2"):
        titulo = " ".join(h2.get_text(" ", strip=True).split())
        if not titulo or titulo in vistos:
            continue
        vistos.add(titulo)
        titulo_ascii = unicodedata.normalize("NFKD", titulo).encode("ascii", "ignore").decode("ascii")
        slug = re.sub(r"[^a-z0-9]+", "-", titulo_ascii.casefold()).strip("-")
        encontrados.append((titulo, f"{base_url.rstrip('/')}?puesto={slug}"))

    return encontrados


def parsear_detalle_loginter(html: str, titulo_fallback: str) -> dict[str, str]:
    """Aisla la descripción de una búsqueda dentro del listado completo de Loginter."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]):
        tag.decompose()

    titulos = [
        " ".join(h2.get_text(" ", strip=True).split())
        for h2 in soup.find_all("h2")
    ]
    if titulo_fallback not in titulos:
        return parsear_detalle_generico(html, titulo_fallback)

    main = soup.find("main") or soup.body or soup
    lineas = [
        " ".join(line.split())
        for line in main.get_text("\n", strip=True).splitlines()
        if line.strip()
    ]
    indice = next((i for i, linea in enumerate(lineas) if linea == titulo_fallback), -1)
    if indice < 0:
        return parsear_detalle_generico(html, titulo_fallback)

    indice_fin = len(lineas)
    for titulo in titulos:
        if titulo == titulo_fallback:
            continue
        try:
            indice_titulo = lineas.index(titulo, indice + 1)
            indice_fin = min(indice_fin, indice_titulo)
        except ValueError:
            pass

    ubicacion = ""
    for linea in reversed(lineas[max(0, indice - 5):indice]):
        if 1 < len(linea) < 90:
            ubicacion = linea
            break

    descripcion = " | ".join(lineas[indice:indice_fin])[:4000]
    return {
        "puesto": titulo_fallback,
        "ubicacion": ubicacion,
        "modalidad": "Presencial" if "presencial" in descripcion.lower() else "",
        "descripcion": descripcion,
    }


def tipo_portal(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host == "hiringroom.com" or host.endswith(".hiringroom.com"):
        return "hiringroom"
    if host == "www.loginter.com.ar" or host == "loginter.com.ar":
        return "loginter"
    if host.endswith(".pandape.computrabajo.com"):
        return "pandape"
    if host == "empleos.supermercadosdia.com.ar":
        return "dia"
    if host == "oportunidades.ypf.com":
        return "ypf"
    if host == "career4.successfactors.com":
        return "successfactors"
    if host.endswith(".myworkdayjobs.com"):
        return "workday"
    return "generico"


def normalizar_url_generica(url: str) -> str:
    """Conserva parámetros funcionales de portales que identifican la vacante por query."""
    parsed = urlparse(url.strip())
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_")
        and key.lower() not in {"fbclid", "gclid", "msclkid"}
    ]
    limpia = parsed._replace(
        path=parsed.path.rstrip("/") or "/",
        query=urlencode(query, doseq=True),
        fragment="",
    )
    return urlunparse(limpia)


def normalizar_url_empleo(url: str) -> str:
    if tipo_portal(url) == "hiringroom":
        return normalizar_url(url)
    return normalizar_url_generica(url)


ADAPTADORES = {
    "hiringroom": (extraer_links_vacantes, parsear_detalle_vacante),
    "pandape": (extraer_links_vacantes_pandape, parsear_detalle_pandape),
    "dia": (extraer_links_vacantes_generico, parsear_detalle_dia),
    "ypf": (extraer_links_vacantes_generico, parsear_detalle_ypf),
    "loginter": (extraer_links_vacantes_loginter, parsear_detalle_loginter),
    "successfactors": (extraer_links_vacantes_generico, parsear_detalle_generico),
    "workday": (extraer_links_vacantes_generico, parsear_detalle_generico),
    "generico": (extraer_links_vacantes_generico, parsear_detalle_generico),
}


def ejecutar_scraping(marcas_seleccionadas: list[str] | None = None) -> None:
    marcas = filtrar_marcas(cargar_marcas(MARCAS_CSV), marcas_seleccionadas)
    base = cargar_base_existente(BASE_CSV)
    hoy = datetime.now().strftime("%Y-%m-%d")
    nuevos_total = 0
    print(f"[INFO] Empresas a consultar: {len(marcas)}")

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            )
            page = context.new_page()

            try:
                for item in marcas:
                    marca = item["marca"]
                    board_url = item["link"]
                    tipo = tipo_portal(board_url)
                    extraer_links, parsear_detalle = ADAPTADORES[tipo]
                    print(f"[INFO] Revisando {marca} ({tipo}): {board_url}")

                    try:
                        espera = "domcontentloaded" if tipo in {"generico", "loginter"} else "networkidle"
                        respuesta = page.goto(board_url, wait_until=espera, timeout=30000)
                        page.wait_for_timeout(1500)
                        if tipo != "hiringroom" and respuesta and respuesta.status in {401, 403, 429}:
                            print(f"[WARN] Acceso denegado o limitado para {marca} (HTTP {respuesta.status}); se omite.")
                            continue
                        board_html = page.content()
                    except Exception as exc:
                        print(f"[ERROR] No se pudo cargar el tablero de {marca}: {exc}")
                        continue

                    vacantes = extraer_links(board_html, board_url)
                    if not vacantes and tipo == "successfactors":
                        texto_tablero = BeautifulSoup(board_html, "html.parser").get_text(" ", strip=True).lower()
                        if "javascript is turned off" in texto_tablero:
                            print(f"[WARN] {marca} requiere contenido JavaScript que no se pudo cargar; se omite.")
                        else:
                            print(f"[WARN] No se detectaron vacantes en {marca}; revisar acceso o estructura del portal.")
                    else:
                        print(f"[INFO] {len(vacantes)} enlaces detectados en {marca}")

                    nuevos_marca = 0
                    for titulo_tentativo, job_url in vacantes:
                        # Si ya está en la base, no se toca (conserva 'postulado' y fecha original)
                        if job_url in base:
                            continue

                        try:
                            espera = "domcontentloaded" if tipo in {"generico", "loginter"} else "networkidle"
                            respuesta = page.goto(job_url, wait_until=espera, timeout=30000)
                            page.wait_for_timeout(1000)
                            if tipo != "hiringroom" and respuesta and respuesta.status in {401, 403, 429}:
                                print(f"[WARN] Acceso denegado o limitado para leer {job_url} (HTTP {respuesta.status}); se conserva el título del listado.")
                                detalle = {
                                    "puesto": titulo_tentativo or "Sin título",
                                    "ubicacion": "",
                                    "modalidad": "",
                                    "descripcion": "",
                                }
                            else:
                                job_html = page.content()
                                detalle = parsear_detalle(job_html, titulo_tentativo)
                        except Exception as exc:
                            print(f"[WARN] Error leyendo detalle {job_url}: {exc}")
                            detalle = {
                                "puesto": titulo_tentativo or "Sin título",
                                "ubicacion": "",
                                "modalidad": "",
                                "descripcion": "",
                            }

                        base[job_url] = {
                            "marca": marca,
                            "puesto": detalle["puesto"],
                            "ubicacion": detalle["ubicacion"],
                            "modalidad": detalle["modalidad"],
                            "descripcion": detalle["descripcion"],
                            "link": job_url,
                            "postulado": "no",
                            "no_me_interesa": "no",
                            "fecha_deteccion": hoy,
                        }
                        nuevos_marca += 1
                        nuevos_total += 1
                        time.sleep(0.5)

                    print(f"[OK] {marca}: {nuevos_marca} vacantes nuevas agregadas.")
            finally:
                context.close()
                browser.close()
    except Exception as exc:
        print(f"[ERROR] No se pudo iniciar el navegador: {exc}")
        raise

    guardar_base(BASE_CSV, base)
    print(f"[FIN] Proceso terminado. Nuevas vacantes agregadas: {nuevos_total}. Total en base: {len(base)}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--marcas-json", help="Lista JSON de empresas a consultar; por defecto, todas")
    argumentos = parser.parse_args()
    marcas_seleccionadas = None
    if argumentos.marcas_json:
        try:
            marcas_seleccionadas = json.loads(argumentos.marcas_json)
        except json.JSONDecodeError as exc:
            parser.error(f"--marcas-json no contiene JSON válido: {exc}")
        if not isinstance(marcas_seleccionadas, list) or any(
            not isinstance(marca, str) for marca in marcas_seleccionadas
        ):
            parser.error("--marcas-json debe ser una lista JSON de nombres")
    ejecutar_scraping(marcas_seleccionadas)