import base64
import hashlib
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from lxml import etree
from pynfe.entidades.fonte_dados import _fonte_dados

from app.core.db import models
from app.core.db.models import (
    CadastroIndicadorIEEnum,
    EmpresaCRTEnum,
    PedidoSituacaoEnum,
    RegraTipoOperacaoEnum,
)
from app.core.service.nfe_service import NFeService
from app.fiscal.xsd_validator import validate_signed

NFE_NS = "http://www.portalfiscal.inf.br/nfe"
DS_NS = "http://www.w3.org/2000/09/xmldsig#"
NS = {"ns": NFE_NS}

CHAVE_SAMPLE = "41261260276408000112550020000011521999999990"


def _attach_stub_signature(root: etree._Element) -> etree._Element:
    """Attach a minimal structurally valid <ds:Signature> stub for mocked AssinaturaA1 tests."""
    ref_id = ""
    for child in root:
        if isinstance(child.tag, str) and child.get("Id"):
            ref_id = f"#{child.get('Id')}"
            break
    sig = etree.SubElement(root, f"{{{DS_NS}}}Signature", nsmap={"ds": DS_NS})
    signed_info = etree.SubElement(sig, f"{{{DS_NS}}}SignedInfo")
    etree.SubElement(
        signed_info,
        f"{{{DS_NS}}}CanonicalizationMethod",
        Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315",
    )
    etree.SubElement(
        signed_info,
        f"{{{DS_NS}}}SignatureMethod",
        Algorithm="http://www.w3.org/2000/09/xmldsig#rsa-sha1",
    )
    ref = etree.SubElement(signed_info, f"{{{DS_NS}}}Reference", URI=ref_id or "#NFe0")
    transforms = etree.SubElement(ref, f"{{{DS_NS}}}Transforms")
    etree.SubElement(
        transforms,
        f"{{{DS_NS}}}Transform",
        Algorithm="http://www.w3.org/2000/09/xmldsig#enveloped-signature",
    )
    etree.SubElement(
        transforms,
        f"{{{DS_NS}}}Transform",
        Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315",
    )
    etree.SubElement(
        ref,
        f"{{{DS_NS}}}DigestMethod",
        Algorithm="http://www.w3.org/2000/09/xmldsig#sha1",
    )
    etree.SubElement(ref, f"{{{DS_NS}}}DigestValue").text = "2jmj7l5rSw0yVb/vlWAYkK/YBwk="
    etree.SubElement(sig, f"{{{DS_NS}}}SignatureValue").text = "SGVsbG8gd29ybGQ="
    key_info = etree.SubElement(sig, f"{{{DS_NS}}}KeyInfo")
    x509_data = etree.SubElement(key_info, f"{{{DS_NS}}}X509Data")
    etree.SubElement(x509_data, f"{{{DS_NS}}}X509Certificate").text = "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA"
    return root


def _make_empresa(cnpj="60276408000112", ambiente=1):
    emp = MagicMock(spec=models.Empresa)
    emp.id = 3
    emp.id_sequencial = 3
    emp.razao = "TALATTO EMPRESA 3 LTDA"
    emp.fantasia = "TALATTO 3"
    emp.cnpj = cnpj
    emp.inscricao_estadual = "9098765432"
    emp.inscricao_municipal = ""
    emp.cnae = "4751201"
    emp.crt = EmpresaCRTEnum.simples_nacional
    emp.logradouro = "RUA XV DE NOVEMBRO"
    emp.numero = "100"
    emp.bairro = "CENTRO"
    emp.cidade = "CURITIBA"
    emp.cidade_ibge = "4106902"
    emp.estado = "PR"
    emp.cep = "80020310"
    emp.telefone = "4133334444"
    emp.nfe_serie = 2
    emp.nfe_numero_sequencial = 1152
    emp.ambiente_sefaz = MagicMock(value=ambiente)
    emp.certificado_arquivo = b"fake-cert"
    emp.certificado_senha = "secret"
    return emp


def _make_cliente(email="cliente@teste.com", cpf_cnpj="12345678000195"):
    cli = MagicMock(spec=models.Cadastro)
    cli.id = 10
    cli.id_sequencial = 10
    cli.nome_razao = "CLIENTE TESTE LTDA"
    cli.cpf_cnpj = cpf_cnpj
    cli.id_estrangeiro = None
    cli.inscricao_estadual = "9098765432"
    cli.indicador_ie = CadastroIndicadorIEEnum.contribuinte_icms
    cli.logradouro = "RUA TESTE"
    cli.numero = "10"
    cli.complemento = ""
    cli.bairro = "CENTRO"
    cli.cidade = "CURITIBA"
    cli.estado = "PR"
    cli.cep = "80020310"
    cli.codigo_pais = "1058"
    cli.pais = "BRASIL"
    cli.telefone = "4133334444"
    cli.celular = ""
    cli.email = email
    return cli


def _make_produto(gtin=None):
    prod = MagicMock(spec=models.Produto)
    prod.id = 55
    prod.id_sequencial = 55
    prod.sku = "SKU-01"
    prod.descricao = "PRODUTO TESTE"
    prod.ncm = "84818099"
    prod.gtin = gtin
    prod.peso = Decimal("1.000")
    prod.unidade = MagicMock(value="UN")
    prod.origem = MagicMock(value="nacional")
    prod.ipi_aliquota = Decimal("0.00")
    return prod


