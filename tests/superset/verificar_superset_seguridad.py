"""Pruebas de seguridad y aislamiento de Superset (E2-10, CA1 y CA7).

Dos formas de ejecutarlas:
    python -m pytest tests/superset/test_superset_seguridad.py -v   # una prueba por verificacion
    python tests/superset/verificar_superset_seguridad.py           # salida [PASA]/[FALLA]

Verifica: login OIDC con Keycloak, sincronizacion de roles por grupo, aislamiento
por clinica (RLS) en todos los indicadores, filtros manipulados, acceso directo
y bloqueos de edicion sobre datasets/RLS/conexiones, ausencia de PII de pacientes,
SQL Lab bloqueado, reutilizacion de cache y persistencia de assets tras reinicio.
"""
import html
import os
import re
import subprocess
import sys
import time

import requests

BASE = os.environ.get("SUPERSET_BASE_URL", "http://localhost")
PASSWORD = os.environ.get("MEDICITAS_TEST_PASSWORD", "Medicitas123!")
DATASETS_ESPERADOS = {
    "citas_por_estado",
    "tasa_ausentismo",
    "tasa_cancelacion",
    "anticipacion_promedio",
    "ultima_actualizacion",
}


class Cliente:
    """Cliente del gateway con flujo OIDC completo.

    Keycloak marca sus cookies como Secure en http://localhost (regla de
    contexto seguro del W3C) y el jar de Python no las reenvia por http, asi que
    las cookies se acumulan y se envian de forma explicita en cada peticion.
    """

    def __init__(self):
        self.sesion = requests.Session()
        self.cookies = {}

    def pedir(self, metodo, url, **kwargs):
        respuesta = self.sesion.request(
            metodo,
            url,
            cookies=self.cookies,
            allow_redirects=False,
            timeout=60,
            **kwargs,
        )
        for cookie in respuesta.cookies:
            self.cookies[cookie.name] = cookie.value
        return respuesta

    def login(self, usuario):
        r = self.pedir("GET", f"{BASE}/superset/login/keycloak")
        if r.status_code != 302:
            raise RuntimeError(f"Superset no redirige al proveedor OIDC ({r.status_code})")
        r = self.pedir("GET", r.headers["Location"])
        accion = html.unescape(
            re.search(r'action="([^"]*login-actions/authenticate[^"]*)"', r.text).group(1)
        )
        r = self.pedir(
            "POST",
            accion,
            data={"username": usuario, "password": PASSWORD, "credentialId": ""},
        )
        if r.status_code not in (302, 303):
            raise RuntimeError(f"Keycloak rechazo las credenciales de {usuario} ({r.status_code})")
        r = self.pedir("GET", r.headers["Location"])
        if r.status_code in (302, 303):
            self.pedir("GET", f"{BASE}{r.headers['Location']}")
        return self.api("/me/").json()["result"]

    def api(self, ruta, metodo="GET", cuerpo=None, csrf=True):
        cabeceras = {}
        if csrf and metodo != "GET":
            token = self.pedir("GET", f"{BASE}/superset/api/v1/security/csrf_token/").json()
            cabeceras["X-CSRFToken"] = token["result"]
            cabeceras["Referer"] = BASE
        return self.pedir(
            metodo,
            f"{BASE}/superset/api/v1{ruta}",
            json=cuerpo,
            headers=cabeceras,
        )

    def datos_grafico(self, dataset_id, metricas, groupby, donde=None, filtros=None):
        consulta = {
            "datasource": {"id": dataset_id, "type": "table"},
            "queries": [
                {
                    "metrics": metricas,
                    "groupby": groupby,
                    "columns": [],
                    "filters": filtros or [],
                    "extras": {"where": donde} if donde else {},
                    "applied_time_extras": {},
                    "is_timeseries": False,
                    "row_limit": 100,
                    "row_offset": 0,
                    "granularity": None,
                    "annotation_layers": [],
                    "series_column": None,
                    "order_desc": True,
                    "url_params": {},
                    "custom_params": {},
                    "custom_form_data": {},
                    "is_secondary_query": False,
                    "applied_form_data": {},
                }
            ],
            "result_format": "json",
            "result_type": "full",
        }
        return self.api("/chart/data", metodo="POST", cuerpo=consulta)


def resultado(respuesta):
    """Devuelve (sql, filas, is_cached) del primer query del chart/data."""
    if respuesta.status_code != 200:
        raise RuntimeError(f"La consulta devolvio {respuesta.status_code}: {respuesta.text[:300]}")
    consulta = respuesta.json()["result"][0]
    return consulta["query"], consulta["data"], consulta.get("is_cached")


