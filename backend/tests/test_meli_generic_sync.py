import asyncio
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import Response

from app.core.db import models, schemas
from app.core.error_codes import MeliErrorCode
from app.core.service.meli_service import MeliService
from app.crud import crud_generic


class TestMeliGenericSync(unittest.TestCase):
    def setUp(self):
        self.mock_db = MagicMock()
        self.id_empresa = 1

    def test_substatus_does_not_downgrade_to_plain_shipped_on_auto_sync(self):
        """Auto sync must not downgrade shipped (substatus) to plain shipped (None), while preserving valid substatus/final transitions."""
        svc = MeliService(self.mock_db, self.id_empresa)
        svc.config = MagicMock()
        svc.config.regras_atualizacao_status = []
        svc.config.campo_link_rastreio = None

        for curr_substatus in ["shipped (receiver_absent)", "shipped (out_for_delivery)", "shipped (bad_address)"]:
            with self.subTest(curr_substatus=curr_substatus):
                pedido = MagicMock(spec=models.Pedido)
                pedido.id = 9701
                pedido.situacao = models.PedidoSituacaoEnum.despachado
                pedido.status_intelipost = "Em trânsito"
                pedido.meli_order_id = "2000019700000001"
                pedido.meli_shipment_id = "48700000001"
                pedido.meli_status_envio = curr_substatus

                with patch.object(svc, "update_shipment_status_by_order", new_callable=AsyncMock) as mock_upd:
                    mock_upd.return_value = True
                    ok = asyncio.run(svc.update_meli_order_status(pedido, is_manual=False))
                    self.assertTrue(ok)
                    mock_upd.assert_not_called()

        # Crucial constraint: out_for_delivery -> receiver_absent MUST still be allowed
        svc.config.regras_atualizacao_status = [
            {
                "coluna_pedido": "status_intelipost",
                "valor_coluna": "Averiguar falha na entrega",
                "status_meli": "receiver_absent",
            }
        ]
        pedido_fail = MagicMock(spec=models.Pedido)
        pedido_fail.id = 9702
        pedido_fail.situacao = models.PedidoSituacaoEnum.saiu_para_entrega
        pedido_fail.status_intelipost = "Averiguar falha na entrega"
        pedido_fail.meli_order_id = "2000019700000002"
        pedido_fail.meli_shipment_id = "48700000002"
        pedido_fail.meli_status_envio = "shipped (out_for_delivery)"

        with patch.object(svc, "update_shipment_status_by_order", new_callable=AsyncMock) as mock_upd:
            mock_upd.return_value = True
            ok = asyncio.run(svc.update_meli_order_status(pedido_fail, is_manual=False))
            self.assertTrue(ok)
            mock_upd.assert_called_once()
            self.assertEqual(mock_upd.call_args.kwargs["target_ml_status"], "receiver_absent")

        # Crucial constraint: receiver_absent -> out_for_delivery and receiver_absent -> delivered MUST still be allowed
        svc.config.regras_atualizacao_status = []
        for next_intelipost, expected_target in [
            ("Saiu para entrega", "out_for_delivery"),
            ("Entregue", "delivered"),
        ]:
            with self.subTest(next_intelipost=next_intelipost):
                pedido_retry = MagicMock(spec=models.Pedido)
                pedido_retry.id = 9703
                pedido_retry.situacao = models.PedidoSituacaoEnum.despachado
                pedido_retry.status_intelipost = next_intelipost
                pedido_retry.meli_order_id = "2000019700000003"
                pedido_retry.meli_shipment_id = "48700000003"
                pedido_retry.meli_status_envio = "shipped (receiver_absent)"

                with patch.object(svc, "update_shipment_status_by_order", new_callable=AsyncMock) as mock_upd:
                    mock_upd.return_value = True
                    ok = asyncio.run(svc.update_meli_order_status(pedido_retry, is_manual=False))
                    self.assertTrue(ok)
                    mock_upd.assert_called_once()
                    self.assertEqual(mock_upd.call_args.kwargs["target_ml_status"], expected_target)

    def test_inteli_default_matches_entrega_realizada_and_variants(self):
        """inteli_default must map 'Entrega realizada', 'Entregue ao destinatário', and 'Pedido entregue' to 'delivered'."""
        svc = MeliService(self.mock_db, self.id_empresa)
        svc.config = MagicMock()
        svc.config.regras_atualizacao_status = []
        svc.config.campo_link_rastreio = None

        for label in ["Entrega realizada", "Entregue ao destinatário", "Pedido entregue"]:
            with self.subTest(label=label):
                pedido = MagicMock(spec=models.Pedido)
                pedido.id = 9704
                pedido.situacao = models.PedidoSituacaoEnum.despachado
                pedido.status_intelipost = label
                pedido.meli_order_id = "2000019700000004"
                pedido.meli_shipment_id = "48700000004"
                pedido.meli_status_envio = "shipped"

                with patch.object(svc, "update_shipment_status_by_order", new_callable=AsyncMock) as mock_upd:
                    mock_upd.return_value = True
                    ok = asyncio.run(svc.update_meli_order_status(pedido))
                    self.assertTrue(ok)
                    mock_upd.assert_called_once()
                    self.assertEqual(mock_upd.call_args.kwargs["target_ml_status"], "delivered")

    def test_update_item_manual_meli_status_not_reverted_by_crud_update(self):
        """Manual meli_status_envio update via update_item must not have ML-updated fields overwritten by stale form payload."""
        from app.api.v1.endpoints.generic import update_item

        self.mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_user = MagicMock()
        mock_user.id_empresa = 1

        # Case 1: delivered sets situacao=entregue and dates even if form sent stale situacao and None dates
        db_obj = models.Pedido(
            id=9705,
            id_empresa=1,
            id_vendedor=3,
            origem_venda="Mercado Livre",
            meli_order_id="2000019700000005",
            meli_shipment_id="48700000005",
            meli_status_envio="shipped (out_for_delivery)",
            situacao=models.PedidoSituacaoEnum.saiu_para_entrega,
            data_despacho=date(2026, 12, 1),
            data_entrega=None,
            data_finalizacao=None,
        )

        async def fake_ml_update(pedido, target_status=None, is_manual=False):
            pedido.meli_status_envio = "delivered"
            pedido.situacao = models.PedidoSituacaoEnum.entregue
            pedido.data_entrega = date(2026, 12, 9)
            pedido.data_finalizacao = date(2026, 12, 9)
            return True

        mock_crud = MagicMock()
        mock_crud.get.return_value = db_obj

        def fake_crud_update(db, *, db_obj, obj_in):
            for k, v in obj_in.model_dump(exclude_unset=True).items():
                setattr(db_obj, k, v)
            return db_obj

        mock_crud.update.side_effect = fake_crud_update
        mock_schema = MagicMock()
        mock_schema.from_orm.side_effect = lambda obj: obj

        fake_registry = {
            "model": models.Pedido,
            "update_schema": schemas.PedidoUpdate,
            "crud": mock_crud,
            "schema": mock_schema,
        }

        payload = {
            "meli_status_envio": "delivered",
            "situacao": "Saiu para Entrega",
            "data_entrega": None,
            "data_finalizacao": None,
        }

        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.get_registry_entry", return_value=fake_registry), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"), \
             patch("app.api.v1.endpoints.generic.ElasticEmailService") as mock_email_cls, \
             patch("app.core.service.atendai_service.AtendaiService"), \
             patch("app.core.service.meli_service.MeliService") as mock_meli_cls:
            mock_email_cls.return_value.send_trigger_emails = AsyncMock(return_value=[])
            mock_svc = MagicMock()
            mock_svc.update_meli_order_status = AsyncMock(side_effect=fake_ml_update)
            mock_meli_cls.return_value = mock_svc

            res = update_item("pedidos", 9705, dict(payload), db=self.mock_db, current_user=mock_user)

        self.assertEqual(res.meli_status_envio, "delivered")
        self.assertEqual(res.situacao, models.PedidoSituacaoEnum.entregue)
        self.assertEqual(res.data_entrega, date(2026, 12, 9))
        self.assertEqual(res.data_finalizacao, date(2026, 12, 9))

        # Case 2: form sends 'out_for_delivery' and ML normalizes to 'shipped (out_for_delivery)'
        db_obj2 = models.Pedido(
            id=9706,
            id_empresa=1,
            id_vendedor=3,
            origem_venda="Mercado Livre",
            meli_order_id="2000019700000006",
            meli_shipment_id="48700000006",
            meli_status_envio="shipped",
            situacao=models.PedidoSituacaoEnum.despachado,
            data_despacho=date(2026, 12, 1),
        )
        mock_crud.get.return_value = db_obj2

        async def fake_ml_substatus(pedido, target_status=None, is_manual=False):
            pedido.meli_status_envio = "shipped (out_for_delivery)"
            pedido.situacao = models.PedidoSituacaoEnum.saiu_para_entrega
            return True

        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.get_registry_entry", return_value=fake_registry), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"), \
             patch("app.api.v1.endpoints.generic.ElasticEmailService") as mock_email_cls, \
             patch("app.core.service.atendai_service.AtendaiService"), \
             patch("app.core.service.meli_service.MeliService") as mock_meli_cls:
            mock_email_cls.return_value.send_trigger_emails = AsyncMock(return_value=[])
            mock_svc = MagicMock()
            mock_svc.update_meli_order_status = AsyncMock(side_effect=fake_ml_substatus)
            mock_meli_cls.return_value = mock_svc

            res2 = update_item(
                "pedidos",
                9706,
                {"meli_status_envio": "out_for_delivery", "situacao": "Despachado"},
                db=self.mock_db,
                current_user=mock_user,
            )

        self.assertEqual(res2.meli_status_envio, "shipped (out_for_delivery)")
        self.assertEqual(res2.situacao, models.PedidoSituacaoEnum.saiu_para_entrega)

    def test_update_item_logs_and_sets_header_when_ml_sync_fails(self):
        """update_item must log ORDER_SYNC_FAILED with last_sync_info and set X-Meli-Sync-Warning header when ML sync returns False."""
        from app.api.v1.endpoints.generic import update_item

        self.mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_user = MagicMock()
        mock_user.id_empresa = 1

        db_obj = models.Pedido(
            id=9707,
            id_empresa=1,
            id_vendedor=3,
            origem_venda="Mercado Livre",
            meli_order_id="2000019700000007",
            meli_shipment_id="48700000007",
            meli_status_envio="shipped",
            situacao=models.PedidoSituacaoEnum.despachado,
        )

        mock_crud = MagicMock()
        mock_crud.get.return_value = db_obj

        def fake_crud_update(db, *, db_obj, obj_in):
            for k, v in obj_in.model_dump(exclude_unset=True).items():
                setattr(db_obj, k, v)
            return db_obj

        mock_crud.update.side_effect = fake_crud_update
        mock_schema = MagicMock()
        mock_schema.from_orm.side_effect = lambda obj: {"id": obj.id}

        fake_registry = {
            "model": models.Pedido,
            "update_schema": schemas.PedidoUpdate,
            "crud": mock_crud,
            "schema": mock_schema,
        }

        resp = Response()
        sync_info = {"updated": False, "error": "Envio ME2 gerenciado pelo ML", "shipment_id": "48700000007"}

        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.get_registry_entry", return_value=fake_registry), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"), \
             patch("app.api.v1.endpoints.generic.ElasticEmailService") as mock_email_cls, \
             patch("app.core.service.atendai_service.AtendaiService"), \
             patch("app.api.v1.endpoints.generic.log_error") as mock_log_err, \
             patch("app.core.service.meli_service.MeliService") as mock_meli_cls:
            mock_email_cls.return_value.send_trigger_emails = AsyncMock(return_value=[])
            mock_svc = MagicMock()

            async def fake_sync_fail(*args, **kwargs):
                mock_svc.last_sync_info = sync_info
                return False

            mock_svc.update_meli_order_status = AsyncMock(side_effect=fake_sync_fail)
            mock_svc.last_sync_info = {}
            mock_meli_cls.return_value = mock_svc

            update_item(
                "pedidos",
                9707,
                {"situacao": "Entregue"},
                db=self.mock_db,
                current_user=mock_user,
                response=resp,
            )

        meli_err_calls = [c for c in mock_log_err.call_args_list if len(c.args) >= 4 and c.args[3] == MeliErrorCode.ORDER_SYNC_FAILED]
        self.assertEqual(len(meli_err_calls), 1)
        self.assertEqual(meli_err_calls[0].kwargs["context"].get("last_sync_info"), sync_info)
        self.assertIn("Envio ME2 gerenciado pelo ML", resp.headers.get("X-Meli-Sync-Warning", ""))
        self.assertIn("X-Meli-Sync-Warning", resp.headers.get("Access-Control-Expose-Headers", ""))

    def test_batch_update_items_logs_returns_warnings_and_parses_dates(self):
        """batch_update_items must parse data_entrega/data_finalizacao strings, log ORDER_SYNC_FAILED, and return meli_sync_warnings on failure."""
        from app.api.v1.endpoints.generic import batch_update_items

        mock_pedido = MagicMock(spec=models.Pedido)
        mock_pedido.id = 9708
        mock_pedido.id_sequencial = 9708
        mock_pedido.id_empresa = 1
        mock_pedido.situacao = models.PedidoSituacaoEnum.despachado
        mock_pedido.status_intelipost = "Em trânsito"
        mock_pedido.origem_venda = "Mercado Livre"
        mock_pedido.observacao = ""
        mock_pedido.meli_order_id = "2000019700000008"
        mock_pedido.meli_pack_id = None
        mock_pedido.meli_shipment_id = "48700000008"
        mock_pedido.shopee_order_sn = None
        mock_pedido.rastreio_enviado = True
        mock_pedido.data_entrega = None
        mock_pedido.data_finalizacao = None

        q_items = MagicMock()
        q_items.filter.return_value = q_items
        q_items.all.return_value = [mock_pedido]

        q_cfg = MagicMock()
        q_cfg.filter.return_value = q_cfg
        q_cfg.first.return_value = None

        self.mock_db.query.side_effect = [q_items, q_cfg]
        mock_user = MagicMock()
        mock_user.id_empresa = 1

        sync_info = {"updated": False, "error": "Token ML expirado", "shipment_id": "48700000008"}

        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"), \
             patch("app.core.service.atendai_service.AtendaiService"), \
             patch("app.api.v1.endpoints.generic.log_error") as mock_log_err, \
             patch("app.core.service.meli_service.MeliService") as mock_meli_cls:
            mock_svc = MagicMock()

            async def fake_batch_fail(*args, **kwargs):
                mock_svc.last_sync_info = sync_info
                return False

            mock_svc.update_meli_order_status = AsyncMock(side_effect=fake_batch_fail)
            mock_svc.last_sync_info = {}
            mock_meli_cls.return_value = mock_svc

            res = batch_update_items(
                model_name="pedidos",
                ids=[9708],
                item_data={
                    "situacao": "Entregue",
                    "data_entrega": "2026-12-08",
                    "data_finalizacao": "2026-12-09",
                },
                db=self.mock_db,
                current_user=mock_user,
            )

        self.assertEqual(mock_pedido.data_entrega, date(2026, 12, 8))
        self.assertEqual(mock_pedido.data_finalizacao, date(2026, 12, 9))
        meli_err_calls = [c for c in mock_log_err.call_args_list if len(c.args) >= 4 and c.args[3] == MeliErrorCode.ORDER_SYNC_FAILED]
        self.assertEqual(len(meli_err_calls), 1)
        self.assertEqual(meli_err_calls[0].kwargs["context"].get("last_sync_info"), sync_info)
        self.assertIn("meli_sync_warnings", res)
        self.assertTrue(any("Token ML expirado" in w for w in res["meli_sync_warnings"]))

        # Also test when update_meli_order_status raises an exception
        self.mock_db.query.side_effect = [q_items, q_cfg]
        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"), \
             patch("app.core.service.atendai_service.AtendaiService"), \
             patch("app.api.v1.endpoints.generic.log_error") as mock_log_err2, \
             patch("app.core.service.meli_service.MeliService") as mock_meli_cls2:
            mock_svc2 = MagicMock()
            mock_svc2.update_meli_order_status = AsyncMock(side_effect=RuntimeError("ML timeout"))
            mock_svc2.last_sync_info = {}
            mock_meli_cls2.return_value = mock_svc2

            res_exc = batch_update_items(
                model_name="pedidos",
                ids=[9708],
                item_data={"situacao": "Entregue"},
                db=self.mock_db,
                current_user=mock_user,
            )

        self.assertIn("meli_sync_warnings", res_exc)
        self.assertTrue(len(res_exc["meli_sync_warnings"]) == 1)
        meli_err_calls2 = [c for c in mock_log_err2.call_args_list if len(c.args) >= 4 and c.args[3] == MeliErrorCode.ORDER_SYNC_FAILED]
        self.assertEqual(len(meli_err_calls2), 1)

    def test_generic_router_registers_update_item_with_response_cleanly(self):
        """FastAPI must mount generic.router (including Response parameter on update_item) without FastAPIError."""
        from fastapi import FastAPI
        from app.api.v1.endpoints.generic import router as generic_router

        app = FastAPI()
        app.include_router(generic_router)
        schema = app.openapi()
        self.assertIn("/generic/{model_name}/{id}", schema["paths"])
        self.assertIn("put", schema["paths"]["/generic/{model_name}/{id}"])

    def test_unmapped_intermediate_status_and_missing_ml_ids_skip_cleanly(self):
        """Intermediate ERP statuses (e.g. Embalagem) and missing ML IDs must set benign skipped_reason and not log ORDER_SYNC_FAILED or warn."""
        from app.api.v1.endpoints.generic import batch_update_items, update_item

        svc = MeliService(self.mock_db, self.id_empresa)
        svc.config = MagicMock()
        svc.config.regras_atualizacao_status = []
        svc.config.campo_link_rastreio = None

        # 1) Missing ML IDs resets stale last_sync_info and sets missing_ml_ids
        svc.last_sync_info = {"error": "stale error"}
        ped_no_ids = MagicMock(spec=models.Pedido)
        ped_no_ids.id = 9801
        ped_no_ids.meli_order_id = None
        ped_no_ids.meli_pack_id = None
        ped_no_ids.meli_shipment_id = None
        ped_no_ids.observacao = ""
        ok_no_ids = asyncio.run(svc.update_meli_order_status(ped_no_ids))
        self.assertFalse(ok_no_ids)
        self.assertEqual(svc.last_sync_info.get("skipped_reason"), "missing_ml_ids")
        self.assertNotIn("error", svc.last_sync_info)

        # 2) Intermediate status (Embalagem) resets stale last_sync_info and sets no_target_status
        svc.last_sync_info = {"error": "stale error"}
        ped_emb = MagicMock(spec=models.Pedido)
        ped_emb.id = 9802
        ped_emb.meli_order_id = "2000019800000002"
        ped_emb.meli_shipment_id = "48800000002"
        ped_emb.situacao = models.PedidoSituacaoEnum.embalagem
        ped_emb.status_intelipost = ""
        ok_emb = asyncio.run(svc.update_meli_order_status(ped_emb))
        self.assertFalse(ok_emb)
        self.assertEqual(svc.last_sync_info.get("skipped_reason"), "no_target_status")
        self.assertNotIn("error", svc.last_sync_info)

        # 3) update_item with skipped_reason='no_target_status' does NOT log ORDER_SYNC_FAILED or set X-Meli-Sync-Warning
        self.mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_user = MagicMock()
        mock_user.id_empresa = 1
        db_obj = models.Pedido(
            id=9803,
            id_empresa=1,
            id_vendedor=3,
            origem_venda="Mercado Livre",
            meli_order_id="2000019800000003",
            meli_shipment_id="48800000003",
            situacao=models.PedidoSituacaoEnum.producao,
        )
        mock_crud = MagicMock()
        mock_crud.get.return_value = db_obj
        mock_crud.update.side_effect = lambda db, *, db_obj, obj_in: (
            [setattr(db_obj, k, v) for k, v in obj_in.model_dump(exclude_unset=True).items()],
            db_obj,
        )[1]
        mock_schema = MagicMock()
        mock_schema.from_orm.side_effect = lambda obj: {"id": obj.id}
        fake_registry = {
            "model": models.Pedido,
            "update_schema": schemas.PedidoUpdate,
            "crud": mock_crud,
            "schema": mock_schema,
        }
        resp = Response()

        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.get_registry_entry", return_value=fake_registry), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"), \
             patch("app.api.v1.endpoints.generic.ElasticEmailService") as mock_email_cls, \
             patch("app.core.service.atendai_service.AtendaiService"), \
             patch("app.api.v1.endpoints.generic.log_error") as mock_log_err, \
             patch("app.core.service.meli_service.MeliService") as mock_meli_cls:
            mock_email_cls.return_value.send_trigger_emails = AsyncMock(return_value=[])
            mock_svc = MagicMock()

            async def fake_skip(*args, **kwargs):
                mock_svc.last_sync_info = {"updated": False, "skipped_reason": "no_target_status", "message": "Sem regra"}
                return False

            mock_svc.update_meli_order_status = AsyncMock(side_effect=fake_skip)
            mock_svc.last_sync_info = {}
            mock_meli_cls.return_value = mock_svc

            update_item("pedidos", 9803, {"situacao": "Embalagem"}, db=self.mock_db, current_user=mock_user, response=resp)

        meli_err_calls = [c for c in mock_log_err.call_args_list if len(c.args) >= 4 and c.args[3] == MeliErrorCode.ORDER_SYNC_FAILED]
        self.assertEqual(len(meli_err_calls), 0)
        self.assertNotIn("X-Meli-Sync-Warning", resp.headers)

        # 4) batch_update_items with skipped_reason='no_target_status' does NOT log ORDER_SYNC_FAILED or return meli_sync_warnings
        q_items = MagicMock()
        q_items.filter.return_value = q_items
        q_items.all.return_value = [db_obj]
        q_cfg = MagicMock()
        q_cfg.filter.return_value = q_cfg
        q_cfg.first.return_value = None
        self.mock_db.query.side_effect = [q_items, q_cfg]

        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"), \
             patch("app.core.service.atendai_service.AtendaiService"), \
             patch("app.api.v1.endpoints.generic.log_error") as mock_log_err_batch, \
             patch("app.core.service.meli_service.MeliService") as mock_meli_cls_batch:
            mock_svc_b = MagicMock()

            async def fake_skip_b(*args, **kwargs):
                mock_svc_b.last_sync_info = {"updated": False, "skipped_reason": "no_target_status", "message": "Sem regra"}
                return False

            mock_svc_b.update_meli_order_status = AsyncMock(side_effect=fake_skip_b)
            mock_svc_b.last_sync_info = {}
            mock_meli_cls_batch.return_value = mock_svc_b

            res_b = batch_update_items(
                model_name="pedidos",
                ids=[9803],
                item_data={"situacao": "Embalagem"},
                db=self.mock_db,
                current_user=mock_user,
            )

        meli_err_batch = [c for c in mock_log_err_batch.call_args_list if len(c.args) >= 4 and c.args[3] == MeliErrorCode.ORDER_SYNC_FAILED]
        self.assertEqual(len(meli_err_batch), 0)
        self.assertNotIn("meli_sync_warnings", res_b)

    def test_batch_update_items_resets_last_sync_info_between_items(self):
        """batch_update_items must reset meli_svc.last_sync_info = {} before each item so stale errors do not leak."""
        from app.api.v1.endpoints.generic import batch_update_items

        ped1 = MagicMock(spec=models.Pedido)
        ped1.id = 9811
        ped1.id_sequencial = 9811
        ped1.id_empresa = 1
        ped1.situacao = models.PedidoSituacaoEnum.despachado
        ped1.origem_venda = "Mercado Livre"
        ped1.observacao = ""
        ped1.meli_order_id = "2000019811"
        ped1.meli_pack_id = None
        ped1.meli_shipment_id = "489811"
        ped1.shopee_order_sn = None
        ped1.rastreio_enviado = True

        ped2 = MagicMock(spec=models.Pedido)
        ped2.id = 9812
        ped2.id_sequencial = 9812
        ped2.id_empresa = 1
        ped2.situacao = models.PedidoSituacaoEnum.despachado
        ped2.origem_venda = "Mercado Livre"
        ped2.observacao = ""
        ped2.meli_order_id = "2000019812"
        ped2.meli_pack_id = None
        ped2.meli_shipment_id = "489812"
        ped2.shopee_order_sn = None
        ped2.rastreio_enviado = True

        q_items = MagicMock()
        q_items.filter.return_value = q_items
        q_items.all.return_value = [ped1, ped2]
        q_cfg = MagicMock()
        q_cfg.filter.return_value = q_cfg
        q_cfg.first.return_value = None
        self.mock_db.query.side_effect = [q_items, q_cfg]

        mock_user = MagicMock()
        mock_user.id_empresa = 1
        observed_entry_sync_info = []

        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"), \
             patch("app.core.service.atendai_service.AtendaiService"), \
             patch("app.api.v1.endpoints.generic.log_error") as mock_log_err, \
             patch("app.core.service.meli_service.MeliService") as mock_meli_cls:
            mock_svc = MagicMock()
            mock_svc.last_sync_info = {"error": "preexisting"}

            async def fake_per_item(pedido, *args, **kwargs):
                observed_entry_sync_info.append(dict(mock_svc.last_sync_info or {}))
                if pedido.id == 9811:
                    mock_svc.last_sync_info = {"updated": False, "error": "Falha item 1"}
                    return False
                raise RuntimeError("Timeout item 2")

            mock_svc.update_meli_order_status = AsyncMock(side_effect=fake_per_item)
            mock_meli_cls.return_value = mock_svc

            res = batch_update_items(
                model_name="pedidos",
                ids=[9811, 9812],
                item_data={"situacao": "Entregue"},
                db=self.mock_db,
                current_user=mock_user,
            )

        self.assertEqual(observed_entry_sync_info, [{}, {}])
        warnings = res.get("meli_sync_warnings", [])
        self.assertEqual(len(warnings), 2)
        self.assertIn("Falha item 1", warnings[0])
        self.assertNotIn("Falha item 1", warnings[1])
        meli_err_calls = [c for c in mock_log_err.call_args_list if len(c.args) >= 4 and c.args[3] == MeliErrorCode.ORDER_SYNC_FAILED]
        self.assertEqual(len(meli_err_calls), 2)

    def test_update_item_header_sanitization_and_sync_ok_none(self):
        """X-Meli-Sync-Warning must strip newlines / encode latin-1 safely and handle sync_ok is None (exception inside _exec_async)."""
        from app.api.v1.endpoints.generic import update_item

        self.mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_user = MagicMock()
        mock_user.id_empresa = 1

        db_obj = models.Pedido(
            id=9820,
            id_empresa=1,
            id_vendedor=3,
            origem_venda="Mercado Livre",
            meli_order_id="2000019820",
            meli_shipment_id="489820",
            situacao=models.PedidoSituacaoEnum.despachado,
        )
        mock_crud = MagicMock()
        mock_crud.get.return_value = db_obj
        mock_crud.update.side_effect = lambda db, *, db_obj, obj_in: (
            [setattr(db_obj, k, v) for k, v in obj_in.model_dump(exclude_unset=True).items()],
            db_obj,
        )[1]
        mock_schema = MagicMock()
        mock_schema.from_orm.side_effect = lambda obj: {"id": obj.id}
        fake_registry = {
            "model": models.Pedido,
            "update_schema": schemas.PedidoUpdate,
            "crud": mock_crud,
            "schema": mock_schema,
        }

        # 1) Newlines + non-latin-1 char
        resp1 = Response()
        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.get_registry_entry", return_value=fake_registry), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"), \
             patch("app.api.v1.endpoints.generic.ElasticEmailService") as mock_email_cls, \
             patch("app.core.service.atendai_service.AtendaiService"), \
             patch("app.api.v1.endpoints.generic.log_error"), \
             patch("app.core.service.meli_service.MeliService") as mock_meli_cls:
            mock_email_cls.return_value.send_trigger_emails = AsyncMock(return_value=[])
            mock_svc = MagicMock()

            async def fake_newline_fail(*args, **kwargs):
                mock_svc.last_sync_info = {"error": "Erro linha 1\r\nlinha 2 🚀"}
                return False

            mock_svc.update_meli_order_status = AsyncMock(side_effect=fake_newline_fail)
            mock_svc.last_sync_info = {}
            mock_meli_cls.return_value = mock_svc

            update_item("pedidos", 9820, {"situacao": "Entregue"}, db=self.mock_db, current_user=mock_user, response=resp1)

        hdr1 = resp1.headers.get("X-Meli-Sync-Warning", "")
        self.assertNotIn("\r", hdr1)
        self.assertNotIn("\n", hdr1)
        hdr1.encode("latin-1")  # Must not raise UnicodeEncodeError
        self.assertIn("Erro linha 1", hdr1)

        # 2) Exception inside update_meli_order_status -> _exec_async returns None
        db_obj.situacao = models.PedidoSituacaoEnum.despachado
        resp2 = Response()
        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.get_registry_entry", return_value=fake_registry), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"), \
             patch("app.api.v1.endpoints.generic.ElasticEmailService") as mock_email_cls, \
             patch("app.core.service.atendai_service.AtendaiService"), \
             patch("app.api.v1.endpoints.generic.log_error") as mock_log_err2, \
             patch("app.core.service.meli_service.MeliService") as mock_meli_cls2:
            mock_email_cls.return_value.send_trigger_emails = AsyncMock(return_value=[])
            mock_svc2 = MagicMock()
            mock_svc2.update_meli_order_status = AsyncMock(side_effect=RuntimeError("Erro ML interno"))
            mock_svc2.last_sync_info = {}
            mock_meli_cls2.return_value = mock_svc2

            update_item("pedidos", 9820, {"situacao": "Entregue"}, db=self.mock_db, current_user=mock_user, response=resp2)

        meli_err2 = [c for c in mock_log_err2.call_args_list if len(c.args) >= 4 and c.args[3] == MeliErrorCode.ORDER_SYNC_FAILED]
        self.assertEqual(len(meli_err2), 1)
        self.assertIn("X-Meli-Sync-Warning", resp2.headers)

    def test_update_item_manual_meli_status_preserves_explicit_distinct_situacao(self):
        """If payload explicitly sets a distinct situacao alongside manual meli_status_envio, do not overwrite it with ML transition."""
        from app.api.v1.endpoints.generic import update_item

        self.mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_user = MagicMock()
        mock_user.id_empresa = 1

        db_obj = models.Pedido(
            id=9830,
            id_empresa=1,
            id_vendedor=3,
            origem_venda="Mercado Livre",
            meli_order_id="2000019830",
            meli_shipment_id="489830",
            meli_status_envio="shipped",
            situacao=models.PedidoSituacaoEnum.despachado,
        )
        mock_crud = MagicMock()
        mock_crud.get.return_value = db_obj
        mock_crud.update.side_effect = lambda db, *, db_obj, obj_in: (
            [setattr(db_obj, k, v) for k, v in obj_in.model_dump(exclude_unset=True).items()],
            db_obj,
        )[1]
        mock_schema = MagicMock()
        mock_schema.from_orm.side_effect = lambda obj: obj
        fake_registry = {
            "model": models.Pedido,
            "update_schema": schemas.PedidoUpdate,
            "crud": mock_crud,
            "schema": mock_schema,
        }

        async def fake_ml_delivered(pedido, target_status=None, is_manual=False):
            pedido.meli_status_envio = "delivered"
            pedido.situacao = models.PedidoSituacaoEnum.entregue
            return True

        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.get_registry_entry", return_value=fake_registry), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"), \
             patch("app.api.v1.endpoints.generic.ElasticEmailService") as mock_email_cls, \
             patch("app.core.service.atendai_service.AtendaiService"), \
             patch("app.core.service.meli_service.MeliService") as mock_meli_cls:
            mock_email_cls.return_value.send_trigger_emails = AsyncMock(return_value=[])
            mock_svc = MagicMock()
            mock_svc.update_meli_order_status = AsyncMock(side_effect=fake_ml_delivered)
            mock_meli_cls.return_value = mock_svc

            res = update_item(
                "pedidos",
                9830,
                {"meli_status_envio": "delivered", "situacao": "Cancelado"},
                db=self.mock_db,
                current_user=mock_user,
            )

        self.assertEqual(res.meli_status_envio, "delivered")
        self.assertEqual(res.situacao, models.PedidoSituacaoEnum.cancelado)


if __name__ == "__main__":
    unittest.main()
