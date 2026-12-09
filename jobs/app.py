import csv
import json
import subprocess
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse


SCRIPT_DIR = Path(__file__).resolve().parent
CSV_PATH = SCRIPT_DIR / "empleos_base.csv"
MARCAS_PATH = SCRIPT_DIR / "marcas.csv"
COLUMNS = [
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
CSV_LOCK = threading.RLock()
SCRAPER_LOCK = threading.Lock()
SCRAPER_STATE = {
    "status": "idle",
    "started_at": None,
    "finished_at": None,
    "return_code": None,
    "output": [],
}


def cargar_empleos():
    if not CSV_PATH.exists():
        return []

    with CSV_LOCK:
        with CSV_PATH.open("r", newline="", encoding="utf-8") as archivo:
            filas = list(csv.DictReader(archivo))

    empleos = []
    for indice, fila in enumerate(filas):
        empleos.append({
            "id": indice,
            "marca": (fila.get("marca") or "").strip(),
            "puesto": (fila.get("puesto") or "").strip(),
            "ubicacion": (fila.get("ubicacion") or "").strip(),
            "modalidad": (fila.get("modalidad") or "").strip(),
            "descripcion": (fila.get("descripcion") or "").strip(),
            "link": (fila.get("link") or "").strip(),
            "postulado": "si" if (fila.get("postulado") or "").strip().lower() == "si" else "no",
            "no_me_interesa": "si" if (fila.get("no_me_interesa") or "").strip().lower() == "si" else "no",
            "fecha_deteccion": (fila.get("fecha_deteccion") or "").strip(),
        })
    return empleos


def actualizar_postulado(indice, valor):
    actualizar_estado_empleo(indice, "postulado", valor)


def actualizar_estado_empleo(indice, campo, valor):
    if campo not in {"postulado", "no_me_interesa"}:
        raise ValueError("Estado de empleo inválido")
    if valor not in {"si", "no"}:
        raise ValueError("El valor debe ser 'si' o 'no'")
    actualizar_campos_empleo(indice, {campo: valor})


def actualizar_estado_general(indice, estado):
    estados = {
        "pendiente": {"postulado": "no", "no_me_interesa": "no"},
        "postulado": {"postulado": "si", "no_me_interesa": "no"},
        "no_me_interesa": {"postulado": "no", "no_me_interesa": "si"},
    }
    if estado not in estados:
        raise ValueError("Estado inválido")
    actualizar_campos_empleo(indice, estados[estado])


def actualizar_campos_empleo(indice, cambios):
    with CSV_LOCK:
        with CSV_PATH.open("r", newline="", encoding="utf-8") as archivo:
            filas = list(csv.DictReader(archivo))

        if indice < 0 or indice >= len(filas):
            raise LookupError("El empleo no existe")

        for fila in filas:
            fila.setdefault("postulado", "no")
            fila.setdefault("no_me_interesa", "no")
        filas[indice].update(cambios)

        with CSV_PATH.open("w", newline="", encoding="utf-8") as archivo:
            escritor = csv.DictWriter(archivo, fieldnames=COLUMNS)
            escritor.writeheader()
            escritor.writerows(filas)


def cargar_marcas():
    if not MARCAS_PATH.exists():
        return []

    with CSV_LOCK:
        with MARCAS_PATH.open("r", newline="", encoding="utf-8") as archivo:
            filas = list(csv.DictReader(archivo))

    return [
        {
            "marca": (fila.get("marca") or "").strip(),
            "link": (fila.get("link") or "").strip(),
        }
        for fila in filas
        if (fila.get("marca") or "").strip() and (fila.get("link") or "").strip()
    ]


def agregar_marca(marca, link):
    marca = (marca or "").strip()
    link = (link or "").strip()

    if not marca:
        raise ValueError("Ingresá el nombre de la empresa")
    parsed = urlparse(link)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Ingresá un link válido que comience con http:// o https://")

    with CSV_LOCK:
        filas = cargar_marcas()
        for fila in filas:
            if fila["marca"].casefold() == marca.casefold():
                raise ValueError("Esta empresa ya está registrada")
            if fila["link"].rstrip("/") == link.rstrip("/"):
                raise ValueError("Este link ya está registrado")

        contenido = MARCAS_PATH.read_bytes() if MARCAS_PATH.exists() else b""
        with MARCAS_PATH.open("a", newline="", encoding="utf-8") as archivo:
            escritor = csv.DictWriter(archivo, fieldnames=["marca", "link"])
            if contenido and not contenido.endswith((b"\n", b"\r")):
                archivo.write("\n")
            if not contenido:
                escritor.writeheader()
            escritor.writerow({"marca": marca, "link": link})


def ejecutar_scraper(marcas=None):
    try:
        comando = [sys.executable, "-u", str(SCRIPT_DIR / "scraper_hiringroom.py")]
        if marcas:
            comando.extend(["--marcas-json", json.dumps(marcas, ensure_ascii=False)])
        proceso = subprocess.Popen(
            comando,
            cwd=SCRIPT_DIR,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        if proceso.stdout is None:
            raise RuntimeError("No se pudo leer la salida del scraper")

        for linea in proceso.stdout:
            with SCRAPER_LOCK:
                SCRAPER_STATE["output"].append(linea.rstrip())
                SCRAPER_STATE["output"] = SCRAPER_STATE["output"][-500:]
        codigo = proceso.wait()
        with SCRAPER_LOCK:
            SCRAPER_STATE["return_code"] = codigo
            SCRAPER_STATE["status"] = "completed" if codigo == 0 else "error"
    except (OSError, RuntimeError) as exc:
        with SCRAPER_LOCK:
            SCRAPER_STATE["output"].append(f"[ERROR] No se pudo ejecutar el scraper: {exc}")
            SCRAPER_STATE["status"] = "error"
    finally:
        with SCRAPER_LOCK:
            SCRAPER_STATE["finished_at"] = datetime.now().isoformat(timespec="seconds")


def validar_marcas_scraper(marcas):
    if marcas is None:
        return []
    if not isinstance(marcas, list) or any(not isinstance(marca, str) for marca in marcas):
        raise ValueError("La selección de empresas debe ser una lista de nombres")

    disponibles = {
        fila["marca"].casefold(): fila["marca"]
        for fila in cargar_marcas()
    }
    seleccionadas = []
    for marca in marcas:
        nombre = marca.strip()
        if not nombre or nombre.casefold() not in disponibles:
            raise ValueError(f"La empresa seleccionada no está registrada: {marca}")
        canonica = disponibles[nombre.casefold()]
        if canonica not in seleccionadas:
            seleccionadas.append(canonica)
    return seleccionadas


def iniciar_scraper(marcas=None):
    marcas = validar_marcas_scraper(marcas)
    with SCRAPER_LOCK:
        if SCRAPER_STATE["status"] == "running":
            return False
        detalle = ", ".join(marcas) if marcas else "todas las empresas"
        SCRAPER_STATE.update({
            "status": "running",
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "finished_at": None,
            "return_code": None,
            "output": [f"[INFO] Iniciando actualización para {detalle}..."],
        })
        threading.Thread(target=ejecutar_scraper, args=(marcas,), daemon=True).start()
        return True


def obtener_estado_scraper():
    with SCRAPER_LOCK:
        return {**SCRAPER_STATE, "output": list(SCRAPER_STATE["output"])}


class EmpleosHandler(BaseHTTPRequestHandler):
    def enviar_json(self, estado, datos):
        cuerpo = json.dumps(datos, ensure_ascii=False).encode("utf-8")
        self.send_response(estado)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        ruta = urlparse(self.path).path
        if ruta == "/":
            index = SCRIPT_DIR / "index.html"
            if not index.exists():
                self.send_error(404, "No existe index.html")
                return
            cuerpo = index.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)
            return

        if ruta == "/api/empleos":
            self.enviar_json(200, {"empleos": cargar_empleos()})
            return

        if ruta == "/api/marcas":
            self.enviar_json(200, {"marcas": cargar_marcas()})
            return

        if ruta == "/api/scraper":
            self.enviar_json(200, obtener_estado_scraper())
            return

        self.send_error(404)

    def do_POST(self):
        ruta = urlparse(self.path).path
        try:
            longitud = int(self.headers.get("Content-Length", "0"))
            datos = json.loads(self.rfile.read(longitud).decode("utf-8"))
        except json.JSONDecodeError:
            self.enviar_json(400, {"error": "JSON inválido"})
            return

        if ruta == "/api/scraper":
            try:
                iniciado = iniciar_scraper(datos.get("marcas"))
            except ValueError as exc:
                self.enviar_json(400, {"error": str(exc)})
                return
            if not iniciado:
                self.enviar_json(409, {"error": "El scraper ya está ejecutándose"})
                return
            self.enviar_json(202, obtener_estado_scraper())
            return

        if ruta == "/api/marcas":
            try:
                agregar_marca(datos.get("marca"), datos.get("link"))
                self.enviar_json(200, {"ok": True})
            except (ValueError, LookupError) as exc:
                self.enviar_json(400, {"error": str(exc)})
            except PermissionError:
                self.enviar_json(409, {
                    "error": "El CSV está bloqueado por otro programa. Cerralo en Excel o en el editor y reintentá."
                })
            except OSError as exc:
                self.enviar_json(500, {"error": f"No se pudo guardar el CSV: {exc}"})
            return

        prefijo = "/api/empleos/"
        if not ruta.startswith(prefijo):
            self.send_error(404)
            return

        if obtener_estado_scraper()["status"] == "running":
            self.enviar_json(409, {"error": "Esperá a que termine la actualización para cambiar el estado"})
            return

        partes = ruta[len(prefijo):].split("/")
        if len(partes) != 2 or partes[1] not in {"postulado", "interes", "estado"}:
            self.send_error(404)
            return

        id_texto = unquote(partes[0])
        try:
            indice = int(id_texto)
        except ValueError:
            self.enviar_json(400, {"error": "ID inválido"})
            return

        try:
            if partes[1] == "estado":
                actualizar_estado_general(indice, datos.get("estado"))
                self.enviar_json(200, {"ok": True, "estado": datos["estado"]})
                return

            campo = "postulado" if partes[1] == "postulado" else "no_me_interesa"
            actualizar_estado_empleo(indice, campo, datos.get(campo))
            self.enviar_json(200, {"ok": True, campo: datos[campo]})
        except (ValueError, LookupError) as exc:
            self.enviar_json(400, {"error": str(exc)})
        except PermissionError:
            self.enviar_json(409, {
                "error": "El CSV está bloqueado por otro programa. Cerralo en Excel o en el editor y reintentá."
            })
        except OSError as exc:
            self.enviar_json(500, {"error": f"No se pudo guardar el CSV: {exc}"})
        except json.JSONDecodeError:
            self.enviar_json(400, {"error": "JSON inválido"})

    def log_message(self, formato, *args):
        print(f"[SERVER] {formato % args}")


if __name__ == "__main__":
    servidor = ThreadingHTTPServer(("127.0.0.1", 8000), EmpleosHandler)
    print("Abri http://127.0.0.1:8000")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
    finally:
        servidor.server_close()
