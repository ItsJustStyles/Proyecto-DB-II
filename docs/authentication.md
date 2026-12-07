# Guía de Generación y Uso de Tokens (Auth Proxy + Nginx)

En la arquitectura actual de **MediCitas**, **Keycloak** y las réplicas del backend (**FastAPI**) operan exclusivamente en la red interna de Docker (sin puertos expuestos hacia el exterior). Todo el tráfico externo ingresa por un único punto de entrada: el **API Gateway / Load Balancer (Nginx)** en `http://localhost` (puerto `80`).

---

## 1. ¿Cómo funciona el flujo de generación de tokens?

En lugar de que el cliente (Swagger UI, frontend o pruebas) solicite el token directamente a Keycloak (`keycloak:8080`, interno), el proceso pasa de forma segura por Nginx y el **Auth Proxy** del backend:

```text
Cliente (Swagger / App)
        │
        ▼  POST http://localhost/api/v1/auth/login  { username, password }
┌───────────────────┐
│   Nginx Gateway   │  (Puerto 80 - Balanceo Round Robin)
└─────────┬─────────┘
          │
          ▼
┌───────────────────┐
│  Backend FastAPI  │  (app-1 / app-2)
│   (Auth Proxy)    │
└─────────┬─────────┘
          │  POST http://keycloak:8080/realms/<realm>/protocol/openid-connect/token
          │  (Red interna de Docker)
          ▼
┌───────────────────┐
│     Keycloak      │  Valida credenciales y firma el JWT
└─────────┬─────────┘
          │
          ▼  Devuelve access_token + refresh_token
Cliente (Swagger / App)
```

---

## 2. Paso a paso para generar y usar un token en Swagger UI

1. **Abrir la documentación interactiva:**
   Ingresa en tu navegador a **`http://localhost/docs`**.

2. **Obtener el token (`POST /api/v1/auth/login`):**
   * Despliega el endpoint **`POST /api/v1/auth/login`** en la sección de **Autenticación**.
   * Haz clic en **Try it out** e ingresa las credenciales de un usuario registrado en tu realm de Keycloak:
     ```json
     {
       "username": "tu_usuario",
       "password": "tu_password"
     }
     ```
   * Haz clic en **Execute**.
   * El backend responderá con código **`200 OK`** y un JSON con la siguiente estructura:
     ```json
     {
       "access_token": "eyJhbGciOiJSUzI1NiIs...",
       "refresh_token": "eyJhbGciOiJIUzUxMiIs...",
       "expires_in": 300,
       "refresh_expires_in": 1800,
       "token_type": "Bearer"
     }
     ```

3. **Autorizar las peticiones en Swagger:**
   * Copia el valor de **`access_token`** (sin comillas).
   * Haz clic en el botón **Authorize** ubicado en la parte superior derecha de Swagger UI.
   * Pega el token en el campo `Value`, presiona **Authorize** y luego **Close**.

4. **Consumir endpoints protegidos:**
   * Ejecuta cualquier endpoint protegido (por ejemplo, `GET /api/v1/citas`).
   * Swagger enviará automáticamente el encabezado `Authorization: Bearer <access_token>`.
   * El backend validará la firma del JWT contra Keycloak mediante la red interna (`OIDC_JWKS_URL`), extraerá el `clinica_id` del token y aplicará **Row-Level Security (RLS)** en PostgreSQL.

---

## 3. Generación de token desde consola (PowerShell / cURL)

Si necesitas obtener el token desde scripts o terminal:

```powershell
$body = @{
    username = "tu_usuario"
    password = "tu_password"
} | ConvertTo-Json

$response = Invoke-RestMethod -Uri "http://localhost/api/v1/auth/login" `
    -Method Post `
    -ContentType "application/json" `
    -Body $body

$token = $response.access_token
```

Para hacer una petición autenticada usando ese `$token`:

```powershell
Invoke-RestMethod -Uri "http://localhost/api/v1/citas" `
    -Headers @{ Authorization = "Bearer $token" }
```

---

## 4. Renovación de tokens expirados (`POST /api/v1/auth/refresh`)

Cuando el `access_token` expire, no es necesario volver a enviar usuario y contraseña:

1. Envía una petición **`POST /api/v1/auth/refresh`** enviando el `refresh_token` recibido durante el login:
   ```json
   {
     "refresh_token": "eyJhbGciOiJIUzUxMiIs..."
   }
   ```
2. El backend solicitará un nuevo par de tokens a Keycloak por la red interna y los devolverá al cliente.

---

## 5. Variables de entorno clave involucradas

| Variable | Valor en Docker | Propósito |
| :--- | :--- | :--- |
| `GATEWAY_PORT` | `80` | Único puerto público expuesto por Nginx. |
| `KEYCLOAK_INTERNAL_TOKEN_URL` | `http://keycloak:8080/realms/${KEYCLOAK_REALM}/protocol/openid-connect/token` | Endpoint interno al que el Auth Proxy pide los tokens. |
| `OIDC_ISSUER` | `http://keycloak:8080/realms/${KEYCLOAK_REALM}` | Emisor esperado (`iss`) dentro del JWT firmado por Keycloak. |
| `OIDC_JWKS_URL` | `http://keycloak:8080/realms/${KEYCLOAK_REALM}/protocol/openid-connect/certs` | Llaves públicas internas usadas por FastAPI para verificar la firma del token. |
| `OIDC_CLIENT_ID` | `${KEYCLOAK_CLIENT_ID}` | Identificador del cliente configurado en Keycloak. |

---

## 6. Acceso a Superset

Superset usa el mismo Keycloak como proveedor OIDC, pero con su propio *client* (`medicitas-superset`). No hay usuarios locales con contraseña: el *bootstrap* crea las cuentas y el login redirige a Keycloak. Los grupos del *realm* se mapean a roles:

| Grupo de Keycloak | Rol de Superset | Alcance |
|---|---|---|
| `medicitas-superset_admin` | `Admin` | Todas las clínicas |
| `medicitas-superset_clinica_1` | `Gamma`, `Base`, `Clinica_1` | Solo clínica 1 |
| `medicitas-superset_clinica_2` | `Gamma`, `Base`, `Clinica_2` | Solo clínica 2 |
| `medicitas-superset_clinica_3` | `Gamma`, `Base`, `Clinica_3` | Solo clínica 3 |

Se entra en <http://localhost/superset/>. Las cuentas de clínica solo ven el dashboard y sus filtros; no tienen SQL Lab ni acceso a la conexión de base de datos. El detalle de RLS, caché y permisos está en [`docs/analytics/seguridad.md`](analytics/seguridad.md).