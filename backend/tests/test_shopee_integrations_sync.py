import os
import sys
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from fastapi import FastAPI

if os.path.abspath("backend") not in sys.path:
    sys.path.insert(0, os.path.abspath("backend"))

from app.api.dependencies import get_current_active_user
from app.api.v1.endpoints import shopee as shopee_ep
from app.core.db import models
from app.core.db.database import get_db
from app.core.db.models import (
    EmpresaCRTEnum,
    PedidoSituacaoEnum,
    RegraTipoOperacaoEnum,
)
from app.core.error_codes import NfeErrorCode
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
    pedido.id = 800
    pedido.id_sequencial = 800
    pedido.id_empresa = 1
    pedido.origem_venda = "Shopee"
    pedido.observacao = ""
    pedido.shopee_order_sn = "241215SHOPEE800"
    pedido.shopee_order_status = "READY_TO_SHIP"
    pedido.shopee_tracking_number = "SHPTRK800"
    pedido.shopee_xml_enviado = False
    pedido.tiktok_order_id = None
    pedido.tiktok_package_id = None
    pedido.tiktok_xml_enviado = False
    pedido.meli_order_id = None
    pedido.meli_pack_id = None
    pedido.meli_shipment_id = None
    pedido.transportadora = None
    pedido.id_transportadora = None
    pedido.delivery_method_id_intelipost = None
    pedido.quote_id = None
    pedido.intelipost_criado = False
    pedido.status_intelipost = "Em trânsito"
    pedido.intelipost_tracking_code = "INT800"
    pedido.intelipost_tracking_url = "https://track.test/800"
    pedido.rastreio_enviado = False
    pedido.email_enviado = False
    pedido.chave_acesso = "41261147515765000128550010000008001123456789"
    pedido.numero_nf = "800"
    pedido.data_nf = date(2026, 12, 15)
    pedido.situacao = PedidoSituacaoEnum.faturamento
    pedido.tipo_operacao = RegraTipoOperacaoEnum.revenda
    pedido.status_sefaz = None
    pedido.xml_autorizado = None
    pedido.pdf_danfe = None
    for k, v in overrides.items():
        setattr(pedido, k, v)
    return pedido


class TestShopeeManualEndpoints(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(shopee_ep.router, prefix="/api/v1")

        self.pedido = _make_mock_pedido(id=10, id_sequencial=10)
        self.mock_db = MagicMock()
        self.mock_db.query.return_value.filter.return_value.first.return_value = self.pedido

        self.app.dependency_overrides[get_db] = lambda: self.mock_db
        self.app.dependency_overrides[get_current_active_user] = lambda: SimpleNamespace(
            id=1, id_empresa=1, perfil="admin", permissoes={}
        )

    def tearDown(self):
        self.app.dependency_overrides.clear()

    async def test_atualizar_status_calls_is_manual_true_and_uses_res_success(self):
        with patch("app.api.v1.endpoints.shopee.ShopeeService") as mock_svc_cls:
            mock_svc_cls.return_value.update_shopee_order_status.return_value = {
                "success": True,
                "status": "success",
                "message": "Status atualizado",
            }
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://test",
            ) as client:
                resp = await client.post("/api/v1/shopee/pedidos/10/atualizar-status")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["success"])
        mock_svc_cls.return_value.update_shopee_order_status.assert_called_once_with(
            pedido=self.pedido, target_status=None, is_manual=True
        )

    async def test_atualizar_status_returns_false_when_service_returns_info_false(self):
        with patch("app.api.v1.endpoints.shopee.ShopeeService") as mock_svc_cls:
            mock_svc_cls.return_value.update_shopee_order_status.return_value = {
                "success": False,
                "status": "info",
                "message": "Sem regra aplicável",
            }
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://test",
            ) as client:
                resp = await client.post("/api/v1/shopee/pedidos/10/atualizar-status")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertFalse(body["success"])
        mock_svc_cls.return_value.update_shopee_order_status.assert_called_once_with(
            pedido=self.pedido, target_status=None, is_manual=True
        )

    async def test_confirmar_entrega_calls_is_manual_true_and_returns_false_on_info(self):
        with patch("app.api.v1.endpoints.shopee.ShopeeService") as mock_svc_cls:
            mock_svc_cls.return_value.update_shopee_order_status.return_value = {
                "success": False,
                "status": "info",
                "message": "Pedido ainda não elegível para confirmação",
            }
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://test",
            ) as client:
                resp = await client.post("/api/v1/shopee/pedidos/10/confirmar-entrega")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIs(body["success"], False)
        mock_svc_cls.return_value.update_shopee_order_status.assert_called_once_with(
            pedido=self.pedido, target_status="COMPLETED", is_manual=True
        )


