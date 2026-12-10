import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jobs import app
from jobs import scraper_hiringroom as scraper


class AdaptadoresScraperTests(unittest.TestCase):
    def test_detecta_hiringroom_y_portal_generico(self):
        self.assertEqual(scraper.tipo_portal("https://empresa.hiringroom.com/jobs"), "hiringroom")
        self.assertEqual(
            scraper.tipo_portal("https://provincianet.pandape.computrabajo.com/Vacancies"),
            "pandape",
        )
        self.assertEqual(
            scraper.tipo_portal("https://empleos.supermercadosdia.com.ar/jobs"),
            "dia",
        )
        self.assertEqual(scraper.tipo_portal("https://oportunidades.ypf.com/search"), "ypf")
        self.assertEqual(
            scraper.tipo_portal("https://career4.successfactors.com/career"),
            "successfactors",
        )
        self.assertEqual(
            scraper.tipo_portal("https://bbva.wd3.myworkdayjobs.com/es/BBVA"),
            "workday",
        )
        self.assertEqual(scraper.tipo_portal("https://empresa.com/trabajos"), "generico")

    def test_extrae_vacantes_de_pandape(self):
        html = """
        <a href="/Detail/14280451">
          <h3>Referente de Continuidad de Negocio y Resguardos</h3>
          <span>San Nicolás</span>
        </a>
        <a href="/Vacancies">Vacantes</a>
        <a href="https://otro.pandape.computrabajo.com/Detail/12345">
          <h3>Otro puesto</h3>
        </a>
        """

        vacantes = scraper.extraer_links_vacantes_pandape(
            html, "https://provincianet.pandape.computrabajo.com/Vacancies"
        )

        self.assertEqual(
            vacantes,
            [(
                "Referente de Continuidad de Negocio y Resguardos",
                "https://provincianet.pandape.computrabajo.com/Detail/14280451",
            )],
        )

    def test_parsea_detalle_de_pandape(self):
        html = """
        <main>
          <a href="/Vacancies">Ir al listado de avisos</a>
          <h1>Analista Funcional CRM</h1>
          <div>San Nicolás</div>
          <div>Presencial y remoto</div>
          <div>1 Puesto</div>
          <div>Contrato por tiempo indeterminado</div>
          <div>Jornada completa</div>
          <section><p>Descripción de la posición y sus responsabilidades.</p></section>
        </main>
        """

        detalle = scraper.parsear_detalle_pandape(html, "Título del listado")

        self.assertEqual(detalle["puesto"], "Analista Funcional CRM")
        self.assertEqual(detalle["ubicacion"], "San Nicolás")
        self.assertEqual(detalle["modalidad"], "Presencial y remoto")
        self.assertIn("Descripción de la posición", detalle["descripcion"])

    def test_filtra_marcas_para_actualizar(self):
        marcas = [
            {"marca": "Provincia NET", "link": "https://provincianet.example/jobs"},
            {"marca": "Otra empresa", "link": "https://otra.example/jobs"},
        ]

        self.assertEqual(
            scraper.filtrar_marcas(marcas, ["provincia net"]),
            [marcas[0]],
        )
        self.assertEqual(scraper.filtrar_marcas(marcas, []), marcas)
        with self.assertRaises(ValueError):
            scraper.filtrar_marcas(marcas, ["No registrada"])

    def test_extrae_vacantes_genericas_del_mismo_dominio(self):
        html = """
        <a href="/jobs/123">Ver empleo</a>
        <a href="/jobs?jobId=789">Data Engineer</a>
        <a href="/search?q=&sortColumn=sort_title">Título</a>
        <a href="/about">Nosotros</a>
        <a href="https://otro.example/jobs/456">Postular</a>
        """

        vacantes = scraper.extraer_links_vacantes_generico(
            html, "https://empresa.example/careers"
        )

        self.assertEqual(
            vacantes,
            [
                ("Ver empleo", "https://empresa.example/jobs/123"),
                ("Data Engineer", "https://empresa.example/jobs?jobId=789"),
            ],
        )

    def test_extrae_vacantes_embebidas_de_loginter(self):
        html = """
        <h2>Analista de Ingeniería Operativa</h2>
        <p>Descripción operativa.</p>
        <h2>Soporte Técnico IT - Semi Senior</h2>
        <p>Descripción técnica.</p>
        """

        vacantes = scraper.extraer_links_vacantes_loginter(
            html, "https://www.loginter.com.ar/busquedasactivas"
        )

        self.assertEqual(
            vacantes,
            [
                ("Analista de Ingeniería Operativa",
                 "https://www.loginter.com.ar/busquedasactivas?puesto=analista-de-ingenieria-operativa"),
                ("Soporte Técnico IT - Semi Senior",
                 "https://www.loginter.com.ar/busquedasactivas?puesto=soporte-tecnico-it-semi-senior"),
            ],
        )
        self.assertEqual(
            scraper.tipo_portal("https://www.loginter.com.ar/busquedasactivas"),
            "loginter",
        )

    def test_normaliza_tracking_sin_perder_id_de_vacante_generica(self):
        self.assertEqual(
            scraper.normalizar_url_empleo(
                "https://empresa.example/jobs?id=123&utm_source=mail#detalle"
            ),
            "https://empresa.example/jobs?id=123",
        )
        self.assertEqual(
            scraper.normalizar_url_empleo(
                "https://empresa.hiringroom.com/jobs?id=123&utm_source=mail"
            ),
            "https://empresa.hiringroom.com/jobs",
        )

    def test_parsea_datos_visibles_genericos(self):
        html = """
        <html><head><title>Oferta</title></head><body>
          <main>
            <h1>Analista de datos</h1>
            <div class="location">Buenos Aires, Argentina</div>
            <p>Modalidad híbrida</p>
            <p>Responsabilidades del puesto.</p>
          </main>
        </body></html>
        """

        detalle = scraper.parsear_detalle_generico(html, "Título del listado")

        self.assertEqual(detalle["puesto"], "Analista de datos")
        self.assertEqual(detalle["ubicacion"], "Buenos Aires, Argentina")
        self.assertEqual(detalle["modalidad"], "Modalidad híbrida")
        self.assertIn("Responsabilidades del puesto.", detalle["descripcion"])

    def test_parsea_metadatos_de_dia_y_ypf(self):
        detalle_dia = scraper.parsear_detalle_dia(
            """
            <main>
              <div>Supply Chain</div>
              <div>Ubicación</div><div>Sede Corporativa</div>
              <div>Estado remoto</div><div>Híbrido</div>
              <h1>Analista Reaprovisionamiento</h1>
              <p>Descripción de la posición.</p>
            </main>
            """,
            "",
        )
        self.assertEqual(detalle_dia["puesto"], "Analista Reaprovisionamiento")
        self.assertEqual(detalle_dia["ubicacion"], "Sede Corporativa")
        self.assertEqual(detalle_dia["modalidad"], "Híbrido")

        detalle_ypf = scraper.parsear_detalle_ypf(
            """
            <main>
              <div>Buscar por ubicación</div>
              <h1>GESTOR NEGOCIACION EE.SS</h1>
              <h2>Información del puesto</h2>
              <strong>Lugar de trabajo:</strong><span>Torre Puerto Madero</span>
              <strong>Modalidad</strong><span>: 4x1 (4 presencial, 1 remoto)</span>
              <p>Descripción del rol.</p>
            </main>
            """,
            "",
        )
        self.assertEqual(detalle_ypf["puesto"], "GESTOR NEGOCIACION EE.SS")
        self.assertEqual(detalle_ypf["ubicacion"], "Torre Puerto Madero")
        self.assertEqual(detalle_ypf["modalidad"], "4x1 (4 presencial, 1 remoto)")

    def test_permite_guardar_links_de_otras_plataformas(self):
        with tempfile.TemporaryDirectory() as directorio:
            ruta_marcas = Path(directorio) / "marcas.csv"
            with patch.object(app, "MARCAS_PATH", ruta_marcas):
                app.agregar_marca("Empresa", "https://empresa.example/careers")

            with ruta_marcas.open("r", newline="", encoding="utf-8") as archivo:
                filas = list(csv.DictReader(archivo))

        self.assertEqual(filas, [{
            "marca": "Empresa",
            "link": "https://empresa.example/careers",
        }])

    def test_valida_seleccion_de_empresas_en_la_api(self):
        with tempfile.TemporaryDirectory() as directorio:
            ruta_marcas = Path(directorio) / "marcas.csv"
            ruta_marcas.write_text(
                "marca,link\nProvincia NET,https://provincianet.example/jobs\n",
                encoding="utf-8",
            )
            with patch.object(app, "MARCAS_PATH", ruta_marcas):
                self.assertEqual(
                    app.validar_marcas_scraper(["provincia net"]),
                    ["Provincia NET"],
                )
                with self.assertRaises(ValueError):
                    app.validar_marcas_scraper(["Otra empresa"])


if __name__ == "__main__":
    unittest.main()
