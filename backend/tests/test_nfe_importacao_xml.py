import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch

from lxml import etree

from app.core.db import models
from app.core.db.models import (
    CadastroIndicadorIEEnum,
    EmpresaCRTEnum,
    PedidoSituacaoEnum,
    RegraTipoOperacaoEnum,
)
from app.core.service.nfe_service import NFeService


NFE_NS = "http://www.portalfiscal.inf.br/nfe"
NS = {"ns": NFE_NS}


def _make_mock_empresa():
    emp = MagicMock(spec=models.Empresa)
    emp.id = 1
    emp.razao = "TALATTO IMPORTADORA LTDA"
    emp.fantasia = "TALATTO"
    emp.cnpj = "47515765000128"
    emp.inscricao_estadual = "9098765432"
    emp.inscricao_municipal = ""
    emp.cnae = "4751201"
    emp.crt = EmpresaCRTEnum.lucro_real
    emp.logradouro = "RUA XV DE NOVEMBRO"
    emp.numero = "100"
    emp.bairro = "CENTRO"
    emp.cidade = "CURITIBA"
    emp.cidade_ibge = "4106902"
    emp.estado = "PR"
    emp.cep = "80020310"
    emp.telefone = "4133334444"
    emp.nfe_serie = 1
    emp.nfe_numero_sequencial = 100
    emp.ambiente_sefaz = MagicMock(value=2)
    emp.certificado_senha = "secret"
    return emp


def _make_mock_cliente_ex():
    cli = MagicMock(spec=models.Cadastro)
    cli.id = 10
    cli.id_sequencial = 10
    cli.nome_razao = "SHENZHEN TECH CO LTD"
    cli.cpf_cnpj = None
    cli.id_estrangeiro = "CN9988776655"
    cli.inscricao_estadual = None
    cli.indicador_ie = CadastroIndicadorIEEnum.nao_contribuinte
    cli.logradouro = "NANSHAN HIGH TECH PARK"
    cli.numero = "88"
    cli.complemento = "BLDG A"
    cli.bairro = "NANSHAN"
    cli.cidade = "SHENZHEN"
    cli.estado = "EX"
    cli.cep = None
    cli.codigo_pais = "1600"
    cli.pais = "CHINA, REPUBLICA POPULAR"
    cli.telefone = ""
    cli.celular = ""
    cli.email = "export@shenzhentech.cn"
    return cli


def _make_mock_produto():
    prod = MagicMock(spec=models.Produto)
    prod.id = 55
    prod.id_sequencial = 55
    prod.sku = "IMP-001"
    prod.descricao = "SENSOR INDUSTRIAL IMPORTADO"
    prod.ncm = "90318099"
    prod.gtin = None
    prod.unidade = MagicMock(value="UN")
    prod.origem = MagicMock(value="estrangeira_import_direta")
    prod.ipi_aliquota = Decimal("10.00")
    return prod


def _make_mock_processo_importacao():
    proc = MagicMock(spec=models.ProcessoImportacao)
    proc.id = 7
    proc.id_empresa = 1
    proc.id_pedido_nfe = 500
    proc.numero_processo = "IMP-2026-007"
    proc.numero_di = "2601234567"
    proc.data_registro = date(2026, 11, 10)
    proc.local_desembaraco = "PORTO DE PARANAGUA"
    proc.uf_desembaraco = "PR"
    proc.data_desembaraco = date(2026, 11, 15)
    proc.via_transporte = "1"
    proc.valor_afrmm = Decimal("150.00")
    proc.tipo_intermedio = "1"
    proc.cnpj_terceiro = None
    proc.uf_terceiro = None
    proc.codigo_exportador = "EXP-SHENZHEN-01"
    proc.taxa_cambio = Decimal("5.500000")
    proc.valor_frete_intl = Decimal("500.00")
    proc.valor_seguro_intl = Decimal("50.00")
    proc.valor_siscomex = Decimal("200.00")
    proc.valor_capatazia = Decimal("100.00")
    proc.valor_despachante = Decimal("0.00")
    proc.outras_despesas_aduaneiras = Decimal("0.00")
    proc.total_ii = Decimal("1400.00")
    proc.total_ipi = Decimal("1140.00")
    proc.total_pis = Decimal("210.00")
    proc.total_cofins = Decimal("965.00")
    proc.total_icms = Decimal("2500.00")
    proc.total_outros_nfe = Decimal("300.00")

    item_proc = MagicMock(spec=models.ProcessoImportacaoItem)
    item_proc.id_produto = 55
    item_proc.n_adicao = 1
    item_proc.n_seq_adic = 1
    item_proc.codigo_fabricante = "FAB-SZ-01"
    item_proc.cfop = "3102"
    item_proc.bc_ii = Decimal("10000.00")
    item_proc.valor_ii = Decimal("1400.00")
    item_proc.valor_iof = Decimal("0.00")
    item_proc.rateio_despesas_aduaneiras = Decimal("300.00")
    item_proc.bc_ipi = Decimal("11400.00")
    item_proc.valor_ipi = Decimal("1140.00")
    item_proc.bc_pis = Decimal("10000.00")
    item_proc.valor_pis = Decimal("210.00")
    item_proc.bc_cofins = Decimal("10000.00")
    item_proc.valor_cofins = Decimal("965.00")
    item_proc.bc_icms = Decimal("13800.00")
    item_proc.valor_icms = Decimal("2484.00")
    item_proc.numero_drawback = None
    proc.itens = [item_proc]
    return proc


