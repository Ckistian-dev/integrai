import unittest
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

from app.core.db import models
from app.core.db.models import (
    EmpresaCRTEnum,
    PedidoSituacaoEnum,
    RegraTipoOperacaoEnum,
)
from app.core.service.nfe_service import NFeService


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


def _make_mock_pedido(**overrides):
    pedido = MagicMock(spec=models.Pedido)
    pedido.id = 700
    pedido.id_sequencial = 700
    pedido.id_empresa = 1
    pedido.origem_venda = "Tiktok Shop"
    pedido.observacao = ""
    pedido.tiktok_order_id = "TT_1"
    pedido.tiktok_package_id = "PKG_1"
    pedido.tiktok_xml_enviado = False
    pedido.meli_order_id = None
    pedido.meli_pack_id = None
    pedido.meli_shipment_id = None
    pedido.shopee_order_sn = None
    pedido.transportadora = None
    pedido.id_transportadora = None
    pedido.delivery_method_id_intelipost = None
    pedido.quote_id = None
    pedido.intelipost_criado = False
    pedido.email_enviado = False
    pedido.chave_acesso = "41261147515765000128550010000007001123456789"
    pedido.numero_nf = "700"
    pedido.data_nf = date(2026, 12, 7)
    pedido.situacao = PedidoSituacaoEnum.faturamento
    pedido.tipo_operacao = RegraTipoOperacaoEnum.revenda
    pedido.status_sefaz = None
    pedido.xml_autorizado = None
    pedido.pdf_danfe = None
    for k, v in overrides.items():
        setattr(pedido, k, v)
    return pedido


