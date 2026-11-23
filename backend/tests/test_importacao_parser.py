from datetime import date
from decimal import Decimal
import json
import unittest

from app.core.service.importacao_parser import (
    ParsedImportacaoAdicaoDTO,
    ParsedImportacaoDTO,
    ParsedImportacaoItemDTO,
    parse_di_xml,
    parse_duimp_payload,
)


DI_XML_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<ListaDeclaracoes>
  <declaracaoImportacao>
    <numeroDI>2601234567</numeroDI>
    <dataRegistro>20260415</dataRegistro>
    <localDesembaraco>PORTO DE SANTOS</localDesembaraco>
    <ufDesembaraco>SP</ufDesembaraco>
    <viaTransporte>MARITIMA</viaTransporte>
    <valorAFRMM>000000000125050</valorAFRMM>
    <freteTotalDolares>000000000240000</freteTotalDolares>
    <seguroTotalDolares>000000000018025</seguroTotalDolares>
    <condicaoVendaMoedaNegociadaCodigo>USD</condicaoVendaMoedaNegociadaCodigo>
    <taxaCambio>5.5000</taxaCambio>
    <adicao>
      <numeroAdicao>001</numeroAdicao>
      <dadosMercadoriaCodigoNcm>84713012</dadosMercadoriaCodigoNcm>
      <iiAliquotaAdValorem>01600</iiAliquotaAdValorem>
      <ipiAliquotaAdValorem>01500</ipiAliquotaAdValorem>
      <pisPasepAliquotaAdValorem>00210</pisPasepAliquotaAdValorem>
      <cofinsAliquotaAdValorem>00965</cofinsAliquotaAdValorem>
      <icmsAliquota>01800</icmsAliquota>
      <fornecedorCodigo>EXP-US-001</fornecedorCodigo>
      <fabricanteCodigo>FAB-CN-001</fabricanteCodigo>
      <dadosMercadoriaPesoLiquido>000000001500000</dadosMercadoriaPesoLiquido>
      <condicaoVendaMoedaNegociadaCodigo>USD</condicaoVendaMoedaNegociadaCodigo>
      <mercadoria>
        <numeroSequencialItem>01</numeroSequencialItem>
        <descricaoMercadoria>NOTEBOOK INDUSTRIAL RUGGED 14 POL</descricaoMercadoria>
        <quantidade>000000001000000</quantidade>
        <unidadeMedida>UN</unidadeMedida>
        <pesoLiquido>000000001000000</pesoLiquido>
        <valorUnitarioCondicaoVenda>0000000004500000000</valorUnitarioCondicaoVenda>
      </mercadoria>
      <mercadoria>
        <numeroSequencialItem>02</numeroSequencialItem>
        <descricaoMercadoria>FONTE DE ALIMENTACAO 24V</descricaoMercadoria>
        <quantidade>000000002000000</quantidade>
        <unidadeMedida>UN</unidadeMedida>
        <pesoLiquido>000000000500000</pesoLiquido>
        <valorUnitarioCondicaoVenda>0000000000355000000</valorUnitarioCondicaoVenda>
      </mercadoria>
    </adicao>
    <adicao>
      <numeroAdicao>002</numeroAdicao>
      <dadosMercadoriaCodigoNcm>85044090</dadosMercadoriaCodigoNcm>
      <iiAliquotaAdValorem>14.00</iiAliquotaAdValorem>
      <ipiAliquotaAdValorem>5.00</ipiAliquotaAdValorem>
      <pisPasepAliquotaAdValorem>2.10</pisPasepAliquotaAdValorem>
      <cofinsAliquotaAdValorem>9.65</cofinsAliquotaAdValorem>
      <icmsAliquota>17.00</icmsAliquota>
      <fornecedorCodigo>EXP-DE-002</fornecedorCodigo>
      <fabricanteCodigo>FAB-DE-002</fabricanteCodigo>
      <dadosMercadoriaPesoLiquido>8.25</dadosMercadoriaPesoLiquido>
      <condicaoVendaMoedaNegociadaCodigo>USD</condicaoVendaMoedaNegociadaCodigo>
      <mercadoria>
        <numeroSequencialItem>01</numeroSequencialItem>
        <descricaoMercadoria>INVERSOR DE FREQUENCIA 5KW</descricaoMercadoria>
        <quantidade>4.0000</quantidade>
        <unidadeMedida>PC</unidadeMedida>
        <pesoLiquido>8.2500</pesoLiquido>
        <valorUnitarioCondicaoVenda>320.50</valorUnitarioCondicaoVenda>
      </mercadoria>
    </adicao>
  </declaracaoImportacao>
