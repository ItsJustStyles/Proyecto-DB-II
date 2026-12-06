"""Inicializacion idempotente de Superset: assets, permisos y RLS por clinica."""

import json
import os
from pathlib import Path

import yaml
from superset.app import create_app

# Los modelos de Superset exigen que la app este creada antes de importarlos.
app = create_app("superset_config")

from superset import db, security_manager  # noqa: E402
from superset.commands.chart.importers.v1 import ImportChartsCommand  # noqa: E402
from superset.commands.dashboard.importers.v1 import (  # noqa: E402
    ImportDashboardsCommand,
)
from superset.commands.database.importers.v1 import (  # noqa: E402
    ImportDatabasesCommand,
)
from superset.commands.dataset.importers.v1 import ImportDatasetsCommand  # noqa: E402
from superset.connectors.sqla.models import (  # noqa: E402
    RowLevelSecurityFilter,
    SqlaTable,
)
from superset.models.core import Database  # noqa: E402
from superset.models.dashboard import Dashboard  # noqa: E402
from superset.models.slice import Slice  # noqa: E402
from superset.utils.core import (  # noqa: E402
    RowLevelSecurityFilterType,
    override_user,
)

ASSETS_DIR = Path(os.environ.get("SUPERSET_ASSETS_DIR", "/app/medicitas/assets"))
SQL_DIR = Path(
    os.environ.get("INDICATOR_SQL_DIR", "/app/medicitas/sql/indicadores")
)
SPARK_THRIFT_URI = os.environ.get(
    "SPARK_THRIFT_URI", "hive://spark@spark-thrift-server:10000/medicitas_dw"
)
RLS_GROUP_KEY = "medicitas_clinica"
CLINICAS = (1, 2, 3)

DATASET_SQL_FILES = {
    "citas_por_estado": "a_citas_por_estado.sql",
    "tasa_ausentismo": "b_tasa_ausentismo.sql",
    "tasa_cancelacion": "c_tasa_cancelacion.sql",
    "anticipacion_promedio": "d_anticipacion_promedio.sql",
    "ultima_actualizacion": "e_ultima_actualizacion.sql",
}

CHART_UUIDS = {
    "citas_por_estado": "490d06d7-05f1-5f2e-9286-6ea039c8d69d",
    "tasa_ausentismo": "017ac6dc-8943-5b32-870e-6d6ca2ae79ba",
    "tasa_cancelacion": "b3a70970-fa67-5280-8833-3027689d502c",
    "anticipacion_promedio": "7daa8f6e-a100-5c72-aa37-e6de96123ed1",
    "ultima_actualizacion": "5f59e5d7-9bcf-5b63-90d1-0c4e76506c30",
}
INDICADOR_NAMES = (
    "citas_por_estado",
    "tasa_ausentismo",
    "tasa_cancelacion",
    "anticipacion_promedio",
)


def load_assets():
    """Lee los YAML y les inyecta la URI real y el SQL canonico de indicadores."""
    contents = {}
    configs = {}
    for path in sorted(ASSETS_DIR.rglob("*.yaml")):
        relative = path.relative_to(ASSETS_DIR).as_posix()
        contents[relative] = path.read_text(encoding="utf-8")
        configs[relative] = yaml.safe_load(contents[relative])

    database_config = configs["databases/medicitas_dw.yaml"]
    database_config["sqlalchemy_uri"] = SPARK_THRIFT_URI
    contents["databases/medicitas_dw.yaml"] = yaml.safe_dump(
        database_config, sort_keys=False
    )

    for relative, config in configs.items():
        if not relative.startswith("datasets/"):
            continue
        sql_file = DATASET_SQL_FILES[config["table_name"]]
        config["sql"] = (SQL_DIR / sql_file).read_text(encoding="utf-8").strip()
        contents[relative] = yaml.safe_dump(config, sort_keys=False)

    return contents, configs


def ensure_role(name):
    role = security_manager.find_role(name)
    if role is None:
        role = security_manager.add_role(name)
    return role


def revoke_permission(role, permission_name, view_menu_name):
    """Quita de un rol el permiso indicado, si lo tiene (idempotente)."""
    permiso = security_manager.find_permission_view_menu(
        permission_name, view_menu_name
    )
    if permiso is not None and permiso in role.permissions:
        role.permissions.remove(permiso)
        db.session.flush()


def ensure_user(username, first_name, last_name, email, roles):
    user = security_manager.find_user(username=username)
    if user is None:
        user = security_manager.add_user(
            username,
            first_name,
            last_name,
            email,
            roles,
            "solo-oidc",
        )
        if not user:
            raise RuntimeError(f"No se pudo crear el usuario {username}")
    else:
        user.first_name = first_name
        user.last_name = last_name
        user.email = email
        user.roles = roles
        user.active = True
    return user


def import_assets():
    """Importa base, datasets, graficos y dashboard con UUID estables."""
    contents, _ = load_assets()
    ImportDatabasesCommand(contents, overwrite=True).run()
    ImportDatasetsCommand(contents, overwrite=True).run()
    ImportChartsCommand(contents, overwrite=True).run()
    ImportDashboardsCommand(contents, overwrite=True).run()


