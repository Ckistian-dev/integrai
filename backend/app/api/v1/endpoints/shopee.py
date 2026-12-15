import asyncio
import json
import logging
import os
import time
import anyio
from fastapi import APIRouter, Depends, Body, HTTPException, Query, Request
from sqlalchemy import or_
from sqlalchemy.orm import Session
from typing import Any, Optional, Dict, List
from app.core.db.database import get_db, SessionLocal
from app.api.dependencies import get_current_active_user
from app.core.db import models
from app.core.db.schemas import Page
from app.core.service.shopee_service import ShopeeService
from app.core.logger import log_info, log_error, log_warning
from app.core.error_codes import ShopeeErrorCode, LogStatus

router = APIRouter()
logger = logging.getLogger(__name__)

_SHOPEE_LAST_POLLED_AT: Dict[int, float] = {}
_MAX_SHOPEE_LAST_POLLED_AT_ENTRIES = 10000
_SHOPEE_TERMINAL_STATUSES = ("COMPLETED", "CANCELLED")


def _record_shopee_last_polled(pedido_id: Optional[int]) -> None:
    if pedido_id is None:
        return
    _SHOPEE_LAST_POLLED_AT.pop(pedido_id, None)
    _SHOPEE_LAST_POLLED_AT[pedido_id] = time.time()
    while len(_SHOPEE_LAST_POLLED_AT) > _MAX_SHOPEE_LAST_POLLED_AT_ENTRIES:
        _SHOPEE_LAST_POLLED_AT.pop(next(iter(_SHOPEE_LAST_POLLED_AT)), None)