def _make_pedido(cliente, pedido_id=1170):
    pedido = MagicMock(spec=models.Pedido)
    pedido.id = pedido_id
    pedido.id_sequencial = pedido_id
    pedido.id_empresa = 3
    pedido.cliente = cliente
    pedido.transportadora = None
    pedido.status_sefaz = None
    pedido.xml_autorizado = None
    pedido.pdf_danfe = None
    pedido.chave_acesso = CHAVE_SAMPLE
    pedido.protocolo_autorizacao = "141260000000001"
    pedido.numero_nf = "1152"
    pedido.observacao = None
    pedido.observacoes_nf = ""
    pedido.volumes_quantidade = 1
    pedido.volumes_especie = "CAIXA"
    pedido.volumes_marca = "TALATTO"
    pedido.volumes_numeracao = "1"
    pedido.volumes_peso_bruto = Decimal("1.000")
    pedido.volumes_peso_liquido = Decimal("1.000")
    pedido.modalidade_frete = MagicMock(value="9")
    pedido.tipo_operacao = RegraTipoOperacaoEnum.venda_mercadoria
    pedido.natureza_operacao = 1
    pedido.indicador_presenca = MagicMock(value=2)
    pedido.situacao = PedidoSituacaoEnum.faturamento
    pedido.total = Decimal("100.00")
    pedido.total_desconto = Decimal("0.00")
    pedido.desconto = Decimal("0.00")
    pedido.valor_frete = Decimal("0.00")
    pedido.pagamento = None
    pedido.pagamentos = None
    pedido.pagamento_descricao = None
    pedido.endereco_estado = None
    pedido.endereco_cidade = None
    pedido.endereco_logradouro = None
    pedido.endereco_numero = None
    pedido.endereco_complemento = None
    pedido.endereco_bairro = None
    pedido.endereco_cep = None
    pedido.chave_nfe_referencia = None
    pedido.veiculo_placa = None
    pedido.veiculo_uf = None
    pedido.veiculo_antt = None
    pedido.meli_order_id = None
    pedido.meli_pack_id = None
    pedido.meli_shipment_id = None
    pedido.shopee_order_sn = None
    pedido.tiktok_order_id = None
    pedido.origem_venda = "Balcão"
    pedido.processo_importacao = None
    pedido.itens = [
        {
            "id_produto": 55,
            "sku": "SKU-01",
            "descricao": "PRODUTO TESTE",
            "ncm": "84818099",
            "cfop": "5102",
            "quantidade": Decimal("1"),
            "valor_unitario": Decimal("100.00"),
            "valor_total": Decimal("100.00"),
        }
    ]
    return pedido