class TestTiktokNFeXML(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.db.query.return_value.filter.return_value.first.return_value = None
        self.service = NFeService.__new__(NFeService)
        self.service.db = self.db
        self.service.id_empresa = 1
        self.service.empresa = _make_mock_empresa()

    def test_executar_integracoes_simulates_tiktok_xml_outside_production(self):
        pedido = _make_mock_pedido(origem_venda="Tiktok Shop", tiktok_order_id="TT_1")

        with patch("app.core.service.nfe_service.settings") as mock_settings:
            mock_settings.ENVIRONMENT = "development"
            res = self.service._executar_integracoes_faturamento(
                pedido, "<NFe/>", "PDF_B64"
            )

        self.assertIsInstance(res, tuple)
        self.assertEqual(len(res), 3)
        self.assertIsNone(res[0])
        self.assertIsNone(res[1])
        self.assertTrue(res[2]["success"])
        self.assertEqual(
            self.service._last_tiktok_res,
            {
                "success": True,
                "message": "Simulado: XML enviado para o TikTok Shop (Ambiente de Testes)",
            },
        )
        self.assertTrue(pedido.tiktok_xml_enviado)

    def test_executar_integracoes_calls_tiktok_upload_xml_in_production(self):
        pedido = _make_mock_pedido(
            origem_venda="Tiktok Shop",
            tiktok_order_id="TT_1",
            tiktok_package_id="PKG_1",
            chave_acesso="41261147515765000128550010000007001123456789",
            numero_nf="700",
        )
        xml_str = "<nfeProc><NFe/></nfeProc>"

        with patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.nfe_service.TiktokService") as mock_tt_cls, \
             patch("app.core.service.nfe_service.ElasticEmailService") as mock_email_cls:
            mock_settings.ENVIRONMENT = "production"
            mock_tt_cls.return_value.upload_xml.return_value = {
                "status": "success",
                "message": "XML transmitido com sucesso!",
            }
            mock_email_cls.return_value.send_invoice_email = AsyncMock(
                return_value={"success": True, "message": "Email enviado"}
            )

            res = self.service._executar_integracoes_faturamento(
                pedido, xml_str, "PDF_B64"
            )

        self.assertEqual(len(res), 3)
        mock_tt_cls.assert_called_once_with(self.db, 1)
        mock_tt_cls.return_value.upload_xml.assert_called_once_with(
            order_id="TT_1",
            xml_content=xml_str,
            chave_acesso=pedido.chave_acesso,
            numero_nf=pedido.numero_nf,
            package_id="PKG_1",
        )
        self.assertEqual(
            self.service._last_tiktok_res,
            {"success": True, "message": "XML transmitido com sucesso!"},
        )
        self.assertTrue(pedido.tiktok_xml_enviado)

    def test_executar_integracoes_extracts_tiktok_id_from_observacao_and_handles_exception(self):
        pedido_obs = _make_mock_pedido(
            origem_venda="Outro",
            tiktok_order_id=None,
            tiktok_package_id=None,
            observacao="Pedido importado via integracao | ID Tiktok: TT_OBS_9",
        )
        xml_str = "<nfeProc><NFe/></nfeProc>"

        with patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.nfe_service.TiktokService") as mock_tt_cls, \
             patch("app.core.service.nfe_service.ElasticEmailService") as mock_email_cls:
            mock_settings.ENVIRONMENT = "production"
            mock_tt_cls.return_value.upload_xml.return_value = {
                "status": "success",
                "message": "Enviado",
            }
            mock_email_cls.return_value.send_invoice_email = AsyncMock(
                return_value={"success": True}
            )

            self.service._executar_integracoes_faturamento(pedido_obs, xml_str, "PDF")

        mock_tt_cls.return_value.upload_xml.assert_called_once_with(
            order_id="TT_OBS_9",
            xml_content=xml_str,
            chave_acesso=pedido_obs.chave_acesso,
            numero_nf=pedido_obs.numero_nf,
            package_id=None,
        )
        self.assertTrue(self.service._last_tiktok_res["success"])
        self.assertTrue(pedido_obs.tiktok_xml_enviado)
        self.assertEqual(pedido_obs.tiktok_order_id, "TT_OBS_9")

        # Exception during upload_xml in production must not propagate
        pedido_err = _make_mock_pedido(
            origem_venda="Tiktok Shop",
            tiktok_order_id="TT_ERR",
        )
        with patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.nfe_service.TiktokService") as mock_tt_cls, \
             patch("app.core.service.nfe_service.ElasticEmailService") as mock_email_cls:
            mock_settings.ENVIRONMENT = "production"
            mock_tt_cls.return_value.upload_xml.side_effect = RuntimeError("Timeout TikTok")
            mock_email_cls.return_value.send_invoice_email = AsyncMock(
                return_value={"success": True}
            )

            res = self.service._executar_integracoes_faturamento(pedido_err, xml_str, "PDF")

        self.assertEqual(len(res), 3)
        self.assertFalse(self.service._last_tiktok_res["success"])
        self.assertIn("Timeout TikTok", self.service._last_tiktok_res["message"])

    def test_executar_integracoes_production_error_and_missing_id(self):
        pedido_api_err = _make_mock_pedido(origem_venda="Tiktok Shop", tiktok_order_id="TT_2")
        with patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.nfe_service.TiktokService") as mock_tt_cls, \
             patch("app.core.service.nfe_service.ElasticEmailService") as mock_email_cls:
            mock_settings.ENVIRONMENT = "production"
            mock_tt_cls.return_value.upload_xml.return_value = {
                "status": "error",
                "message": "Package ID inválido",
            }
            mock_email_cls.return_value.send_invoice_email = AsyncMock(
                return_value={"success": True}
            )
            self.service._executar_integracoes_faturamento(pedido_api_err, "<NFe/>", "PDF")

        self.assertFalse(self.service._last_tiktok_res["success"])
        self.assertIn("Package ID inválido", self.service._last_tiktok_res["message"])

        pedido_no_id = _make_mock_pedido(
            origem_venda="Tiktok Shop",
            tiktok_order_id=None,
            observacao="Sem ID aqui",
        )
        with patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.nfe_service.ElasticEmailService") as mock_email_cls:
            mock_settings.ENVIRONMENT = "production"
            mock_email_cls.return_value.send_invoice_email = AsyncMock(
                return_value={"success": True}
            )
            self.service._executar_integracoes_faturamento(pedido_no_id, "<NFe/>", "PDF")

        self.assertEqual(
            self.service._last_tiktok_res,
            {
                "success": False,
                "message": "ID do pedido TikTok Shop não encontrado para envio do XML.",
            },
        )

    def test_emitir_nfe_already_authorized_returns_tiktok_and_guards_expedicao(self):
        pedido = _make_mock_pedido(
            status_sefaz="100 - Autorizado",
            xml_autorizado="<nfeProc/>",
            pdf_danfe="PDF_B64",
            situacao=PedidoSituacaoEnum.faturamento,
        )
        self.db.query.return_value.filter.return_value.first.return_value = pedido

        # Failure in TikTok must keep pedido out of expedicao and return tiktok key
        def fake_fail(*args, **kwargs):
            self.service._last_tiktok_res = {"success": False, "message": "Falha TikTok"}
            return (None, None, {"success": True})

        self.service._executar_integracoes_faturamento = MagicMock(side_effect=fake_fail)
        res_fail = self.service.emitir_nfe(700)
        self.assertEqual(res_fail["tiktok"], {"success": False, "message": "Falha TikTok"})
        self.assertEqual(pedido.situacao, PedidoSituacaoEnum.faturamento)

        # Success in TikTok moves pedido to expedicao
        def fake_ok(*args, **kwargs):
            self.service._last_tiktok_res = {"success": True, "message": "OK"}
            return (None, None, {"success": True})

        self.service._executar_integracoes_faturamento = MagicMock(side_effect=fake_ok)
        res_ok = self.service.emitir_nfe(700)
        self.assertEqual(res_ok["tiktok"], {"success": True, "message": "OK"})
        self.assertEqual(pedido.situacao, PedidoSituacaoEnum.expedicao)

    def test_non_tiktok_order_resets_last_tiktok_res_to_none(self):
        self.service._last_tiktok_res = {"success": True, "message": "stale"}
        pedido = _make_mock_pedido(
            origem_venda="Balcão",
            tiktok_order_id=None,
            tiktok_package_id=None,
            observacao="Venda direta",
        )
        with patch("app.core.service.nfe_service.settings") as mock_settings:
            mock_settings.ENVIRONMENT = "development"
            res = self.service._executar_integracoes_faturamento(pedido, "<NFe/>", "PDF")

        self.assertEqual(len(res), 3)
        self.assertIsNone(self.service._last_tiktok_res)

        # Also verify emitir_nfe resets stale _last_tiktok_res before calling _executar_integracoes_faturamento
        pedido_auth = _make_mock_pedido(
            origem_venda="Balcão",
            tiktok_order_id=None,
            status_sefaz="100 - Autorizado",
            xml_autorizado="<nfeProc/>",
            pdf_danfe="PDF_B64",
        )
        self.db.query.return_value.filter.return_value.first.return_value = pedido_auth
        self.service._last_tiktok_res = {"success": False, "message": "stale error"}
        self.service._executar_integracoes_faturamento = MagicMock(
            return_value=(None, None, {"success": True})
        )
        out = self.service.emitir_nfe(700)
        self.assertIsNone(out["tiktok"])
        self.assertEqual(pedido_auth.situacao, PedidoSituacaoEnum.expedicao)


if __name__ == "__main__":
    unittest.main()