def configure_permissions(datasets, clinic_roles):
    """Cada rol de clinica accede solo a los cinco datasets del dashboard."""
    for clinic_role in clinic_roles.values():
        permissions = [
            security_manager.add_permission_view_menu(
                "datasource_access", dataset.get_perm()
            )
            for dataset in datasets
        ]
        clinic_role.permissions = permissions
    db.session.flush()


def sync_rls(dataset, clinic_roles, base_role):
    """Reglas OR con el mismo group_key: Base (deny-all) + clinica_id = N."""
    reglas = [
        (
            f"medicitas_base_{dataset.table_name}",
            base_role,
            "1 = 0",
            "Deniega por defecto a cualquier usuario sin rol Clinica",
        )
    ]
    reglas += [
        (
            f"medicitas_clinica_{clinica_id}_{dataset.table_name}",
            clinic_role,
            f"clinica_id = {clinica_id}",
            f"Limita los datos a la clinica {clinica_id}",
        )
        for clinica_id, clinic_role in clinic_roles.items()
    ]

    for name, role, clause, description in reglas:
        regla = (
            db.session.query(RowLevelSecurityFilter).filter_by(name=name).one_or_none()
        )
        if regla is None:
            regla = RowLevelSecurityFilter(name=name)
        regla.description = description
        regla.filter_type = RowLevelSecurityFilterType.REGULAR
        regla.group_key = RLS_GROUP_KEY
        regla.clause = clause
        regla.roles = [role]
        regla.tables = [dataset]
    db.session.flush()


def sync_dashboard(dashboard, charts, clinic_roles):
    """Aplica el alcance de los filtros nativos y los roles del dashboard."""
    metadata = json.loads(dashboard.json_metadata or "{}")
    indicadores = [charts[name].id for name in INDICADOR_NAMES]
    ultimo = charts["ultima_actualizacion"].id

    filtros = metadata.get("native_filter_configuration", [])
    filter_scopes = {}
    for filtro in filtros:
        filtro_id = filtro["id"]
        filtro["chartsInScope"] = indicadores
        filtro["scope"] = {"rootPath": ["ROOT_ID"], "excluded": [ultimo]}
        for chart_id in indicadores:
            filter_scopes.setdefault(str(chart_id), {})[filtro_id] = {
                "scope": ["ROOT_ID"],
                "immune": [],
            }
    metadata["filter_scopes"] = filter_scopes

    dashboard.json_metadata = json.dumps(metadata)
    dashboard.roles = clinic_roles
    dashboard.published = True
    db.session.flush()


def main():
    with app.app_context():
        admin_role = ensure_role("Admin")
        gamma_role = ensure_role("Gamma")
        # Las cuentas de clinica no deben listar ni leer las conexiones de base de datos.
        revoke_permission(gamma_role, "can_read", "Database")
        base_role = ensure_role("Base")
        clinic_roles = {
            clinica_id: ensure_role(f"Clinica_{clinica_id}")
            for clinica_id in CLINICAS
        }

        admin = ensure_user(
            "medicitas_bootstrap",
            "MediCitas",
            "Bootstrap",
            "bootstrap@medicitas.local",
            [admin_role],
        )
        with override_user(admin, force=True):
            import_assets()
        db.session.commit()

        database = db.session.query(Database).filter_by(
            uuid="6f9fe7b1-719c-5c52-815e-c4654f1452a0"
        ).one()
        datasets = [
            db.session.query(SqlaTable).filter_by(uuid=uuid).one()
            for uuid in (
                "53d83d5f-916b-5dd7-a038-2184d04a289e",
                "f28054ed-d150-5300-8df7-d4e92c90db3a",
                "6975a9a0-4db0-5059-8c27-42363cdc8656",
                "39a264d9-6f56-54ca-8088-be7e0c12faf8",
                "12bfe073-0c18-591f-ab59-72b069542a30",
            )
        ]
        charts = {
            name: db.session.query(Slice).filter_by(uuid=uuid).one()
            for name, uuid in CHART_UUIDS.items()
        }

        dashboard = db.session.query(Dashboard).filter_by(
            uuid="d537c66a-f68f-54ca-bf1f-139853ff6598"
        ).one()
        sync_dashboard(dashboard, charts, list(clinic_roles.values()))

        for dataset in datasets:
            sync_rls(dataset, clinic_roles, base_role)
        configure_permissions(datasets, clinic_roles)

        ensure_user(
            "plataforma",
            "Plataforma",
            "MediCitas",
            "plataforma@medicitas.example",
            [admin_role],
        )
        ensure_user(
            "admin1",
            "Admin1",
            "MediCitas",
            "admin1@medicitas.example",
            [gamma_role, base_role, clinic_roles[1]],
        )
        ensure_user(
            "admin2",
            "Admin2",
            "MediCitas",
            "admin2@medicitas.example",
            [gamma_role, base_role, clinic_roles[2]],
        )

        db.session.commit()

        resultado = database.get_df("SELECT 1 AS ok")
        if resultado.empty or int(resultado.iloc[0]["ok"]) != 1:
            raise RuntimeError("La conexion de Superset con Spark Thrift no funciona")
        print(
            "Superset inicializado: 5 datasets, 5 graficos, dashboard, roles y RLS"
        )


if __name__ == "__main__":
    main()
