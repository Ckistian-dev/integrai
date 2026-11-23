"""Pure Decimal calculation engine for import customs apportionment, cascaded taxes, and landed cost."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.core.db.models import CriterioRateioImportacaoEnum, EmpresaCRTEnum

QUANT_2 = Decimal("0.01")
QUANT_4 = Decimal("0.0001")
HUNDRED = Decimal("100")
ZERO = Decimal("0")
ZERO_2 = Decimal("0.00")
ZERO_4 = Decimal("0.0000")


def _to_decimal(value: Any, default: Decimal = ZERO) -> Decimal:
    """Safely coerce numeric inputs (Decimal, int, float, str, None) to Decimal."""
    if value is None:
        return default
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _round_2(value: Decimal) -> Decimal:
    """Round monetary values to 2 decimal places using ROUND_HALF_UP."""
    return value.quantize(QUANT_2, rounding=ROUND_HALF_UP)


def _round_4(value: Decimal) -> Decimal:
    """Round unit costs to 4 decimal places using ROUND_HALF_UP."""
    return value.quantize(QUANT_4, rounding=ROUND_HALF_UP)


class ItemCalculadoDTO(BaseModel):
    """Calculated customs apportionment, cascaded taxes, and landed cost for a single import item."""

    n_adicao: int = 1
    n_seq_adic: int = 1
    id_produto: Optional[int] = None
    codigo_fabricante: Optional[str] = None
    descricao: Optional[str] = None
    ncm: Optional[str] = None
    unidade: Optional[str] = None

    quantidade: Decimal
    peso_liquido: Decimal
    valor_unitario_moeda: Decimal
    valor_fob_moeda: Decimal
    valor_fob_brl: Decimal
    valor_aduaneiro_brl: Decimal

    # Rateios
    rateio_frete: Decimal = ZERO_2
    rateio_seguro: Decimal = ZERO_2
    rateio_afrmm: Decimal = ZERO_2
    rateio_siscomex: Decimal = ZERO_2
    rateio_capatazia: Decimal = ZERO_2
    rateio_despachante: Decimal = ZERO_2
    rateio_outras_despesas: Decimal = ZERO_2
    rateio_despesas_aduaneiras: Decimal = ZERO_2

    # Bases e Tributos
    bc_ii: Decimal = ZERO_2
    valor_ii: Decimal = ZERO_2
    valor_iof: Decimal = ZERO_2
    bc_ipi: Decimal = ZERO_2
    valor_ipi: Decimal = ZERO_2
    bc_pis: Decimal = ZERO_2
    valor_pis: Decimal = ZERO_2
    bc_cofins: Decimal = ZERO_2
    valor_cofins: Decimal = ZERO_2
    bc_icms: Decimal = ZERO_2
    valor_icms: Decimal = ZERO_2
    valor_fcp: Decimal = ZERO_2

    # Créditos e Landed Cost
    credito_ipi: Decimal = ZERO_2
    credito_pis: Decimal = ZERO_2
    credito_cofins: Decimal = ZERO_2
    credito_icms: Decimal = ZERO_2
    creditos_recuperaveis: Decimal = ZERO_2
    custo_total_bruto: Decimal = ZERO_2
    custo_total_landed: Decimal = ZERO_2
    custo_unitario_landed: Decimal = ZERO_4


class TotaisCalculadosDTO(BaseModel):
    """Aggregated process and NF-e totals closing the SEFAZ vNF equation."""

    total_fob_moeda: Decimal = ZERO_2
    total_fob_brl: Decimal = ZERO_2
    total_frete_intl: Decimal = ZERO_2
    total_seguro_intl: Decimal = ZERO_2
    total_valor_aduaneiro: Decimal = ZERO_2
    total_afrmm: Decimal = ZERO_2
    total_siscomex: Decimal = ZERO_2
    total_capatazia: Decimal = ZERO_2
    total_despachante: Decimal = ZERO_2
    total_outras_despesas_aduaneiras: Decimal = ZERO_2
    total_ii: Decimal = ZERO_2
    total_iof: Decimal = ZERO_2
    total_ipi: Decimal = ZERO_2
    total_pis: Decimal = ZERO_2
    total_cofins: Decimal = ZERO_2
    total_icms: Decimal = ZERO_2
    total_fcp: Decimal = ZERO_2
    total_outros_nfe: Decimal = ZERO_2
    total_nf: Decimal = ZERO_2


class CalculoImportacaoResult(BaseModel):
    """Complete result of the import calculation engine."""

    itens: list[ItemCalculadoDTO] = Field(default_factory=list)
    totais: TotaisCalculadosDTO = Field(default_factory=TotaisCalculadosDTO)


def _apportion(total: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Apportion a monetary total across items, adjusting rounding remainder on the last item."""
    n = len(weights)
    if n == 0:
        return []
    total_q = _round_2(total)
    if total_q == ZERO_2:
        return [ZERO_2] * n

    sum_weights = sum(weights, ZERO)
    if sum_weights <= ZERO:
        weights = [Decimal("1")] * n
        sum_weights = Decimal(n)

    shares: list[Decimal] = []
    allocated = ZERO_2
    for weight in weights[:-1]:
        share = _round_2(total_q * weight / sum_weights)
        shares.append(share)
        allocated += share

    shares.append(_round_2(total_q - allocated))
    return shares