class TestNFeSchemaIntegration(unittest.TestCase):
    def setUp(self):
        _fonte_dados.limpar_dados()

    def tearDown(self):
        _fonte_dados.limpar_dados()

    def _build_service(self, emp, pedido, produto):
        db = MagicMock()

        def query_side_effect(model_cls):
            q = MagicMock()
            if model_cls is models.Empresa:
                q.with_for_update.return_value.populate_existing.return_value.filter.return_value.first.return_value = emp
                q.filter.return_value.first.return_value = emp
            elif model_cls is models.Pedido:
                q.filter.return_value.first.return_value = pedido
                q.filter.return_value.all.return_value = []
            elif model_cls is models.Produto:
                q.filter.return_value.first.return_value = produto
            else:
                q.filter.return_value.first.return_value = None
                q.filter.return_value.all.return_value = []
            return q

        db.query.side_effect = query_side_effect
        service = NFeService(db, id_empresa=3)
        service.empresa = emp
        service._get_certificado_path = MagicMock(return_value="C:/tmp/fake_cert.pfx")
        service._gerar_danfe = MagicMock(return_value="PDF_B64")
        service._executar_integracoes_faturamento = MagicMock(return_value=(None, None, None))
        service._resolver_proximo_numero_nfe = MagicMock(return_value=1152)
        return service, db

    def test_emitir_nfe_sanitizes_dirty_inputs_and_passes_official_xsd(self):
        emp = _make_empresa(ambiente=1)
        emp.razao = "  Empresa\r\nEmitente\t\xa0🔥  " + ("A" * 55)
        emp.fantasia = "  Fantasia\u2013Teste  " + ("F" * 55)
        emp.logradouro = "  Rua\r\nXV de Novembro\xa0  " + ("L" * 55)
        emp.bairro = "  Centro\t  " + ("B" * 55)
        emp.cidade = "  Curitiba  "

        cli = _make_cliente(email="  cliente@teste.com  ")
        cli.nome_razao = "  Jose\u0301\r\nda\tSilva\xa0😀  " + ("X" * 55)
        cli.logradouro = "  Avenida\r\nPaulista\xa0" + ("Y" * 55)
        cli.bairro = "  Bela\tVista  " + ("Z" * 55)
        cli.cidade = "  Sa\u0303o Paulo  "
        cli.estado = "SP"

        produto = _make_produto(gtin=None)
        produto.sku = "  SKU\r\n01\xa0" + ("S" * 60)
        produto.descricao = "  Produto\r\ncom\t\xa0acento e\u0301 emoji 🎉 " + ("P" * 120)

        pedido = _make_pedido(cli)
        pedido.status_sefaz = None
        pedido.xml_autorizado = None
        pedido.chave_acesso = None
        pedido.observacoes_nf = "  Linha 1\r\nLinha 2\t🚀  " + ("O" * 5050)
        pedido.itens = [
            {
                "id_produto": 55,
                "sku": produto.sku,
                "quantidade": Decimal("1.234567"),
                "valor_unitario": Decimal("100.00"),
            }
        ]

        service, _ = self._build_service(emp, pedido, produto)

        resp_100 = etree.fromstring(
            f'<retEnviNFe xmlns="{NFE_NS}">'
            "  <cStat>100</cStat>"
            "  <xMotivo>Autorizado o uso da NF-e</xMotivo>"
            '  <protNFe versao="4.00"><infProt>'
            f"    <chNFe>{CHAVE_SAMPLE}</chNFe>"
            "    <nProt>141260000000999</nProt>"
            "    <dhRecbto>2026-12-16T12:00:00-03:00</dhRecbto>"
            "    <cStat>100</cStat>"
            "    <xMotivo>Autorizado o uso da NF-e</xMotivo>"
            "  </infProt></protNFe>"
            "</retEnviNFe>"
        )

        with patch.dict("os.environ", {}, clear=True), \
             patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
             patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls:
            mock_settings.ENVIRONMENT = "production"
            mock_settings.RESP_TECNICO_CNPJ = None
            mock_assina_cls.return_value.assinar.side_effect = _attach_stub_signature
            mock_sefaz_cls.return_value.autorizacao.return_value = (0, resp_100)

            res = service.emitir_nfe(1170)

        self.assertTrue(res["success"])
        proc_root = etree.fromstring(res["xml"].encode("utf-8"))
        nfe_elem = proc_root.find(f"{{{NFE_NS}}}NFe")
        self.assertIsNotNone(nfe_elem)
        validate_signed(nfe_elem, "nfe")

        dest_xnome = nfe_elem.xpath(".//ns:dest/ns:xNome/text()", namespaces=NS)[0]
        self.assertLessEqual(len(dest_xnome), 60)
        self.assertIn("José", dest_xnome)
        self.assertNotIn("😀", dest_xnome)

        x_prod = nfe_elem.xpath(".//ns:det/ns:prod/ns:xProd/text()", namespaces=NS)[0]
        self.assertLessEqual(len(x_prod), 120)
        self.assertIn("é", x_prod)
        self.assertNotIn("🎉", x_prod)

        q_com = nfe_elem.xpath(".//ns:det/ns:prod/ns:qCom/text()", namespaces=NS)[0]
        self.assertEqual(q_com, "1.2346")

        inf_cpl = nfe_elem.xpath(".//ns:infAdic/ns:infCpl/text()", namespaces=NS)[0]
        self.assertLessEqual(len(inf_cpl), 5000)
        self.assertTrue(inf_cpl.startswith("Linha 1; Linha 2"))
        self.assertNotIn("🚀", inf_cpl)

    def test_emitir_nfe_rejects_invalid_gtin_and_invalid_email_before_signing(self):
        emp = _make_empresa(ambiente=1)
        cli = _make_cliente(email="cliente@teste.com")
        prod_bad_gtin = _make_produto(gtin="12345")
        pedido = _make_pedido(cli)

        service1, _ = self._build_service(emp, pedido, prod_bad_gtin)

        with patch.dict("os.environ", {}, clear=True), \
             patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
             patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls:
            mock_settings.ENVIRONMENT = "production"
            mock_settings.RESP_TECNICO_CNPJ = None
            with self.assertRaises(HTTPException) as ctx_gtin:
                service1.emitir_nfe(1170)

        self.assertEqual(ctx_gtin.exception.status_code, 400)
        self.assertIn("GTIN", ctx_gtin.exception.detail)
        mock_assina_cls.assert_not_called()
        mock_sefaz_cls.assert_not_called()

        cli_bad_email = _make_cliente(email="invalido")
        prod_ok = _make_produto(gtin=None)
        pedido2 = _make_pedido(cli_bad_email)
        service2, _ = self._build_service(emp, pedido2, prod_ok)

        with patch.dict("os.environ", {}, clear=True), \
             patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
             patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls:
            mock_settings.ENVIRONMENT = "production"
            mock_settings.RESP_TECNICO_CNPJ = None
            with self.assertRaises(HTTPException) as ctx_email:
                service2.emitir_nfe(1170)

        self.assertEqual(ctx_email.exception.status_code, 400)
        self.assertIn("E-mail", ctx_email.exception.detail)
        mock_assina_cls.assert_not_called()
        mock_sefaz_cls.assert_not_called()

    def test_corrigir_nfe_sanitizes_validates_xsd_and_forces_br_timezone(self):
        emp = _make_empresa(ambiente=2)
        cli = _make_cliente()
        prod = _make_produto()
        pedido = _make_pedido(cli)
        service, _ = self._build_service(emp, pedido, prod)
        service._gerar_pdf_cce = MagicMock(return_value="PDF_CCE_B64")

        with self.assertRaises(HTTPException) as ctx_short:
            service.corrigir_nfe(1170, " " * 15)
        self.assertEqual(ctx_short.exception.status_code, 400)

        captured_events = []

        def fake_assinar(xml_evento):
            captured_events.append(xml_evento)
            return _attach_stub_signature(xml_evento)

        resp_135 = etree.fromstring(
            f'<retEnvEvento xmlns="{NFE_NS}" versao="1.00">'
            "  <cStat>128</cStat>"
            "  <retEvento versao=\"1.00\"><infEvento>"
            "    <cStat>135</cStat>"
            "    <xMotivo>Evento registrado e vinculado a NF-e</xMotivo>"
            "    <nProt>141260000000111</nProt>"
            "    <dhRegEvento>2026-12-16T12:00:00-03:00</dhRegEvento>"
            "  </infEvento></retEvento>"
            "</retEnvEvento>"
        )

        class _UtcMockDatetime:
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 12, 16, 15, 0, 0, tzinfo=timezone.utc)

        with patch("pynfe.processamento.serializacao.datetime", _UtcMockDatetime), \
             patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
             patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls:
            mock_assina_cls.return_value.assinar.side_effect = fake_assinar
            mock_sefaz_cls.return_value.evento.return_value = (0, resp_135)

            res = service.corrigir_nfe(1170, "Corrige\nCFOP\tem item 1")

        self.assertTrue(res["success"])
        self.assertEqual(len(captured_events), 1)
        signed_evt = captured_events[0]
        validate_signed(signed_evt, "cce")

        dh_evento = signed_evt.xpath(".//*[local-name()='dhEvento']/text()")[0]
        self.assertTrue(dh_evento.endswith("-03:00"), f"Expected -03:00 offset, got {dh_evento}")
        x_corr = signed_evt.xpath(".//*[local-name()='xCorrecao']/text()")[0]
        self.assertEqual(x_corr, "Corrige; CFOP; em item 1")

    def test_cancelar_nfe_sanitizes_validates_xsd_and_rejects_blank(self):
        emp = _make_empresa(ambiente=2)
        cli = _make_cliente()
        prod = _make_produto()
        pedido = _make_pedido(cli)
        service, _ = self._build_service(emp, pedido, prod)

        with self.assertRaises(HTTPException) as ctx_blank:
            service.cancelar_nfe(1170, " " * 20)
        self.assertEqual(ctx_blank.exception.status_code, 400)

        captured_events = []

        def fake_assinar(xml_evento):
            captured_events.append(xml_evento)
            return _attach_stub_signature(xml_evento)

        resp_135 = etree.fromstring(
            f'<retEnvEvento xmlns="{NFE_NS}" versao="1.00">'
            "  <cStat>128</cStat>"
            "  <retEvento versao=\"1.00\"><infEvento>"
            "    <cStat>135</cStat>"
            "    <xMotivo>Evento registrado e vinculado a NF-e</xMotivo>"
            "  </infEvento></retEvento>"
            "</retEnvEvento>"
        )

        with patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
             patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls:
            mock_assina_cls.return_value.assinar.side_effect = fake_assinar
            mock_sefaz_cls.return_value.evento.return_value = (0, resp_135)

            res = service.cancelar_nfe(1170, "Cancelamento\npor “erro”\tno pedido")

        self.assertTrue(res["success"])
        signed_evt = captured_events[0]
        validate_signed(signed_evt, "cancelamento")
        dh_evento = signed_evt.xpath(".//*[local-name()='dhEvento']/text()")[0]
        self.assertTrue(dh_evento.endswith("-03:00"))
        x_just = signed_evt.xpath(".//*[local-name()='xJust']/text()")[0]
        self.assertEqual(x_just, 'Cancelamento por "erro" no pedido')

    def test_manifestar_ciencia_handles_missing_nota_non_135_and_valid_xsd(self):
        emp = _make_empresa(ambiente=2)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = emp
        service = NFeService(db, id_empresa=3)
        service.empresa = emp
        service._get_certificado_path = MagicMock(return_value="C:/tmp/fake_cert.pfx")

        # 1) Missing nota -> 404
        def q_missing(model_cls):
            q = MagicMock()
            q.filter.return_value.first.return_value = None
            return q

        db.query.side_effect = q_missing
        with self.assertRaises(HTTPException) as ctx_404:
            service.manifestar_ciencia(999)
        self.assertEqual(ctx_404.exception.status_code, 404)

        # 2) Non-135/136 response -> 400 without marking Ciencia Realizada
        nota = MagicMock(spec=models.NotaFiscalRecebida)
        nota.id_sequencial = 50
        nota.chave_acesso = CHAVE_SAMPLE
        nota.situacao_manifestacao = "Recebido"

        def q_found(model_cls):
            q = MagicMock()
            q.filter.return_value.first.return_value = nota if model_cls is models.NotaFiscalRecebida else emp
            return q

        db.query.side_effect = q_found

        resp_573 = etree.fromstring(
            f'<retEnvEvento xmlns="{NFE_NS}" versao="1.00">'
            "  <cStat>128</cStat>"
            "  <retEvento versao=\"1.00\"><infEvento>"
            "    <cStat>573</cStat>"
            "    <xMotivo>Rejeicao: Duplicidade de Evento</xMotivo>"
            "  </infEvento></retEvento>"
            "</retEnvEvento>"
        )

        with patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
             patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls:
            mock_assina_cls.return_value.assinar.side_effect = _attach_stub_signature
            mock_sefaz_cls.return_value.evento.return_value = (0, resp_573)

            with self.assertRaises(HTTPException) as ctx_573:
                service.manifestar_ciencia(50)

        self.assertEqual(ctx_573.exception.status_code, 400)
        self.assertEqual(nota.situacao_manifestacao, "Recebido")
        db.commit.assert_not_called()

        # 3) Valid 135 response -> validates confRecebto_v1.00.xsd and persists
        captured = []

        def fake_assinar_manif(xml_evt):
            captured.append(xml_evt)
            return _attach_stub_signature(xml_evt)

        resp_135 = etree.fromstring(
            f'<retEnvEvento xmlns="{NFE_NS}" versao="1.00">'
            "  <cStat>128</cStat>"
            "  <retEvento versao=\"1.00\"><infEvento>"
            "    <cStat>135</cStat>"
            "    <xMotivo>Evento registrado e vinculado a NF-e</xMotivo>"
            "  </infEvento></retEvento>"
            "</retEnvEvento>"
        )

        with patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
             patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls:
            mock_assina_cls.return_value.assinar.side_effect = fake_assinar_manif
            mock_sefaz_cls.return_value.evento.return_value = (0, resp_135)

            res = service.manifestar_ciencia(50)

        self.assertTrue(res["success"])
        self.assertEqual(nota.situacao_manifestacao, "Ciencia Realizada")
        validate_signed(captured[0], "manifestacao")
        dh_evento = captured[0].xpath(".//*[local-name()='dhEvento']/text()")[0]
        self.assertTrue(dh_evento.endswith("-03:00"))

    def test_inutilizar_numeracao_validates_xsd_rejects_control_chars_and_supports_alnum_cnpj(self):
        emp_num = _make_empresa(cnpj="60276408000112", ambiente=2)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = emp_num
        service = NFeService(db, id_empresa=3)

        # Control chars / short after sanitization -> 400
        with self.assertRaises(HTTPException) as ctx_ctrl:
            service.inutilizar_numeracao(
                modelo="55",
                serie=1,
                numero_inicial=10,
                numero_final=10,
                justificativa="\n\t\r   curto   \x07",
                ano=2026,
            )
        self.assertEqual(ctx_ctrl.exception.status_code, 400)

        ret_inut_102 = (
            f'<retInutNFe xmlns="{NFE_NS}" versao="4.00">'
            "<infInut><cStat>102</cStat>"
            "<xMotivo>Inutilizacao de numero homologado</xMotivo>"
            "<nProt>141260000000123</nProt>"
            "<dhRecbto>2026-12-16T12:00:00-03:00</dhRecbto>"
            "</infInut></retInutNFe>"
        ).encode("utf-8")

        # Numeric CNPJ preserves ComunicacaoSefaz.inutilizacao path
        with patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls, \
             patch("tempfile.NamedTemporaryFile") as mock_tmp:
            mock_tmp.return_value.name = "C:/tmp/fake.pfx"
            mock_sefaz_cls.return_value.inutilizacao.return_value = SimpleNamespace(
                status_code=200, content=ret_inut_102
            )
            res_num = service.inutilizar_numeracao(
                modelo="55",
                serie=1,
                numero_inicial=10,
                numero_final=12,
                justificativa="Salto\r\nde numeracao\tna serie 1",
                ano=2026,
            )

        self.assertTrue(res_num["sucesso"])
        mock_sefaz_cls.return_value.inutilizacao.assert_called_once()
        self.assertEqual(
            mock_sefaz_cls.return_value.inutilizacao.call_args.kwargs["justificativa"],
            "Salto de numeracao na serie 1",
        )

        # Alphanumeric CNPJ uses SOAP direct path after signing & XSD validation
        emp_alnum = _make_empresa(cnpj="12ABC345000190", ambiente=2)
        db.query.return_value.filter.return_value.first.return_value = emp_alnum
        service_alnum = NFeService(db, id_empresa=3)

        signed_inuts = []

        def fake_sign_inut(elem):
            signed_inuts.append(elem)
            return _attach_stub_signature(elem)

        with patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
             patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls, \
             patch("tempfile.NamedTemporaryFile") as mock_tmp:
            mock_tmp.return_value.name = "C:/tmp/fake.pfx"
            mock_assina_cls.return_value.assinar.side_effect = fake_sign_inut
            mock_sefaz = mock_sefaz_cls.return_value
            mock_sefaz._get_url.return_value = "https://sefaz.exemplo/inut"
            mock_sefaz._construir_xml_soap.return_value = etree.Element("Envelope")
            mock_sefaz._post.return_value = SimpleNamespace(status_code=200, content=ret_inut_102)

            res_alnum = service_alnum.inutilizar_numeracao(
                modelo="55",
                serie=1,
                numero_inicial=20,
                numero_final=20,
                justificativa="Inutilizacao para CNPJ alfanumerico valido",
                ano=2026,
            )

        self.assertTrue(res_alnum["sucesso"])
        mock_sefaz.inutilizacao.assert_not_called()
        mock_sefaz._construir_xml_soap.assert_called_once()
        self.assertEqual(mock_sefaz._construir_xml_soap.call_args.args[0], "NFeInutilizacao4")
        mock_sefaz._post.assert_called_once()
        validate_signed(signed_inuts[0], "inutilizacao")
        cnpj_node = signed_inuts[0].xpath(".//*[local-name()='CNPJ']/text()")[0]
        self.assertEqual(cnpj_node, "12ABC345000190")

    def test_emitir_nfe_restores_alphanumeric_cnpj_and_passes_xsd(self):
        emp = _make_empresa(cnpj="12ABC345000190", ambiente=1)
        cli = _make_cliente(cpf_cnpj="98XYZ765000110")
        prod = _make_produto()
        pedido = _make_pedido(cli)
        pedido.status_sefaz = None
        pedido.xml_autorizado = None
        pedido.chave_acesso = None
        service, _ = self._build_service(emp, pedido, prod)

        resp_100 = etree.fromstring(
            f'<retEnviNFe xmlns="{NFE_NS}">'
            "  <cStat>100</cStat>"
            "  <xMotivo>Autorizado o uso da NF-e</xMotivo>"
            '  <protNFe versao="4.00"><infProt>'
            "    <chNFe>41261212ABC345000190550020000011521999999990</chNFe>"
            "    <nProt>141260000000999</nProt>"
            "    <dhRecbto>2026-12-16T12:00:00-03:00</dhRecbto>"
            "    <cStat>100</cStat>"
            "    <xMotivo>Autorizado o uso da NF-e</xMotivo>"
            "  </infProt></protNFe>"
            "</retEnviNFe>"
        )

        with patch.dict("os.environ", {}, clear=True), \
             patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
             patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls:
            mock_settings.ENVIRONMENT = "production"
            mock_settings.RESP_TECNICO_CNPJ = None
            mock_assina_cls.return_value.assinar.side_effect = _attach_stub_signature
            mock_sefaz_cls.return_value.autorizacao.return_value = (0, resp_100)

            res = service.emitir_nfe(1170)

        self.assertTrue(res["success"])
        proc_root = etree.fromstring(res["xml"].encode("utf-8"))
        nfe_elem = proc_root.find(f"{{{NFE_NS}}}NFe")
        validate_signed(nfe_elem, "nfe")
        self.assertEqual(nfe_elem.xpath(".//ns:emit/ns:CNPJ/text()", namespaces=NS)[0], "12ABC345000190")
        self.assertEqual(nfe_elem.xpath(".//ns:dest/ns:CNPJ/text()", namespaces=NS)[0], "98XYZ765000110")
        inf_nfe_id = nfe_elem.find(f"{{{NFE_NS}}}infNFe").get("Id")
        self.assertIn("12ABC345000190", inf_nfe_id)

    def test_importar_nfe_compra_sanitizes_supplier_and_blocks_xxe(self):
        emp = _make_empresa(ambiente=2)
        nota = MagicMock(spec=models.NotaFiscalRecebida)
        nota.id_sequencial = 77
        nota.xml_completo = (
            f'<nfeProc xmlns="{NFE_NS}" versao="4.00"><NFe><infNFe Id="NFe{CHAVE_SAMPLE}" versao="4.00">'
            "<emit>"
            "<CNPJ>12.345.678/0001-95</CNPJ>"
            "<xNome>  Fornecedor\r\nTeste\xa0LTDA  " + ("F" * 60) + "</xNome>"
            "<enderEmit>"
            "<xLgr>  Rua\r\nFornecedor  " + ("L" * 60) + "</xLgr>"
            "<nro>  100\t </nro>"
            "<xBairro>  Centro\xa0 </xBairro>"
            "<cMun>4106902</cMun>"
            "<xMun>  Curitiba  </xMun>"
            "<UF>PR</UF>"
            "<CEP>80020-310</CEP>"
            "<fone>(41) 3333-4444</fone>"
            "</enderEmit>"
            "<IE>ISENTO</IE>"
            "</emit>"
            "</infNFe></NFe></nfeProc>"
        )

        added = []
        db = MagicMock()
        db.add.side_effect = added.append

        def q_side(model_cls):
            q = MagicMock()
            if model_cls is models.Empresa:
                q.filter.return_value.first.return_value = emp
            elif model_cls is models.NotaFiscalRecebida:
                q.filter.return_value.first.return_value = nota
            elif model_cls is models.Cadastro:
                q.filter.return_value.first.return_value = None
            else:
                q.filter.return_value.first.return_value = None
            return q

        db.query.side_effect = q_side
        service = NFeService(db, id_empresa=3)
        service.importar_nfe_compra(
            nota_id=77,
            mapeamento_itens=[],
            movimentar_estoque=False,
            gerar_financeiro=False,
        )

        self.assertEqual(len(added), 1)
        fornecedor = added[0]
        self.assertEqual(fornecedor.cpf_cnpj, "12345678000195")
        self.assertLessEqual(len(fornecedor.nome_razao), 60)
        self.assertNotIn("\r", fornecedor.nome_razao)
        self.assertNotIn("\xa0", fornecedor.nome_razao)
        self.assertEqual(fornecedor.cep, "80020310")
        self.assertIsNone(fornecedor.inscricao_estadual)
        self.assertEqual(fornecedor.indicador_ie, CadastroIndicadorIEEnum.isento)

        # XXE payload must never resolve external entities (resolve_entities=False, load_dtd=False)
        nota_xxe = MagicMock(spec=models.NotaFiscalRecebida)
        nota_xxe.id_sequencial = 78
        nota_xxe.xml_completo = (
            '<?xml version="1.0"?>'
            '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            f'<nfeProc xmlns="{NFE_NS}"><NFe><infNFe><emit>'
            '<CNPJ>12345678000195</CNPJ><xNome>&xxe;</xNome>'
            '</emit></infNFe></NFe></nfeProc>'
        )
        nota = nota_xxe
        added.clear()
        service.importar_nfe_compra(
            nota_id=78,
            mapeamento_itens=[],
            movimentar_estoque=False,
            gerar_financeiro=False,
        )
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0].nome_razao, "")
        self.assertNotIn("root:", added[0].nome_razao)

    def test_emitir_nfe_alnum_cnpj_computes_csrt_with_restored_key_and_restores_resptec_cnpj(self):
        emp = _make_empresa(cnpj="12ABC345000190", ambiente=1)
        cli = _make_cliente(cpf_cnpj="98XYZ765000110")
        prod = _make_produto()
        pedido = _make_pedido(cli)
        pedido.status_sefaz = None
        pedido.xml_autorizado = None
        pedido.chave_acesso = None
        service, _ = self._build_service(emp, pedido, prod)

        csrt_secret = "SEGREDO-CSRT-2026"
        resp_100 = etree.fromstring(
            f'<retEnviNFe xmlns="{NFE_NS}">'
            "  <cStat>100</cStat>"
            "  <xMotivo>Autorizado o uso da NF-e</xMotivo>"
            '  <protNFe versao="4.00"><infProt>'
            "    <chNFe>41261212ABC345000190550020000011521999999990</chNFe>"
            "    <nProt>141260000000999</nProt>"
            "    <dhRecbto>2026-12-16T12:00:00-03:00</dhRecbto>"
            "    <cStat>100</cStat>"
            "    <xMotivo>Autorizado o uso da NF-e</xMotivo>"
            "  </infProt></protNFe>"
            "</retEnviNFe>"
        )

        with patch.dict("os.environ", {}, clear=True), \
             patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
             patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls:
            mock_settings.ENVIRONMENT = "production"
            mock_settings.RESP_TECNICO_CNPJ = "11XYZ222000180"
            mock_settings.RESP_TECNICO_CONTATO = "Suporte Talatto"
            mock_settings.RESP_TECNICO_EMAIL = "suporte@talatto.com.br"
            mock_settings.RESP_TECNICO_FONE = "4133334444"
            mock_settings.RESP_TECNICO_ID_CSRT_PRODUCAO = "01"
            mock_settings.RESP_TECNICO_CSRT_PRODUCAO = csrt_secret
            mock_settings.RESP_TECNICO_ID_CSRT = None
            mock_settings.RESP_TECNICO_CSRT = None
            mock_assina_cls.return_value.assinar.side_effect = _attach_stub_signature
            mock_sefaz_cls.return_value.autorizacao.return_value = (0, resp_100)

            res = service.emitir_nfe(1170)

        self.assertTrue(res["success"])
        proc_root = etree.fromstring(res["xml"].encode("utf-8"))
        nfe_elem = proc_root.find(f"{{{NFE_NS}}}NFe")
        validate_signed(nfe_elem, "nfe")

        inf_nfe_id = nfe_elem.find(f"{{{NFE_NS}}}infNFe").get("Id")
        chave_final = inf_nfe_id.replace("NFe", "")
        self.assertIn("12ABC345000190", chave_final)

        expected_hash = base64.b64encode(
            hashlib.sha1((csrt_secret + chave_final).encode("utf-8")).digest()
        ).decode("utf-8")
        actual_hash = nfe_elem.xpath(".//ns:infRespTec/ns:hashCSRT/text()", namespaces=NS)[0]
        self.assertEqual(actual_hash, expected_hash)
        self.assertEqual(
            nfe_elem.xpath(".//ns:infRespTec/ns:CNPJ/text()", namespaces=NS)[0],
            "11XYZ222000180",
        )

        # Also verify _restore_alphanumeric_cnpjs_nfe restores <CPF> -> <CNPJ> on infRespTec
        stub = etree.fromstring(
            f'<NFe xmlns="{NFE_NS}"><infNFe Id="NFe{CHAVE_SAMPLE}">'
            "<emit><CNPJ>60276408000112</CNPJ></emit>"
            "<infRespTec><CPF>11222000180</CPF></infRespTec>"
            "</infNFe></NFe>"
        )
        service._restore_alphanumeric_cnpjs_nfe(
            stub,
            emit_cnpj="60276408000112",
            resp_tec_cnpj="11XYZ222000180",
        )
        self.assertEqual(
            stub.xpath(".//ns:infRespTec/ns:CNPJ/text()", namespaces=NS)[0],
            "11XYZ222000180",
        )

    def test_manifestar_ciencia_raises_502_on_unexpected_payload_and_parses_tuple_bytes(self):
        emp = _make_empresa(ambiente=2)
        nota = MagicMock(spec=models.NotaFiscalRecebida)
        nota.id_sequencial = 50
        nota.chave_acesso = CHAVE_SAMPLE
        nota.situacao_manifestacao = "Recebido"

        db = MagicMock()

        def q_found(model_cls):
            q = MagicMock()
            q.filter.return_value.first.return_value = nota if model_cls is models.NotaFiscalRecebida else emp
            return q

        db.query.side_effect = q_found
        service = NFeService(db, id_empresa=3)
        service.empresa = emp
        service._get_certificado_path = MagicMock(return_value="C:/tmp/fake_cert.pfx")

        for bad_payload in (None, "unexpected", (0, None), (0, b"<broken")):
            with patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
                 patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls:
                mock_assina_cls.return_value.assinar.side_effect = _attach_stub_signature
                mock_sefaz_cls.return_value.evento.return_value = bad_payload

                with self.assertRaises(HTTPException) as ctx:
                    service.manifestar_ciencia(50)

            self.assertEqual(ctx.exception.status_code, 502)
            self.assertEqual(nota.situacao_manifestacao, "Recebido")
            db.commit.assert_not_called()

        # Tuple with raw XML bytes -> parses safely and commits
        resp_135_bytes = (
            f'<retEnvEvento xmlns="{NFE_NS}" versao="1.00">'
            "  <cStat>128</cStat>"
            '  <retEvento versao="1.00"><infEvento>'
            "    <cStat>135</cStat>"
            "    <xMotivo>Evento registrado e vinculado a NF-e</xMotivo>"
            "  </infEvento></retEvento>"
            "</retEnvEvento>"
        ).encode("utf-8")

        with patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
             patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls:
            mock_assina_cls.return_value.assinar.side_effect = _attach_stub_signature
            mock_sefaz_cls.return_value.evento.return_value = (0, resp_135_bytes)

            res = service.manifestar_ciencia(50)

        self.assertTrue(res["success"])
        self.assertEqual(nota.situacao_manifestacao, "Ciencia Realizada")
        db.commit.assert_called_once()

    def test_inject_di_tags_sanitizes_dirty_di_dict_fields(self):
        db = MagicMock()
        service = NFeService(db, id_empresa=3)
        root = etree.fromstring(
            f'<NFe xmlns="{NFE_NS}"><infNFe><det nItem="1"><prod>'
            "<cProd>1</cProd><indTot>1</indTot>"
            "</prod></det></infNFe></NFe>"
        )
        dirty_di = {
            1: {
                "nDI": " 26/0123456-7\n\t" + ("X" * 20),
                "dDI": "2026-12-01",
                "xLocDesemb": "  Porto\r\nde\tParanaguá\xa0🚀  " + ("L" * 60),
                "UFDesemb": " pr ",
                "dDesemb": "2026-12-02",
                "tpViaTransp": "1",
                "vAFRMM": "10.00",
                "tpIntermedio": "2",
                "CNPJ": "12.abc.345/0001-90",
                "UFTerceiro": " sp ",
                "cExportador": " EXP\n01\xa0🔥 " + ("E" * 60),
                "adicoes": [
                    {
                        "nAdicao": 1,
                        "nSeqAdic": 1,
                        "cFabricante": " FAB\t01😀 " + ("F" * 60),
                        "nDraw": " 2026\n0001\t" + ("D" * 25),
                    }
                ],
            }
        }
        service._inject_di_tags(root, dirty_di)
        di = root.find(f".//{{{NFE_NS}}}DI")
        self.assertIsNotNone(di)
        self.assertLessEqual(len(di.findtext(f"{{{NFE_NS}}}nDI")), 15)
        self.assertNotIn("\n", di.findtext(f"{{{NFE_NS}}}nDI"))
        self.assertLessEqual(len(di.findtext(f"{{{NFE_NS}}}xLocDesemb")), 60)
        self.assertNotIn("🚀", di.findtext(f"{{{NFE_NS}}}xLocDesemb"))
        self.assertEqual(di.findtext(f"{{{NFE_NS}}}UFDesemb"), "PR")
        self.assertEqual(di.findtext(f"{{{NFE_NS}}}CNPJ"), "12ABC345000190")
        self.assertEqual(di.findtext(f"{{{NFE_NS}}}UFTerceiro"), "SP")
        self.assertLessEqual(len(di.findtext(f"{{{NFE_NS}}}cExportador")), 60)
        self.assertNotIn("🔥", di.findtext(f"{{{NFE_NS}}}cExportador"))
        adi = di.find(f"{{{NFE_NS}}}adi")
        self.assertLessEqual(len(adi.findtext(f"{{{NFE_NS}}}cFabricante")), 60)
        self.assertNotIn("😀", adi.findtext(f"{{{NFE_NS}}}cFabricante"))
        self.assertLessEqual(len(adi.findtext(f"{{{NFE_NS}}}nDraw")), 20)


if __name__ == "__main__":
    unittest.main()