</ListaDeclaracoes>
"""


DUIMP_JSON_SAMPLE = {
    "identificacao": {
        "numero": "26BR00001234567",
        "dataRegistro": "2026-04-18",
        "localDesembaraco": "AEROPORTO DE VIRACOPOS",
        "ufDesembaraco": "SP",
        "viaTransporte": "AEREA",
    },
    "moeda": "EUR",
    "taxaCambio": "6.1500",
    "valores": {
        "afrmm": "0.00",
        "frete": "850.00",
        "seguro": "45.50",
    },
    "itens": [
        {
            "numeroItem": 1,
            "nAdicao": 1,
            "produto": {
                "codigo": "SKU-IMPORT-01",
                "ncm": "90328989",
                "descricao": "CONTROLADOR LOGICO PROGRAMAVEL",
            },
            "mercadoria": {
                "quantidadeComercial": "5.0000",
                "unidadeComercial": "UN",
                "pesoLiquido": "3.7500",
                "valorUnitarioMoeda": "410.00",
            },
            "exportador": {"codigo": "EXP-IT-01"},
            "fabricante": {"codigo": "FAB-IT-01"},
            "tributos": [
                {"tipo": "II", "aliquota": "12.00"},
                {"tipo": "IPI", "aliquota": "0.00"},
                {"tipo": "PIS", "aliquota": "2.10"},
                {"tipo": "COFINS", "aliquota": "9.65"},
                {"tipo": "ICMS", "aliquota": "18.00"},
            ],
        },
        {
            "numeroItem": 2,
            "nAdicao": 1,
            "produto": {
                "codigo": "SKU-IMPORT-02",
                "ncm": "90328989",
                "descricao": "MODULO DE EXPANSAO DIGITAL",
            },
            "mercadoria": {
                "quantidadeComercial": "10.0000",
                "unidadeComercial": "UN",
                "pesoLiquido": "1.2500",
                "valorUnitarioMoeda": "95.50",
            },
            "exportador": {"codigo": "EXP-IT-01"},
            "fabricante": {"codigo": "FAB-IT-01"},
            "tributos": {
                "ii": "12.00",
                "ipi": "0.00",
                "pis": "2.10",
                "cofins": "9.65",
                "icms": "18.00",
            },
        },
    ],
}


DUIMP_XML_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<duimp>
  <identificacao>
    <numero>26BR00009998887</numero>
    <dataRegistro>2026-04-20</dataRegistro>
    <localDesembaraco>PORTO DE PARANAGUA</localDesembaraco>
    <ufDesembaraco>PR</ufDesembaraco>
    <viaTransporte>MARITIMA</viaTransporte>
  </identificacao>
  <moeda>USD</moeda>
  <taxaCambio>5.40</taxaCambio>
  <valores>
    <afrmm>320.00</afrmm>
    <frete>1100.00</frete>
    <seguro>75.00</seguro>
  </valores>
  <itens>
    <item>
      <numeroItem>1</numeroItem>
      <nAdicao>1</nAdicao>
      <ncm>73181500</ncm>
      <descricao>PARAFUSO ACO INOX M8</descricao>
      <quantidade>1000.0000</quantidade>
      <unidade>PC</unidade>
      <pesoLiquido>22.5000</pesoLiquido>
      <valorUnitarioMoeda>0.45</valorUnitarioMoeda>
      <codigoExportador>EXP-TW-09</codigoExportador>
      <codigoFabricante>FAB-TW-09</codigoFabricante>
      <tributos>
        <ii>16.00</ii>
        <ipi>5.00</ipi>
        <pis>2.10</pis>
        <cofins>9.65</cofins>
        <icms>18.00</icms>
      </tributos>
    </item>
  </itens>
</duimp>
"""