def _resolve_weights(
    criterio: CriterioRateioImportacaoEnum,
    fobs_brl: list[Decimal],
    pesos: list[Decimal],
    quantidades: list[Decimal],
) -> list[Decimal]:
    """Select apportionment weights by criterion with safe fallback to FOB BRL if total is zero."""
    if criterio == CriterioRateioImportacaoEnum.peso:
        if sum(pesos, ZERO) > ZERO:
            return pesos
    elif criterio == CriterioRateioImportacaoEnum.quantidade:
        if sum(quantidades, ZERO) > ZERO:
            return quantidades

    if sum(fobs_brl, ZERO) > ZERO:
        return fobs_brl
    return [Decimal("1")] * len(fobs_brl)


def _is_credit_recoverable(
    item: dict[str, Any],
    capa: dict[str, Any],
    key: str,
    crt: EmpresaCRTEnum,
    default_presumido: bool,
) -> bool:
    """Determine if a tax credit is recoverable for the given CRT and item/capa flags."""
    if crt in (EmpresaCRTEnum.simples_nacional, EmpresaCRTEnum.simples_excesso):
        return False

    if key in item and item[key] is not None:
        return bool(item[key])
    if key in capa and capa[key] is not None:
        return bool(capa[key])

    if crt == EmpresaCRTEnum.lucro_real:
        return True
    if crt == EmpresaCRTEnum.lucro_presumido:
        return default_presumido
    return False


