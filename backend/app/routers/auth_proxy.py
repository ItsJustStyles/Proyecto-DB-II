import os
import httpx
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

router = APIRouter(prefix="/auth", tags=["Autenticación"])

KEYCLOAK_TOKEN_URL = os.getenv(
    "KEYCLOAK_INTERNAL_TOKEN_URL",
    f"http://keycloak:8080/realms/{os.getenv('KEYCLOAK_REALM', 'medicitas')}/protocol/openid-connect/token",
)
CLIENT_ID = os.getenv("OIDC_CLIENT_ID", "medicitas-api")
CLIENT_SECRET = os.getenv("OIDC_CLIENT_SECRET", "")


class LoginRequest(BaseModel):
    username: str
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


@router.post("/login")
async def login(payload: LoginRequest):
    data = {
        "grant_type": "password",
        "client_id": CLIENT_ID,
        "username": payload.username,
        "password": payload.password,
    }
    if CLIENT_SECRET:
        data["client_secret"] = CLIENT_SECRET

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(KEYCLOAK_TOKEN_URL, data=data)

    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales inválidas o error al autenticar con Keycloak",
        )

    token_data = resp.json()
    return {
        "access_token": token_data["access_token"],
        "refresh_token": token_data.get("refresh_token"),
        "expires_in": token_data.get("expires_in"),
        "token_type": token_data.get("token_type", "Bearer"),
    }


@router.post("/refresh")
async def refresh_token(payload: RefreshRequest):
    data = {
        "grant_type": "refresh_token",
        "client_id": CLIENT_ID,
        "refresh_token": payload.refresh_token,
    }
    if CLIENT_SECRET:
        data["client_secret"] = CLIENT_SECRET

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(KEYCLOAK_TOKEN_URL, data=data)

    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token inválido o expirado",
        )

    return resp.json()