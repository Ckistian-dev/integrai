from fastapi import APIRouter, Depends, HTTPException, Body
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from typing import Any, Optional, List, Dict
from pydantic import Field, field_validator
import io

from app.core.db.database import get_db
from app.core.db.schemas import FiscalBaseModel
from app.api.dependencies import get_current_active_user
from app.core.db import models
from app.core.service.nfe_service import NFeService
from app.core.security_guard import verify_model_access
from app.core.logger import log_info, log_error, log_warning
from app.core.error_codes import NfeErrorCode, LogStatus
from app.fiscal.sanitizer import sanitize_sefaz_field

router = APIRouter()

class EmitirNFeRequest(FiscalBaseModel):
    id_regra_tributaria: Optional[int] = None
    itens: Optional[List[Any]] = None
    total_nota: Optional[float] = None
    data_vencimento: Optional[str] = None

class CancelarNFeRequest(FiscalBaseModel):
    justificativa: str

    @field_validator("justificativa")
    @classmethod
    def validate_justificativa(cls, v: str) -> str:
        return sanitize_sefaz_field(v, "xJust")

class CorrigirNFeRequest(FiscalBaseModel):
    correcao: str

    @field_validator("correcao")
    @classmethod
    def validate_correcao(cls, v: str) -> str:
        return sanitize_sefaz_field(v, "xCorrecao")

class InutilizarNFeRequest(FiscalBaseModel):
    modelo: str = Field("55", pattern=r"^(55|65|nfe|nfce|NFE|NFCE)$")
    serie: int = Field(..., ge=0, le=999)
    numero_inicial: int = Field(..., ge=1, le=999999999)
    numero_final: int = Field(..., ge=1, le=999999999)
    ano: Optional[int] = Field(None, ge=2000, le=2099)
    justificativa: str = Field(..., max_length=255)

    @field_validator("justificativa")
    @classmethod
    def validate_justificativa(cls, v: str) -> str:
        return sanitize_sefaz_field(v, "xJust")


@router.post("/nfe/emitir/{pedido_id}")
def emitir_nfe(
    pedido_id: int,
    payload: Optional[EmitirNFeRequest] = None,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
) -> Any:
    """
    Emite a NFe para um pedido específico usando PyNFE.
    """
    id_regra = payload.id_regra_tributaria if payload else None
    log_info("NFE", "nfe_endpoint", "emitir_nfe", LogStatus.PROCESSING,
             f"Recebida requisição de emissão de NF-e para o pedido #{pedido_id}",
             {"pedido_id": pedido_id, "id_regra_tributaria": id_regra, "id_empresa": current_user.id_empresa})
    service = NFeService(db, current_user.id_empresa)
    resultado = service.emitir_nfe(pedido_id, id_regra_tributaria=id_regra)
    log_info("NFE", "nfe_endpoint", "emitir_nfe", LogStatus.SUCCESS,
             f"Emissão de NF-e finalizada para o pedido #{pedido_id}", {"pedido_id": pedido_id})
    return resultado

@router.post("/nfe/devolucao/{pedido_id}")
def gerar_devolucao(
    pedido_id: int,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """Gera um pedido de devolução e emite a NFe."""
    service = NFeService(db, current_user.id_empresa)
    return service.gerar_devolucao(pedido_id)

@router.post("/nfe/complemento/{pedido_id}")
def emitir_complemento(
    pedido_id: int,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Gera um pedido complementar duplicado na situação Faturamento.
    """
    service = NFeService(db, current_user.id_empresa)
    return service.gerar_complemento(pedido_id)

@router.post("/nfe/cancelar/{pedido_id}")
def cancelar_nfe(
    pedido_id: int,
    payload: CancelarNFeRequest,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    service = NFeService(db, current_user.id_empresa)
    return service.cancelar_nfe(pedido_id, payload.justificativa)

@router.post("/nfe/corrigir/{pedido_id}")
def corrigir_nfe(
    pedido_id: int,
    payload: CorrigirNFeRequest,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    service = NFeService(db, current_user.id_empresa)
    return service.corrigir_nfe(pedido_id, payload.correcao)

@router.get("/nfe/danfe/{pedido_id}")
def gerar_danfe(
    pedido_id: int,
    tipo: str = "completa",
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    service = NFeService(db, current_user.id_empresa)
    pdf_bytes = service.gerar_danfe_manual(pedido_id, tipo=tipo)
    
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=danfe_{pedido_id}.pdf"}
    )

@router.post("/nfe/danfe-lote")
def gerar_danfe_lote(
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    pedido_ids = payload.get("pedido_ids", [])
    tipo = payload.get("tipo", "completa")
    service = NFeService(db, current_user.id_empresa)
    pdf_bytes = service.gerar_danfe_lote(pedido_ids, tipo=tipo)
    
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=danfes_lote.pdf"}
    )

@router.post("/nfe/inutilizar")
def inutilizar_nfe(
    payload: InutilizarNFeRequest,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Inutiliza uma faixa de numeração de NF-e/NFC-e junto à SEFAZ.
    """
    verify_model_access("notas_fiscais", "create", current_user)
    service = NFeService(db, current_user.id_empresa)
    return service.inutilizar_numeracao(
        modelo=payload.modelo,
        serie=payload.serie,
        numero_inicial=payload.numero_inicial,
        numero_final=payload.numero_final,
        justificativa=payload.justificativa,
        ano=payload.ano,
        id_usuario=current_user.id
    )

@router.get("/nfe/inutilizacoes")
def listar_inutilizacoes(
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user)
):
    """
    Lista o histórico de inutilizações de numeração homologadas ou rejeitadas da empresa.
    """
    verify_model_access("notas_fiscais", "read", current_user)
    service = NFeService(db, current_user.id_empresa)
    return service.listar_inutilizacoes(limit=limit, offset=offset)
