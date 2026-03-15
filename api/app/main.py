# app/main.py
import os
import sys
import json
import jwt
import asyncio
import logging
import time
import uuid
from typing import Dict, Set, Optional, List

from fastapi import (
    FastAPI,
    Depends,
    HTTPException,
    Request,
    Query,
    WebSocket,
    WebSocketDisconnect,
    Header,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse, Response
from fastapi.exception_handlers import http_exception_handler
from starlette.status import HTTP_401_UNAUTHORIZED
from starlette.middleware.base import BaseHTTPMiddleware

from sqlalchemy import func, case, select, text
from sqlalchemy.orm import Session

from pydantic import BaseModel

from datetime import datetime, timezone, timedelta

from .db import get_db, engine, SessionLocal
from .models import (
    Base,
    User,
    Thread,
    Message,
    Contact,
    ContactTag,
    ContactNote,
    ContactReminder,
    Tenant,
    Agent,
    TenantFeature,
    TenantUserInvite,
    Plan,
    PlanFeature,
    PlanLimit,
    TenantPlan,
    TenantLimitOverride,
    TenantBilling,
    TenantSettings,
)
from .schemas import (
    LoginRequest,
    LoginResponse,
    MessageCreate,
    MessageRead,
    ThreadCreate,
    ThreadUpdate,
    TenantOut,
    BrandingOut,
)
from .auth import create_token, verify_password, hash_password, get_current_user, require_feature, check_feature, get_user_role, invalidate_user_sessions, count_platform_admins
from app.routers.billing import require_active_subscription

from .services.llm_service import run_llm
from .providers import twilio as twilio_provider
from .providers import meta as meta_provider
from .providers import send_text as whatsapp_send_text, send_media as whatsapp_send_media
from .providers.zapi import is_zapi_group_message
from .realtime import hub


async def _send_text_via_provider(provider_name: str, to_e164: str, body: str) -> None:
    """Envia texto pelo provider correto (META usa meta_provider; Twilio/Z-API usam o ativo)."""
    to_clean = (to_e164 or "").strip()
    if to_clean and not to_clean.startswith("+"):
        to_clean = "+" + to_clean.lstrip("+")
    if not to_clean:
        return
    if provider_name == "META":
        to_digits = to_clean.lstrip("+")
        await meta_provider.send_text(to_digits, body)
    else:
        await asyncio.to_thread(whatsapp_send_text, to_clean, body, "BOT")


async def _send_media_via_provider(provider_name: str, to_e164: str, media_url: str, media_type: str, filename: Optional[str] = None) -> None:
    """Envia mídia pelo provider correto. META: envia via meta_provider se disponível, senão link em texto."""
    to_clean = (to_e164 or "").strip()
    if to_clean and not to_clean.startswith("+"):
        to_clean = "+" + to_clean.lstrip("+")
    if not to_clean:
        return
    if provider_name == "META":
        to_digits = to_clean.lstrip("+")
        await meta_provider.send_media(to_digits, media_url, media_type or "document", filename)
    else:
        await asyncio.to_thread(whatsapp_send_media, to_clean, media_url, media_type, "BOT")

# Rate-limit da mensagem "Recebi sua mídia" (máx. 1x a cada 10 min por número, chave normalizada)
_processing_msg_sent_at: Dict[str, float] = {}
_PROCESSING_MSG_TTL_SECONDS = 600

# Human takeover + auto-resume (Z-API)
HUMAN_TAKEOVER_LOCK_MINUTES = int(os.getenv("HUMAN_TAKEOVER_LOCK_MINUTES", "45"))
HUMAN_AUTO_RESUME_USER_WAIT_MINUTES = int(os.getenv("HUMAN_AUTO_RESUME_USER_WAIT_MINUTES", "15"))

# Mensagem de apresentação enviada na primeira interação do dia (cliente pediu texto fixo)
WELCOME_MESSAGE_FIRST_DAY = (
    "Oi! Seja bem-vindo(a) ao atendimento.\n\n"
    "Como posso te ajudar hoje?"
)

# Catálogo global (fallback quando agent.settings não define catalog_config)
DEFAULT_CATALOG_FILES: Dict[str, Dict[str, Optional[str]]] = {
    "agendas_femininas": {
        "pdf": "Catalogo agendas femininas.pdf",
        "image": "modelos-de-pagina.jpeg",
    },
    "velas_aromatizadores": {
        "pdf": "Catálogo velas e aromatizadores.pdf",
        "image": None,
    },
}


def get_catalog_config_for_agent(agent) -> Dict[str, Dict[str, Optional[str]]]:
    """Retorna catalog_config do agent.settings se válido, senão DEFAULT_CATALOG_FILES."""
    s = getattr(agent, "settings", None)
    if not isinstance(s, dict):
        return DEFAULT_CATALOG_FILES
    cfg = s.get("catalog_config")
    if not isinstance(cfg, dict):
        return DEFAULT_CATALOG_FILES
    return cfg


def resolve_catalog_files(agent, slug: str) -> Optional[Dict[str, Optional[str]]]:
    """Retorna o mapeamento {pdf, image} para o slug do catálogo do agente, ou None."""
    config = get_catalog_config_for_agent(agent)
    return config.get(slug) if isinstance(config.get(slug), dict) else None


def build_agent_context(agent, db: Session) -> dict:
    """
    Monta o contexto operacional do agente: tenant, owner, prompt, welcome, blocklist, no_automation.
    Usado no fluxo central para evitar espalhamento de lógica.
    """
    tenant = getattr(agent, "tenant", None) or db.get(Tenant, getattr(agent, "tenant_id", None))
    owner = getattr(agent, "owner", None)
    if not owner:
        owner_email = os.getenv("INBOX_OWNER_EMAIL", "Admin")
        owner = db.query(User).filter(User.email == owner_email).first()
        if not owner:
            owner = User(email=owner_email, password_hash=hash_password("Admin"))
            db.add(owner)
            db.commit()
            db.refresh(owner)
    blocklist_override = None
    no_automation_override = None
    s = getattr(agent, "settings", None)
    if isinstance(s, dict):
        if s.get("blocklist_e164"):
            raw = s["blocklist_e164"]
            if isinstance(raw, str):
                raw = [x.strip() for x in raw.split(",") if x.strip()]
            blocklist_override = {_normalize_phone(n) for n in (raw or []) if _normalize_phone(n)}
        if s.get("no_automation_e164"):
            raw = s["no_automation_e164"]
            if isinstance(raw, str):
                raw = [x.strip() for x in raw.split(",") if x.strip()]
            no_automation_override = {_normalize_phone(n) for n in (raw or []) if _normalize_phone(n)}
    prompt_text = (getattr(agent, "prompt_text", None) or "").strip() or None
    welcome_message = (getattr(agent, "welcome_message", None) or "").strip() or WELCOME_MESSAGE_FIRST_DAY
    return {
        "tenant": tenant,
        "agent": agent,
        "owner": owner,
        "prompt_text": prompt_text,
        "welcome_message": welcome_message,
        "blocklist_override": blocklist_override,
        "no_automation_override": no_automation_override,
    }

# -----------------------------
# Logging: configurar explicitamente para que logger.info() da aplicação
# (app.main, services, etc.) apareça no stdout do container.
# Uvicorn configura apenas seus próprios loggers; o root fica em WARNING
# e sem handler, então logs da app eram descartados.
# Nível controlado por LOG_LEVEL (default INFO); formato com timestamp e logger name.
# -----------------------------
_log_level_name = os.getenv("LOG_LEVEL", "INFO").strip().upper()
_log_level = getattr(logging, _log_level_name, logging.INFO)
logging.basicConfig(
    level=_log_level,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    stream=sys.stdout,
)

# -----------------------------
# App & CORS
# -----------------------------
Base.metadata.create_all(bind=engine)
app = FastAPI(title=os.getenv("APP_NAME", "MVP Chat"))

_raw = os.getenv("CORS_ALLOW_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173")
ALLOWED_ORIGINS = [o.strip() for o in _raw.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Rate limit: 5 req/min por IP em rotas sensíveis (login, convite, criar tenant)
_RATE_LIMIT_WINDOW = 60  # seconds
_RATE_LIMIT_MAX = 5
_rate_limit_store: Dict[str, List[float]] = {}


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.scope.get("path", "")
        method = request.scope.get("method", "GET")
        if method != "POST":
            return await call_next(request)
        key = None
        if path == "/auth/login":
            key = "login"
        elif "/auth/invite/" in path and path.rstrip("/").endswith("/accept"):
            key = "invite_accept"
        elif path == "/admin/tenants" or (path.startswith("/admin/tenants/") and path.rstrip("/").endswith("invites")):
            key = "admin_tenants"
        if not key:
            return await call_next(request)
        client = request.client
        ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() if request.headers.get("x-forwarded-for") else (client.host if client else "unknown")
        now = time.time()
        store_key = f"{ip}:{key}"
        if store_key not in _rate_limit_store:
            _rate_limit_store[store_key] = []
        times = _rate_limit_store[store_key]
        times[:] = [t for t in times if now - t < _RATE_LIMIT_WINDOW]
        if len(times) >= _RATE_LIMIT_MAX:
            return JSONResponse(status_code=429, content={"detail": "Too many requests. Try again later."})
        times.append(now)
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response


def _set_request_user_from_token(request: Request) -> None:
    """Preenche request.state.user_id e tenant_id a partir do JWT (para log de request)."""
    auth = request.headers.get("Authorization") or ""
    if not auth.startswith("Bearer "):
        return
    try:
        from app.auth import decode_token
        data = decode_token(auth[7:].strip())
        request.state.user_id = data.get("sub")
        request.state.tenant_id = data.get("tenant_id")
    except Exception:
        pass


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Injeta X-Request-ID e registra log estruturado com request_id, route, status_code, duration, tenant_id, user_id."""
    async def dispatch(self, request: Request, call_next):
        _metrics["requests_total"] += 1
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        _set_request_user_from_token(request)
        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000
        route = request.scope.get("path", "")
        status_code = getattr(response, "status_code", 0)
        tenant_id = getattr(request.state, "tenant_id", None)
        user_id = getattr(request.state, "user_id", None)
        if "X-Request-ID" not in response.headers:
            response.headers["X-Request-ID"] = request_id
        from app.logger import log_request
        log_request(request_id=request_id, route=route, status_code=status_code, duration_ms=duration_ms, tenant_id=tenant_id, user_id=user_id)
        return response


app.add_middleware(RateLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestIdMiddleware)

# Métricas básicas para GET /metrics (observabilidade)
_metrics = {"requests_total": 0, "errors_total": 0}

logging.getLogger("uvicorn.error").info(f"[BOOT] CORS allow_origins = {ALLOWED_ORIGINS}")

# Debug routes só disponíveis quando APP_ENV != production
APP_ENV = os.getenv("APP_ENV", "development").strip().lower()

def require_debug_env():
    """Dependency: em produção retorna 404 para todas as rotas de debug."""
    if APP_ENV == "production":
        raise HTTPException(404, "Not Found")

@app.get("/debug/cors")
def debug_cors(_: None = Depends(require_debug_env)):
    return {"ok": True, "origins": ALLOWED_ORIGINS}

@app.get("/debug/resources")
def debug_resources(_: None = Depends(require_debug_env)):
    """Endpoint de debug para verificar se os recursos estão acessíveis"""
    import os
    from pathlib import Path
    
    resources_dir = Path(__file__).parent / "resources" / "catalogos"
    
    result = {
        "resources_dir": str(resources_dir),
        "resources_dir_exists": resources_dir.exists(),
        "files": [],
        "public_url": os.getenv("PUBLIC_BASE_URL", "http://localhost:8000"),
    }
    
    if resources_dir.exists():
        for file_path in resources_dir.iterdir():
            if file_path.is_file():
                file_info = {
                    "name": file_path.name,
                    "size": file_path.stat().st_size,
                    "size_mb": round(file_path.stat().st_size / 1024 / 1024, 2),
                    "exists": file_path.exists(),
                }
                result["files"].append(file_info)
    else:
        # Tenta encontrar o diretório
        current_dir = Path(__file__).parent
        result["current_dir"] = str(current_dir)
        result["current_dir_exists"] = current_dir.exists()
        if current_dir.exists():
            result["current_dir_contents"] = [str(p.name) for p in current_dir.iterdir()]
    
    return result

@app.get("/test/binary")
def test_binary():
    """Endpoint de teste para verificar se o servidor retorna binário corretamente"""
    # Retorna um pequeno arquivo binário de teste (PNG 1x1 pixel transparente)
    test_png = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xdb\x00\x00\x00\x00IEND\xaeB`\x82'
    return Response(
        content=test_png,
        media_type="image/png",
        headers={
            "Content-Disposition": 'inline; filename="test.png"',
            "Cache-Control": "no-cache",
            "Content-Length": str(len(test_png)),
        }
    )

# -----------------------------
# Exception Handlers
# -----------------------------
from fastapi import HTTPException as FastHTTPException

@app.exception_handler(FastHTTPException)
async def http_exc_handler(request: Request, exc: FastHTTPException):
    response = await http_exception_handler(request, exc)
    # Adiciona CORS headers mesmo em caso de erro HTTP
    origin = request.headers.get("origin")
    if origin and origin in ALLOWED_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
    return response

@app.exception_handler(Exception)
async def all_exception_handler(request: Request, exc: Exception):
    import traceback
    from app.logger import log_error
    _metrics["errors_total"] += 1
    log_error(f"Unhandled exception: {exc}")
    logging.getLogger("uvicorn.error").exception("Unhandled exception")
    tb = traceback.format_exc()
    logging.getLogger("uvicorn.error").error(tb)
    origin = request.headers.get("origin")
    if origin and origin in ALLOWED_ORIGINS:
        cors_origin = origin
    else:
        cors_origin = ALLOWED_ORIGINS[0] if ALLOWED_ORIGINS else "*"
    return JSONResponse(
        status_code=500,
        content={
            "error": "internal_error",
            "message": "Unexpected server error",
            **({"detail": str(exc)} if os.getenv("DEBUG") else {}),
        },
        headers={
            "Access-Control-Allow-Origin": cors_origin,
            "Access-Control-Allow-Credentials": "true",
            "Access-Control-Allow-Methods": "*",
            "Access-Control-Allow-Headers": "*",
        },
    )

@app.get("/health")
def health():
    return {"ok": True}


class FrontendErrorBody(BaseModel):
    message: str = ""
    stack: Optional[str] = None
    url: Optional[str] = None
    user_agent: Optional[str] = None


@app.post("/frontend-errors")
async def frontend_errors(payload: FrontendErrorBody, request: Request):
    """Recebe erros do frontend e registra no log estruturado (observabilidade/suporte)."""
    from app.logger import log_error
    msg = f"Frontend error: {payload.message or 'unknown'}"
    if payload.url:
        msg += f" url={payload.url}"
    log_error(msg)
    if payload.stack:
        logging.getLogger("uvicorn.error").error(f"[FRONTEND STACK] {payload.stack}")
    return {"ok": True}


@app.get("/metrics")
def metrics(db: Session = Depends(get_db)):
    """Métricas básicas para observabilidade: requests_total, errors_total, active_tenants, active_users."""
    active_tenants = db.query(Tenant).filter(Tenant.status == "active").count()
    active_users = db.query(User).filter(User.is_active == True).count()
    return {
        "requests_total": _metrics["requests_total"],
        "errors_total": _metrics["errors_total"],
        "active_tenants": active_tenants,
        "active_users": active_users,
    }


@app.get("/readiness")
def readiness(db: Session = Depends(get_db)):
    """
    Verificação operacional para deploy/orquestração.
    Não usar para lógica de negócio. ok=false se faltar algo crítico (DB, platform_admin, planos).
    """
    warnings: List[str] = []
    database_ok = False
    has_platform_admin = False
    has_plans = False
    try:
        db.execute(select(1))
        database_ok = True
    except Exception as e:
        logging.getLogger("uvicorn.error").warning("[readiness] database check failed: %s", e)
        return {
            "ok": False,
            "app_env": APP_ENV,
            "database": False,
            "has_platform_admin": False,
            "has_plans": False,
            "stripe_configured": bool(os.getenv("STRIPE_SECRET_KEY", "").strip()),
            "smtp_configured": bool(os.getenv("SMTP_HOST", "").strip() and os.getenv("SMTP_USER", "").strip()),
            "debug_protected": APP_ENV == "production",
            "warnings": ["database unreachable"],
        }
    try:
        has_platform_admin = count_platform_admins(db) >= 1
        plans_count = db.query(Plan).count()
        has_plans = plans_count >= 1
        if not has_plans:
            warnings.append("nenhum plano cadastrado")
        if not has_platform_admin:
            warnings.append("nenhum platform_admin")
    except Exception as e:
        logging.getLogger("uvicorn.error").warning("[readiness] query check failed: %s", e)
        warnings.append("erro ao verificar dados: " + str(e))
    stripe_ok = bool(os.getenv("STRIPE_SECRET_KEY", "").strip())
    smtp_ok = bool(os.getenv("SMTP_HOST", "").strip() and os.getenv("SMTP_USER", "").strip())
    if not stripe_ok:
        warnings.append("Stripe não configurado")
    if not smtp_ok:
        warnings.append("SMTP global não configurado")
    ok = database_ok and has_platform_admin and has_plans
    return {
        "ok": ok,
        "app_env": APP_ENV,
        "database": database_ok,
        "has_platform_admin": has_platform_admin,
        "has_plans": has_plans,
        "stripe_configured": stripe_ok,
        "smtp_configured": smtp_ok,
        "debug_protected": APP_ENV == "production",
        "warnings": warnings,
    }


@app.get("/debug/no-automation")
def debug_no_automation(reload: bool = False, _: None = Depends(require_debug_env)):
    """Lista de números sem automação (human-only)."""
    if reload:
        _load_no_automation(force_reload=True)
    env_val = os.getenv("WHATSAPP_NO_AUTOMATION_E164", "").strip()
    return {
        "no_automation_loaded": _NO_AUTOMATION_LOADED,
        "no_automation_size": len(_NO_AUTOMATION_SET),
        "no_automation_numbers": sorted(list(_NO_AUTOMATION_SET)),
        "env_var_raw": env_val[:200] + "..." if len(env_val) > 200 else env_val,
    }

@app.get("/debug/blocklist")
def debug_blocklist(reload: bool = False, _: None = Depends(require_debug_env)):
    """
    Endpoint de debug para verificar o status da blocklist.
    
    Args:
        reload: Se True, força o recarregamento da blocklist
    """
    if reload:
        _load_blocklist(force_reload=True)
    
    blocklist_env = os.getenv("WHATSAPP_BLOCKLIST_E164", "").strip()
    
    return {
        "status": "ok",
        "blocklist_loaded": _BLOCKLIST_LOADED,
        "blocklist_size": len(_BLOCKLIST_SET),
        "blocklist_numbers": sorted(list(_BLOCKLIST_SET)),
        "env_var_raw": blocklist_env[:200] + "..." if len(blocklist_env) > 200 else blocklist_env,
        "env_var_length": len(blocklist_env),
        "reloaded": reload
    }

# ------- Routers extras -------
from app.routers import takeover
from app.routers import tasks
from app.routers import crm
from app.routers import admin_tenants
from app.routers import admin_plans
from app.routers import billing
from app.routers import admin_audit
from app.routers import notifications as notifications_router
app.include_router(takeover.router)
app.include_router(tasks.router)
app.include_router(crm.router)
app.include_router(admin_tenants.router)
app.include_router(admin_plans.router)
app.include_router(billing.router)
app.include_router(admin_audit.router)
app.include_router(notifications_router.router)
from app.routers import invite_auth
from app.routers import dashboard as dashboard_router
from app.routers import tenant_settings as tenant_settings_router
from app.routers import analytics as analytics_router
app.include_router(invite_auth.router)
app.include_router(dashboard_router.router)
app.include_router(tenant_settings_router.router)
app.include_router(analytics_router.router)
# ---------------------------------------------

# -----------------------------
# Seed mínimo + migração leve
# -----------------------------
def _fix_threads_meta(db: Session) -> None:
    """
    Garante a coluna threads.meta (JSONB) e migra de 'metadata' -> 'meta' se existir.
    Idempotente: pode rodar várias vezes.
    """
    # 1) cria coluna meta
    db.execute(text("ALTER TABLE threads ADD COLUMN IF NOT EXISTS meta JSONB;"))

    # 2) migra de metadata -> meta (se existir)
    db.execute(text("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = 'threads' AND column_name = 'metadata'
            ) THEN
                UPDATE threads SET meta = COALESCE(meta, metadata);
            END IF;
        END $$;
    """))

    # 3) remove a antiga 'metadata' (opcional/seguro)
    db.execute(text("ALTER TABLE threads DROP COLUMN IF EXISTS metadata;"))
    db.commit()

