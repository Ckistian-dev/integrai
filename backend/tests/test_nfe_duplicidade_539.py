import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from lxml import etree
from pynfe.entidades.fonte_dados import _fonte_dados
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.db import models
from app.core.db.models import (
    Base,
    Cadastro,
    CadastroIndicadorIEEnum,
    Empresa,
    EmpresaAmbienteSefazEnum,
    EmpresaCRTEnum,
    EstadoEnum,
    NfeInutilizacao,
    Pedido,
    PedidoSituacaoEnum,
    RegraTipoOperacaoEnum,
)
from app.core.service.nfe_service import NFeService


NFE_NS = "http://www.portalfiscal.inf.br/nfe"


def _make_mock_empresa(nfe_numero_sequencial=1152, nfe_serie=2):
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
    emp.nfe_serie = nfe_serie
    emp.nfe_numero_sequencial = nfe_numero_sequencial
    emp.ambiente_sefaz = MagicMock(value=1)
    emp.certificado_senha = "secret"
    return emp


def _make_mock_cliente():
    cli = MagicMock(spec=models.Cadastro)
    cli.id = 10
    cli.id_sequencial = 10
    cli.nome_razao = "CLIENTE TESTE LTDA"
    cli.cpf_cnpj = "12345678000195"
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
    cli.email = "cliente@teste.com"
    return cli


def _make_mock_produto():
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


def _make_mock_pedido(cliente, pedido_id=1170):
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


