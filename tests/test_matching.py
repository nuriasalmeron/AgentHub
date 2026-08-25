"""Pruebas del normalizador y del filtrado por palabras clave."""

from pathlib import Path

import pytest

from alertas.matching import (
    Matcher,
    compile_keywords,
    load_keywords,
    normalize,
    strip_html,
)

KEYWORDS_FILE = Path(__file__).resolve().parent.parent / "keywords.txt"


@pytest.fixture(scope="module")
def matcher() -> Matcher:
    return Matcher(load_keywords(KEYWORDS_FILE))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Informació Pública", "informacio publica"),
        ("al·legacions", "allegacions"),
        ("al.legacions", "allegacions"),
        ("Muntanyes d’Artà", "muntanyes d arta"),
        ("Es Trenc-Salobrar", "es trenc salobrar"),
        ("  varios   espacios  ", "varios espacios"),
    ],
)
def test_normalize(raw: str, expected: str) -> None:
    assert normalize(raw) == expected


def test_strip_html_del_cdata_del_boib() -> None:
    raw = "![CDATA[&lt;p&gt;Text amb &lt;strong&gt;Posidonia oceanica&lt;/strong&gt;&lt;/p&gt;]]"
    assert strip_html(raw) == "Text amb Posidonia oceanica"


def test_carga_los_tres_bloques_de_keywords() -> None:
    tiers = {keyword.tier for keyword in load_keywords(KEYWORDS_FILE)}
    assert tiers == {"tema", "tema-titulo", "tramite"}


def test_encuentra_variantes_en_catalan_y_castellano(matcher: Matcher) -> None:
    resultado = matcher.match("Pla de gestió de la ZEC de S'Albufera des Grau")
    assert "pla de gestió" in resultado.topic
    assert "ZEC" in resultado.topic
    assert "S'Albufera des Grau" in resultado.topic
    assert resultado.where == ["título"]


def test_los_acronimos_no_dan_falsos_positivos(matcher: Matcher) -> None:
    assert not matcher.match("Convenio con la AMPA del colegio")
    assert not matcher.match("Ampliación del campo de fútbol municipal")
    assert "AMP" in matcher.match("Delimitación de la AMP del Canal de Menorca").topic


def test_los_tramites_solos_no_disparan_la_alerta(matcher: Matcher) -> None:
    ruido = matcher.match("Bases de una bolsa de trabajo", "podrá presentar alegaciones")
    assert not ruido


def test_el_tramite_marca_prioridad_cuando_hay_tema(matcher: Matcher) -> None:
    resultado = matcher.match("Información pública del PRUG del Parc natural de Mondragó")
    assert resultado
    assert "PRUG" in resultado.topic
    assert "información pública" in resultado.procedure


def test_modo_todo_acepta_solo_tramites(matcher: Matcher) -> None:
    permisivo = Matcher(load_keywords(KEYWORDS_FILE), mode="todo")
    assert permisivo.match("Anuncio de información pública de una concesión de aguas")


def test_modo_titulo_ignora_el_cuerpo(matcher: Matcher) -> None:
    solo_titulo = Matcher(load_keywords(KEYWORDS_FILE), mode="titulo")
    assert not solo_titulo.match("Cuenta general 2025", "linda con el parque natural")
    assert matcher.match("Cuenta general 2025", "linda con el parque natural")


def test_los_nombres_ambiguos_solo_valen_en_el_titulo(matcher: Matcher) -> None:
    # "Cabrera" es tambien un apellido muy comun: en el cuerpo no debe disparar.
    assert not matcher.match("Nombramiento de personal", "a favor de Juan Cabrera Pons")
    assert matcher.match("Plan de gestión del Parque Nacional de Cabrera")


def test_busca_en_el_cuerpo_los_temas_no_ambiguos(matcher: Matcher) -> None:
    resultado = matcher.match(
        "Informe de impacto ambiental de una planta de biomasa",
        "la parcela limita con un espacio de la Red Natura 2000",
    )
    assert "Natura 2000" in resultado.topic
    assert resultado.where == ["texto"]


def test_modo_no_valido() -> None:
    with pytest.raises(ValueError):
        Matcher(compile_keywords(["Cabrera"]), mode="inventado")
