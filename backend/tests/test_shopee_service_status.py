import unittest
from unittest.mock import MagicMock, patch
from datetime import datetime, timezone, timedelta
import requests
from app.core.service.shopee_service import ShopeeService
from app.core.db import models

class TestShopeeServiceStatus(unittest.TestCase):
    def setUp(self):
        self.mock_db = MagicMock()
        self.mock_config = MagicMock()
        self.mock_config.partner_id = "12345"
        self.mock_config.partner_key = "secret_key"
        self.mock_config.shop_id = "99999"
        self.mock_config.access_token = "valid_token"
        self.mock_config.token_expires_at = datetime.now(timezone.utc).replace(year=2030)
        self.mock_config.environment = "production"
        self.mock_config.regras_atualizacao_status = []
        
        self.mock_db.query.return_value.filter.return_value.first.return_value = self.mock_config
        self.service = ShopeeService(self.mock_db, id_empresa=1)

    @patch("requests.post")
    def test_update_tracking_status_delivery_done_payload(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"error": "", "message": "success"}
        mock_post.return_value = mock_resp

        service = ShopeeService(self.mock_db, id_empresa=1)
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 10
        pedido.shopee_order_sn = "241012DCXHJUIKJ"
        pedido.shopee_historico = []

        res = service.update_tracking_status(
            order_sn="241012DCXHJUIKJ",
            logistics_status="logistics_delivery_done",
            pedido=pedido
        )

        self.assertTrue(res.get("success"), f"Expected success=True, got {res}")
        self.assertEqual(res.get("status"), "success")
        # Check payload sent to Shopee API
        called_args, called_kwargs = mock_post.call_args
        sent_json = called_kwargs.get("json", {})
        self.assertEqual(sent_json.get("order_sn"), "241012DCXHJUIKJ")
        self.assertEqual(sent_json.get("logistics_status"), "logistics_delivery_done")

    @patch("requests.post")
    def test_update_tracking_status_integrated_channel_error(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 400
        mock_resp.json.return_value = {
            "error": "error_param",
            "message": "logistics channel not support this action"
        }
        mock_post.return_value = mock_resp

        service = ShopeeService(self.mock_db, id_empresa=1)
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 10
        pedido.shopee_order_sn = "241012DCXHJUIKJ"
        pedido.shopee_historico = []

        res = service.update_tracking_status(
            order_sn="241012DCXHJUIKJ",
            logistics_status="logistics_delivery_done",
            pedido=pedido,
            is_manual=True
        )

        self.assertFalse(res.get("success"), "Manual update on integrated channel must fail")
        self.assertTrue(res.get("is_ssl_channel"), "Should be detected as integrated logistics channel")
        self.assertIn("Logística Integrada", res.get("message"))

    @patch.object(ShopeeService, "get_shopee_order_detail", return_value={"order_status": "SHIPPED"})
    @patch.object(ShopeeService, "arrange_shipment", return_value={"status": "success"})
    @patch.object(ShopeeService, "update_tracking_status")
    def test_update_shopee_order_status_shipped(self, mock_update_tracking, mock_arrange, mock_detail):
        mock_update_tracking.return_value = {"success": True, "status": "success", "message": "Coletado"}

        service = ShopeeService(self.mock_db, id_empresa=1)
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 10
        pedido.shopee_order_sn = "241012DCXHJUIKJ"
        pedido.shopee_historico = []
        pedido.situacao = "faturamento"

        res = service.update_shopee_order_status(pedido=pedido, target_status="SHIPPED")

        self.assertTrue(res.get("success"))
        mock_arrange.assert_called_once()
        mock_update_tracking.assert_called_once()

    @patch("app.core.service.shopee_service.requests.post")
    def test_update_tracking_status_response_update_result_failed(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "error": "",
            "message": "",
            "response": {"update_result": "failed"},
        }
        mock_resp.text = '{"error":"","message":"","response":{"update_result":"failed"}}'
        mock_post.return_value = mock_resp

        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 10
        pedido.shopee_order_sn = "261130MGE2BC9N"
        pedido.shopee_order_status = "SHIPPED"
        pedido.shopee_historico = []
        pedido.data_entrega = None
        pedido.data_finalizacao = None

        res = self.service.update_tracking_status(
            order_sn="261130MGE2BC9N",
            logistics_status="logistics_delivery_done",
            pedido=pedido,
            is_manual=False,
        )

        self.assertFalse(res["success"])
        self.assertEqual(res["status"], "warning")
        self.assertEqual(pedido.shopee_order_status, "SHIPPED")
        self.assertIsNone(pedido.data_entrega)
        self.assertIsNone(pedido.data_finalizacao)
        self.assertFalse(pedido.shopee_historico[-1]["sucesso"])

    def test_update_shopee_order_status_blocks_readonly_statuses(self):
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 11
        pedido.shopee_order_sn = "261130READONLY"
        pedido.shopee_order_status = "READY_TO_SHIP"
        pedido.shopee_historico = []
        pedido.situacao = models.PedidoSituacaoEnum.expedicao

        res = self.service.update_shopee_order_status(pedido, target_status="CANCELLED", is_manual=True)

        self.assertFalse(res["success"])
        self.assertEqual(res["status"], "error")
        self.assertEqual(pedido.shopee_order_status, "READY_TO_SHIP")
        self.assertTrue(len(pedido.shopee_historico) >= 1)
        self.assertFalse(pedido.shopee_historico[-1]["sucesso"])

    @patch.object(ShopeeService, "get_shopee_order_detail", return_value={"order_status": "SHIPPED"})
    @patch.object(ShopeeService, "update_tracking_status")
    @patch.object(ShopeeService, "arrange_shipment")
    def test_manual_target_status_not_overridden_by_default_status(self, mock_arrange, mock_track, _mock_detail):
        mock_arrange.return_value = {"status": "success", "message": "ok"}
        mock_track.return_value = {"success": True, "status": "success", "message": "ok"}

        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 12
        pedido.shopee_order_sn = "261130MANUAL01"
        pedido.shopee_order_status = "READY_TO_SHIP"
        pedido.situacao = models.PedidoSituacaoEnum.entregue
        pedido.status_intelipost = "Entregue"
        pedido.data_despacho = None
        pedido.data_entrega = None
        pedido.data_finalizacao = None

        res = self.service.update_shopee_order_status(pedido, target_status="SHIPPED", is_manual=True)

        self.assertTrue(res["success"])
        self.assertEqual(res["target_status"], "SHIPPED")
        mock_arrange.assert_called_once()
        mock_track.assert_called_once_with(
            order_sn="261130MANUAL01",
            logistics_status="logistics_pickup_done",
            pedido=pedido,
            is_manual=True,
        )

    @patch("app.core.service.shopee_service.requests.post")
    def test_ssl_channel_does_not_mutate_delivery_dates(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"error": "logistics.error", "message": "logistics channel not support this action"}
        mock_resp.text = "error"
        mock_post.return_value = mock_resp

        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 13
        pedido.shopee_order_sn = "261130SSL001"
        pedido.shopee_historico = []
        pedido.data_entrega = None
        pedido.data_finalizacao = None

        res = self.service.update_tracking_status(
            order_sn="261130SSL001",
            logistics_status="logistics_delivery_done",
            pedido=pedido,
            is_manual=False,
        )

        self.assertFalse(res["success"])
        self.assertEqual(res["status"], "info")
        self.assertIsNone(pedido.data_entrega)
        self.assertIsNone(pedido.data_finalizacao)

    @patch("app.core.service.shopee_service.requests.post")
    def test_force_refresh_token_double_check_skips_http_when_already_refreshed(self, mock_post):
        self.mock_config.refresh_token = "refresh_tok"
        self.mock_config.token_expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)

        def simulate_other_thread_refresh(cfg):
            cfg.access_token = "refreshed_by_peer"
            cfg.token_expires_at = datetime.now(timezone.utc) + timedelta(hours=3)

        self.mock_db.refresh.side_effect = simulate_other_thread_refresh

        token = self.service.force_refresh_token()

        self.assertEqual(token, "refreshed_by_peer")
        mock_post.assert_not_called()

    @patch("app.core.service.shopee_service.time.sleep")
    @patch("app.core.service.shopee_service.requests.get")
    def test_request_with_retry_retries_on_timeout_and_5xx(self, mock_get, mock_sleep):
        resp_500 = MagicMock()
        resp_500.status_code = 502
        resp_200 = MagicMock()
        resp_200.status_code = 200

        mock_get.side_effect = [requests.Timeout("timed out"), resp_500, resp_200]

        resp = self.service._request_with_retry("GET", "https://example.com", timeout=5.0)

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(mock_get.call_count, 3)
        self.assertEqual(mock_sleep.call_count, 2)
        mock_sleep.assert_any_call(0.5)
        mock_sleep.assert_any_call(1.0)

    @patch.object(ShopeeService, "get_shopee_order_detail")
    def test_update_shopee_order_status_skips_before_get_order_detail_when_no_target(self, mock_detail):
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 14
        pedido.shopee_order_sn = "261130NOTARGET"
        pedido.shopee_order_status = "READY_TO_SHIP"
        pedido.situacao = "orcamento"
        pedido.status_intelipost = None

        res = self.service.update_shopee_order_status(pedido, target_status=None, is_manual=False)

        self.assertTrue(res["success"])
        self.assertEqual(res["status"], "skipped")
        mock_detail.assert_not_called()

    @patch.object(ShopeeService, "get_shopee_order_detail")
    @patch.object(ShopeeService, "update_tracking_status")
    @patch.object(ShopeeService, "arrange_shipment")
    def test_update_shopee_order_status_blocks_when_current_status_is_readonly(self, mock_arrange, mock_track, mock_detail):
        pedido_cancelled = MagicMock(spec=models.Pedido)
        pedido_cancelled.id = 15
        pedido_cancelled.shopee_order_sn = "261130CURRRO1"
        pedido_cancelled.shopee_order_status = "CANCELLED"
        pedido_cancelled.shopee_historico = []
        pedido_cancelled.situacao = models.PedidoSituacaoEnum.despachado

        res_auto = self.service.update_shopee_order_status(pedido_cancelled, target_status="SHIPPED", is_manual=False)

        self.assertFalse(res_auto["success"])
        self.assertEqual(res_auto["status"], "skipped")
        self.assertEqual(pedido_cancelled.shopee_order_status, "CANCELLED")
        mock_arrange.assert_not_called()
        mock_track.assert_not_called()
        mock_detail.assert_not_called()

        pedido_unpaid = MagicMock(spec=models.Pedido)
        pedido_unpaid.id = 16
        pedido_unpaid.shopee_order_sn = "261130CURRRO2"
        pedido_unpaid.shopee_order_status = "UNPAID"
        pedido_unpaid.shopee_historico = []
        pedido_unpaid.situacao = models.PedidoSituacaoEnum.expedicao

        res_manual = self.service.update_shopee_order_status(pedido_unpaid, target_status="READY_TO_SHIP", is_manual=True)

        self.assertFalse(res_manual["success"])
        self.assertEqual(res_manual["status"], "error")
        self.assertEqual(pedido_unpaid.shopee_order_status, "UNPAID")
        self.assertEqual(len(pedido_unpaid.shopee_historico), 1)
        self.assertFalse(pedido_unpaid.shopee_historico[0]["sucesso"])

    @patch.object(ShopeeService, "update_tracking_status")
    def test_update_shopee_order_status_propagates_delivery_info_and_warning(self, mock_track):
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 17
        pedido.shopee_order_sn = "261130DELPROP"
        pedido.shopee_order_status = "SHIPPED"
        pedido.situacao = models.PedidoSituacaoEnum.entregue
        pedido.status_intelipost = "Entregue"

        mock_track.return_value = {"success": False, "status": "info", "message": "Logística integrada"}
        res_info = self.service.update_shopee_order_status(pedido, target_status="COMPLETED", is_manual=False)
        self.assertFalse(res_info["success"])
        self.assertEqual(res_info["status"], "info")

        mock_track.return_value = {"success": False, "status": "warning", "message": "update_result=failed"}
        res_warn = self.service.update_shopee_order_status(pedido, target_status="COMPLETED", is_manual=False)
        self.assertFalse(res_warn["success"])
        self.assertEqual(res_warn["status"], "warning")

    @patch.object(ShopeeService, "get_shopee_order_detail", return_value={"order_status": "SHIPPED"})
    @patch.object(ShopeeService, "update_tracking_status", return_value={"success": True, "status": "success", "message": "ok"})
    @patch.object(ShopeeService, "arrange_shipment", return_value={"status": "success", "message": "ok"})
    def test_whitespace_target_status_treated_as_empty_in_auto_mode(self, mock_arrange, mock_track, _mock_detail):
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 18
        pedido.shopee_order_sn = "261130WS001"
        pedido.shopee_order_status = "READY_TO_SHIP"
        pedido.situacao = models.PedidoSituacaoEnum.despachado
        pedido.status_intelipost = None
        pedido.data_despacho = None

        res = self.service.update_shopee_order_status(pedido, target_status="   ", is_manual=False)

        self.assertTrue(res["success"])
        self.assertEqual(res["target_status"], "SHIPPED")
        mock_arrange.assert_called_once()
        mock_track.assert_called_once()

if __name__ == '__main__':
    unittest.main()
