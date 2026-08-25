"""Pruebas del parseo del BOIB (RDF del boletin y XML de cada disposicion)."""

from datetime import date

import pytest

from alertas.matching import Matcher, compile_keywords
from alertas.sources import boib

BOLETIN_RDF = """<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:dc="http://purl.org/dc/elements/1.1/"
         xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:but="https://www.caib.es/eboibfront//rdf/schema/butlleti/1.0/"
         xmlns:renv="https://www.caib.es/eboibfront//rdf/schema/relEnviament/1.0/">
  <rdf:Description rdf:about="https://www.caib.es/eboibfront/ca/2026/12319">
    <but:dataPublicacio>2026-08-25</but:dataPublicacio>
    <but:numero>106</but:numero>
    <but:idBoib>12319</but:idBoib>
  </rdf:Description>
  <rdf:Description rdf:about="https://www.caib.es/eboibfront/ca/2026/12319#enviament_1">
    <renv:idEnviament>1</renv:idEnviament>
    <renv:accesRdf rdf:resource="https://www.caib.es/eboibfront/es/2026/12319/1/slug/xml"/>
  </rdf:Description>
</rdf:RDF>
"""

# Las disposiciones de la seccion I usan URLs de tipo ELI, con otra raiz XML.
ITEM_ELI = """<documento xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:env="https://www.caib.es/eboibfront/rdf/schema/enviament/1.0/"
    xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <metadatos>
    <dc:language>spa</dc:language>
    <env:idEnviament>1</env:idEnviament>
    <env:html rdf:resource="https://www.caib.es/eboibfront/eli/es-ib-1/odnz/2026/08/25/(1)/dof/spa/html"/>
    <env:seccio rdf:resource="https://www.caib.es/eboibfront/es/seccio/471"/>
    <env:organisme rdf:resource="https://www.caib.es/eboibfront/es/organisme/1217"/>
    <env:numeroRegistre>618441</env:numeroRegistre>
    <env:sumariEnviament>Aprobación del plan de gestión de Es Freus</env:sumariEnviament>
    <env:contingut>![CDATA[&lt;p&gt;Afecta a la &lt;b&gt;Posidonia oceanica&lt;/b&gt;&lt;/p&gt;]]</env:contingut>
  </metadatos>
</documento>
"""


class ClienteFalso:
    """Cliente HTTP de mentira: devuelve respuestas segun la URL pedida."""

    def __init__(self, respuestas: dict[str, str]):
        self.respuestas = respuestas
        self.pedidas: list[str] = []

    def get_text(self, url, allow_404=False):
        self.pedidas.append(url)
        return self.respuestas.get(url)


@pytest.mark.parametrize(
    ("dia", "esperado"),
    [
        (date(2026, 8, 25), True),   # martes
        (date(2026, 8, 27), True),   # jueves
        (date(2026, 8, 29), True),   # sábado
        (date(2026, 8, 26), False),  # miércoles
        (date(2026, 8, 24), False),  # lunes
        (date(2026, 8, 23), False),  # domingo
    ],
)
def test_dias_de_publicacion(dia: date, esperado: bool) -> None:
    assert boib.is_publication_day(dia) is esperado


def test_lee_la_cabecera_del_boletin() -> None:
    url = "https://www.caib.es/eboibfront/ca/2026/12319/rdf"
    cliente = ClienteFalso({url: BOLETIN_RDF})
    fecha, numero = boib._bulletin_date(12319, 2026, cliente)
    assert fecha == date(2026, 8, 25)
    assert numero == "106"


def test_lista_las_urls_de_las_disposiciones() -> None:
    url = "https://www.caib.es/eboibfront/ca/2026/12319/rdf"
    cliente = ClienteFalso({url: BOLETIN_RDF})
    boletin = boib.Bulletin(boib_id=12319, published=date(2026, 8, 25))
    urls = boib.fetch_item_urls(boletin, "ca", cliente)
    assert urls == ["https://www.caib.es/eboibfront/es/2026/12319/1/slug/xml"]
    assert boletin.number == "106"


def test_parsea_una_disposicion_con_url_eli() -> None:
    url = "https://www.caib.es/eboibfront/eli/es-ib-1/odnz/2026/08/25/(1)/dof/spa/xml"
    item = boib.fetch_item(url, ClienteFalso({url: ITEM_ELI}))
    assert item is not None
    assert item.id_enviament == "1"
    assert item.lang == "es"                       # "spa" se normaliza a "es"
    assert item.url.endswith("/dof/spa/html")      # usa el enlace legible de env:html
    assert item.title == "Aprobación del plan de gestión de Es Freus"
    assert item.body == "Afecta a la Posidonia oceanica"
    assert item.section_id == "471"
    assert item.organism_id == "1217"
    assert item.register == "618441"


def test_no_consulta_el_boib_los_dias_sin_publicacion() -> None:
    cliente = ClienteFalso({})
    matcher = Matcher(compile_keywords(["Cabrera"]))
    assert boib.collect(date(2026, 8, 26), cliente, matcher) == []
    assert cliente.pedidas == []


def test_force_consulta_el_boib_cualquier_dia() -> None:
    cliente = ClienteFalso({})
    matcher = Matcher(compile_keywords(["Cabrera"]))
    assert boib.collect(date(2026, 8, 26), cliente, matcher, force=True) == []
    assert cliente.pedidas, "con --force-boib debe intentar al menos una peticion"


def test_localiza_el_boletin_por_el_rss() -> None:
    rss = """<rss><channel>
      <item><link>https://www.caib.es/eboibfront/ca/2026/12319</link>
      <dc:date>2026-08-25T06:30:00Z</dc:date></item>
      <item><link>https://www.caib.es/eboibfront/ca/2026/12318</link>
      <dc:date>2026-08-22T06:30:00Z</dc:date></item>
    </channel></rss>"""
    cliente = ClienteFalso({boib.RSS_URL: rss})
    encontrados = boib._from_rss(date(2026, 8, 22), cliente)
    assert [b.boib_id for b in encontrados] == [12318]
