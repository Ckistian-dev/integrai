from datetime import date
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_active_user
from app.core.db import models, schemas
from app.core.db.database import get_db
from app.core.service.importacao_service import ImportacaoService

router = APIRouter(prefix="/importacoes")


class RecalcularRequest(BaseModel):
    taxa_cambio: Optional[Any] = None
    criterio_rateio: Optional[models.CriterioRateioImportacaoEnum] = None
    valor_frete_intl: Optional[Any] = None
    valor_seguro_intl: Optional[Any] = None
    valor_afrmm: Optional[Any] = None
    valor_siscomex: Optional[Any] = None
    valor_capatazia: Optional[Any] = None
    valor_despachante: Optional[Any] = None
    outras_despesas_aduaneiras: Optional[Any] = None


class EmitirNFeImportacaoRequest(BaseModel):
    id_regra_tributaria: Optional[int] = None
    id_classificacao_contabil: Optional[int] = None
    id_fornecedor_receita: Optional[int] = None
    id_fornecedor_sefaz: Optional[int] = None
    id_fornecedor_despachante: Optional[int] = None
    data_vencimento: Optional[date] = None


class CancelarImportacaoRequest(BaseModel):
    justificativa: Optional[str] = None


@router.get("/auxiliares/planos-contas")
def listar_planos_contas_aux(
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user),
):
    service = ImportacaoService(db, current_user.id_empresa)
    return service.listar_planos_contas()


@router.get("/auxiliares/fornecedores")
def listar_fornecedores_aux(
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user),
):
    service = ImportacaoService(db, current_user.id_empresa)
    return service.listar_fornecedores()


@router.get("", response_model=List[schemas.ProcessoImportacao])
def listar_processos_importacao(
    status: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user),
):
    service = ImportacaoService(db, current_user.id_empresa)
    return service.listar_processos(status=status, skip=skip, limit=limit)


@router.get("/{id_sequencial}", response_model=schemas.ProcessoImportacao)
def obter_processo_importacao(
    id_sequencial: int,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user),
):
    service = ImportacaoService(db, current_user.id_empresa)
    return service.obter_processo(id_sequencial)


@router.post("", response_model=schemas.ProcessoImportacao, status_code=201)
def criar_processo_importacao(
    payload: schemas.ProcessoImportacaoCreate,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user),
):
    service = ImportacaoService(db, current_user.id_empresa)
    return service.criar_processo(payload)


@router.put("/{id_sequencial}", response_model=schemas.ProcessoImportacao)
def atualizar_processo_importacao(
    id_sequencial: int,
    payload: schemas.ProcessoImportacaoUpdate,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user),
):
    service = ImportacaoService(db, current_user.id_empresa)
    return service.atualizar_processo(id_sequencial, payload)


@router.post("/importar-arquivo", response_model=schemas.ProcessoImportacao)
async def importar_arquivo_di_duimp(
    arquivo: UploadFile = File(...),
    modalidade: Optional[str] = Form(None),
    id_processo: Optional[int] = Form(None),
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user),
):
    conteudo = await arquivo.read()
    service = ImportacaoService(db, current_user.id_empresa)
    return service.importar_arquivo(
        conteudo=conteudo,
        nome_arquivo=arquivo.filename or "importacao.xml",
        modalidade=modalidade,
        id_processo=id_processo,
    )


@router.post("/{id_sequencial}/recalcular", response_model=schemas.ProcessoImportacao)
def recalcular_processo_importacao(
    id_sequencial: int,
    payload: Optional[RecalcularRequest] = None,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user),
):
    service = ImportacaoService(db, current_user.id_empresa)
    overrides = payload.model_dump(exclude_unset=True) if payload else None
    return service.recalcular(id_sequencial, overrides=overrides)


@router.post("/{id_sequencial}/emitir-nfe")
def emitir_nfe_importacao(
    id_sequencial: int,
    payload: Optional[EmitirNFeImportacaoRequest] = None,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user),
):
    service = ImportacaoService(db, current_user.id_empresa)
    id_regra = payload.id_regra_tributaria if payload else None
    fin_params = (
        payload.model_dump(exclude={"id_regra_tributaria"}, exclude_none=True)
        if payload
        else None
    )
    res = service.emitir_nfe_importacao(
        id_sequencial,
        id_regra_tributaria=id_regra,
        financeiro_params=fin_params,
    )
    return {
        "processo": schemas.ProcessoImportacao.model_validate(
            res["processo"], from_attributes=True
        ),
        "nfe": res["nfe"],
        "pos_autorizacao": res["pos_autorizacao"],
    }


@router.post("/{id_sequencial}/cancelar")
def cancelar_processo_importacao(
    id_sequencial: int,
    payload: Optional[CancelarImportacaoRequest] = None,
    db: Session = Depends(get_db),
    current_user: models.Usuario = Depends(get_current_active_user),
):
    service = ImportacaoService(db, current_user.id_empresa)
    just = payload.justificativa if payload else None
    res = service.cancelar_processo_importacao(id_sequencial, justificativa=just)
    return {
        "success": res["success"],
        "already_cancelled": res.get("already_cancelled", False),
        "processo": schemas.ProcessoImportacao.model_validate(
            res["processo"], from_attributes=True
        ),
    }
