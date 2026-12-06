"""Extraccion incremental: corte, punto de control y recuperacion (CA4).

Equivalente a test_extract.ps1. Los pasos van en orden de definicion porque el
checkpoint persiste entre ellos: cada test depende del anterior.
"""
import pytest

from tests.utils import compose

SQL_TOCAR_CITA = (
    "UPDATE cita SET motivo_cancelacion = motivo_cancelacion "
    "WHERE cita_id = (SELECT min(cita_id) FROM cita);"
)
CRUDOS = "/datos/crudos"
CHECKPOINT = "/datos/checkpoint/extraccion.json"

pytestmark = [pytest.mark.analytics, pytest.mark.destructivo]


def extraer(con_falla=False):
    env = {"FALLAR_ANTES_DE_PUBLICAR": "1"} if con_falla else None
    r = compose.exec_en("etl-worker", "python", "extract.py", env=env)
    return {"codigo": r.returncode, "salida": (r.stdout or "") + (r.stderr or "")}


def tocar_cita():
    r = compose.psql("db", SQL_TOCAR_CITA)
    assert r.returncode == 0, f"No se pudo modificar la cita: {(r.stderr or '')[-800:]}"


def listar():
    return compose.exec_en("etl-worker", "ls", CRUDOS).stdout or ""


def leer_checkpoint():
    return compose.exec_en("etl-worker", "cat", CHECKPOINT).stdout or ""


@pytest.fixture(scope="module", autouse=True)
def requiere_etl_worker():
    compose.requiere_servicios("etl-worker")


class TestExtraccion:
    """Pasos dependientes: pytest los ejecuta en orden de definicion."""

    checkpoint_antes_de_falla = ""

    def test_1_extraccion_inicial(self):
        r = extraer()
        assert r["codigo"] == 0 and "OK lote_" in r["salida"], r["salida"][-1500:]

    def test_2_sin_cambios_extrae_cero_citas(self):
        r = extraer()
        assert "OK lote_" in r["salida"] and ": 0 citas" in r["salida"], r["salida"][
            -1500:
        ]

    def test_3_un_cambio_extrae_una_cita(self):
        tocar_cita()
        r = extraer()
        assert "OK lote_" in r["salida"] and ": 1 citas" in r["salida"], r["salida"][
            -1500:
        ]

    def test_4a_la_falla_simulada_termina_con_error(self):
        tocar_cita()
        TestExtraccion.checkpoint_antes_de_falla = leer_checkpoint()
        r = extraer(con_falla=True)
        assert r["codigo"] != 0 and "Falla simulada" in r["salida"], r["salida"][-1500:]

    def test_4b_el_checkpoint_no_avanza(self):
        assert leer_checkpoint() == TestExtraccion.checkpoint_antes_de_falla

    def test_4c_el_lote_incompleto_queda_como_tmp(self):
        assert ".tmp" in listar()

    def test_5a_el_reintento_recupera_la_cita(self):
        r = extraer()
        assert "OK lote_" in r["salida"] and ": 1 citas" in r["salida"], r["salida"][
            -1500:
        ]

    def test_5b_no_quedan_archivos_tmp(self):
        assert ".tmp" not in listar()