def _fix_messages_is_human(db: Session) -> None:
    """
    Garante a coluna messages.is_human (Boolean) com default False.
    Idempotente: pode rodar várias vezes.
    """
    # 1) cria coluna se não existir
    db.execute(text("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = 'messages' AND column_name = 'is_human'
            ) THEN
                ALTER TABLE messages ADD COLUMN is_human BOOLEAN NOT NULL DEFAULT FALSE;
            END IF;
        END $$;
    """))
    
    # 2) atualiza registros existentes que possam ter NULL
    db.execute(text("UPDATE messages SET is_human = FALSE WHERE is_human IS NULL;"))
    
    # 3) garante que a coluna seja NOT NULL (se ainda não for)
    db.execute(text("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = 'messages' 
                AND column_name = 'is_human' 
                AND is_nullable = 'YES'
            ) THEN
                ALTER TABLE messages ALTER COLUMN is_human SET NOT NULL;
                ALTER TABLE messages ALTER COLUMN is_human SET DEFAULT FALSE;
            END IF;
        END $$;
    """))
    db.commit()

def _fix_messages_media_columns(db: Session) -> None:
    """
    Garante as colunas de mídia na tabela messages.
    Idempotente: pode rodar várias vezes.
    """
    db.execute(text("""
        DO $$
        BEGIN
            -- media_url
            IF NOT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = 'messages' AND column_name = 'media_url'
            ) THEN
                ALTER TABLE messages ADD COLUMN media_url TEXT;
            END IF;
            
            -- media_type
            IF NOT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = 'messages' AND column_name = 'media_type'
            ) THEN
                ALTER TABLE messages ADD COLUMN media_type VARCHAR(32);
            END IF;
            
            -- media_filename
            IF NOT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = 'messages' AND column_name = 'media_filename'
            ) THEN
                ALTER TABLE messages ADD COLUMN media_filename VARCHAR(255);
            END IF;
            
            -- media_mime_type
            IF NOT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = 'messages' AND column_name = 'media_mime_type'
            ) THEN
                ALTER TABLE messages ADD COLUMN media_mime_type VARCHAR(128);
            END IF;
        END $$;
    """))
    db.commit()

def _fix_messages_external_id(db: Session) -> None:
    """
    Garante a coluna messages.external_id (VARCHAR) para dedup com Z-API.
    Idempotente: pode rodar várias vezes.
    """
    db.execute(text("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = 'messages' AND column_name = 'external_id'
            ) THEN
                ALTER TABLE messages ADD COLUMN external_id VARCHAR(255) NULL;
            END IF;
        END $$;
    """))
    db.commit()

def _fix_threads_takeover_columns(db: Session) -> None:
    """
    Garante colunas de human takeover + auto-resume em threads.
    human_takeover_until, last_human_message_at, last_user_message_at.
    Idempotente: pode rodar várias vezes.
    """
    db.execute(text("ALTER TABLE threads ADD COLUMN IF NOT EXISTS human_takeover_until TIMESTAMP WITH TIME ZONE;"))
    db.execute(text("ALTER TABLE threads ADD COLUMN IF NOT EXISTS last_human_message_at TIMESTAMP WITH TIME ZONE;"))
    db.execute(text("ALTER TABLE threads ADD COLUMN IF NOT EXISTS last_user_message_at TIMESTAMP WITH TIME ZONE;"))
    db.commit()


def _fix_tenant_agent_columns(db: Session) -> None:
    """
    Garante colunas multi-tenant em users, threads e contacts.
    Idempotente: pode rodar várias vezes.
    Não cria tabelas tenants/agents (feito por Base.metadata.create_all).
    """
    # PostgreSQL e SQLite 3.35+ aceitam ADD COLUMN IF NOT EXISTS
    db.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS tenant_id INTEGER REFERENCES tenants(id);"))
    db.execute(text("ALTER TABLE threads ADD COLUMN IF NOT EXISTS tenant_id INTEGER REFERENCES tenants(id);"))
    db.execute(text("ALTER TABLE threads ADD COLUMN IF NOT EXISTS agent_id INTEGER REFERENCES agents(id);"))
    db.execute(text("ALTER TABLE contacts ADD COLUMN IF NOT EXISTS tenant_id INTEGER REFERENCES tenants(id);"))
    db.commit()


def _fix_agents_is_active(db: Session) -> None:
    """Garante coluna is_active em agents (desativação lógica). Idempotente."""
    dialect = db.get_bind().dialect.name if hasattr(db.get_bind(), "dialect") else ""
    try:
        if dialect == "postgresql":
            db.execute(text("ALTER TABLE agents ADD COLUMN IF NOT EXISTS is_active BOOLEAN DEFAULT true NOT NULL;"))
        else:
            # SQLite não suporta IF NOT EXISTS em ADD COLUMN; ignora se coluna já existir
            db.execute(text("ALTER TABLE agents ADD COLUMN is_active INTEGER DEFAULT 1 NOT NULL;"))
    except Exception as e:
        if "duplicate column" in str(e).lower() or "already exists" in str(e).lower():
            pass
        else:
            raise
    db.commit()


def _ensure_default_tenant_and_agent(db: Session) -> None:
    """
    Cria tenant default e agent default; associa usuário principal e preenche
    tenant_id/agent_id em threads e contacts existentes. Idempotente.
    """
    # 1) Garante tenant default
    default_tenant = db.execute(select(Tenant).where(Tenant.slug == "default")).scalar_one_or_none()
    if not default_tenant:
        default_tenant = Tenant(slug="default", name="Default", status="active")
        db.add(default_tenant)
        db.commit()
        db.refresh(default_tenant)
        print("[TENANT] Criado tenant default")

    # 2) Usuário principal: Admin ou INBOX_OWNER_EMAIL
    owner_email = os.getenv("INBOX_OWNER_EMAIL", "Admin")
    owner_user = db.execute(select(User).where(User.email == owner_email)).scalar_one_or_none()
    if not owner_user:
        owner_user = db.execute(select(User).where(User.email == "Admin")).scalar_one_or_none()
    if not owner_user:
        return

    if not owner_user.tenant_id:
        owner_user.tenant_id = default_tenant.id
        db.commit()
        db.refresh(owner_user)
        print(f"[TENANT] Usuário {owner_user.email} associado ao tenant default")

    # 3) Garante agent default para o tenant
    default_agent = (
        db.execute(select(Agent).where(Agent.tenant_id == default_tenant.id)).scalar_one_or_none()
    )
    if not default_agent:
        phone = os.getenv("TWILIO_WHATSAPP_FROM") or os.getenv("ZAPI_INSTANCE_ID") or ""
        if phone and hasattr(phone, "replace"):
            phone = str(phone).replace("whatsapp:", "").strip()
        default_agent = Agent(
            tenant_id=default_tenant.id,
            name="Default Agent",
            slug="default",
            owner_user_id=owner_user.id,
            whatsapp_phone_e164=phone or None,
        )
        db.add(default_agent)
        db.commit()
        db.refresh(default_agent)
        print("[TENANT] Criado agent default")

    # 4) Preenche threads sem tenant_id/agent_id
    threads_updated = (
        db.query(Thread)
        .filter(Thread.tenant_id.is_(None))
        .update(
            {Thread.tenant_id: default_tenant.id, Thread.agent_id: default_agent.id},
            synchronize_session="fetch",
        )
    )
    if threads_updated:
        db.commit()
        print(f"[TENANT] Atualizadas {threads_updated} threads com tenant/agent default")

    # 5) Preenche contacts.tenant_id a partir da thread
    contacts_without_tenant = db.query(Contact).filter(Contact.tenant_id.is_(None)).all()
    filled = 0
    for c in contacts_without_tenant:
        thread = db.get(Thread, c.thread_id)
        if thread and thread.tenant_id is not None:
            c.tenant_id = thread.tenant_id
            filled += 1
    if filled:
        db.commit()
        print(f"[TENANT] Atualizados {filled} contatos com tenant_id")


# Feature flags padrão por tenant (Fase 4a)
DEFAULT_TENANT_FEATURES = [
    ("chat", True),
    ("crm", True),
    ("catalog", True),
    ("takeover", True),
    ("stats", True),
    ("tasks", False),
    ("kanban", False),
]


def _ensure_default_tenant_features(db: Session) -> None:
    """
    Garante que cada tenant tenha todas as features padrão.
    Idempotente: cria apenas as que não existirem.
    """
    tenants = db.query(Tenant).all()
    for tenant in tenants:
        for feature_key, enabled in DEFAULT_TENANT_FEATURES:
            existing = (
                db.query(TenantFeature)
                .filter(TenantFeature.tenant_id == tenant.id, TenantFeature.feature_key == feature_key)
                .first()
            )
            if not existing:
                db.add(TenantFeature(tenant_id=tenant.id, feature_key=feature_key, enabled=enabled))
    db.commit()


# ---------- Planos (Fase 5) ----------
DEFAULT_PLANS_SPEC = [
    {
        "key": "starter",
        "name": "Starter",
        "description": "Plano inicial",
        "features": [
            ("chat", True), ("crm", True), ("catalog", True),
            ("takeover", False), ("stats", False), ("tasks", False), ("kanban", False),
        ],
        "limits": [
            # Regra comercial: planos não-enterprise permitem 1 agent
            ("max_agents", 1),
            ("max_internal_users", 1),
            ("max_threads_month", 500),
            ("max_messages_month", 2000),
            ("max_contacts", 500),
        ],
    },
    {
        "key": "pro",
        "name": "Pro",
        "description": "Plano profissional",
        "features": [
            ("chat", True), ("crm", True), ("catalog", True),
            ("takeover", True), ("stats", True), ("tasks", True), ("kanban", False),
        ],
        "limits": [
            # Pro também limitado a 1 agent; Enterprise libera múltiplos
            ("max_agents", 1),
            ("max_internal_users", 5),
            ("max_threads_month", 5000),
            ("max_messages_month", 20000),
            ("max_contacts", 5000),
        ],
    },
    {
        "key": "enterprise",
        "name": "Enterprise",
        "description": "Plano enterprise",
        "features": [
            ("chat", True), ("crm", True), ("catalog", True),
            ("takeover", True), ("stats", True), ("tasks", True), ("kanban", True),
        ],
        "limits": [
            ("max_agents", 999), ("max_internal_users", 999),
            ("max_threads_month", 999999), ("max_messages_month", 999999), ("max_contacts", 999999),
        ],
    },
]


def _ensure_default_plans(db: Session) -> None:
    """Cria planos starter, pro, enterprise com features e limits. Idempotente."""
    for spec in DEFAULT_PLANS_SPEC:
        plan = db.query(Plan).filter(Plan.key == spec["key"]).first()
        if not plan:
            plan = Plan(
                key=spec["key"],
                name=spec["name"],
                description=spec.get("description"),
                status="active",
            )
            db.add(plan)
            db.commit()
            db.refresh(plan)
        for fk, enabled in spec["features"]:
            pf = db.query(PlanFeature).filter(PlanFeature.plan_id == plan.id, PlanFeature.feature_key == fk).first()
            if not pf:
                db.add(PlanFeature(plan_id=plan.id, feature_key=fk, enabled=enabled))
        for lk, lv in spec["limits"]:
            pl = db.query(PlanLimit).filter(PlanLimit.plan_id == plan.id, PlanLimit.limit_key == lk).first()
            if not pl:
                db.add(PlanLimit(plan_id=plan.id, limit_key=lk, limit_value=lv))
    db.commit()


def _ensure_default_tenant_plan(db: Session) -> None:
    """Garante que todo tenant tenha um plano ativo. Default = starter. Idempotente."""
    starter = db.query(Plan).filter(Plan.key == "starter").first()
    if not starter:
        return
    for tenant in db.query(Tenant).all():
        tp = db.query(TenantPlan).filter(TenantPlan.tenant_id == tenant.id).first()
        if not tp:
            db.add(TenantPlan(tenant_id=tenant.id, plan_id=starter.id, status="active"))
    db.commit()


def _fix_plan_stripe_columns(db: Session) -> None:
    """Adiciona colunas Stripe em plans se não existirem (Fase 6). Idempotente."""
    dialect = db.get_bind().dialect.name if hasattr(db.get_bind(), "dialect") else ""
    if dialect == "postgresql":
        try:
            db.execute(text("ALTER TABLE plans ADD COLUMN IF NOT EXISTS stripe_product_id VARCHAR(255);"))
            db.execute(text("ALTER TABLE plans ADD COLUMN IF NOT EXISTS stripe_price_id VARCHAR(255);"))
        except Exception:
            pass
    else:
        for col in ("stripe_product_id", "stripe_price_id"):
            try:
                db.execute(text(f"ALTER TABLE plans ADD COLUMN {col} VARCHAR(255);"))
            except Exception as e:
                if "duplicate" not in str(e).lower() and "already exists" not in str(e).lower():
                    raise
    db.commit()


def _fix_tenant_billing_columns(db: Session) -> None:
    """Adiciona colunas grace/override em tenant_billing (Fase 8). Idempotente."""
    dialect = db.get_bind().dialect.name if hasattr(db.get_bind(), "dialect") else ""
    if dialect == "postgresql":
        for col_name, col_type in [
            ("grace_until", "TIMESTAMP WITH TIME ZONE"),
            ("billing_override_status", "VARCHAR(32)"),
            ("billing_override_reason", "VARCHAR(512)"),
        ]:
            try:
                db.execute(text(f"ALTER TABLE tenant_billing ADD COLUMN IF NOT EXISTS {col_name} {col_type};"))
            except Exception:
                pass
    else:
        for col_name, col_type in [
            ("grace_until", "DATETIME"),
            ("billing_override_status", "VARCHAR(32)"),
            ("billing_override_reason", "VARCHAR(512)"),
        ]:
            try:
                db.execute(text(f"ALTER TABLE tenant_billing ADD COLUMN {col_name} {col_type};"))
            except Exception as e:
                if "duplicate" not in str(e).lower() and "already exists" not in str(e).lower():
                    raise
    db.commit()


def _fix_user_role(db: Session) -> None:
    """Adiciona coluna role em users e seed (Fase 10). Idempotente."""
    dialect = db.get_bind().dialect.name if hasattr(db.get_bind(), "dialect") else ""
    if dialect == "postgresql":
        try:
            db.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS role VARCHAR(32);"))
        except Exception:
            pass
    else:
        try:
            db.execute(text("ALTER TABLE users ADD COLUMN role VARCHAR(32);"))
        except Exception as e:
            if "duplicate" not in str(e).lower() and "already exists" not in str(e).lower():
                raise
    db.commit()
    owner_email = os.getenv("INBOX_OWNER_EMAIL", "Admin")
    for u in db.query(User).filter(User.role.is_(None)).all():
        if u.email == owner_email:
            u.role = "platform_admin"
        elif u.tenant_id is not None:
            u.role = "tenant_admin"
        else:
            u.role = "member"
    db.commit()


def _fix_user_is_active(db: Session) -> None:
    """Adiciona coluna is_active em users (Fase 12). Idempotente. Default TRUE."""
    dialect = db.get_bind().dialect.name if hasattr(db.get_bind(), "dialect") else ""
    if dialect == "postgresql":
        try:
            db.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;"))
        except Exception:
            pass
    else:
        try:
            db.execute(text("ALTER TABLE users ADD COLUMN is_active BOOLEAN DEFAULT 1;"))
        except Exception as e:
            if "duplicate" not in str(e).lower() and "already exists" not in str(e).lower():
                raise
        db.execute(text("UPDATE users SET is_active = 1 WHERE is_active IS NULL"))
    db.commit()


def _fix_user_session_invalid_before(db: Session) -> None:
    """Adiciona coluna session_invalid_before em users (Fase 14). Idempotente."""
    dialect = db.get_bind().dialect.name if hasattr(db.get_bind(), "dialect") else ""
    if dialect == "postgresql":
        try:
            db.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS session_invalid_before TIMESTAMP WITH TIME ZONE;"))
        except Exception:
            pass
    else:
        try:
            db.execute(text("ALTER TABLE users ADD COLUMN session_invalid_before DATETIME;"))
        except Exception as e:
            if "duplicate" not in str(e).lower() and "already exists" not in str(e).lower():
                raise
    db.commit()


def _fix_invite_cancelled_at(db: Session) -> None:
    """Adiciona coluna cancelled_at em tenant_user_invites (Fase 15). Idempotente."""
    dialect = db.get_bind().dialect.name if hasattr(db.get_bind(), "dialect") else ""
    if dialect == "postgresql":
        try:
            db.execute(text("ALTER TABLE tenant_user_invites ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMP WITH TIME ZONE;"))
        except Exception:
            pass
    else:
        try:
            db.execute(text("ALTER TABLE tenant_user_invites ADD COLUMN cancelled_at DATETIME;"))
        except Exception as e:
            if "duplicate" not in str(e).lower() and "already exists" not in str(e).lower():
                raise
    db.commit()


def _fix_contacts_table(db: Session) -> None:
    """
    Garante que a tabela contacts tenha todas as colunas necessárias.
    Idempotente: pode rodar várias vezes.
    """
    # Verifica se a tabela contacts existe
    table_exists = db.execute(text("""
        SELECT EXISTS (
            SELECT FROM information_schema.tables 
            WHERE table_schema = 'public' AND table_name = 'contacts'
        );
    """)).scalar()
    
    if not table_exists:
        # Se a tabela não existe, cria via SQLAlchemy primeiro
        from .models import Base, Contact
        from .db import engine
        # Cria a tabela se não existir
        Contact.__table__.create(engine, checkfirst=True)
        db.commit()
        # Agora continua para adicionar as colunas que podem estar faltando
        return
    
    # Verifica se existe a coluna owner_user_id (antiga) e a remove ou mapeia para user_id
    owner_user_id_exists = db.execute(text("""
        SELECT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'contacts' AND column_name = 'owner_user_id'
        );
    """)).scalar()
    
    if owner_user_id_exists:
        # Se owner_user_id existe, migra os dados para user_id e remove owner_user_id
        db.execute(text("""
            DO $$
            BEGIN
                -- Se user_id não existe, cria
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'contacts' AND column_name = 'user_id'
                ) THEN
                    ALTER TABLE contacts ADD COLUMN user_id INTEGER;
                END IF;
                
                -- Copia dados de owner_user_id para user_id onde user_id é NULL
                UPDATE contacts SET user_id = owner_user_id WHERE user_id IS NULL AND owner_user_id IS NOT NULL;
                
                -- Remove a coluna owner_user_id
                ALTER TABLE contacts DROP COLUMN IF EXISTS owner_user_id;
            END $$;
        """))
        db.commit()
    
    # Remove constraints NOT NULL de colunas antigas que não usamos mais
    # (stage, heat, owner_user_id, etc) e adiciona valores padrão se necessário
    db.execute(text("""
        DO $$
        DECLARE
            col_record RECORD;
        BEGIN
            -- Lista de colunas que devem ser nullable (não estão no modelo atual)
            FOR col_record IN 
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'public' 
                  AND table_name = 'contacts'
                  AND column_name NOT IN (
                    'id', 'thread_id', 'user_id', 'name', 'email', 'phone', 'company',
                    'total_orders', 'total_spent', 'average_ticket', 'most_bought_products',
                    'created_at', 'updated_at', 'last_interaction_at'
                  )
                  AND is_nullable = 'NO'
            LOOP
                BEGIN
                    -- Torna a coluna nullable
                    EXECUTE format('ALTER TABLE contacts ALTER COLUMN %I DROP NOT NULL', col_record.column_name);
                EXCEPTION WHEN OTHERS THEN
                    -- Se der erro, ignora e continua
                    NULL;
                END;
            END LOOP;
        END $$;
    """))
    db.commit()
    
    # 1) Garante que thread_id existe
    db.execute(text("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = 'contacts' AND column_name = 'thread_id'
            ) THEN
                ALTER TABLE contacts ADD COLUMN thread_id INTEGER;
                -- Adiciona foreign key se possível
                BEGIN
                    ALTER TABLE contacts ADD CONSTRAINT contacts_thread_id_fkey 
                    FOREIGN KEY (thread_id) REFERENCES threads(id);
                EXCEPTION WHEN OTHERS THEN
                    -- Se der erro (ex: constraint já existe), ignora
                    NULL;
                END;
                -- Adiciona índice
                CREATE INDEX IF NOT EXISTS ix_contacts_thread_id ON contacts(thread_id);
            END IF;
        END $$;
    """))
    
    # 2) Garante outras colunas importantes se não existirem
    db.execute(text("""
        DO $$
        BEGIN
            -- user_id
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'contacts' AND column_name = 'user_id'
            ) THEN
                ALTER TABLE contacts ADD COLUMN user_id INTEGER;
                CREATE INDEX IF NOT EXISTS ix_contacts_user_id ON contacts(user_id);
            END IF;
            
            -- name
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'contacts' AND column_name = 'name'
            ) THEN
                ALTER TABLE contacts ADD COLUMN name VARCHAR(255);
            END IF;
            
            -- email
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'contacts' AND column_name = 'email'
            ) THEN
                ALTER TABLE contacts ADD COLUMN email VARCHAR(255);
                CREATE INDEX IF NOT EXISTS ix_contacts_email ON contacts(email);
            END IF;
            
            -- phone
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'contacts' AND column_name = 'phone'
            ) THEN
                ALTER TABLE contacts ADD COLUMN phone VARCHAR(64);
                CREATE INDEX IF NOT EXISTS ix_contacts_phone ON contacts(phone);
            END IF;
            
            -- company
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'contacts' AND column_name = 'company'
            ) THEN
                ALTER TABLE contacts ADD COLUMN company VARCHAR(255);
            END IF;
            
            -- total_orders
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'contacts' AND column_name = 'total_orders'
            ) THEN
                ALTER TABLE contacts ADD COLUMN total_orders INTEGER NOT NULL DEFAULT 0;
            END IF;
            
            -- total_spent
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'contacts' AND column_name = 'total_spent'
            ) THEN
                ALTER TABLE contacts ADD COLUMN total_spent INTEGER NOT NULL DEFAULT 0;
            END IF;
            
            -- created_at
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'contacts' AND column_name = 'created_at'
            ) THEN
                ALTER TABLE contacts ADD COLUMN created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;
            END IF;
            
            -- updated_at
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'contacts' AND column_name = 'updated_at'
            ) THEN
                ALTER TABLE contacts ADD COLUMN updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;
            END IF;
            
            -- average_ticket
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'contacts' AND column_name = 'average_ticket'
            ) THEN
                ALTER TABLE contacts ADD COLUMN average_ticket INTEGER;
            END IF;
            
            -- most_bought_products
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'contacts' AND column_name = 'most_bought_products'
            ) THEN
                ALTER TABLE contacts ADD COLUMN most_bought_products JSONB;
            END IF;
            
            -- last_interaction_at
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'contacts' AND column_name = 'last_interaction_at'
            ) THEN
                ALTER TABLE contacts ADD COLUMN last_interaction_at TIMESTAMP;
            END IF;
        END $$;
    """))
    
    db.commit()

