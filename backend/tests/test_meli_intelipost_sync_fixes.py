import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import BackgroundTasks, HTTPException

from app.core.db import models
from app.core.service.meli_service import MeliService


class TestMeliIntelipostSyncFixes(unittest.TestCase):
    def setUp(self):
        self.mock_db = MagicMock()
        self.id_empresa = 1

    def test_intelipost_to_be_delivered_marks_saiu_para_entrega_not_entregue(self):
        """TO_BE_DELIVERED ('Saiu para entrega') nao pode casar substring 'DELIVERED' e marcar Entregue."""
        from app.api.v1.endpoints.intelipost import _processar_webhook_intelipost

        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 9018
        pedido.id_empresa = 1
        pedido.id_pedido_intelipost = "VAR9018N"
        pedido.situacao = models.PedidoSituacaoEnum.despachado
        pedido.status_intelipost = "Em trânsito"
        pedido.intelipost_tracking_code = "TRK9018"
        pedido.intelipost_tracking_url = "https://status.ondeestameupedido.com/tracking/abc"
        pedido.intelipost_historico = []
        pedido.data_finalizacao = None
        pedido.data_entrega = None
        pedido.data_despacho = None
        pedido.rastreio_enviado = True
        pedido.meli_order_id = "2000019494954596"

        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = pedido
        self.mock_db.query.return_value = mock_query

        payload = {
            "order_number": "VAR9018N",
            "history": {
                "shipment_order_volume_state": "TO_BE_DELIVERED",
                "shipment_order_volume_state_localized": "Saiu para entrega",
                "provider_message": "Remessa em rota de entrega",
                "event_date_iso": "2026-11-16T08:51:44-03:00",
            },
        }
        mock_user = MagicMock()
        mock_user.id_empresa = 1

        with patch("app.api.v1.endpoints.intelipost.flag_modified"):
            res = _processar_webhook_intelipost(
                request=MagicMock(),
                background_tasks=MagicMock(spec=BackgroundTasks),
                payload=payload,
                db=self.mock_db,
                current_user=mock_user,
            )

        self.assertEqual(res["status"], "success")
        self.assertEqual(pedido.situacao, models.PedidoSituacaoEnum.saiu_para_entrega)
        self.assertIsNone(pedido.data_finalizacao)

    def test_intelipost_delivery_failed_and_clarify_do_not_mark_entregue(self):
        """CLARIFY_DELIVERY_FAIL e DELIVERY_FAILED/NOT_DELIVERED nao podem marcar Entregue."""
        from app.api.v1.endpoints.intelipost import _processar_webhook_intelipost

        for state_code, localized in [
            ("CLARIFY_DELIVERY_FAIL", "Averiguar falha na entrega"),
            ("DELIVERY_FAILED", "Falha na entrega"),
            ("NOT_DELIVERED", "Não entregue"),
        ]:
            pedido = MagicMock(spec=models.Pedido)
            pedido.id = 9014
            pedido.id_empresa = 1
            pedido.situacao = models.PedidoSituacaoEnum.saiu_para_entrega
            pedido.status_intelipost = "Saiu para entrega"
            pedido.intelipost_tracking_code = "TRK1"
            pedido.intelipost_tracking_url = "https://track.test/1"
            pedido.intelipost_historico = []
            pedido.data_finalizacao = None
            pedido.data_entrega = None
            pedido.rastreio_enviado = True
            pedido.meli_order_id = "2000019460992202"

            mock_query = MagicMock()
            mock_query.filter.return_value = mock_query
            mock_query.first.return_value = pedido
            self.mock_db.query.return_value = mock_query

            payload = {
                "order_number": "VAR9014N",
                "history": {
                    "shipment_order_volume_state": state_code,
                    "shipment_order_volume_state_localized": localized,
                    "event_date_iso": "2026-11-17T14:34:00-03:00",
                },
            }
            mock_user = MagicMock()
            mock_user.id_empresa = 1

            with patch("app.api.v1.endpoints.intelipost.flag_modified"):
                _processar_webhook_intelipost(
                    request=MagicMock(),
                    background_tasks=MagicMock(spec=BackgroundTasks),
                    payload=payload,
                    db=self.mock_db,
                    current_user=mock_user,
                )

            self.assertNotEqual(
                pedido.situacao,
                models.PedidoSituacaoEnum.entregue,
                f"Estado {state_code} nao deveria marcar pedido como Entregue",
            )
            self.assertIsNone(pedido.data_finalizacao)

    def test_sync_extracts_db_enum_labels_matching_sqlalchemy(self):
        """sync.py deve sincronizar exatamente os labels que o SQLAlchemy envia ao PostgreSQL."""
        from app.core.db.sync import _get_db_enum_labels

        col_type = models.Pedido.__table__.columns["situacao"].type
        labels = _get_db_enum_labels(col_type)
        self.assertIn("despachado", labels)
        self.assertIn("saiu_para_entrega", labels)
        self.assertIn("entregue", labels)
        self.assertNotIn("Entregue", labels)

    def test_add_meli_history_entry_rolls_back_on_commit_error(self):
        """Se self.db.commit() falhar em _add_meli_history_entry, deve chamar self.db.rollback()."""
        svc = MeliService(self.mock_db, self.id_empresa)
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 8989
        pedido.meli_historico = []
        self.mock_db.commit.side_effect = RuntimeError("db error")

        svc._add_meli_history_entry(pedido, {"status": "shipped"})

        self.mock_db.rollback.assert_called_once()

    def test_update_meli_order_status_respects_manual_target_and_substatus_rules(self):
        """target_status manual e regra de substatus nao devem ser sobrescritos por default_status."""
        svc = MeliService(self.mock_db, self.id_empresa)
        svc.config = MagicMock()
        svc.config.regras_atualizacao_status = [
            {
                "coluna_pedido": "status_intelipost",
                "valor_coluna": "Averiguar falha na entrega",
                "status_meli": "receiver_absent",
            }
        ]
        svc.config.campo_link_rastreio = None

        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 9014
        pedido.situacao = models.PedidoSituacaoEnum.saiu_para_entrega
        pedido.status_intelipost = "Averiguar falha na entrega"
        pedido.meli_order_id = "2000019460992202"
        pedido.meli_shipment_id = "48484891463"
        pedido.meli_status_envio = "shipped (out_for_delivery)"

        with patch.object(svc, "update_shipment_status_by_order", new_callable=AsyncMock) as mock_upd:
            mock_upd.return_value = True
            # 1) Regra receiver_absent (32) nao deve ser sobrescrita por situacao='Saiu para Entrega' (35),
            #    nem bloqueada por curr_prio de 'shipped (out_for_delivery)'
            ok = asyncio.run(svc.update_meli_order_status(pedido))
            self.assertTrue(ok)
            self.assertEqual(mock_upd.call_args.kwargs["target_ml_status"], "receiver_absent")

            # 2) target_status manual='shipped' nao deve ser sobrescrito mesmo se situacao='Entregue'
            mock_upd.reset_mock()
            pedido.situacao = models.PedidoSituacaoEnum.entregue
            pedido.meli_status_envio = "ready_to_ship"
            ok2 = asyncio.run(svc.update_meli_order_status(pedido, target_status="shipped", is_manual=True))
            self.assertTrue(ok2)
            self.assertEqual(mock_upd.call_args.kwargs["target_ml_status"], "shipped")

    def test_update_shipment_aborts_if_preliminary_shipped_fails(self):
        """Se a transicao preliminar 'shipped' falhar, nao deve enviar 'delivered'."""
        svc = MeliService(self.mock_db, self.id_empresa)
        svc.config = MagicMock()
        svc.config.campo_link_rastreio = None

        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 505
        pedido.meli_shipment_id = "48000000001"
        pedido.meli_status_envio = "ready_to_ship"
        pedido.meli_historico = []
        pedido.situacao = models.PedidoSituacaoEnum.despachado

        mock_client = AsyncMock()
        ship_get = MagicMock(status_code=200)
        ship_get.json.return_value = {
            "id": 48000000001,
            "mode": "me1",
            "status": "ready_to_ship",
            "substatus": None,
            "site_id": "MLB",
        }
        mock_client.get.return_value = ship_get

        pre_fail = MagicMock(status_code=400, text='{"message":"cannot transition to delivered"}')
        pre_fail.json.return_value = {"message": "cannot transition to delivered"}
        mock_client.post.return_value = pre_fail

        with patch.object(svc, "get_client", new_callable=AsyncMock, return_value=mock_client), \
             patch.object(svc, "_resolve_all_ml_ids", new_callable=AsyncMock, return_value={"shipment_id": "48000000001", "order_id": "200001"}):
            res = asyncio.run(
                svc.update_shipment_status_by_order(
                    order_id_ml="48000000001",
                    erp_status="Entregue",
                    target_ml_status="delivered",
                    pedido=pedido,
                )
            )

        self.assertFalse(res)
        self.assertEqual(mock_client.post.call_count, 1)

    def test_send_meli_tracking_link_uses_packs_object_to_no_put_and_no_false_success(self):
        """send_meli_tracking_link nao deve chamar PUT /shipments nem /messages/orders, deve deduplicar shipment_id e nao marcar rastreio_enviado=True se falhar."""
        svc = MeliService(self.mock_db, self.id_empresa)
        svc.config = MagicMock()
        svc.config.campo_link_rastreio = "intelipost_tracking_url"
        svc.credentials = MagicMock()
        svc.credentials.user_id_ml = 1017205802

        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 9100
        pedido.id_sequencial = 9100
        pedido.rastreio_enviado = False
        pedido.meli_shipment_id = "48500000001"
        pedido.meli_pack_id = None
        pedido.meli_order_id = "2000019500000001"
        pedido.meli_tracking_number = None
        pedido.intelipost_tracking_code = "TRK9100"
        pedido.intelipost_tracking_url = "https://status.ondeestameupedido.com/tracking/xyz"
        pedido.meli_historico = []
        pedido.data_despacho = None

        mock_client = AsyncMock()

        async def fake_get(url, **kwargs):
            resp = MagicMock(status_code=200)
            if "/orders/" in url:
                resp.json.return_value = {
                    "id": "2000019500000001",
                    "pack_id": None,
                    "shipping": {"id": "48500000001"},
                    "buyer": {"id": 99999},
                }
            elif "/packs/" in url:
                resp.status_code = 404
            elif "/shipments/" in url:
                resp.json.return_value = {
                    "id": 48500000001,
                    "order_id": "2000019500000001",
                    "mode": "me1",
                    "site_id": "MLB",
                    "status": "shipped",
                    "substatus": None,
                }
            return resp

        mock_client.get.side_effect = fake_get
        mock_post_ok = MagicMock(status_code=201, text='{"id":"msg1"}')
        mock_post_ok.json.return_value = {"id": "msg1"}
        mock_client.post.return_value = mock_post_ok

        with patch.object(svc, "get_client", new_callable=AsyncMock, return_value=mock_client):
            res = asyncio.run(svc.send_meli_tracking_link(pedido, tracking_url=pedido.intelipost_tracking_url))

        self.assertEqual(res["status"], "success")
        # Nunca deve chamar PUT /shipments/...
        self.assertEqual(mock_client.put.call_count, 0)
        # Deve chamar POST seller_notifications apenas 1 vez (deduplicado) e com tracking_number = TRK9100 (nao a URL)
        post_calls = mock_client.post.call_args_list
        v2_calls = [c for c in post_calls if "seller_notifications" in c.args[0]]
        msg_calls = [c for c in post_calls if "/messages/" in c.args[0]]
        self.assertEqual(len(v2_calls), 1)
        self.assertEqual(v2_calls[0].kwargs["json"]["tracking_number"], "TRK9100")
        self.assertEqual(v2_calls[0].kwargs["json"]["tracking_url"], pedido.intelipost_tracking_url)
        # Nunca deve chamar /messages/orders/, deve usar /messages/packs/{order_id} com 'to' dict
        self.assertEqual(len(msg_calls), 1)
        self.assertIn("/messages/packs/2000019500000001/sellers/1017205802", msg_calls[0].args[0])
        self.assertIsInstance(msg_calls[0].kwargs["json"]["to"], dict)

        # Agora testa falha total na API ML: rastreio_enviado NAO pode virar True
        pedido2 = MagicMock(spec=models.Pedido)
        pedido2.id = 9101
        pedido2.id_sequencial = 9101
        pedido2.rastreio_enviado = False
        pedido2.meli_shipment_id = "48500000002"
        pedido2.meli_pack_id = None
        pedido2.meli_order_id = "2000019500000002"
        pedido2.meli_tracking_number = None
        pedido2.intelipost_tracking_code = "TRK9101"
        pedido2.intelipost_tracking_url = "https://status.ondeestameupedido.com/tracking/abc"
        pedido2.meli_historico = []
        pedido2.data_despacho = None

        mock_post_fail = MagicMock(status_code=400, text='{"error":"bad_request"}')
        mock_post_fail.json.return_value = {"error": "bad_request"}
        mock_client.post.return_value = mock_post_fail

        with patch.object(svc, "get_client", new_callable=AsyncMock, return_value=mock_client):
            res_fail = asyncio.run(svc.send_meli_tracking_link(pedido2, tracking_url=pedido2.intelipost_tracking_url))

        self.assertEqual(res_fail["status"], "error")
        self.assertFalse(pedido2.rastreio_enviado)

    def test_upload_xml_does_not_send_multipart_to_invoice_data(self):
        """upload_xml nao deve enviar multipart/form-data para /invoice_data (causa 415 Unsupported Media Type)."""
        svc = MeliService(self.mock_db, self.id_empresa)
        mock_client = AsyncMock()
        mock_client.post.return_value = MagicMock(status_code=400, text='{"message":"Shipment status is wrong"}')

        with patch("app.core.service.meli_service.settings") as mock_settings, \
             patch.object(svc, "get_client", new_callable=AsyncMock, return_value=mock_client), \
             patch.object(svc, "_resolve_all_ml_ids", new_callable=AsyncMock, return_value={"shipment_id": "48500", "pack_id": None, "order_id": "200001"}):
            mock_settings.ENVIRONMENT = "production"
            asyncio.run(svc.upload_xml("200001", "<NFe><chNFe>123</chNFe></NFe>"))

        invoice_calls = [c for c in mock_client.post.call_args_list if "/invoice_data" in c.args[0]]
        for call in invoice_calls:
            self.assertNotIn("files", call.kwargs)

    def test_intelipost_bg_does_not_cache_state_when_tracking_fails(self):
        """_LAST_SYNCED_STATE nao deve marcar estado como sincronizado se send_meli_tracking_link falhar."""
        from app.api.v1.endpoints.intelipost import _LAST_SYNCED_STATE, _ORDER_SYNC_LOCKS, _sync_meli_order_background

        _LAST_SYNCED_STATE.clear()
        _ORDER_SYNC_LOCKS.clear()

        mock_session = MagicMock()
        mock_pedido = MagicMock(spec=models.Pedido)
        mock_pedido.id = 777
        mock_pedido.situacao = models.PedidoSituacaoEnum.despachado
        mock_pedido.status_intelipost = "Em trânsito"
        mock_pedido.intelipost_tracking_code = "TRK777"
        mock_pedido.intelipost_tracking_url = "https://track.test/777"
        mock_pedido.rastreio_enviado = False
        mock_session.query.return_value.filter.return_value.first.return_value = mock_pedido

        with patch("app.core.db.database.SessionLocal", return_value=mock_session), \
             patch("app.core.service.meli_service.MeliService.update_meli_order_status", new_callable=AsyncMock, return_value=True), \
             patch("app.core.service.meli_service.MeliService.send_meli_tracking_link", new_callable=AsyncMock, return_value={"status": "error", "message": "Falhou"}):
            asyncio.run(_sync_meli_order_background(777, 1, "https://track.test/777"))

        self.assertNotIn(("meli", 777), _LAST_SYNCED_STATE)

    def test_generic_manual_meli_status_change_failure_raises_http_400(self):
        """Alteracao manual de meli_status_envio em generic.py deve seguir o padrao Shopee e retornar HTTP 400 se recusado."""
        from app.api.v1.endpoints.generic import _handle_manual_meli_status_update

        mock_pedido = MagicMock(spec=models.Pedido)
        mock_pedido.id = 10
        mock_pedido.meli_order_id = "2000019999999999"
        mock_pedido.meli_status_envio = "ready_to_ship"
        mock_pedido.origem_venda = "Mercado Livre"
        mock_pedido.observacao = ""

        with patch("app.core.service.meli_service.MeliService") as mock_cls:
            mock_svc = MagicMock()
            mock_svc.update_meli_order_status = AsyncMock(return_value=False)
            mock_svc.last_sync_info = {"error": "Envio ME2 gerenciado pelo Mercado Livre"}
            mock_cls.return_value = mock_svc

            with self.assertRaises(HTTPException) as ctx:
                _handle_manual_meli_status_update(
                    db=self.mock_db,
                    id_empresa=1,
                    pedido=mock_pedido,
                    old_meli_status="ready_to_ship",
                    new_meli_status="delivered",
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("Mercado Livre", ctx.exception.detail)

    def test_sincronizar_entregas_pendentes_ignores_not_delivered_and_to_be_delivered(self):
        """sincronizar_entregas_pendentes_meli nao deve marcar not_delivered nem TO_BE_DELIVERED como Entregue."""
        from app.api.v1.endpoints.mercadolivre import sincronizar_entregas_pendentes_meli

        ped_not_delivered = MagicMock(spec=models.Pedido)
        ped_not_delivered.id = 9501
        ped_not_delivered.id_sequencial = 9501
        ped_not_delivered.situacao = models.PedidoSituacaoEnum.despachado
        ped_not_delivered.meli_status_envio = "not_delivered"
        ped_not_delivered.status_intelipost = "TO_BE_DELIVERED"
        ped_not_delivered.meli_order_id = "2000019999"
        ped_not_delivered.data_entrega = None
        ped_not_delivered.data_finalizacao = None

        q1 = MagicMock()
        q1.filter.return_value = q1
        q1.all.return_value = [ped_not_delivered]

        q2 = MagicMock()
        q2.filter.return_value = q2
        q2.all.return_value = []

        self.mock_db.query.side_effect = [q1, q2]
        mock_user = MagicMock()
        mock_user.id_empresa = 1

        with patch("app.api.v1.endpoints.mercadolivre.MeliService"):
            res = asyncio.run(sincronizar_entregas_pendentes_meli(db=self.mock_db, current_user=mock_user))

        self.assertEqual(res["total_locais_atualizados"], 0)
        self.assertEqual(ped_not_delivered.situacao, models.PedidoSituacaoEnum.despachado)

    def test_generic_batch_update_triggers_meli_rules_and_tracking(self):
        """batch_update_items deve disparar update_meli_order_status para colunas de regras ML e enviar rastreio."""
        from app.api.v1.endpoints.generic import batch_update_items

        mock_pedido = MagicMock(spec=models.Pedido)
        mock_pedido.id = 9601
        mock_pedido.id_sequencial = 9601
        mock_pedido.id_empresa = 1
        mock_pedido.situacao = models.PedidoSituacaoEnum.expedicao
        mock_pedido.status_intelipost = "Em trânsito"
        mock_pedido.origem_venda = "Mercado Livre"
        mock_pedido.observacao = ""
        mock_pedido.meli_order_id = "2000019600000001"
        mock_pedido.meli_pack_id = None
        mock_pedido.meli_shipment_id = "48600000001"
        mock_pedido.shopee_order_sn = None
        mock_pedido.rastreio_enviado = False
        mock_pedido.intelipost_tracking_url = "https://track.test/9601"
        mock_pedido.codigo_rastreio_custom = None

        mock_cfg = MagicMock(spec=models.MeliConfiguracao)
        mock_cfg.campo_link_rastreio = "codigo_rastreio_custom"
        mock_cfg.regras_atualizacao_status = [
            {"coluna_pedido": "codigo_rastreio_custom", "valor_coluna": "https://track.test/9601", "status_meli": "shipped"}
        ]

        q_items = MagicMock()
        q_items.filter.return_value = q_items
        q_items.all.return_value = [mock_pedido]

        q_cfg = MagicMock()
        q_cfg.filter.return_value = q_cfg
        q_cfg.first.return_value = mock_cfg

        q_shopee = MagicMock()
        q_shopee.filter.return_value = q_shopee
        q_shopee.first.return_value = None

        self.mock_db.query.side_effect = [q_items, q_cfg, q_shopee]

        mock_user = MagicMock()
        mock_user.id_empresa = 1

        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"), \
             patch("app.core.service.atendai_service.AtendaiService"), \
             patch("app.core.service.meli_service.MeliService") as mock_meli_cls:
            mock_meli_svc = MagicMock()
            mock_meli_svc.update_meli_order_status = AsyncMock(return_value=True)
            mock_meli_svc.send_meli_tracking_link = AsyncMock(return_value={"status": "success"})
            mock_meli_cls.return_value = mock_meli_svc

            batch_update_items(
                model_name="pedidos",
                ids=[9601],
                item_data={"codigo_rastreio_custom": "https://track.test/9601"},
                db=self.mock_db,
                current_user=mock_user,
            )

        mock_meli_svc.update_meli_order_status.assert_called_once_with(mock_pedido)
        mock_meli_svc.send_meli_tracking_link.assert_called_once()


if __name__ == "__main__":
    unittest.main()
