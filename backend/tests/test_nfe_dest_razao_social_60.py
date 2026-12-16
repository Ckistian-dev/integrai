import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch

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

NFE_NS = "http://www.portalfiscal.inf.br/nfe"


def _make_empresa(ambiente_sefaz=1):
    emp = MagicMock(spec=models.Empresa)
    emp.id = 3
    emp.id_sequencial = 3
    emp.razao = "TALATTO EMPRESA 3 LTDA"
    emp.fantasia = "TALATTO 3"
    emp.cnpj = "60276408000112"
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
    emp.nfe_numero_sequencial = 1200
    emp.ambiente_sefaz = MagicMock(value=ambiente_sefaz)
    emp.certificado_senha = "secret"
    return emp


def _make_cliente(nome_razao: str, estado: str = "PR"):
    cli = MagicMock(spec=models.Cadastro)
    cli.id = 10
    cli.id_sequencial = 10
    cli.nome_razao = nome_razao
    cli.cpf_cnpj = "12345678000195"
    cli.id_estrangeiro = "EX123456" if estado == "EX" else None
    cli.inscricao_estadual = None if estado == "EX" else "9098765432"
    cli.indicador_ie = (
        CadastroIndicadorIEEnum.nao_contribuinte
        if estado == "EX"
        else CadastroIndicadorIEEnum.contribuinte_icms
    )
    cli.logradouro = "AV PAULISTA"
    cli.numero = "1000"
    cli.complemento = ""
    cli.bairro = "BELA VISTA"
    cli.cidade = "MIAMI" if estado == "EX" else "CURITIBA"
    cli.estado = estado
    cli.cep = "" if estado == "EX" else "80020310"
    cli.codigo_pais = "2496" if estado == "EX" else "1058"
    cli.pais = "ESTADOS UNIDOS" if estado == "EX" else "BRASIL"
    cli.telefone = "4133334444"
    cli.celular = ""
    cli.email = "cliente@teste.com"
    return cli


def _make_produto():
    prod = MagicMock(spec=models.Produto)
    prod.id = 55
    prod.id_sequencial = 55
    prod.sku = "SKU-01"
    prod.descricao = "PRODUTO TESTE"
    prod.ncm = "84818099"
    prod.gtin = None
    prod.peso = Decimal("1.000")
    prod.unidade = MagicMock(value="UN")
    prod.origem = MagicMock(value="nacional")
    prod.ipi_aliquota = Decimal("0.00")
    return prod


def _make_pedido(cliente, pedido_id=1200):
    pedido = MagicMock(spec=models.Pedido)
    pedido.id = pedido_id
    pedido.id_sequencial = pedido_id
    pedido.id_empresa = 3
    pedido.cliente = cliente
    pedido.transportadora = None
    pedido.status_sefaz = None
    pedido.xml_autorizado = None
    pedido.pdf_danfe = None
    pedido.chave_acesso = None
    pedido.protocolo_autorizacao = None
    pedido.numero_nf = None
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


class TestNFeDestRazaoSocial60(unittest.TestCase):
    def setUp(self):
        _fonte_dados.limpar_dados()

    def tearDown(self):
        _fonte_dados.limpar_dados()

    def _emitir_e_capturar_xml(self, cli, ambiente_sefaz=1):
        emp = _make_empresa(ambiente_sefaz=ambiente_sefaz)
        produto = _make_produto()
        pedido = _make_pedido(cli)

        db = MagicMock()
        service = NFeService(db, id_empresa=3)
        service.empresa = emp
        service._get_certificado_path = MagicMock(return_value="C:/tmp/fake_cert.pfx")
        service._gerar_danfe = MagicMock(return_value="PDF_B64")
        service._executar_integracoes_faturamento = MagicMock(return_value=(None, None, None))
        service._resolver_proximo_numero_nfe = MagicMock(return_value=1200)

        def query_side_effect(model_cls):
            q = MagicMock()
            if model_cls is models.Pedido:
                q.filter.return_value.first.return_value = pedido
            elif model_cls is models.Produto:
                q.filter.return_value.first.return_value = produto
            elif model_cls is models.Empresa:
                q.with_for_update.return_value.populate_existing.return_value.filter.return_value.first.return_value = emp
                q.filter.return_value.first.return_value = emp
            else:
                q.filter.return_value.first.return_value = None
                q.filter.return_value.all.return_value = []
            return q

        db.query.side_effect = query_side_effect

        captured = {}

        def fake_assinar(root):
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
            captured["root"] = root
            return root

        resp_100 = etree.fromstring(
            f'<retEnviNFe xmlns="{NFE_NS}">'
            "  <cStat>100</cStat>"
            "  <xMotivo>Autorizado o uso da NF-e</xMotivo>"
            '  <protNFe versao="4.00"><infProt>'
            "    <chNFe>41261260276408000112550020000012001888888888</chNFe>"
            "    <nProt>141260000000999</nProt>"
            "    <dhRecbto>2026-12-15T10:00:00-03:00</dhRecbto>"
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
            mock_assina_cls.return_value.assinar.side_effect = fake_assinar
            mock_sefaz_cls.return_value.autorizacao.return_value = (0, resp_100)

            service.emitir_nfe(1200)

        root = captured["root"]
        x_nome = root.xpath('//*[local-name()="dest"]/*[local-name()="xNome"]/text()')[0]
        return x_nome

    def test_destinatario_nacional_corta_razao_social_em_60_caracteres_e_preserva_cadastro(self):
        nome_longo = (
            "EMPRESA MUITO LONGA DE COMERCIO E DISTRIBUICAO DE PRODUTOS INDUSTRIAIS LTDA ME"
        )
        self.assertGreater(len(nome_longo), 60)
        cli = _make_cliente(nome_longo, estado="PR")

        x_nome = self._emitir_e_capturar_xml(cli, ambiente_sefaz=1)

        self.assertEqual(len(x_nome), 60)
        self.assertEqual(x_nome, nome_longo[:60].strip())
        self.assertEqual(cli.nome_razao, nome_longo)

    def test_destinatario_exterior_corta_razao_social_em_60_caracteres_e_preserva_cadastro(self):
        nome_longo_ex = (
            "INTERNATIONAL GLOBAL TRADING AND INDUSTRIAL EQUIPMENT CORPORATION LIMITED"
        )
        self.assertGreater(len(nome_longo_ex), 60)
        cli = _make_cliente(nome_longo_ex, estado="EX")

        x_nome = self._emitir_e_capturar_xml(cli, ambiente_sefaz=1)

        self.assertEqual(len(x_nome), 60)
        self.assertEqual(x_nome, nome_longo_ex[:60].strip())
        self.assertEqual(cli.nome_razao, nome_longo_ex)

    def test_destinatario_nao_deixa_espaco_no_final_ao_cortar_em_60_caracteres(self):
        nome_com_espaco_no_60 = ("A" * 59) + " " + ("B" * 20)
        cli = _make_cliente(nome_com_espaco_no_60, estado="PR")

        x_nome = self._emitir_e_capturar_xml(cli, ambiente_sefaz=1)

        self.assertLessEqual(len(x_nome), 60)
        self.assertEqual(x_nome, "A" * 59)

    def test_destinatario_homologacao_mantem_texto_padrao_sefaz(self):
        nome_longo = "X" * 80
        cli = _make_cliente(nome_longo, estado="PR")

        x_nome = self._emitir_e_capturar_xml(cli, ambiente_sefaz=2)

        self.assertEqual(
            x_nome, "NF-E EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"
        )


if __name__ == "__main__":
    unittest.main()
