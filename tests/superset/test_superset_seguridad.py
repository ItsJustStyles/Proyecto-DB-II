"""Pruebas de seguridad y aislamiento de Superset (E2-10, CA1 y CA7).

Ejecutar con el stack levantado (gateway en http://localhost):
    python tests/superset/test_superset_seguridad.py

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

fallos = 0


def verificar(nombre, condicion, detalle=""):
    global fallos
    if condicion:
        print(f"[PASA]  {nombre}")
    else:
        print(f"[FALLA] {nombre}")
        if detalle:
            print(f"        {detalle}")
        fallos += 1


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


def main():
    print("=== Seguridad y Aislamiento de Superset (E2-10, CA1, CA7) ===")
    admin1 = Cliente()
    admin2 = Cliente()
    plataforma = Cliente()

    me1 = admin1.login("admin1")
    verificar("1. admin1 inicia sesion con Keycloak (OIDC)", me1.get("username") == "admin1", str(me1))
    me2 = admin2.login("admin2")
    verificar("2. admin2 inicia sesion con Keycloak (OIDC)", me2.get("username") == "admin2", str(me2))
    mep = plataforma.login("plataforma")
    verificar("3. plataforma (grupo administrador) inicia sesion", mep.get("username") == "plataforma", str(mep))

    # El grupo de Keycloak se traduce a rol de Superset: plataforma es Admin
    # (accede a la vista de seguridad) y los usuarios de clinica no.
    admin_view = plataforma.pedir("GET", f"{BASE}/superset/users/list/")
    clinica_view = admin1.pedir("GET", f"{BASE}/superset/users/list/")
    verificar(
        "4. El grupo administrador de Keycloak da el rol Admin (ve la vista de seguridad)",
        admin_view.status_code == 200,
        f"{admin_view.status_code}",
    )
    verificar(
        "5. El usuario de clinica no tiene permisos de administrador",
        clinica_view.status_code in (302, 401, 403, 404),
        f"{clinica_view.status_code}",
    )

    datasets1 = {d["table_name"] for d in admin1.api("/dataset/").json()["result"]}
    verificar(
        "6. El usuario de clinica solo ve los datasets autorizados",
        datasets1 == DATASETS_ESPERADOS,
        str(sorted(datasets1)),
    )
    datasets_by_name = {
        d["table_name"]: d["id"] for d in admin1.api("/dataset/").json()["result"]
    }
    dataset = next(
        d for d in admin1.api("/dataset/").json()["result"]
        if d["table_name"] == "citas_por_estado"
    )

    sql1, filas1, _ = resultado(
        admin1.datos_grafico(dataset["id"], ["total_citas"], ["clinica_id"])
    )
    verificar(
        "7. RLS: admin1 solo obtiene datos de la clinica 1",
        clinicas(filas1) == {1},
        str(clinicas(filas1)),
    )
    verificar(
        "8. RLS: la consulta de admin1 lleva la clausula de clinica",
        "clinica_id = 1" in sql1,
        sql1[-200:],
    )

    _, filas2, _ = resultado(
        admin2.datos_grafico(dataset["id"], ["total_citas"], ["clinica_id"])
    )
    verificar(
        "9. RLS: admin2 solo obtiene datos de la clinica 2",
        clinicas(filas2) == {2},
        str(clinicas(filas2)),
    )

    _, filasp, _ = resultado(
        plataforma.datos_grafico(dataset["id"], ["total_citas"], ["clinica_id"])
    )
    verificar(
        "10. El administrador ve todas las clinicas",
        {1, 2}.issubset(clinicas(filasp)),
        str(clinicas(filasp)),
    )

    _, manipulado, _ = resultado(
        admin1.datos_grafico(
            dataset["id"], ["total_citas"], ["clinica_id"], donde="clinica_id = 2"
        )
    )
    verificar(
        "11. RLS gana a un filtro manipulado (admin1 no puede pedir la clinica 2)",
        2 not in clinicas(manipulado),
        str(clinicas(manipulado)),
    )

    _, manipulado2, _ = resultado(
        admin1.datos_grafico(
            dataset["id"],
            ["total_citas"],
            ["clinica_id"],
            filtros=[{"col": "clinica_id", "op": "==", "val": "2"}],
        )
    )
    verificar(
        "12. RLS gana a un filtro manipulado en el DSL de filtros",
        2 not in clinicas(manipulado2),
        str(clinicas(manipulado2)),
    )

    # Acceso directo al dataset (sin pasar por el dashboard) y a otro dataset
    ultimo = next(
        d for d in admin1.api("/dataset/").json()["result"]
        if d["table_name"] == "ultima_actualizacion"
    )
    sql_ultimo, filas_ultimo, _ = resultado(
        admin1.datos_grafico(ultimo["id"], [], ["clinica_id"])
    )
    verificar(
        "13. Acceso directo a otro dataset: tambien se aplica el RLS",
        clinicas(filas_ultimo) == {1} and "clinica_id = 1" in sql_ultimo,
        str(clinicas(filas_ultimo)),
    )
    directo = admin1.api(f"/dataset/{dataset['id']}")
    verificar(
        "14. El usuario de clinica puede leer la metadata del dataset autorizado",
        directo.status_code == 200,
        f"{directo.status_code}",
    )

    sqllab = admin1.pedir("GET", f"{BASE}/superset/sqllab/")
    verificar(
        "15. SQL Lab esta bloqueado para el usuario de clinica",
        sqllab.status_code in (302, 401, 403, 404),
        f"{sqllab.status_code}",
    )
    execute = admin1.api(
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
    verificar(
        "16. El usuario de clinica no puede ejecutar SQL contra el warehouse",
        execute.status_code == 403,
        f"{execute.status_code}: {execute.text[:120]}",
    )

    # Cache: la misma peticion para dos clinicas distintas no puede devolver lo mismo
    cache1 = admin1.datos_grafico(dataset["id"], ["total_citas"], ["clinica_id"])
    cache2 = admin2.datos_grafico(dataset["id"], ["total_citas"], ["clinica_id"])
    _, filas_cache1, cacheado1 = resultado(cache1)
    _, filas_cache2, cacheado2 = resultado(cache2)
    verificar(
        "17. No hay reutilizacion de cache entre clinicas",
        filas_cache1 != filas_cache2,
        "admin1 y admin2 recibieron lo mismo",
    )
    verificar(
        "18. No se sirven resultados cacheados (NullCache)",
        cacheado1 is None and cacheado2 is None,
        f"{cacheado1} / {cacheado2}",
    )

    anonimo = requests.get(f"{BASE}/superset/api/v1/dashboard/", timeout=30)
    verificar(
        "19. Sin sesion no se consultan los dashboards",
        anonimo.status_code in (302, 401, 403),
        f"{anonimo.status_code}",
    )

    # 19b. RLS aplicado en los cuatro indicadores (ningun indicador filtra otras clinicas)
    for ind_name, metricas in (
        ("tasa_ausentismo", ["SUM(ausentes)"]),
        ("tasa_cancelacion", ["SUM(canceladas)"]),
        ("anticipacion_promedio", ["SUM(horas_total)"]),
    ):
        _, filas_ind, _ = resultado(
            admin1.datos_grafico(datasets_by_name[ind_name], metricas, ["clinica_id"])
        )
        verificar(
            f"19b. RLS en indicador '{ind_name}': admin1 solo ve clinica 1",
            clinicas(filas_ind).issubset({1}),
            str(clinicas(filas_ind)),
        )

    # 19c-19e. Cuenta de clinica no puede editar datasets, reglas RLS ni conexiones (E2-10)
    edit_ds = admin1.api(
        f"/dataset/{dataset['id']}",
        metodo="PUT",
        cuerpo={"description": "intento no autorizado"},
    )
    verificar(
        "19c. Cuenta de clinica no puede modificar datasets",
        edit_ds.status_code in (401, 403, 404, 422),
        f"{edit_ds.status_code}",
    )

    rls_api = admin1.api("/rowlevelsecurity/")
    verificar(
        "19d. Cuenta de clinica no accede a administracion de reglas RLS",
        rls_api.status_code in (401, 403, 404),
        f"{rls_api.status_code}",
    )

    db_api = admin1.api("/database/")
    verificar(
        "19e. Cuenta de clinica no lista ni edita conexiones de base de datos",
        db_api.status_code in (401, 403, 404) or db_api.json().get("count", 0) == 0,
        f"{db_api.status_code}",
    )

    # 19f. Privacidad (E2-10): ninguna columna de PII de pacientes expuesta en datasets
    pii_prohibidas = {"paciente", "cedula", "identificacion", "telefono", "correo", "email", "notas"}
    cols_expuestas = set()
    for ds_id in datasets_by_name.values():
        meta = admin1.api(f"/dataset/{ds_id}").json().get("result", {})
        for col in meta.get("columns", []):
            cols_expuestas.add(col.get("column_name", "").lower())
    fugas_pii = sorted(c for c in cols_expuestas if any(p in c for p in pii_prohibidas))
    verificar(
        "19f. Privacidad: los datasets analiticos no exponen PII ni notas de pacientes",
        not fugas_pii,
        f"Columnas sensibles detectadas: {fugas_pii}",
    )

    # Persistencia: los assets y los datos siguen ahi despues de reiniciar Superset
    dashboards_antes = sorted(
        d["id"] for d in admin1.api("/dashboard/").json()["result"]
    )
    charts_antes = sorted(c["id"] for c in admin1.api("/chart/").json()["result"])
    reinicio = subprocess.run(
        ["docker", "compose", "restart", "superset"],
        capture_output=True,
        text=True,
    )
    healthy = esperar_superset() if reinicio.returncode == 0 else False
    verificar("20. Superset reinicia y vuelve a responder", healthy, reinicio.stderr[-200:])
    if healthy:
        despues = Cliente()
        despues.login("admin1")
        dashboards_despues = sorted(
            d["id"] for d in despues.api("/dashboard/").json()["result"]
        )
        charts_despues = sorted(c["id"] for c in despues.api("/chart/").json()["result"])
        verificar(
            "21. Los dashboards y graficos persisten tras el reinicio",
            dashboards_antes == dashboards_despues and charts_antes == charts_despues,
            f"{dashboards_antes} -> {dashboards_despues}; {charts_antes} -> {charts_despues}",
        )
        _, filas_persistidas, _ = resultado(
            despues.datos_grafico(dataset["id"], ["total_citas"], ["clinica_id"])
        )
        verificar(
            "22. Los datos siguen disponibles tras el reinicio",
            clinicas(filas_persistidas) == {1},
            str(clinicas(filas_persistidas)),
        )

    if fallos == 0:
        print("\nTodo paso.")
        sys.exit(0)
    print(f"\n{fallos} verificaciones fallaron.")
    sys.exit(1)


if __name__ == "__main__":
    main()