def _update_existing_contacts(db: Session) -> None:
    """
    Atualiza contatos existentes que têm nomes genéricos (ex: "WhatsApp 1114")
    ou que não têm nome, tentando extrair um nome melhor do thread.
    Também cria contatos para threads que ainda não têm.
    """
    from .models import Contact, Thread
    
    # Primeiro, cria contatos para threads que não têm
    # Busca todos os threads
    all_threads = db.query(Thread).all()
    # Busca todos os thread_ids que já têm contato
    existing_contact_thread_ids = {c.thread_id for c in db.query(Contact.thread_id).all()}
    # Filtra threads sem contato
    threads_without_contacts = [t for t in all_threads if t.id not in existing_contact_thread_ids]
    created_count = 0
    for thread in threads_without_contacts:
        name = None
        
        # Tenta extrair do metadata
        if hasattr(thread, 'meta') and thread.meta:
            if isinstance(thread.meta, dict):
                name = thread.meta.get('name') or thread.meta.get('profile_name') or thread.meta.get('display_name')
            elif isinstance(thread.meta, str):
                try:
                    import json
                    meta_dict = json.loads(thread.meta)
                    name = meta_dict.get('name') or meta_dict.get('profile_name') or meta_dict.get('display_name')
                except:
                    pass
        
        # Se não encontrou no metadata, tenta do título
        if not name and thread.title and not thread.title.startswith("WhatsApp"):
            name = thread.title
        
        # Se ainda não tem nome, usa o número do telefone
        if not name and thread.external_user_phone:
            phone_clean = thread.external_user_phone.replace("whatsapp:", "").replace("+", "").strip()
            if phone_clean:
                name = f"Contato {phone_clean[-4:]}"
        
        contact = Contact(
            thread_id=thread.id,
            user_id=thread.user_id,
            phone=thread.external_user_phone,
            name=name or f"Contato {thread.id}",
        )
        db.add(contact)
        created_count += 1
    
    if created_count > 0:
        db.commit()
        print(f"✅ Criados {created_count} contatos para threads sem contato")
    
    # Agora atualiza contatos existentes que têm nomes genéricos
    contacts = db.query(Contact).all()
    updated_count = 0
    for contact in contacts:
        thread = db.get(Thread, contact.thread_id)
        if not thread:
            continue
        
        # Verifica se o nome precisa ser atualizado
        needs_update = False
        new_name = None
        
        # Se o contato não tem nome ou tem um nome genérico
        if not contact.name or contact.name.startswith("WhatsApp") or (contact.name.startswith("Contato ") and len(contact.name) < 15):
            needs_update = True
        
        if needs_update:
            # Tenta extrair do metadata
            if hasattr(thread, 'meta') and thread.meta:
                if isinstance(thread.meta, dict):
                    new_name = thread.meta.get('name') or thread.meta.get('profile_name') or thread.meta.get('display_name')
                elif isinstance(thread.meta, str):
                    try:
                        import json
                        meta_dict = json.loads(thread.meta)
                        new_name = meta_dict.get('name') or meta_dict.get('profile_name') or meta_dict.get('display_name')
                    except:
                        pass
            
            # Se não encontrou no metadata, tenta do título
            if not new_name and thread.title:
                if not thread.title.startswith("WhatsApp"):
                    new_name = thread.title
            
            # Se ainda não tem nome, usa o número do telefone de forma mais amigável
            if not new_name and thread.external_user_phone:
                phone_clean = thread.external_user_phone.replace("whatsapp:", "").replace("+", "").strip()
                if phone_clean:
                    # Formata o telefone de forma mais amigável (ex: +55 11 98765-4321)
                    if len(phone_clean) >= 10:
                        # Tenta formatar como telefone brasileiro
                        if phone_clean.startswith("55") and len(phone_clean) == 13:
                            # +55 DDD NNNNN-NNNN
                            ddd = phone_clean[2:4]
                            num = phone_clean[4:]
                            if len(num) == 9:
                                new_name = f"+55 {ddd} {num[:5]}-{num[5:]}"
                            else:
                                new_name = f"+55 {ddd} {num}"
                        else:
                            new_name = f"Contato {phone_clean[-4:]}"
                    else:
                        new_name = f"Contato {phone_clean[-4:]}"
            
            # Atualiza o contato se encontrou um nome melhor
            if new_name and new_name != contact.name:
                contact.name = new_name
                updated_count += 1
    
    if updated_count > 0:
        db.commit()
        print(f"✅ Atualizados {updated_count} contatos com nomes melhores")

def _is_sqlite(db: Session) -> bool:
    """True se o banco for SQLite (migrações raw PostgreSQL são ignoradas)."""
    try:
        return (db.get_bind().dialect.name if hasattr(db.get_bind(), "dialect") else "") == "sqlite"
    except Exception:
        return False


@app.on_event("startup")
def seed_user_and_migrate():
    # Carrega blocklist e lista no-automation
    _load_blocklist()
    _load_no_automation()
    
    db = SessionLocal()
    try:
        # Migrações (apenas PostgreSQL; com SQLite o schema já vem de Base.metadata.create_all)
        if not _is_sqlite(db):
            _fix_threads_meta(db)
            _fix_messages_is_human(db)
            _fix_messages_media_columns(db)  # Garante colunas de mídia em messages
            _fix_messages_external_id(db)  # external_id para dedup Z-API
            _fix_threads_takeover_columns(db)  # human_takeover_until, last_*_message_at
            _fix_contacts_table(db)  # Garante que contacts tenha todas as colunas
            _update_existing_contacts(db)  # Atualiza contatos existentes
            _fix_tenant_agent_columns(db)  # Colunas multi-tenant (users, threads, contacts)
            _fix_agents_is_active(db)  # agents.is_active para desativação lógica
        # SQLite: garantir coluna is_active em agents (dev.db pode ter sido criado antes do campo)
        if _is_sqlite(db):
            _fix_agents_is_active(db)

        # Seed de desenvolvimento: apenas quando APP_ENV != production.
        # Em produção não criamos admin@local.dev, member@local.dev nem tenant default; use bootstrap (BOOTSTRAP_ON_START) se precisar do primeiro admin.
        _is_dev = os.getenv("APP_ENV", "development").strip().lower() != "production"
        if _is_dev:
            # Usuário Admin (compatibilidade legado)
            admin_user = db.execute(
                select(User).where(User.email == "Admin")
            ).scalar_one_or_none()
            if not admin_user:
                admin_user = User(email="Admin", password_hash=hash_password("Admin"))
                db.add(admin_user)
                db.commit()
                db.refresh(admin_user)

            # Migra threads do usuário antigo (dev@local.com) para Admin
            old_user = db.execute(
                select(User).where(User.email == "dev@local.com")
            ).scalar_one_or_none()
            if old_user and admin_user and old_user.id != admin_user.id:
                threads_to_migrate = db.query(Thread).filter(Thread.user_id == old_user.id).all()
                if threads_to_migrate:
                    for thread in threads_to_migrate:
                        thread.user_id = admin_user.id
                    db.commit()
                    print(f"✅ Migradas {len(threads_to_migrate)} threads de {old_user.email} para Admin")
                contacts_to_migrate = db.query(Contact).filter(Contact.user_id == old_user.id).all()
                if contacts_to_migrate:
                    for contact in contacts_to_migrate:
                        contact.user_id = admin_user.id
                    db.commit()
                    print(f"✅ Migrados {len(contacts_to_migrate)} contatos de {old_user.email} para Admin")

            # Tenant default e agent default (só em dev)
            _ensure_default_tenant_and_agent(db)
            dev_email = os.getenv("DEV_LOGIN_EMAIL", "admin@local.dev")
            dev_user = db.execute(select(User).where(User.email == dev_email)).scalar_one_or_none()
            if not dev_user:
                default_tenant = db.execute(select(Tenant).where(Tenant.slug == "default")).scalar_one_or_none()
                dev_user = User(
                    email=dev_email,
                    password_hash=hash_password(os.getenv("DEV_LOGIN_PASSWORD", "Admin")),
                    tenant_id=default_tenant.id if default_tenant else None,
                    role="platform_admin",
                    is_active=True,
                )
                db.add(dev_user)
                db.commit()
                db.refresh(dev_user)
                print(f"[SEED] Usuário de desenvolvimento: {dev_email}")
            member_email = os.getenv("DEV_MEMBER_EMAIL", "member@local.dev")
            member_user = db.execute(select(User).where(User.email == member_email)).scalar_one_or_none()
            if not member_user:
                default_tenant = db.execute(select(Tenant).where(Tenant.slug == "default")).scalar_one_or_none()
                member_user = User(
                    email=member_email,
                    password_hash=hash_password(os.getenv("DEV_MEMBER_PASSWORD", "Member")),
                    tenant_id=default_tenant.id if default_tenant else None,
                    role="member",
                    is_active=True,
                )
                db.add(member_user)
                db.commit()
                db.refresh(member_user)
                print(f"[SEED] Usuário member de teste: {member_email}")

        # Feature flags padrão por tenant (sempre, para tenants existentes)
        _ensure_default_tenant_features(db)
        # Planos e associação tenant -> plano
        _ensure_default_plans(db)
        _ensure_default_tenant_plan(db)
        _fix_plan_stripe_columns(db)
        _fix_tenant_billing_columns(db)
        _fix_user_role(db)
        _fix_user_is_active(db)
        _fix_user_session_invalid_before(db)
        _fix_invite_cancelled_at(db)

        # Bootstrap seguro de produção: primeiro platform_admin apenas quando explicitamente solicitado
        _app_env = os.getenv("APP_ENV", "development").strip().lower()
        _bootstrap_on = (os.getenv("BOOTSTRAP_ON_START", "").strip().lower() in ("true", "1", "yes"))
        _bootstrap_email = (os.getenv("BOOTSTRAP_PLATFORM_ADMIN_EMAIL", "") or "").strip().lower()
        _bootstrap_password = (os.getenv("BOOTSTRAP_PLATFORM_ADMIN_PASSWORD", "") or "").strip()
        if _app_env == "production" and _bootstrap_on and _bootstrap_email and _bootstrap_password:
            n_admins = count_platform_admins(db)
            if n_admins == 0:
                existing = db.execute(select(User).where(User.email == _bootstrap_email)).scalar_one_or_none()
                if not existing:
                    bootstrap_user = User(
                        email=_bootstrap_email,
                        password_hash=hash_password(_bootstrap_password),
                        tenant_id=None,
                        role="platform_admin",
                        is_active=True,
                    )
                    db.add(bootstrap_user)
                    db.commit()
                    db.refresh(bootstrap_user)
                    logging.getLogger("uvicorn.error").info(
                        "[BOOTSTRAP] Primeiro platform_admin criado: %s (id=%s). Defina BOOTSTRAP_ON_START=false após o primeiro deploy.",
                        _bootstrap_email,
                        bootstrap_user.id,
                    )
                else:
                    logging.getLogger("uvicorn.error").warning(
                        "[BOOTSTRAP] BOOTSTRAP_ON_START ativo mas e-mail %s já existe; nenhum usuário criado.",
                        _bootstrap_email,
                    )
            else:
                logging.getLogger("uvicorn.error").info(
                    "[BOOTSTRAP] Já existem %s platform_admin(s); bootstrap ignorado.",
                    n_admins,
                )

        # migração leve (apenas PostgreSQL)
        if not _is_sqlite(db):
            _fix_threads_meta(db)
    finally:
        db.close()

# Endpoint manual caso queira rodar o fix on-demand
@app.get("/debug/fix-threads-meta")
def debug_fix_threads_meta(db: Session = Depends(get_db), _: None = Depends(require_debug_env)):
    try:
        _fix_threads_meta(db)
        return {"ok": True, "fixed": True}
    except Exception as e:
        db.rollback()
        raise HTTPException(500, f"fix_failed: {e}")

@app.get("/debug/fix-contacts-table")
def debug_fix_contacts_table(db: Session = Depends(get_db), _: None = Depends(require_debug_env)):
    """Endpoint para executar migração de contacts manualmente"""
    try:
        _fix_contacts_table(db)
        return {"ok": True, "fixed": True, "message": "Tabela contacts migrada com sucesso"}
    except Exception as e:
        db.rollback()
        raise HTTPException(500, f"fix_failed: {e}")

@app.get("/debug/update-contacts-names")
def debug_update_contacts_names(db: Session = Depends(get_db), _: None = Depends(require_debug_env)):
    """Endpoint para atualizar nomes de contatos existentes manualmente"""
    try:
        _update_existing_contacts(db)
        return {"ok": True, "message": "Contatos atualizados com sucesso"}
    except Exception as e:
        db.rollback()
        raise HTTPException(500, f"update_failed: {e}")

@app.get("/debug/fix-messages-media")
def debug_fix_messages_media(db: Session = Depends(get_db), _: None = Depends(require_debug_env)):
    """Endpoint para executar migração de colunas de mídia em messages manualmente"""
    try:
        _fix_messages_media_columns(db)
        return {"ok": True, "fixed": True, "message": "Colunas de mídia adicionadas com sucesso"}
    except Exception as e:
        db.rollback()
        raise HTTPException(500, f"fix_failed: {e}")

# -----------------------------
# Auth
# -----------------------------
def _branding_from_tenant_settings(db: Session, tenant_id: int) -> Optional[BrandingOut]:
    """
    Fonte única de verdade para branding (piloto/produção): TenantSettings.
    O que é salvo em Settings (tenant) reflete aqui; tenant.settings['branding'] é apenas fallback legado.
    Mapeia brand_name -> title/company_name, brand_logo_url -> logo_url/favicon_url, primary_color.
    """
    row = db.query(TenantSettings).filter(TenantSettings.tenant_id == tenant_id).first()
    if not row:
        return None
    if not any([getattr(row, "brand_name", None), getattr(row, "brand_logo_url", None), getattr(row, "primary_color", None)]):
        return None
    name = (row.brand_name or "").strip() or None
    logo = (row.brand_logo_url or "").strip() or None
    color = (row.primary_color or "").strip() or None
    return BrandingOut(
        title=name,
        company_name=name,
        logo_url=logo,
        favicon_url=logo,  # frontend usa favicon_url; reutilizar logo quando não houver favicon dedicado
        primary_color=color,
    )


def _tenant_branding_from_settings(tenant) -> Optional[BrandingOut]:
    """Fallback: extrai branding de tenant.settings['branding'] (legado). Não usar para nova configuração."""
    s = getattr(tenant, "settings", None)
    if not isinstance(s, dict):
        return None
    b = s.get("branding")
    if not isinstance(b, dict):
        return None
    return BrandingOut(
        title=b.get("title"),
        company_name=b.get("company_name"),
        logo_url=b.get("logo_url"),
        favicon_url=b.get("favicon_url"),
        primary_color=b.get("primary_color"),
    )


def _build_redirect_url(tenant_slug: Optional[str]) -> Optional[str]:
    """
    Monta redirect_url pós-login: mesmo domínio + hash /#/chat (Opção A — path/hash).
    Evita subdomínio para não complicar sessão/cookies nesta fase.
    """
    if not tenant_slug:
        return None
    base = (os.getenv("PUBLIC_BASE_URL") or "").rstrip("/")
    if not base:
        return None
    return f"{base}/#/chat"


