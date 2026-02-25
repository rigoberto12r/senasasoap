# Guía de consumo: Integración ASAS–SeNaSa (API SOAP) para PSS

Esta guía está orientada a **consumo e implementación real** desde un sistema clínico/hospitalario (HIS, ERP, POS médico, LIS).

## 1) Objetivo operativo

Integrar tu plataforma con SeNaSa para:

- Consultar afiliados.
- Prevalidar cobertura de procedimientos.
- Generar autorizaciones.
- Consultar autorizaciones por NAP.

## 2) Flujo mínimo de consumo (obligatorio)

```text
1. Validar (login) -> TOKEN
2. ConsultarAfiliado
3. ValidarAutorizacion (pre-check)
4. GenerarAutorizacionConsulta o GenerarAutorizacionLaboratorio
5. ConsultarAutorizacion (auditoría/reconciliación)
```

> Regla: sin `TOKEN` vigente no debes llamar métodos de negocio.

## 3) Métodos SOAP a consumir

### 3.1 `Validar`
**Entrada:** Cédula + UsuarioID + Password  
**Salida:** TOKEN

Uso recomendado:

- Renovar token por expiración o respuesta `TokenInvalido`.
- Cachear token en memoria distribuida (ej. Redis) con margen de seguridad.

### 3.2 `ConsultarAfiliado`
**Entrada:** TOKEN + Cédula/NSS  
**Salida esperada:** NSS, régimen, estado del afiliado, datos básicos.

### 3.3 `ValidarAutorizacion`
**Entrada:** TOKEN + proveedor/PSS + procedimiento SIMON + afiliado  
**Salida:** estado de cobertura previa y observaciones.

### 3.4 `GenerarAutorizacionConsulta` / `GenerarAutorizacionLaboratorio`
**Entrada:** datos clínico-administrativos + TOKEN  
**Salida:** NAP, cobertura, copago, detalle de aprobación/rechazo.

### 3.5 `ConsultarAutorizacion`
**Entrada:** TOKEN + NAP  
**Salida:** detalle de autorización para facturación y auditoría.

## 4) Estados de negocio que debes mapear

Mapear explícitamente en tu backend:

- `EnCobertura`
- `NoCobertura`
- `CodigoInvalido`
- `TokenInvalido`
- `ProcedimientoYaRealizado`

Sugerencia práctica de mapeo interno:

- `EnCobertura` -> `APPROVED`
- `NoCobertura`, `CodigoInvalido` -> `REJECTED`
- `TokenInvalido` -> `RETRY_AFTER_REAUTH`
- `ProcedimientoYaRealizado` -> `REVIEW_REQUIRED`

## 5) Contrato interno recomendado (SOAP -> JSON)

Aunque SeNaSa sea SOAP, expón JSON interno en tu plataforma:

### 5.1 `POST /senasa/login`
```json
{
  "cedula": "00112345678",
  "usuarioId": "PSS_USER",
  "password": "***"
}
```

Respuesta:
```json
{
  "token": "TOKEN_CIFRADO",
  "expiresIn": 3600
}
```

### 5.2 `POST /senasa/afiliados/consultar`
```json
{
  "token": "TOKEN_CIFRADO",
  "documento": "00112345678"
}
```

Respuesta:
```json
{
  "nss": "12345678901",
  "regimen": "CONTRIBUTIVO",
  "estado": "ACTIVO",
  "nombre": "NOMBRE APELLIDO"
}
```

### 5.3 `POST /senasa/autorizaciones/prevalidar`
```json
{
  "token": "TOKEN_CIFRADO",
  "proveedor": "PSS001",
  "afiliado": "00112345678",
  "codigoSimon": "LAB123"
}
```

Respuesta:
```json
{
  "estado": "EnCobertura",
  "coberturaPdss": 100,
  "copago": 0
}
```

### 5.4 `POST /senasa/autorizaciones/generar`
```json
{
  "token": "TOKEN_CIFRADO",
  "tipo": "LABORATORIO",
  "proveedor": "PSS001",
  "afiliado": "00112345678",
  "codigoSimon": "LAB123"
}
```

Respuesta:
```json
{
  "nap": "NAP-2026-00001234",
  "estado": "EnCobertura",
  "coberturaPlan": 100,
  "copago": 0
}
```

## 6) Plantilla SOAP (referencial)

> Nota: ajusta namespaces, método y estructura exacta al WSDL vigente entregado por TI de SeNaSa.

```xml
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:ars="https://arssenasa.gob.do/">
  <soapenv:Header/>
  <soapenv:Body>
    <ars:Validar>
      <ars:cedula>00112345678</ars:cedula>
      <ars:usuarioID>PSS_USER</ars:usuarioID>
      <ars:password>***</ars:password>
    </ars:Validar>
  </soapenv:Body>
</soapenv:Envelope>
```

## 7) Requisitos técnicos no negociables

- Confirmar endpoints y WSDL activos con TI de SeNaSa (no asumir documentos antiguos).
- Definir timeout por operación (ej. 8–15s según operación).
- Implementar reintentos con backoff en fallas transitorias.
- Aplicar idempotencia para generación de autorizaciones.
- Log transaccional por NAP (con enmascarado de datos sensibles).
- TLS estricto y secretos en vault.

## 8) Arquitectura recomendada para SaaS

```text
Frontend
   |
Backend API (REST/GraphQL)
   |
Servicio Integrador SeNaSa (adaptador SOAP)
   |
SeNaSa SOAP
```

El adaptador centraliza:

- Token management.
- Transformación SOAP/XML ↔ JSON.
- Normalización de errores de negocio y técnicos.
- Observabilidad (trazas por afiliado, NAP, proveedor).

## 9) Checklist de salida a producción

- [ ] Credenciales oficiales aprobadas (UsuarioID/Password/PSS).
- [ ] WSDL/URL de producción confirmados por SeNaSa.
- [ ] Pruebas E2E del flujo completo (login -> afiliado -> prevalidar -> generar -> consultar).
- [ ] Simulación de contingencia por caída de servicio externo.
- [ ] Matriz de errores funcionales implementada.
- [ ] Validación de seguridad y auditoría.

## 10) Conclusión práctica

La integración es viable y vigente en RD, pero su éxito depende de tratarla como integración crítica: **adaptador interno, resiliencia, seguridad y trazabilidad completa** para reducir rechazos y acelerar facturación.

## 11) Ejemplo real en Python (FastAPI) consumiendo SOAP

Se incluye un ejemplo funcional en:

- `examples/fastapi_senasa_adapter.py`

Qué trae el ejemplo:

- Cliente SOAP con `zeep` y timeout configurable.
- Endpoint `POST /senasa/login` que llama `Validar` y cachea token en memoria.
- Endpoints para `ConsultarAfiliado`, `ValidarAutorizacion` y `GenerarAutorizacion*`.
- Manejo básico de errores upstream (SOAP) con respuesta HTTP 502.

Dependencias sugeridas:

```bash
pip install fastapi uvicorn zeep requests pydantic
```

Ejecución:

```bash
export SENASA_WSDL_URL="https://<endpoint-vigente>?wsdl"
export SENASA_TIMEOUT_SECONDS="12"
uvicorn examples.fastapi_senasa_adapter:app --reload --port 8080
```

> Importante: ajusta nombres exactos de operaciones/campos según el WSDL oficial de tu ambiente (QA/PROD) provisto por TI de SeNaSa.
