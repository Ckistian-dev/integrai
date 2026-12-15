import json
import os
import asyncio
import hashlib
import re
import time
import unicodedata
import anyio
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Body, Request, BackgroundTasks, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy import or_
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from pydantic import BaseModel
from typing import Optional, Dict, Any, Tuple, List
from app.core.db.database import get_db, SessionLocal
from app.api.dependencies import get_current_active_user
from app.core.db import models
from app.core.service.intelipost_service import IntelipostService
from app.crud import crud_user
from app.core.logger import log_info, log_error, log_warning
from app.core.error_codes import IntelipostErrorCode, LogStatus

router = APIRouter()

security_basic = HTTPBasic(auto_error=False)

# ==============================================================================
# Controle de Deduplicação Exata de Payloads e Ocorrências Intelipost
# Regra: Só exclui se for 100% exatamente idêntica; caso contrário, processa sem perder nenhuma
# ==============================================================================
_PAYLOAD_LOCK = threading.Lock()
_RECENT_PAYLOAD_HASHES: Dict[str, float] = OrderedDict()  # hash -> timestamp
_IN_FLIGHT_PAYLOADS = set()
PAYLOAD_DEDUP_TTL = 300.0  # 5 minutos
MAX_PAYLOAD_CACHE_SIZE = 5000

def _calculate_payload_hash(payload: Any) -> str:
    """Gera hash canônico do payload JSON para detecção de requisições exatamente idênticas."""
    try:
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        canonical = str(payload)
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()

def _check_and_register_payload(payload_hash: str) -> bool:
    """
    Retorna True se for uma requisição com payload exatamente idêntico já em processamento
    ou recebida nos últimos minutos. Caso contrário, registra e retorna False.
    """
    now = time.time()
    with _PAYLOAD_LOCK:
        if payload_hash in _IN_FLIGHT_PAYLOADS:
            return True

        # Limpeza por TTL
        expired = [h for h, ts in _RECENT_PAYLOAD_HASHES.items() if (now - ts) > PAYLOAD_DEDUP_TTL]
        for h in expired:
            _RECENT_PAYLOAD_HASHES.pop(h, None)

        if payload_hash in _RECENT_PAYLOAD_HASHES:
            return True

        _IN_FLIGHT_PAYLOADS.add(payload_hash)
        return False

def _finish_payload(payload_hash: str):
    """Finaliza o processamento do payload e o armazena no histórico recente."""
    now = time.time()
    with _PAYLOAD_LOCK:
        _IN_FLIGHT_PAYLOADS.discard(payload_hash)
        _RECENT_PAYLOAD_HASHES[payload_hash] = now
        while len(_RECENT_PAYLOAD_HASHES) > MAX_PAYLOAD_CACHE_SIZE:
            _RECENT_PAYLOAD_HASHES.popitem(last=False)

def _normalize_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()

def _normalize_date_str(val: Any) -> str:
    if not val:
        return ""
    s = str(val).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.isoformat()
    except Exception:
        return s

def _is_exact_duplicate_occurrence(new_entry: Dict[str, Any], existing_entry: Dict[str, Any]) -> bool:
    """
    Compara duas ocorrências e retorna True APENAS se todos os 8 atributos forem EXATAMENTE IDÊNTICOS.
    Se qualquer atributo for diferente (ex: status mudou, data mudou, mensagem mudou, tracking mudou),
    retorna False para que a ocorrência seja processada sem perder nenhuma atualização.
    """
    if not isinstance(existing_entry, dict):
        return False

    # 1. Status
    if _normalize_str(new_entry.get("status")) != _normalize_str(existing_entry.get("status")):
        return False

    # 2. State do volume
    if _normalize_str(new_entry.get("state")) != _normalize_str(existing_entry.get("state")):
        return False

    # 3. Micro State
    if _normalize_str(new_entry.get("micro_state")) != _normalize_str(existing_entry.get("micro_state")):
        return False

    # 4. Mensagem do provedor / transportadora
    if _normalize_str(new_entry.get("provider_message")) != _normalize_str(existing_entry.get("provider_message")):
        return False

    # 5. Data da ocorrência
    new_date = _normalize_date_str(new_entry.get("event_date"))
    old_date = _normalize_date_str(existing_entry.get("event_date"))
    if new_date != old_date:
        return False

    # 6. Código de rastreio
    if _normalize_str(new_entry.get("tracking_code")) != _normalize_str(existing_entry.get("tracking_code")):
        return False

    # 7. URL de rastreio
    if _normalize_str(new_entry.get("tracking_url")) != _normalize_str(existing_entry.get("tracking_url")):
        return False

    # 8. Número do volume
    if _normalize_str(new_entry.get("volume_number")) != _normalize_str(existing_entry.get("volume_number")):
        return False

    return True

# Limitação estrita de concorrência para tarefas em background (evita esgotar o connection pool do SQLAlchemy)
_MELI_SYNC_SEMAPHORE = asyncio.Semaphore(2)
_SHOPEE_SYNC_SEMAPHORE = asyncio.Semaphore(2)

# Controle de serialização por pedido e estado sincronizado
_ORDER_SYNC_LOCKS: Dict[Tuple[str, int], asyncio.Lock] = {}
_ORDER_LOCK_DICT_LOCK = asyncio.Lock()
_LAST_SYNCED_STATE: Dict[Tuple[str, int], Tuple[Any, ...]] = {}
_ACTIVE_SYNC_ORDERS = set()  # Mantido para retrocompatibilidade
_LAST_POLLED_AT: Dict[int, float] = {}
_MAX_LAST_POLLED_AT_ENTRIES = 10000
_UNSET = object()


def _record_last_polled(pedido_id: int) -> None:
    _LAST_POLLED_AT.pop(pedido_id, None)
    _LAST_POLLED_AT[pedido_id] = time.time()
    while len(_LAST_POLLED_AT) > _MAX_LAST_POLLED_AT_ENTRIES:
        _LAST_POLLED_AT.pop(next(iter(_LAST_POLLED_AT)), None)


def _to_utc_datetime(dt: Any) -> Optional[datetime]:
    if dt is None:
        return None
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    return _parse_intelipost_datetime(iso_val=dt)


def _is_ml_order(pedido: models.Pedido) -> bool:
    return bool(
        getattr(pedido, "meli_order_id", None)
        or getattr(pedido, "meli_pack_id", None)
        or getattr(pedido, "meli_shipment_id", None)
        or "mercado livre" in (getattr(pedido, "origem_venda", None) or "").lower()
        or "pedido ml:" in (getattr(pedido, "observacao", None) or "").lower()
        or "id ml:" in (getattr(pedido, "observacao", None) or "").lower()
    )


def _is_shopee_order(pedido: models.Pedido) -> bool:
    return bool(
        getattr(pedido, "shopee_order_sn", None)
        or "shopee" in (getattr(pedido, "origem_venda", None) or "").lower()
        or "pedido shopee" in (getattr(pedido, "observacao", None) or "").lower()
    )


def _normalize_intelipost_text(val: Any) -> str:
    """Normaliza estado Intelipost em maiúsculas sem acentos e com espaços colapsados."""
    if not val:
        return ""
    raw = str(val).strip().upper()
    no_accents = "".join(c for c in unicodedata.normalize("NFD", raw) if unicodedata.category(c) != "Mn")
    return " ".join(no_accents.split())


