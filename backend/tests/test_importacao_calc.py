"""Tests for the customs apportionment, cascaded tax, and landed cost engine."""

from decimal import Decimal
import pytest

from app.core.db.models import CriterioRateioImportacaoEnum, EmpresaCRTEnum
from app.core.service.importacao_calc import (
    CalculoImportacaoResult,
    ItemCalculadoDTO,
    TotaisCalculadosDTO,
    calcular_processo_importacao,
)


def test_conversao_cambio_e_valor_aduaneiro_cif():
    """FOB in foreign currency is converted by taxa_cambio and composed with Frete + Seguro into CIF."""
    capa = {
        "taxa_cambio": Decimal("5.000000"),
        "criterio_rateio": CriterioRateioImportacaoEnum.valor,
        "valor_frete_intl": Decimal("1000.00"),
        "valor_seguro_intl": Decimal("200.00"),
    }
    itens = [
        {
            "n_adicao": 1,
            "n_seq_adic": 1,
            "descricao": "Produto A",
            "quantidade": Decimal("10"),
            "peso_liquido": Decimal("50"),
            "valor_unitario_moeda": Decimal("20.00"),  # 200 USD * 5.00 = 1000 BRL
        }
    ]

    result = calcular_processo_importacao(capa, itens, EmpresaCRTEnum.simples_nacional)

    assert isinstance(result, CalculoImportacaoResult)
    assert isinstance(result.totais, TotaisCalculadosDTO)
    assert len(result.itens) == 1

    item = result.itens[0]
    assert isinstance(item, ItemCalculadoDTO)
    assert item.valor_fob_moeda == Decimal("200.00")
    assert item.valor_fob_brl == Decimal("1000.00")
    assert item.rateio_frete == Decimal("1000.00")
    assert item.rateio_seguro == Decimal("200.00")
    assert item.valor_aduaneiro_brl == Decimal("2200.00")
    assert result.totais.total_fob_moeda == Decimal("200.00")
    assert result.totais.total_fob_brl == Decimal("1000.00")
    assert result.totais.total_valor_aduaneiro == Decimal("2200.00")


