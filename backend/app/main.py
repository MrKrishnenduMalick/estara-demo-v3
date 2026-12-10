"""The ESTARA API: one FastAPI app for the dashboard, the website, Vapi and the scheduler."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import auth
from app.routers import admin, crm, imports, integrations, knowledge, ops, properties, public
from app.settings import get_settings
from app.vapi import gateway


def create_app() -> FastAPI:
    s = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    app = FastAPI(
        title="ESTARA API",
        version="1.0.0",
        docs_url=None if s.environment == "production" else "/api/docs",
        openapi_url=None if s.environment == "production" else "/api/openapi.json",
        redoc_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # noqa: ANN001, ANN202
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response

    @app.exception_handler(RequestValidationError)
    async def validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = sorted({".".join(str(x) for x in e["loc"][1:]) or "body" for e in exc.errors()})
        return JSONResponse({"detail": f"Check these fields: {', '.join(fields)}"}, 422)

    for r in (
        admin.health,
        auth.router,
        properties.router,
        properties.public,
        public.router,
        imports.router,
        crm.router,
        ops.router,
        admin.router,
        integrations.router,
        knowledge.router,
        gateway.router,
    ):
        app.include_router(r)
    return app


app = create_app()
