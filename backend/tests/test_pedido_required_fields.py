import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from app.api.v1.endpoints.generic import (
    _validate_pedido_required_fields,
    create_item,
    update_item,
)
from app.api.v1.endpoints.metadata import get_model_metadata
from app.core.db import models


class TestPedidoRequiredFields(unittest.TestCase):
    def _make_user(self):
        return SimpleNamespace(id=1, id_empresa=1)

    def _make_db(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        return db

    def test_pedido_model_columns_remain_nullable_with_required_info(self):
        """Colunas id_vendedor e origem_venda devem permanecer nullable=True no banco e ter info['required']=True."""
        col_vendedor = models.Pedido.__table__.columns.get("id_vendedor")
        col_canal = models.Pedido.__table__.columns.get("origem_venda")

        self.assertIsNotNone(col_vendedor)
        self.assertIsNotNone(col_canal)
        self.assertTrue(col_vendedor.nullable)
        self.assertTrue(col_canal.nullable)
        self.assertTrue((col_vendedor.info or {}).get("required"))
        self.assertTrue((col_canal.info or {}).get("required"))

    def test_metadata_pedidos_marks_vendedor_and_origem_venda_required(self):
        """O endpoint de metadados para pedidos deve retornar required=True para id_vendedor e origem_venda."""
        meta = get_model_metadata("pedidos", current_user=self._make_user())
        fields_by_name = {f.name: f for f in meta.fields}

        self.assertIn("id_vendedor", fields_by_name)
        self.assertIn("origem_venda", fields_by_name)
        self.assertTrue(fields_by_name["id_vendedor"].required)
        self.assertTrue(fields_by_name["origem_venda"].required)

    def test_create_item_pedidos_rejects_missing_or_empty_vendedor(self):
        """POST /generic/pedidos deve rejeitar id_vendedor ausente, None ou vazio."""
        db = self._make_db()
        user = self._make_user()

        for payload in [
            {"origem_venda": "Balcão"},
            {"id_vendedor": None, "origem_venda": "Balcão"},
            {"id_vendedor": "", "origem_venda": "Balcão"},
            {"id_vendedor": "   ", "origem_venda": "Balcão"},
        ]:
            with self.subTest(payload=payload):
                with patch("app.api.v1.endpoints.generic.verify_model_access"), \
                     patch("app.api.v1.endpoints.generic.resolve_related_ids"):
                    with self.assertRaises(HTTPException) as ctx:
                        create_item("pedidos", dict(payload), db=db, current_user=user)
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertIn("Vendedor", ctx.exception.detail)

    def test_create_item_pedidos_rejects_missing_or_empty_origem_venda(self):
        """POST /generic/pedidos deve rejeitar origem_venda ausente, None ou vazia após strip."""
        db = self._make_db()
        user = self._make_user()

        for payload in [
            {"id_vendedor": 10},
            {"id_vendedor": 10, "origem_venda": None},
            {"id_vendedor": 10, "origem_venda": ""},
            {"id_vendedor": 10, "origem_venda": "   "},
        ]:
            with self.subTest(payload=payload):
                with patch("app.api.v1.endpoints.generic.verify_model_access"), \
                     patch("app.api.v1.endpoints.generic.resolve_related_ids"):
                    with self.assertRaises(HTTPException) as ctx:
                        create_item("pedidos", dict(payload), db=db, current_user=user)
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertIn("Canal de Venda", ctx.exception.detail)

    def test_create_item_pedidos_accepts_valid_vendedor_and_origem_venda(self):
        """POST /generic/pedidos deve aceitar quando id_vendedor e origem_venda válidos são informados."""
        db = self._make_db()
        user = self._make_user()

        mock_crud = MagicMock()
        created_item = SimpleNamespace(
            id=100,
            id_vendedor=10,
            origem_venda="Balcão",
            situacao=models.PedidoSituacaoEnum.orcamento,
        )
        mock_crud.create.return_value = created_item

        mock_schema = MagicMock()
        mock_schema.from_orm.return_value = {"id": 100, "id_vendedor": 10, "origem_venda": "Balcão"}

        fake_registry = {
            "model": models.Pedido,
            "create_schema": lambda **kwargs: SimpleNamespace(**kwargs),
            "crud": mock_crud,
            "schema": mock_schema,
        }

        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.get_registry_entry", return_value=fake_registry), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"):
            result = create_item(
                "pedidos",
                {"id_vendedor": 10, "origem_venda": " Balcão "},
                db=db,
                current_user=user,
            )

        self.assertEqual(result["id_vendedor"], 10)
        self.assertEqual(result["origem_venda"], "Balcão")
        mock_crud.create.assert_called_once()

    def test_update_item_pedidos_rejects_when_effective_fields_missing_or_cleared(self):
        """PUT /generic/pedidos/{id} deve rejeitar se campo efetivo estiver ausente no pedido antigo ou for limpo."""
        db = self._make_db()
        user = self._make_user()

        cases = [
            # Pedido antigo sem id_vendedor, update não envia id_vendedor
            (SimpleNamespace(id=1, id_vendedor=None, origem_venda="Site"), {"observacao": "teste"}, "Vendedor"),
            # Pedido antigo sem origem_venda, update não envia origem_venda
            (SimpleNamespace(id=1, id_vendedor=5, origem_venda=None), {"observacao": "teste"}, "Canal de Venda"),
            # Update tenta limpar id_vendedor
            (SimpleNamespace(id=1, id_vendedor=5, origem_venda="Site"), {"id_vendedor": None}, "Vendedor"),
            (SimpleNamespace(id=1, id_vendedor=5, origem_venda="Site"), {"id_vendedor": ""}, "Vendedor"),
            # Update tenta limpar origem_venda
            (SimpleNamespace(id=1, id_vendedor=5, origem_venda="Site"), {"origem_venda": None}, "Canal de Venda"),
            (SimpleNamespace(id=1, id_vendedor=5, origem_venda="Site"), {"origem_venda": "   "}, "Canal de Venda"),
        ]

        for db_obj, payload, expected_msg in cases:
            with self.subTest(db_obj=db_obj, payload=payload):
                mock_crud = MagicMock()
                mock_crud.get.return_value = db_obj
                fake_registry = {
                    "model": models.Pedido,
                    "crud": mock_crud,
                }
                with patch("app.api.v1.endpoints.generic.verify_model_access"), \
                     patch("app.api.v1.endpoints.generic.get_registry_entry", return_value=fake_registry), \
                     patch("app.api.v1.endpoints.generic.resolve_related_ids"):
                    with self.assertRaises(HTTPException) as ctx:
                        update_item("pedidos", 1, dict(payload), db=db, current_user=user)
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertIn(expected_msg, ctx.exception.detail)

    def test_update_item_pedidos_accepts_when_effective_fields_present(self):
        """PUT /generic/pedidos/{id} deve aceitar quando ambos os campos efetivos estão preenchidos."""
        db = self._make_db()
        user = self._make_user()

        # Caso 1: pedido antigo sem vendedor, mas update preenche
        db_obj = models.Pedido(
            id=1,
            id_vendedor=None,
            origem_venda="Site",
            situacao=models.PedidoSituacaoEnum.orcamento,
        )
        updated_obj = models.Pedido(
            id=1,
            id_vendedor=7,
            origem_venda="Site",
            situacao=models.PedidoSituacaoEnum.orcamento,
        )

        mock_crud = MagicMock()
        mock_crud.get.return_value = db_obj
        mock_crud.update.return_value = updated_obj

        mock_schema = MagicMock()
        mock_schema.from_orm.return_value = {"id": 1, "id_vendedor": 7, "origem_venda": "Site"}

        fake_registry = {
            "model": models.Pedido,
            "update_schema": lambda **kwargs: SimpleNamespace(**kwargs),
            "crud": mock_crud,
            "schema": mock_schema,
        }

        with patch("app.api.v1.endpoints.generic.verify_model_access"), \
             patch("app.api.v1.endpoints.generic.get_registry_entry", return_value=fake_registry), \
             patch("app.api.v1.endpoints.generic.resolve_related_ids"):
            result = update_item("pedidos", 1, {"id_vendedor": 7}, db=db, current_user=user)

        self.assertEqual(result["id_vendedor"], 7)
        self.assertEqual(result["origem_venda"], "Site")
        mock_crud.update.assert_called_once()

    def test_validate_helper_direct(self):
        """Testa diretamente o helper _validate_pedido_required_fields."""
        _validate_pedido_required_fields({"id_vendedor": 3, "origem_venda": "Mercado Livre"})
        _validate_pedido_required_fields({}, db_obj=SimpleNamespace(id_vendedor=3, origem_venda="Shopee"))

        for invalid_vendedor in (0, -1, False):
            with self.subTest(invalid_vendedor=invalid_vendedor):
                with self.assertRaises(HTTPException) as ctx:
                    _validate_pedido_required_fields({"id_vendedor": invalid_vendedor, "origem_venda": "Site"})
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertIn("Vendedor", ctx.exception.detail)


if __name__ == "__main__":
    unittest.main()