class TestNFeImportacaoXML(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.service = NFeService.__new__(NFeService)
        self.service.db = self.db
        self.service.id_empresa = 1
        self.service.empresa = _make_mock_empresa()
        self.service._get_certificado_path = MagicMock(return_value="fake_cert.pfx")
        self.service._gerar_danfe = MagicMock(return_value="FAKE_PDF_B64")
        self.service._encontrar_regra_tributaria = MagicMock(return_value=None)
        self.service._executar_integracoes_faturamento = MagicMock(
            return_value=({"success": True}, {"success": True}, {"success": True})
        )

    def _build_pedido(self, cliente, processo):
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 500
        pedido.id_sequencial = 500
        pedido.id_empresa = 1
        pedido.cliente = cliente
        pedido.transportadora = None
        pedido.tipo_operacao = RegraTipoOperacaoEnum.importacao
        pedido.natureza_operacao = 0
        pedido.situacao = PedidoSituacaoEnum.faturamento
        pedido.status_sefaz = None
        pedido.xml_autorizado = None
        pedido.pdf_danfe = None
        pedido.chave_nfe_referencia = None
        pedido.observacoes_nf = ""
        pedido.modalidade_frete = MagicMock(value="9")
        pedido.indicador_presenca = MagicMock(value=0)
        pedido.pagamento = None
        pedido.pagamentos = None
        pedido.pagamento_descricao = None
        pedido.valor_frete = Decimal("0.00")
        pedido.desconto = Decimal("0.00")
        pedido.total = Decimal("10000.00")
        pedido.total_desconto = Decimal("0.00")
        pedido.volumes_quantidade = 1
        pedido.volumes_especie = "CAIXA"
        pedido.volumes_marca = "TALATTO"
        pedido.volumes_numeracao = "1"
        pedido.volumes_peso_liquido = Decimal("50.000")
        pedido.volumes_peso_bruto = Decimal("55.000")
        pedido.endereco_logradouro = None
        pedido.endereco_numero = None
        pedido.endereco_complemento = None
        pedido.endereco_bairro = None
        pedido.endereco_cidade = None
        pedido.endereco_estado = None
        pedido.endereco_cep = None
        pedido.veiculo_placa = None
        pedido.veiculo_uf = None
        pedido.veiculo_antt = None
        pedido.itens = [
            {
                "id_produto": 55,
                "sku": "IMP-001",
                "quantidade": Decimal("10.0000"),
                "valor_unitario": Decimal("1000.0000"),
                "cfop": "3102",
                "ipi_aliquota": Decimal("10.00"),
            }
        ]
        pedido.processo_importacao = processo
        return pedido

    def test_emitir_nfe_importacao_xml_structure_and_no_integrations(self):
        """End-to-end XML generation for import entry NF-e (mocking only cert/SEFAZ)."""
        cliente = _make_mock_cliente_ex()
        produto = _make_mock_produto()
        processo = _make_mock_processo_importacao()
        pedido = self._build_pedido(cliente, processo)

        def query_side_effect(model_cls):
            q = MagicMock()
            if model_cls is models.Pedido:
                q.filter.return_value.first.return_value = pedido
            elif model_cls is models.Produto:
                q.filter.return_value.first.return_value = produto
            elif model_cls is models.ProcessoImportacao:
                q.filter.return_value.first.return_value = processo
            else:
                q.filter.return_value.first.return_value = None
            return q

        self.db.query.side_effect = query_side_effect

        sefaz_resp_xml = etree.fromstring(
            f"""
            <retEnviNFe xmlns="{NFE_NS}">
                <cStat>100</cStat>
                <xMotivo>Autorizado o uso da NF-e</xMotivo>
                <protNFe versao="4.00">
                    <infProt>
                        <chNFe>41261147515765000128550010000001001123456789</chNFe>
                        <nProt>141260000000001</nProt>
                        <dhRecbto>2026-11-23T12:00:00-03:00</dhRecbto>
                        <cStat>100</cStat>
                        <xMotivo>Autorizado o uso da NF-e</xMotivo>
                    </infProt>
                </protNFe>
            </retEnviNFe>
            """.encode("utf-8")
        )

        def _fake_assinar(root):
            ds_ns = "http://www.w3.org/2000/09/xmldsig#"
            ref_id = ""
            for child in root:
                if isinstance(child.tag, str) and child.get("Id"):
                    ref_id = f"#{child.get('Id')}"
                    break
            sig = etree.SubElement(root, f"{{{ds_ns}}}Signature", nsmap={"ds": ds_ns})
            si = etree.SubElement(sig, f"{{{ds_ns}}}SignedInfo")
            etree.SubElement(si, f"{{{ds_ns}}}CanonicalizationMethod", Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315")
            etree.SubElement(si, f"{{{ds_ns}}}SignatureMethod", Algorithm="http://www.w3.org/2000/09/xmldsig#rsa-sha1")
            ref = etree.SubElement(si, f"{{{ds_ns}}}Reference", URI=ref_id or "#NFe0")
            trs = etree.SubElement(ref, f"{{{ds_ns}}}Transforms")
            etree.SubElement(trs, f"{{{ds_ns}}}Transform", Algorithm="http://www.w3.org/2000/09/xmldsig#enveloped-signature")
            etree.SubElement(trs, f"{{{ds_ns}}}Transform", Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315")
            etree.SubElement(ref, f"{{{ds_ns}}}DigestMethod", Algorithm="http://www.w3.org/2000/09/xmldsig#sha1")
            etree.SubElement(ref, f"{{{ds_ns}}}DigestValue").text = "2jmj7l5rSw0yVb/vlWAYkK/YBwk="
            etree.SubElement(sig, f"{{{ds_ns}}}SignatureValue").text = "SGVsbG8gd29ybGQ="
            ki = etree.SubElement(sig, f"{{{ds_ns}}}KeyInfo")
            x509 = etree.SubElement(ki, f"{{{ds_ns}}}X509Data")
            etree.SubElement(x509, f"{{{ds_ns}}}X509Certificate").text = "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA"
            return root

        with patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
             patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls:
            mock_assina_cls.return_value.assinar.side_effect = _fake_assinar
            mock_sefaz_cls.return_value.autorizacao.return_value = (0, sefaz_resp_xml)

            res = self.service.emitir_nfe(500)

        self.assertTrue(res["success"])
        self.assertIsNone(res["meli"])
        self.assertIsNone(res["intelipost"])
        self.assertIsNone(res["email"])
        self.service._executar_integracoes_faturamento.assert_not_called()
        self.assertNotEqual(pedido.situacao, PedidoSituacaoEnum.expedicao)

        root = etree.fromstring(res["xml"].encode("utf-8"))

        # 1. ide: tpNF=0, idDest=3
        self.assertEqual(root.xpath("//ns:ide/ns:tpNF/text()", namespaces=NS)[0], "0")
        self.assertEqual(root.xpath("//ns:ide/ns:idDest/text()", namespaces=NS)[0], "3")

        # 2. dest: idEstrangeiro, enderDest/UF=EX, cPais, xPais; no CPF/CNPJ/CEP
        self.assertEqual(root.xpath("//ns:dest/ns:idEstrangeiro/text()", namespaces=NS)[0], "CN9988776655")
        self.assertEqual(root.xpath("count(//ns:dest/ns:CPF)", namespaces=NS), 0.0)
        self.assertEqual(root.xpath("count(//ns:dest/ns:CNPJ)", namespaces=NS), 0.0)
        self.assertEqual(root.xpath("count(//ns:dest/ns:enderDest/ns:CEP)", namespaces=NS), 0.0)
        self.assertEqual(root.xpath("//ns:dest/ns:enderDest/ns:UF/text()", namespaces=NS)[0], "EX")
        self.assertEqual(root.xpath("//ns:dest/ns:enderDest/ns:cPais/text()", namespaces=NS)[0], "1600")
        self.assertTrue(root.xpath("//ns:dest/ns:enderDest/ns:xPais/text()", namespaces=NS))

        # 3. prod: CFOP 3102 & DI/adi in XSD order (after indTot)
        prod_el = root.xpath("//ns:det/ns:prod", namespaces=NS)[0]
        self.assertEqual(prod_el.find("ns:CFOP", namespaces=NS).text, "3102")
        prod_tags = [etree.QName(c).localname for c in prod_el]
        self.assertIn("DI", prod_tags)
        self.assertGreater(prod_tags.index("DI"), prod_tags.index("indTot"))

        di_el = prod_el.find("ns:DI", namespaces=NS)
        di_tags = [etree.QName(c).localname for c in di_el]
        self.assertEqual(
            di_tags,
            ["nDI", "dDI", "xLocDesemb", "UFDesemb", "dDesemb", "tpViaTransp", "vAFRMM", "tpIntermedio", "cExportador", "adi"],
        )
        self.assertEqual(di_el.find("ns:nDI", namespaces=NS).text, "2601234567")
        adi_el = di_el.find("ns:adi", namespaces=NS)
        self.assertEqual(adi_el.find("ns:nAdicao", namespaces=NS).text, "1")
        self.assertEqual(adi_el.find("ns:nSeqAdic", namespaces=NS).text, "1")
        self.assertEqual(adi_el.find("ns:cFabricante", namespaces=NS).text, "FAB-SZ-01")

        # 4. imposto: II between IPI and PIS
        imp_el = root.xpath("//ns:det/ns:imposto", namespaces=NS)[0]
        imp_tags = [etree.QName(c).localname for c in imp_el]
        self.assertIn("II", imp_tags)
        self.assertIn("PIS", imp_tags)
        if "IPI" in imp_tags:
            self.assertGreater(imp_tags.index("II"), imp_tags.index("IPI"))
        self.assertLess(imp_tags.index("II"), imp_tags.index("PIS"))

        ii_el = imp_el.find("ns:II", namespaces=NS)
        self.assertEqual(ii_el.find("ns:vBC", namespaces=NS).text, "10000.00")
        self.assertEqual(ii_el.find("ns:vDespAdu", namespaces=NS).text, "300.00")
        self.assertEqual(ii_el.find("ns:vII", namespaces=NS).text, "1400.00")
        self.assertEqual(ii_el.find("ns:vIOF", namespaces=NS).text, "0.00")

        # 5. ICMSTot: vII present and vNF matches exact SEFAZ equation (no Rejection 610)
        icms_tot = root.xpath("//ns:total/ns:ICMSTot", namespaces=NS)[0]
        def _val(tag):
            node = icms_tot.find(f"ns:{tag}", namespaces=NS)
            return Decimal(node.text) if node is not None and node.text else Decimal("0.00")

        self.assertEqual(_val("vII"), Decimal("1400.00"))
        expected_vnf = (
            _val("vProd")
            - _val("vDesc")
            - _val("vICMSDeson")
            + _val("vST")
            + _val("vFCPST")
            + _val("vFrete")
            + _val("vSeg")
            + _val("vOutro")
            + _val("vII")
            + _val("vIPI")
        )
        self.assertEqual(_val("vNF"), expected_vnf)

        # 6. infCpl contains DI summary
        inf_cpl = root.xpath("//ns:infAdic/ns:infCpl/text()", namespaces=NS)
        self.assertTrue(inf_cpl and "2601234567" in inf_cpl[0])

    def test_already_authorized_importacao_skips_integrations_and_expedicao(self):
        """Even if cStat=100 already exists, importacao must never call integrations or move to expedicao."""
        cliente = _make_mock_cliente_ex()
        processo = _make_mock_processo_importacao()
        pedido = self._build_pedido(cliente, processo)
        pedido.status_sefaz = "100 - Autorizado"
        pedido.xml_autorizado = "<nfeProc/>"
        pedido.chave_acesso = "41261147515765000128550010000001001123456789"
        pedido.situacao = PedidoSituacaoEnum.faturamento

        self.db.query.return_value.filter.return_value.first.return_value = pedido

        res = self.service.emitir_nfe(500)

        self.assertTrue(res["success"])
        self.assertIsNone(res["meli"])
        self.assertIsNone(res["intelipost"])
        self.assertIsNone(res["email"])
        self.service._executar_integracoes_faturamento.assert_not_called()
        self.assertEqual(pedido.situacao, PedidoSituacaoEnum.faturamento)

    def test_helpers_inject_di_ii_and_reconcile_icmstot(self):
        """Unit test for _inject_di_tags, _inject_ii_tags, and _reconcile_icmstot_importacao."""
        xml_template = f"""
        <NFe xmlns="{NFE_NS}">
            <infNFe versao="4.00" Id="NFe123">
                <det nItem="1">
                    <prod>
                        <cProd>IMP-001</cProd>
                        <indTot>1</indTot>
                        <xPed>PED-1</xPed>
                    </prod>
                    <imposto>
                        <ICMS><ICMS00><vICMS>180.00</vICMS></ICMS00></ICMS>
                        <IPI><IPITrib><vIPI>100.00</vIPI></IPITrib></IPI>
                        <PIS><PISNT><CST>07</CST></PISNT></PIS>
                        <COFINS><COFINSNT><CST>07</CST></COFINSNT></COFINS>
                    </imposto>
                </det>
                <total>
                    <ICMSTot>
                        <vBC>1000.00</vBC>
                        <vICMS>180.00</vICMS>
                        <vICMSDeson>0.00</vICMSDeson>
                        <vFCP>0.00</vFCP>
                        <vBCST>0.00</vBCST>
                        <vST>0.00</vST>
                        <vFCPST>0.00</vFCPST>
                        <vFCPSTRet>0.00</vFCPSTRet>
                        <vProd>1000.00</vProd>
                        <vFrete>0.00</vFrete>
                        <vSeg>0.00</vSeg>
                        <vDesc>0.00</vDesc>
                        <vIPI>100.00</vIPI>
                        <vIPIDevol>0.00</vIPIDevol>
                        <vPIS>21.00</vPIS>
                        <vCOFINS>96.50</vCOFINS>
                        <vOutro>50.00</vOutro>
                        <vNF>1150.00</vNF>
                    </ICMSTot>
                </total>
            </infNFe>
        </NFe>
        """
        root = etree.fromstring(xml_template.encode("utf-8"))
        di_data = {
            1: {
                "nDI": "2601234567",
                "dDI": "2026-11-10",
                "xLocDesemb": "PARANAGUA",
                "UFDesemb": "PR",
                "dDesemb": "2026-11-15",
                "tpViaTransp": "1",
                "vAFRMM": Decimal("25.00"),
                "tpIntermedio": "1",
                "cExportador": "EXP-01",
                "adicoes": [
                    {"nAdicao": 1, "nSeqAdic": 1, "cFabricante": "FAB-01"}
                ],
            }
        }
        ii_data = {
            1: {
                "vBC": Decimal("1000.00"),
                "vDespAdu": Decimal("50.00"),
                "vII": Decimal("140.00"),
                "vIOF": Decimal("0.00"),
            }
        }
        self.service._inject_di_tags(root, di_data)
        self.service._inject_ii_tags(root, ii_data)
        self.service._reconcile_icmstot_importacao(root, total_ii=Decimal("140.00"))

        prod_tags = [etree.QName(c).localname for c in root.xpath("//ns:prod", namespaces=NS)[0]]
        self.assertEqual(prod_tags, ["cProd", "indTot", "DI", "xPed"])

        imp_tags = [etree.QName(c).localname for c in root.xpath("//ns:imposto", namespaces=NS)[0]]
        self.assertEqual(imp_tags, ["ICMS", "IPI", "II", "PIS", "COFINS"])

        icms_tot = root.xpath("//ns:ICMSTot", namespaces=NS)[0]
        tot_tags = [etree.QName(c).localname for c in icms_tot]
        self.assertLess(tot_tags.index("vDesc"), tot_tags.index("vII"))
        self.assertLess(tot_tags.index("vII"), tot_tags.index("vIPI"))
        self.assertEqual(icms_tot.find("ns:vII", namespaces=NS).text, "140.00")
        # 1000 + 140 + 100 + 50 = 1290.00
        self.assertEqual(icms_tot.find("ns:vNF", namespaces=NS).text, "1290.00")


if __name__ == "__main__":
    unittest.main()