def clinicas(filas):
    return {f["clinica_id"] for f in filas}


def esperar_superset(segundos=180):
    for _ in range(segundos):
        try:
            if requests.get(f"{BASE}/superset/health", timeout=10).text.strip() == "OK":
                return True
        except requests.RequestException:
            pass
        time.sleep(2)
    return False


class Contexto:
    """Sesiones y datos que comparten todas las verificaciones.

    Los logins (pasos 1-3) y la lista de datasets se resuelven una sola vez; cada
    verificacion consulta lo que necesita a partir de aqui.
    """

    def __init__(self):
        self.admin1 = Cliente()
        self.admin2 = Cliente()
        self.plataforma = Cliente()
        self.me1 = self.admin1.login("admin1")
        self.me2 = self.admin2.login("admin2")
        self.mep = self.plataforma.login("plataforma")

        datasets = self.admin1.api("/dataset/").json()["result"]
        self.datasets_by_name = {d["table_name"]: d["id"] for d in datasets}
        self.dataset_id = self.datasets_by_name["citas_por_estado"]
        self.dashboards_antes = []
        self.charts_antes = []
        self.healthy = False
        self.despues = None


def v1(ctx):
    assert ctx.me1.get("username") == "admin1", str(ctx.me1)


def v2(ctx):
    assert ctx.me2.get("username") == "admin2", str(ctx.me2)


def v3(ctx):
    assert ctx.mep.get("username") == "plataforma", str(ctx.mep)


def v4(ctx):
    # El grupo de Keycloak se traduce a rol de Superset: plataforma es Admin
    # (accede a la vista de seguridad).
    vista = ctx.plataforma.pedir("GET", f"{BASE}/superset/users/list/")
    assert vista.status_code == 200, f"{vista.status_code}"


def v5(ctx):
    vista = ctx.admin1.pedir("GET", f"{BASE}/superset/users/list/")
    assert vista.status_code in (302, 401, 403, 404), f"{vista.status_code}"


def v6(ctx):
    assert set(ctx.datasets_by_name) == DATASETS_ESPERADOS, str(sorted(ctx.datasets_by_name))


def v7(ctx):
    _, filas, _ = resultado(
        ctx.admin1.datos_grafico(ctx.dataset_id, ["total_citas"], ["clinica_id"])
    )
    assert clinicas(filas) == {1}, str(clinicas(filas))


def v8(ctx):
    sql, _, _ = resultado(
        ctx.admin1.datos_grafico(ctx.dataset_id, ["total_citas"], ["clinica_id"])
    )
    assert "clinica_id = 1" in sql, sql[-200:]


def v9(ctx):
    _, filas, _ = resultado(
        ctx.admin2.datos_grafico(ctx.dataset_id, ["total_citas"], ["clinica_id"])
    )
    assert clinicas(filas) == {2}, str(clinicas(filas))


def v10(ctx):
    _, filas, _ = resultado(
        ctx.plataforma.datos_grafico(ctx.dataset_id, ["total_citas"], ["clinica_id"])
    )
    assert {1, 2}.issubset(clinicas(filas)), str(clinicas(filas))


def v11(ctx):
    _, filas, _ = resultado(
        ctx.admin1.datos_grafico(
            ctx.dataset_id, ["total_citas"], ["clinica_id"], donde="clinica_id = 2"
        )
    )
    assert 2 not in clinicas(filas), str(clinicas(filas))


def v12(ctx):
    _, filas, _ = resultado(
        ctx.admin1.datos_grafico(
            ctx.dataset_id,
            ["total_citas"],
            ["clinica_id"],
            filtros=[{"col": "clinica_id", "op": "==", "val": "2"}],
        )
    )
    assert 2 not in clinicas(filas), str(clinicas(filas))


def v13(ctx):
    # Acceso directo a otro dataset (sin pasar por el dashboard).
    sql, filas, _ = resultado(
        ctx.admin1.datos_grafico(
            ctx.datasets_by_name["ultima_actualizacion"], [], ["clinica_id"]
        )
    )
    assert clinicas(filas) == {1} and "clinica_id = 1" in sql, str(clinicas(filas))


def v14(ctx):
    directo = ctx.admin1.api(f"/dataset/{ctx.dataset_id}")
    assert directo.status_code == 200, f"{directo.status_code}"