class TestImportacaoParser(unittest.TestCase):
    def test_parse_di_xml_with_two_adicoes_and_three_mercadorias(self):
        parsed = parse_di_xml(DI_XML_SAMPLE)

        self.assertIsInstance(parsed, ParsedImportacaoDTO)
        self.assertEqual(parsed.modalidade, "DI")
        self.assertEqual(parsed.numero_documento, "2601234567")
        self.assertEqual(parsed.data_registro, date(2026, 4, 15))
        self.assertEqual(parsed.local_desembaraco, "PORTO DE SANTOS")
        self.assertEqual(parsed.uf_desembaraco, "SP")
        self.assertEqual(parsed.via_transporte, "MARITIMA")
        self.assertEqual(parsed.moeda, "USD")
        self.assertEqual(parsed.taxa_cambio, Decimal("5.5000"))
        self.assertEqual(parsed.valor_afrmm, Decimal("1250.50"))
        self.assertEqual(parsed.frete_total, Decimal("2400.00"))
        self.assertEqual(parsed.seguro_total, Decimal("180.25"))

        self.assertEqual(len(parsed.adicoes), 2)
        ad1, ad2 = parsed.adicoes
        self.assertIsInstance(ad1, ParsedImportacaoAdicaoDTO)
        self.assertEqual(ad1.n_adicao, 1)
        self.assertEqual(ad1.ncm, "84713012")
        self.assertEqual(ad1.aliquota_ii, Decimal("16.00"))
        self.assertEqual(ad1.aliquota_ipi, Decimal("15.00"))
        self.assertEqual(ad1.aliquota_pis, Decimal("2.10"))
        self.assertEqual(ad1.aliquota_cofins, Decimal("9.65"))
        self.assertEqual(ad1.aliquota_icms, Decimal("18.00"))
        self.assertEqual(ad1.codigo_exportador, "EXP-US-001")
        self.assertEqual(ad1.codigo_fabricante, "FAB-CN-001")

        self.assertEqual(ad2.n_adicao, 2)
        self.assertEqual(ad2.ncm, "85044090")
        self.assertEqual(ad2.aliquota_ii, Decimal("14.00"))
        self.assertEqual(ad2.aliquota_ipi, Decimal("5.00"))
        self.assertEqual(ad2.codigo_exportador, "EXP-DE-002")
        self.assertEqual(ad2.codigo_fabricante, "FAB-DE-002")

        self.assertEqual(len(parsed.itens), 3)
        item1, item2, item3 = parsed.itens
        self.assertIsInstance(item1, ParsedImportacaoItemDTO)

        self.assertEqual(item1.nAdicao, 1)
        self.assertEqual(item1.nSeqAdic, 1)
        self.assertEqual(item1.ncm, "84713012")
        self.assertEqual(item1.descricao, "NOTEBOOK INDUSTRIAL RUGGED 14 POL")
        self.assertEqual(item1.quantidade, Decimal("10.00000"))
        self.assertEqual(item1.peso_liquido, Decimal("10.00000"))
        self.assertEqual(item1.valor_unitario_moeda, Decimal("450.0000000"))
        self.assertEqual(item1.ii, Decimal("16.00"))
        self.assertEqual(item1.ipi, Decimal("15.00"))
        self.assertEqual(item1.pis, Decimal("2.10"))
        self.assertEqual(item1.cofins, Decimal("9.65"))
        self.assertEqual(item1.icms, Decimal("18.00"))
        self.assertEqual(item1.codigo_exportador, "EXP-US-001")
        self.assertEqual(item1.codigo_fabricante, "FAB-CN-001")

        self.assertEqual(item2.nAdicao, 1)
        self.assertEqual(item2.nSeqAdic, 2)
        self.assertEqual(item2.quantidade, Decimal("20.00000"))
        self.assertEqual(item2.valor_unitario_moeda, Decimal("35.5000000"))

        self.assertEqual(item3.nAdicao, 2)
        self.assertEqual(item3.nSeqAdic, 1)
        self.assertEqual(item3.ncm, "85044090")
        self.assertEqual(item3.quantidade, Decimal("4.0000"))
        self.assertEqual(item3.peso_liquido, Decimal("8.2500"))
        self.assertEqual(item3.valor_unitario_moeda, Decimal("320.50"))
        self.assertEqual(item3.ii, Decimal("14.00"))
        self.assertEqual(item3.icms, Decimal("17.00"))
        self.assertEqual(item3.codigo_exportador, "EXP-DE-002")
        self.assertEqual(item3.codigo_fabricante, "FAB-DE-002")

    def test_parse_duimp_json_payload(self):
        raw = json.dumps(DUIMP_JSON_SAMPLE).encode("utf-8")
        parsed = parse_duimp_payload(raw, content_type="application/json")

        self.assertEqual(parsed.modalidade, "DUIMP")
        self.assertEqual(parsed.numero_documento, "26BR00001234567")
        self.assertEqual(parsed.data_registro, date(2026, 4, 18))
        self.assertEqual(parsed.local_desembaraco, "AEROPORTO DE VIRACOPOS")
        self.assertEqual(parsed.uf_desembaraco, "SP")
        self.assertEqual(parsed.via_transporte, "AEREA")
        self.assertEqual(parsed.moeda, "EUR")
        self.assertEqual(parsed.taxa_cambio, Decimal("6.1500"))
        self.assertEqual(parsed.frete_total, Decimal("850.00"))
        self.assertEqual(parsed.seguro_total, Decimal("45.50"))
        self.assertEqual(parsed.valor_afrmm, Decimal("0.00"))
        self.assertEqual(parsed.valor_fob_total, Decimal("3005.00"))
        self.assertEqual(parsed.valor_aduaneiro_total, Decimal("23988.075000"))

        self.assertEqual(len(parsed.itens), 2)
        i1, i2 = parsed.itens
        self.assertEqual(i1.nAdicao, 1)
        self.assertEqual(i1.nSeqAdic, 1)
        self.assertEqual(i1.ncm, "90328989")
        self.assertEqual(i1.descricao, "CONTROLADOR LOGICO PROGRAMAVEL")
        self.assertEqual(i1.quantidade, Decimal("5.0000"))
        self.assertEqual(i1.peso_liquido, Decimal("3.7500"))
        self.assertEqual(i1.valor_unitario_moeda, Decimal("410.00"))
        self.assertEqual(i1.ii, Decimal("12.00"))
        self.assertEqual(i1.ipi, Decimal("0.00"))
        self.assertEqual(i1.pis, Decimal("2.10"))
        self.assertEqual(i1.cofins, Decimal("9.65"))
        self.assertEqual(i1.icms, Decimal("18.00"))
        self.assertEqual(i1.codigo_exportador, "EXP-IT-01")
        self.assertEqual(i1.codigo_fabricante, "FAB-IT-01")

        self.assertEqual(i2.nSeqAdic, 2)
        self.assertEqual(i2.valor_unitario_moeda, Decimal("95.50"))
        self.assertEqual(i2.ii, Decimal("12.00"))

    def test_parse_duimp_xml_payload(self):
        parsed = parse_duimp_payload(DUIMP_XML_SAMPLE, content_type="application/xml")

        self.assertEqual(parsed.modalidade, "DUIMP")
        self.assertEqual(parsed.numero_documento, "26BR00009998887")
        self.assertEqual(parsed.data_registro, date(2026, 4, 20))
        self.assertEqual(parsed.local_desembaraco, "PORTO DE PARANAGUA")
        self.assertEqual(parsed.uf_desembaraco, "PR")
        self.assertEqual(parsed.valor_afrmm, Decimal("320.00"))
        self.assertEqual(parsed.frete_total, Decimal("1100.00"))
        self.assertEqual(parsed.seguro_total, Decimal("75.00"))
        self.assertEqual(parsed.valor_fob_total, Decimal("450.00"))
        self.assertEqual(parsed.valor_aduaneiro_total, Decimal("8775.00"))
        self.assertEqual(len(parsed.itens), 1)
        self.assertEqual(parsed.itens[0].ncm, "73181500")
        self.assertEqual(parsed.itens[0].quantidade, Decimal("1000.0000"))
        self.assertEqual(parsed.itens[0].valor_unitario_moeda, Decimal("0.45"))

    def test_invalid_or_corrupted_payloads_raise_descriptive_value_error(self):
        with self.assertRaises(ValueError) as ctx_corrupt:
            parse_di_xml(b"<declaracaoImportacao><numeroDI>123")
        self.assertIn("XML", str(ctx_corrupt.exception))

        with self.assertRaises(ValueError) as ctx_empty:
            parse_di_xml(b"   ")
        self.assertTrue(len(str(ctx_empty.exception)) > 10)

        with self.assertRaises(ValueError) as ctx_wrong_root:
            parse_di_xml(b"<outroRoot><campo>1</campo></outroRoot>")
        self.assertIn("declaracaoImportacao", str(ctx_wrong_root.exception))

        with self.assertRaises(ValueError) as ctx_bad_json:
            parse_duimp_payload(b"{invalid json", content_type="application/json")
        self.assertIn("DUIMP", str(ctx_bad_json.exception))

    def test_xxe_entities_are_not_resolved(self):
        xxe_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE foo [
  <!ENTITY xxe SYSTEM "file:///C:/Windows/win.ini">
]>
<declaracaoImportacao>
  <numeroDI>2600000001</numeroDI>
  <localDesembaraco>&xxe;</localDesembaraco>
  <adicao>
    <numeroAdicao>1</numeroAdicao>
    <dadosMercadoriaCodigoNcm>84713012</dadosMercadoriaCodigoNcm>
    <mercadoria>
      <numeroSequencialItem>1</numeroSequencialItem>
      <descricaoMercadoria>ITEM &xxe;</descricaoMercadoria>
      <quantidade>1</quantidade>
      <valorUnitarioCondicaoVenda>10.00</valorUnitarioCondicaoVenda>
    </mercadoria>
  </adicao>
</declaracaoImportacao>
"""
        parsed = parse_di_xml(xxe_xml)
        self.assertNotIn("extensions", parsed.local_desembaraco or "")
        self.assertNotIn("[fonts]", parsed.local_desembaraco or "")
        self.assertNotIn("[fonts]", parsed.itens[0].descricao)
