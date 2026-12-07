import logging
import os
from urllib.parse import urlencode

from flask_appbuilder.security.manager import AUTH_OAUTH
from superset.config import *  # noqa: F403
from superset.security.manager import SupersetSecurityManager

logger = logging.getLogger(__name__)


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


SUPERSET_SECRET_KEY = _env(
    "SUPERSET_SECRET_KEY", "medicitas-superset-local-secret-change-in-production"
)
SQLALCHEMY_DATABASE_URI = _env(
    "SUPERSET_METADATA_DB_URL",
    "postgresql+psycopg2://superset:superset@superset_db:5432/superset",
)
SQLALCHEMY_TRACK_MODIFICATIONS = False

APPLICATION_ROOT = _env("SUPERSET_APP_ROOT", "/superset").rstrip("/")
PUBLIC_URL = _env("SUPERSET_PUBLIC_URL", "http://localhost/superset/").rstrip("/")
STATIC_ASSETS_PREFIX = APPLICATION_ROOT
ENABLE_PROXY_FIX = True
PROXY_FIX_CONFIG = {"x_for": 1, "x_proto": 1, "x_host": 1}
ROW_LIMIT = 10000
ENABLE_ACCESS_REQUEST = False

KEYCLOAK_PUBLIC_URL = _env("KEYCLOAK_PUBLIC_URL", "http://localhost").rstrip("/")
KEYCLOAK_INTERNAL_URL = _env("KEYCLOAK_INTERNAL_URL", "http://keycloak:8080").rstrip("/")
KEYCLOAK_REALM = _env("KEYCLOAK_REALM", "medicitas")
OIDC_CLIENT_ID = _env("SUPERSET_OIDC_CLIENT_ID", "medicitas-superset")
OIDC_CLIENT_SECRET = _env("SUPERSET_OIDC_CLIENT_SECRET", "")
OIDC_ISSUER = f"{KEYCLOAK_PUBLIC_URL}/realms/{KEYCLOAK_REALM}"
OIDC_INTERNAL_BASE = f"{KEYCLOAK_INTERNAL_URL}/realms/{KEYCLOAK_REALM}"

AUTH_TYPE = AUTH_OAUTH
ENABLE_OAUTH = True
AUTH_USER_REGISTRATION = False
AUTH_ROLES_SYNC_AT_LOGIN = True
AUTH_ROLES_MAPPING = {
    "medicitas-superset_admin": ["Admin"],
    "medicitas-superset_clinica_1": ["Gamma", "Base", "Clinica_1"],
    "medicitas-superset_clinica_2": ["Gamma", "Base", "Clinica_2"],
    "medicitas-superset_clinica_3": ["Gamma", "Base", "Clinica_3"],
}

OAUTH_PROVIDERS = [
    {
        "name": "keycloak",
        "token_key": "access_token",
        "icon": "fa-key",
        "remote_app": {
            "client_id": OIDC_CLIENT_ID,
            "client_secret": OIDC_CLIENT_SECRET,
            "api_base_url": f"{OIDC_INTERNAL_BASE}/protocol/",
            "server_metadata_url": (
                f"{OIDC_INTERNAL_BASE}/.well-known/openid-configuration"
            ),
            "authorize_url": (
                f"{KEYCLOAK_PUBLIC_URL}/realms/{KEYCLOAK_REALM}"
                "/protocol/openid-connect/auth"
            ),
            "client_kwargs": {
                "scope": "openid email profile",
                "code_challenge_method": "S256",
                "timeout": 10,
            },
        },
    }
]

LOGOUT_REDIRECT_URL = (
    f"{KEYCLOAK_PUBLIC_URL}/realms/{KEYCLOAK_REALM}/protocol/openid-connect/logout?"
    + urlencode(
        {
            "client_id": OIDC_CLIENT_ID,
            "post_logout_redirect_uri": f"{PUBLIC_URL}/",
        }
    )
)

SESSION_COOKIE_NAME = "medicitas_superset_session"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = False

# RLS depends on the identity of the current user; never reuse chart results.
CACHE_CONFIG = {"CACHE_TYPE": "NullCache"}
DATA_CACHE_CONFIG = {"CACHE_TYPE": "NullCache"}
FILTER_STATE_CACHE_CONFIG = {"CACHE_TYPE": "NullCache"}
EXPLORE_FORM_DATA_CACHE_CONFIG = {"CACHE_TYPE": "NullCache"}
DASHBOARD_POSITION_DATA_CACHE_CONFIG = {"CACHE_TYPE": "NullCache"}
THUMBNAIL_CACHE_CONFIG = {"CACHE_TYPE": "NullCache"}

SQLLAB_CTAS = False
SQLLAB_CVAS = False
SQLLAB_DML = False


class MedicitasSecurityManager(SupersetSecurityManager):
    def auth_user_oauth(self, userinfo):
        groups = set(userinfo.get("role_keys", []))
        allowed_groups = set(AUTH_ROLES_MAPPING)
        clinic_groups = {
            group for group in groups if group.startswith("medicitas-superset_clinica_")
        }
        if not groups.intersection(allowed_groups):
            logger.warning("Login OIDC rechazado: grupo no autorizado")
            return None
        if len(clinic_groups) > 1:
            logger.warning("Login OIDC rechazado: usuario en varias clinicas")
            return None
        return super().auth_user_oauth(userinfo)


CUSTOM_SECURITY_MANAGER = MedicitasSecurityManager