class TestNFeDuplicidade539(unittest.TestCase):
    def setUp(self):
        _fonte_dados.limpar_dados()

    def tearDown(self):
        _fonte_dados.limpar_dados()

    def test_resolver_proximo_numero_nfe_pula_cancelada_cce_e_historico_reemissao(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(
            bind=engine,
            tables=[Empresa.__table__, Cadastro.__table__, Pedido.__table__, NfeInutilizacao.__table__],
        )
        Session = sessionmaker(bind=engine)
        db = Session()
        try:
            emp = Empresa(
                id=3,
                id_sequencial=3,
                cnpj="60276408000112",
                razao="Talatto 3",
                cep="80000-000",
                estado=EstadoEnum.PR,
                crt=EmpresaCRTEnum.simples_nacional,
                nfe_serie=2,
                nfe_numero_sequencial=1150,
                certificado_arquivo=b"fake",
                certificado_senha="fake",
                ambiente_sefaz=EmpresaAmbienteSefazEnum.producao,
            )
            cli = Cadastro(
                id=1, id_sequencial=1, id_empresa=3, nome_razao="Cliente", cpf_cnpj="12345678909"
            )
            ped_cancelado = Pedido(
                id=101,
                id_sequencial=101,
                id_empresa=3,
                id_cliente=1,
                situacao=PedidoSituacaoEnum.faturamento,
                numero_nf="1150",
                status_sefaz="CANCELADA: 135 - Evento registrado e vinculado a NF-e",
                chave_acesso="41261260276408000112550020000011501123456789",
            )
            ped_cce = Pedido(
                id=102,
                id_sequencial=102,
                id_empresa=3,
                id_cliente=1,
                situacao=PedidoSituacaoEnum.expedicao,
                numero_nf="1151",
                status_sefaz="CC-e Registrada: Evento registrado e vinculado a NF-e",
                chave_acesso="41261260276408000112550020000011511123456789",
            )
            # Pedido reemitido: numero_nf atual é 1153, mas 1152 ficou preservado em observacao
            ped_reemitido = Pedido(
                id=103,
                id_sequencial=103,
                id_empresa=3,
                id_cliente=1,
                situacao=PedidoSituacaoEnum.expedicao,
                numero_nf="1153",
                status_sefaz="100 - Autorizado o uso da NF-e",
                chave_acesso="41261260276408000112550020000011531123456789",
                observacao=(
                    "[NF-e anterior: nº 1152 | chave 41261260276408000112550020000011521670410033 | "
                    "protocolo 141260000000001 | CANCELADA: 135 - Evento registrado]"
                ),
            )
            # NF-e de outra série (serie 1) no número 1154 não deve bloquear a série 2
            ped_outra_serie = Pedido(
                id=104,
                id_sequencial=104,
                id_empresa=3,
                id_cliente=1,
                situacao=PedidoSituacaoEnum.expedicao,
                numero_nf="1154",
                status_sefaz="100 - Autorizado o uso da NF-e",
                chave_acesso="41261260276408000112550010000011541123456789",
            )
            db.add_all([emp, cli, ped_cancelado, ped_cce, ped_reemitido, ped_outra_serie])
            db.commit()

            service = NFeService(db, id_empresa=3)
            proximo = service._resolver_proximo_numero_nfe(emp, serie_nf=2)

            self.assertEqual(proximo, 1154)
            self.assertEqual(emp.nfe_numero_sequencial, 1154)
        finally:
            db.close()

    def test_extrair_status_retorno_sefaz_prioriza_inf_prot_em_lote_104(self):
        db = MagicMock()
        emp = _make_mock_empresa()
        db.query.return_value.filter.return_value.first.return_value = emp
        service = NFeService(db, id_empresa=3)

        resp = SimpleNamespace(
            text=(
                '<?xml version="1.0" encoding="utf-8"?>'
                f'<retEnviNFe xmlns="{NFE_NS}" versao="4.00">'
                "  <cStat>104</cStat>"
                "  <xMotivo>Lote processado</xMotivo>"
                '  <protNFe versao="4.00">'
                "    <infProt>"
                "      <cStat>539</cStat>"
                "      <xMotivo>Duplicidade de NF-e, com diferenca na Chave de Acesso. "
                "[41261260276408000112550020000011521670410033] [nRec:926000520297092]</xMotivo>"
                "    </infProt>"
                "  </protNFe>"
                "</retEnviNFe>"
            )
        )

        cstat, xmotivo = service._extrair_status_retorno_sefaz(resp)
        self.assertEqual(cstat, "539")
        self.assertIn("41261260276408000112550020000011521670410033", xmotivo)

    @patch("app.core.service.nfe_service.validate_signed")
    @patch("app.core.service.nfe_service.validate_pre_sign")
    @patch("app.core.service.nfe_service.settings")
    @patch("app.core.service.nfe_service.ComunicacaoSefaz")
    @patch("app.core.service.nfe_service.AssinaturaA1")
    @patch("app.core.service.nfe_service.SerializacaoXML")
    def test_emitir_nfe_rejeicao_539_via_pynfe_avanca_sequencial_e_levanta_409(
        self, mock_serial_cls, mock_assina_cls, mock_sefaz_cls, mock_settings, _mock_pre_sign, _mock_signed
    ):
        mock_settings.ENVIRONMENT = "production"
        mock_settings.RESP_TECNICO_CNPJ = None

        emp = _make_mock_empresa(nfe_numero_sequencial=1152, nfe_serie=2)
        cli = _make_mock_cliente()
        produto = _make_mock_produto()
        pedido = _make_mock_pedido(cli, pedido_id=1170)

        db = MagicMock()
        service = NFeService(db, id_empresa=3)
        service.empresa = emp
        service._get_certificado_path = MagicMock(return_value="C:/tmp/fake_cert.pfx")

        def query_side_effect(model_cls):
            q = MagicMock()
            if model_cls is models.Pedido:
                def filter_side_effect(*args, **kwargs):
                    sub = MagicMock()
                    sql_hint = " ".join(str(a) for a in args)
                    if "chave_acesso" in sql_hint:
                        sub.first.return_value = None
                    else:
                        sub.first.return_value = pedido
                    sub.all.return_value = []
                    return sub

                q.filter.side_effect = filter_side_effect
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
        service._resolver_proximo_numero_nfe = MagicMock(return_value=1152)

        mock_serial_cls.return_value.exportar.side_effect = lambda *a, **kw: (
            _fonte_dados.limpar_dados(),
            etree.fromstring(
                f'<NFe xmlns="{NFE_NS}"><infNFe Id="NFe41261260276408000112550020000011521999999990" versao="4.00"/></NFe>'
            ),
        )[1]
        mock_assina_cls.return_value.assinar.side_effect = lambda root: root

        resp_539 = SimpleNamespace(
            text=(
                f'<retEnviNFe xmlns="{NFE_NS}" versao="4.00">'
                "  <cStat>104</cStat>"
                "  <xMotivo>Lote processado</xMotivo>"
                '  <protNFe versao="4.00">'
                "    <infProt>"
                "      <cStat>539</cStat>"
                "      <xMotivo>Duplicidade de NF-e, com diferenca na Chave de Acesso. "
                "[41261260276408000112550020000011521670410033] [nRec:926000520297092]</xMotivo>"
                "    </infProt>"
                "  </protNFe>"
                "</retEnviNFe>"
            )
        )
        # Real PyNFe returns (1, response, nota_fiscal) for SEFAZ rejections
        mock_sefaz_cls.return_value.autorizacao.return_value = (1, resp_539, None)

        with self.assertRaises(HTTPException) as ctx:
            service.emitir_nfe(1170)

        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("1152", ctx.exception.detail)
        self.assertIn("41261260276408000112550020000011521670410033", ctx.exception.detail)
        self.assertIn("1153", ctx.exception.detail)
        self.assertEqual(emp.nfe_numero_sequencial, 1153)
        self.assertTrue(pedido.status_sefaz.startswith("539 -"))
        db.commit.assert_called()

    @patch("app.core.service.nfe_service.validate_signed")
    @patch("app.core.service.nfe_service.validate_pre_sign")
    @patch("app.core.service.nfe_service.settings")
    @patch("app.core.service.nfe_service.ComunicacaoSefaz")
    @patch("app.core.service.nfe_service.AssinaturaA1")
    @patch("app.core.service.nfe_service.SerializacaoXML")
    def test_emitir_nfe_rejeicao_539_de_outro_pedido_erp_avanca_e_retenta_automaticamente(
        self, mock_serial_cls, mock_assina_cls, mock_sefaz_cls, mock_settings, _mock_pre_sign, _mock_signed
    ):
        mock_settings.ENVIRONMENT = "production"
        mock_settings.RESP_TECNICO_CNPJ = None

        emp = _make_mock_empresa(nfe_numero_sequencial=1152, nfe_serie=2)
        cli = _make_mock_cliente()
        produto = _make_mock_produto()
        pedido = _make_mock_pedido(cli, pedido_id=1170)
        outro_pedido = _make_mock_pedido(cli, pedido_id=1160)
        outro_pedido.chave_acesso = "41261260276408000112550020000011521670410033"

        db = MagicMock()
        service = NFeService(db, id_empresa=3)
        service.empresa = emp
        service._get_certificado_path = MagicMock(return_value="C:/tmp/fake_cert.pfx")
        service._gerar_danfe = MagicMock(return_value="PDF_B64")
        service._executar_integracoes_faturamento = MagicMock(return_value=(None, None, None))

        def query_side_effect(model_cls):
            q = MagicMock()
            if model_cls is models.Pedido:
                def filter_side_effect(*args, **kwargs):
                    sub = MagicMock()
                    sql_hint = " ".join(str(a) for a in args)
                    if "chave_acesso" in sql_hint:
                        sub.first.return_value = outro_pedido
                    else:
                        sub.first.return_value = pedido
                    return sub

                q.filter.side_effect = filter_side_effect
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
        service._resolver_proximo_numero_nfe = MagicMock(
            side_effect=lambda emp_lock, serie_nf=None: emp_lock.nfe_numero_sequencial
        )

        mock_serial_cls.return_value.exportar.side_effect = lambda *a, **kw: (
            _fonte_dados.limpar_dados(),
            etree.fromstring(
                f'<NFe xmlns="{NFE_NS}"><infNFe Id="NFe41261260276408000112550020000011521999999990" versao="4.00"/></NFe>'
            ),
        )[1]
        mock_assina_cls.return_value.assinar.side_effect = lambda root: root

        resp_539 = SimpleNamespace(
            text=(
                f'<retEnviNFe xmlns="{NFE_NS}">'
                "<cStat>539</cStat>"
                "<xMotivo>Duplicidade de NF-e, com diferenca na Chave de Acesso. "
                "[41261260276408000112550020000011521670410033]</xMotivo>"
                "</retEnviNFe>"
            )
        )
        resp_100 = etree.fromstring(
            f'<retEnviNFe xmlns="{NFE_NS}">'
            "  <cStat>100</cStat>"
            "  <xMotivo>Autorizado o uso da NF-e</xMotivo>"
            '  <protNFe versao="4.00"><infProt>'
            "    <chNFe>41261260276408000112550020000011531888888888</chNFe>"
            "    <nProt>141260000000999</nProt>"
            "    <dhRecbto>2026-12-07T15:00:00-03:00</dhRecbto>"
            "    <cStat>100</cStat>"
            "    <xMotivo>Autorizado o uso da NF-e</xMotivo>"
            "  </infProt></protNFe>"
            "</retEnviNFe>"
        )
        mock_sefaz_cls.return_value.autorizacao.side_effect = [
            (1, resp_539, None),
            (0, resp_100),
        ]

        res = service.emitir_nfe(1170)

        self.assertTrue(res["success"])
        self.assertEqual(res["nfe"]["chave"], "41261260276408000112550020000011531888888888")
        self.assertEqual(pedido.numero_nf, "1153")
        self.assertEqual(emp.nfe_numero_sequencial, 1154)

    @patch.dict("os.environ", {}, clear=True)
    @patch("app.core.service.nfe_service.validate_signed")
    @patch("app.core.service.nfe_service.validate_pre_sign")
    @patch("app.core.service.nfe_service.settings")
    @patch("app.core.service.nfe_service.ComunicacaoSefaz")
    @patch("app.core.service.nfe_service.AssinaturaA1")
    @patch("app.core.service.nfe_service.SerializacaoXML")
    def test_emitir_nfe_100_commita_autorizacao_e_sequencial_antes_das_integracoes(
        self, mock_serial_cls, mock_assina_cls, mock_sefaz_cls, mock_settings, _mock_pre_sign, _mock_signed
    ):
        mock_settings.ENVIRONMENT = "production"
        mock_settings.RESP_TECNICO_CNPJ = None

        emp = _make_mock_empresa(nfe_numero_sequencial=1152, nfe_serie=2)
        cli = _make_mock_cliente()
        produto = _make_mock_produto()
        pedido = _make_mock_pedido(cli, pedido_id=1170)

        db = MagicMock()
        service = NFeService(db, id_empresa=3)
        service.empresa = emp
        service._get_certificado_path = MagicMock(return_value="C:/tmp/fake_cert.pfx")
        service._gerar_danfe = MagicMock(return_value="PDF_B64")
        service._executar_integracoes_faturamento = MagicMock(
            side_effect=RuntimeError("Falha inesperada na integracao")
        )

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
        service._resolver_proximo_numero_nfe = MagicMock(return_value=1152)

        mock_serial_cls.return_value.exportar.side_effect = lambda *a, **kw: (
            _fonte_dados.limpar_dados(),
            etree.fromstring(
                f'<NFe xmlns="{NFE_NS}"><infNFe Id="NFe41261260276408000112550020000011521999999990" versao="4.00"/></NFe>'
            ),
        )[1]
        mock_assina_cls.return_value.assinar.side_effect = lambda root: root

        resp_100 = etree.fromstring(
            f'<retEnviNFe xmlns="{NFE_NS}">'
            "  <cStat>100</cStat>"
            "  <xMotivo>Autorizado o uso da NF-e</xMotivo>"
            '  <protNFe versao="4.00"><infProt>'
            "    <chNFe>41261260276408000112550020000011521670410033</chNFe>"
            "    <nProt>141260000000888</nProt>"
            "    <dhRecbto>2026-12-07T15:00:00-03:00</dhRecbto>"
            "    <cStat>100</cStat>"
            "    <xMotivo>Autorizado o uso da NF-e</xMotivo>"
            "  </infProt></protNFe>"
            "</retEnviNFe>"
        )
        mock_sefaz_cls.return_value.autorizacao.return_value = (0, resp_100)

        with self.assertRaises(HTTPException):
            service.emitir_nfe(1170)

        # Mesmo com erro na etapa de integração e os.environ vazio, a NF-e e o sequencial foram commitados!
        self.assertEqual(pedido.chave_acesso, "41261260276408000112550020000011521670410033")
        self.assertEqual(pedido.numero_nf, "1152")
        self.assertEqual(emp.nfe_numero_sequencial, 1153)
        db.commit.assert_called_once()


if __name__ == "__main__":
    unittest.main()
