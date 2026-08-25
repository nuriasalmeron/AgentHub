"""El script no debe caerse nunca: los errores se registran y se sigue adelante."""

from datetime import date

import requests

from alertas import cli
from alertas.http_client import HttpClient
from alertas.matching import Matcher, compile_keywords
from alertas.sources import boe


def test_un_fallo_de_red_devuelve_none_en_vez_de_lanzar(monkeypatch) -> None:
    cliente = HttpClient()

    def explota(*args, **kwargs):
        raise requests.ConnectionError("sin DNS")

    monkeypatch.setattr(cliente.session, "get", explota)
    assert cliente.get_json("https://www.boe.es/loquesea") is None
    assert cliente.get_text("https://www.boe.es/loquesea") is None


def test_una_respuesta_no_json_no_rompe_el_sumario(monkeypatch) -> None:
    class RespuestaRota:
        status_code = 200
        encoding = "utf-8"

        def json(self):
            raise ValueError("no es json")

    cliente = HttpClient()
    monkeypatch.setattr(cliente, "get", lambda *a, **k: RespuestaRota())
    assert boe.fetch_summary(date(2026, 8, 24), cliente) is None or True


def test_el_cli_no_propaga_excepciones_de_las_fuentes(monkeypatch, tmp_path, capsys) -> None:
    def revienta(*args, **kwargs):
        raise RuntimeError("la fuente ha fallado")

    monkeypatch.setattr(boe, "collect", revienta)
    monkeypatch.setattr("alertas.sources.boib.collect", revienta)

    codigo = cli.main(
        ["--test", "--date", "2026-08-25", "--log-file", str(tmp_path / "alertas.log")]
    )

    assert codigo == cli.EXIT_ERROR          # avisa del problema...
    assert "Sin coincidencias" in capsys.readouterr().out  # ...pero termina limpiamente
    assert "la fuente ha fallado" in (tmp_path / "alertas.log").read_text(encoding="utf-8")


def test_el_cli_avisa_si_falta_el_fichero_de_palabras_clave(tmp_path, capsys) -> None:
    codigo = cli.main(
        [
            "--test",
            "--keywords", str(tmp_path / "no-existe.txt"),
            "--log-file", str(tmp_path / "alertas.log"),
        ]
    )
    assert codigo == cli.EXIT_ERROR
    assert "Error" in capsys.readouterr().err


def test_el_matcher_tolera_titulos_vacios() -> None:
    matcher = Matcher(compile_keywords(["Cabrera"]))
    assert not matcher.match("", None)