def _classify_intelipost_state(state_val: Any) -> Optional[str]:
    """
    Classifica com precisão os estados oficiais da Intelipost sem falsos positivos por substring
    (ex: 'TO_BE_DELIVERED' e 'NOT_DELIVERED' nunca podem casar como 'DELIVERED').
    """
    norm = _normalize_intelipost_text(state_val)
    if not norm:
        return None

    norm_underscore = norm.replace(" ", "_")

    # 1. Saída para entrega (verificar ANTES de delivered)
    if norm_underscore in {"TO_BE_DELIVERED", "OUT_FOR_DELIVERY", "SAIU_PARA_ENTREGA"} or any(
        tok in norm_underscore for tok in ("TO_BE_DELIVERED", "OUT_FOR_DELIVERY", "SAIU_PARA_ENTREGA")
    ):
        return "out_for_delivery"

    # 2. Averiguar falha / tentativa falha não terminal
    if norm_underscore in {"CLARIFY_DELIVERY_FAIL", "AVERIGUAR_FALHA_NA_ENTREGA"} or "CLARIFY_DELIVERY_FAIL" in norm_underscore or "AVERIGUAR" in norm_underscore:
        return "clarify_delivery_fail"

    # 3. Falha definitiva / Não entregue (verificar ANTES de delivered)
    if norm_underscore in {"DELIVERY_FAILED", "NOT_DELIVERED", "FALHA_NA_ENTREGA", "NAO_ENTREGUE"} or any(
        tok in norm_underscore for tok in ("DELIVERY_FAILED", "NOT_DELIVERED", "FALHA_NA_ENTREGA", "NAO_ENTREGUE")
    ):
        return "delivery_failed"

    # 4. Cancelamento
    if norm_underscore in {"CANCELLED", "CANCELED", "CANCELADO"}:
        return "cancelled"

    # 5. Entregue (somente match exato ou token isolado sem prefixo negativo/futuro)
    tokens = set(norm_underscore.split("_"))
    if norm_underscore in {"DELIVERED", "ENTREGUE", "ENTREGA_REALIZADA"} or (
        ("DELIVERED" in tokens or "ENTREGUE" in tokens)
        and not ({"TO", "BE", "NOT", "NAO", "FAIL", "FAILED"} & tokens)
    ):
        return "delivered"

    # 6. Em trânsito / Despachado
    if norm_underscore in {"SHIPPED", "IN_TRANSIT", "EM_TRANSITO", "TRANSITO", "DESPACHADO", "COLETADO"} or any(
        tok in norm_underscore for tok in ("IN_TRANSIT", "EM_TRANSITO", "SHIPPED", "DESPACHADO")
    ):
        return "shipped"

    return None


async def _get_order_sync_lock(platform: str, pedido_id: int) -> asyncio.Lock:
    key = (platform, pedido_id)
    async with _ORDER_LOCK_DICT_LOCK:
        if key not in _ORDER_SYNC_LOCKS:
            _ORDER_SYNC_LOCKS[key] = asyncio.Lock()
        return _ORDER_SYNC_LOCKS[key]

async def _sync_meli_order_background(pedido_id: int, id_empresa: int, tracking_url: Optional[str] = None) -> bool:
    order_lock = await _get_order_sync_lock("meli", pedido_id)
    async with order_lock:
        async with _MELI_SYNC_SEMAPHORE:
            from app.core.db.database import SessionLocal
            from app.core.service.meli_service import MeliService
            from app.core.db import models

            db_bg = SessionLocal()
            try:
                pedido = db_bg.query(models.Pedido).filter(models.Pedido.id == pedido_id).first()
                if not pedido:
                    return False

                situacao_val = pedido.situacao.value if hasattr(pedido.situacao, "value") else str(pedido.situacao or "")
                current_state = (
                    situacao_val.strip(),
                    str(pedido.status_intelipost or "").strip(),
                    str(pedido.intelipost_tracking_code or "").strip(),
                    str(pedido.intelipost_tracking_url or "").strip(),
                    bool(getattr(pedido, "rastreio_enviado", False)),
                    str(getattr(pedido, "meli_status_envio", "") or "").strip(),
                )
                state_key = ("meli", pedido_id)
                last_state = _LAST_SYNCED_STATE.get(state_key)

                # Só ignora se for EXATAMENTE IDÊNTICO ao que já foi sincronizado com sucesso
                if last_state == current_state:
                    log_info(
                        "INTELIPOST",
                        "bg_sync",
                        "_sync_meli_order_background",
                        LogStatus.IGNORED_DUPLICATE,
                        f"Pedido #{pedido_id} já sincronizado com ML com este estado.",
                        context={
                            "pedido_id": pedido_id,
                            "id_empresa": id_empresa,
                            "status_intelipost": pedido.status_intelipost,
                        },
                    )
                    return False

                meli_svc = MeliService(db_bg, id_empresa)
                sync_ok = await meli_svc.update_meli_order_status(pedido)
                track_ok = True
                if tracking_url and not getattr(pedido, 'rastreio_enviado', False):
                    track_res = await meli_svc.send_meli_tracking_link(pedido, tracking_url)
                    if isinstance(track_res, dict) and track_res.get("status") == "error":
                        track_ok = False

                if sync_ok is not False and track_ok:
                    updated_sit = pedido.situacao.value if hasattr(pedido.situacao, "value") else str(pedido.situacao or "")
                    _LAST_SYNCED_STATE[state_key] = (
                        updated_sit.strip(),
                        str(pedido.status_intelipost or "").strip(),
                        str(pedido.intelipost_tracking_code or "").strip(),
                        str(pedido.intelipost_tracking_url or "").strip(),
                        bool(getattr(pedido, "rastreio_enviado", False)),
                        str(getattr(pedido, "meli_status_envio", "") or "").strip(),
                    )
                return sync_ok is True
            except Exception as e:
                log_error(
                    "INTELIPOST",
                    "bg_sync",
                    "_sync_meli_order_background",
                    IntelipostErrorCode.TRACKING_UPDATE_FAILED,
                    f"Erro ao sincronizar status ML em background para pedido #{pedido_id}.",
                    exc=e,
                    context={"pedido_id": pedido_id, "id_empresa": id_empresa},
                )
                return False
            finally:
                db_bg.close()

def _run_shopee_sync_sync(pedido_id: int, id_empresa: int, tracking_url: Optional[str] = None) -> bool:
    from app.core.db.database import SessionLocal
    from app.core.service.shopee_service import ShopeeService
    from app.core.db import models

    db_bg = SessionLocal()
    try:
        pedido = db_bg.query(models.Pedido).filter(models.Pedido.id == pedido_id).first()
        if not pedido:
            return False

        situacao_val = pedido.situacao.value if hasattr(pedido.situacao, "value") else str(pedido.situacao or "")
        current_state = (
            situacao_val.strip(),
            str(pedido.status_intelipost or "").strip(),
            str(pedido.intelipost_tracking_code or "").strip(),
            str(pedido.intelipost_tracking_url or "").strip(),
            str(getattr(pedido, "shopee_order_status", "") or "").strip(),
            bool(getattr(pedido, "rastreio_enviado", False)),
        )
        state_key = ("shopee", pedido_id)
        last_state = _LAST_SYNCED_STATE.get(state_key)

        # Só ignora se for EXATAMENTE IDÊNTICO ao que já foi sincronizado com sucesso
        if last_state == current_state:
            log_info(
                "INTELIPOST",
                "bg_sync",
                "_run_shopee_sync_sync",
                LogStatus.IGNORED_DUPLICATE,
                f"Pedido #{pedido_id} já sincronizado com Shopee com este estado.",
                context={
                    "pedido_id": pedido_id,
                    "id_empresa": id_empresa,
                    "status_intelipost": pedido.status_intelipost,
                },
            )
            return False

        shopee_svc = ShopeeService(db_bg, id_empresa)
        status_res = shopee_svc.update_shopee_order_status(pedido, is_manual=False)
        status_res_dict = status_res if isinstance(status_res, dict) else {}
        status_ok = bool(status_res_dict.get("success")) or status_res_dict.get("status") in ("info", "skipped")

        track_ok = True
        if tracking_url and not getattr(pedido, 'rastreio_enviado', False):
            track_res = shopee_svc.send_shopee_tracking_link(pedido, tracking_url)
            track_res_dict = track_res if isinstance(track_res, dict) else {}
            track_ok = bool(track_res_dict.get("success")) or track_res_dict.get("status") in ("info", "skipped")

        if status_ok and track_ok:
            updated_sit = pedido.situacao.value if hasattr(pedido.situacao, "value") else str(pedido.situacao or "")
            _LAST_SYNCED_STATE[state_key] = (
                updated_sit.strip(),
                str(pedido.status_intelipost or "").strip(),
                str(pedido.intelipost_tracking_code or "").strip(),
                str(pedido.intelipost_tracking_url or "").strip(),
                str(getattr(pedido, "shopee_order_status", "") or "").strip(),
                bool(getattr(pedido, "rastreio_enviado", False)),
            )
            return True
        return False
    except Exception as e:
        log_error(
            "INTELIPOST",
            "bg_sync",
            "_run_shopee_sync_sync",
            IntelipostErrorCode.TRACKING_UPDATE_FAILED,
            f"Erro ao sincronizar Shopee em background para pedido #{pedido_id}.",
            exc=e,
            context={"pedido_id": pedido_id, "id_empresa": id_empresa},
        )
        return False
    finally:
        db_bg.close()

