import logging
import re
from fastapi import APIRouter, Depends, Body, HTTPException, Request
from sqlalchemy import or_
from sqlalchemy.orm import Session
from app.core.db.database import get_db
from app.api.dependencies import get_current_active_user
from app.core.db import models
from app.core.db.schemas import Page
from app.core.service.tiktok_service import TiktokService
from app.core.logger import log_info, log_error, log_warning
from app.core.error_codes import TikTokErrorCode, LogStatus

router = APIRouter()
logger = logging.getLogger(__name__)

@router.get("/tiktok/pedidos", response_model=Page)
def list_tiktok_orders_proxy(
    skip: int = 0,
    limit: int = 10,
    filters: str = None,
    sort_by: str = "create_time",
    sort_order: str = "desc",
    search_term: str = None,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Endpoint Proxy: Busca pedidos diretamente na API do Tiktok Shop e retorna formatado.
    """
    try:
        service = TiktokService(db, current_user.id_empresa)
        data = service.list_orders(
            limit=limit,
            offset=skip,
            filters=filters,
            sort_by=sort_by,
            sort_order=sort_order,
            search_term=search_term,
        )
        return data
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Erro ao listar pedidos Tiktok: {e}")
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/tiktok/pedidos/{order_id}/importar")
def import_tiktok_order(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Importa um pedido específico do Tiktok Shop para o banco local.
    """
    try:
        service = TiktokService(db, current_user.id_empresa)
        pedido, produtos_criados = service.import_order(order_id)
        
        msg = "Pedido importado com sucesso!"
        if produtos_criados:
            msg += f" Produtos criados: {', '.join(produtos_criados)}"
            
        response = {"message": msg, "id": pedido.id}
            
        return response
    except HTTPException as he:
        raise he
    except Exception as e:
        logger.exception(f"Erro ao importar pedido Tiktok: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/tiktok/teste-conexao")
def testar_conexao_tiktok(
    config: dict = Body(...),
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Valida credenciais e testa conexão ativa com o TikTok Shop quando já autorizado.
    """
    app_key = (config.get("app_key") or "").strip() if isinstance(config.get("app_key"), str) else config.get("app_key")
    app_secret = (config.get("app_secret") or "").strip() if isinstance(config.get("app_secret"), str) else config.get("app_secret")

    if not app_key or not app_secret:
        return {"message": "App Key e App Secret são obrigatórios", "sucesso": False}

    try:
        existing_config = db.query(models.TiktokConfiguracao).filter(
            models.TiktokConfiguracao.id_empresa == current_user.id_empresa
        ).first()

        if existing_config and existing_config.access_token:
            service = TiktokService(db, current_user.id_empresa)
            shops = service.get_authorized_shops()
            log_info(
                "Integracoes",
                "Tiktok",
                "testar_conexao_tiktok",
                LogStatus.SUCCESS,
                f"Conexão ativa verificada ({len(shops)} loja(s)).",
                context={"id_empresa": current_user.id_empresa, "shops_count": len(shops)},
            )
            return {
                "message": f"Conexão ativa com TikTok Shop ({len(shops)} loja(s) autorizada(s)).",
                "sucesso": True,
                "shops": shops,
            }

        return {
            "message": "Credenciais validadas. Salve a configuração e clique em Sincronizar para autorizar a loja via OAuth.",
            "sucesso": True,
            "requer_autorizacao": True,
        }
    except HTTPException as he:
        log_error(
            "Integracoes",
            "Tiktok",
            "testar_conexao_tiktok",
            TikTokErrorCode.API_ERROR,
            f"Erro HTTP ao testar conexão TikTok: {he.detail}",
            exc=he,
            context={"id_empresa": current_user.id_empresa, "status_code": he.status_code},
        )
        return {"message": f"Erro de conexão: {he.detail}", "sucesso": False}
    except Exception as e:
        log_error(
            "Integracoes",
            "Tiktok",
            "testar_conexao_tiktok",
            TikTokErrorCode.API_ERROR,
            f"Erro inesperado ao testar conexão TikTok: {str(e)}",
            exc=e,
            context={"id_empresa": current_user.id_empresa},
        )
        return {"message": f"Erro de conexão: {str(e)}", "sucesso": False}

@router.get("/tiktok/auth_url")
def get_auth_url(
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Gera a URL de autorização do Tiktok Shop.
    """
    service = TiktokService(db, current_user.id_empresa)
    return service.get_auth_url()

@router.get("/tiktok/callback")
def tiktok_auth_callback(
    code: str,
    shop_id: str = None,
    db: Session = Depends(get_db)
):
    """
    Callback que o Tiktok redireciona após a autorização.
    """
    # Nota: Assim como no ML, o ideal é o frontend capturar isso e mandar via POST.
    # Mas deixaremos o endpoint pronto para receber o redirect.
    return {"message": "Autorização recebida! Copie o código e use no sistema.", "code": code, "shop_id": shop_id}

@router.post("/tiktok/auth")
def authenticate_tiktok(
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Troca o código de autorização pelo access_token.
    """
    code = payload.get("code")
    shop_id = payload.get("shop_id")
    state = payload.get("state")
    if state is not None:
        state_str = str(state).strip()
        if state_str and state_str != str(current_user.id_empresa):
            raise HTTPException(
                status_code=400,
                detail="State inválido para a empresa autenticada.",
            )
    if not code:
        raise HTTPException(status_code=400, detail="Código de autorização é obrigatório")

    try:
        service = TiktokService(db, current_user.id_empresa)
        result = service.authenticate(code)
        if shop_id and not getattr(service.config, "shop_id", None):
            service.config.shop_id = shop_id
            db.commit()
        log_info(
            "Integracoes",
            "Tiktok",
            "authenticate_tiktok",
            LogStatus.SUCCESS,
            "Autenticação TikTok Shop concluída via endpoint.",
            context={"id_empresa": current_user.id_empresa, "shop_id": shop_id or getattr(service.config, "shop_id", None)},
        )
        return result
    except HTTPException as he:
        log_error(
            "Integracoes",
            "Tiktok",
            "authenticate_tiktok",
            TikTokErrorCode.AUTH_FAILED,
            f"Falha na autenticação TikTok: {he.detail}",
            exc=he,
            context={"id_empresa": current_user.id_empresa, "shop_id": shop_id},
        )
        raise he
    except Exception as e:
        log_error(
            "Integracoes",
            "Tiktok",
            "authenticate_tiktok",
            TikTokErrorCode.AUTH_FAILED,
            f"Erro na autenticação Tiktok: {str(e)}",
            exc=e,
            context={"id_empresa": current_user.id_empresa, "shop_id": shop_id},
        )
        logger.exception(f"Erro na autenticação Tiktok: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/tiktok/sync")
def sync_tiktok(
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Verifica se a conexão com o Tiktok está ativa e atualiza dados da loja autorizada.
    """
    try:
        service = TiktokService(db, current_user.id_empresa)
        if not service.config.access_token:
            raise HTTPException(status_code=403, detail="Tiktok não autorizado")

        shops = service.get_authorized_shops()
        log_info(
            "Integracoes",
            "Tiktok",
            "sync_tiktok",
            LogStatus.SUCCESS,
            f"Sincronização TikTok Shop concluída ({len(shops)} loja(s)).",
            context={"id_empresa": current_user.id_empresa, "shops_count": len(shops)},
        )
        return {"message": "Sincronizado com sucesso!", "shops": shops}
    except HTTPException as he:
        raise he
    except Exception as e:
        log_error(
            "Integracoes",
            "Tiktok",
            "sync_tiktok",
            TikTokErrorCode.API_ERROR,
            f"Erro ao sincronizar TikTok Shop: {str(e)}",
            exc=e,
            context={"id_empresa": current_user.id_empresa},
        )
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/tiktok/connection")
def disconnect_tiktok(
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Remove os tokens e dados de conexão do TikTok Shop.
    """
    try:
        service = TiktokService(db, current_user.id_empresa)
        service.disconnect()
        log_info(
            "Integracoes",
            "Tiktok",
            "disconnect_tiktok",
            LogStatus.SUCCESS,
            "Conexão com o TikTok Shop desfeita com sucesso.",
            context={"id_empresa": current_user.id_empresa},
        )
        return {"message": "Conexão com o TikTok Shop desfeita com sucesso!"}
    except HTTPException:
        raise
    except Exception as e:
        log_error(
            "Integracoes",
            "Tiktok",
            "disconnect_tiktok",
            TikTokErrorCode.API_ERROR,
            f"Erro ao desconectar TikTok Shop: {str(e)}",
            exc=e,
            context={"id_empresa": current_user.id_empresa},
        )
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/tiktok/pedidos/{pedido_id}/enviar-xml")
def enviar_xml_tiktok(
    pedido_id: int,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Envia ou reenvia o XML da NF-e autorizada de um pedido para o TikTok Shop.
    """
    pedido = db.query(models.Pedido).filter(
        models.Pedido.id_empresa == current_user.id_empresa,
        or_(
            models.Pedido.id_sequencial == pedido_id,
            models.Pedido.id == pedido_id,
        ),
    ).first()

    if not pedido:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    tiktok_order_id = getattr(pedido, "tiktok_order_id", None)
    if not tiktok_order_id and getattr(pedido, "observacao", None):
        m = re.search(r"ID Tiktok:\s*([A-Za-z0-9_-]+)", pedido.observacao or "")
        if m:
            tiktok_order_id = m.group(1)
            pedido.tiktok_order_id = tiktok_order_id
            db.commit()

    if not tiktok_order_id:
        raise HTTPException(
            status_code=400,
            detail="Este pedido não possui ID do TikTok Shop (tiktok_order_id).",
        )

    if not getattr(pedido, "xml_autorizado", None):
        raise HTTPException(
            status_code=400,
            detail="Este pedido não possui XML da NFe autorizado no ERP.",
        )

    service = TiktokService(db, current_user.id_empresa)
    res = service.upload_xml(
        order_id=str(tiktok_order_id),
        xml_content=pedido.xml_autorizado,
        chave_acesso=getattr(pedido, "chave_acesso", None),
        numero_nf=getattr(pedido, "numero_nf", None),
        package_id=getattr(pedido, "tiktok_package_id", None),
    )

    if res.get("status") == "success":
        return {
            "success": True,
            "message": res.get("message") or "XML transmitido para o TikTok Shop com sucesso!",
            "details": res,
        }
    return {
        "success": False,
        "message": res.get("message") or "Erro ao transmitir XML para o TikTok Shop.",
        "details": res,
    }

@router.post("/tiktok/webhook")
async def tiktok_webhook(request: Request, db: Session = Depends(get_db)):
    """
    Endpoint público para recebimento de notificações (webhooks) do TikTok Shop.
    """
    raw_body = await request.body()
    auth_header = request.headers.get("Authorization", "")
    return TiktokService.process_webhook(db=db, raw_body=raw_body, auth_header=auth_header)
