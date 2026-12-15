import asyncio
import hashlib
import hmac
import json
import os
import unittest
from unittest.mock import MagicMock, patch
from datetime import date, datetime, timezone
from app.core.error_codes import ShopeeErrorCode
from app.core.service.shopee_service import ShopeeService
from app.core.db import models

class TestShopeeWebhook(unittest.TestCase):
    def setUp(self):
        self.mock_db = MagicMock()
        self.mock_config = MagicMock()
        self.mock_config.id_empresa = 1
        self.mock_config.partner_id = "12345"
        self.mock_config.partner_key = "secret_key"
        self.mock_config.shop_id = "99999"
        self.mock_config.access_token = "valid_token"
        self.mock_config.token_expires_at = datetime.now(timezone.utc).replace(year=2030)
        self.mock_config.environment = "production"
        
        self.mock_db.query.return_value.filter.return_value.first.return_value = self.mock_config

    def test_process_shopee_webhook_order_status_update(self):
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 42
        pedido.shopee_order_sn = "241012DCXHJUIKJ"
        pedido.shopee_order_status = "READY_TO_SHIP"
        pedido.shopee_historico = []
        pedido.data_despacho = None

        def query_side_effect(model_cls):
            mock_q = MagicMock()
            if model_cls == models.ShopeeConfiguracao:
                mock_q.filter.return_value.first.return_value = self.mock_config
            elif model_cls == models.Pedido:
                mock_q.filter.return_value.first.return_value = pedido
            return mock_q

        self.mock_db.query.side_effect = query_side_effect
        service = ShopeeService(self.mock_db, id_empresa=1)

        payload = {
            "shop_id": 99999,
            "code": 3,
            "timestamp": 1600000000,
            "data": {
                "ordersn": "241012DCXHJUIKJ",
                "status": "SHIPPED",
                "update_time": 1600000000
            }
        }

        result = service.process_shopee_webhook(payload)

        self.assertTrue(result.get("success"), f"Expected success=True, got {result}")
        self.assertEqual(pedido.shopee_order_status, "SHIPPED")
        self.assertIsNotNone(pedido.data_despacho, "data_despacho deve ser preenchida ao mudar para SHIPPED")
        self.assertTrue(len(pedido.shopee_historico) > 0, "Historico deve conter o registro do webhook")
        
        hist = pedido.shopee_historico[-1]
        self.assertIn("Webhook", hist["evento"])
        self.assertEqual(hist["origem"], "webhook_shopee")
        self.assertEqual(hist["status"], "SHIPPED")
        self.assertEqual(hist["status_shopee"], "SHIPPED")
        self.assertEqual(hist["status_retorno"], "success")
        self.assertTrue(hist["sucesso"])
        self.assertIn("payload", hist)
        self.assertEqual(hist["payload"], payload)
        self.assertIn("data_evento", hist)
        self.assertIn("comentario", hist)

    def test_process_shopee_webhook_tracking_update(self):
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 42
        pedido.shopee_order_sn = "241012DCXHJUIKJ"
        pedido.shopee_tracking_number = None
        pedido.shopee_historico = []

        def query_side_effect(model_cls):
            mock_q = MagicMock()
            if model_cls == models.ShopeeConfiguracao:
                mock_q.filter.return_value.first.return_value = self.mock_config
            elif model_cls == models.Pedido:
                mock_q.filter.return_value.first.return_value = pedido
            return mock_q

        self.mock_db.query.side_effect = query_side_effect
        service = ShopeeService(self.mock_db, id_empresa=1)

        payload = {
            "shop_id": 99999,
            "code": 4,
            "timestamp": 1600000000,
            "data": {
                "ordersn": "241012DCXHJUIKJ",
                "tracking_no": "BR9988776655",
                "logistics_status": "LOGISTICS_PICKUP_DONE"
            }
        }

        result = service.process_shopee_webhook(payload)

        self.assertTrue(result.get("success"))
        self.assertEqual(pedido.shopee_tracking_number, "BR9988776655")
        self.assertTrue(len(pedido.shopee_historico) > 0)
        hist = pedido.shopee_historico[-1]
        self.assertEqual(hist["origem"], "webhook_shopee")
        self.assertEqual(hist["tracking_code"], "BR9988776655")
        self.assertEqual(hist["logistics_status"], "LOGISTICS_PICKUP_DONE")

    def test_process_shopee_webhook_fallback_observacao(self):
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 99
        pedido.shopee_order_sn = None
        pedido.observacao = "Pedido Shopee 241012DCXHJUIKJ importado"
        pedido.shopee_historico = []

        mock_pedido_q = MagicMock()
        mock_pedido_q.filter.return_value.first.side_effect = [None, pedido]

        def query_side_effect(model_cls):
            if model_cls == models.ShopeeConfiguracao:
                mock_q = MagicMock()
                mock_q.filter.return_value.first.return_value = self.mock_config
                return mock_q
            elif model_cls == models.Pedido:
                return mock_pedido_q
            return MagicMock()

        self.mock_db.query.side_effect = query_side_effect
        service = ShopeeService(self.mock_db, id_empresa=1)

        payload = {
            "shop_id": 99999,
            "code": 3,
            "data": {
                "ordersn": "241012DCXHJUIKJ",
                "status": "COMPLETED"
            }
        }

        result = service.process_shopee_webhook(payload)
        self.assertTrue(result.get("success"))
        self.assertEqual(pedido.shopee_order_sn, "241012DCXHJUIKJ")
        self.assertEqual(pedido.shopee_order_status, "COMPLETED")
        self.assertTrue(len(pedido.shopee_historico) > 0)

    @patch("app.core.service.shopee_service.ShopeeService.process_shopee_webhook")
    def test_webhook_http_endpoint(self, mock_process):
        mock_process.return_value = {"success": True, "order_sn": "241012DCXHJUIKJ"}
        from fastapi.testclient import TestClient
        from app.main import app
        from app.core.db.database import get_db

        def override_get_db():
            mock_session = MagicMock()
            mock_session.query.return_value.filter.return_value.first.return_value = self.mock_config
            yield mock_session

        app.dependency_overrides[get_db] = override_get_db
        try:
            import asyncio
            from httpx import ASGITransport, AsyncClient

            async def _run_test():
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
                    return await ac.post("/api/v1/shopee/webhook", json={
                        "shop_id": 99999,
                        "code": 3,
                        "data": {"ordersn": "241012DCXHJUIKJ", "status": "SHIPPED"}
                    })

            response = asyncio.run(_run_test())
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json().get("message"), "success")
            mock_process.assert_called_once()
        finally:
            app.dependency_overrides.clear()

    def _post_webhook_raw(self, raw_body: bytes, headers: dict = None):
        from app.main import app
        from app.core.db.database import get_db
        from httpx import ASGITransport, AsyncClient

        def override_get_db():
            mock_session = MagicMock()
            mock_session.query.return_value.filter.return_value.first.return_value = self.mock_config
            yield mock_session

        app.dependency_overrides[get_db] = override_get_db
        try:
            async def _run_test():
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
                    req_headers = {"Content-Type": "application/json"}
                    if headers:
                        req_headers.update(headers)
                    return await ac.post("/api/v1/shopee/webhook", content=raw_body, headers=req_headers)

            return asyncio.run(_run_test())
        finally:
            app.dependency_overrides.clear()

    @patch("app.core.service.shopee_service.ShopeeService.process_shopee_webhook")
    def test_webhook_http_valid_hmac_signature_returns_200(self, mock_process):
        mock_process.return_value = {"success": True, "order_sn": "241012DCXHJUIKJ"}
        payload = {
            "shop_id": 99999,
            "code": 3,
            "data": {"ordersn": "241012DCXHJUIKJ", "status": "SHIPPED"},
        }
        raw_body = json.dumps(payload).encode("utf-8")
        callback_url = "http://testserver/api/v1/shopee/webhook"
        signature = hmac.new(
            b"secret_key",
            callback_url.encode("utf-8") + b"|" + raw_body,
            hashlib.sha256,
        ).hexdigest()

        self.assertTrue(
            ShopeeService.verify_webhook_signature("secret_key", callback_url, raw_body, signature)
        )
        self.assertFalse(
            ShopeeService.verify_webhook_signature("secret_key", callback_url, raw_body, "invalid")
        )

        response = self._post_webhook_raw(raw_body, headers={"Authorization": signature})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json().get("message"), "success")
        mock_process.assert_called_once_with(payload)

    @patch("app.core.service.shopee_service.ShopeeService.process_shopee_webhook")
    def test_webhook_http_invalid_hmac_signature_returns_401(self, mock_process):
        payload = {
            "shop_id": 99999,
            "code": 3,
            "data": {"ordersn": "241012DCXHJUIKJ", "status": "SHIPPED"},
        }
        raw_body = json.dumps(payload).encode("utf-8")

        response = self._post_webhook_raw(raw_body, headers={"Authorization": "bad_sig"})
        self.assertEqual(response.status_code, 401)
        mock_process.assert_not_called()

    @patch("app.api.v1.endpoints.shopee.log_warning")
    @patch("app.core.service.shopee_service.ShopeeService.process_shopee_webhook")
    def test_webhook_http_missing_signature_logs_warning_and_processes_200(self, mock_process, mock_log_warning):
        mock_process.return_value = {"success": True, "order_sn": "241012DCXHJUIKJ"}
        payload = {
            "shop_id": 99999,
            "code": 3,
            "data": {"ordersn": "241012DCXHJUIKJ", "status": "SHIPPED"},
        }
        raw_body = json.dumps(payload).encode("utf-8")

        response = self._post_webhook_raw(raw_body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json().get("message"), "success")
        mock_log_warning.assert_called_once()
        mock_process.assert_called_once_with(payload)

    def test_webhook_code_3_cancelled_preserves_pedido_situacao(self):
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 42
        pedido.shopee_order_sn = "241012DCXHJUIKJ"
        pedido.shopee_order_status = "READY_TO_SHIP"
        pedido.situacao = models.PedidoSituacaoEnum.faturamento
        pedido.shopee_historico = []
        pedido.data_despacho = None

        def query_side_effect(model_cls):
            mock_q = MagicMock()
            if model_cls == models.ShopeeConfiguracao:
                mock_q.filter.return_value.first.return_value = self.mock_config
            elif model_cls == models.Pedido:
                mock_q.filter.return_value.first.return_value = pedido
            return mock_q

        self.mock_db.query.side_effect = query_side_effect
        service = ShopeeService(self.mock_db, id_empresa=1)

        payload = {
            "shop_id": 99999,
            "code": 3,
            "timestamp": 1600000100,
            "data": {
                "ordersn": "241012DCXHJUIKJ",
                "status": "CANCELLED",
                "update_time": 1600000100,
            },
        }

        result = service.process_shopee_webhook(payload)
        self.assertTrue(result.get("success"))
        self.assertEqual(pedido.shopee_order_status, "CANCELLED")
        self.assertEqual(pedido.situacao, models.PedidoSituacaoEnum.faturamento)

    def test_webhook_code_4_overwrites_old_tracking_and_deduplicates_history(self):
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 42
        pedido.shopee_order_sn = "241012DCXHJUIKJ"
        pedido.shopee_order_status = "PROCESSED"
        pedido.shopee_tracking_number = "OLD111"
        pedido.shopee_historico = []

        def query_side_effect(model_cls):
            mock_q = MagicMock()
            if model_cls == models.ShopeeConfiguracao:
                mock_q.filter.return_value.first.return_value = self.mock_config
            elif model_cls == models.Pedido:
                mock_q.filter.return_value.first.return_value = pedido
            return mock_q

        self.mock_db.query.side_effect = query_side_effect
        service = ShopeeService(self.mock_db, id_empresa=1)

        payload = {
            "shop_id": 99999,
            "code": 4,
            "timestamp": 1600000000,
            "data": {
                "ordersn": "241012DCXHJUIKJ",
                "tracking_no": "NEW999",
                "logistics_status": "LOGISTICS_PICKUP_DONE",
            },
        }

        res1 = service.process_shopee_webhook(payload)
        self.assertTrue(res1.get("success"))
        self.assertEqual(pedido.shopee_tracking_number, "NEW999")
        self.assertEqual(len(pedido.shopee_historico), 1)

        res2 = service.process_shopee_webhook(payload)
        self.assertTrue(res2.get("success"))
        self.assertTrue(res2.get("deduplicated"))
        self.assertEqual(len(pedido.shopee_historico), 1)

    def test_webhook_does_not_match_by_id_sequencial_or_other_empresa(self):
        mock_pedido_q = MagicMock()
        mock_pedido_q.filter.return_value.first.return_value = None

        def query_side_effect(model_cls):
            if model_cls == models.ShopeeConfiguracao:
                mock_q = MagicMock()
                mock_q.filter.return_value.first.return_value = self.mock_config
                return mock_q
            if model_cls == models.Pedido:
                return mock_pedido_q
            return MagicMock()

        self.mock_db.query.side_effect = query_side_effect
        service = ShopeeService(self.mock_db, id_empresa=1)

        payload = {
            "shop_id": 99999,
            "code": 3,
            "data": {"ordersn": "42", "status": "SHIPPED"},
        }

        result = service.process_shopee_webhook(payload)
        self.assertTrue(result.get("success"))
        self.assertIn("não foi encontrado", result.get("message", ""))
        self.assertGreater(len(mock_pedido_q.filter.call_args_list), 0)
        for call in mock_pedido_q.filter.call_args_list:
            col_names = {getattr(arg.left, "key", None) for arg in call.args if hasattr(arg, "left")}
            self.assertIn("id_empresa", col_names, f"Query sem filtro de id_empresa: {call.args}")
            self.assertNotIn("id_sequencial", col_names, f"Query indevida por id_sequencial: {call.args}")

    def test_webhook_deduplicated_replay_does_not_regress_advanced_pedido(self):
        ts_shipped = datetime.fromtimestamp(1600000000, tz=timezone.utc).isoformat()
        ts_old_track = datetime.fromtimestamp(1600000050, tz=timezone.utc).isoformat()
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 42
        pedido.shopee_order_sn = "241012DCXHJUIKJ"
        pedido.shopee_order_status = "COMPLETED"
        pedido.shopee_tracking_number = "NEW999"
        pedido.data_despacho = date(2026, 12, 1)
        pedido.data_entrega = date(2026, 12, 5)
        pedido.data_finalizacao = date(2026, 12, 5)
        pedido.shopee_historico = [
            {
                "origem": "webhook_shopee",
                "code": 3,
                "data_evento": ts_shipped,
                "status_shopee": "SHIPPED",
                "logistics_status": None,
                "tracking_number": None,
            },
            {
                "origem": "webhook_shopee",
                "code": 4,
                "data_evento": ts_old_track,
                "status_shopee": "SHIPPED",
                "logistics_status": "LOGISTICS_PICKUP_DONE",
                "tracking_number": "OLD111",
            },
        ]

        def query_side_effect(model_cls):
            mock_q = MagicMock()
            if model_cls == models.ShopeeConfiguracao:
                mock_q.filter.return_value.first.return_value = self.mock_config
            elif model_cls == models.Pedido:
                mock_q.filter.return_value.first.return_value = pedido
            return mock_q

        self.mock_db.query.side_effect = query_side_effect
        service = ShopeeService(self.mock_db, id_empresa=1)

        res_status_replay = service.process_shopee_webhook({
            "shop_id": 99999,
            "code": 3,
            "timestamp": 1600000000,
            "data": {"ordersn": "241012DCXHJUIKJ", "status": "SHIPPED", "update_time": 1600000000},
        })
        self.assertTrue(res_status_replay.get("success"))
        self.assertTrue(res_status_replay.get("deduplicated"))
        self.assertEqual(pedido.shopee_order_status, "COMPLETED")
        self.assertEqual(pedido.shopee_tracking_number, "NEW999")
        self.assertEqual(pedido.data_despacho, date(2026, 12, 1))
        self.assertEqual(pedido.data_entrega, date(2026, 12, 5))
        self.assertEqual(pedido.data_finalizacao, date(2026, 12, 5))
        self.assertEqual(len(pedido.shopee_historico), 2)

        res_tracking_replay = service.process_shopee_webhook({
            "shop_id": 99999,
            "code": 4,
            "timestamp": 1600000050,
            "data": {
                "ordersn": "241012DCXHJUIKJ",
                "tracking_no": "OLD111",
                "logistics_status": "LOGISTICS_PICKUP_DONE",
            },
        })
        self.assertTrue(res_tracking_replay.get("success"))
        self.assertTrue(res_tracking_replay.get("deduplicated"))
        self.assertEqual(pedido.shopee_order_status, "COMPLETED")
        self.assertEqual(pedido.shopee_tracking_number, "NEW999")
        self.assertEqual(len(pedido.shopee_historico), 2)

    @patch("app.core.service.shopee_service.ShopeeService.process_shopee_webhook")
    def test_webhook_http_x_forwarded_proto_https_valid_signature_returns_200(self, mock_process):
        mock_process.return_value = {"success": True, "order_sn": "241012DCXHJUIKJ"}
        payload = {
            "shop_id": 99999,
            "code": 3,
            "data": {"ordersn": "241012DCXHJUIKJ", "status": "SHIPPED"},
        }
        raw_body = json.dumps(payload).encode("utf-8")
        https_url = "https://testserver/api/v1/shopee/webhook"
        signature = hmac.new(
            b"secret_key",
            https_url.encode("utf-8") + b"|" + raw_body,
            hashlib.sha256,
        ).hexdigest()

        response = self._post_webhook_raw(
            raw_body,
            headers={"Authorization": signature, "X-Forwarded-Proto": "https"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json().get("message"), "success")
        mock_process.assert_called_once_with(payload)

    @patch("app.core.service.shopee_service.ShopeeService.process_shopee_webhook")
    def test_webhook_http_env_shopee_webhook_url_valid_signature_returns_200(self, mock_process):
        mock_process.return_value = {"success": True, "order_sn": "241012DCXHJUIKJ"}
        payload = {
            "shop_id": 99999,
            "code": 3,
            "data": {"ordersn": "241012DCXHJUIKJ", "status": "SHIPPED"},
        }
        raw_body = json.dumps(payload).encode("utf-8")
        configured_url = "https://erp.example.com/api/v1/shopee/webhook"
        signature = hmac.new(
            b"secret_key",
            configured_url.encode("utf-8") + b"|" + raw_body,
            hashlib.sha256,
        ).hexdigest()

        with patch.dict(os.environ, {"SHOPEE_WEBHOOK_URL": configured_url}):
            response = self._post_webhook_raw(raw_body, headers={"Authorization": signature})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json().get("message"), "success")
        mock_process.assert_called_once_with(payload)

    @patch("app.core.service.shopee_service.ShopeeService.process_shopee_webhook")
    def test_webhook_http_unnormalized_raw_json_body_preserves_hmac(self, mock_process):
        mock_process.return_value = {"success": True, "order_sn": "241012DCXHJUIKJ"}
        raw_body = (
            b'{\n  "shop_id": 99999,  "code": 3, "amount": 10.00, '
            b'"data": { "ordersn": "241012DCXHJUIKJ", "status": "SHIPPED" }\n}'
        )
        callback_url = "http://testserver/api/v1/shopee/webhook"
        signature = hmac.new(
            b"secret_key",
            callback_url.encode("utf-8") + b"|" + raw_body,
            hashlib.sha256,
        ).hexdigest()

        response = self._post_webhook_raw(raw_body, headers={"Authorization": signature})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json().get("message"), "success")
        mock_process.assert_called_once()

    @patch("app.api.v1.endpoints.shopee.log_warning")
    @patch("app.core.service.shopee_service.ShopeeService.process_shopee_webhook")
    def test_webhook_http_invalid_body_with_authorization_returns_401(self, mock_process, mock_log_warning):
        for bad_body in (b"", b"{not-json", b"[1, 2]"):
            response = self._post_webhook_raw(bad_body, headers={"Authorization": "some_sig"})
            self.assertEqual(response.status_code, 401)

        self.assertEqual(mock_log_warning.call_count, 3)
        for call in mock_log_warning.call_args_list:
            self.assertEqual(call.args[3], ShopeeErrorCode.WEBHOOK_SIGNATURE_INVALID)
        mock_process.assert_not_called()

    @patch("app.core.service.shopee_service.log_error")
    def test_process_shopee_webhook_db_commit_error_triggers_rollback_and_log_error(self, mock_log_error):
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 42
        pedido.shopee_order_sn = "241012DCXHJUIKJ"
        pedido.shopee_order_status = "READY_TO_SHIP"
        pedido.shopee_historico = []
        pedido.data_despacho = None

        def query_side_effect(model_cls):
            mock_q = MagicMock()
            if model_cls == models.ShopeeConfiguracao:
                mock_q.filter.return_value.first.return_value = self.mock_config
            elif model_cls == models.Pedido:
                mock_q.filter.return_value.first.return_value = pedido
            return mock_q

        self.mock_db.query.side_effect = query_side_effect
        self.mock_db.commit.side_effect = RuntimeError("DB commit failed")
        service = ShopeeService(self.mock_db, id_empresa=1)

        result = service.process_shopee_webhook({
            "shop_id": 99999,
            "code": 3,
            "timestamp": 1600000200,
            "data": {"ordersn": "241012DCXHJUIKJ", "status": "SHIPPED"},
        })

        self.assertFalse(result.get("success"))
        self.mock_db.rollback.assert_called_once()
        mock_log_error.assert_called_once()
        self.assertEqual(mock_log_error.call_args.args[3], ShopeeErrorCode.ORDER_SYNC)

if __name__ == '__main__':
    unittest.main()