async def _sync_shopee_order_background(pedido_id: int, id_empresa: int, tracking_url: Optional[str] = None) -> bool:
    order_lock = await _get_order_sync_lock("shopee", pedido_id)
    async with order_lock:
        async with _SHOPEE_SYNC_SEMAPHORE:
            return bool(await anyio.to_thread.run_sync(_run_shopee_sync_sync, pedido_id, id_empresa, tracking_url))

class AuthCacheEntry:
    def __init__(self, user_id: int, id_empresa: int):
        self.id = user_id
        self.id_empresa = id_empresa
        self.created_at = time.time()

# Cache de autenticação HTTP Basic (evita sobrecarga de CPU por Bcrypt e queries redundantes em rajadas de webhooks)
_auth_cache: Dict[str, AuthCacheEntry] = {}
AUTH_CACHE_TTL = 300  # 5 minutos

def _get_auth_key(username: str, password: str) -> str:
    combined = f"{username}:{password}".encode('utf-8')
    return hashlib.sha256(combined).hexdigest()

def verify_intelipost_basic_auth(
    credentials: Optional[HTTPBasicCredentials] = Depends(security_basic),
    db: Session = Depends(get_db)
) -> Optional[Any]:
    if not credentials:
        log_info(
            "INTELIPOST",
            "webhook_auth",
            "verify_intelipost_basic_auth",
            LogStatus.INFO,
            "Nenhum cabeçalho de autenticação HTTP Basic recebido.",
        )
        return None

    auth_key = _get_auth_key(credentials.username, credentials.password)
    cached = _auth_cache.get(auth_key)
    now = time.time()

    if cached and (now - cached.created_at) < AUTH_CACHE_TTL:
        return cached

    log_info(
        "INTELIPOST",
        "webhook_auth",
        "verify_intelipost_basic_auth",
        LogStatus.PROCESSING,
        "Autenticando credenciais HTTP Basic no webhook Intelipost.",
        context={"username": credentials.username},
    )
    user = crud_user.authenticate_user(db, email=credentials.username, senha=credentials.password)
    if not user:
        log_warning(
            "INTELIPOST",
            "webhook_auth",
            "verify_intelipost_basic_auth",
            IntelipostErrorCode.AUTH_FAILED,
            "Autenticação HTTP Basic falhou para o webhook Intelipost.",
            context={"username": credentials.username},
        )
        return None

    log_info(
        "INTELIPOST",
        "webhook_auth",
        "verify_intelipost_basic_auth",
        LogStatus.SUCCESS,
        "Autenticação HTTP Basic bem-sucedida.",
        context={"user_id": user.id, "id_empresa": user.id_empresa},
    )
    entry = AuthCacheEntry(user.id, user.id_empresa)
    _auth_cache[auth_key] = entry
    return user

class IntelipostFreteSelection(BaseModel):
    delivery_method_id: int
    final_shipping_cost: float
    delivery_method_name: str
    quote_id: Optional[int] = None
    prazo_entrega: Optional[int] = None

@router.post("/intelipost/webhook")
@router.post("/intelipost/webhook/ocorrencias")
@router.post("/intelipost/webhook/{subpath:path}")
def receber_webhook_intelipost(
    request: Request,
    background_tasks: BackgroundTasks,
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: Optional[Any] = Depends(verify_intelipost_basic_auth),
    subpath: Optional[str] = None
):
    """
    Recebe atualizações de status via Webhook da Intelipost.
    Suporta rotas dinâmicas/aninhadas e rotas com parâmetros de ocorrências.
    Descarta duplicatas APENAS se forem 100% exatamente idênticas.
    Processa todas as atualizações sem perda de nenhuma ocorrência.
    """
    # 0. Deduplicação em nível de Payload JSON exato (rajadas/retries de rede)
    payload_hash = _calculate_payload_hash(payload)
    if _check_and_register_payload(payload_hash):
        log_info(
            "INTELIPOST",
            "webhook",
            "receber_webhook_intelipost",
            LogStatus.IGNORED_DUPLICATE,
            "Payload duplicado exatamente idêntico detectado; ignorando duplicata.",
            context={
                "payload_hash": payload_hash[:12],
                "order_number": payload.get("order_number") or payload.get("sales_order_number"),
                "shipment_order_id": payload.get("shipment_order_id") or payload.get("db_id"),
                "id_empresa": current_user.id_empresa if current_user else None,
            },
        )
        return {
            "status": "success",
            "message": "Webhook duplicado exatamente idêntico ignorado com sucesso.",
            "duplicada_ignorada": True,
            "payload_hash": payload_hash
        }

    try:
        return _processar_webhook_intelipost(
            request=request,
            background_tasks=background_tasks,
            payload=payload,
            db=db,
            current_user=current_user,
            subpath=subpath
        )
    finally:
        _finish_payload(payload_hash)


_INT32_MAX = 2147483647


def _parse_intelipost_datetime(iso_val: Any = None, epoch_ms: Any = None) -> Optional[datetime]:
    if iso_val:
        try:
            dt = datetime.fromisoformat(str(iso_val).strip().replace("Z", "+00:00"))
            if dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            pass
    if epoch_ms is not None:
        try:
            return datetime.fromtimestamp(float(epoch_ms) / 1000.0, tz=timezone.utc)
        except Exception:
            pass
    return None


def _is_meli_status_delivered(meli_status_val: Any) -> bool:
    if not isinstance(meli_status_val, str):
        return False
    macro = meli_status_val.split("(")[0].strip().lower()
    return macro in ("delivered", "entregue")


def _pick_latest_history_item(raw_history: Any) -> Dict[str, Any]:
    if isinstance(raw_history, dict):
        return raw_history
    if not isinstance(raw_history, list):
        return {}
    dict_items = [item for item in raw_history if isinstance(item, dict)]
    if not dict_items:
        return {}

    def _sort_key(indexed_item: Tuple[int, Dict[str, Any]]) -> Tuple[int, float, int]:
        idx, item = indexed_item
        dt = _parse_intelipost_datetime(
            iso_val=item.get("event_date_iso") or item.get("created_iso"),
            epoch_ms=item.get("event_date"),
        )
        if dt is not None:
            return (1, dt.timestamp(), idx)
        return (0, 0.0, idx)

    return max(enumerate(dict_items), key=_sort_key)[1]