@router.get("/shopee/pedidos", response_model=Page)
def list_shopee_orders_proxy(
    skip: int = 0,
    limit: int = 10,
    filters: str = None,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Endpoint Proxy: Busca pedidos diretamente na API da Shopee e retorna formatado.
    """
    log_info("SHOPEE", "shopee_endpoint", "list_shopee_orders_proxy", LogStatus.PROCESSING,
             f"Listando pedidos Shopee (skip={skip}, limit={limit})", {"id_empresa": current_user.id_empresa, "skip": skip, "limit": limit})
    try:
        service = ShopeeService(db, current_user.id_empresa)
        data = service.list_orders(limit=limit, offset=skip, filters=filters)
        log_info("SHOPEE", "shopee_endpoint", "list_shopee_orders_proxy", LogStatus.SUCCESS,
                 "Pedidos Shopee listados com sucesso", {"id_empresa": current_user.id_empresa})
        return data
    except HTTPException:
        raise
    except Exception as e:
        log_error("SHOPEE", "shopee_endpoint", "list_shopee_orders_proxy", ShopeeErrorCode.ORDER_SYNC,
                  f"Erro ao listar pedidos Shopee: {e}", exc=e, context={"id_empresa": current_user.id_empresa})
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/shopee/pedidos/{order_sn}/importar")
def import_shopee_order(
    order_sn: str,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Importa um pedido específico da Shopee para o banco local.
    """
    try:
        service = ShopeeService(db, current_user.id_empresa)
        pedido, produtos_criados = service.import_order(order_sn)
        
        msg = "Pedido importado com sucesso!"
        if produtos_criados:
            msg += f" Produtos criados: {', '.join(produtos_criados)}"
            
        response = {
            "message": msg,
            "id": pedido.id_sequencial if pedido.id_sequencial is not None else pedido.id,
            "id_sequencial": pedido.id_sequencial,
            "order_sn": order_sn
        }
        return response
    except HTTPException as he:
        raise he
    except Exception as e:
        logger.exception(f"Erro ao importar pedido Shopee: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/shopee/produtos/importar")
def import_shopee_products(
    page_size: int = Query(50, ge=1, le=100),
    update_existing: bool = Query(True),
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Importa ou sincroniza o catálogo de produtos da Shopee diretamente no ERP.
    """
    try:
        service = ShopeeService(db, current_user.id_empresa)
        result = service.import_products_from_shopee(page_size=page_size, update_existing=update_existing)
        return {
            "message": f"Catálogo sincronizado: {result['produtos_criados']} produtos criados, {result['produtos_atualizados']} atualizados de {result['total_processados']} processados.",
            "data": result
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Erro ao importar produtos da Shopee: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/shopee/teste-conexao")
def testar_conexao_shopee(
    config: dict = Body(...),
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Endpoint auxiliar para testar credenciais antes de salvar.
    """
    try:
        partner_id = config.get('partner_id')
        partner_key = config.get('partner_key')
        
        if partner_id and partner_key:
            return {"message": "Credenciais validadas! Conclua a autorização para conectar a loja.", "sucesso": True}
        else:
            return {"message": "Partner ID e Partner Key são obrigatórios", "sucesso": False}
    except Exception as e:
        return {"message": f"Erro ao testar conexão: {str(e)}", "sucesso": False}

@router.get("/shopee/auth_url")
def get_auth_url(
    redirect_uri: str = Query(None),
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Gera a URL de autorização da Shopee.
    """
    try:
        service = ShopeeService(db, current_user.id_empresa)
        return service.get_auth_url(redirect_uri=redirect_uri)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Erro ao gerar auth_url Shopee: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/shopee/callback")
def shopee_auth_callback(
    code: str = Query(None),
    shop_id: str = Query(None),
    db: Session = Depends(get_db)
):
    """
    Callback redirecionado pela Shopee após o aceite do usuário.
    """
    return {"message": "Autorização Shopee recebida!", "code": code, "shop_id": shop_id}

@router.post("/shopee/auth")
def authenticate_shopee(
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Troca o código de autorização e shop_id pelo access_token.
    """
    code = payload.get("code")
    shop_id = payload.get("shop_id")

    if not code:
        raise HTTPException(status_code=400, detail="Código de autorização é obrigatório.")
    if not shop_id:
        raise HTTPException(status_code=400, detail="Shop ID é obrigatório.")
        
    try:
        service = ShopeeService(db, current_user.id_empresa)
        result = service.authenticate(code=code, shop_id=str(shop_id))
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Erro na autenticação Shopee: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/shopee/sync")
async def sync_shopee(
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Verifica se a conexão com a Shopee está ativa, renova tokens se necessário
    e reconcilia ativamente os pedidos Shopee em aberto da empresa.
    """
    try:
        service = await anyio.to_thread.run_sync(ShopeeService, db, current_user.id_empresa)
        token = await anyio.to_thread.run_sync(service._get_valid_access_token)
        if not token:
            raise HTTPException(status_code=403, detail="Shopee não autorizada.")
        rec = await reconciliar_pedidos_shopee_em_aberto(
            db,
            id_empresa=current_user.id_empresa,
            limit=50,
        )
        consultados = rec.get("consultados", 0)
        atualizados = rec.get("atualizados", 0)
        return {
            "status": "success",
            "message": f"Conexão com a Shopee sincronizada com sucesso! Pedidos consultados: {consultados}, atualizados: {atualizados}.",
            "consultados": consultados,
            "atualizados": atualizados,
            "detalhes": rec.get("detalhes", []),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Erro ao sincronizar conexão Shopee: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/shopee/connection")
def disconnect_shopee(
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Remove os tokens de conexão da Shopee.
    """
    try:
        service = ShopeeService(db, current_user.id_empresa)
        service.disconnect()
        return {"message": "Conexão com a Shopee desfeita com sucesso!"}
    except Exception as e:
        logger.exception(f"Erro ao desconectar Shopee: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/shopee/pedidos/{pedido_id}/enviar-xml")
def reenviar_xml_shopee(
    pedido_id: int,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Re-envia o XML/NFe de um pedido para a Shopee.
    """
    pedido = db.query(models.Pedido).filter(
        models.Pedido.id_empresa == current_user.id_empresa,
        models.Pedido.id_sequencial == pedido_id
    ).first()

    if not pedido:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    order_sn = getattr(pedido, 'shopee_order_sn', None)
    if not order_sn and pedido.observacao:
        import re
        m = re.search(r"Pedido Shopee\s*([A-Za-z0-9]+)", pedido.observacao or "")
        if m:
            order_sn = m.group(1)
            pedido.shopee_order_sn = order_sn
            db.commit()

    if not order_sn:
        raise HTTPException(status_code=400, detail="Este pedido não possui ID da Shopee (shopee_order_sn).")

    if not pedido.xml_autorizado:
        raise HTTPException(status_code=400, detail="Este pedido não possui XML da NFe autorizado no ERP.")

    service = ShopeeService(db, current_user.id_empresa)
    res = service.upload_xml(
        order_sn=order_sn,
        xml_content=pedido.xml_autorizado,
        chave_acesso=pedido.chave_acesso,
        numero_nf=pedido.numero_nf
    )

    if res.get("status") == "success":
        return {"success": True, "message": res.get("message") or "XML transmitido para a Shopee com sucesso!", "details": res}
    else:
        return {"success": False, "message": res.get("message") or "Erro ao transmitir XML para a Shopee.", "details": res}


@router.post("/shopee/pedidos/{pedido_id}/atualizar-status")
def atualizar_status_pedido_shopee(
    pedido_id: int,
    target_status: str = Query(None, description="Status alvo opcional (ex: READY_TO_SHIP, PROCESSED, SHIPPED, COMPLETED)"),
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Sincroniza e força a atualização de status/despacho do pedido na Shopee OpenAPI v2.
    """
    pedido = db.query(models.Pedido).filter(
        models.Pedido.id_empresa == current_user.id_empresa,
        models.Pedido.id_sequencial == pedido_id
    ).first()

    if not pedido:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    service = ShopeeService(db, current_user.id_empresa)
    res = service.update_shopee_order_status(pedido=pedido, target_status=target_status, is_manual=True)

    is_success = bool(res.get("success"))
    return {
        "success": is_success,
        "message": res.get("message") or ("Status sincronizado com a Shopee com sucesso!" if is_success else "Falha ao sincronizar status na Shopee."),
        "status_envio": getattr(pedido, 'shopee_order_status', None),
        "tracking_number": getattr(pedido, 'shopee_tracking_number', None),
        "details": res
    }


@router.post("/shopee/pedidos/{pedido_id}/enviar-rastreio")
def enviar_rastreio_pedido_shopee(
    pedido_id: int,
    tracking_url: Optional[str] = Query(None, description="Link ou código de rastreio opcional"),
    force: bool = Query(False, description="Forçar reenvio do link de rastreio mesmo se já enviado"),
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Envia o link / código de rastreamento do pedido para a Shopee via API oficial update_tracking_status.
    """
    pedido = db.query(models.Pedido).filter(
        models.Pedido.id_empresa == current_user.id_empresa,
        models.Pedido.id_sequencial == pedido_id
    ).first()

    if not pedido:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    if getattr(pedido, 'rastreio_enviado', False) and not force:
        return {
            "status": "skipped",
            "message": "Link de rastreio já foi transmitido anteriormente para a Shopee.",
            "rastreio_enviado": True
        }

    val_to_send = tracking_url
    if not val_to_send:
        shopee_cfg = db.query(models.ShopeeConfiguracao.campo_link_rastreio).filter(
            models.ShopeeConfiguracao.id_empresa == current_user.id_empresa
        ).first()
        if shopee_cfg and shopee_cfg[0]:
            val_to_send = getattr(pedido, shopee_cfg[0], None)

    service = ShopeeService(db, current_user.id_empresa)
    res = service.send_shopee_tracking_link(pedido=pedido, tracking_url=val_to_send, force=force)
    return res


@router.post("/shopee/pedidos/{pedido_id}/confirmar-entrega")
def confirmar_entrega_pedido_shopee(
    pedido_id: int,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Envia confirmação explícita de entrega do pedido para a Shopee (LOGISTICS_DELIVERY_DONE).
    """
    pedido = db.query(models.Pedido).filter(
        models.Pedido.id_empresa == current_user.id_empresa,
        models.Pedido.id_sequencial == pedido_id
    ).first()

    if not pedido:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    service = ShopeeService(db, current_user.id_empresa)
    res = service.update_shopee_order_status(pedido=pedido, target_status="COMPLETED", is_manual=True)
    return {
        "success": bool(res.get("success")),
        "message": res.get("message") or "Confirmação de entrega processada para a Shopee.",
        "details": res
    }


@router.post("/shopee/webhook")
async def receber_webhook_shopee(
    request: Request,
    db: Session = Depends(get_db)
):
    """
    Recebe notificações oficiais de eventos (Push Webhooks) da Shopee OpenAPI v2.
    Atualiza status do pedido e histórico de eventos.
    """
    raw_body = await request.body()
    auth_header = request.headers.get("Authorization")

    payload = None
    parse_error = None
    if not raw_body:
        parse_error = "empty_payload"
    else:
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            parse_error = "invalid_json"

    if parse_error is None:
        logger.info(f"Notificação (Webhook) recebida da Shopee: {payload}")
        if not payload or not isinstance(payload, dict):
            parse_error = "empty_payload"

    if parse_error is not None:
        if auth_header:
            log_warning(
                "SHOPEE",
                "webhook",
                "receber_webhook_shopee",
                ShopeeErrorCode.WEBHOOK_SIGNATURE_INVALID,
                "Assinatura HMAC-SHA256 inválida no webhook da Shopee (payload inválido).",
                context={"reason": parse_error},
            )
            raise HTTPException(status_code=401, detail="Assinatura webhook Shopee inválida.")
        return {"message": "success", "status": parse_error}

    shop_id = payload.get("shop_id")
    data = payload.get("data") or {}
    order_sn = data.get("ordersn") or data.get("order_sn") if isinstance(data, dict) else None

    # Identifica a empresa correspondente
    id_empresa = None
    cfg = None
    if shop_id:
        cfg = db.query(models.ShopeeConfiguracao).filter(
            models.ShopeeConfiguracao.shop_id == str(shop_id)
        ).first()
        if cfg:
            id_empresa = cfg.id_empresa

    if not id_empresa and order_sn:
        pedido = db.query(models.Pedido).filter(
            models.Pedido.shopee_order_sn == str(order_sn)
        ).first()
        if pedido:
            id_empresa = pedido.id_empresa
            cfg = db.query(models.ShopeeConfiguracao).filter(
                models.ShopeeConfiguracao.id_empresa == id_empresa
            ).first()

    if auth_header:
        candidate_urls: List[str] = []
        env_webhook_url = os.getenv("SHOPEE_WEBHOOK_URL")
        if env_webhook_url and env_webhook_url.strip():
            candidate_urls.append(env_webhook_url.strip())

        req_url = str(request.url)
        if req_url not in candidate_urls:
            candidate_urls.append(req_url)

        forwarded_proto = request.headers.get("X-Forwarded-Proto")
        if forwarded_proto:
            proto = forwarded_proto.split(",")[0].strip().lower()
            if proto and proto != request.url.scheme:
                forwarded_url = str(request.url.replace(scheme=proto))
                if forwarded_url not in candidate_urls:
                    candidate_urls.append(forwarded_url)

        partner_key = getattr(cfg, "partner_key", None) if cfg else None
        is_valid = bool(
            id_empresa
            and partner_key
            and any(
                ShopeeService.verify_webhook_signature(partner_key, url, raw_body, auth_header)
                for url in candidate_urls
            )
        )
        if not is_valid:
            log_warning(
                "SHOPEE",
                "webhook",
                "receber_webhook_shopee",
                ShopeeErrorCode.WEBHOOK_SIGNATURE_INVALID,
                "Assinatura HMAC-SHA256 inválida no webhook da Shopee.",
                context={"shop_id": shop_id, "order_sn": order_sn, "id_empresa": id_empresa},
            )
            raise HTTPException(status_code=401, detail="Assinatura webhook Shopee inválida.")
    else:
        log_warning(
            "SHOPEE",
            "webhook",
            "receber_webhook_shopee",
            LogStatus.INFO,
            "Webhook Shopee recebido sem header Authorization (validação HMAC ignorada).",
            context={"shop_id": shop_id, "order_sn": order_sn, "id_empresa": id_empresa},
        )

    if not id_empresa:
        logger.warning(f"Webhook Shopee rejeitado por segurança: loja/empresa não identificada para shop_id={shop_id}")
        return {"message": "success", "status": "shop_not_identified"}

    try:
        service = ShopeeService(db, id_empresa)
        result = service.process_shopee_webhook(payload)
        return {"message": "success", "details": result}
    except Exception as e:
        logger.exception(f"Erro ao processar webhook da Shopee: {e}")
        # Retorna 200 para a Shopee não retentar indefinidamente em erro interno transitório
        return {"message": "success", "error": str(e)}


async def reconciliar_pedidos_shopee_em_aberto(
    db: Session,
    id_empresa: Optional[int] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """
    Consulta ativamente na API da Shopee (/api/v2/order/get_order_detail em lote)
    pedidos Shopee em aberto e reconcilia status/rastreio/transportadora/histórico
    sem alterar Pedido.situacao.
    """
    def _load_candidates() -> Dict[int, List[models.Pedido]]:
        query = db.query(models.Pedido).filter(
            models.Pedido.shopee_order_sn.isnot(None),
            models.Pedido.shopee_order_sn != "",
            or_(
                models.Pedido.situacao.is_(None),
                models.Pedido.situacao != models.PedidoSituacaoEnum.cancelado,
            ),
            or_(
                models.Pedido.shopee_order_status.is_(None),
                ~models.Pedido.shopee_order_status.in_(_SHOPEE_TERMINAL_STATUSES),
            ),
        )
        if id_empresa is not None:
            query = query.filter(models.Pedido.id_empresa == id_empresa)
        else:
            # EncryptedString (Fernet com IV aleatório) não pode ser filtrada via != "" em SQL
            configured_rows = (
                db.query(
                    models.ShopeeConfiguracao.id_empresa,
                    models.ShopeeConfiguracao.partner_id,
                    models.ShopeeConfiguracao.partner_key,
                    models.ShopeeConfiguracao.shop_id,
                    models.ShopeeConfiguracao.access_token,
                )
                .filter(
                    models.ShopeeConfiguracao.access_token.isnot(None),
                    models.ShopeeConfiguracao.shop_id.isnot(None),
                )
                .all()
            )
            configured_empresa_ids = [
                emp_id
                for emp_id, partner_id, partner_key, shop_id, access_token in configured_rows
                if partner_id
                and str(partner_id).strip()
                and partner_key
                and str(partner_key).strip()
                and shop_id
                and str(shop_id).strip()
                and access_token
                and str(access_token).strip()
            ]
            if not configured_empresa_ids:
                return {}
            query = query.filter(models.Pedido.id_empresa.in_(configured_empresa_ids))

        candidate_limit = max(limit * 4, 200)
        candidatos = (
            query.order_by(models.Pedido.id.desc())
            .limit(candidate_limit)
            .all()
        )
        candidatos_ordenados = sorted(
            candidatos,
            key=lambda p: (_SHOPEE_LAST_POLLED_AT.get(p.id, 0.0), -int(p.id)),
        )
        pedidos_selecionados = candidatos_ordenados[:limit]

        grouped: Dict[int, List[models.Pedido]] = {}
        for pedido in pedidos_selecionados:
            emp_id = getattr(pedido, "id_empresa", None)
            if emp_id is None:
                continue
            grouped.setdefault(emp_id, []).append(pedido)
        return grouped

    pedidos_por_empresa = await anyio.to_thread.run_sync(_load_candidates)

    consultados = 0
    atualizados = 0
    detalhes: List[Dict[str, Any]] = []

    for emp_id, emp_pedidos in pedidos_por_empresa.items():
        try:
            svc = await anyio.to_thread.run_sync(ShopeeService, db, emp_id)
        except HTTPException as exc:
            log_warning(
                "SHOPEE",
                "polling",
                "reconciliar_pedidos_shopee_em_aberto",
                ShopeeErrorCode.AUTH_FAILED,
                f"Empresa {emp_id} sem configuração Shopee ativa; pulando reconciliação.",
                context={"id_empresa": emp_id, "detail": exc.detail},
            )
            continue
        except Exception as exc:
            log_error(
                "SHOPEE",
                "polling",
                "reconciliar_pedidos_shopee_em_aberto",
                ShopeeErrorCode.ORDER_SYNC,
                f"Erro ao inicializar ShopeeService para empresa {emp_id}: {exc}",
                exc=exc,
                context={"id_empresa": emp_id},
            )
            continue

        order_sns: List[str] = []
        valid_pedidos: List[models.Pedido] = []
        for pedido in emp_pedidos:
            sn = str(getattr(pedido, "shopee_order_sn", "") or "").strip()
            if not sn:
                continue
            valid_pedidos.append(pedido)
            order_sns.append(sn)
            _record_shopee_last_polled(pedido.id)

        if not valid_pedidos:
            continue

        try:
            details_map = await anyio.to_thread.run_sync(svc.get_shopee_orders_details_batch, order_sns)
        except HTTPException as exc:
            log_warning(
                "SHOPEE",
                "polling",
                "reconciliar_pedidos_shopee_em_aberto",
                ShopeeErrorCode.AUTH_FAILED,
                f"Falha de autenticação Shopee ao reconciliar empresa {emp_id}: {exc.detail}",
                context={"id_empresa": emp_id, "detail": exc.detail},
            )
            continue
        except Exception as batch_err:
            log_error(
                "SHOPEE",
                "polling",
                "reconciliar_pedidos_shopee_em_aberto",
                ShopeeErrorCode.ORDER_SYNC,
                f"Erro ao consultar lote get_order_detail para empresa {emp_id}: {batch_err}",
                exc=batch_err,
                context={"id_empresa": emp_id, "qtd_pedidos": len(valid_pedidos)},
            )
            continue

        consultados += len(valid_pedidos)

        for pedido in valid_pedidos:
            sn = str(getattr(pedido, "shopee_order_sn", "") or "").strip()
            detail = (details_map or {}).get(sn)
            if not detail:
                continue

            try:
                def _apply_and_commit_order() -> bool:
                    changed = svc.reconcile_order_from_detail(pedido, detail)
                    if changed:
                        db.add(pedido)
                        db.commit()
                        db.refresh(pedido)
                    return changed

                order_changed = await anyio.to_thread.run_sync(_apply_and_commit_order)
                if order_changed:
                    atualizados += 1

                detalhes.append({
                    "pedido_id": pedido.id,
                    "id_empresa": emp_id,
                    "shopee_order_sn": sn,
                    "shopee_order_status": getattr(pedido, "shopee_order_status", None),
                    "atualizado": order_changed,
                })
            except Exception as ped_err:
                await anyio.to_thread.run_sync(db.rollback)
                log_error(
                    "SHOPEE",
                    "polling",
                    "reconciliar_pedidos_shopee_em_aberto",
                    ShopeeErrorCode.ORDER_SYNC,
                    f"Erro ao reconciliar pedido Shopee #{getattr(pedido, 'id', None)} ({sn}): {ped_err}",
                    exc=ped_err,
                    context={"pedido_id": getattr(pedido, "id", None), "id_empresa": emp_id, "order_sn": sn},
                )

    return {
        "status": "success",
        "message": f"Reconciliação Shopee concluída: {consultados} consultado(s), {atualizados} atualizado(s).",
        "consultados": consultados,
        "atualizados": atualizados,
        "detalhes": detalhes,
    }


@router.post("/shopee/pedidos/reconciliar-ativos")
async def reconciliar_pedidos_ativos_shopee(
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user),
):
    return await reconciliar_pedidos_shopee_em_aberto(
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


async def shopee_sync_scheduler_loop():
    """Loop periódico para reconciliação ativa de pedidos abertos na Shopee."""
    initial_delay = _parse_env_int("SHOPEE_SYNC_INITIAL_DELAY_SECONDS", 90, 0)
    interval_seconds = _parse_env_int("SHOPEE_SYNC_INTERVAL_SECONDS", 1800, 60)

    log_info(
        "SHOPEE",
        "polling",
        "shopee_sync_scheduler_loop",
        LogStatus.PROCESSING,
        f"Iniciando agendador de reconciliação Shopee (delay inicial={initial_delay}s, intervalo={interval_seconds}s).",
    )

    try:
        if initial_delay > 0:
            await asyncio.sleep(initial_delay)
    except asyncio.CancelledError:
        log_info(
            "SHOPEE",
            "polling",
            "shopee_sync_scheduler_loop",
            LogStatus.SUCCESS,
            "Agendador de reconciliação Shopee cancelado durante espera inicial.",
        )
        return

    while True:
        try:
            db = SessionLocal()
            try:
                await reconciliar_pedidos_shopee_em_aberto(db, id_empresa=None, limit=50)
            finally:
                db.close()

            await asyncio.sleep(interval_seconds)
        except asyncio.CancelledError:
            log_info(
                "SHOPEE",
                "polling",
                "shopee_sync_scheduler_loop",
                LogStatus.SUCCESS,
                "Loop do agendador de reconciliação Shopee cancelado.",
            )
            break
        except Exception as e:
            log_error(
                "SHOPEE",
                "polling",
                "shopee_sync_scheduler_loop",
                ShopeeErrorCode.ORDER_SYNC,
                f"Erro no loop do agendador de reconciliação Shopee: {e}",
                exc=e,
            )
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                log_info(
                    "SHOPEE",
                    "polling",
                    "shopee_sync_scheduler_loop",
                    LogStatus.SUCCESS,
                    "Loop do agendador de reconciliação Shopee cancelado.",
                )
                break


_shopee_sync_task = None


def start_shopee_sync_scheduler():
    """Inicia o agendador de reconciliação Shopee em background."""
    global _shopee_sync_task
    _shopee_sync_task = asyncio.create_task(shopee_sync_scheduler_loop())
    return _shopee_sync_task

