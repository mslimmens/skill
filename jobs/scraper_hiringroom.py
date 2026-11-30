import csv
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse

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
            key = normalizar_url(link_raw)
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


def ejecutar_scraping() -> None:
    marcas = cargar_marcas(MARCAS_CSV)
    base = cargar_base_existente(BASE_CSV)
    hoy = datetime.now().strftime("%Y-%m-%d")
    nuevos_total = 0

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
                    print(f"[INFO] Revisando {marca}: {board_url}")

                    try:
                        page.goto(board_url, wait_until="networkidle", timeout=30000)
                        page.wait_for_timeout(1500)
                        board_html = page.content()
                    except Exception as exc:
                        print(f"[ERROR] No se pudo cargar el tablero de {marca}: {exc}")
                        continue

                    vacantes = extraer_links_vacantes(board_html, board_url)
                    print(f"[INFO] {len(vacantes)} enlaces detectados en {marca}")

                    nuevos_marca = 0
                    for titulo_tentativo, job_url in vacantes:
                        # Si ya está en la base, no se toca (conserva 'postulado' y fecha original)
                        if job_url in base:
                            continue

                        try:
                            page.goto(job_url, wait_until="networkidle", timeout=30000)
                            page.wait_for_timeout(1000)
                            job_html = page.content()
                            detalle = parsear_detalle_vacante(job_html, titulo_tentativo)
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
    ejecutar_scraping()