def v15(ctx):
    sqllab = ctx.admin1.pedir("GET", f"{BASE}/superset/sqllab/")
    assert sqllab.status_code in (302, 401, 403, 404), f"{sqllab.status_code}"


def v16(ctx):
    execute = ctx.admin1.api(
        "/sqllab/execute/",
        metodo="POST",
        cuerpo={
            "database_id": 1,
            "sql": "SELECT * FROM fact_cita",
            "schema": "medicitas_dw",
            "catalog": None,
            "sql_editor_id": "prueba",
            "expand_data": True,
        },
    )
    assert execute.status_code == 403, f"{execute.status_code}: {execute.text[:120]}"


def v17(ctx):
    # La misma peticion para dos clinicas distintas no puede devolver lo mismo.
    _, filas1, _ = resultado(
        ctx.admin1.datos_grafico(ctx.dataset_id, ["total_citas"], ["clinica_id"])
    )
    _, filas2, _ = resultado(
        ctx.admin2.datos_grafico(ctx.dataset_id, ["total_citas"], ["clinica_id"])
    )
    assert filas1 != filas2, "admin1 y admin2 recibieron lo mismo"


def v18(ctx):
    _, _, cacheado1 = resultado(
        ctx.admin1.datos_grafico(ctx.dataset_id, ["total_citas"], ["clinica_id"])
    )
    _, _, cacheado2 = resultado(
        ctx.admin2.datos_grafico(ctx.dataset_id, ["total_citas"], ["clinica_id"])
    )
    assert cacheado1 is None and cacheado2 is None, f"{cacheado1} / {cacheado2}"


def v19(ctx):
    anonimo = requests.get(f"{BASE}/superset/api/v1/dashboard/", timeout=30)
    assert anonimo.status_code in (302, 401, 403), f"{anonimo.status_code}"


def _rls_indicador(ctx, nombre, metrica):
    _, filas, _ = resultado(
        ctx.admin1.datos_grafico(ctx.datasets_by_name[nombre], [metrica], ["clinica_id"])
    )
    assert clinicas(filas).issubset({1}), str(clinicas(filas))


def v19b_ausentismo(ctx):
    _rls_indicador(ctx, "tasa_ausentismo", "tasa_ausentismo_agregada")


def v19b_cancelacion(ctx):
    _rls_indicador(ctx, "tasa_cancelacion", "tasa_cancelacion_agregada")


def v19b_anticipacion(ctx):
    _rls_indicador(ctx, "anticipacion_promedio", "anticipacion_promedio_agregada")


def v19c(ctx):
    edit_ds = ctx.admin1.api(
        f"/dataset/{ctx.dataset_id}",
        metodo="PUT",
        cuerpo={"description": "intento no autorizado"},
    )
    assert edit_ds.status_code in (401, 403, 404, 422), f"{edit_ds.status_code}"


def v19d(ctx):
    rls_api = ctx.admin1.api("/rowlevelsecurity/")
    assert rls_api.status_code in (401, 403, 404), f"{rls_api.status_code}"


def v19e(ctx):
    db_api = ctx.admin1.api("/database/")
    assert (
        db_api.status_code in (401, 403, 404) or db_api.json().get("count", 0) == 0
    ), f"{db_api.status_code}"


def v19f(ctx):
    # Privacidad (E2-10): ninguna columna de PII de pacientes expuesta en datasets.
    pii_prohibidas = {
        "paciente",
        "cedula",
        "identificacion",
        "telefono",
        "correo",
        "email",
        "notas",
    }
    cols_expuestas = set()
    for ds_id in ctx.datasets_by_name.values():
        meta = ctx.admin1.api(f"/dataset/{ds_id}").json().get("result", {})
        for col in meta.get("columns", []):
            cols_expuestas.add(col.get("column_name", "").lower())
    fugas_pii = sorted(c for c in cols_expuestas if any(p in c for p in pii_prohibidas))
    assert not fugas_pii, f"Columnas sensibles detectadas: {fugas_pii}"


def v20(ctx):
    # Persistencia: los assets y los datos siguen ahi despues de reiniciar Superset.
    ctx.dashboards_antes = sorted(
        d["id"] for d in ctx.admin1.api("/dashboard/").json()["result"]
    )
    ctx.charts_antes = sorted(c["id"] for c in ctx.admin1.api("/chart/").json()["result"])
    reinicio = subprocess.run(
        ["docker", "compose", "restart", "superset"],
        capture_output=True,
        text=True,
    )
    ctx.healthy = esperar_superset() if reinicio.returncode == 0 else False
    assert ctx.healthy, reinicio.stderr[-200:]