@app.post("/auth/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    from app.logger import log_info
    u = db.execute(select(User).where(User.email == payload.email)).scalar_one_or_none()
    if not u or not verify_password(payload.password, u.password_hash):
        raise HTTPException(401, "Invalid credentials")
    if getattr(u, "is_active", True) is False:
        raise HTTPException(403, "User account is disabled")
    tenant_id = getattr(u, "tenant_id", None)
    tenant_slug = None
    tenant_name = None
    if tenant_id:
        tenant = db.get(Tenant, tenant_id)
        if tenant:
            tenant_slug = tenant.slug
            tenant_name = tenant.name
    log_info("Login", tenant_id=tenant_id, user_id=u.id)
    redirect_url = _build_redirect_url(tenant_slug)
    return LoginResponse(
        token=create_token(u.id, tenant_id),
        tenant_id=tenant_id,
        tenant_slug=tenant_slug,
        tenant_name=tenant_name,
        redirect_url=redirect_url,
    )


@app.post("/auth/logout")
def logout(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Invalida sessões do usuário atual (session_invalid_before = now). Fase 14."""
    from .audit import log_audit_event
    invalidate_user_sessions(db, user)
    db.commit()
    log_audit_event(
        db,
        action="user_logged_out",
        resource_type="user",
        resource_id=user.id,
        tenant_id=getattr(user, "tenant_id", None),
        user_id=user.id,
        message="User logged out",
        payload={},
    )
    return {"success": True}


class PlanMeOut(BaseModel):
    """Plano no /me."""
    id: int
    key: str
    name: str
    status: str


class MeOut(BaseModel):
    id: int
    email: str
    tenant_id: Optional[int] = None
    tenant: Optional[TenantOut] = None
    features: Optional[Dict[str, bool]] = None
    plan: Optional[PlanMeOut] = None
    limits: Optional[Dict[str, int]] = None
    role: Optional[str] = None
    is_platform_admin: bool = False
    is_tenant_admin: bool = False


@app.get("/me", response_model=MeOut)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from .plans import get_effective_tenant_features, get_effective_tenant_limits, get_active_plan_for_tenant
    tenant_id = getattr(user, "tenant_id", None)
    tenant_out = None
    if tenant_id:
        tenant = db.get(Tenant, tenant_id)
        if tenant:
            # Fonte única: TenantSettings; fallback para tenant.settings (legado)
            branding = _branding_from_tenant_settings(db, tenant_id)
            if branding is None:
                branding = _tenant_branding_from_settings(tenant)
            tenant_out = TenantOut(
                id=tenant.id,
                slug=tenant.slug,
                name=tenant.name,
                branding=branding,
            )
    features = get_effective_tenant_features(db, tenant_id)
    plan_out = None
    active_plan = get_active_plan_for_tenant(db, tenant_id)
    if active_plan:
        plan_out = PlanMeOut(id=active_plan.id, key=active_plan.key, name=active_plan.name, status=active_plan.status or "active")
    limits = get_effective_tenant_limits(db, tenant_id)
    role = get_user_role(user)
    return MeOut(
        id=user.id,
        email=user.email,
        tenant_id=tenant_id,
        tenant=tenant_out,
        features=features,
        plan=plan_out,
        limits=limits,
        role=role,
        is_platform_admin=(role == "platform_admin"),
        is_tenant_admin=(role in ("platform_admin", "tenant_admin")),
    )

# -----------------------------
# SSE infra (tempo real)
# -----------------------------
SUBS: Dict[int, Set[asyncio.Queue]] = {}
SUBS_LOCK = asyncio.Lock()

async def _subscribe(thread_id: int) -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue()
    async with SUBS_LOCK:
        SUBS.setdefault(thread_id, set()).add(q)
    return q

async def _unsubscribe(thread_id: int, q: asyncio.Queue):
    async with SUBS_LOCK:
        if thread_id in SUBS and q in SUBS[thread_id]:
            SUBS[thread_id].remove(q)
            if not SUBS[thread_id]:
                SUBS.pop(thread_id, None)

async def _broadcast(thread_id: int, payload: dict):
    async with SUBS_LOCK:
        queues = list(SUBS.get(thread_id, set()))
    for q in queues:
        try:
            await q.put(payload)
        except Exception:
            pass
    try:
        await hub.broadcast(str(thread_id), payload)
    except Exception:
        pass

# tenta usar decode_token se existir; senão, fallback
def _decode_token_fallback(token: str) -> dict:
    # Use the same JWT_SECRET as auth.py for consistency
    secret = os.getenv("JWT_SECRET", "trocar")
    return jwt.decode(token, secret, algorithms=["HS256"])

try:
    from .auth import decode_token as _decode_token
except Exception:
    _decode_token = _decode_token_fallback  # type: ignore

def _user_from_query_token(db: Session, token: str) -> User:
    if not token:
        raise HTTPException(HTTP_401_UNAUTHORIZED, "missing token")
    try:
        payload = _decode_token(token)
        uid = int(payload["sub"])
    except Exception:
        raise HTTPException(HTTP_401_UNAUTHORIZED, "invalid token")
    u = db.get(User, uid)
    if not u:
        raise HTTPException(HTTP_401_UNAUTHORIZED, "invalid user")
    return u

# -----------------------------
# Helpers de serialização
# -----------------------------
def _iso(dt):
    try:
        return dt.isoformat() if dt else None
    except Exception:
        return None

def _serialize_thread(t: Thread, db: Session = None) -> dict:
    # Busca o contato associado à thread (se existir)
    # Se não existir, cria automaticamente
    contact_name = None
    try:
        # Tenta acessar o relacionamento (pode estar carregado via joinedload)
        if hasattr(t, "contact") and t.contact is not None:
            contact_name = t.contact.name
        elif db is not None:
            # Se não estiver carregado e tivermos acesso ao db, busca diretamente
            from .models import Contact
            contact = db.query(Contact).filter(Contact.thread_id == t.id).first()
            if not contact:
                # Cria o contato automaticamente se não existir
                # Tenta extrair um nome melhor do metadata ou título
                name = None
                
                # Primeiro, tenta pegar do metadata (pode vir do WhatsApp)
                if hasattr(t, 'meta') and t.meta:
                    if isinstance(t.meta, dict):
                        name = t.meta.get('name') or t.meta.get('profile_name') or t.meta.get('display_name')
                    elif isinstance(t.meta, str):
                        try:
                            import json
                            meta_dict = json.loads(t.meta)
                            name = meta_dict.get('name') or meta_dict.get('profile_name') or meta_dict.get('display_name')
                        except:
                            pass
                
                # Se não encontrou no metadata, tenta do título
                if not name and t.title:
                    # Se o título contém "WhatsApp" seguido de números, não usa como nome
                    # Caso contrário, usa o título completo (pode ser um nome real)
                    if not t.title.startswith("WhatsApp"):
                        # Se não começa com "WhatsApp", provavelmente é um nome real
                        name = t.title
                
                # Se ainda não tem nome, usa o número do telefone como fallback
                if not name and t.external_user_phone:
                    # Extrai os últimos 4 dígitos
                    phone_clean = t.external_user_phone.replace("whatsapp:", "").replace("+", "").strip()
                    if phone_clean:
                        name = f"Contato {phone_clean[-4:]}"
                
                contact = Contact(
                    thread_id=t.id,
                    user_id=t.user_id,
                    phone=t.external_user_phone,
                    name=name or f"Contato {t.id}",  # Fallback final
                )
                db.add(contact)
                db.commit()
                db.refresh(contact)
            
            if contact:
                contact_name = contact.name
                
                # Se o contato tem um nome genérico, tenta atualizar
                if contact_name and (contact_name.startswith("WhatsApp") or contact_name.startswith("Contato ")):
                    # Tenta atualizar o nome do contato
                    new_name = None
                    
                    # Tenta do metadata
                    if hasattr(t, 'meta') and t.meta:
                        if isinstance(t.meta, dict):
                            new_name = t.meta.get('name') or t.meta.get('profile_name') or t.meta.get('display_name')
                        elif isinstance(t.meta, str):
                            try:
                                import json
                                meta_dict = json.loads(t.meta)
                                new_name = meta_dict.get('name') or meta_dict.get('profile_name') or meta_dict.get('display_name')
                            except:
                                pass
                    
                    # Se não encontrou no metadata, tenta do título
                    if not new_name and t.title and not t.title.startswith("WhatsApp"):
                        new_name = t.title
                    
                    # Se encontrou um nome melhor, atualiza
                    if new_name and new_name != contact.name:
                        contact.name = new_name
                        db.commit()
                        db.refresh(contact)
                        contact_name = contact.name
    except Exception:
        # Se houver qualquer erro, ignora e continua sem o nome
        pass
    
    # Busca a última mensagem da thread (para preview na sidebar)
    last_message = None
    last_message_at = None
    try:
        if db is not None:
            from .models import Message
            last_msg = (
                db.query(Message)
                .filter(Message.thread_id == t.id)
                .order_by(Message.id.desc())
                .first()
            )
            if last_msg:
                last_message = last_msg.content[:100]  # Primeiros 100 caracteres
                last_message_at = _iso(last_msg.created_at)
    except Exception:
        pass
    
    return {
        "id": t.id,
        "user_id": getattr(t, "user_id", None),
        "title": getattr(t, "title", None),
        "human_takeover": bool(getattr(t, "human_takeover", False)),
        "origin": getattr(t, "origin", None),
        "lead_level": getattr(t, "lead_level", None),
        "lead_score": getattr(t, "lead_score", None),
        "metadata": getattr(t, "meta", None),  # meta -> metadata
        "external_user_phone": getattr(t, "external_user_phone", None),
        "created_at": _iso(getattr(t, "created_at", None)),
        "contact_name": contact_name,  # Nome do contato associado
        "last_message": last_message,  # Preview da última mensagem
        "last_message_at": last_message_at,  # Data da última mensagem
    }

# -----------------------------
# SSE stream
# -----------------------------
@app.get("/threads/{thread_id}/stream")
async def stream_thread(
    thread_id: int,
    request: Request,
    token: Optional[str] = Query(None, description="JWT de acesso (ou use Authorization: Bearer)"),
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    if not token and authorization:
        if authorization.lower().startswith("bearer "):
            token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(HTTP_401_UNAUTHORIZED, "missing token")

    user = _user_from_query_token(db, token)
    check_feature(user, db, "chat")
    t = _get_tenant_thread_or_404(db, thread_id, user)

    q = await _subscribe(thread_id)

    async def event_gen():
        try:
            yield "event: ping\ndata: ok\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(q.get(), timeout=30)
                    data = json.dumps(payload, ensure_ascii=False)
                    yield f"data: {data}\n\n"
                except asyncio.TimeoutError:
                    yield "event: keepalive\ndata: {}\n\n"
        finally:
            await _unsubscribe(thread_id, q)

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(event_gen(), media_type="text/event-stream", headers=headers)

# -----------------------------
# Threads (sem response_model)
# -----------------------------
def _get_owned_thread_or_404(db: Session, thread_id: int, user_id: int) -> Thread:
    """Retorna a thread se existir e pertencer ao usuário; senão levanta 404."""
    t = db.get(Thread, thread_id)
    if not t or t.user_id != user_id:
        raise HTTPException(404, "Thread not found")
    return t


def _get_tenant_thread_or_404(db: Session, thread_id: int, user: User) -> Thread:
    """
    Retorna a thread se existir e pertencer ao escopo do usuário (tenant ou user).
    Se user.tenant_id estiver definido, exige thread.tenant_id == user.tenant_id.
    Senão, exige thread.user_id == user.id (compatibilidade com usuário sem tenant).
    """
    t = db.get(Thread, thread_id)
    if not t:
        raise HTTPException(404, "Thread not found")
    if getattr(user, "tenant_id", None) is not None:
        if t.tenant_id != user.tenant_id:
            raise HTTPException(404, "Thread not found")
    else:
        if t.user_id != user.id:
            raise HTTPException(404, "Thread not found")
    return t


@app.get("/threads")
def list_threads(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("chat")),
):
    from sqlalchemy.orm import joinedload
    q = (
        db.query(Thread)
        .options(joinedload(Thread.contact))
        .order_by(Thread.id.desc())
    )
    if getattr(user, "tenant_id", None) is not None:
        q = q.filter(Thread.tenant_id == user.tenant_id)
    else:
        q = q.filter(Thread.user_id == user.id)
    rows = q.all()
    return [_serialize_thread(t, db) for t in rows]

@app.get("/threads/{thread_id}")
def get_thread(
    thread_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("chat")),
):
    from sqlalchemy.orm import joinedload
    t = _get_tenant_thread_or_404(db, thread_id, user)
    # Re-load with contact for serialize
    t = (
        db.query(Thread)
        .options(joinedload(Thread.contact))
        .filter(Thread.id == thread_id)
        .first()
    )
    return _serialize_thread(t, db)

@app.post("/threads")
def create_thread(
    body: ThreadCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("chat")),
    __: None = Depends(require_active_subscription),
):
    from .plans import check_tenant_limit_threads_month
    tenant_id = getattr(user, "tenant_id", None)
    if tenant_id is not None:
        check_tenant_limit_threads_month(db, tenant_id)
    t = Thread(user_id=user.id, title=body.title or "Nova conversa")
    if tenant_id is not None:
        t.tenant_id = user.tenant_id
        first_agent = db.query(Agent).filter(Agent.tenant_id == user.tenant_id, Agent.is_active.is_(True)).first()
        if first_agent:
            t.agent_id = first_agent.id
    db.add(t)
    db.commit()
    db.refresh(t)
    return _serialize_thread(t, db)

@app.patch("/threads/{thread_id}")
def update_thread_endpoint(
    thread_id: int,
    body: ThreadUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("chat")),
):
    from sqlalchemy.orm import joinedload
    _get_tenant_thread_or_404(db, thread_id, user)
    t = (
        db.query(Thread)
        .options(joinedload(Thread.contact))
        .filter(Thread.id == thread_id)
        .first()
    )
    if not t:
        raise HTTPException(404, "Thread not found")

    if body.title is not None:
        t.title = body.title
    if body.human_takeover is not None:
        t.human_takeover = bool(body.human_takeover)
    if body.origin is not None:
        t.origin = body.origin or None
    if body.lead_level is not None:
        t.lead_level = body.lead_level or None
    if body.lead_score is not None:
        t.lead_score = int(body.lead_score) if body.lead_score is not None else None
    if body.metadata is not None:
        t.meta = body.metadata

    db.add(t)
    db.commit()
    db.refresh(t)
    return _serialize_thread(t, db)

@app.delete("/threads/{thread_id}", status_code=204)
def delete_thread(
    thread_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("chat")),
):
    t = _get_tenant_thread_or_404(db, thread_id, user)
    db.query(Message).filter(Message.thread_id == thread_id).delete()
    db.delete(t)
    db.commit()
    return

# -----------------------------
# Messages
# -----------------------------
@app.get("/threads/{thread_id}/messages", response_model=List[MessageRead])
def get_messages(
    thread_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("chat")),
):
    _get_tenant_thread_or_404(db, thread_id, user)
    msgs = (
        db.query(Message)
        .filter(Message.thread_id == thread_id)
        .order_by(Message.id.asc())
        .all()
    )
    return [
        MessageRead(
            id=m.id,
            role=m.role,
            content=m.content,
            created_at=m.created_at,
            is_human=getattr(m, "is_human", False),
            media_url=m.media_url,
            media_type=m.media_type,
            media_filename=m.media_filename,
            media_mime_type=m.media_mime_type,
        )
        for m in msgs
    ]

@app.post("/threads/{thread_id}/messages", response_model=MessageRead)
async def send_message(
    thread_id: int,
    body: MessageCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("chat")),
    __: None = Depends(require_active_subscription),
):
    t = _get_tenant_thread_or_404(db, thread_id, user)
    tenant_id = getattr(t, "tenant_id", None)
    if tenant_id is not None:
        from .plans import check_tenant_limit_messages_month
        check_tenant_limit_messages_month(db, tenant_id)

    m_user = Message(thread_id=thread_id, role="user", content=body.content)
    db.add(m_user)
    db.commit()
    db.refresh(m_user)

    await _broadcast(
        thread_id,
        {
            "type": "message.created",
            "message": {
                "id": m_user.id,
                "role": m_user.role,
                "content": m_user.content,
                "created_at": m_user.created_at.isoformat(),
            },
        },
    )

    if getattr(t, "human_takeover", False):
        return MessageRead(
            id=m_user.id,
            role=m_user.role,
            content=m_user.content,
            created_at=m_user.created_at,
            media_url=m_user.media_url,
            media_type=m_user.media_type,
            media_filename=m_user.media_filename,
            media_mime_type=m_user.media_mime_type,
        )

    hist = [
        {"role": m.role, "content": m.content}
        for m in db.query(Message)
        .filter(Message.thread_id == thread_id)
        .order_by(Message.id.asc())
        .all()
    ]

    instructions_override = None
    if getattr(t, "agent_id", None):
        agent_obj = db.get(Agent, t.agent_id)
        if agent_obj and getattr(agent_obj, "prompt_text", None):
            instructions_override = (agent_obj.prompt_text or "").strip() or None
    await _broadcast(thread_id, {"type": "assistant.typing.start"})
    reply = await run_llm(body.content, thread_history=hist, takeover=False, instructions_override=instructions_override)
    await _broadcast(thread_id, {"type": "assistant.typing.stop"})

    if not reply:
        return MessageRead(
            id=m_user.id,
            role=m_user.role,
            content=m_user.content,
            created_at=m_user.created_at,
            media_url=m_user.media_url,
            media_type=m_user.media_type,
            media_filename=m_user.media_filename,
            media_mime_type=m_user.media_mime_type,
        )

    m_assist = Message(thread_id=thread_id, role="assistant", content=reply)
    db.add(m_assist)
    db.commit()
    db.refresh(m_assist)

    await _broadcast(
        thread_id,
        {
            "type": "message.created",
            "message": {
                "id": m_assist.id,
                "role": m_assist.role,
                "content": m_assist.content,
                "created_at": m_assist.created_at.isoformat(),
                "is_human": getattr(m_assist, "is_human", False),
            },
        },
    )

    return MessageRead(
        id=m_assist.id,
        role=m_assist.role,
        content=m_assist.content,
        created_at=m_assist.created_at,
        media_url=m_assist.media_url,
        media_type=m_assist.media_type,
        media_filename=m_assist.media_filename,
        media_mime_type=m_assist.media_mime_type,
    )

# -----------------------------
# Resolução de Agent a partir do webhook (para multi-tenant)
# -----------------------------
def resolve_agent_from_webhook(
    db: Session,
    *,
    to_e164: Optional[str] = None,
    zapi_instance_id: Optional[str] = None,
) -> tuple:
    """
    Resolve o Agent (e seu Tenant) a partir do número de destino ou instance_id do webhook.
    to_e164: número do negócio que recebeu a mensagem (ex: Twilio "To", Meta display_phone_number).
    zapi_instance_id: instance_id da Z-API no payload ou env.
    Retorna (Agent, Tenant). Fallback: tenant default e primeiro agent desse tenant.
    """
    # Apenas agents ativos (is_active) entram no fluxo de webhook
    agent = None
    def _active_agents():
        return db.query(Agent).filter(Agent.is_active.is_(True))
    if zapi_instance_id and str(zapi_instance_id).strip():
        agent = _active_agents().filter(Agent.zapi_instance_id == str(zapi_instance_id).strip()).first()
    if not agent and to_e164:
        normalized_to = _normalize_phone(to_e164)
        if normalized_to:
            for a in _active_agents().filter(Agent.whatsapp_phone_e164.isnot(None)).all():
                if a.whatsapp_phone_e164 and _normalize_phone(a.whatsapp_phone_e164) == normalized_to:
                    agent = a
                    break
            if not agent:
                agent = _active_agents().filter(Agent.whatsapp_phone_e164 == normalized_to).first()
    if not agent:
        default_tenant = db.query(Tenant).filter(Tenant.slug == "default").first()
        if default_tenant:
            agent = _active_agents().filter(Agent.tenant_id == default_tenant.id).order_by(Agent.id.asc()).first()
    if not agent:
        raise RuntimeError(
            "resolve_agent_from_webhook: no agent found (zapi_instance_id/to_e164) and no default tenant/agent. "
            "Garanta que o seed (Fase 2a) tenha criado tenant default e ao menos um agent."
        )
    tenant = agent.tenant if hasattr(agent, "tenant") and agent.tenant else db.query(Tenant).filter(Tenant.id == agent.tenant_id).first()
    if not tenant:
        raise RuntimeError("resolve_agent_from_webhook: agent has no tenant")
    return (agent, tenant)


# -----------------------------
# Função reutilizável para processar mensagens WhatsApp
# -----------------------------
async def _process_incoming_whatsapp_message(
    provider_name: str,
    from_e164: str,
    body_text: str,
    medias: list[dict],
    profile_name: str | None,
    db: Session,
    logger: logging.Logger,
    to_e164: Optional[str] = None,
    zapi_instance_id: Optional[str] = None,
) -> dict:
    """
    Processa mensagem recebida via WhatsApp (Twilio, Meta ou Z-API).
    to_e164: número do negócio que recebeu (Twilio To, Meta display_phone_number).
    zapi_instance_id: instance_id Z-API (env no flush do batcher).
    """
    logger.info(
        "[PROC] Enter _process_incoming_whatsapp_message: from=%s to=%s text_len=%d medias=%d",
        from_e164, to_e164 or zapi_instance_id or "n/a", len((body_text or "")), len(medias or []),
    )
    from .models import Contact

    agent, tenant = resolve_agent_from_webhook(db, to_e164=to_e164, zapi_instance_id=zapi_instance_id)
    ctx = build_agent_context(agent, db)
    owner = ctx["owner"]
    tenant = ctx["tenant"] or tenant
    blocklist_override = ctx["blocklist_override"]
    no_automation_override = ctx["no_automation_override"]

    if is_blocked_number(from_e164, blocklist_override=blocklist_override):
        logger.info(f"[WEBHOOK-{provider_name}] Número bloqueado (agent_id={agent.id})")
        return {"status": "ignored", "reason": "blocked_number"}

    # Busca thread existente por tenant + número (normalizado)
    t = (
        db.query(Thread)
        .filter(Thread.tenant_id == tenant.id, Thread.external_user_phone == from_e164)
        .order_by(Thread.id.desc())
        .first()
    )
    if not t:
        all_threads = (
            db.query(Thread)
            .filter(Thread.tenant_id == tenant.id, Thread.external_user_phone.isnot(None))
            .all()
        )
        for thread in all_threads:
            if not thread.external_user_phone:
                continue
            if _normalize_phone(thread.external_user_phone) == from_e164:
                logger.info(f"[WEBHOOK-{provider_name}] ✅ Thread encontrada! ID={thread.id}")
                t = thread
                if thread.external_user_phone != from_e164:
                    thread.external_user_phone = from_e164
                    db.commit()
                    db.refresh(thread)
                break
        # Não reutilizar thread de outro tenant (isolamento seguro); só criar nova se não achar no tenant.

    meta_data = {}
    if profile_name:
        meta_data["name"] = profile_name
        meta_data["profile_name"] = profile_name
    if from_e164:
        meta_data["wa_id"] = from_e164
        meta_data["phone"] = from_e164

    if not t:
        from .plans import check_tenant_limit_threads_month
        check_tenant_limit_threads_month(db, tenant.id)
        title = profile_name if profile_name else f"WhatsApp {from_e164[-4:]}"
        logger.warning(f"[WEBHOOK-{provider_name}] ⚠️ Criando NOVA thread: título='{title}', número='{from_e164}' tenant_id={tenant.id} agent_id={agent.id}")
        t = Thread(
            user_id=owner.id,
            tenant_id=tenant.id,
            agent_id=agent.id,
            title=title,
            external_user_phone=from_e164,
            meta=meta_data if meta_data else None
        )
        db.add(t)
        db.commit()
        db.refresh(t)
    else:
        if profile_name:
            import json
            current_meta = {}
            if t.meta:
                if isinstance(t.meta, dict):
                    current_meta = t.meta.copy()
                elif isinstance(t.meta, str):
                    try:
                        current_meta = json.loads(t.meta)
                    except:
                        pass
            
            current_meta.update(meta_data)
            t.meta = current_meta
            
            if t.title.startswith("WhatsApp"):
                t.title = profile_name
            
            db.commit()
            db.refresh(t)
    
    # Atualiza ou cria contato
    contact = db.query(Contact).filter(Contact.thread_id == t.id).first()
    if contact:
        if profile_name and (not contact.name or contact.name.startswith("WhatsApp") or contact.name.startswith("Contato ")):
            contact.name = profile_name
            db.commit()
        if getattr(contact, "tenant_id", None) is None and tenant:
            contact.tenant_id = tenant.id
            db.commit()
    elif profile_name:
        from .plans import check_tenant_limit_contacts
        check_tenant_limit_contacts(db, tenant.id)
        contact = Contact(
            thread_id=t.id,
            user_id=owner.id,
            phone=from_e164,
            name=profile_name,
            tenant_id=tenant.id if tenant else None,
        )
        db.add(contact)
        db.commit()

    # Atualiza last_user_message_at (mensagem inbound do usuário)
    now_utc = datetime.now(timezone.utc)
    t.last_user_message_at = now_utc
    db.commit()
    db.refresh(t)

    # Processa mídia se houver
    media_context = ""
    first_media = medias[0] if medias else None
    
    if medias:
        # Evita enviar "Recebi sua mídia" várias vezes (sem batching = 1 msg por mídia; chave normalizada)
        key = _normalize_phone(from_e164) if from_e164 else ""
        now = time.monotonic()
        # Limpa entradas antigas para não crescer indefinidamente
        if len(_processing_msg_sent_at) > 5000:
            expired = [k for k, v in _processing_msg_sent_at.items() if (now - v) > _PROCESSING_MSG_TTL_SECONDS * 2]
            for k in expired:
                del _processing_msg_sent_at[k]
        if key and (now - _processing_msg_sent_at.get(key, 0)) > _PROCESSING_MSG_TTL_SECONDS:
            processing_msg = (
                "✅ Recebi sua imagem! Só um instante que vou analisar 🙂"
                if not (body_text or "").strip() and medias
                else "📎 Recebi sua mídia. Estou analisando, um minuto..."
            )
            try:
                await _send_text_via_provider(provider_name, from_e164, processing_msg)
                _processing_msg_sent_at[key] = now
                logger.info(f"[WEBHOOK-{provider_name}] Sent processing message to {from_e164}")
            except Exception as e:
                logger.error(f"[WEBHOOK-{provider_name}] Error sending processing message: {str(e)}")
        
        from .services import media_processor

        for i, media in enumerate(medias):
            media_url = media.get("url")
            media_type = media.get("type", "document")
            filename = media.get("filename")
            mime_type = media.get("mime_type")
            _url_trunc = (media_url or "")[:80] + ("..." if len(media_url or "") > 80 else "")

            logger.info(
                "[WEBHOOK-%s] Media start %s/%s type=%s mime=%s url=%s",
                provider_name, i + 1, len(medias), media_type, mime_type or "", _url_trunc,
            )

            if not media_url:
                continue

            logger.info(f"[WEBHOOK-{provider_name}] Processing media {i+1}/{len(medias)}: {mime_type}")
            zapi_message_id = media.get("zapi_message_id")
            media_t0 = time.monotonic()
            success = False
            try:
                result = await asyncio.wait_for(
                    media_processor.process_media(
                        media_url=media_url,
                        media_type=media_type,
                        filename=filename,
                        mime_type=mime_type,
                        zapi_message_id=zapi_message_id,
                    ),
                    timeout=25.0,
                )
                success = result.get("success", False)
                if result.get("success"):
                    content = result.get("content", "")
                    if media_type == "audio":
                        media_context += f"\n[Áudio transcrito]: {content}\n"
                    elif media_type == "image":
                        media_context += f"\n[Descrição da imagem]: {content}\n"
                    else:
                        media_context += f"\n[Conteúdo do documento]: {content}\n"
                else:
                    media_context += f"\n[Erro ao processar mídia {i+1}]: {result.get('error', 'Erro desconhecido')}\n"
                    logger.error(f"[WEBHOOK-{provider_name}] Error processing media: {result.get('error')}")
            except asyncio.TimeoutError:
                logger.warning(
                    "[WEBHOOK-%s] Media timeout %s/%s type=%s url=%s",
                    provider_name, i + 1, len(medias), media_type, _url_trunc,
                )
                media_context += f"\n[Mídia {i+1}]: timeout ao processar (limite 25s).\n"
            except Exception as media_err:
                logger.exception(f"[WEBHOOK-{provider_name}] Exception processing media {i+1}: {media_err}")
                media_context += f"\n[Erro ao processar mídia {i+1}]: {str(media_err)}\n"
            finally:
                elapsed_ms = int((time.monotonic() - media_t0) * 1000)
                logger.info(
                    "[WEBHOOK-%s] Media done %s/%s success=%s elapsed_ms=%s",
                    provider_name, i + 1, len(medias), success, elapsed_ms,
                )

    # Combina texto com contexto da mídia
    full_content = body_text
    if media_context:
        full_content = f"{body_text}\n{media_context}".strip()
        if not body_text:
            full_content = media_context.strip()
    # Se só tinha mídia e nenhuma foi analisada, ainda assim dar contexto para a LLM responder
    if not full_content.strip() and medias:
        full_content = "[Cliente enviou mídia(s); não foi possível analisar o conteúdo no momento.]"

    logger.info(f"[WEBHOOK-{provider_name}] Contexto para LLM: {len(full_content)} chars, {len(medias)} mídia(s)")

    from .plans import check_tenant_limit_messages_month
    check_tenant_limit_messages_month(db, tenant.id)

    # Cria mensagem
    m_user = Message(
        thread_id=t.id,
        role="user",
        content=full_content,
        media_url=first_media.get("url") if first_media else None,
        media_type=first_media.get("type") if first_media else None,
        media_filename=first_media.get("filename") if first_media else None,
        media_mime_type=first_media.get("mime_type") if first_media else None
    )
    db.add(m_user)
    db.commit()
    db.refresh(m_user)

    await _broadcast(
        t.id,
        {"type": "message.created", "message": {"id": m_user.id, "role": "user", "content": full_content}},
    )

    # Human takeover: revalidar do DB e verificar auto-resume (expiração ou usuário esperando)
    now_utc = datetime.now(timezone.utc)
    db.refresh(t)
    if getattr(t, "human_takeover", False):
        until = getattr(t, "human_takeover_until", None)
        until_aware = until.replace(tzinfo=timezone.utc) if until and getattr(until, "tzinfo", None) is None else until
        if until_aware is not None and now_utc >= until_aware:
            t.human_takeover = False
            t.human_takeover_until = None
            db.commit()
            db.refresh(t)
            logger.info(
                "[WEBHOOK-%s] Auto-resume por expiração do lock — thread=%s phone=%s",
                provider_name, t.id, from_e164,
            )
        else:
            last_human = getattr(t, "last_human_message_at", None)
            last_user = getattr(t, "last_user_message_at", None)
            last_human_aware = last_human.replace(tzinfo=timezone.utc) if last_human and getattr(last_human, "tzinfo", None) is None else last_human
            last_user_aware = last_user.replace(tzinfo=timezone.utc) if last_user and getattr(last_user, "tzinfo", None) is None else last_user
            if (
                last_human_aware is not None
                and last_user_aware is not None
                and last_user_aware > last_human_aware
                and (now_utc - last_human_aware).total_seconds() / 60.0 >= HUMAN_AUTO_RESUME_USER_WAIT_MINUTES
            ):
                t.human_takeover = False
                t.human_takeover_until = None
                db.commit()
                db.refresh(t)
                logger.info(
                    "[WEBHOOK-%s] Auto-resume por usuário esperando — thread=%s phone=%s",
                    provider_name, t.id, from_e164,
                )
            else:
                logger.info(
                    "[WEBHOOK-%s] Takeover ativo — bloqueando resposta — thread=%s phone=%s",
                    provider_name, t.id, from_e164,
                )
                return {"status": "ok", "skipped_llm": True}

    # Billing bloqueado: aceita mensagem mas envia resposta fixa de indisponibilidade (Fase 7)
    from app.routers.billing import get_tenant_billing_state
    billing_state = get_tenant_billing_state(db, tenant.id)
    if billing_state.get("should_block"):
        msg_unavailable = (
            "No momento o atendimento automático está indisponível. "
            "Por favor, entre em contato com o suporte para regularizar sua assinatura."
        )
        try:
            await _send_text_via_provider(provider_name, from_e164, msg_unavailable)
        except Exception as send_err:
            logger.warning("[WEBHOOK-%s] Falha ao enviar msg indisponibilidade: %s", provider_name, send_err)
        m_assist = Message(thread_id=t.id, role="assistant", content=msg_unavailable, is_human=False)
        db.add(m_assist)
        db.commit()
        logger.info("[WEBHOOK-%s] Billing bloqueado — mensagem de indisponibilidade enviada — tenant=%s", provider_name, tenant.id)
        try:
            from app.audit import log_audit_event
            from app.notifications import create_internal_notification
            log_audit_event(
                db, action="tenant_billing_blocked_inbound", resource_type="tenant", resource_id=tenant.id,
                tenant_id=tenant.id,
                message="Mensagem inbound bloqueada por billing (tenant em estado bloqueado)",
                payload={"thread_id": t.id},
            )
            create_internal_notification(
                db, tenant_id=tenant.id, level="critical",
                title="Billing bloqueado",
                message="Assinatura bloqueada: mensagens recebidas mas atendimento automático indisponível.",
                dedupe_same_day=True,
            )
        except Exception as audit_err:
            logger.warning("[WEBHOOK-%s] Audit/notif falhou: %s", provider_name, audit_err)
        return {"status": "ok", "skipped_llm": True, "reason": "billing_blocked"}

    # Números em NO_AUTOMATION: sem IA, sem catálogo, só humano (agent.settings ou global)
    if is_no_automation_number(from_e164, no_automation_override=no_automation_override):
        logger.info(
            "[WEBHOOK-%s] Número %s em NO_AUTOMATION — human_takeover=true, sem IA",
            provider_name, from_e164,
        )
        t.human_takeover = True
        db.commit()
        db.refresh(t)
        from .services.zapi_batcher import get_batcher
        batcher = get_batcher()
        if batcher:
            batcher.cancel_flush_and_clear(from_e164)
        return {"status": "ok", "skipped_llm": True, "reason": "no_automation"}

    # Exceção: convite de casamento = sempre humano
    if _user_mentions_wedding(full_content):
        logger.info(
            "[WEBHOOK-%s] Cliente mencionou casamento — human_takeover=true, sem catálogo",
            provider_name,
        )
        t.human_takeover = True
        db.commit()
        db.refresh(t)
        msg_wedding = (
            "Fazemos sim convites de casamento 😊\n"
            "Esse atendimento é feito diretamente com uma atendente humana.\n"
            "Vou chamar alguém para te ajudar."
        )
        try:
            await _send_text_via_provider(provider_name, from_e164, msg_wedding)
        except Exception as send_err:
            logger.warning("[WEBHOOK-%s] Falha ao enviar msg casamento: %s", provider_name, send_err)
        m_assist = Message(thread_id=t.id, role="assistant", content=msg_wedding, is_human=False)
        db.add(m_assist)
        db.commit()
        db.refresh(m_assist)
        await _broadcast(
            t.id,
            {
                "type": "message.created",
                "message": {
                    "id": m_assist.id,
                    "role": "assistant",
                    "content": msg_wedding,
                    "created_at": m_assist.created_at.isoformat() if m_assist.created_at else None,
                    "is_human": False,
                },
            },
        )
        from .services.zapi_batcher import get_batcher
        batcher = get_batcher()
        if batcher:
            batcher.cancel_flush_and_clear(from_e164)
        return {"status": "ok", "skipped_llm": True, "reason": "wedding_human"}

    # Primeira interação do dia: mensagem de boas-vindas (agent.welcome_message ou global)
    welcome_text = ctx["welcome_message"]
    if _is_first_interaction_of_day(db, t.id):
        logger.info("[WEBHOOK-%s] Primeira interação do dia na thread %s — enviando mensagem de boas-vindas", provider_name, t.id)
        try:
            await _send_text_via_provider(provider_name, from_e164, welcome_text)
        except Exception as send_err:
            logger.warning("[WEBHOOK-%s] Falha ao enviar mensagem de boas-vindas: %s", provider_name, send_err)
        m_welcome = Message(thread_id=t.id, role="assistant", content=welcome_text, is_human=False)
        db.add(m_welcome)
        db.commit()
        db.refresh(m_welcome)
        await _broadcast(
            t.id,
            {
                "type": "message.created",
                "message": {
                    "id": m_welcome.id,
                    "role": "assistant",
                    "content": welcome_text,
                    "created_at": m_welcome.created_at.isoformat() if m_welcome.created_at else None,
                    "is_human": False,
                },
            },
        )
        return {"status": "ok", "skipped_llm": True, "reason": "welcome_first_day"}

    hist = [
        {"role": m.role, "content": m.content}
        for m in db.query(Message).filter(Message.thread_id == t.id).order_by(Message.id.asc()).all()
    ]
    logger.info(f"[WEBHOOK-{provider_name}] Processing LLM for thread {t.id}, history length: {len(hist)}")

    _model = os.getenv("OPENAI_MODEL", "default")
    n_medias = len(medias) if medias else 0
    logger.info(
        "[LLM] start thread=%s model=%s text_len=%d medias=%d",
        t.id, _model, len((full_content or "")), n_medias,
    )
    try:
        await _broadcast(t.id, {"type": "assistant.typing.start"})
    except Exception as broadcast_err:
        logger.warning("[WEBHOOK-%s] Broadcast typing.start falhou (ignorando): %s", provider_name, broadcast_err)
    try:
        logger.info("[LLM] awaiting OpenAI thread=%s agent_id=%s", t.id, getattr(agent, "id", None))
        reply = await asyncio.wait_for(
            run_llm(full_content, thread_history=hist, takeover=False, instructions_override=ctx["prompt_text"]),
            timeout=30.0,
        )
        logger.info(
            "[LLM] done thread=%s reply_len=%d",
            t.id, len((reply or "")),
        )
        logger.info(f"[WEBHOOK-{provider_name}] LLM reply generated, length: {len(reply)} chars")
        
        # Detecta catálogos — SOMENTE quando a LLM usa o marcador [ENVIAR_CATALOGO:...]
        # SEM fallback por palavras-chave (evita envio indevido)
        import re
        catalog_pattern = r'\[ENVIAR_CATALOGO\s*:\s*(agendas_femininas|agendas|femininas|velas_aromatizadores|velas|aromatizadores)\s*\]'
        catalog_matches = re.findall(catalog_pattern, reply, re.IGNORECASE)
        
        if catalog_matches:
            normalized = []
            for match in catalog_matches:
                match_lower = match.lower()
                if any(x in match_lower for x in ['vela', 'aromatizador', 'aroma']):
                    normalized.append("velas_aromatizadores")
                else:
                    normalized.append("agendas_femininas")
            catalog_matches = list(set(normalized))
        
        # Remove marcador da resposta
        reply = re.sub(catalog_pattern, '', reply).strip()
        
        catalogs_sent = False
        
        # Envia catálogos se detectados
        if catalog_matches:
            logger.info(f"[WEBHOOK-{provider_name}] 🎯 CATALOGO DETECTADO! Enviando {len(catalog_matches)} catálogo(s)")
            public_url = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000")
            
            for catalog_name in catalog_matches:
                try:
                    normalized_catalog_name = None
                    catalog_name_lower = catalog_name.lower()
                    if "agenda" in catalog_name_lower or "feminina" in catalog_name_lower:
                        normalized_catalog_name = "agendas_femininas"
                    elif "vela" in catalog_name_lower or "aromatizador" in catalog_name_lower:
                        normalized_catalog_name = "velas_aromatizadores"
                    else:
                        normalized_catalog_name = "agendas_femininas"

                    files = resolve_catalog_files(agent, normalized_catalog_name)
                    if not files:
                        continue

                    # Rate-limit catálogo (Z-API): no máximo 1 envio por (phone, catalog_key) a cada 10 min
                    if provider_name == "ZAPI":
                        from .services.zapi_batcher import catalog_already_sent_recently, mark_catalog_sent
                        if await catalog_already_sent_recently(from_e164, normalized_catalog_name):
                            logger.info(f"[WEBHOOK-ZAPI] Catálogo {normalized_catalog_name} já enviado recentemente para {from_e164}, pulando")
                            catalogs_sent = True
                            continue

                    # Envia PDF
                    if "pdf" in files:
                        from urllib.parse import quote
                        from pathlib import Path

                        pdf_filename = files['pdf']
                        pdf_url = f"{public_url}/resources/{quote(pdf_filename)}"
                        resources_dir = Path(__file__).parent / "resources" / "catalogos"
                        pdf_path = resources_dir / pdf_filename
                        pdf_size_mb = 0
                        if pdf_path.exists():
                            pdf_size_mb = pdf_path.stat().st_size / (1024 * 1024)
                        if pdf_size_mb > 15:
                            logger.warning(f"[WEBHOOK-{provider_name}] ⚠️ PDF muito grande ({pdf_size_mb:.2f} MB). Enviando link.")
                            try:
                                pdf_info_msg = f"📄 O catálogo completo em PDF ({pdf_size_mb:.1f} MB) está disponível no link abaixo:\n\n{pdf_url}\n\n💡 Você pode baixar e visualizar pelo link acima! 📱✨"
                                await _send_text_via_provider(provider_name, from_e164, pdf_info_msg)
                                await asyncio.sleep(2)
                            except Exception as link_error:
                                logger.error(f"[WEBHOOK-{provider_name}] Erro ao enviar link do PDF: {str(link_error)}")
                        else:
                            try:
                                await _send_media_via_provider(provider_name, from_e164, pdf_url, "document", files.get("pdf"))
                                await asyncio.sleep(3)
                            except Exception as e:
                                logger.error(f"[WEBHOOK-{provider_name}] ❌ Erro ao enviar PDF: {str(e)}")
                                try:
                                    pdf_info_msg = f"📄 O catálogo completo em PDF está disponível no link:\n{pdf_url}\n\nVocê pode baixar e visualizar pelo link acima! 📱✨"
                                    await _send_text_via_provider(provider_name, from_e164, pdf_info_msg)
                                    await asyncio.sleep(2)
                                except:
                                    pass

                    # Envia imagem
                    if "image" in files and files.get("image"):
                        from urllib.parse import quote
                        img_filename = files['image']
                        img_url = f"{public_url}/resources/{quote(img_filename)}"
                        try:
                            await _send_media_via_provider(provider_name, from_e164, img_url, "image", files.get("image"))
                        except Exception as e:
                            logger.error(f"[WEBHOOK-{provider_name}] ❌ Erro ao enviar imagem: {str(e)}")

                    if provider_name == "ZAPI":
                        from .services.zapi_batcher import mark_catalog_sent
                        await mark_catalog_sent(from_e164, normalized_catalog_name)

                    catalogs_sent = True
                except Exception as e:
                    logger.error(f"[WEBHOOK-{provider_name}] Erro ao enviar catálogo {catalog_name}: {str(e)}")
        
        # Remove frases de erro se catálogos foram enviados
        if catalogs_sent:
            error_phrases = [
                r"Desculpa pela (inconveniência|confusão), mas (estou com dificuldades|não estou conseguindo|parece que não estou conseguindo) (para )?acessar (os )?catálogos?.*?\n",
                r"não (estou )?conseguindo (acessar|enviar) (os )?catálogos?.*?\n",
                r"dificuldades (para )?acessar (os )?catálogos?.*?\n",
                r"não consegui (acessar|enviar) (os )?catálogos?.*?\n",
                r"Desculpa pela (inconveniência|confusão), mas.*?não estou conseguindo.*?catálogos?.*?\n",
                r"parece que não estou conseguindo.*?catálogos?.*?\n",
                r"Enquanto isso, posso te ajudar.*?\n",
            ]
            for phrase in error_phrases:
                reply = re.sub(phrase, '', reply, flags=re.IGNORECASE | re.DOTALL)
            
            lines = reply.split('\n')
            filtered_lines = []
            skip_until_list = False
            
            for line in lines:
                line_lower = line.lower().strip()
                if any(phrase in line_lower for phrase in [
                    'desculpa pela', 'não estou conseguindo', 'dificuldades para acessar', 
                    'não consegui acessar', 'parece que não estou conseguindo',
                    'enquanto isso, posso te ajudar'
                ]):
                    skip_until_list = True
                    continue
                
                if line.strip().startswith(('-', '•', '*')) or (line.strip() and line.strip()[0].isdigit()):
                    skip_until_list = False
                    filtered_lines.append(line)
                elif not skip_until_list:
                    filtered_lines.append(line)
            
            reply = '\n'.join(filtered_lines)
            reply = re.sub(r'\n\s*\n+', '\n\n', reply).strip()
        
    except asyncio.TimeoutError:
        logger.warning("[LLM] timeout thread=%s — usando fallback", t.id)
        reply = "Desculpe, estou demorando mais que o esperado. Pode tentar de novo? 🙂"
        logger.info("[LLM] done thread=%s reply_len=%d (timeout fallback)", t.id, len((reply or "")))
    except Exception as e:
        logger.error(f"[WEBHOOK-{provider_name}] Error generating LLM reply: {str(e)}", exc_info=True)
        reply = "Desculpe, ocorreu um erro ao processar sua mensagem. Por favor, tente novamente."
        logger.info("[LLM] done thread=%s reply_len=%d (fallback)", t.id, len((reply or "")))

    try:
        await _broadcast(t.id, {"type": "assistant.typing.stop"})
    except Exception as broadcast_err:
        logger.warning("[WEBHOOK-%s] Broadcast typing.stop falhou (ignorando): %s", provider_name, broadcast_err)

    # 🔒 VERIFICAÇÃO FINAL: Revalida takeover antes de enviar resposta
    # Isso previne race conditions onde o takeover foi ativado durante o processamento
    db.refresh(t)  # Atualiza o objeto do banco para pegar o estado mais recente
    if getattr(t, "human_takeover", False):
        logger.info(
            "[WEBHOOK-%s] ⚠️ Thread %s takeover ativado durante processamento — enviando aviso ao usuário (não enviando resposta da IA)",
            provider_name, t.id,
        )
        # Sempre enviar algo ao usuário: aviso de que atendente assumiu (evita "IA não responde")
        if from_e164 and from_e164.strip():
            phone_to_send = from_e164.strip()
            if not phone_to_send.startswith("+"):
                phone_to_send = "+" + phone_to_send.lstrip("+")
            try:
                msg_takeover = "Um atendente está assumindo esta conversa. Em instantes você será atendido. 😊"
                await _send_text_via_provider(provider_name, phone_to_send, msg_takeover)
                logger.info("[SEND] done to=%s (takeover aviso)", phone_to_send)
            except Exception as send_err:
                logger.warning("[WEBHOOK-%s] Falha ao enviar aviso de takeover: %s", provider_name, send_err)
        return {"status": "ok", "skipped_llm": True, "reason": "takeover_activated_during_processing"}

    m_assist = Message(thread_id=t.id, role="assistant", content=reply)
    db.add(m_assist)
    db.commit()
    db.refresh(m_assist)

    await _broadcast(
        t.id,
        {
            "type": "message.created",
            "message": {
                "id": m_assist.id,
                "role": "assistant",
                "content": reply,
                "created_at": m_assist.created_at.isoformat() if m_assist.created_at else None,
                "is_human": getattr(m_assist, "is_human", False),
            },
        },
    )

    # Envia resposta final (sempre enviar algo após analisar mídia; fallback se LLM voltar vazio)
    if not reply or not reply.strip():
        logger.warning(f"[WEBHOOK-{provider_name}] Reply is empty, sending fallback")
        if provider_name == "ZAPI":
            logger.info("[WEBHOOK-ZAPI] Reply vazio — enviando fallback")
        reply = "Analisei suas imagens. 😊 Em que posso te ajudar? Se for comprovante de pagamento, nosso atendente confere e te retorna."
    
    if not from_e164 or not from_e164.strip():
        logger.error(f"[WEBHOOK-{provider_name}] No phone number to send to")
        return {"status": "error", "message": "No phone number"}
    
    phone_to_send = from_e164.strip()
    if not phone_to_send.startswith("+"):
        phone_to_send = "+" + phone_to_send.lstrip("+")
    
    try:
        logger.info("[SEND] start to=%s reply_len=%d", phone_to_send, len((reply or "")))
        logger.info(f"[WEBHOOK-{provider_name}] Sending reply to {phone_to_send}: {reply[:50]}...")
        await asyncio.wait_for(
            _send_text_via_provider(provider_name, phone_to_send, reply),
            timeout=15.0,
        )
        logger.info("[SEND] done to=%s", phone_to_send)
        logger.info(f"[WEBHOOK-{provider_name}] ✅ Message sent successfully")
    except asyncio.TimeoutError:
        logger.error("[SEND] failed to=%s error=timeout (15s)", phone_to_send)
        logger.error(f"[WEBHOOK-{provider_name}] ❌ Timeout enviando resposta")
        try:
            error_msg = "Desculpe, houve um problema técnico. Nossa equipe foi notificada."
            await _send_text_via_provider(provider_name, phone_to_send, error_msg)
            logger.info("[SEND] done to=%s (fallback)", phone_to_send)
        except Exception as send_fail:
            logger.error(f"[WEBHOOK-{provider_name}] Failed to send error message too: %s", send_fail)
    except Exception as e:
        logger.error("[SEND] failed to=%s error=%s", phone_to_send, e, exc_info=True)
        logger.error(f"[WEBHOOK-{provider_name}] ❌ Error sending reply: {str(e)}", exc_info=True)
        try:
            error_msg = "Desculpe, houve um problema técnico. Nossa equipe foi notificada."
            await _send_text_via_provider(provider_name, phone_to_send, error_msg)
            logger.info("[SEND] done to=%s (fallback)", phone_to_send)
        except Exception as send_fail:
            logger.error(f"[WEBHOOK-{provider_name}] Failed to send error message too: %s", send_fail)
    
    return {"status": "ok"}


# -----------------------------
# Webhooks WhatsApp - Meta
# -----------------------------
@app.get("/webhooks/meta")
def meta_verify(
    hub_mode: str | None = None,
    hub_challenge: str | None = None,
    hub_verify_token: str | None = None,
):
    expected = os.getenv("META_VERIFY_TOKEN")
    if hub_verify_token == expected:
        try:
            return int(hub_challenge or 0)
        except Exception:
            return hub_challenge or "OK"
    raise HTTPException(403, "Invalid verify token")

def _parse_meta_webhook_payload(data: dict) -> tuple:
    """
    Extrai do payload Meta: from_e164, body_text, profile_name, to_e164 (negócio), medias.
    value.metadata.display_phone_number = número do negócio (para resolver agent).
    messages[0]: text.body ou caption em imagem/documento/áudio. Mídia sem URL baixável aqui = [].
    """
    value = data["entry"][0]["changes"][0]["value"]
    messages = value.get("messages", [])
    if not messages:
        return None
    msg = messages[0]
    from_ = msg.get("from")
    if not from_:
        return None
    from_e164 = _normalize_phone(str(from_))
    text_in = (msg.get("text") or {}).get("body", "") or ""
    if not text_in and msg.get("caption"):
        text_in = msg.get("caption", "") or ""
    profile_name = None
    for c in value.get("contacts", []) or []:
        profile_name = (c.get("profile") or {}).get("name") or c.get("name")
        if profile_name:
            break
    to_e164 = None
    meta = value.get("metadata") or {}
    if meta.get("display_phone_number"):
        to_e164 = _normalize_phone(meta["display_phone_number"])
    return (from_e164, text_in, profile_name, to_e164, [])


@app.post("/webhooks/meta")
async def meta_webhook(req: Request, db: Session = Depends(get_db)):
    logger = logging.getLogger(__name__)
    try:
        data = await req.json()
    except Exception:
        return {"status": "error", "message": "Invalid JSON"}
    try:
        parsed = _parse_meta_webhook_payload(data)
        if not parsed:
            return {"status": "ignored"}
        from_e164, body_text, profile_name, to_e164, medias = parsed
    except (KeyError, TypeError, IndexError) as e:
        logger.warning("[WEBHOOK-META] Payload inválido ou sem mensagem: %s", e)
        return {"status": "ignored"}

    return await _process_incoming_whatsapp_message(
        provider_name="META",
        from_e164=from_e164,
        body_text=body_text,
        medias=medias,
        profile_name=profile_name,
        db=db,
        logger=logger,
        to_e164=to_e164,
    )

# -----------------------------
# Webhooks WhatsApp - Twilio
# -----------------------------
def _normalize_phone(phone: str) -> str:
    """
    Normaliza número de telefone para formato E.164 consistente.
    Remove 'whatsapp:', espaços, e garante que comece com '+'.
    Exemplos:
    - 'whatsapp:+556184081114' -> '+556184081114'
    - '+556184081114' -> '+556184081114'
    - '556184081114' -> '+556184081114'
    - '+55 37 9....-....' -> '+5537991180401'
    - '37...' (sem DDI) -> assume +55 e normaliza
    """
    if not phone:
        return ""
    # Remove 'whatsapp:' prefix
    normalized = str(phone).replace("whatsapp:", "").strip()
    # Remove espaços e caracteres especiais (exceto +)
    normalized = normalized.replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
    # Se não começa com + e não começa com 55, assume DDI brasileiro (55)
    if normalized and not normalized.startswith("+"):
        # Se começa com dígitos mas não com 55, adiciona +55
        if normalized[0].isdigit():
            if not normalized.startswith("55"):
                normalized = "55" + normalized
        normalized = "+" + normalized
    return normalized

# -----------------------------
# Blocklist de números
# -----------------------------
_BLOCKLIST_SET: Set[str] = set()
_BLOCKLIST_LOADED: bool = False

# -----------------------------
# Lista de números SEM automação (human-only: Sabrina, Alana Moraes, etc)
# Números nesta lista: sem IA, sem catálogo, sem vendas automáticas
# -----------------------------
_NO_AUTOMATION_SET: Set[str] = set()
_NO_AUTOMATION_LOADED: bool = False

def _load_blocklist(force_reload: bool = False):
    """
    Carrega a blocklist de números do ambiente e normaliza para E.164.
    Executado uma vez no startup ou lazy-loaded.
    
    Args:
        force_reload: Se True, força o recarregamento mesmo se já foi carregado
    """
    global _BLOCKLIST_SET, _BLOCKLIST_LOADED
    
    if _BLOCKLIST_LOADED and not force_reload:
        return  # Já carregado
    
    blocklist_env = os.getenv("WHATSAPP_BLOCKLIST_E164", "").strip()
    logger = logging.getLogger("uvicorn.error")
    
    logger.info(f"[BLOCKLIST] Carregando blocklist... (force_reload={force_reload})")
    logger.info(f"[BLOCKLIST] Variável de ambiente (raw): '{blocklist_env[:200]}...' (truncado)")
    
    if not blocklist_env:
        _BLOCKLIST_SET = set()
        _BLOCKLIST_LOADED = True
        logger.warning(f"[BLOCKLIST] ⚠️ Variável WHATSAPP_BLOCKLIST_E164 está vazia ou não definida!")
        return
    
    # Divide por vírgula e normaliza cada número
    numbers = [n.strip() for n in blocklist_env.split(",") if n.strip()]
    logger.info(f"[BLOCKLIST] Números encontrados na string (antes da normalização): {len(numbers)}")
    
    # Normaliza cada número e remove duplicatas
    normalized_numbers = []
    for num in numbers:
        try:
            normalized = _normalize_phone(num)
            if normalized:
                normalized_numbers.append(normalized)
            else:
                logger.warning(f"[BLOCKLIST] ⚠️ Número '{num}' não pôde ser normalizado")
        except Exception as e:
            logger.error(f"[BLOCKLIST] ❌ Erro ao normalizar número '{num}': {e}")
    
    _BLOCKLIST_SET = set(normalized_numbers)
    _BLOCKLIST_LOADED = True
    
    logger.info(f"[BLOCKLIST] ✅ Carregados {len(_BLOCKLIST_SET)} números bloqueados (após normalização)")
    if _BLOCKLIST_SET:
        # Log todos os números para debug (ajuda a identificar problemas)
        logger.info(f"[BLOCKLIST] Números bloqueados: {sorted(list(_BLOCKLIST_SET))}")
    else:
        logger.warning(f"[BLOCKLIST] ⚠️ Blocklist está vazia após processamento!")

def is_blocked_number(from_e164: str, blocklist_override: Optional[Set[str]] = None) -> bool:
    """
    Verifica se um número está na blocklist.
    blocklist_override: se fornecido, usa este set em vez da blocklist global (ex.: agent.settings).
    """
    logger = logging.getLogger("uvicorn.error")
    block_set = blocklist_override if blocklist_override is not None else None
    if block_set is None:
        if not _BLOCKLIST_LOADED or not _BLOCKLIST_SET:
            _load_blocklist(force_reload=True)
        block_set = _BLOCKLIST_SET

    if not from_e164:
        logger.warning(f"[BLOCKLIST] Número vazio recebido para verificação")
        return False
    try:
        normalized = _normalize_phone(from_e164)
    except Exception as e:
        logger.error(f"[BLOCKLIST] ❌ Erro ao normalizar número '{from_e164}': {e}")
        return False
    if not normalized:
        logger.warning(f"[BLOCKLIST] Número '{from_e164}' não pôde ser normalizado")
        return False
    is_blocked = normalized in block_set
    
    logger.info(f"[BLOCKLIST] Verificando número: original='{from_e164}' -> normalizado='{normalized}' -> bloqueado={is_blocked}")
    if is_blocked:
        logger.warning(f"[BLOCKLIST] 🚫 NÚMERO BLOQUEADO: {normalized}")
    return is_blocked


def _load_no_automation(force_reload: bool = False):
    """Carrega lista de números que vão direto para humano (sem IA)."""
    global _NO_AUTOMATION_SET, _NO_AUTOMATION_LOADED
    if _NO_AUTOMATION_LOADED and not force_reload:
        return
    env_val = os.getenv("WHATSAPP_NO_AUTOMATION_E164", "").strip()
    if not env_val:
        _NO_AUTOMATION_SET = set()
    else:
        numbers = [n.strip() for n in env_val.split(",") if n.strip()]
        _NO_AUTOMATION_SET = {_normalize_phone(n) for n in numbers if _normalize_phone(n)}
    _NO_AUTOMATION_LOADED = True
    if _NO_AUTOMATION_SET:
        logging.getLogger("uvicorn.error").info(
            f"[NO_AUTOMATION] {len(_NO_AUTOMATION_SET)} números: atendimento só humano"
        )


def is_no_automation_number(from_e164: str, no_automation_override: Optional[Set[str]] = None) -> bool:
    """True se o número deve ir direto para humano (sem IA, sem catálogo). no_automation_override: set por agente (ex. agent.settings)."""
    if not from_e164:
        return False
    use_set = no_automation_override
    if use_set is None:
        if not _NO_AUTOMATION_LOADED:
            _load_no_automation()
        use_set = _NO_AUTOMATION_SET
    return _normalize_phone(from_e164) in use_set


def _user_mentions_wedding(content: str) -> bool:
    """True se o cliente menciona convite de casamento / casamento."""
    if not content or not isinstance(content, str):
        return False
    lower = content.lower()
    keywords = [
        "convite de casamento", "convite casamento", "convites de casamento",
        "convite para casamento", "casamento", "convite personalizado",
        "convite especial", "convite de bodas", "convites casamento"
    ]
    return any(kw in lower for kw in keywords)


def _is_first_interaction_of_day(db: Session, thread_id: int) -> bool:
    """True se ainda não houve nenhuma resposta da assistente hoje nesta thread (dia do servidor)."""
    try:
        from datetime import date
        today = date.today()
        count = (
            db.query(Message)
            .filter(
                Message.thread_id == thread_id,
                Message.role == "assistant",
                func.date(Message.created_at) == today,
            )
            .count()
        )
        return count == 0
    except Exception:
        return False


@app.head("/resources/{filename:path}")
@app.get("/resources/{filename:path}")
async def serve_resource(filename: str, request: Request):
    """
    Serve arquivos da pasta de recursos (catálogos, imagens, etc).
    Permite que a IA envie catálogos e imagens aos clientes.
    """
    import os
    import logging
    from pathlib import Path
    from urllib.parse import unquote
    
    logger = logging.getLogger(__name__)
    
    # Decodifica o filename da URL (pode ter espaços codificados)
    filename = unquote(filename)
    logger.info(f"[RESOURCES] Requested file: '{filename}'")
    
    # Caminho seguro para a pasta de recursos
    resources_dir = Path(__file__).parent / "resources" / "catalogos"
    logger.info(f"[RESOURCES] Resources directory: {resources_dir}")
    logger.info(f"[RESOURCES] Resources directory exists: {resources_dir.exists()}")
    
    # Lista arquivos disponíveis para debug
    if resources_dir.exists():
        available_files = list(resources_dir.iterdir())
        logger.info(f"[RESOURCES] Available files in directory: {[f.name for f in available_files if f.is_file()]}")
    
    file_path = resources_dir / filename
    logger.info(f"[RESOURCES] Full file path: {file_path}")
    logger.info(f"[RESOURCES] File path exists: {file_path.exists()}")
    
    # Segurança: garante que o arquivo está dentro da pasta de recursos
    try:
        resolved_file = file_path.resolve()
        resolved_dir = resources_dir.resolve()
        resolved_file.relative_to(resolved_dir)
        logger.info(f"[RESOURCES] Security check passed: file is within resources directory")
    except ValueError as e:
        logger.error(f"[RESOURCES] Security check failed: {str(e)}")
        raise HTTPException(status_code=403, detail="Acesso negado")
    except Exception as e:
        logger.error(f"[RESOURCES] Error in security check: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Erro ao verificar arquivo: {str(e)}")
    
    if not file_path.exists():
        logger.error(f"[RESOURCES] File not found: {file_path}")
        # Tenta encontrar arquivos similares (case-insensitive)
        if resources_dir.exists():
            available = [f.name for f in resources_dir.iterdir() if f.is_file()]
            similar = [f for f in available if filename.lower() in f.lower() or f.lower() in filename.lower()]
            if similar:
                logger.info(f"[RESOURCES] Similar files found: {similar}")
                raise HTTPException(
                    status_code=404, 
                    detail=f"Arquivo não encontrado. Arquivos similares: {', '.join(similar)}"
                )
        raise HTTPException(status_code=404, detail=f"Arquivo não encontrado: {filename}")
    
    # Verifica tamanho do arquivo
    file_size = file_path.stat().st_size
    logger.info(f"[RESOURCES] File size: {file_size} bytes ({file_size / 1024 / 1024:.2f} MB)")
    
    # Determina o tipo MIME
    mime_type = "application/octet-stream"
    if filename.lower().endswith((".jpg", ".jpeg")):
        mime_type = "image/jpeg"
    elif filename.lower().endswith(".png"):
        mime_type = "image/png"
    elif filename.lower().endswith(".pdf"):
        mime_type = "application/pdf"
    elif filename.lower().endswith(".gif"):
        mime_type = "image/gif"
    elif filename.lower().endswith(".webp"):
        mime_type = "image/webp"
    
    logger.info(f"[RESOURCES] MIME type: {mime_type}")
    
    # Lê o arquivo
    try:
        with open(file_path, "rb") as f:
            content = f.read()
        logger.info(f"[RESOURCES] File read successfully: {len(content)} bytes")
    except Exception as e:
        logger.error(f"[RESOURCES] Error reading file: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Erro ao ler arquivo: {str(e)}")
    
    # Garante que estamos retornando binário, não HTML
    # Verifica se o conteúdo não é HTML (pode ser erro do FastAPI)
    if len(content) > 0 and (content[:100].startswith(b'<!DOCTYPE') or content[:100].startswith(b'<html')):
        logger.error(f"[RESOURCES] ERROR: Content appears to be HTML instead of binary file!")
        logger.error(f"[RESOURCES] First 200 bytes: {content[:200]}")
        raise HTTPException(status_code=500, detail="Erro interno: conteúdo não é binário")
    
    logger.info(f"[RESOURCES] Returning file: {len(content)} bytes, MIME: {mime_type}")
    
    # Headers comuns
    headers = {
        "Content-Disposition": f'inline; filename="{filename}"',
        "Cache-Control": "public, max-age=3600",
        "Access-Control-Allow-Origin": "*",
        "Content-Length": str(len(content)),
        "X-Content-Type-Options": "nosniff",  # Previne que o navegador tente detectar o tipo
    }
    
    # Para HEAD, retorna apenas os headers sem conteúdo
    if request.method == "HEAD":
        return Response(
            content=None,
            media_type=mime_type,
            headers=headers
        )
    
    # Para GET, retorna o conteúdo completo
    return Response(
        content=content,
        media_type=mime_type,
        headers=headers
    )

@app.options("/resources/{filename:path}")
async def serve_resource_options(filename: str):
    """Handle CORS preflight requests for resources"""
    return Response(
        content="",
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
            "Access-Control-Allow-Headers": "*",
        }
    )

@app.options("/media/proxy")
async def proxy_media_options():
    """Handle CORS preflight requests"""
    return Response(
        content="",
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, OPTIONS",
            "Access-Control-Allow-Headers": "*",
        }
    )

@app.get("/media/proxy")
async def proxy_media(
    url: str = Query(..., description="URL da mídia para fazer proxy"),
    mime_type: Optional[str] = Query(None, description="Tipo MIME da mídia (opcional)"),
    # Removido autenticação obrigatória para permitir que elementos HTML nativos (<img>, <audio>) acessem
    # A segurança é garantida pela autenticação do Twilio nas URLs originais
):
    """
    Endpoint para fazer proxy de mídia do Twilio.
    Permite que o frontend acesse mídia sem expor credenciais.
    Não requer autenticação para permitir que elementos HTML nativos funcionem.
    """
    from urllib.parse import unquote
    
    try:
        # Decodifica a URL
        media_url = unquote(url)
        
        # Baixa a mídia com autenticação do Twilio
        from .services import media_processor
        media_bytes = await media_processor.download_media(media_url)
        
        # Usa o tipo MIME fornecido ou tenta determinar pela URL
        content_type = mime_type or "application/octet-stream"
        if not mime_type:
            if "audio" in media_url.lower() or media_url.endswith(".ogg") or media_url.endswith(".mp3"):
                content_type = "audio/ogg"
            elif "image" in media_url.lower() or any(media_url.endswith(ext) for ext in [".jpg", ".jpeg", ".png", ".gif", ".webp"]):
                content_type = "image/jpeg"
            elif media_url.endswith(".pdf"):
                content_type = "application/pdf"
        
        # Headers CORS para permitir acesso de elementos HTML nativos
        headers = {
            "Content-Disposition": f'inline; filename="media"',
            "Cache-Control": "public, max-age=3600",
            "Access-Control-Allow-Origin": "*",  # Permite acesso de qualquer origem para mídia
            "Access-Control-Allow-Methods": "GET, OPTIONS",
            "Access-Control-Allow-Headers": "*",
        }
        
        return Response(
            content=media_bytes,
            media_type=content_type,
            headers=headers
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao fazer proxy da mídia: {str(e)}")

@app.post("/webhooks/twilio")
async def twilio_webhook(req: Request, db: Session = Depends(get_db)):
    logger = logging.getLogger(__name__)
    logger.info("[WEBHOOK-TWILIO] Received POST request")
    
    try:
        form = await req.form()
        from_raw = str(form.get("From", ""))
        from_ = _normalize_phone(from_raw)  # Normaliza o número
        body = form.get("Body", "") or ""
        
        # ⚠️ BLOQUEIO ABSOLUTO: Verifica blocklist ANTES de qualquer processamento
        is_blocked = is_blocked_number(from_)
        logger.info(f"[WEBHOOK-TWILIO] 🔍 Blocklist check: number={from_}, is_blocked={is_blocked}")
        if is_blocked:
            logger.info(f"[TWILIO][BLOCKED] Ignorado | from={from_} | reason=blocklist")
            return {"status": "ignored", "reason": "blocked_number"}
        
        # Detecta mídia (Twilio envia NumMedia quando há anexos)
        num_media = int(form.get("NumMedia", "0") or "0")
        
        logger.info(f"[WEBHOOK-TWILIO] Message from {from_}: {body[:100]}, Media: {num_media}")
        
        # Tenta capturar o nome do perfil do WhatsApp (Twilio pode enviar ProfileName)
        profile_name = form.get("ProfileName") or form.get("Profile Name") or None
        if profile_name:
            logger.info(f"[WEBHOOK-TWILIO] Profile name: {profile_name}")
        
        # Prepara lista de mídias
        medias = []
        for i in range(num_media):
            media_url = form.get(f"MediaUrl{i}")
            content_type = form.get(f"MediaContentType{i}")
            filename = form.get(f"MediaFilename{i}")
            
            if not media_url:
                continue
            
            # Determina tipo de mídia
            if content_type and content_type.startswith("audio/"):
                media_type = "audio"
            elif content_type and content_type.startswith("image/"):
                media_type = "image"
            else:
                media_type = "document"
            
            medias.append({
                "url": media_url,
                "type": media_type,
                "filename": filename,
                "mime_type": content_type
            })
        
        # Número do negócio que recebeu (To) para resolver Agent
        to_raw = str(form.get("To", "") or "")
        to_e164 = _normalize_phone(to_raw) if to_raw else None
        return await _process_incoming_whatsapp_message(
            provider_name="TWILIO",
            from_e164=from_,
            body_text=body,
            medias=medias,
            profile_name=profile_name,
            db=db,
            logger=logger,
            to_e164=to_e164,
        )
        
    except Exception as e:
        logger.error(f"[WEBHOOK-TWILIO] Error parsing webhook: {str(e)}", exc_info=True)
        return {"status": "error", "message": str(e)}

# -----------------------------
# Webhooks WhatsApp - Z-API (batcher: resposta assíncrona após 15s de inatividade)
# -----------------------------

_zapi_batcher_instance = None

async def _zapi_flush_callback(from_e164: str, body_text: str, medias: list, profile_name: str | None):
    """Chamado pelo ZapiMessageBatcher ao dar flush do buffer (uma vez por bloco agregado)."""
    from .db import SessionLocal
    _logger = logging.getLogger(__name__)
    t0 = time.monotonic()
    n_medias = len(medias) if medias else 0
    _logger.info(
        "[ZAPI][BATCH] Callback start: to=%s text_len=%s medias=%s",
        from_e164, len(body_text or ""), n_medias,
    )
    has_text = bool((body_text or "").strip())
    has_media = bool(medias)
    if not has_text and not has_media:
        _logger.info("[ZAPI][BATCH] Callback early-return: no text and no media")
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        _logger.info("[ZAPI][BATCH] Callback end: to=%s elapsed_ms=%s", from_e164, elapsed_ms)
        return
    db = SessionLocal()
    try:
        await asyncio.wait_for(
            _process_incoming_whatsapp_message(
                "ZAPI", from_e164, body_text, medias, profile_name, db, _logger,
                zapi_instance_id=os.getenv("ZAPI_INSTANCE_ID"),
            ),
            timeout=45.0,
        )
        _logger.info("[ZAPI][BATCH] Callback processed ok")
    except asyncio.TimeoutError:
        _logger.warning(
            "[ZAPI][BATCH] Timeout do bloco inteiro (45s) para %s — enviando fallback",
            from_e164,
        )
        try:
            fallback = "Desculpe, tive um problema ao processar. Pode tentar de novo ou falar com nosso atendente? 😊"
            await asyncio.to_thread(whatsapp_send_text, from_e164, fallback, "BOT")
        except Exception as send_err:
            _logger.error("[ZAPI][BATCH] Falha ao enviar fallback após timeout: %s", send_err)
    except Exception as e:
        _logger.exception("[ZAPI][BATCH] Erro no processamento do bloco: %s", e)
        _logger.error("[ZAPI][BATCH] Exception type=%s repr=%s", type(e).__name__, repr(e))
        try:
            fallback = "Desculpe, tive um problema ao processar. Pode tentar de novo ou falar com nosso atendente? 😊"
            _logger.info("[WEBHOOK-ZAPI] Sending fallback (exception) to %s", from_e164)
            await asyncio.to_thread(whatsapp_send_text, from_e164, fallback, "BOT")
        except Exception as send_err:
            _logger.error("[ZAPI][BATCH] Falha ao enviar mensagem de fallback: %s", send_err)
    finally:
        db.close()
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        _logger.info("[ZAPI][BATCH] Callback end: to=%s elapsed_ms=%s", from_e164, elapsed_ms)

def _get_zapi_batcher():
    global _zapi_batcher_instance
    if _zapi_batcher_instance is None:
        from .services.zapi_batcher import (
            ZapiMessageBatcher,
            ZAPI_BATCH_WINDOW_SECONDS,
            register_batcher,
        )
        _zapi_batcher_instance = ZapiMessageBatcher(_zapi_flush_callback)
        register_batcher(_zapi_batcher_instance)
        logging.getLogger(__name__).info(
            "[ZAPI] Batching ativado: janela=%ds — várias msgs/mídias = 1 resposta",
            ZAPI_BATCH_WINDOW_SECONDS,
        )
    return _zapi_batcher_instance

@app.post("/webhooks/zapi/status")
async def zapi_webhook_status():
    """Z-API envia status (entregue/lido etc.) aqui; aceitar para evitar 404 nos logs."""
    return {"ok": True}


@app.post("/webhooks/stripe")
async def stripe_webhook(request: Request, db: Session = Depends(get_db)):
    """Webhook Stripe: sincroniza assinatura com TenantBilling e TenantPlan."""
    from app.routers.billing import handle_stripe_webhook
    body = await request.body()
    sig = request.headers.get("stripe-signature")
    try:
        handle_stripe_webhook(body, sig, db)
    except HTTPException:
        raise
    return {"received": True}


_INBOUND_LOG_MAX = 3000  # truncar payload para não vazar tokens

@app.post("/webhooks/zapi")
async def zapi_webhook(req: Request, db: Session = Depends(get_db)):
    logger = logging.getLogger(__name__)
    logger.info("[WEBHOOK-ZAPI] ========== Received POST request ==========")
    
    try:
        body_bytes = await req.body()
        logger.info(f"[WEBHOOK-ZAPI] Raw body length: {len(body_bytes)} bytes")
        
        try:
            payload = json.loads(body_bytes.decode('utf-8'))
        except json.JSONDecodeError as je:
            logger.error(f"[WEBHOOK-ZAPI] JSON decode error: {str(je)}")
            logger.error(f"[WEBHOOK-ZAPI] Raw body (first 500 chars): {body_bytes[:500]}")
            return {"status": "error", "message": f"Invalid JSON: {str(je)}"}
        
        # A) Log inbound: raw truncado + chaves
        raw_trunc = json.dumps(payload, ensure_ascii=False)[:_INBOUND_LOG_MAX]
        if len(json.dumps(payload, ensure_ascii=False)) > _INBOUND_LOG_MAX:
            raw_trunc += "...[truncated]"
        logger.info(f"[WEBHOOK-ZAPI] INBOUND raw: {raw_trunc}")
        logger.info(f"[WEBHOOK-ZAPI] INBOUND keys: {list(payload.keys())}")
        
        # A) Extrair from_me de vários caminhos (evitar processar mensagem do próprio bot)
        # Usar checagem por chave para não transformar False em None (payload.get("fromMe") or ...)
        from_me = None
        if "fromMe" in payload:
            from_me = payload["fromMe"]
        elif "isFromMe" in payload:
            from_me = payload["isFromMe"]
        elif "from_me" in payload:
            from_me = payload["from_me"]
        if from_me is None and isinstance(payload.get("data"), dict):
            if "fromMe" in payload["data"]:
                from_me = payload["data"]["fromMe"]
            elif "isFromMe" in payload["data"]:
                from_me = payload["data"]["isFromMe"]
        if from_me is None and isinstance(payload.get("message"), dict):
            if "fromMe" in payload["message"]:
                from_me = payload["message"]["fromMe"]
            elif "isFromMe" in payload["message"]:
                from_me = payload["message"]["isFromMe"]
        if from_me is None and isinstance(payload.get("key"), dict):
            if "fromMe" in payload["key"]:
                from_me = payload["key"]["fromMe"]
        logger.info(f"[WEBHOOK-ZAPI] from_me={from_me}")
        
        # fromApi: true = enviada via API (bot); false/ausente = humano pelo celular
        from_api = payload.get("fromApi", payload.get("from_api", False))
        logger.info(f"[WEBHOOK-ZAPI] fromApi={from_api}")
        
        # B) fromMe=true + fromApi=true → bot enviou via API → ignorar (já salva antes)
        if from_me and from_api:
            logger.info("[WEBHOOK-ZAPI] Ignoring fromMe+fromApi event (bot)")
            return {"status": "ok", "ignored": "fromMe_fromApi"}
        
        # B') fromMe=true + !fromApi → HUMANO escreveu pelo celular
        if from_me:
            from .services.zapi_batcher import (
                parse_zapi_payload_to_event,
                zapi_event_fingerprint,
                is_duplicate_event,
                mark_event_processed,
                get_batcher,
            )
            parsed = parse_zapi_payload_to_event(payload)
            if parsed is None:
                logger.info("[WEBHOOK-ZAPI] fromMe sem conteúdo real, ignorando")
                return {"ok": True, "ignored": "fromMe_no_content"}
            client_e164, body_text, medias, _ = parsed
            client_e164 = _normalize_phone(client_e164)
            # Dedup
            fp = zapi_event_fingerprint(payload)
            if await is_duplicate_event(fp):
                logger.info(f"[WEBHOOK-ZAPI] fromMe DUP fingerprint={fp[:80]}...")
                return {"ok": True, "ignored": "duplicate"}
            await mark_event_processed(fp)
            # Resolver agent/tenant (Z-API: instance do env)
            try:
                agent, tenant = resolve_agent_from_webhook(db, zapi_instance_id=os.getenv("ZAPI_INSTANCE_ID"))
            except RuntimeError:
                owner_email = os.getenv("INBOX_OWNER_EMAIL", "Admin")
                owner = db.query(User).filter(User.email == owner_email).first()
                if not owner:
                    owner = User(email=owner_email, password_hash=hash_password("Admin"))
                    db.add(owner)
                    db.commit()
                    db.refresh(owner)
                t = db.query(Thread).filter(Thread.user_id == owner.id, Thread.external_user_phone == client_e164).order_by(Thread.id.desc()).first()
                if not t:
                    t = Thread(user_id=owner.id, title=f"WhatsApp {client_e164[-4:]}", external_user_phone=client_e164, meta={"wa_id": client_e164, "phone": client_e164})
                    db.add(t)
                    db.commit()
                    db.refresh(t)
            else:
                owner = agent.owner
                if not owner:
                    owner = db.query(User).filter(User.email == os.getenv("INBOX_OWNER_EMAIL", "Admin")).first() or db.query(User).first()
                t = (
                    db.query(Thread)
                    .filter(Thread.tenant_id == tenant.id, Thread.external_user_phone == client_e164)
                    .order_by(Thread.id.desc())
                    .first()
                )
                if not t:
                    all_t = db.query(Thread).filter(Thread.tenant_id == tenant.id, Thread.external_user_phone.isnot(None)).all()
                    for th in all_t:
                        if th.external_user_phone and _normalize_phone(th.external_user_phone) == client_e164:
                            t = th
                            break
                if not t:
                    t = Thread(
                        user_id=owner.id if owner else None,
                        tenant_id=tenant.id,
                        agent_id=agent.id,
                        title=f"WhatsApp {client_e164[-4:]}",
                        external_user_phone=client_e164,
                        meta={"wa_id": client_e164, "phone": client_e164},
                    )
                    if owner:
                        t.user_id = owner.id
                    db.add(t)
                    db.commit()
                    db.refresh(t)
            # human_takeover = true + timestamps para auto-resume
            now_utc = datetime.now(timezone.utc)
            t.human_takeover = True
            t.last_human_message_at = now_utc
            t.human_takeover_until = now_utc + timedelta(minutes=HUMAN_TAKEOVER_LOCK_MINUTES)
            db.commit()
            db.refresh(t)
            logger.info(
                "[WEBHOOK-ZAPI] Takeover acionado por humano — thread=%s phone=%s human_takeover_until=%s",
                t.id, client_e164, t.human_takeover_until,
            )
            # Cancelar batcher
            batcher = get_batcher()
            if batcher:
                batcher.cancel_flush_and_clear(client_e164)
            # Conteúdo: texto + mídias (simplificado)
            first_media = medias[0] if medias else None
            content = body_text or ""
            if medias:
                for m in medias:
                    tipe = m.get("type", "document")
                    content += f"\n[Mídia: {tipe}]"
                content = content.strip()
            if not content:
                content = "[Mídia enviada]"
            zapi_msg_id = (
                payload.get("messageId")
                or payload.get("zaapId")
                or payload.get("id")
                or (isinstance(payload.get("key"), dict) and (payload.get("key") or {}).get("id"))
            )
            m_assist = Message(
                thread_id=t.id,
                role="assistant",
                content=content,
                is_human=True,
                external_id=str(zapi_msg_id) if zapi_msg_id else None,
                media_url=first_media.get("url") if first_media else None,
                media_type=first_media.get("type") if first_media else None,
                media_filename=first_media.get("filename") if first_media else None,
                media_mime_type=first_media.get("mime_type") if first_media else None,
            )
            db.add(m_assist)
            db.commit()
            db.refresh(m_assist)
            await _broadcast(
                t.id,
                {
                    "type": "message.created",
                    "message": {
                        "id": m_assist.id,
                        "role": "assistant",
                        "content": m_assist.content,
                        "created_at": m_assist.created_at.isoformat() if m_assist.created_at else None,
                        "is_human": True,
                    },
                },
            )
            logger.info("[WEBHOOK-ZAPI] fromMe humano: msg salva thread=%s is_human=True", t.id)
            return {"ok": True, "human_from_me": True}
        
        # ⚠️ BLOQUEIO ABSOLUTO: Ignora mensagens de grupos ANTES de qualquer processamento
        if is_zapi_group_message(payload):
            # Extrai informações para log (sem processar)
            chat_id = (
                payload.get("chatId") or 
                payload.get("remoteJid") or 
                payload.get("from") or 
                payload.get("to") or
                "unknown"
            )
            sender_name = (
                payload.get("senderName") or 
                payload.get("chatName") or 
                payload.get("pushName") or
                "unknown"
            )
            logger.info(f"[ZAPI][GROUP] Ignorando mensagem de grupo | chatId={chat_id} | senderName={sender_name}")
            return {"ok": True, "ignored": "group"}
        
        # D1) Só processar eventos com conteúdo real (texto ou mídia); ignora status/ack/typing
        from .services.zapi_batcher import (
            parse_zapi_payload_to_event,
            zapi_event_fingerprint,
            is_duplicate_event,
            mark_event_processed,
        )
        parsed = parse_zapi_payload_to_event(payload)
        if parsed is None:
            logger.info("[WEBHOOK-ZAPI] Sem conteúdo real (texto/mídia), ignorando")
            return {"ok": True, "ignored": "no_content"}
        
        from_e164, body_text, medias, profile_name = parsed
        from_e164 = _normalize_phone(from_e164)
        
        # C) Log medias parseadas (URLs truncadas)
        _medias_log = [{"type": m.get("type"), "url": (m.get("url") or "")[:80] + ("..." if len(m.get("url") or "") > 80 else ""), "mime": m.get("mime_type"), "filename": m.get("filename")} for m in medias]
        logger.info(f"[WEBHOOK-ZAPI] medias parsed: {_medias_log}")
        
        # Blocklist
        if is_blocked_number(from_e164):
            logger.info(f"[ZAPI][BLOCKED] Ignorado | from={from_e164} | reason=blocklist")
            return {"ok": True, "ignored": "blocked_number"}
        
        # A3) Idempotência: ignorar evento duplicado (webhook retries)
        fp = zapi_event_fingerprint(payload)
        if await is_duplicate_event(fp):
            logger.info(f"[ZAPI][DUP] Ignorado fingerprint={fp[:80]}...")
            return {"ok": True, "ignored": "duplicate"}
        await mark_event_processed(fp)
        
        # B) Batching: adiciona ao buffer; resposta será enviada no flush (15s após inatividade)
        batcher = _get_zapi_batcher()
        batcher.add_event(from_e164, body_text, medias, profile_name)
        logger.info(f"[WEBHOOK-ZAPI] Evento enfileirado para {from_e164} (batch 15s)")
        return {"ok": True}
            
    except Exception as e:
        logger.error(f"[WEBHOOK-ZAPI] ❌ ERROR parsing webhook: {str(e)}", exc_info=True)
        import traceback
        logger.error(f"[WEBHOOK-ZAPI] Traceback: {traceback.format_exc()}")
        return {"status": "error", "message": str(e)}

@app.get("/debug/zapi-webhook-test")
async def zapi_webhook_test(_: None = Depends(require_debug_env)):
    """Endpoint de teste para verificar se o webhook Z-API está acessível"""
    import os
    from .providers import get_active_provider
    
    provider = get_active_provider()
    provider_name = os.getenv("WHATSAPP_PROVIDER", "zapi")
    
    return {
        "status": "ok",
        "webhook_endpoint": "/webhooks/zapi",
        "provider": provider_name,
        "provider_module": provider.__name__ if provider else None,
        "zapi_configured": bool(os.getenv("ZAPI_INSTANCE_ID")),
        "zapi_instance_id": os.getenv("ZAPI_INSTANCE_ID", "NOT_SET"),
        "public_url": os.getenv("PUBLIC_BASE_URL", "http://localhost:8000"),
        "webhook_url": f"{os.getenv('PUBLIC_BASE_URL', 'http://localhost:8000')}/webhooks/zapi",
        "instructions": "Configure este webhook_url no painel da Z-API"
    }

# -----------------------------
# Stats (dashboard)
# -----------------------------
from datetime import timezone, datetime

def _stats_thread_scope(query, user: User):
    """Aplica filtro de escopo (tenant ou user) a uma query que já faz join com Thread."""
    if getattr(user, "tenant_id", None) is not None:
        return query.filter(Thread.tenant_id == user.tenant_id)
    return query.filter(Thread.user_id == user.id)


def _is_sqlite_session(db: Session) -> bool:
    """True se o banco for SQLite (para usar funções compatíveis em /stats)."""
    try:
        return (db.get_bind().dialect.name if hasattr(db.get_bind(), "dialect") else "") == "sqlite"
    except Exception:
        return False


@app.get("/stats")
def stats(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(require_feature("stats")),
):
    is_sqlite = _is_sqlite_session(db)
    # Total de threads (escopo: tenant ou user)
    q_t = db.query(func.count(Thread.id))
    if getattr(user, "tenant_id", None) is not None:
        q_t = q_t.filter(Thread.tenant_id == user.tenant_id)
    else:
        q_t = q_t.filter(Thread.user_id == user.id)
    threads_count = (q_t.scalar()) or 0

    # Contagem de mensagens por role (escopo: tenant ou user)
    q_msgs = (
        db.query(
            func.sum(case((Message.role == "user", 1), else_=0)),
            func.sum(case((Message.role == "assistant", 1), else_=0)),
            func.count(Message.id),
        )
        .join(Thread, Thread.id == Message.thread_id)
    )
    q_msgs = _stats_thread_scope(q_msgs, user)
    user_msgs, assistant_msgs, total_msgs = q_msgs.one() if q_msgs else (0, 0, 0)
    user_msgs = int(user_msgs or 0)
    assistant_msgs = int(assistant_msgs or 0)
    total_msgs = int(total_msgs or 0)

    # Última atividade real (escopo: tenant ou user)
    q_last = (
        db.query(Message.created_at)
        .join(Thread, Thread.id == Message.thread_id)
        .order_by(Message.id.desc())
    )
    q_last = _stats_thread_scope(q_last, user)
    last_msg = q_last.first()
    last_activity = last_msg[0] if last_msg else None

    # ------- Mensagens por dia (reais) -------
    day_expr = func.date(Message.created_at) if is_sqlite else func.date_trunc("day", Message.created_at)
    rows_day = (
        db.query(
            day_expr.label("day"),
            func.sum(case((Message.role == "user", 1), else_=0)).label("user"),
            func.sum(case((Message.role == "assistant", 1), else_=0)).label("assistant"),
        )
        .join(Thread, Thread.id == Message.thread_id)
        .group_by(day_expr)
        .order_by(day_expr.asc())
    )
    rows_day = _stats_thread_scope(rows_day, user).all()
    messages_by_day = []
    for r in rows_day:
        day = r[0]
        # normaliza pra YYYY-MM-DD (sem timezone)
        if hasattr(day, "date"):
            date_str = day.date().isoformat()
        else:
            date_str = str(day)[:10]
        messages_by_day.append({
            "date": date_str,
            "user": int(r.user or 0),
            "assistant": int(r.assistant or 0),
        })

    # ------- Tempo médio de resposta da IA (em ms) -------
    q_msgs_all = (
        db.query(Message.thread_id, Message.role, Message.created_at)
        .join(Thread, Thread.id == Message.thread_id)
        .order_by(Message.thread_id.asc(), Message.id.asc())
    )
    msgs_all = _stats_thread_scope(q_msgs_all, user).all()
    last_user_ts_by_thread: dict[int, datetime] = {}
    deltas_ms: list[int] = []
    for thread_id, role, created_at in msgs_all:
        if role == "user":
            last_user_ts_by_thread[thread_id] = created_at
        elif role == "assistant":
            ts_user = last_user_ts_by_thread.get(thread_id)
            if ts_user and created_at and created_at >= ts_user:
                delta = (created_at - ts_user).total_seconds() * 1000.0
                # limita outliers absurdos, se quiser
                if 0 <= delta < (7 * 24 * 60 * 60 * 1000):  # < 7 dias
                    deltas_ms.append(int(delta))

    avg_assistant_response_ms = int(sum(deltas_ms) / len(deltas_ms)) if deltas_ms else None

    # ------- Distribuição de leads por temperatura -------
    q_lead = db.query(Thread.lead_level, func.count(Thread.id).label("count")).group_by(Thread.lead_level)
    if getattr(user, "tenant_id", None) is not None:
        q_lead = q_lead.filter(Thread.tenant_id == user.tenant_id)
    else:
        q_lead = q_lead.filter(Thread.user_id == user.id)
    lead_levels = q_lead.all()
    lead_distribution = {"quente": 0, "morno": 0, "frio": 0, "desconhecido": 0}
    for level, count in lead_levels:
        if level in lead_distribution:
            lead_distribution[level] = int(count or 0)
        else:
            # Leads sem classificação
            lead_distribution["desconhecido"] += int(count or 0)
    
    # Se não tiver nenhum lead classificado, conta os que não têm lead_level
    if sum(lead_distribution.values()) < threads_count:
        lead_distribution["desconhecido"] = threads_count - sum([lead_distribution["quente"], lead_distribution["morno"], lead_distribution["frio"]])

    # ------- Mensagens por hora do dia (0-23) -------
    hour_expr = func.strftime("%H", Message.created_at) if is_sqlite else func.extract("hour", Message.created_at)
    q_hour = (
        db.query(
            hour_expr.label("hour"),
            func.count(Message.id).label("count")
        )
        .join(Thread, Thread.id == Message.thread_id)
        .group_by(hour_expr)
        .order_by(hour_expr.asc())
    )
    rows_hour = _stats_thread_scope(q_hour, user).all()
    messages_by_hour = [0] * 24
    for hour, count in rows_hour:
        h = int(hour or 0)  # SQLite retorna str "00"-"23", PostgreSQL retorna int
        if 0 <= h < 24:
            messages_by_hour[h] = int(count or 0)

    # ------- Threads criadas por dia (últimos 30 dias) -------
    from datetime import timedelta
    thirty_days_ago = datetime.now() - timedelta(days=30)
    day_expr_t = func.date(Thread.created_at) if is_sqlite else func.date_trunc("day", Thread.created_at)
    q_tbd = (
        db.query(
            day_expr_t.label("day"),
            func.count(Thread.id).label("count")
        )
        .filter(Thread.created_at >= thirty_days_ago)
        .group_by(day_expr_t)
        .order_by(day_expr_t.asc())
    )
    if getattr(user, "tenant_id", None) is not None:
        q_tbd = q_tbd.filter(Thread.tenant_id == user.tenant_id)
    else:
        q_tbd = q_tbd.filter(Thread.user_id == user.id)
    threads_by_day = q_tbd.all()
    threads_growth = []
    for r in threads_by_day:
        day = r[0]
        if hasattr(day, "date"):
            date_str = day.date().isoformat()
        else:
            date_str = str(day)[:10]
        threads_growth.append({
            "date": date_str,
            "count": int(r.count or 0)
        })

    # ------- Distribuição por origem -------
    q_orig = db.query(Thread.origin, func.count(Thread.id).label("count")).group_by(Thread.origin)
    if getattr(user, "tenant_id", None) is not None:
        q_orig = q_orig.filter(Thread.tenant_id == user.tenant_id)
    else:
        q_orig = q_orig.filter(Thread.user_id == user.id)
    origins = q_orig.all()
    origin_distribution = []
    for origin, count in origins:
        origin_name = origin or "sem_origem"
        origin_distribution.append({
            "origin": origin_name.replace("_", " ").title(),
            "count": int(count or 0)
        })

    # ------- Taxa de resposta (threads com pelo menos 1 resposta do assistente) -------
    q_resp = (
        db.query(func.count(func.distinct(Message.thread_id)))
        .join(Thread, Thread.id == Message.thread_id)
        .filter(Message.role == "assistant")
    )
    q_resp = _stats_thread_scope(q_resp, user)
    threads_with_response = (q_resp.scalar()) or 0
    response_rate = (threads_with_response / threads_count * 100) if threads_count > 0 else 0

    return {
        "threads": threads_count,
        "user_messages": user_msgs,
        "assistant_messages": assistant_msgs,
        "total_messages": total_msgs,
        "last_activity": last_activity,
        "messages_by_day": messages_by_day,
        "avg_assistant_response_ms": avg_assistant_response_ms,
        "lead_levels": lead_distribution,  # ✅ distribuição de leads
        "messages_by_hour": messages_by_hour,  # ✅ mensagens por hora (24 posições)
        "threads_growth": threads_growth,  # ✅ crescimento de conversas
        "origin_distribution": origin_distribution,  # ✅ distribuição por origem
        "response_rate": round(response_rate, 1),  # ✅ taxa de resposta (%)
    }


# -----------------------------
# WebSocket por thread (tempo real)
# -----------------------------
@app.websocket("/ws/threads/{thread_id}")
async def ws_thread(
    websocket: WebSocket,
    thread_id: str,
    token: Optional[str] = Query(None),
):
    # Authenticate before accepting connection
    if not token:
        await websocket.close(code=1008, reason="Missing token")
        return
    
    # Get database session manually (can't use Depends in WebSocket)
    db = SessionLocal()
    try:
        user = _user_from_query_token(db, token)
        try:
            check_feature(user, db, "chat")
        except HTTPException:
            await websocket.close(code=1008, reason="Feature disabled for this tenant")
            return
        try:
            _get_tenant_thread_or_404(db, int(thread_id), user)
        except HTTPException:
            await websocket.close(code=1008, reason="Thread not found")
            return
    except Exception:
        await websocket.close(code=1008, reason="Invalid token")
        return
    finally:
        db.close()
    
    await hub.connect(thread_id, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        await hub.disconnect(thread_id, websocket)


# -----------------------------
# Webhook para atualização de dados WooCommerce
# -----------------------------
@app.post("/webhooks/wc-update")
async def wc_update_webhook(
    request: Request,
    x_wc_webhook_source: Optional[str] = Header(None, alias="X-WC-Webhook-Source"),
):
    """
    Endpoint para receber webhooks do WooCommerce quando produtos são atualizados.
    Pode ser configurado no WooCommerce: Configurações > Avançado > Webhooks
    """
    import subprocess
    import os
    
    # Verifica se é um webhook válido (opcional: adicionar validação de assinatura)
    # Por enquanto, aceita qualquer requisição POST
    
    try:
        # Executa o script de atualização em background
        script_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "collect_wc_data.py")
        
        # Executa o script Python
        process = subprocess.Popen(
            ["python3", script_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=os.path.dirname(script_path)
        )
        
        # Não espera o processo terminar (executa em background)
        # O processo continuará rodando mesmo após a resposta
        
        return {
            "status": "accepted",
            "message": "Atualização de dados iniciada em background"
        }
    except Exception as e:
        logging.error(f"Erro ao processar webhook WooCommerce: {e}")
        return JSONResponse(
            status_code=500,
            content={"status": "error", "message": str(e)}
        )


@app.post("/admin/update-wc-data")
async def manual_update_wc_data(
    current_user: User = Depends(get_current_user),
):
    """
    Endpoint manual para atualizar dados do WooCommerce (requer autenticação)
    """
    import subprocess
    import os
    
    try:
        script_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "collect_wc_data.py")
        
        # Executa o script e captura a saída
        result = subprocess.run(
            ["python3", script_path],
            capture_output=True,
            text=True,
            cwd=os.path.dirname(script_path),
            timeout=300  # 5 minutos de timeout
        )
        
        if result.returncode == 0:
            return {
                "status": "success",
                "message": "Dados atualizados com sucesso",
                "output": result.stdout
            }
        else:
            return JSONResponse(
                status_code=500,
                content={
                    "status": "error",
                    "message": "Erro ao atualizar dados",
                    "error": result.stderr
                }
            )
    except subprocess.TimeoutExpired:
        return JSONResponse(
            status_code=500,
            content={"status": "error", "message": "Timeout ao atualizar dados"}
        )
    except Exception as e:
        logging.error(f"Erro ao atualizar dados WooCommerce: {e}")
        return JSONResponse(
            status_code=500,
            content={"status": "error", "message": str(e)}
        )