@pytest.mark.parametrize(
    "criterio,expected_afrmm,expected_siscomex,expected_desp",
    [
        # Total FOB BRL: 100 + 100 + 100 = 300 -> 1/3 each -> 33.33, 33.33, 33.34
        (
            CriterioRateioImportacaoEnum.valor,
            [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")],
            [Decimal("16.67"), Decimal("16.67"), Decimal("16.66")],
            [Decimal("100.00"), Decimal("100.00"), Decimal("100.00")],
        ),
        # Pesos: 10, 20, 70 (total 100) -> 10%, 20%, 70%
        (
            CriterioRateioImportacaoEnum.peso,
            [Decimal("10.00"), Decimal("20.00"), Decimal("70.00")],
            [Decimal("5.00"), Decimal("10.00"), Decimal("35.00")],
            [Decimal("30.00"), Decimal("60.00"), Decimal("210.00")],
        ),
        # Quantidades: 1, 2, 1 (total 4) -> 25%, 50%, 25%
        (
            CriterioRateioImportacaoEnum.quantidade,
            [Decimal("25.00"), Decimal("50.00"), Decimal("25.00")],
            [Decimal("12.50"), Decimal("25.00"), Decimal("12.50")],
            [Decimal("75.00"), Decimal("150.00"), Decimal("75.00")],
        ),
    ],
)
def test_rateio_despesas_tres_criterios_fechamento_centavos(
    criterio, expected_afrmm, expected_siscomex, expected_desp
):
    """Expenses (AFRMM, Siscomex, Capatazia, Despachante, Outras) apportion by valor/peso/quantidade with exact cent closure."""
    capa = {
        "taxa_cambio": Decimal("1.000000"),
        "criterio_rateio": criterio,
        "valor_afrmm": Decimal("100.00"),
        "valor_siscomex": Decimal("50.00"),
        "valor_capatazia": Decimal("120.00"),
        "valor_despachante": Decimal("100.00"),
        "outras_despesas_aduaneiras": Decimal("80.00"),  # sum = 300.00
    }
    itens = [
        {"quantidade": Decimal("1"), "peso_liquido": Decimal("10"), "valor_unitario_moeda": Decimal("100.00")},
        {"quantidade": Decimal("2"), "peso_liquido": Decimal("20"), "valor_unitario_moeda": Decimal("50.00")},
        {"quantidade": Decimal("1"), "peso_liquido": Decimal("70"), "valor_unitario_moeda": Decimal("100.00")},
    ]

    result = calcular_processo_importacao(capa, itens, EmpresaCRTEnum.simples_nacional)

    assert [i.rateio_afrmm for i in result.itens] == expected_afrmm
    assert [i.rateio_siscomex for i in result.itens] == expected_siscomex
    assert [i.rateio_despesas_aduaneiras for i in result.itens] == expected_desp

    assert sum(i.rateio_afrmm for i in result.itens) == Decimal("100.00")
    assert sum(i.rateio_siscomex for i in result.itens) == Decimal("50.00")
    assert sum(i.rateio_despesas_aduaneiras for i in result.itens) == Decimal("300.00")


def test_tributacao_cascata_e_icms_por_dentro_sem_reducao():
    """Cascaded II, IPI, PIS, COFINS, and ICMS por dentro + FCP without BC reduction."""
    capa = {
        "taxa_cambio": Decimal("5.00"),
        "valor_frete_intl": Decimal("0.00"),
        "valor_seguro_intl": Decimal("0.00"),
        "valor_afrmm": Decimal("100.00"),
    }
    itens = [
        {
            "quantidade": Decimal("1"),
            "valor_unitario_moeda": Decimal("200.00"),  # VA = 1000.00
            "aliquota_ii": Decimal("10.00"),          # II = 100.00
            "aliquota_ipi": Decimal("5.00"),          # BC_IPI = 1100.00 -> IPI = 55.00
            "aliquota_pis": Decimal("2.10"),          # PIS = 21.00
            "aliquota_cofins": Decimal("9.65"),       # COFINS = 96.50
            "aliquota_icms": Decimal("18.00"),
            "aliquota_fcp": Decimal("2.00"),
            "reducao_bc_icms": Decimal("0.00"),
        }
    ]
    # Numerador ICMS = VA(1000) + II(100) + IPI(55) + PIS(21) + COFINS(96.50) + AFRMM(100) = 1372.50
    # Denominador = 1 - (0.18 + 0.02) = 0.80
    # BC_ICMS = 1372.50 / 0.80 = 1715.625 -> 1715.63
    # ICMS = 1715.63 * 0.18 = 308.8134 -> 308.81
    # FCP = 1715.63 * 0.02 = 34.3126 -> 34.31
    result = calcular_processo_importacao(capa, itens, EmpresaCRTEnum.simples_nacional)
    item = result.itens[0]

    assert item.bc_ii == Decimal("1000.00")
    assert item.valor_ii == Decimal("100.00")
    assert item.bc_ipi == Decimal("1100.00")
    assert item.valor_ipi == Decimal("55.00")
    assert item.bc_pis == Decimal("1000.00")
    assert item.valor_pis == Decimal("21.00")
    assert item.bc_cofins == Decimal("1000.00")
    assert item.valor_cofins == Decimal("96.50")
    assert item.bc_icms == Decimal("1715.63")
    assert item.valor_icms == Decimal("308.81")
    assert item.valor_fcp == Decimal("34.31")


def test_tributacao_icms_por_dentro_com_reducao_bc():
    """ICMS por dentro with reducao_bc_icms applies effective rate in denominator: 1 - (aliq_ICMS * (1 - reducao) + aliq_FCP)."""
    capa = {"taxa_cambio": Decimal("1.00")}
    itens = [
        {
            "quantidade": Decimal("1"),
            "valor_unitario_moeda": Decimal("1000.00"),  # VA = 1000.00
            "aliquota_ii": Decimal("0.00"),
            "aliquota_ipi": Decimal("0.00"),
            "aliquota_pis": Decimal("0.00"),
            "aliquota_cofins": Decimal("0.00"),
            "aliquota_icms": Decimal("18.00"),
            "aliquota_fcp": Decimal("2.00"),
            "reducao_bc_icms": Decimal("50.00"),  # effective ICMS = 18% * (1 - 0.50) = 9%
        }
    ]
    # Denominador = 1 - (0.09 + 0.02) = 0.89
    # BC_ICMS_cheia = 1000.00 / 0.89 = 1123.5955 -> 1123.60
    # BC_ICMS (reduzida) = 1123.60 * 0.50 = 561.80
    # ICMS = 561.80 * 0.18 = 101.124 -> 101.12
    # FCP = 1123.60 * 0.02 = 22.472 -> 22.47
    result = calcular_processo_importacao(capa, itens, EmpresaCRTEnum.simples_nacional)
    item = result.itens[0]

    assert item.bc_icms == Decimal("561.80")
    assert item.valor_icms == Decimal("101.12")
    assert item.valor_fcp == Decimal("22.47")


def test_landed_cost_unitario_crt_simples_vs_lucro_real_e_presumido():
    """Simples Nacional (CRT 1/2) incorporates all taxes; Lucro Real/Presumido (CRT 3/4) deducts recoverable credits."""
    capa = {
        "taxa_cambio": Decimal("1.00"),
        "valor_afrmm": Decimal("50.00"),
    }
    itens = [
        {
            "quantidade": Decimal("10"),
            "valor_unitario_moeda": Decimal("100.00"),  # VA = 1000.00
            "aliquota_ii": Decimal("10.00"),          # II = 100.00
            "aliquota_ipi": Decimal("10.00"),         # BC_IPI = 1100 -> IPI = 110.00
            "aliquota_pis": Decimal("2.10"),          # PIS = 21.00
            "aliquota_cofins": Decimal("9.65"),       # COFINS = 96.50
            "aliquota_icms": Decimal("18.00"),
            "aliquota_fcp": Decimal("2.00"),
            "ipi_recuperavel": True,
            "pis_recuperavel": True,
            "cofins_recuperavel": True,
            "icms_recuperavel": True,
        }
    ]
    # Numerador = 1000 + 100 + 110 + 21 + 96.50 + 50 = 1377.50
    # BC_ICMS = 1377.50 / 0.80 = 1721.875 -> 1721.88
    # ICMS = 1721.88 * 0.18 = 309.9384 -> 309.94
    # FCP = 1721.88 * 0.02 = 34.4376 -> 34.44
    # Custo bruto = 1377.50 + 309.94 + 34.44 = 1721.88

    res_simples = calcular_processo_importacao(capa, itens, EmpresaCRTEnum.simples_nacional)
    # CRT 1 incorporates everything even if *_recuperavel flags are True
    assert res_simples.itens[0].custo_unitario_landed == Decimal("172.1880")

    res_simples_exc = calcular_processo_importacao(capa, itens, EmpresaCRTEnum.simples_excesso)
    assert res_simples_exc.itens[0].custo_unitario_landed == Decimal("172.1880")

    res_real = calcular_processo_importacao(capa, itens, EmpresaCRTEnum.lucro_real)
    # Credits deducted: IPI(110) + PIS(21) + COFINS(96.50) + ICMS(309.94) = 537.44
    # Custo liquido = 1721.88 - 537.44 = 1184.44 -> unit = 118.4440
    assert res_real.itens[0].custo_unitario_landed == Decimal("118.4440")

    # CRT 3 with only IPI & ICMS recoverable (PIS/COFINS not recoverable)
    itens_presumido = [
        {
            **itens[0],
            "pis_recuperavel": False,
            "cofins_recuperavel": False,
        }
    ]
    res_presumido = calcular_processo_importacao(capa, itens_presumido, EmpresaCRTEnum.lucro_presumido)
    # Credits deducted: IPI(110) + ICMS(309.94) = 419.94
    # Custo liquido = 1721.88 - 419.94 = 1301.94 -> unit = 130.1940
    assert res_presumido.itens[0].custo_unitario_landed == Decimal("130.1940")


def test_fechamento_totais_nfe_sefaz():
    """NF-e totals close the exact SEFAZ equation: vNF = vProd + vII + vIPI + vOutro."""
    capa = {
        "taxa_cambio": Decimal("5.00"),
        "criterio_rateio": CriterioRateioImportacaoEnum.valor,
        "valor_frete_intl": Decimal("500.00"),
        "valor_seguro_intl": Decimal("100.00"),
        "valor_afrmm": Decimal("150.00"),
        "valor_siscomex": Decimal("185.00"),
        "valor_capatazia": Decimal("200.00"),
        "valor_despachante": Decimal("300.00"),
        "outras_despesas_aduaneiras": Decimal("65.00"),
    }
    itens = [
        {
            "quantidade": Decimal("2"),
            "valor_unitario_moeda": Decimal("100.00"),  # FOB = 1000 BRL
            "aliquota_ii": Decimal("10.00"),
            "aliquota_ipi": Decimal("5.00"),
            "aliquota_pis": Decimal("2.10"),
            "aliquota_cofins": Decimal("9.65"),
            "aliquota_icms": Decimal("18.00"),
            "aliquota_fcp": Decimal("0.00"),
        },
        {
            "quantidade": Decimal("1"),
            "valor_unitario_moeda": Decimal("200.00"),  # FOB = 1000 BRL
            "aliquota_ii": Decimal("14.00"),
            "aliquota_ipi": Decimal("0.00"),
            "aliquota_pis": Decimal("2.10"),
            "aliquota_cofins": Decimal("9.65"),
            "aliquota_icms": Decimal("18.00"),
            "aliquota_fcp": Decimal("0.00"),
        },
    ]

    result = calcular_processo_importacao(capa, itens, EmpresaCRTEnum.lucro_real)
    tot = result.totais

    assert tot.total_fob_moeda == Decimal("400.00")
    assert tot.total_fob_brl == Decimal("2000.00")
    assert tot.total_valor_aduaneiro == Decimal("2600.00")  # vProd = 2000 + 500 + 100

    expected_outros = (
        tot.total_pis
        + tot.total_cofins
        + Decimal("150.00")
        + Decimal("185.00")
        + Decimal("200.00")
        + Decimal("300.00")
        + Decimal("65.00")
    )
    assert tot.total_outros_nfe == expected_outros
    assert tot.total_nf == tot.total_valor_aduaneiro + tot.total_ii + tot.total_ipi + tot.total_outros_nfe