def _cliente_tras_reinicio(ctx):
    if ctx.despues is None:
        ctx.despues = Cliente()
        ctx.despues.login("admin1")
    return ctx.despues


def v21(ctx):
    assert ctx.healthy, "Superset no volvio a responder tras el reinicio"
    despues = _cliente_tras_reinicio(ctx)
    dashboards_despues = sorted(
        d["id"] for d in despues.api("/dashboard/").json()["result"]
    )
    charts_despues = sorted(c["id"] for c in despues.api("/chart/").json()["result"])
    assert (
        ctx.dashboards_antes == dashboards_despues and ctx.charts_antes == charts_despues
    ), (
        f"{ctx.dashboards_antes} -> {dashboards_despues}; "
        f"{ctx.charts_antes} -> {charts_despues}"
    )


def v22(ctx):
    assert ctx.healthy, "Superset no volvio a responder tras el reinicio"
    despues = _cliente_tras_reinicio(ctx)
    _, filas_persistidas, _ = resultado(
        despues.datos_grafico(ctx.dataset_id, ["total_citas"], ["clinica_id"])
    )
    assert clinicas(filas_persistidas) == {1}, str(clinicas(filas_persistidas))


VERIFICACIONES = [
    ("1. admin1 inicia sesion con Keycloak (OIDC)", v1),
    ("2. admin2 inicia sesion con Keycloak (OIDC)", v2),
    ("3. plataforma (grupo administrador) inicia sesion", v3),
    ("4. El grupo administrador de Keycloak da el rol Admin (ve la vista de seguridad)", v4),
    ("5. El usuario de clinica no tiene permisos de administrador", v5),
    ("6. El usuario de clinica solo ve los datasets autorizados", v6),
    ("7. RLS: admin1 solo obtiene datos de la clinica 1", v7),
    ("8. RLS: la consulta de admin1 lleva la clausula de clinica", v8),
    ("9. RLS: admin2 solo obtiene datos de la clinica 2", v9),
    ("10. El administrador ve todas las clinicas", v10),
    ("11. RLS gana a un filtro manipulado (admin1 no puede pedir la clinica 2)", v11),
    ("12. RLS gana a un filtro manipulado en el DSL de filtros", v12),
    ("13. Acceso directo a otro dataset: tambien se aplica el RLS", v13),
    ("14. El usuario de clinica puede leer la metadata del dataset autorizado", v14),
    ("15. SQL Lab esta bloqueado para el usuario de clinica", v15),
    ("16. El usuario de clinica no puede ejecutar SQL contra el warehouse", v16),
    ("17. No hay reutilizacion de cache entre clinicas", v17),
    ("18. No se sirven resultados cacheados (NullCache)", v18),
    ("19. Sin sesion no se consultan los dashboards", v19),
    ("19b. RLS en indicador 'tasa_ausentismo': admin1 solo ve clinica 1", v19b_ausentismo),
    ("19b. RLS en indicador 'tasa_cancelacion': admin1 solo ve clinica 1", v19b_cancelacion),
    (
        "19b. RLS en indicador 'anticipacion_promedio': admin1 solo ve clinica 1",
        v19b_anticipacion,
    ),
    ("19c. Cuenta de clinica no puede modificar datasets", v19c),
    ("19d. Cuenta de clinica no accede a administracion de reglas RLS", v19d),
    ("19e. Cuenta de clinica no lista ni edita conexiones de base de datos", v19e),
    ("19f. Privacidad: los datasets analiticos no exponen PII ni notas de pacientes", v19f),
    ("20. Superset reinicia y vuelve a responder", v20),
    ("21. Los dashboards y graficos persisten tras el reinicio", v21),
    ("22. Los datos siguen disponibles tras el reinicio", v22),
]


def main():
    print("=== Seguridad y Aislamiento de Superset (E2-10, CA1, CA7) ===")
    ctx = Contexto()
    fallos = 0
    for nombre, chequeo in VERIFICACIONES:
        try:
            chequeo(ctx)
        except Exception as error:  # una verificacion no debe ocultar las demas
            print(f"[FALLA] {nombre}")
            if str(error):
                print(f"        {error}")
            fallos += 1
        else:
            print(f"[PASA]  {nombre}")

    if fallos == 0:
        print("\nTodo paso.")
        return 0
    print(f"\n{fallos} verificaciones fallaron.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
