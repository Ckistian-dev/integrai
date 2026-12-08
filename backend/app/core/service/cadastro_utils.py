import re
from typing import Optional

from sqlalchemy import func, or_, text
from sqlalchemy.orm import Session

from app.core.db import models
from app.core.db.models import CadastroTipoCadastroEnum

DUMMY_CPF_CNPJS = ("00000000000", "00000000000000")


def format_cpf_cnpj_variants(clean_doc: str) -> list[str]:
    """Return unformatted and formatted variants for CPF (11) or CNPJ (14)."""
    if not clean_doc:
        return []
    doc = str(clean_doc).strip().upper()
    if not doc:
        return []
    variants = [doc]
    if len(doc) == 11:
        variants.append(f"{doc[:3]}.{doc[3:6]}.{doc[6:9]}-{doc[9:]}")
    elif len(doc) == 14:
        variants.append(f"{doc[:2]}.{doc[2:5]}.{doc[5:8]}/{doc[8:12]}-{doc[12:]}")
    return variants


def find_cadastro_by_cpf_cnpj(
    db: Session,
    id_empresa: int,
    clean_doc: str,
    prefer_tipo: Optional[CadastroTipoCadastroEnum] = CadastroTipoCadastroEnum.cliente,
) -> Optional[models.Cadastro]:
    """Find a Cadastro in the company by normalized CPF/CNPJ, excluding dummy all-zeros."""
    if not clean_doc:
        return None
    normalized = re.sub(r"[^A-Za-z0-9]", "", str(clean_doc)).upper()
    if not normalized or normalized in DUMMY_CPF_CNPJS:
        return None

    variants = format_cpf_cnpj_variants(normalized)
    stripped_doc_col = func.upper(
        func.replace(
            func.replace(
                func.replace(func.trim(models.Cadastro.cpf_cnpj), ".", ""),
                "-",
                "",
            ),
            "/",
            "",
        )
    )
    doc_match = or_(
        models.Cadastro.cpf_cnpj.in_(variants),
        stripped_doc_col == normalized,
    )

    if prefer_tipo is not None:
        preferred = db.query(models.Cadastro).filter(
            doc_match,
            models.Cadastro.id_empresa == id_empresa,
            models.Cadastro.tipo_cadastro == prefer_tipo,
        ).first()
        if preferred:
            return preferred

    return db.query(models.Cadastro).filter(
        doc_match,
        models.Cadastro.id_empresa == id_empresa,
    ).first()


def ensure_cadastro_id_sequencial(
    db: Session,
    cadastro: models.Cadastro,
    id_empresa: int,
) -> bool:
    """Backfill id_sequencial for legacy Cadastro rows when missing."""
    if getattr(cadastro, "id_sequencial", None) is None:
        stmt = text('SELECT COALESCE(MAX(id_sequencial), 0) + 1 FROM "cadastros" WHERE id_empresa = :emp_id')
        next_seq = db.execute(stmt, {"emp_id": id_empresa}).scalar() or 1
        cadastro.id_sequencial = next_seq
        return True
    return False


def uppercase_cadastro_names(
    cadastro: models.Cadastro,
    *,
    default_nome: Optional[str] = None,
    backfill_fantasia: Optional[str] = None,
    nome_max_len: int = 100,
    fantasia_max_len: int = 100,
) -> bool:
    """Safely strip/uppercase nome_razao and fantasia, applying defaults when empty."""
    changed = False

    raw_nome = getattr(cadastro, "nome_razao", None)
    stripped_nome = str(raw_nome).strip() if raw_nome is not None else ""
    if stripped_nome:
        norm_nome = stripped_nome.upper()[:nome_max_len]
        if raw_nome != norm_nome:
            cadastro.nome_razao = norm_nome
            changed = True
    elif default_nome:
        norm_default = str(default_nome).strip().upper()[:nome_max_len]
        if norm_default and raw_nome != norm_default:
            cadastro.nome_razao = norm_default
            changed = True

    raw_fantasia = getattr(cadastro, "fantasia", None)
    stripped_fantasia = str(raw_fantasia).strip() if raw_fantasia is not None else ""
    if stripped_fantasia:
        norm_fantasia = stripped_fantasia.upper()[:fantasia_max_len]
        if raw_fantasia != norm_fantasia:
            cadastro.fantasia = norm_fantasia
            changed = True
    elif backfill_fantasia:
        norm_backfill = str(backfill_fantasia).strip().upper()[:fantasia_max_len]
        if norm_backfill and raw_fantasia != norm_backfill:
            cadastro.fantasia = norm_backfill
            changed = True

    return changed
