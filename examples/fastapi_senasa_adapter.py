"""Ejemplo real de adaptador FastAPI para consumir SOAP de SeNaSa.

Uso:
1) Exportar variables de entorno:
   - SENASA_WSDL_URL
   - SENASA_TIMEOUT_SECONDS (opcional, default 12)
2) Ejecutar:
   uvicorn examples.fastapi_senasa_adapter:app --reload --port 8080

Nota:
- Los nombres exactos de operaciones/campos pueden variar por versión de WSDL.
- Ajusta payloads y operaciones según el contrato oficial provisto por TI de SeNaSa.
"""

from __future__ import annotations

import os
from functools import lru_cache
from threading import Lock
from time import time
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from zeep import Client
from zeep.transports import Transport
from requests import Session


app = FastAPI(title="SeNaSa SOAP Adapter", version="1.0.0")


class SenasaConfig(BaseModel):
    wsdl_url: str
    timeout_seconds: int = 12


@lru_cache(maxsize=1)
def get_config() -> SenasaConfig:
    wsdl_url = os.getenv("SENASA_WSDL_URL", "").strip()
    if not wsdl_url:
        raise RuntimeError("SENASA_WSDL_URL es obligatorio")

    timeout_raw = os.getenv("SENASA_TIMEOUT_SECONDS", "12")
    try:
        timeout_seconds = int(timeout_raw)
    except ValueError:
        timeout_seconds = 12

    return SenasaConfig(wsdl_url=wsdl_url, timeout_seconds=timeout_seconds)


@lru_cache(maxsize=1)
def get_soap_client() -> Client:
    cfg = get_config()
    session = Session()
    session.verify = True  # TLS estricto
    transport = Transport(session=session, timeout=cfg.timeout_seconds)
    return Client(wsdl=cfg.wsdl_url, transport=transport)


class TokenCache:
    def __init__(self) -> None:
        self._lock = Lock()
        self._token: str | None = None
        self._expires_at: float = 0

    def get(self) -> str | None:
        with self._lock:
            if self._token and self._expires_at > time():
                return self._token
            self._token = None
            self._expires_at = 0
            return None

    def set(self, token: str, ttl_seconds: int = 1800) -> None:
        # margen de seguridad para renovación temprana
        safe_ttl = max(60, ttl_seconds - 60)
        with self._lock:
            self._token = token
            self._expires_at = time() + safe_ttl


TOKEN_CACHE = TokenCache()


class LoginRequest(BaseModel):
    cedula: str = Field(..., min_length=11, max_length=11)
    usuario_id: str
    password: str


class AfiliadoRequest(BaseModel):
    token: str | None = None
    documento: str


class PrevalidarRequest(BaseModel):
    token: str | None = None
    proveedor: str
    afiliado: str
    codigo_simon: str


class GenerarRequest(BaseModel):
    token: str | None = None
    tipo: str
    proveedor: str
    afiliado: str
    codigo_simon: str


def _extract_token(result: Any) -> str:
    # Dependiendo del WSDL, puede llegar como dict/objeto.
    if isinstance(result, dict):
        token = result.get("TOKEN") or result.get("token")
    else:
        token = getattr(result, "TOKEN", None) or getattr(result, "token", None)

    if not token:
        raise HTTPException(status_code=502, detail="No fue posible obtener TOKEN desde SeNaSa")

    return str(token)


def _soap_call(operation_name: str, **kwargs: Any) -> Any:
    try:
        client = get_soap_client()
        operation = getattr(client.service, operation_name)
        return operation(**kwargs)
    except HTTPException:
        raise
    except Exception as exc:  # errores SOAP/transporte
        raise HTTPException(
            status_code=502,
            detail={
                "error": "SOAP_UPSTREAM_ERROR",
                "operation": operation_name,
                "message": str(exc),
            },
        ) from exc


def _resolve_token(candidate: str | None) -> str:
    if candidate:
        return candidate
    cached = TOKEN_CACHE.get()
    if cached:
        return cached
    raise HTTPException(status_code=401, detail="TOKEN requerido o inexistente en caché")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/senasa/login")
def login(payload: LoginRequest) -> dict[str, Any]:
    response = _soap_call(
        "Validar",
        cedula=payload.cedula,
        usuarioID=payload.usuario_id,
        password=payload.password,
    )
    token = _extract_token(response)
    TOKEN_CACHE.set(token)
    return {"token": token, "cached": True}


@app.post("/senasa/afiliados/consultar")
def consultar_afiliado(payload: AfiliadoRequest) -> dict[str, Any]:
    token = _resolve_token(payload.token)
    response = _soap_call(
        "ConsultarAfiliado",
        token=token,
        cedulaONss=payload.documento,
    )
    # Normalización mínima para API interna
    if isinstance(response, dict):
        data = response
    else:
        data = {
            "nss": getattr(response, "NSS", None),
            "regimen": getattr(response, "Regimen", None),
            "estado": getattr(response, "Estado", None),
            "nombre": getattr(response, "Nombre", None),
        }
    return {"result": data}


@app.post("/senasa/autorizaciones/prevalidar")
def prevalidar(payload: PrevalidarRequest) -> dict[str, Any]:
    token = _resolve_token(payload.token)
    response = _soap_call(
        "ValidarAutorizacion",
        token=token,
        proveedo=payload.proveedor,
        cedulaONss=payload.afiliado,
        codigoSimon=payload.codigo_simon,
    )
    return {"result": response}


@app.post("/senasa/autorizaciones/generar")
def generar(payload: GenerarRequest) -> dict[str, Any]:
    token = _resolve_token(payload.token)

    operation = (
        "GenerarAutorizacionLaboratorio"
        if payload.tipo.upper() == "LABORATORIO"
        else "GenerarAutorizacionConsulta"
    )

    response = _soap_call(
        operation,
        token=token,
        proveedo=payload.proveedor,
        cedulaONss=payload.afiliado,
        codigoSimon=payload.codigo_simon,
    )
    return {"result": response}
