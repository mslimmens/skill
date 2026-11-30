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

1. En la interfaz, elegí **Agregar empresa** e ingresá el nombre y el link del portal de HiringRoom.
2. Presioná **Guardar empresa**. Se añade a `marcas.csv`.
3. Presioná **Actualizar empleos**. El scraper consulta todas las empresas configuradas en `marcas.csv`, incluida la nueva, y agrega las vacantes que todavía no están registradas.
4. El estado y la salida del proceso aparecen en la interfaz. Al finalizar, se actualiza la lista.

El botón también sirve para volver a consultar las empresas existentes en cualquier momento. Las vacantes ya registradas no se duplican y se conserva su estado de postulación.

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
