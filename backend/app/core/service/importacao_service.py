"""Orquestração do Processo de Importação, NF-e, Pós-Autorização (Estoque + Custo Médio + Contas) e Estorno."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.core.db import models, schemas
from app.core.logger import log_info, log_error, log_warning
from app.core.error_codes import LogStatus
from app.core.service.importacao_calc import (
    CalculoImportacaoResult,
    calcular_processo_importacao,
)
from app.core.service.importacao_parser import (
    ParsedImportacaoDTO,
    parse_di_xml,
    parse_duimp_payload,
)
from app.core.service.nfe_service import NFeService
from app.fiscal.sanitizer import only_digits, sanitize_sefaz_field, sanitize_sefaz_text

QUANT_2 = Decimal("0.01")
QUANT_4 = Decimal("0.0001")
ZERO = Decimal("0")


def _d(value: Any, default: Decimal = ZERO) -> Decimal:
    if value is None:
        return default
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _q2(value: Decimal) -> Decimal:
    return value.quantize(QUANT_2, rounding=ROUND_HALF_UP)


def _q4(value: Decimal) -> Decimal:
    return value.quantize(QUANT_4, rounding=ROUND_HALF_UP)


def _parse_date_value(val: Any, default: date) -> date:
    if val is None or val == "":
        return default
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        try:
            return date.fromisoformat(val.strip()[:10])
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Data de vencimento inválida: '{val}'. Use o formato YYYY-MM-DD.",
            ) from exc
    raise HTTPException(status_code=400, detail="Data de vencimento inválida.")


class ImportacaoService:
    """Serviço transacional e multi-tenant para processos de importação."""

    def __init__(self, db: Session, id_empresa: int):
        self.db = db
        self.id_empresa = id_empresa

    def _next_sequencial(self, model_cls: Any) -> int:
        max_seq = (
            self.db.query(func.max(model_cls.id_sequencial))
            .filter(model_cls.id_empresa == self.id_empresa)
            .scalar()
        )
        return int(max_seq or 0) + 1

    def _get_empresa_crt(self) -> models.EmpresaCRTEnum:
        empresa = (
            self.db.query(models.Empresa)
            .filter(models.Empresa.id == self.id_empresa)
            .first()
        )
        if empresa and empresa.crt is not None:
            return empresa.crt
        return models.EmpresaCRTEnum.simples_nacional

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------
    def listar_processos(
        self,
        status: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> list[models.ProcessoImportacao]:
        query = (
            self.db.query(models.ProcessoImportacao)
            .options(
                selectinload(models.ProcessoImportacao.adicoes),
                selectinload(models.ProcessoImportacao.itens),
            )
            .filter(models.ProcessoImportacao.id_empresa == self.id_empresa)
        )
        if status:
            query = query.filter(models.ProcessoImportacao.status == status)
        return (
            query.order_by(models.ProcessoImportacao.id.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def obter_processo(self, id_sequencial: int) -> models.ProcessoImportacao:
        proc = (
            self.db.query(models.ProcessoImportacao)
            .options(
                selectinload(models.ProcessoImportacao.adicoes),
                selectinload(models.ProcessoImportacao.itens),
            )
            .filter(
                models.ProcessoImportacao.id_empresa == self.id_empresa,
                models.ProcessoImportacao.id_sequencial == id_sequencial,
            )
            .first()
        )
        if not proc:
            raise HTTPException(
                status_code=404,
                detail=f"Processo de importação #{id_sequencial} não encontrado.",
            )
        return proc

    def _replace_adicoes_e_itens(
        self,
        proc: models.ProcessoImportacao,
        adicoes_data: list[schemas.ProcessoImportacaoAdicaoCreate],
        itens_data: list[schemas.ProcessoImportacaoItemCreate],
    ) -> None:
        # Remove existentes
        for item in list(proc.itens or []):
            self.db.delete(item)
        for adicao in list(proc.adicoes or []):
            self.db.delete(adicao)
        self.db.flush()

        adicao_by_num: dict[int, models.ProcessoImportacaoAdicao] = {}
        for ad_in in adicoes_data:
            ad_seq = self._next_sequencial(models.ProcessoImportacaoAdicao)
            ad_obj = models.ProcessoImportacaoAdicao(
                id_empresa=self.id_empresa,
                id_sequencial=ad_seq,
                id_processo=proc.id,
                **ad_in.model_dump(exclude={"id_sequencial"}),
            )
            self.db.add(ad_obj)
            self.db.flush()
            adicao_by_num[ad_obj.n_adicao] = ad_obj

        for it_in in itens_data:
            it_seq = self._next_sequencial(models.ProcessoImportacaoItem)
            ad_parent = adicao_by_num.get(it_in.n_adicao)
            it_obj = models.ProcessoImportacaoItem(
                id_empresa=self.id_empresa,
                id_sequencial=it_seq,
                id_processo=proc.id,
                id_adicao=ad_parent.id if ad_parent else None,
                **it_in.model_dump(exclude={"id_sequencial", "id_adicao"}),
            )
            self.db.add(it_obj)
            self.db.flush()

        self.db.refresh(proc)

    def criar_processo(
        self, data: schemas.ProcessoImportacaoCreate
    ) -> models.ProcessoImportacao:
        payload = data.model_dump(exclude={"adicoes", "itens", "id_sequencial"})
        seq = self._next_sequencial(models.ProcessoImportacao)
        proc = models.ProcessoImportacao(
            id_empresa=self.id_empresa,
            id_sequencial=seq,
            **payload,
        )
        self.db.add(proc)
        self.db.flush()

        if data.adicoes or data.itens:
            self._replace_adicoes_e_itens(proc, data.adicoes, data.itens)
            self._aplicar_calculo(proc)

        self.db.commit()
        self.db.refresh(proc)
        return proc

    def atualizar_processo(
        self,
        id_sequencial: int,
        data: schemas.ProcessoImportacaoUpdate,
    ) -> models.ProcessoImportacao:
        proc = self.obter_processo(id_sequencial)
        if proc.status in (
            models.StatusProcessoImportacaoEnum.nfe_emitida,
            models.StatusProcessoImportacaoEnum.cancelado,
        ):
            raise HTTPException(
                status_code=409,
                detail=f"Não é possível alterar processo no status '{proc.status.value}'.",
            )

        updates = data.model_dump(exclude_unset=True, exclude={"adicoes", "itens"})
        for field, val in updates.items():
            setattr(proc, field, val)

        if data.adicoes is not None or data.itens is not None:
            adicoes_new = (
                data.adicoes
                if data.adicoes is not None
                else [
                    schemas.ProcessoImportacaoAdicaoCreate.model_validate(
                        a, from_attributes=True
                    )
                    for a in proc.adicoes
                ]
            )
            itens_new = (
                data.itens
                if data.itens is not None
                else [
                    schemas.ProcessoImportacaoItemCreate.model_validate(
                        i, from_attributes=True
                    )
                    for i in proc.itens
                ]
            )
            self._replace_adicoes_e_itens(proc, adicoes_new, itens_new)

        if proc.itens:
            self._aplicar_calculo(proc)

        self.db.commit()
        self.db.refresh(proc)
        return proc

    # ------------------------------------------------------------------
    # Importação de Arquivo (DI XML / DUIMP JSON/XML)
    # ------------------------------------------------------------------
    def _resolver_id_produto_por_sku(
        self, codigo_produto: Optional[str], codigo_fabricante: Optional[str]
    ) -> Optional[int]:
        for cand in (codigo_produto, codigo_fabricante):
            if not cand:
                continue
            prod = (
                self.db.query(models.Produto)
                .filter(
                    models.Produto.id_empresa == self.id_empresa,
                    models.Produto.sku == cand,
                )
                .first()
            )
            if prod:
                return prod.id_sequencial
        return None

    def importar_arquivo(
        self,
        conteudo: bytes,
        nome_arquivo: str = "importacao.xml",
        modalidade: Optional[str] = None,
        id_processo: Optional[int] = None,
    ) -> models.ProcessoImportacao:
        fname = (nome_arquivo or "").lower()
        stripped = (conteudo or b"").lstrip()
        is_duimp = (
            (modalidade or "").upper() == "DUIMP"
            or fname.endswith(".json")
            or stripped.startswith((b"{", b"["))
            or b"<duimp" in stripped[:300].lower()
        )
        try:
            parsed: ParsedImportacaoDTO = (
                parse_duimp_payload(conteudo) if is_duimp else parse_di_xml(conteudo)
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        adicoes_in = [
            schemas.ProcessoImportacaoAdicaoCreate(
                n_adicao=ad.n_adicao,
                ncm=ad.ncm,
                aliquota_ii=ad.aliquota_ii,
                aliquota_ipi=ad.aliquota_ipi,
                aliquota_pis=ad.aliquota_pis,
                aliquota_cofins=ad.aliquota_cofins,
                aliquota_icms=ad.aliquota_icms,
            )
            for ad in parsed.adicoes
        ]

        itens_in = []
        for it in parsed.itens:
            id_prod = self._resolver_id_produto_por_sku(
                it.codigo_produto, it.codigo_fabricante
            )
            itens_in.append(
                schemas.ProcessoImportacaoItemCreate(
                    n_adicao=it.nAdicao,
                    n_seq_adic=it.nSeqAdic,
                    id_produto=id_prod,
                    codigo_fabricante=(
                        sanitize_sefaz_field(it.codigo_fabricante or it.codigo_produto, "cFabricante")
                        if (it.codigo_fabricante or it.codigo_produto)
                        else None
                    ),
                    descricao=sanitize_sefaz_text(it.descricao, max_len=255),
                    ncm=only_digits(it.ncm, max_len=10) or None,
                    unidade=sanitize_sefaz_field(it.unidade, "uCom") or "UN",
                    quantidade=it.quantidade,
                    peso_liquido=it.peso_liquido,
                    valor_unitario_moeda=it.valor_unitario_moeda,
                )
            )

        codigo_exp = next(
            (sanitize_sefaz_field(ad.codigo_exportador, "cExportador") for ad in parsed.adicoes if ad.codigo_exportador),
            None,
        )
        mod_enum = models.ModalidadeImportacaoEnum(parsed.modalidade)
        numero_di_clean = sanitize_sefaz_text(parsed.numero_documento, max_len=50) or None
        local_desemb_clean = sanitize_sefaz_text(parsed.local_desembaraco, max_len=120) or None

        if id_processo is not None:
            proc = self.obter_processo(id_processo)
            if proc.status in (
                models.StatusProcessoImportacaoEnum.nfe_emitida,
                models.StatusProcessoImportacaoEnum.cancelado,
            ):
                raise HTTPException(
                    status_code=409,
                    detail="Processo não pode ser sobrescrito após emissão/cancelamento.",
                )
            proc.modalidade = mod_enum
            proc.numero_di = numero_di_clean
            proc.data_registro = parsed.data_registro
            proc.local_desembaraco = local_desemb_clean
            proc.uf_desembaraco = parsed.uf_desembaraco
            proc.via_transporte = parsed.via_transporte
            proc.moeda = parsed.moeda or proc.moeda or "USD"
            if parsed.taxa_cambio:
                proc.taxa_cambio = parsed.taxa_cambio
            proc.valor_afrmm = parsed.valor_afrmm
            proc.valor_frete_intl = parsed.frete_total
            proc.valor_seguro_intl = parsed.seguro_total
            proc.codigo_exportador = codigo_exp or proc.codigo_exportador
            if stripped.startswith((b"{", b"[")):
                proc.payload_origem = parsed.model_dump(mode="json")
            else:
                proc.xml_origem = conteudo.decode("utf-8", errors="replace")
            self._replace_adicoes_e_itens(proc, adicoes_in, itens_in)
            if proc.itens:
                self._aplicar_calculo(proc)
            self.db.commit()
            self.db.refresh(proc)
            return proc

        numero_proc = f"IMP-{numero_di_clean or parsed.numero_documento}"[:50]
        create_schema = schemas.ProcessoImportacaoCreate(
            numero_processo=numero_proc,
            modalidade=mod_enum,
            status=models.StatusProcessoImportacaoEnum.rascunho,
            moeda=(parsed.moeda or "USD")[:3],
            taxa_cambio=parsed.taxa_cambio or Decimal("1"),
            numero_di=numero_di_clean,
            data_registro=parsed.data_registro,
            local_desembaraco=local_desemb_clean,
            uf_desembaraco=parsed.uf_desembaraco,
            via_transporte=parsed.via_transporte,
            valor_afrmm=parsed.valor_afrmm,
            valor_frete_intl=parsed.frete_total,
            valor_seguro_intl=parsed.seguro_total,
            codigo_exportador=codigo_exp,
            adicoes=adicoes_in,
            itens=itens_in,
        )
        proc = self.criar_processo(create_schema)
        if stripped.startswith((b"{", b"[")):
            proc.payload_origem = parsed.model_dump(mode="json")
        else:
            proc.xml_origem = conteudo.decode("utf-8", errors="replace")
        self.db.commit()
        self.db.refresh(proc)
        return proc

    # ------------------------------------------------------------------
    # Cálculo Aduaneiro / Tributário / Landed Cost
    # ------------------------------------------------------------------
    def _aplicar_calculo(self, proc: models.ProcessoImportacao) -> CalculoImportacaoResult:
        adicoes_map = {ad.n_adicao: ad for ad in (proc.adicoes or [])}
        capa = {
            "taxa_cambio": proc.taxa_cambio,
            "criterio_rateio": proc.criterio_rateio,
            "valor_frete_intl": proc.valor_frete_intl,
            "valor_seguro_intl": proc.valor_seguro_intl,
            "valor_afrmm": proc.valor_afrmm,
            "valor_siscomex": proc.valor_siscomex,
            "valor_capatazia": proc.valor_capatazia,
            "valor_despachante": proc.valor_despachante,
            "outras_despesas_aduaneiras": proc.outras_despesas_aduaneiras,
        }
        itens_sorted = sorted(
            proc.itens or [],
            key=lambda x: (x.n_adicao, x.n_seq_adic, x.id or 0),
        )
        itens_input: list[dict[str, Any]] = []
        for it in itens_sorted:
            ad = adicoes_map.get(it.n_adicao)

            def _aliq(field: str) -> Decimal:
                item_val = getattr(it, field, None)
                if item_val is not None:
                    return _d(item_val)
                if ad is not None:
                    return _d(getattr(ad, field, ZERO))
                return ZERO

            itens_input.append(
                {
                    "n_adicao": it.n_adicao,
                    "n_seq_adic": it.n_seq_adic,
                    "id_produto": it.id_produto,
                    "codigo_fabricante": it.codigo_fabricante,
                    "descricao": it.descricao,
                    "ncm": it.ncm,
                    "unidade": it.unidade,
                    "quantidade": it.quantidade,
                    "peso_liquido": it.peso_liquido,
                    "valor_unitario_moeda": it.valor_unitario_moeda,
                    "aliquota_ii": _aliq("aliquota_ii"),
                    "aliquota_ipi": _aliq("aliquota_ipi"),
                    "aliquota_pis": _aliq("aliquota_pis"),
                    "aliquota_cofins": _aliq("aliquota_cofins"),
                    "aliquota_icms": _aliq("aliquota_icms"),
                    "aliquota_fcp": _aliq("aliquota_fcp"),
                    "reducao_bc_icms": _aliq("reducao_bc_icms"),
                    "valor_iof": it.valor_iof,
                }
            )

        crt = self._get_empresa_crt()
        calc = calcular_processo_importacao(capa, itens_input, crt)

        for it_model, it_calc in zip(itens_sorted, calc.itens):
            it_model.valor_fob_brl = it_calc.valor_fob_brl
            it_model.valor_aduaneiro_brl = it_calc.valor_aduaneiro_brl
            it_model.rateio_frete = it_calc.rateio_frete
            it_model.rateio_seguro = it_calc.rateio_seguro
            it_model.rateio_afrmm = it_calc.rateio_afrmm
            it_model.rateio_siscomex = it_calc.rateio_siscomex
            it_model.rateio_despesas_aduaneiras = it_calc.rateio_despesas_aduaneiras
            it_model.bc_ii = it_calc.bc_ii
            it_model.valor_ii = it_calc.valor_ii
            it_model.valor_iof = it_calc.valor_iof
            it_model.bc_ipi = it_calc.bc_ipi
            it_model.valor_ipi = it_calc.valor_ipi
            it_model.bc_pis = it_calc.bc_pis
            it_model.valor_pis = it_calc.valor_pis
            it_model.bc_cofins = it_calc.bc_cofins
            it_model.valor_cofins = it_calc.valor_cofins
            it_model.bc_icms = it_calc.bc_icms
            it_model.valor_icms = it_calc.valor_icms
            it_model.valor_fcp = it_calc.valor_fcp
            it_model.custo_unitario_landed = it_calc.custo_unitario_landed

        tot = calc.totais
        proc.total_fob_moeda = tot.total_fob_moeda
        proc.total_fob_brl = tot.total_fob_brl
        proc.total_valor_aduaneiro = tot.total_valor_aduaneiro
        proc.total_ii = tot.total_ii
        proc.total_ipi = tot.total_ipi
        proc.total_pis = tot.total_pis
        proc.total_cofins = tot.total_cofins
        proc.total_icms = tot.total_icms
        proc.total_fcp = tot.total_fcp
        proc.total_outros_nfe = tot.total_outros_nfe
        proc.total_nf = tot.total_nf
        return calc

    def recalcular(
        self,
        id_sequencial: int,
        overrides: Optional[dict[str, Any]] = None,
    ) -> models.ProcessoImportacao:
        proc = self.obter_processo(id_sequencial)
        if overrides:
            allowed_fields = {
                "taxa_cambio",
                "criterio_rateio",
                "valor_frete_intl",
                "valor_seguro_intl",
                "valor_afrmm",
                "valor_siscomex",
                "valor_capatazia",
                "valor_despachante",
                "outras_despesas_aduaneiras",
            }
            for k, v in overrides.items():
                if k in allowed_fields and v is not None:
                    setattr(proc, k, v)
        self._aplicar_calculo(proc)
        self.db.commit()
        self.db.refresh(proc)
        return proc

    # ------------------------------------------------------------------
    # Emissão de NF-e de Importação + Pós-Autorização
    # ------------------------------------------------------------------
    def _garantir_pedido_importacao(
        self, proc: models.ProcessoImportacao
    ) -> models.Pedido:
        pedido = None
        if proc.id_pedido_nfe is not None:
            pedido = (
                self.db.query(models.Pedido)
                .filter(
                    models.Pedido.id_empresa == self.id_empresa,
                    models.Pedido.id_sequencial == proc.id_pedido_nfe,
                )
                .first()
            )

        itens_pedido = []
        for it in sorted(
            proc.itens or [], key=lambda x: (x.n_adicao, x.n_seq_adic, x.id or 0)
        ):
            qtd = _d(it.quantidade, Decimal("1"))
            va = _d(it.valor_aduaneiro_brl, ZERO)
            unit_brl = _q4(va / qtd) if qtd > ZERO else ZERO
            itens_pedido.append(
                {
                    "id_produto": it.id_produto,
                    "codigo": it.codigo_fabricante or str(it.id_produto or it.n_seq_adic),
                    "descricao": it.descricao or "MERCADORIA IMPORTADA",
                    "ncm": it.ncm,
                    "cfop": it.cfop or "3102",
                    "unidade": it.unidade or "UN",
                    "quantidade": float(qtd),
                    "valor_unitario": float(unit_brl),
                    "valor_total": float(_q2(va)),
                }
            )

        if pedido is None:
            ped_seq = self._next_sequencial(models.Pedido)
            pedido = models.Pedido(
                id_empresa=self.id_empresa,
                id_sequencial=ped_seq,
                id_cliente=proc.id_fornecedor,
                origem_venda="Importação",
                situacao=models.PedidoSituacaoEnum.faturamento
                if hasattr(models.PedidoSituacaoEnum, "faturamento")
                else models.PedidoSituacaoEnum.orcamento,
                tipo_operacao=models.RegraTipoOperacaoEnum.importacao,
                natureza_operacao=0,
                itens=itens_pedido,
                total=_q2(_d(proc.total_nf)),
            )
            self.db.add(pedido)
            self.db.flush()
            proc.id_pedido_nfe = pedido.id_sequencial
        else:
            pedido.id_cliente = proc.id_fornecedor
            pedido.tipo_operacao = models.RegraTipoOperacaoEnum.importacao
            pedido.natureza_operacao = 0
            pedido.itens = itens_pedido
            pedido.total = _q2(_d(proc.total_nf))
            self.db.flush()

        # Disponibiliza o processo em memória para o NFeService
        pedido.processo_importacao = proc
        return pedido

    def emitir_nfe_importacao(
        self,
        id_sequencial: int,
        id_regra_tributaria: Optional[int] = None,
        financeiro_params: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        proc = self.obter_processo(id_sequencial)
        if proc.status == models.StatusProcessoImportacaoEnum.nfe_emitida:
            raise HTTPException(
                status_code=409,
                detail="NF-e já emitida para este processo de importação.",
            )
        if proc.status == models.StatusProcessoImportacaoEnum.cancelado:
            raise HTTPException(
                status_code=409,
                detail="Não é possível emitir NF-e para processo cancelado.",
            )
        if not proc.itens:
            raise HTTPException(
                status_code=400,
                detail="Processo de importação não possui itens para emissão.",
            )

        self._aplicar_calculo(proc)
        pedido = self._garantir_pedido_importacao(proc)
        self.db.commit()

        nfe_service = NFeService(self.db, self.id_empresa)
        resultado = nfe_service.emitir_nfe(
            pedido.id_sequencial, id_regra_tributaria=id_regra_tributaria
        )

        pos_res = None
        if resultado and resultado.get("success"):
            proc.status = models.StatusProcessoImportacaoEnum.nfe_emitida
            self.db.flush()
            pos_res = self.efetivar_pos_autorizacao(
                proc.id_sequencial, financeiro_params=financeiro_params
            )

        self.db.refresh(proc)
        return {"processo": proc, "nfe": resultado, "pos_autorizacao": pos_res}

    # ------------------------------------------------------------------
    # Pós-Autorização: Estoque + Custo Médio Ponderado + Contas a Pagar
    # ------------------------------------------------------------------
    def _obter_ou_criar_cadastro_padrao(
        self,
        nome_razao: str,
        cpf_cnpj: str = "00000000000000",
    ) -> models.Cadastro:
        cad = (
            self.db.query(models.Cadastro)
            .filter(
                models.Cadastro.id_empresa == self.id_empresa,
                models.Cadastro.nome_razao == nome_razao,
            )
            .first()
        )
        if cad:
            return cad
        seq = self._next_sequencial(models.Cadastro)
        cad = models.Cadastro(
            id_empresa=self.id_empresa,
            id_sequencial=seq,
            tipo_pessoa=models.CadastroTipoPessoaEnum.juridica,
            cpf_cnpj=cpf_cnpj,
            nome_razao=nome_razao,
            tipo_cadastro=models.CadastroTipoCadastroEnum.fornecedor,
            estado=models.EstadoEnum.SP,
        )
        self.db.add(cad)
        self.db.flush()
        return cad

    def _obter_ou_criar_plano_contas(
        self, id_classificacao_contabil: Optional[int] = None
    ) -> int:
        if id_classificacao_contabil is not None:
            plano = (
                self.db.query(models.ClassificacaoContabil)
                .filter(
                    models.ClassificacaoContabil.id_empresa == self.id_empresa,
                    models.ClassificacaoContabil.id_sequencial == id_classificacao_contabil,
                )
                .first()
            )
            if plano:
                return plano.id_sequencial

        plano = (
            self.db.query(models.ClassificacaoContabil)
            .filter(models.ClassificacaoContabil.id_empresa == self.id_empresa)
            .order_by(models.ClassificacaoContabil.id_sequencial.asc())
            .first()
        )
        if plano:
            return plano.id_sequencial

        seq = self._next_sequencial(models.ClassificacaoContabil)
        plano = models.ClassificacaoContabil(
            id_empresa=self.id_empresa,
            id_sequencial=seq,
            grupo="Importação",
            descricao="Custos e Tributos de Importação",
            tipo="Variável",
            tipo_movimentacao="Saída",
        )
        self.db.add(plano)
        self.db.flush()
        return plano.id_sequencial

    def _calcular_saldo_produto(self, id_produto: int) -> Decimal:
        movs = (
            self.db.query(models.Estoque.situacao, models.Estoque.quantidade)
            .filter(
                models.Estoque.id_empresa == self.id_empresa,
                models.Estoque.id_produto == id_produto,
            )
            .all()
        )
        saldo = ZERO
        for situacao, qtd in movs:
            q = _d(qtd)
            if situacao == "Saída":
                saldo -= q
            else:
                saldo += q
        return saldo

    def efetivar_pos_autorizacao(
        self,
        id_sequencial: int,
        financeiro_params: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        proc = self.obter_processo(id_sequencial)
        params = financeiro_params or {}

        if proc.estoque_movimentado and proc.financeiro_gerado:
            return {
                "already_processed": True,
                "estoque_movimentado": True,
                "financeiro_gerado": True,
            }

        try:
            # 1. Estoque + Snapshot + Custo Médio Ponderado
            if not proc.estoque_movimentado:
                snapshot = dict(proc.custo_anterior_snapshot or {})
                for item in proc.itens or []:
                    if item.id_produto is None:
                        continue
                    produto = (
                        self.db.query(models.Produto)
                        .filter(
                            models.Produto.id_empresa == self.id_empresa,
                            models.Produto.id_sequencial == item.id_produto,
                        )
                        .first()
                    )
                    if not produto:
                        continue

                    custo_atual = _d(produto.custo, ZERO)
                    prod_key = str(produto.id_sequencial)
                    if prod_key not in snapshot:
                        snapshot[prod_key] = str(_q4(custo_atual))
                    item.custo_anterior_snapshot = _q4(Decimal(snapshot[prod_key]))

                    saldo_atual = self._calcular_saldo_produto(produto.id_sequencial)
                    qtd_nova = _q4(_d(item.quantidade, ZERO))
                    custo_landed = _d(item.custo_unitario_landed, ZERO)

                    if saldo_atual <= ZERO:
                        novo_custo = custo_landed
                    else:
                        novo_custo = (
                            (saldo_atual * custo_atual) + (qtd_nova * custo_landed)
                        ) / (saldo_atual + qtd_nova)

                    produto.custo = _q2(novo_custo)

                    est_seq = self._next_sequencial(models.Estoque)
                    mov = models.Estoque(
                        id_empresa=self.id_empresa,
                        id_sequencial=est_seq,
                        id_produto=produto.id_sequencial,
                        quantidade=qtd_nova,
                        situacao="Entrada",
                        lote=f"IMP-{proc.id_sequencial}",
                        observacoes=(
                            f"Entrada importação {proc.numero_processo} "
                            f"(DI {proc.numero_di or '-'})"
                        ),
                    )
                    self.db.add(mov)
                    self.db.flush()

                proc.custo_anterior_snapshot = snapshot
                proc.estoque_movimentado = True

            # 2. Financeiro: até 4 títulos separados em Contas a Pagar
            if not proc.financeiro_gerado:
                plano_id = self._obter_ou_criar_plano_contas(
                    params.get("id_classificacao_contabil")
                )
                hoje = date.today()
                venc_default = _parse_date_value(params.get("data_vencimento"), hoje)

                valor_fornecedor = _q2(_d(proc.total_fob_brl))
                valor_darf = _q2(
                    _d(proc.total_ii)
                    + _d(proc.total_ipi)
                    + _d(proc.total_pis)
                    + _d(proc.total_cofins)
                    + _d(proc.valor_siscomex)
                    + _d(proc.valor_afrmm)
                )
                valor_gnre = _q2(_d(proc.total_icms) + _d(proc.total_fcp))
                valor_desp = _q2(
                    _d(proc.valor_despachante)
                    + _d(proc.valor_capatazia)
                    + _d(proc.outras_despesas_aduaneiras)
                )

                forn_ex_id = proc.id_fornecedor or (
                    self._obter_ou_criar_cadastro_padrao(
                        "Fornecedor Estrangeiro"
                    ).id_sequencial
                )
                receita_id = params.get("id_fornecedor_receita") or (
                    self._obter_ou_criar_cadastro_padrao(
                        "Receita Federal do Brasil"
                    ).id_sequencial
                )
                sefaz_id = params.get("id_fornecedor_sefaz") or (
                    self._obter_ou_criar_cadastro_padrao(
                        "SEFAZ Estadual"
                    ).id_sequencial
                )
                despachante_id = (
                    proc.id_despachante
                    or params.get("id_fornecedor_despachante")
                    or self._obter_ou_criar_cadastro_padrao(
                        "Despachante Aduaneiro"
                    ).id_sequencial
                )

                titulos_spec = [
                    ("FOB", "Fornecedor EX", valor_fornecedor, forn_ex_id),
                    ("DARF", "DARF Federal", valor_darf, receita_id),
                    ("GNRE", "GNRE/ICMS", valor_gnre, sefaz_id),
                    ("DESP", "Despachante Aduaneiro", valor_desp, despachante_id),
                ]

                for sufixo, label, valor_titulo, id_forn in titulos_spec:
                    if valor_titulo <= ZERO:
                        continue
                    num_conta = f"IMP-{proc.id_sequencial}-{sufixo}"
                    existente = (
                        self.db.query(models.Conta)
                        .filter(
                            models.Conta.id_empresa == self.id_empresa,
                            models.Conta.numero_conta == num_conta,
                        )
                        .first()
                    )
                    if existente:
                        continue

                    conta_seq = self._next_sequencial(models.Conta)
                    conta = models.Conta(
                        id_empresa=self.id_empresa,
                        id_sequencial=conta_seq,
                        tipo_conta=models.ContaTipoEnum.a_pagar,
                        situacao=models.ContaSituacaoEnum.em_aberto,
                        descricao=f"{label} - {proc.numero_processo}",
                        numero_conta=num_conta,
                        id_fornecedor=id_forn,
                        pagamento=models.FiscalPagamentoEnum.boleto_bancario,
                        valor=valor_titulo,
                        id_classificacao_contabil=plano_id,
                        data_emissao=hoje,
                        data_vencimento=venc_default,
                        observacoes=(
                            f"Título gerado automaticamente pelo Processo de Importação #{proc.id_sequencial}"
                        ),
                    )
                    self.db.add(conta)
                    self.db.flush()

                proc.financeiro_gerado = True

            self.db.commit()
            self.db.refresh(proc)
            return {
                "already_processed": False,
                "estoque_movimentado": proc.estoque_movimentado,
                "financeiro_gerado": proc.financeiro_gerado,
            }
        except Exception:
            self.db.rollback()
            raise

    # ------------------------------------------------------------------
    # Cancelamento / Estorno
    # ------------------------------------------------------------------
    def cancelar_processo_importacao(
        self,
        id_sequencial: int,
        justificativa: Optional[str] = None,
    ) -> dict[str, Any]:
        proc = self.obter_processo(id_sequencial)
        if proc.status == models.StatusProcessoImportacaoEnum.cancelado:
            return {
                "success": True,
                "already_cancelled": True,
                "processo": proc,
            }

        contas_proc = (
            self.db.query(models.Conta)
            .filter(
                models.Conta.id_empresa == self.id_empresa,
                models.Conta.numero_conta.like(f"IMP-{proc.id_sequencial}-%"),
            )
            .all()
        )

        # Bloqueia cancelamento se algum título já estiver Pago
        if any(c.situacao == models.ContaSituacaoEnum.pago for c in contas_proc):
            raise HTTPException(
                status_code=409,
                detail="Não é possível cancelar o processo: existem títulos financeiros já pagos.",
            )

        # Cancela NF-e na SEFAZ se houver NF-e autorizada vinculada
        if proc.id_pedido_nfe is not None:
            pedido = (
                self.db.query(models.Pedido)
                .filter(
                    models.Pedido.id_empresa == self.id_empresa,
                    models.Pedido.id_sequencial == proc.id_pedido_nfe,
                )
                .first()
            )
            if (
                pedido
                and pedido.chave_acesso
                and pedido.protocolo_autorizacao
                and not (pedido.status_sefaz or "").startswith("101")
            ):
                just = justificativa or f"Cancelamento de importacao {proc.numero_processo}"
                res_cancel = NFeService(self.db, self.id_empresa).cancelar_nfe(
                    pedido.id_sequencial, just
                )
                if isinstance(res_cancel, dict) and not res_cancel.get("success"):
                    raise HTTPException(
                        status_code=400,
                        detail=res_cancel.get("error")
                        or res_cancel.get("message")
                        or "Falha ao cancelar NF-e na SEFAZ.",
                    )

        try:
            # Estorno de estoque + restauração de custo via snapshot
            if proc.estoque_movimentado:
                snapshot = proc.custo_anterior_snapshot or {}
                for item in proc.itens or []:
                    if item.id_produto is None:
                        continue

                    est_seq = self._next_sequencial(models.Estoque)
                    estorno = models.Estoque(
                        id_empresa=self.id_empresa,
                        id_sequencial=est_seq,
                        id_produto=item.id_produto,
                        quantidade=_q4(_d(item.quantidade, ZERO)),
                        situacao="Saída",
                        lote=f"ESTORNO-IMP-{proc.id_sequencial}",
                        observacoes=(
                            f"Estorno cancelamento importação {proc.numero_processo}"
                        ),
                    )
                    self.db.add(estorno)
                    self.db.flush()

                    custo_ant = item.custo_anterior_snapshot
                    if custo_ant is None and str(item.id_produto) in snapshot:
                        custo_ant = Decimal(str(snapshot[str(item.id_produto)]))

                    if custo_ant is not None:
                        produto = (
                            self.db.query(models.Produto)
                            .filter(
                                models.Produto.id_empresa == self.id_empresa,
                                models.Produto.id_sequencial == item.id_produto,
                            )
                            .first()
                        )
                        if produto:
                            produto.custo = _q2(_d(custo_ant))

                proc.estoque_movimentado = False

            # Cancela títulos em aberto
            for conta in contas_proc:
                if conta.situacao != models.ContaSituacaoEnum.cancelado:
                    conta.situacao = models.ContaSituacaoEnum.cancelado
            proc.financeiro_gerado = False

            proc.status = models.StatusProcessoImportacaoEnum.cancelado
            self.db.commit()
            self.db.refresh(proc)
            return {
                "success": True,
                "already_cancelled": False,
                "processo": proc,
            }
        except Exception:
            self.db.rollback()
            raise

    # ------------------------------------------------------------------
    # Auxiliares (Planos de Contas & Fornecedores)
    # ------------------------------------------------------------------
    def listar_planos_contas(self) -> list[dict[str, Any]]:
        planos = (
            self.db.query(models.ClassificacaoContabil)
            .filter(models.ClassificacaoContabil.id_empresa == self.id_empresa)
            .order_by(models.ClassificacaoContabil.id_sequencial.asc())
            .all()
        )
        return [
            {
                "id_sequencial": p.id_sequencial,
                "grupo": p.grupo,
                "descricao": p.descricao,
                "tipo_movimentacao": p.tipo_movimentacao,
            }
            for p in planos
        ]

    def listar_fornecedores(self) -> list[dict[str, Any]]:
        fornecedores = (
            self.db.query(models.Cadastro)
            .filter(
                models.Cadastro.id_empresa == self.id_empresa,
                models.Cadastro.tipo_cadastro == models.CadastroTipoCadastroEnum.fornecedor,
            )
            .order_by(models.Cadastro.nome_razao.asc())
            .all()
        )
        return [
            {
                "id_sequencial": f.id_sequencial,
                "nome_razao": f.nome_razao,
                "cpf_cnpj": f.cpf_cnpj,
                "estado": f.estado.value if hasattr(f.estado, "value") else f.estado,
                "id_estrangeiro": f.id_estrangeiro,
            }
            for f in fornecedores
        ]