class TestIntelipostShopeeSyncCache(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.api.v1.endpoints.intelipost import _LAST_SYNCED_STATE

        _LAST_SYNCED_STATE.clear()

    def tearDown(self):
        from app.api.v1.endpoints.intelipost import _LAST_SYNCED_STATE

        _LAST_SYNCED_STATE.clear()

    def test_run_shopee_sync_sync_warning_returns_false_and_does_not_cache(self):
        from app.api.v1.endpoints.intelipost import (
            _LAST_SYNCED_STATE,
            _run_shopee_sync_sync,
        )

        pedido = _make_mock_pedido(
            id=801,
            situacao=PedidoSituacaoEnum.despachado,
            status_intelipost="Despachado",
            shopee_order_status="PROCESSED",
            rastreio_enviado=False,
        )
        mock_session = MagicMock()
        mock_session.query.return_value.filter.return_value.first.return_value = pedido

        mock_shopee_svc = MagicMock()
        mock_shopee_svc.update_shopee_order_status.return_value = {
            "success": False,
            "status": "warning",
            "message": "Falha temporária na Shopee",
        }

        with patch("app.core.db.database.SessionLocal", return_value=mock_session), \
             patch("app.core.service.shopee_service.ShopeeService", return_value=mock_shopee_svc):
            result = _run_shopee_sync_sync(801, 1, None)

        self.assertIs(result, False)
        mock_shopee_svc.update_shopee_order_status.assert_called_once_with(pedido, is_manual=False)
        self.assertNotIn(("shopee", 801), _LAST_SYNCED_STATE)
        mock_session.close.assert_called_once()

    def test_run_shopee_sync_sync_success_caches_state_with_shopee_status_and_rastreio(self):
        from app.api.v1.endpoints.intelipost import (
            _LAST_SYNCED_STATE,
            _run_shopee_sync_sync,
        )

        pedido = _make_mock_pedido(
            id=802,
            situacao=PedidoSituacaoEnum.despachado,
            status_intelipost="Despachado",
            intelipost_tracking_code="TRK802",
            intelipost_tracking_url="https://track.test/802",
            shopee_order_status="SHIPPED",
            rastreio_enviado=True,
        )
        mock_session = MagicMock()
        mock_session.query.return_value.filter.return_value.first.return_value = pedido

        mock_shopee_svc = MagicMock()
        mock_shopee_svc.update_shopee_order_status.return_value = {
            "success": True,
            "status": "success",
            "message": "Sincronizado",
        }

        with patch("app.core.db.database.SessionLocal", return_value=mock_session), \
             patch("app.core.service.shopee_service.ShopeeService", return_value=mock_shopee_svc):
            result = _run_shopee_sync_sync(802, 1, None)

        self.assertIs(result, True)
        self.assertIn(("shopee", 802), _LAST_SYNCED_STATE)
        cached = _LAST_SYNCED_STATE[("shopee", 802)]
        self.assertIn("SHIPPED", cached)
        self.assertIn(True, cached)
        self.assertEqual(len(cached), 6)

        # Second call with identical state must be ignored as duplicate (returns False)
        with patch("app.core.db.database.SessionLocal", return_value=mock_session), \
             patch("app.core.service.shopee_service.ShopeeService", return_value=mock_shopee_svc):
            dup_result = _run_shopee_sync_sync(802, 1, None)
        self.assertIs(dup_result, False)

        # Changing shopee_order_status invalidates cache match
        pedido.shopee_order_status = "COMPLETED"
        with patch("app.core.db.database.SessionLocal", return_value=mock_session), \
             patch("app.core.service.shopee_service.ShopeeService", return_value=mock_shopee_svc):
            changed_result = _run_shopee_sync_sync(802, 1, None)
        self.assertIs(changed_result, True)

    def test_run_shopee_sync_sync_tracking_error_returns_false_and_skips_cache(self):
        from app.api.v1.endpoints.intelipost import (
            _LAST_SYNCED_STATE,
            _run_shopee_sync_sync,
        )

        pedido = _make_mock_pedido(
            id=803,
            situacao=PedidoSituacaoEnum.despachado,
            status_intelipost="Despachado",
            shopee_order_status="PROCESSED",
            rastreio_enviado=False,
        )
        mock_session = MagicMock()
        mock_session.query.return_value.filter.return_value.first.return_value = pedido

        mock_shopee_svc = MagicMock()
        mock_shopee_svc.update_shopee_order_status.return_value = {
            "success": True,
            "status": "success",
        }
        mock_shopee_svc.send_shopee_tracking_link.return_value = {
            "success": False,
            "status": "error",
            "message": "Erro ao enviar rastreio",
        }

        with patch("app.core.db.database.SessionLocal", return_value=mock_session), \
             patch("app.core.service.shopee_service.ShopeeService", return_value=mock_shopee_svc):
            result = _run_shopee_sync_sync(803, 1, "https://track.test/803")

        self.assertIs(result, False)
        mock_shopee_svc.send_shopee_tracking_link.assert_called_once_with(pedido, "https://track.test/803")
        self.assertNotIn(("shopee", 803), _LAST_SYNCED_STATE)

    async def test_sync_shopee_order_background_propagates_bool_to_reconciliacao(self):
        from app.api.v1.endpoints.intelipost import (
            _LAST_POLLED_AT,
            _sync_shopee_order_background,
            reconciliar_pedidos_intelipost_em_aberto,
        )

        with patch("app.api.v1.endpoints.intelipost._run_shopee_sync_sync", return_value=False):
            bg_false = await _sync_shopee_order_background(804, 1, None)
        self.assertIs(bg_false, False)

        with patch("app.api.v1.endpoints.intelipost._run_shopee_sync_sync", return_value=True):
            bg_true = await _sync_shopee_order_background(804, 1, None)
        self.assertIs(bg_true, True)

        _LAST_POLLED_AT.clear()
        pedido = _make_mock_pedido(
            id=805,
            id_sequencial=805,
            id_empresa=1,
            id_pedido_intelipost="VAR805N",
            situacao=PedidoSituacaoEnum.despachado,
            status_intelipost="Em trânsito",
            intelipost_historico=[],
            data_finalizacao=None,
            data_entrega=None,
            data_despacho=None,
        )
        mock_db = MagicMock()
        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [pedido]

        mock_cfg_query = MagicMock()
        mock_cfg_query.filter.return_value = mock_cfg_query
        mock_cfg_query.first.return_value = ("intelipost_tracking_url",)

        def query_side_effect(model_or_col):
            if model_or_col is models.Pedido:
                return mock_query
            return mock_cfg_query

        mock_db.query.side_effect = query_side_effect

        mock_svc = MagicMock()
        mock_svc.consultar_pedido_envio = AsyncMock(
            return_value={
                "id": 901,
                "order_number": "VAR805N",
                "shipment_order_volume_array": [
                    {
                        "shipment_order_volume_state": "DELIVERED",
                        "shipment_order_volume_state_localized": "Entregue",
                        "tracking_url": "https://track.test/VAR805N",
                        "event_date_iso": "2026-12-15T10:00:00Z",
                    }
                ],
            }
        )
        mock_svc.aclose = AsyncMock()

        with patch("app.api.v1.endpoints.intelipost.flag_modified"), \
             patch("app.api.v1.endpoints.intelipost.IntelipostService", return_value=mock_svc), \
             patch("app.api.v1.endpoints.intelipost._sync_shopee_order_background", new_callable=AsyncMock, return_value=False):
            res = await reconciliar_pedidos_intelipost_em_aberto(mock_db, id_empresa=1, limit=50)

        self.assertEqual(len(res["detalhes"]), 1)
        self.assertIs(res["detalhes"][0]["sincronizado_shopee"], False)


class TestNFeServiceShopeeSync(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.db.query.return_value.filter.return_value.first.return_value = None
        self.service = NFeService.__new__(NFeService)
        self.service.db = self.db
        self.service.id_empresa = 1
        self.service.empresa = _make_mock_empresa()

    def test_executar_integracoes_captures_shopee_upload_error_and_logs_error_code(self):
        pedido = _make_mock_pedido(
            origem_venda="Shopee",
            shopee_order_sn="241215SHOPEE900",
        )

        with patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.shopee_service.ShopeeService") as mock_shopee_cls, \
             patch("app.core.service.nfe_service.ElasticEmailService") as mock_email_cls, \
             patch("app.core.service.nfe_service.log_error") as mock_log_error:
            mock_settings.ENVIRONMENT = "production"
            mock_shopee_cls.return_value.upload_xml.return_value = {
                "status": "error",
                "message": "Erro na API da Shopee: timeout",
            }
            mock_email_cls.return_value.send_invoice_email = AsyncMock(
                return_value={"success": True, "message": "Email enviado"}
            )

            self.service._executar_integracoes_faturamento(pedido, "<NFe/>", "PDF_B64")

        self.assertIsNotNone(self.service._last_shopee_res)
        self.assertIs(self.service._last_shopee_res["success"], False)
        self.assertEqual(self.service._last_shopee_res["status"], "error")
        self.assertIn("timeout", self.service._last_shopee_res["message"])
        mock_log_error.assert_called()
        err_codes = [call.args[3] for call in mock_log_error.call_args_list if len(call.args) >= 4]
        self.assertIn(NfeErrorCode.TRANSMISSAO_SHOPEE_FAILED, err_codes)

    def test_emitir_nfe_does_not_block_expedicao_on_shopee_xml_error_and_syncs_status(self):
        pedido = _make_mock_pedido(
            id=850,
            id_sequencial=850,
            origem_venda="Shopee",
            shopee_order_sn="241215SHOPEE850",
            status_sefaz="100 - Autorizado",
            xml_autorizado="<nfeProc/>",
            pdf_danfe="PDF_B64",
            situacao=PedidoSituacaoEnum.faturamento,
        )
        def query_side_effect(model):
            q = MagicMock()
            if model is models.Pedido:
                q.filter.return_value.first.return_value = pedido
            else:
                q.filter.return_value.first.return_value = None
            return q

        self.db.query.side_effect = query_side_effect

        with patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.shopee_service.ShopeeService") as mock_shopee_cls, \
             patch("app.core.service.nfe_service.ElasticEmailService") as mock_email_cls, \
             patch("app.core.service.nfe_service.log_error") as mock_log_error:
            mock_settings.ENVIRONMENT = "production"
            mock_shopee_cls.return_value.upload_xml.return_value = {
                "status": "error",
                "message": "Falha upload XML Shopee",
            }
            mock_shopee_cls.return_value.update_shopee_order_status.return_value = {
                "success": True,
                "status": "success",
            }
            mock_email_cls.return_value.send_invoice_email = AsyncMock(
                return_value={"success": True, "message": "Email enviado"}
            )

            res = self.service.emitir_nfe(850)

        self.assertTrue(res["success"])
        self.assertIn("shopee", res)
        self.assertIs(res["shopee"]["success"], False)
        self.assertEqual(res["shopee"]["status"], "error")
        # Falha no upload_xml NAO deve bloquear transicao para expedicao
        self.assertEqual(pedido.situacao, PedidoSituacaoEnum.expedicao)
        # Deve disparar update_shopee_order_status(pedido, is_manual=False) apos avancar para expedicao
        mock_shopee_cls.return_value.update_shopee_order_status.assert_called_once_with(
            pedido, is_manual=False
        )
        err_codes = [call.args[3] for call in mock_log_error.call_args_list if len(call.args) >= 4]
        self.assertIn(NfeErrorCode.TRANSMISSAO_SHOPEE_FAILED, err_codes)

    def test_executar_integracoes_captures_shopee_upload_exception(self):
        pedido = _make_mock_pedido(
            origem_venda="Shopee",
            shopee_order_sn="241215SHOPEE901",
        )

        with patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.shopee_service.ShopeeService") as mock_shopee_cls, \
             patch("app.core.service.nfe_service.ElasticEmailService") as mock_email_cls, \
             patch("app.core.service.nfe_service.log_error") as mock_log_error:
            mock_settings.ENVIRONMENT = "production"
            mock_shopee_cls.return_value.upload_xml.side_effect = RuntimeError("connection reset")
            mock_email_cls.return_value.send_invoice_email = AsyncMock(
                return_value={"success": True, "message": "Email enviado"}
            )

            self.service._executar_integracoes_faturamento(pedido, "<NFe/>", "PDF_B64")

        self.assertEqual(
            self.service._last_shopee_res,
            {"success": False, "status": "error", "message": "connection reset"},
        )
        err_codes = [call.args[3] for call in mock_log_error.call_args_list if len(call.args) >= 4]
        self.assertIn(NfeErrorCode.TRANSMISSAO_SHOPEE_FAILED, err_codes)

    def test_emitir_nfe_handles_post_expedicao_shopee_status_exception(self):
        pedido = _make_mock_pedido(
            id=851,
            id_sequencial=851,
            origem_venda="Shopee",
            shopee_order_sn="241215SHOPEE851",
            status_sefaz="100 - Autorizado",
            xml_autorizado="<nfeProc/>",
            pdf_danfe="PDF_B64",
            situacao=PedidoSituacaoEnum.faturamento,
        )

        def query_side_effect(model):
            q = MagicMock()
            if model is models.Pedido:
                q.filter.return_value.first.return_value = pedido
            else:
                q.filter.return_value.first.return_value = None
            return q

        self.db.query.side_effect = query_side_effect

        with patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.shopee_service.ShopeeService") as mock_shopee_cls, \
             patch("app.core.service.nfe_service.ElasticEmailService") as mock_email_cls, \
             patch("app.core.service.nfe_service.log_error") as mock_log_error:
            mock_settings.ENVIRONMENT = "production"
            mock_shopee_cls.return_value.upload_xml.return_value = {
                "status": "success",
                "message": "XML OK",
            }
            mock_shopee_cls.return_value.update_shopee_order_status.side_effect = RuntimeError("sync boom")
            mock_email_cls.return_value.send_invoice_email = AsyncMock(
                return_value={"success": True, "message": "Email enviado"}
            )

            res = self.service.emitir_nfe(851)

        self.assertTrue(res["success"])
        self.assertTrue(res["shopee"]["success"])
        self.assertEqual(pedido.situacao, PedidoSituacaoEnum.expedicao)
        err_codes = [call.args[3] for call in mock_log_error.call_args_list if len(call.args) >= 4]
        self.assertIn(NfeErrorCode.TRANSMISSAO_SHOPEE_FAILED, err_codes)

    def test_emitir_nfe_logs_error_when_post_expedicao_shopee_status_returns_warning(self):
        pedido = _make_mock_pedido(
            id=852,
            id_sequencial=852,
            origem_venda="Shopee",
            shopee_order_sn="241215SHOPEE852",
            status_sefaz="100 - Autorizado",
            xml_autorizado="<nfeProc/>",
            pdf_danfe="PDF_B64",
            situacao=PedidoSituacaoEnum.faturamento,
        )

        def query_side_effect(model):
            q = MagicMock()
            if model is models.Pedido:
                q.filter.return_value.first.return_value = pedido
            else:
                q.filter.return_value.first.return_value = None
            return q

        self.db.query.side_effect = query_side_effect

        with patch("app.core.service.nfe_service.settings") as mock_settings, \
             patch("app.core.service.shopee_service.ShopeeService") as mock_shopee_cls, \
             patch("app.core.service.nfe_service.ElasticEmailService") as mock_email_cls, \
             patch("app.core.service.nfe_service.log_error") as mock_log_error:
            mock_settings.ENVIRONMENT = "production"
            mock_shopee_cls.return_value.upload_xml.return_value = {
                "status": "success",
                "message": "XML OK",
            }
            mock_shopee_cls.return_value.update_shopee_order_status.return_value = {
                "success": False,
                "status": "warning",
                "message": "Falha ao atualizar status na Shopee",
            }
            mock_email_cls.return_value.send_invoice_email = AsyncMock(
                return_value={"success": True, "message": "Email enviado"}
            )

            res = self.service.emitir_nfe(852)

        self.assertTrue(res["success"])
        self.assertTrue(res["shopee"]["success"])
        self.assertEqual(pedido.situacao, PedidoSituacaoEnum.expedicao)
        mock_shopee_cls.return_value.update_shopee_order_status.assert_called_once_with(
            pedido, is_manual=False
        )
        matching_calls = [
            call
            for call in mock_log_error.call_args_list
            if len(call.args) >= 4
            and call.args[2] == "_sincronizar_status_shopee_pos_faturamento"
            and call.args[3] == NfeErrorCode.TRANSMISSAO_SHOPEE_FAILED
        ]
        self.assertEqual(len(matching_calls), 1)


if __name__ == "__main__":
    unittest.main()
