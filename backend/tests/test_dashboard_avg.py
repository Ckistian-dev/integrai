import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.api.v1.endpoints.dashboard import (
    DynamicCardQuery,
    DynamicSeries,
    get_dynamic_card_data,
)


class _FakeCol:
    def __init__(self, name="total"):
        self.name = name
        self.type = SimpleNamespace(python_type=float)

    def label(self, label_name):
        return (self.name, label_name)

    def asc(self):
        return self

    def desc(self):
        return self

    def __eq__(self, other):
        return True


class _FakeTable:
    columns = {}


class _FakeModel:
    __table__ = _FakeTable()
    id_empresa = _FakeCol("id_empresa")
    id_sequencial = _FakeCol("id_sequencial")
    total = _FakeCol("total")
    data_pedido = _FakeCol("data_pedido")


class TestDashboardAvgAggregation(unittest.TestCase):
    @patch("app.api.v1.endpoints.dashboard.verify_model_access")
    @patch("app.api.v1.endpoints.dashboard.get_registry_entry")
    @patch("app.api.v1.endpoints.dashboard.resolve_model_field")
    def test_metrica_avg_returns_weighted_components(
        self, mock_resolve, mock_registry, mock_verify
    ):
        mock_registry.return_value = {"model": _FakeModel}
        mock_resolve.side_effect = lambda m, f, j, q: (getattr(m, f, None), q)

        db = MagicMock()
        db.query().filter().with_entities().one.return_value = (18750.0, 37500.0, 2)
        user = SimpleNamespace(id_empresa=1)

        query = DynamicCardQuery(
            modelo="pedidos",
            campo="total",
            operacao="avg",
            tipo="metrica",
        )
        result = get_dynamic_card_data(query, db=db, current_user=user)

        self.assertEqual(result, {"value": 18750.0, "_sum": 37500.0, "_count": 2})

    @patch("app.api.v1.endpoints.dashboard.inspect")
    @patch("app.api.v1.endpoints.dashboard.verify_model_access")
    @patch("app.api.v1.endpoints.dashboard.get_registry_entry")
    @patch("app.api.v1.endpoints.dashboard.resolve_model_field")
    @patch("app.api.v1.endpoints.dashboard.func")
    def test_chart_series_avg_returns_sum_and_count_and_fills_zeros(
        self, mock_func, mock_resolve, mock_registry, mock_verify, mock_inspect
    ):
        mock_registry.return_value = {"model": _FakeModel}
        mock_resolve.side_effect = lambda m, f, j, q: (getattr(m, f, None), q)
        mock_func.sum.return_value = _FakeCol("sum")
        mock_func.avg.return_value = _FakeCol("avg")
        mock_func.count.return_value = _FakeCol("count")
        mock_inspect.return_value = SimpleNamespace(relationships={})

        row = SimpleNamespace(
            name=date(2026, 12, 9),
            s_vendas=37000.0,
            s_media=37000.0,
            s_media__sum=37000.0,
            s_media__count=1,
        )
        db = MagicMock()
        q = MagicMock()
        db.query.return_value = q
        q.filter.return_value = q
        q.with_entities.return_value = q
        q.group_by.return_value = q
        q.order_by.return_value = q
        q.all.return_value = [row]
        user = SimpleNamespace(id_empresa=1)

        query = DynamicCardQuery(
            modelo="pedidos",
            campo="total",
            agrupar_por="data_pedido",
            tipo="composed",
            eixo_x_preencher_vazio=True,
            filtros=[{"field": "data_pedido", "operator": "date_range", "value": "2026-12-09,2026-12-10"}],
            series=[
                DynamicSeries(id="s_vendas", nome="Vendas", tipo="barra", campo="total", operacao="sum", formato="moeda"),
                DynamicSeries(id="s_media", nome="Média", tipo="linha", campo="total", operacao="avg", formato="moeda"),
            ],
        )
        result = get_dynamic_card_data(query, db=db, current_user=user)

        self.assertEqual(len(result), 2)
        self.assertEqual(
            result[0],
            {
                "name": "2026-12-09",
                "s_vendas": 37000.0,
                "s_media": 37000.0,
                "s_media__sum": 37000.0,
                "s_media__count": 1,
            },
        )
        self.assertEqual(
            result[1],
            {
                "name": "2026-12-10",
                "s_vendas": 0.0,
                "s_media": 0.0,
                "s_media__sum": 0.0,
                "s_media__count": 0,
            },
        )

    @patch("app.api.v1.endpoints.dashboard.inspect")
    @patch("app.api.v1.endpoints.dashboard.verify_model_access")
    @patch("app.api.v1.endpoints.dashboard.get_registry_entry")
    @patch("app.api.v1.endpoints.dashboard.resolve_model_field")
    @patch("app.api.v1.endpoints.dashboard.func")
    def test_legacy_chart_avg_returns_weighted_components(
        self, mock_func, mock_resolve, mock_registry, mock_verify, mock_inspect
    ):
        mock_registry.return_value = {"model": _FakeModel}
        mock_resolve.side_effect = lambda m, f, j, q: (getattr(m, f, None), q)
        mock_func.sum.return_value = _FakeCol("sum")
        mock_func.avg.return_value = _FakeCol("avg")
        mock_func.count.return_value = _FakeCol("count")
        mock_inspect.return_value = SimpleNamespace(relationships={})

        row = SimpleNamespace(
            name=date(2026, 12, 9),
            value0=517.24,
            value0__sum=15000.0,
            value0__count=29,
        )
        db = MagicMock()
        q = MagicMock()
        db.query.return_value = q
        q.filter.return_value = q
        q.with_entities.return_value = q
        q.group_by.return_value = q
        q.order_by.return_value = q
        q.all.return_value = [row]
        user = SimpleNamespace(id_empresa=1)

        query = DynamicCardQuery(
            modelo="pedidos",
            campo="total",
            agrupar_por="data_pedido",
            operacao="avg",
            tipo="barra",
            eixo_x_preencher_vazio=False,
        )
        result = get_dynamic_card_data(query, db=db, current_user=user)

        self.assertEqual(
            result,
            [
                {
                    "name": "2026-12-09",
                    "value0": 517.24,
                    "value0__sum": 15000.0,
                    "value0__count": 29,
                    "value": 517.24,
                    "value__sum": 15000.0,
                    "value__count": 29,
                }
            ],
        )


if __name__ == "__main__":
    unittest.main()
