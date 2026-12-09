# Gestor de empleos

## Preparación inicial

Desde PowerShell, en la carpeta raíz del proyecto:

```powershell
cd C:\Users\Usuario\Documents\GitHub\skill
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium
```

La instalación de Chromium se hace una sola vez. Si PowerShell bloquea la activación del entorno, ejecutá los comandos con `.\.venv\Scripts\python.exe` en vez de `python`.

## Iniciar la interfaz

```powershell
cd C:\Users\Usuario\Documents\GitHub\skill\jobs
..\.venv\Scripts\python.exe app.py
```

Si usás el entorno activado, también podés ejecutar:

```powershell
python app.py
```

Abrí http://127.0.0.1:8000 en el navegador. Para apagar el servidor, volvé a la terminal y presioná `Ctrl+C`.

## Agregar una empresa y actualizar empleos

1. En la interfaz, elegí **Agregar empresa** e ingresá el nombre y el link de su página de empleos.
2. Presioná **Guardar empresa**. Se añade a `marcas.csv`.
3. En **Actualizar: todas las empresas**, dejá seleccionadas todas o elegí una o varias empresas para limitar la ejecución. El scraper identifica HiringRoom y Pandapé y usa sus extractores correspondientes; para otros dominios usa un extractor genérico de HTML.
4. Las vacantes nuevas se agregan a `empleos_base.csv`, sin duplicar las existentes y conservando el estado de postulación.
5. El estado y la salida del proceso aparecen en la interfaz. Al finalizar, se actualiza la lista.

El botón también sirve para volver a consultar las empresas existentes en cualquier momento. Las vacantes ya registradas no se duplican y se conserva su estado de postulación.

Provincia NET, METROPOL y Long-in-farma usan Pandapé: se detectan las publicaciones `/Detail/<id>` y se extraen los datos visibles del detalle. Día y YPF tienen extractores de metadatos propios sobre sus listados y publicaciones. SuccessFactors y Workday se reconocen y usan el extractor genérico mientras no necesiten un manejo adicional. Cada portal puede tener una estructura distinta y requerir un adaptador propio en `scraper_hiringroom.py`: se agregan funciones de extracción para listado y detalle y se registra el adaptador en `ADAPTADORES` y `tipo_portal`. Si un sitio deniega o limita el acceso (HTTP 401/403/429), no se intenta eludirlo: se informa en la salida y se omite el listado; si solo está restringido un detalle, se conserva el enlace y el título detectado.

En cada empleo podés cambiar el estado desde el desplegable: **Pendiente**, **Postulado** o **No me interesa**. El filtro **No me interesan** permite ver solo los empleos descartados; el estado se conserva en `empleos_base.csv` y al volver a ejecutar el scraper.

El filtro de estado muestra únicamente los empleos de ese estado; los marcados como **No me interesa** no aparecen entre los pendientes.

También podés filtrar los empleos por empresa con el selector **Todas las empresas**.

## Ejecutar el scraper desde la terminal

Con el servidor detenido o desde otra terminal con el mismo entorno:

```powershell
cd C:\Users\Usuario\Documents\GitHub\skill\jobs
..\.venv\Scripts\python.exe scraper_hiringroom.py
```

También se puede usar `python scraper_hiringroom.py` si el entorno virtual está activado.

## Archivos de datos

- `marcas.csv`: empresas y links de sus portales de empleos.
- `empleos_base.csv`: empleos detectados, estado de postulación y marca de “No me interesa”.

No dejes estos CSV abiertos en Excel al ejecutar el scraper o guardar cambios desde la interfaz: Excel puede bloquearlos para escritura.