def calcular_processo_importacao(
    capa: dict[str, Any],
    itens: list[dict[str, Any]],
    crt: EmpresaCRTEnum,
) -> CalculoImportacaoResult:
    """Compute customs apportionment, cascaded taxes, NF-e totals, and unit Landed Cost."""
    if not itens:
        return CalculoImportacaoResult()

    taxa_cambio = _to_decimal(capa.get("taxa_cambio"), Decimal("1"))
    raw_criterio = capa.get("criterio_rateio", CriterioRateioImportacaoEnum.valor)
    criterio = (
        raw_criterio
        if isinstance(raw_criterio, CriterioRateioImportacaoEnum)
        else CriterioRateioImportacaoEnum(str(raw_criterio))
    )

    valor_frete_intl = _round_2(_to_decimal(capa.get("valor_frete_intl"), ZERO))
    valor_seguro_intl = _round_2(_to_decimal(capa.get("valor_seguro_intl"), ZERO))
    valor_afrmm = _round_2(_to_decimal(capa.get("valor_afrmm"), ZERO))
    valor_siscomex = _round_2(_to_decimal(capa.get("valor_siscomex"), ZERO))
    valor_capatazia = _round_2(_to_decimal(capa.get("valor_capatazia"), ZERO))
    valor_despachante = _round_2(_to_decimal(capa.get("valor_despachante"), ZERO))
    outras_despesas = _round_2(_to_decimal(capa.get("outras_despesas_aduaneiras"), ZERO))

    quantidades: list[Decimal] = []
    pesos: list[Decimal] = []
    unitarios_moeda: list[Decimal] = []
    fobs_moeda: list[Decimal] = []
    fobs_brl: list[Decimal] = []

    for item in itens:
        qtd = _to_decimal(item.get("quantidade"), Decimal("1"))
        peso = _to_decimal(item.get("peso_liquido"), ZERO)
        unit_moeda = _to_decimal(item.get("valor_unitario_moeda"), ZERO)
        fob_moeda = _round_2(qtd * unit_moeda)
        fob_brl = _round_2(qtd * unit_moeda * taxa_cambio)

        quantidades.append(qtd)
        pesos.append(peso)
        unitarios_moeda.append(unit_moeda)
        fobs_moeda.append(fob_moeda)
        fobs_brl.append(fob_brl)

    weights = _resolve_weights(criterio, fobs_brl, pesos, quantidades)

    rateios_frete = _apportion(valor_frete_intl, weights)
    rateios_seguro = _apportion(valor_seguro_intl, weights)
    rateios_afrmm = _apportion(valor_afrmm, weights)
    rateios_siscomex = _apportion(valor_siscomex, weights)
    rateios_capatazia = _apportion(valor_capatazia, weights)
    rateios_despachante = _apportion(valor_despachante, weights)
    rateios_outras = _apportion(outras_despesas, weights)

    itens_calculados: list[ItemCalculadoDTO] = []

    for idx, item in enumerate(itens):
        qtd = quantidades[idx]
        fob_brl = fobs_brl[idx]
        r_frete = rateios_frete[idx]
        r_seguro = rateios_seguro[idx]
        r_afrmm = rateios_afrmm[idx]
        r_siscomex = rateios_siscomex[idx]
        r_capatazia = rateios_capatazia[idx]
        r_despachante = rateios_despachante[idx]
        r_outras = rateios_outras[idx]
        r_despesas_aduaneiras = _round_2(r_capatazia + r_despachante + r_outras)

        valor_aduaneiro = _round_2(fob_brl + r_frete + r_seguro)

        aliq_ii = _to_decimal(item.get("aliquota_ii"), ZERO) / HUNDRED
        aliq_ipi = _to_decimal(item.get("aliquota_ipi"), ZERO) / HUNDRED
        aliq_pis = _to_decimal(item.get("aliquota_pis"), ZERO) / HUNDRED
        aliq_cofins = _to_decimal(item.get("aliquota_cofins"), ZERO) / HUNDRED
        aliq_icms = _to_decimal(item.get("aliquota_icms"), ZERO) / HUNDRED
        aliq_fcp = _to_decimal(item.get("aliquota_fcp"), ZERO) / HUNDRED
        reducao_bc = _to_decimal(item.get("reducao_bc_icms"), ZERO) / HUNDRED

        bc_ii = valor_aduaneiro
        valor_ii = _round_2(bc_ii * aliq_ii)
        valor_iof = _round_2(_to_decimal(item.get("valor_iof"), ZERO))

        bc_ipi = _round_2(valor_aduaneiro + valor_ii)
        valor_ipi = _round_2(bc_ipi * aliq_ipi)

        bc_pis = valor_aduaneiro
        valor_pis = _round_2(bc_pis * aliq_pis)

        bc_cofins = valor_aduaneiro
        valor_cofins = _round_2(bc_cofins * aliq_cofins)

        numerador_icms = (
            valor_aduaneiro
            + valor_ii
            + valor_ipi
            + valor_pis
            + valor_cofins
            + r_afrmm
            + r_siscomex
            + r_despesas_aduaneiras
            + valor_iof
        )
        aliq_icms_efetiva = aliq_icms * (Decimal("1") - reducao_bc)
        denominador_icms = Decimal("1") - (aliq_icms_efetiva + aliq_fcp)
        if denominador_icms <= ZERO:
            raise ValueError("Alíquota efetiva de ICMS + FCP deve ser menor que 100%.")

        bc_icms_cheia = _round_2(numerador_icms / denominador_icms)
        if aliq_icms > ZERO:
            bc_icms = _round_2(bc_icms_cheia * (Decimal("1") - reducao_bc))
            valor_icms = _round_2(bc_icms * aliq_icms)
        else:
            bc_icms = ZERO_2
            valor_icms = ZERO_2

        valor_fcp = _round_2(bc_icms_cheia * aliq_fcp) if aliq_fcp > ZERO else ZERO_2

        custo_bruto = _round_2(
            valor_aduaneiro
            + r_afrmm
            + r_siscomex
            + r_despesas_aduaneiras
            + valor_ii
            + valor_iof
            + valor_ipi
            + valor_pis
            + valor_cofins
            + valor_icms
            + valor_fcp
        )

        cred_ipi = valor_ipi if _is_credit_recoverable(item, capa, "ipi_recuperavel", crt, True) else ZERO_2
        cred_pis = valor_pis if _is_credit_recoverable(item, capa, "pis_recuperavel", crt, False) else ZERO_2
        cred_cofins = valor_cofins if _is_credit_recoverable(item, capa, "cofins_recuperavel", crt, False) else ZERO_2
        cred_icms = valor_icms if _is_credit_recoverable(item, capa, "icms_recuperavel", crt, True) else ZERO_2
        creditos = _round_2(cred_ipi + cred_pis + cred_cofins + cred_icms)

        custo_landed = _round_2(custo_bruto - creditos)
        custo_unitario = _round_4(custo_landed / qtd) if qtd > ZERO else ZERO_4

        itens_calculados.append(
            ItemCalculadoDTO(
                n_adicao=int(item.get("n_adicao", 1)),
                n_seq_adic=int(item.get("n_seq_adic", idx + 1)),
                id_produto=item.get("id_produto"),
                codigo_fabricante=item.get("codigo_fabricante"),
                descricao=item.get("descricao"),
                ncm=item.get("ncm"),
                unidade=item.get("unidade"),
                quantidade=qtd,
                peso_liquido=pesos[idx],
                valor_unitario_moeda=unitarios_moeda[idx],
                valor_fob_moeda=fobs_moeda[idx],
                valor_fob_brl=fob_brl,
                valor_aduaneiro_brl=valor_aduaneiro,
                rateio_frete=r_frete,
                rateio_seguro=r_seguro,
                rateio_afrmm=r_afrmm,
                rateio_siscomex=r_siscomex,
                rateio_capatazia=r_capatazia,
                rateio_despachante=r_despachante,
                rateio_outras_despesas=r_outras,
                rateio_despesas_aduaneiras=r_despesas_aduaneiras,
                bc_ii=bc_ii,
                valor_ii=valor_ii,
                valor_iof=valor_iof,
                bc_ipi=bc_ipi,
                valor_ipi=valor_ipi,
                bc_pis=bc_pis,
                valor_pis=valor_pis,
                bc_cofins=bc_cofins,
                valor_cofins=valor_cofins,
                bc_icms=bc_icms,
                valor_icms=valor_icms,
                valor_fcp=valor_fcp,
                credito_ipi=cred_ipi,
                credito_pis=cred_pis,
                credito_cofins=cred_cofins,
                credito_icms=cred_icms,
                creditos_recuperaveis=creditos,
                custo_total_bruto=custo_bruto,
                custo_total_landed=custo_landed,
                custo_unitario_landed=custo_unitario,
            )
        )

    total_fob_moeda = _round_2(sum((i.valor_fob_moeda for i in itens_calculados), ZERO))
    total_fob_brl = _round_2(sum((i.valor_fob_brl for i in itens_calculados), ZERO))
    total_va = _round_2(sum((i.valor_aduaneiro_brl for i in itens_calculados), ZERO))
    total_ii = _round_2(sum((i.valor_ii for i in itens_calculados), ZERO))
    total_iof = _round_2(sum((i.valor_iof for i in itens_calculados), ZERO))
    total_ipi = _round_2(sum((i.valor_ipi for i in itens_calculados), ZERO))
    total_pis = _round_2(sum((i.valor_pis for i in itens_calculados), ZERO))
    total_cofins = _round_2(sum((i.valor_cofins for i in itens_calculados), ZERO))
    total_icms = _round_2(sum((i.valor_icms for i in itens_calculados), ZERO))
    total_fcp = _round_2(sum((i.valor_fcp for i in itens_calculados), ZERO))

    total_outros_nfe = _round_2(
        total_pis
        + total_cofins
        + valor_afrmm
        + valor_siscomex
        + valor_capatazia
        + valor_despachante
        + outras_despesas
        + total_iof
    )
    total_nf = _round_2(total_va + total_ii + total_ipi + total_outros_nfe)

    totais = TotaisCalculadosDTO(
        total_fob_moeda=total_fob_moeda,
        total_fob_brl=total_fob_brl,
        total_frete_intl=valor_frete_intl,
        total_seguro_intl=valor_seguro_intl,
        total_valor_aduaneiro=total_va,
        total_afrmm=valor_afrmm,
        total_siscomex=valor_siscomex,
        total_capatazia=valor_capatazia,
        total_despachante=valor_despachante,
        total_outras_despesas_aduaneiras=outras_despesas,
        total_ii=total_ii,
        total_iof=total_iof,
        total_ipi=total_ipi,
        total_pis=total_pis,
        total_cofins=total_cofins,
        total_icms=total_icms,
        total_fcp=total_fcp,
        total_outros_nfe=total_outros_nfe,
        total_nf=total_nf,
    )

    return CalculoImportacaoResult(itens=itens_calculados, totais=totais)