def _extract_intelipost_event_fields(payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        payload = {}

    volumes = payload.get("shipment_order_volume_array")
    first_volume = next((v for v in volumes if isinstance(v, dict)), {}) if isinstance(volumes, list) else {}

    history = _pick_latest_history_item(payload.get("history"))
    if not history:
        history = _pick_latest_history_item(payload.get("shipment_order_volume_state_history_array"))
    if not history:
        history = _pick_latest_history_item(payload.get("shipment_order_volume_state_history"))
    if not history and first_volume:
        history = _pick_latest_history_item(first_volume.get("shipment_order_volume_state_history_array"))
    if not history and first_volume:
        history = _pick_latest_history_item(first_volume.get("shipment_order_volume_state_history"))

    micro_state = history.get("shipment_volume_micro_state")
    if not isinstance(micro_state, dict):
        micro_state = {}

    status_encontrado = (
        history.get("shipment_order_volume_state_localized")
        or history.get("shipment_order_volume_state_title")
        or history.get("shipment_order_volume_state_name")
        or micro_state.get("shipment_volume_state_localized")
        or micro_state.get("default_name")
        or micro_state.get("name")
        or history.get("shipment_order_volume_state")
        or first_volume.get("shipment_order_volume_state_localized")
        or first_volume.get("shipment_order_volume_state_title")
        or first_volume.get("shipment_order_volume_state_name")
        or first_volume.get("shipment_order_volume_state")
        or payload.get("shipment_order_volume_state_localized")
        or payload.get("shipment_order_volume_state_title")
        or payload.get("order_status")
        or payload.get("status")
        or payload.get("shipment_order_volume_state")
    )

    tracking_code = (
        payload.get("tracking_code")
        or history.get("tracking_code")
        or first_volume.get("tracking_code")
        or first_volume.get("rastreamento")
        or payload.get("rastreamento")
        or history.get("rastreamento")
        or history.get("shipment_order_volume_id")
        or first_volume.get("shipment_order_volume_id")
    )
    if tracking_code is not None:
        tracking_code = str(tracking_code)

    tracking_url = (
        payload.get("tracking_url")
        or history.get("tracking_url")
        or first_volume.get("tracking_url")
    )

    provider_message = (
        history.get("provider_message")
        or history.get("esprinter_message")
        or micro_state.get("description")
        or history.get("shipment_order_volume_state_localized")
        or first_volume.get("shipment_order_volume_state_localized")
    )

    hist_iso = history.get("event_date_iso") or history.get("created_iso")
    hist_raw = history.get("event_date") if history.get("event_date") is not None else history.get("created")
    event_date_dt = _parse_intelipost_datetime(iso_val=hist_iso, epoch_ms=hist_raw)
    if event_date_dt is not None:
        event_date_iso = hist_iso
    else:
        fallback_iso = (
            first_volume.get("event_date_iso")
            or first_volume.get("created_iso")
            or payload.get("event_date_iso")
            or payload.get("created_iso")
        )
        fallback_raw = (
            first_volume.get("event_date")
            if first_volume.get("event_date") is not None
            else (
                first_volume.get("created")
                if first_volume.get("created") is not None
                else (payload.get("event_date") if payload.get("event_date") is not None else payload.get("created"))
            )
        )
        event_date_iso = hist_iso or fallback_iso
        event_date_dt = _parse_intelipost_datetime(iso_val=fallback_iso, epoch_ms=fallback_raw)

    estimated_delivery_dt = None
    est_del_obj = payload.get("estimated_delivery_date")
    if isinstance(est_del_obj, dict):
        client_est = est_del_obj.get("client", {})
        if isinstance(client_est, dict):
            estimated_delivery_dt = _parse_intelipost_datetime(
                iso_val=client_est.get("current_iso") or client_est.get("original_iso"),
                epoch_ms=client_est.get("current"),
            )

    shipment_order_id = (
        payload.get("shipment_order_id")
        or payload.get("db_id")
        or payload.get("id")
        or history.get("shipment_order_id")
        or first_volume.get("shipment_order_id")
    )
    order_number = payload.get("order_number") or payload.get("sales_order_number")

    invoice_data = payload.get("invoice", {}) if isinstance(payload.get("invoice"), dict) else {}
    invoice_key = invoice_data.get("invoice_key")
    invoice_number = invoice_data.get("invoice_number")
    invoice_series = invoice_data.get("invoice_series")

    volume_state = (
        history.get("shipment_order_volume_state")
        or first_volume.get("shipment_order_volume_state")
        or payload.get("shipment_order_volume_state")
    )
    volume_number = payload.get("volume_number")
    if volume_number is None:
        volume_number = history.get("shipment_order_volume_number") or first_volume.get("shipment_order_volume_number")

    state_candidates = [
        history.get("shipment_order_volume_state"),
        micro_state.get("shipment_volume_state"),
        first_volume.get("shipment_order_volume_state"),
        status_encontrado,
        payload.get("shipment_order_volume_state"),
    ]

    return {
        "history": history,
        "micro_state": micro_state,
        "first_volume": first_volume,
        "status_encontrado": status_encontrado,
        "volume_state": volume_state,
        "micro_state_name": micro_state.get("name") or micro_state.get("default_name"),
        "tracking_code": tracking_code,
        "tracking_url": tracking_url,
        "provider_message": provider_message,
        "event_date_iso": event_date_iso,
        "event_date_dt": event_date_dt,
        "estimated_delivery_dt": estimated_delivery_dt,
        "shipment_order_id": shipment_order_id,
        "order_number": order_number,
        "invoice_key": invoice_key,
        "invoice_number": invoice_number,
        "invoice_series": invoice_series,
        "volume_number": volume_number,
        "state_candidates": state_candidates,
    }


def _extract_intelipost_chronological_events(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extrai ocorrências de rastreio em ordem cronológica crescente a partir do payload/consulta."""
    if not isinstance(payload, dict):
        return [_extract_intelipost_event_fields({})]

    volumes = payload.get("shipment_order_volume_array")
    volume_dicts = [v for v in volumes if isinstance(v, dict)] if isinstance(volumes, list) else []
    first_volume = volume_dicts[0] if volume_dicts else {}

    collected: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []

    for key in ("history", "shipment_order_volume_state_history_array", "shipment_order_volume_state_history"):
        raw = payload.get(key)
        if isinstance(raw, dict) and raw:
            collected = [(first_volume, raw)]
            break
        if isinstance(raw, list):
            items = [item for item in raw if isinstance(item, dict) and item]
            if items:
                collected = [(first_volume, item) for item in items]
                break

    if not collected and volume_dicts:
        for vol in volume_dicts:
            for key in ("shipment_order_volume_state_history_array", "shipment_order_volume_state_history"):
                raw = vol.get(key)
                if isinstance(raw, dict) and raw:
                    collected.append((vol, raw))
                    break
                if isinstance(raw, list):
                    items = [item for item in raw if isinstance(item, dict) and item]
                    if items:
                        for item in items:
                            collected.append((vol, item))
                        break

    if not collected:
        return [_extract_intelipost_event_fields(payload)]

    def _chrono_key(indexed_pair: Tuple[int, Tuple[Dict[str, Any], Dict[str, Any]]]) -> Tuple[int, float, int]:
        idx, (_, item) = indexed_pair
        dt = _parse_intelipost_datetime(
            iso_val=item.get("event_date_iso") or item.get("created_iso"),
            epoch_ms=item.get("event_date") if item.get("event_date") is not None else item.get("created"),
        )
        if dt is not None:
            return (1, dt.timestamp(), idx)
        return (0, 0.0, -idx)

    sorted_pairs = [pair for _, pair in sorted(enumerate(collected), key=_chrono_key)]
    events: List[Dict[str, Any]] = []
    for vol, hist_item in sorted_pairs:
        single_payload = dict(payload)
        single_payload["history"] = hist_item
        if vol:
            single_payload["shipment_order_volume_array"] = [vol]
        events.append(_extract_intelipost_event_fields(single_payload))

    return events


def _apply_intelipost_occurrence_to_pedido(
    db: Session,
    pedido: models.Pedido,
    event_fields: Dict[str, Any],
    id_empresa: Optional[int] = None,
    meli_campo_rastreio: Any = _UNSET,
    shopee_campo_rastreio: Any = _UNSET,
) -> Dict[str, Any]:
    status_encontrado = event_fields.get("status_encontrado")
    tracking_code = event_fields.get("tracking_code")
    tracking_url = event_fields.get("tracking_url")
    provider_message = event_fields.get("provider_message")
    event_date_iso = event_fields.get("event_date_iso")
    event_date_dt = event_fields.get("event_date_dt")
    estimated_delivery_dt = event_fields.get("estimated_delivery_dt")
    shipment_order_id = event_fields.get("shipment_order_id")
    order_number = event_fields.get("order_number")
    invoice_key = event_fields.get("invoice_key")
    invoice_number = event_fields.get("invoice_number")

    history_entry = {
        "status": str(status_encontrado) if status_encontrado else None,
        "state": event_fields.get("volume_state"),
        "micro_state": event_fields.get("micro_state_name"),
        "provider_message": str(provider_message) if provider_message else None,
        "event_date": str(event_date_iso) if event_date_iso else (event_date_dt.isoformat() if event_date_dt else None),
        "tracking_code": tracking_code,
        "tracking_url": str(tracking_url) if tracking_url else None,
        "volume_number": event_fields.get("volume_number"),
        "recebido_em": datetime.now().isoformat(),
    }

    current_history = list(pedido.intelipost_historico) if isinstance(pedido.intelipost_historico, list) else []

    is_exact_duplicate_in_history = any(
        _is_exact_duplicate_occurrence(history_entry, existing)
        for existing in current_history
    )

    incoming_dt_utc = _to_utc_datetime(event_date_dt)
    existing_dt_utc = _to_utc_datetime(getattr(pedido, "intelipost_data_ocorrencia", None))
    is_older_event = bool(incoming_dt_utc and existing_dt_utc and incoming_dt_utc < existing_dt_utc)

    status_antigo = pedido.status_intelipost
    situacao_antiga = getattr(pedido, "situacao", None)
    novo_status = str(status_encontrado) if status_encontrado else None
    status_mudou = bool(not is_older_event and novo_status and novo_status != status_antigo)

    tracking_antigo_code = pedido.intelipost_tracking_code
    tracking_antigo_url = pedido.intelipost_tracking_url
    tracking_mudou = bool(
        (tracking_code and tracking_code != tracking_antigo_code)
        or (tracking_url and str(tracking_url) != str(tracking_antigo_url or ""))
    )

    classified_state = None
    for cand in event_fields.get("state_candidates") or []:
        if cand:
            classified_state = _classify_intelipost_state(cand)
            if classified_state:
                break

    empresa_id = id_empresa or pedido.id_empresa

    is_ml_order = _is_ml_order(pedido)
    is_shopee_order = _is_shopee_order(pedido)

    ml_delivered_pending = bool(
        is_ml_order
        and classified_state == "delivered"
        and not _is_meli_status_delivered(getattr(pedido, "meli_status_envio", None))
    )

    if is_exact_duplicate_in_history and (is_older_event or (not status_mudou and not tracking_mudou)):
        return {
            "duplicada_ignorada": True,
            "status_antigo": status_antigo,
            "novo_status": novo_status,
            "status_mudou": False,
            "situacao_mudou": False,
            "tracking_mudou": False,
            "classified_state": classified_state,
            "is_ml_order": is_ml_order,
            "is_shopee_order": is_shopee_order,
            "meli_tracking_to_send": None,
            "shopee_tracking_to_send": None,
            "should_sync": ml_delivered_pending,
            "empresa_id": empresa_id,
        }

    if shipment_order_id and not getattr(pedido, "intelipost_id", None):
        pedido.intelipost_id = str(shipment_order_id)

    if order_number and not getattr(pedido, "id_pedido_intelipost", None):
        pedido.id_pedido_intelipost = str(order_number)

    if tracking_code and (not is_older_event or not getattr(pedido, "intelipost_tracking_code", None)):
        pedido.intelipost_tracking_code = tracking_code

    if tracking_url and (not is_older_event or not getattr(pedido, "intelipost_tracking_url", None)):
        pedido.intelipost_tracking_url = str(tracking_url)

    if invoice_key and not pedido.chave_acesso:
        pedido.chave_acesso = str(invoice_key)

    if invoice_number and not pedido.numero_nf:
        pedido.numero_nf = str(invoice_number)

    if not is_older_event:
        if status_encontrado:
            pedido.status_intelipost = str(status_encontrado)

        if shipment_order_id:
            pedido.intelipost_id = str(shipment_order_id)

        if order_number:
            pedido.id_pedido_intelipost = str(order_number)

        if provider_message:
            pedido.intelipost_mensagem = str(provider_message)

        if event_date_dt:
            pedido.intelipost_data_ocorrencia = event_date_dt

        if estimated_delivery_dt:
            pedido.intelipost_data_entrega_estimada = estimated_delivery_dt.date()
            if not pedido.data_entrega:
                pedido.data_entrega = estimated_delivery_dt.date()

        ref_date = event_date_dt.date() if event_date_dt else datetime.now().date()

        if classified_state == "delivered":
            if not pedido.data_finalizacao:
                pedido.data_finalizacao = ref_date
            if not pedido.data_entrega:
                pedido.data_entrega = ref_date
            if hasattr(models, "PedidoSituacaoEnum") and hasattr(models.PedidoSituacaoEnum, "entregue"):
                pedido.situacao = models.PedidoSituacaoEnum.entregue
        elif classified_state == "out_for_delivery":
            if not pedido.data_despacho:
                pedido.data_despacho = ref_date
            if pedido.situacao not in [
                getattr(models.PedidoSituacaoEnum, "entregue", None),
                getattr(models.PedidoSituacaoEnum, "cancelado", None),
            ]:
                if hasattr(models, "PedidoSituacaoEnum") and hasattr(models.PedidoSituacaoEnum, "saiu_para_entrega"):
                    pedido.situacao = models.PedidoSituacaoEnum.saiu_para_entrega
        elif classified_state == "shipped":
            if not pedido.data_despacho:
                pedido.data_despacho = ref_date
            if hasattr(models, "PedidoSituacaoEnum") and pedido.situacao in [
                models.PedidoSituacaoEnum.orcamento,
                models.PedidoSituacaoEnum.aprovacao,
                models.PedidoSituacaoEnum.programacao,
                models.PedidoSituacaoEnum.producao,
                models.PedidoSituacaoEnum.embalagem,
                models.PedidoSituacaoEnum.faturamento,
                models.PedidoSituacaoEnum.expedicao,
            ]:
                pedido.situacao = models.PedidoSituacaoEnum.despachado

    if not is_exact_duplicate_in_history:
        current_history.append(history_entry)
        pedido.intelipost_historico = current_history
        flag_modified(pedido, "intelipost_historico")

    meli_tracking_to_send = None
    shopee_tracking_to_send = None

    if (tracking_url or tracking_code or getattr(pedido, "intelipost_tracking_url", None)) and not getattr(pedido, "rastreio_enviado", False):
        if is_ml_order:
            if meli_campo_rastreio is _UNSET:
                meli_cfg = db.query(models.MeliConfiguracao.campo_link_rastreio).filter(
                    models.MeliConfiguracao.id_empresa == empresa_id
                ).first()
                meli_campo = meli_cfg[0] if meli_cfg else None
            else:
                meli_campo = meli_campo_rastreio

            if meli_campo:
                val_to_send = getattr(pedido, meli_campo, None)
                if val_to_send:
                    meli_tracking_to_send = str(val_to_send).strip()
            elif getattr(pedido, "intelipost_tracking_url", None):
                meli_tracking_to_send = str(pedido.intelipost_tracking_url).strip()

        if is_shopee_order:
            if shopee_campo_rastreio is _UNSET:
                shopee_cfg = db.query(models.ShopeeConfiguracao.campo_link_rastreio).filter(
                    models.ShopeeConfiguracao.id_empresa == empresa_id
                ).first()
                shopee_campo = shopee_cfg[0] if shopee_cfg else None
            else:
                shopee_campo = shopee_campo_rastreio

            if shopee_campo:
                val_to_send = getattr(pedido, shopee_campo, None)
                if val_to_send:
                    shopee_tracking_to_send = str(val_to_send).strip()

    situacao_mudou = bool(not is_older_event and getattr(pedido, "situacao", None) != situacao_antiga)
    if is_older_event:
        should_sync = ml_delivered_pending
    else:
        should_sync = (
            status_mudou
            or situacao_mudou
            or tracking_mudou
            or bool(meli_tracking_to_send or shopee_tracking_to_send)
            or ml_delivered_pending
        )

    return {
        "duplicada_ignorada": False,
        "status_antigo": status_antigo,
        "novo_status": novo_status,
        "status_mudou": status_mudou,
        "situacao_mudou": situacao_mudou,
        "tracking_mudou": tracking_mudou,
        "classified_state": classified_state,
        "is_ml_order": is_ml_order,
        "is_shopee_order": is_shopee_order,
        "meli_tracking_to_send": meli_tracking_to_send,
        "shopee_tracking_to_send": shopee_tracking_to_send,
        "should_sync": should_sync,
        "empresa_id": empresa_id,
    }


def _processar_webhook_intelipost(
    request: Request,
    background_tasks: BackgroundTasks,
    payload: Dict[str, Any],
    db: Session,
    current_user: Optional[Any],
    subpath: Optional[str] = None
):
    event_fields = _extract_intelipost_event_fields(payload)
    status_encontrado = event_fields["status_encontrado"]
    shipment_order_id = event_fields["shipment_order_id"]
    order_number = event_fields["order_number"]
    invoice_key = event_fields["invoice_key"]
    invoice_number = event_fields["invoice_number"]
    id_empresa = current_user.id_empresa if current_user else None

    log_info(
        "INTELIPOST",
        "webhook",
        "_processar_webhook_intelipost",
        LogStatus.PROCESSING,
        "Webhook Intelipost recebido.",
        context={
            "url": str(getattr(request, "url", "")),
            "subpath": subpath,
            "order_number": order_number,
            "shipment_order_id": shipment_order_id,
            "status_intelipost": status_encontrado,
            "invoice_key": invoice_key,
            "id_empresa": id_empresa,
        },
    )

    def find_pedido():
        def run_query(criterion):
            q = db.query(models.Pedido).filter(criterion)
            if id_empresa:
                q = q.filter(models.Pedido.id_empresa == id_empresa)
            return q.first()

        # 1. Se order_number informado (ex: "VAR3821N", "VAR3821-2" ou "3821")
        if order_number:
            order_str = str(order_number).strip()
            # 1a. Busca direta por id_pedido_intelipost (indexado)
            res = run_query(models.Pedido.id_pedido_intelipost == order_str)
            if res:
                return res

            # 1b. Extrai primeiro bloco numérico (evita concatenar sufixos como VAR3821-2 -> 38212)
            #     e valida limite int32 antes de consultar id_sequencial / id separadamente.
            match = re.search(r"\d+", order_str)
            if match:
                val = int(match.group(0))
                if 0 < val <= _INT32_MAX:
                    res = run_query(models.Pedido.id_sequencial == val)
                    if res:
                        return res
                    res = run_query(models.Pedido.id == val)
                    if res:
                        return res

        # 2. Busca por intelipost_id (indexado)
        if shipment_order_id:
            res = run_query(models.Pedido.intelipost_id == str(shipment_order_id).strip())
            if res:
                return res

        # 3. Busca por chave de acesso (chave_acesso já possui índice)
        if invoice_key:
            res = run_query(models.Pedido.chave_acesso == str(invoice_key).strip())
            if res:
                return res

        # 4. Busca por número da Nota Fiscal (indexado)
        if invoice_number:
            res = run_query(models.Pedido.numero_nf == str(invoice_number).strip())
            if res:
                return res

        return None

    pedido = find_pedido()

    if not pedido:
        log_warning(
            "INTELIPOST",
            "webhook",
            "_processar_webhook_intelipost",
            IntelipostErrorCode.WEBHOOK_FAILED,
            "Pedido não encontrado no banco de dados para o webhook Intelipost.",
            context={
                "order_number": order_number,
                "shipment_order_id": shipment_order_id,
                "status_intelipost": status_encontrado,
                "id_empresa": id_empresa,
            },
        )
        return {
            "status": "warning",
            "message": "Webhook recebido e logado, mas nenhum pedido correspondente foi localizado.",
            "order_number": order_number,
            "shipment_order_id": shipment_order_id,
            "status_intelipost": status_encontrado,
            "payload_recebido": payload
        }

    apply_res = _apply_intelipost_occurrence_to_pedido(
        db=db,
        pedido=pedido,
        event_fields=event_fields,
        id_empresa=id_empresa,
    )

    if apply_res["duplicada_ignorada"]:
        log_info(
            "INTELIPOST",
            "webhook",
            "_processar_webhook_intelipost",
            LogStatus.IGNORED_DUPLICATE,
            f"Ocorrência exatamente idêntica já presente no histórico do pedido #{pedido.id}.",
            context={
                "pedido_id": pedido.id,
                "order_number": order_number,
                "shipment_order_id": shipment_order_id,
                "status_intelipost": pedido.status_intelipost,
                "id_empresa": apply_res["empresa_id"],
            },
        )
        if apply_res["should_sync"] and apply_res["is_ml_order"]:
            background_tasks.add_task(
                _sync_meli_order_background,
                pedido.id,
                apply_res["empresa_id"],
                apply_res["meli_tracking_to_send"],
            )
        return {
            "status": "success",
            "message": "Ocorrência exatamente idêntica já registrada no histórico do pedido. Ignorando duplicata.",
            "duplicada_ignorada": True,
            "pedido_id": pedido.id,
            "id_pedido_intelipost": pedido.id_pedido_intelipost,
            "status_intelipost": pedido.status_intelipost,
            "tracking_code": pedido.intelipost_tracking_code,
            "tracking_url": pedido.intelipost_tracking_url
        }

    log_info(
        "INTELIPOST",
        "webhook",
        "_processar_webhook_intelipost",
        LogStatus.SUCCESS,
        f"Pedido #{pedido.id} atualizado pelo webhook Intelipost.",
        context={
            "pedido_id": pedido.id,
            "order_number": order_number,
            "shipment_order_id": shipment_order_id,
            "status_antigo": apply_res["status_antigo"],
            "status_intelipost": apply_res["novo_status"] or pedido.status_intelipost,
            "status_mudou": apply_res["status_mudou"],
            "id_empresa": apply_res["empresa_id"],
        },
    )

    # Persiste alterações no banco e fecha a transação
    db.commit()

    empresa_id = apply_res["empresa_id"]
    if apply_res["should_sync"]:
        if apply_res["is_ml_order"]:
            background_tasks.add_task(_sync_meli_order_background, pedido.id, empresa_id, apply_res["meli_tracking_to_send"])
        if apply_res["is_shopee_order"]:
            background_tasks.add_task(_sync_shopee_order_background, pedido.id, empresa_id, apply_res["shopee_tracking_to_send"])

    return {
        "status": "success",
        "message": "Webhook Intelipost processado e dados atualizados com sucesso.",
        "pedido_id": pedido.id,
        "id_pedido_intelipost": pedido.id_pedido_intelipost,
        "status_intelipost": pedido.status_intelipost,
        "tracking_code": pedido.intelipost_tracking_code,
        "tracking_url": pedido.intelipost_tracking_url,
        "mensagem": pedido.intelipost_mensagem,
        "data_ocorrencia": pedido.intelipost_data_ocorrencia.isoformat() if pedido.intelipost_data_ocorrencia else None,
        "data_entrega_estimada": pedido.intelipost_data_entrega_estimada.isoformat() if pedido.intelipost_data_entrega_estimada else None
    }

@router.post("/intelipost/cotacao/{pedido_id}")
async def cotar_frete_pedido(
    pedido_id: int,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    service = IntelipostService(db, current_user.id_empresa)
    return await service.cotar_por_pedido(pedido_id)

@router.post("/intelipost/pedido_envio/{pedido_id}")
async def criar_pedido_envio_intelipost(
    pedido_id: int,
    dados: IntelipostFreteSelection,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    service = IntelipostService(db, current_user.id_empresa)
    return await service.criar_pedido_envio(pedido_id, dados.model_dump())

@router.get("/intelipost/transportadora/buscar")
def buscar_transportadora_por_nome(
    nome: str,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Busca uma transportadora no banco local pelo nome retornado da Intelipost (fuzzy search simples).
    """
    # Tenta achar contains (ILIKE)
    # Nota: Em produção idealmente usaria unaccent
    transportadora = db.query(models.Cadastro).filter(
        models.Cadastro.id_empresa == current_user.id_empresa,
        models.Cadastro.tipo_cadastro == 'transportadora',
        models.Cadastro.nome_razao.ilike(f"%{nome}%")
    ).first()
    
    if not transportadora:
         # Tenta pela fantasia
         transportadora = db.query(models.Cadastro).filter(
            models.Cadastro.id_empresa == current_user.id_empresa,
            models.Cadastro.tipo_cadastro == 'transportadora',
            models.Cadastro.fantasia.ilike(f"%{nome}%")
        ).first()

    if not transportadora:
        raise HTTPException(status_code=404, detail="Transportadora não encontrada no cadastro local.")

    return {
        "id": transportadora.id_sequencial if transportadora.id_sequencial is not None else transportadora.id,
        "nome_razao": transportadora.nome_razao
    }

@router.post("/intelipost/pedidos/sincronizar-entregas-pendentes")
def sincronizar_entregas_pendentes_intelipost(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Localiza pedidos cujo status_intelipost já é 'Entregue' ou 'DELIVERED', mas cuja situação no ERP
    ainda não foi atualizada para 'Entregue', e atualiza a situação do pedido e datas de entrega/finalização.
    Dispara também a sincronização em segundo plano para Mercado Livre e Shopee caso aplicável.
    """
    candidatos = db.query(models.Pedido).filter(
        models.Pedido.id_empresa == current_user.id_empresa,
        or_(
            models.Pedido.status_intelipost.ilike("%entregue%"),
            models.Pedido.status_intelipost.ilike("%delivered%")
        ),
        models.Pedido.situacao != models.PedidoSituacaoEnum.entregue,
        models.Pedido.situacao != models.PedidoSituacaoEnum.cancelado
    ).all()
    pedidos = [ped for ped in candidatos if _classify_intelipost_state(ped.status_intelipost) == "delivered"]

    hoje = datetime.now().date()
    atualizados = []

    for ped in pedidos:
        ped.situacao = models.PedidoSituacaoEnum.entregue
        if not ped.data_finalizacao:
            ped.data_finalizacao = hoje
        if not ped.data_entrega:
            ped.data_entrega = hoje

        is_ml_order = _is_ml_order(ped)
        is_shopee_order = _is_shopee_order(ped)

        if is_ml_order:
            background_tasks.add_task(_sync_meli_order_background, ped.id, current_user.id_empresa, None)
        if is_shopee_order:
            background_tasks.add_task(_sync_shopee_order_background, ped.id, current_user.id_empresa, None)

        atualizados.append({
            "id": ped.id,
            "id_sequencial": ped.id_sequencial,
            "status_intelipost": ped.status_intelipost,
            "nova_situacao": ped.situacao.value if hasattr(ped.situacao, 'value') else str(ped.situacao)
        })

    db.commit()

    return {
        "status": "success",
        "total_encontrados": len(pedidos),
        "total_atualizados": len(atualizados),
        "pedidos_atualizados": atualizados
    }


async def reconciliar_pedidos_intelipost_em_aberto(
    db: Session,
    id_empresa: Optional[int] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """
    Consulta ativamente na API da Intelipost pedidos em etapas abertas de entrega
    e aplica ocorrências perdidas no ERP + sincronização com Mercado Livre / Shopee.
    """
    open_stages = [
        models.PedidoSituacaoEnum.faturamento,
        models.PedidoSituacaoEnum.expedicao,
        models.PedidoSituacaoEnum.despachado,
        models.PedidoSituacaoEnum.saiu_para_entrega,
    ]

    def _load_candidates_and_configs() -> Tuple[Dict[int, List[models.Pedido]], Dict[int, Tuple[Optional[str], Optional[str]]]]:
        query = db.query(models.Pedido).filter(
            models.Pedido.id_pedido_intelipost.isnot(None),
            models.Pedido.id_pedido_intelipost != "",
            models.Pedido.situacao.in_(open_stages),
        )
        if id_empresa is not None:
            query = query.filter(models.Pedido.id_empresa == id_empresa)
        else:
            # api_key usa EncryptedString (Fernet com IV aleatório), então != "" em SQL não casa valores vazios criptografados
            configured_rows = (
                db.query(
                    models.IntelipostConfiguracao.id_empresa,
                    models.IntelipostConfiguracao.api_key,
                )
                .filter(models.IntelipostConfiguracao.api_key.isnot(None))
                .all()
            )
            configured_empresa_ids = [
                emp_id for emp_id, api_key in configured_rows
                if api_key and str(api_key).strip()
            ]
            if not configured_empresa_ids:
                return {}, {}
            query = query.filter(models.Pedido.id_empresa.in_(configured_empresa_ids))

        candidate_limit = max(limit * 4, 200)
        candidatos = (
            query.order_by(models.Pedido.id.desc())
            .limit(candidate_limit)
            .all()
        )
        candidatos_ordenados = sorted(
            candidatos,
            key=lambda p: (_LAST_POLLED_AT.get(p.id, 0.0), -int(p.id)),
        )
        pedidos_selecionados = candidatos_ordenados[:limit]

        grouped: Dict[int, List[models.Pedido]] = {}
        for pedido in pedidos_selecionados:
            emp_id = getattr(pedido, "id_empresa", None)
            if emp_id is None:
                continue
            grouped.setdefault(emp_id, []).append(pedido)

        tracking_fields: Dict[int, Tuple[Optional[str], Optional[str]]] = {}
        for emp_id in grouped:
            meli_cfg = (
                db.query(models.MeliConfiguracao.campo_link_rastreio)
                .filter(models.MeliConfiguracao.id_empresa == emp_id)
                .first()
            )
            shopee_cfg = (
                db.query(models.ShopeeConfiguracao.campo_link_rastreio)
                .filter(models.ShopeeConfiguracao.id_empresa == emp_id)
                .first()
            )
            tracking_fields[emp_id] = (
                meli_cfg[0] if meli_cfg else None,
                shopee_cfg[0] if shopee_cfg else None,
            )

        return grouped, tracking_fields

    pedidos_por_empresa, company_tracking_fields = await anyio.to_thread.run_sync(_load_candidates_and_configs)

    total_consultados = 0
    total_atualizados = 0
    total_sincronizados_ml = 0
    detalhes: List[Dict[str, Any]] = []

    for emp_id, emp_pedidos in pedidos_por_empresa.items():
        try:
            svc = await anyio.to_thread.run_sync(IntelipostService, db, emp_id)
        except HTTPException as exc:
            log_warning(
                "INTELIPOST",
                "polling",
                "reconciliar_pedidos_intelipost_em_aberto",
                IntelipostErrorCode.AUTH_FAILED,
                f"Empresa {emp_id} sem configuração Intelipost ativa; pulando reconciliação.",
                context={"id_empresa": emp_id, "detail": exc.detail},
            )
            continue

        meli_campo, shopee_campo = company_tracking_fields.get(emp_id, (None, None))

        try:
            for pedido in emp_pedidos:
                order_ref = str(getattr(pedido, "id_pedido_intelipost", "") or "").strip()
                if not order_ref:
                    continue

                total_consultados += 1
                _record_last_polled(pedido.id)

                try:
                    content = await svc.consultar_pedido_envio(order_ref)
                    if not content:
                        continue

                    events = _extract_intelipost_chronological_events(content)

                    def _apply_and_commit_order() -> Tuple[List[Dict[str, Any]], bool]:
                        results = [
                            _apply_intelipost_occurrence_to_pedido(
                                db=db,
                                pedido=pedido,
                                event_fields=event_fields,
                                id_empresa=emp_id,
                                meli_campo_rastreio=meli_campo,
                                shopee_campo_rastreio=shopee_campo,
                            )
                            for event_fields in events
                        ]
                        modified_flag = any(not res.get("duplicada_ignorada") for res in results)
                        if modified_flag:
                            db.commit()
                        return results, modified_flag

                    apply_results, order_modified = await anyio.to_thread.run_sync(_apply_and_commit_order)

                    order_should_sync = any(res.get("should_sync") for res in apply_results)
                    is_ml_order = any(res.get("is_ml_order") for res in apply_results)
                    is_shopee_order = any(res.get("is_shopee_order") for res in apply_results)

                    meli_tracking_to_send = None
                    shopee_tracking_to_send = None
                    for res in apply_results:
                        if res.get("meli_tracking_to_send"):
                            meli_tracking_to_send = res["meli_tracking_to_send"]
                        if res.get("shopee_tracking_to_send"):
                            shopee_tracking_to_send = res["shopee_tracking_to_send"]

                    if order_modified:
                        total_atualizados += 1

                    ml_synced = False
                    shopee_synced = False
                    if order_should_sync:
                        if is_ml_order:
                            ml_synced = (await _sync_meli_order_background(pedido.id, emp_id, meli_tracking_to_send)) is True
                            if ml_synced:
                                total_sincronizados_ml += 1
                        if is_shopee_order:
                            shopee_synced = (await _sync_shopee_order_background(pedido.id, emp_id, shopee_tracking_to_send)) is True

                    detalhes.append({
                        "pedido_id": pedido.id,
                        "id_empresa": emp_id,
                        "id_pedido_intelipost": pedido.id_pedido_intelipost,
                        "status_intelipost": pedido.status_intelipost,
                        "situacao": pedido.situacao.value if hasattr(pedido.situacao, "value") else str(pedido.situacao),
                        "atualizado": order_modified,
                        "sincronizado_ml": ml_synced,
                        "sincronizado_shopee": shopee_synced,
                    })
                except Exception as ped_err:
                    await anyio.to_thread.run_sync(db.rollback)
                    log_error(
                        "INTELIPOST",
                        "polling",
                        "reconciliar_pedidos_intelipost_em_aberto",
                        IntelipostErrorCode.TRACKING_UPDATE_FAILED,
                        f"Erro ao reconciliar pedido #{getattr(pedido, 'id', None)}: {ped_err}",
                        exc=ped_err,
                        context={"pedido_id": getattr(pedido, "id", None), "id_empresa": emp_id},
                    )
        finally:
            await svc.aclose()

    return {
        "status": "success",
        "total_consultados": total_consultados,
        "total_atualizados": total_atualizados,
        "total_sincronizados_ml": total_sincronizados_ml,
        "detalhes": detalhes,
    }


@router.post("/intelipost/pedidos/reconciliar-ativos")
async def reconciliar_pedidos_ativos_intelipost(
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user),
):
    return await reconciliar_pedidos_intelipost_em_aberto(
        db,
        id_empresa=current_user.id_empresa,
        limit=limit,
    )


def _parse_env_int(name: str, default: int, minimum: int) -> int:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return max(minimum, default)
    try:
        return max(minimum, int(str(raw).strip()))
    except (TypeError, ValueError):
        return max(minimum, default)


async def intelipost_sync_scheduler_loop():
    """Loop periódico para reconciliação ativa de pedidos abertos na Intelipost."""
    initial_delay = _parse_env_int("INTELIPOST_SYNC_INITIAL_DELAY_SECONDS", 60, 0)
    interval_seconds = _parse_env_int("INTELIPOST_SYNC_INTERVAL_SECONDS", 1800, 60)

    log_info(
        "INTELIPOST",
        "polling",
        "intelipost_sync_scheduler_loop",
        LogStatus.PROCESSING,
        f"Iniciando agendador de reconciliação Intelipost (delay inicial={initial_delay}s, intervalo={interval_seconds}s).",
    )

    try:
        if initial_delay > 0:
            await asyncio.sleep(initial_delay)
    except asyncio.CancelledError:
        log_info(
            "INTELIPOST",
            "polling",
            "intelipost_sync_scheduler_loop",
            LogStatus.SUCCESS,
            "Agendador de reconciliação Intelipost cancelado durante espera inicial.",
        )
        return

    while True:
        try:
            db = SessionLocal()
            try:
                await reconciliar_pedidos_intelipost_em_aberto(db, id_empresa=None, limit=50)
            finally:
                db.close()

            await asyncio.sleep(interval_seconds)
        except asyncio.CancelledError:
            log_info(
                "INTELIPOST",
                "polling",
                "intelipost_sync_scheduler_loop",
                LogStatus.SUCCESS,
                "Loop do agendador de reconciliação Intelipost cancelado.",
            )
            break
        except Exception as e:
            log_error(
                "INTELIPOST",
                "polling",
                "intelipost_sync_scheduler_loop",
                IntelipostErrorCode.TRACKING_UPDATE_FAILED,
                f"Erro no loop do agendador de reconciliação Intelipost: {e}",
                exc=e,
            )
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                log_info(
                    "INTELIPOST",
                    "polling",
                    "intelipost_sync_scheduler_loop",
                    LogStatus.SUCCESS,
                    "Loop do agendador de reconciliação Intelipost cancelado.",
                )
                break


_intelipost_sync_task = None


def start_intelipost_sync_scheduler():
    """Inicia o agendador de reconciliação Intelipost em background."""
    global _intelipost_sync_task
    _intelipost_sync_task = asyncio.create_task(intelipost_sync_scheduler_loop())
    return _intelipost_sync_task
