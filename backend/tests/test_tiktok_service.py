import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException

from app.core.db import models, schemas
from app.core.service.tiktok_service import TiktokService


def test_tiktok_configuracao_model_has_new_columns():
    cols = models.TiktokConfiguracao.__table__.columns
    expected_cols = [
        "service_id",
        "shop_cipher",
        "ambiente",
        "seller_name",
        "access_token_expires_at",
        "refresh_token_expires_at",
    ]
    for col_name in expected_cols:
        assert col_name in cols, f"Coluna ausente em TiktokConfiguracao: {col_name}"
        assert cols[col_name].info.get("tab") == "Conexão"

    assert cols["ambiente"].nullable is False
    assert cols["ambiente"].default.arg == "producao"


def test_pedido_model_has_tiktok_columns():
    cols = models.Pedido.__table__.columns
    expected_cols = [
        "tiktok_order_id",
        "tiktok_order_status",
        "tiktok_historico",
    ]
    for col_name in expected_cols:
        assert col_name in cols, f"Coluna ausente em Pedido: {col_name}"
        assert cols[col_name].info.get("tab") == "Integrações"
        assert cols[col_name].info.get("sub_tab") == "Tiktok Shop"

    assert cols["tiktok_order_id"].index is True


def test_tiktok_configuracao_schemas_have_new_fields():
    cfg = schemas.TiktokConfiguracaoCreate(
        app_key="key_123",
        app_secret="sec_456",
        service_id="7312345678901234567",
        shop_cipher="cipher_abc",
        ambiente="sandbox",
        seller_name="Loja Teste",
        access_token_expires_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        refresh_token_expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    assert cfg.service_id == "7312345678901234567"
    assert cfg.shop_cipher == "cipher_abc"
    assert cfg.ambiente == "sandbox"
    assert cfg.seller_name == "Loja Teste"

    cfg_default = schemas.TiktokConfiguracaoCreate(
        app_key="key_123",
        app_secret="sec_456",
    )
    assert cfg_default.ambiente == "producao"

    cfg_upd = schemas.TiktokConfiguracaoUpdate(ambiente="sandbox")
    assert cfg_upd.ambiente == "sandbox"

    cfg_upd_empty = schemas.TiktokConfiguracaoUpdate()
    assert cfg_upd_empty.ambiente is None


def test_tiktok_pedido_list_item_supports_id_and_order_id():
    now = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)

    # Construção com ambos os pares de campos
    item_full = schemas.TiktokPedidoListItem(
        id="TT123",
        order_id="TT123",
        create_time=now,
        order_status="AWAITING_SHIPMENT",
        payment_method="PIX",
        payment_amount=199.90,
        total_amount=199.90,
        buyer_email="cliente@example.com",
        ja_importado=False,
    )
    assert item_full.id == "TT123"
    assert item_full.order_id == "TT123"
    assert item_full.payment_amount == 199.90
    assert item_full.total_amount == 199.90

    # Construção usando apenas id e payment_amount (padrão metadata.py)
    item_primary = schemas.TiktokPedidoListItem(
        id="TT456",
        create_time=now,
        order_status="COMPLETED",
        payment_amount=50.0,
    )
    assert item_primary.id == "TT456"
    assert item_primary.payment_amount == 50.0

    # Construção usando apenas order_id e total_amount (compatibilidade legada)
    item_legacy = schemas.TiktokPedidoListItem(
        order_id="TT789",
        create_time=now,
        order_status="UNPAID",
        total_amount=75.5,
    )
    assert item_legacy.order_id == "TT789"
    assert item_legacy.total_amount == 75.5



def _make_mock_db(config):
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = config
    return db


def _make_config(**overrides):
    defaults = {
        "id_empresa": 1,
        "app_key": "test_app_key",
        "app_secret": "test_app_secret",
        "service_id": "7312345678901234567",
        "shop_id": None,
        "shop_cipher": None,
        "ambiente": "producao",
        "seller_name": None,
        "access_token": "tok_abc",
        "refresh_token": "ref_xyz",
        "access_token_expires_at": datetime.now(timezone.utc) + timedelta(hours=2),
        "refresh_token_expires_at": datetime.now(timezone.utc) + timedelta(days=30),
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_get_api_base_sandbox_vs_producao():
    cfg_prod = _make_config(ambiente="producao")
    svc_prod = TiktokService(_make_mock_db(cfg_prod), id_empresa=1)
    assert svc_prod._get_api_base() == "https://open-api.tiktokglobalshop.com"
    assert svc_prod.api_base == "https://open-api.tiktokglobalshop.com"
    assert svc_prod.auth_url_base == "https://services.tiktokshop.com/open/authorize"

    cfg_sbx = _make_config(ambiente="sandbox")
    svc_sbx = TiktokService(_make_mock_db(cfg_sbx), id_empresa=1)
    assert svc_sbx._get_api_base() == "https://open-api-sandbox.tiktokglobalshop.com"
    assert svc_sbx.api_base == "https://open-api-sandbox.tiktokglobalshop.com"


def test_generate_signature_get_excludes_sign_and_access_token():
    cfg = _make_config(app_secret="my_secret")
    svc = TiktokService(_make_mock_db(cfg), id_empresa=1)

    path = "/authorization/202309/shops"
    params = {
        "timestamp": "1700000000",
        "app_key": "my_key",
        "sign": "should_be_ignored",
        "access_token": "should_also_be_ignored",
    }
    expected_base = f"{path}app_keymy_keytimestamp1700000000"
    expected_payload = f"my_secret{expected_base}my_secret"
    expected_sign = hmac.new(
        b"my_secret", expected_payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    assert svc._generate_signature(path, params) == expected_sign


def test_generate_signature_post_with_body():
    cfg = _make_config(app_secret="sec_123")
    svc = TiktokService(_make_mock_db(cfg), id_empresa=1)

    path = "/order/202309/orders/search"
    params = {"app_key": "k1", "shop_cipher": "cip1", "timestamp": "1700000001"}
    body_str = json.dumps({"page_size": 20}, separators=(",", ":"), ensure_ascii=False)

    expected_payload = (
        f"sec_123{path}app_keyk1shop_ciphercip1timestamp1700000001{body_str}sec_123"
    )
    expected_sign = hmac.new(
        b"sec_123", expected_payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    assert svc._generate_signature(path, params, body_str=body_str) == expected_sign


def test_get_auth_url_uses_services_domain_and_service_id():
    cfg = _make_config(service_id="svc_999", app_key="key_111")
    svc = TiktokService(_make_mock_db(cfg), id_empresa=42)
    res = svc.get_auth_url()

    parsed = urlparse(res["url"])
    qs = parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "services.tiktokshop.com"
    assert parsed.path == "/open/authorize"
    assert qs["service_id"] == ["svc_999"]
    assert qs["state"] == ["42"]


def test_get_auth_url_falls_back_to_app_key_and_raises_when_missing():
    cfg_fallback = _make_config(service_id=None, app_key="key_fallback")
    svc_fallback = TiktokService(_make_mock_db(cfg_fallback), id_empresa=7)
    res = svc_fallback.get_auth_url()
    qs = parse_qs(urlparse(res["url"]).query)
    assert qs["service_id"] == ["key_fallback"]

    cfg_missing = _make_config(service_id=None, app_key=None)
    svc_missing = TiktokService(_make_mock_db(cfg_missing), id_empresa=7)
    with pytest.raises(HTTPException) as exc_info:
        svc_missing.get_auth_url()
    assert exc_info.value.status_code == 400


def test_authenticate_saves_tokens_expirations_and_fetches_shop_cipher():
    cfg = _make_config(access_token=None, refresh_token=None, shop_cipher=None, shop_id=None)
    db = _make_mock_db(cfg)
    svc = TiktokService(db, id_empresa=1)

    token_resp = MagicMock()
    token_resp.json.return_value = {
        "code": 0,
        "data": {
            "access_token": "new_access_123",
            "refresh_token": "new_refresh_456",
            "access_token_expire_in": 1800000000,
            "refresh_token_expire_in": 1805000000,
            "seller_name": "Loja Oficial",
        },
    }

    shops_resp = MagicMock()
    shops_resp.status_code = 200
    shops_resp.json.return_value = {
        "code": 0,
        "data": {
            "shops": [
                {
                    "id": "shop_777",
                    "cipher": "cipher_777",
                    "name": "Loja Oficial BR",
                }
            ]
        },
    }

    with patch("app.core.service.tiktok_service.requests.get", return_value=token_resp) as mock_get, \
         patch("app.core.service.tiktok_service.requests.request", return_value=shops_resp) as mock_req:
        result = svc.authenticate("auth_code_abc")

    mock_get.assert_called_once()
    call_args, call_kwargs = mock_get.call_args
    assert call_args[0] == "https://auth.tiktok-shops.com/api/v2/token/get"
    assert call_kwargs["params"]["auth_code"] == "auth_code_abc"
    assert call_kwargs["params"]["grant_type"] == "authorized_code"
    assert call_kwargs["timeout"] == 30

    assert cfg.access_token == "new_access_123"
    assert cfg.refresh_token == "new_refresh_456"
    assert cfg.access_token_expires_at == datetime.fromtimestamp(1800000000, tz=timezone.utc)
    assert cfg.refresh_token_expires_at == datetime.fromtimestamp(1805000000, tz=timezone.utc)
    assert cfg.shop_id == "shop_777"
    assert cfg.shop_cipher == "cipher_777"
    assert cfg.seller_name == "Loja Oficial BR"
    assert db.commit.call_count >= 2
    assert result["message"] == "Autenticado com sucesso!"
    mock_req.assert_called_once()


def test_refresh_access_token_rotates_tokens():
    cfg = _make_config(access_token="old_acc", refresh_token="old_ref")
    db = _make_mock_db(cfg)
    svc = TiktokService(db, id_empresa=1)

    refresh_resp = MagicMock()
    refresh_resp.json.return_value = {
        "code": 0,
        "data": {
            "access_token": "rotated_acc",
            "refresh_token": "rotated_ref",
            "access_token_expire_in": 1800001000,
            "refresh_token_expire_in": 1805001000,
        },
    }

    with patch("app.core.service.tiktok_service.requests.get", return_value=refresh_resp) as mock_get:
        data = svc.refresh_access_token()

    mock_get.assert_called_once()
    call_args, call_kwargs = mock_get.call_args
    assert call_args[0] == "https://auth.tiktok-shops.com/api/v2/token/refresh"
    assert call_kwargs["params"]["grant_type"] == "refresh_token"
    assert call_kwargs["params"]["refresh_token"] == "old_ref"
    assert call_kwargs["timeout"] == 30

    assert cfg.access_token == "rotated_acc"
    assert cfg.refresh_token == "rotated_ref"
    assert cfg.access_token_expires_at == datetime.fromtimestamp(1800001000, tz=timezone.utc)
    assert cfg.refresh_token_expires_at == datetime.fromtimestamp(1805001000, tz=timezone.utc)
    assert data["access_token"] == "rotated_acc"
    db.commit.assert_called_once()


def test_refresh_access_token_missing_refresh_token_raises_401():
    cfg = _make_config(refresh_token=None)
    svc = TiktokService(_make_mock_db(cfg), id_empresa=1)
    with pytest.raises(HTTPException) as exc_info:
        svc.refresh_access_token()
    assert exc_info.value.status_code in (401, 403)


def test_make_request_requires_access_token():
    cfg = _make_config(access_token=None)
    svc = TiktokService(_make_mock_db(cfg), id_empresa=1)
    with pytest.raises(HTTPException) as exc_info:
        svc._make_request("GET", "/authorization/202309/shops", include_shop_cipher=False)
    assert exc_info.value.status_code == 403


def test_make_request_retries_once_on_expired_token_error():
    cfg = _make_config(
        access_token="expiring_tok",
        refresh_token="ref_tok",
        shop_cipher="cipher_1",
        access_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    db = _make_mock_db(cfg)
    svc = TiktokService(db, id_empresa=1)

    expired_resp = MagicMock()
    expired_resp.status_code = 200
    expired_resp.json.return_value = {"code": 105002, "message": "Access token expired"}

    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.json.return_value = {"code": 0, "data": {"orders": [{"id": "ORD-1"}]}}

    refresh_resp = MagicMock()
    refresh_resp.json.return_value = {
        "code": 0,
        "data": {
            "access_token": "fresh_tok",
            "refresh_token": "fresh_ref",
            "access_token_expire_in": 1900000000,
            "refresh_token_expire_in": 1905000000,
        },
    }

    with patch("app.core.service.tiktok_service.requests.request", side_effect=[expired_resp, ok_resp]) as mock_req, \
         patch("app.core.service.tiktok_service.requests.get", return_value=refresh_resp) as mock_get:
        data = svc._make_request("POST", "/order/202309/orders/search", body={"page_size": 10})

    assert data == {"orders": [{"id": "ORD-1"}]}
    assert mock_get.call_count == 1
    assert mock_req.call_count == 2
    assert cfg.access_token == "fresh_tok"
    # Second request must carry the new token and deterministic JSON body
    second_call = mock_req.call_args_list[1]
    assert second_call.kwargs["headers"]["x-tts-access-token"] == "fresh_tok"
    assert second_call.kwargs["data"] == b'{"page_size":10}'
    assert second_call.kwargs["params"]["shop_cipher"] == "cipher_1"
    assert "sign" in second_call.kwargs["params"]


def test_make_request_proactive_refresh_handles_naive_datetime():
    # Naive datetime within 5 minutes of expiry
    naive_soon = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=2)
    cfg = _make_config(
        access_token="soon_exp",
        refresh_token="ref_tok",
        access_token_expires_at=naive_soon,
    )
    db = _make_mock_db(cfg)
    svc = TiktokService(db, id_empresa=1)

    refresh_resp = MagicMock()
    refresh_resp.json.return_value = {
        "code": 0,
        "data": {
            "access_token": "proactive_tok",
            "refresh_token": "proactive_ref",
            "access_token_expire_in": 1900000000,
            "refresh_token_expire_in": 1905000000,
        },
    }
    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.json.return_value = {"code": 0, "data": {"shops": []}}

    with patch("app.core.service.tiktok_service.requests.get", return_value=refresh_resp) as mock_get, \
         patch("app.core.service.tiktok_service.requests.request", return_value=ok_resp):
        shops = svc.get_authorized_shops()

    assert shops == []
    mock_get.assert_called_once()
    assert cfg.access_token == "proactive_tok"


def test_list_orders_calls_v202309_search_normalizes_and_detects_duplicates():
    cfg = _make_config(
        shop_cipher="cipher_1",
        filtros_padrao=None,
    )
    db = MagicMock()

    # Sequência de db.query():
    # 1) TiktokConfiguracao (no __init__)
    # 2) Pedido (batch duplicate check)
    cfg_query = MagicMock()
    cfg_query.filter.return_value.first.return_value = cfg

    dup_rows = [
        SimpleNamespace(tiktok_order_id="TT-100", observacao=None),
        SimpleNamespace(tiktok_order_id=None, observacao="Pedido importado do Tiktok Shop. ID Tiktok: TT-200"),
    ]
    dup_query = MagicMock()
    dup_query.filter.return_value.all.return_value = dup_rows

    db.query.side_effect = [cfg_query, dup_query]

    svc = TiktokService(db, id_empresa=1)

    search_resp = MagicMock()
    search_resp.status_code = 200
    search_resp.json.return_value = {
        "code": 0,
        "data": {
            "orders": [
                {
                    "id": "TT-100",
                    "status": "AWAITING_SHIPMENT",
                    "create_time": 1700000000,
                    "payment": {"total_amount": "149.90"},
                    "payment_method_name": "PIX",
                    "buyer_email": "a@example.com",
                },
                {
                    "id": "TT-200",
                    "status": "COMPLETED",
                    "create_time": "2026-11-20T10:00:00Z",
                    "payment": {"total_amount": "80.00"},
                    "payment_method_name": "Credit Card",
                    "buyer_email": "b@example.com",
                },
                {
                    "id": "TT-300",
                    "status": "DELIVERED",
                    "create_time": 1700000500,
                    "payment": {"total_amount": "55.50"},
                },
            ]
        },
    }

    with patch("app.core.service.tiktok_service.requests.request", return_value=search_resp) as mock_req:
        result = svc.list_orders(limit=10, offset=0)

    mock_req.assert_called_once()
    req_kwargs = mock_req.call_args.kwargs
    assert req_kwargs["method"] == "POST"
    assert req_kwargs["url"].endswith("/order/202309/orders/search")
    assert req_kwargs["params"]["page_size"] == 100
    assert req_kwargs["params"]["sort_field"] == "create_time"
    assert req_kwargs["params"]["sort_order"] == "DESC"

    assert result["total_count"] == 3
    items = result["items"]
    # Padrão: mais recentes primeiro (TT-200: 2026-11-20, TT-300: 1700000500, TT-100: 1700000000)
    assert items[0]["id"] == "TT-200"
    assert items[0]["create_time"] == "2026-11-20T10:00:00Z"
    assert items[0]["ja_importado"] is True

    assert items[1]["id"] == "TT-300"
    assert items[1]["payment_amount"] == 55.50
    assert items[1]["ja_importado"] is False

    assert items[2]["id"] == "TT-100"
    assert items[2]["order_id"] == "TT-100"
    assert items[2]["payment_amount"] == 149.90
    assert items[2]["total_amount"] == 149.90
    assert items[2]["order_status"] == "AWAITING_SHIPMENT"
    assert items[2]["create_time"] == datetime.fromtimestamp(1700000000, tz=timezone.utc).isoformat()
    assert items[2]["ja_importado"] is True

    status_filter = next(f for f in result["extra"]["available_filters"] if f["value"] == "order_status")
    status_values = {opt["value"] for opt in status_filter["options"]}
    assert {
        "ON_HOLD",
        "AWAITING_SHIPMENT",
        "PARTIALLY_SHIPPING",
        "AWAITING_COLLECTION",
        "IN_TRANSIT",
        "DELIVERED",
        "COMPLETED",
    }.issubset(status_values)
    assert "UNPAID" not in status_values
    assert "CANCELLED" not in status_values


def test_import_order_handles_missing_email_and_masked_address_and_populates_tiktok_fields():
    cfg = _make_config(
        shop_cipher="cipher_1",
        vendedor_padrao_id=5,
        situacao_pedido_inicial="orcamento",
    )
    db = MagicMock()

    cfg_query = MagicMock()
    cfg_query.filter.return_value.first.return_value = cfg

    # Ordem das queries em import_order:
    # 1) Pedido duplicado -> None
    # 2) Produto por SKU -> None (cria produto)
    dup_pedido_query = MagicMock()
    dup_pedido_query.filter.return_value.first.return_value = None

    prod_query = MagicMock()
    prod_query.filter.return_value.first.return_value = None

    db.query.side_effect = [cfg_query, dup_pedido_query, prod_query]

    def _refresh_side_effect(obj):
        if getattr(obj, "id", None) is None:
            obj.id = 99
        if isinstance(obj, models.Cadastro):
            obj.id_sequencial = 12
        if isinstance(obj, models.Produto):
            obj.id_sequencial = 34

    db.refresh.side_effect = _refresh_side_effect

    svc = TiktokService(db, id_empresa=1)

    detail_resp = MagicMock()
    detail_resp.status_code = 200
    detail_resp.json.return_value = {
        "code": 0,
        "data": {
            "orders": [
                {
                    "id": "TT-999",
                    "status": "AWAITING_SHIPMENT",
                    "buyer_email": None,
                    "line_items": [
                        {
                            "seller_sku": "SKU-REAL-1",
                            "product_name": "Camiseta TikTok",
                            "sale_price": "99.90",
                        }
                    ],
                    "payment": {
                        "total_amount": "115.90",
                        "shipping_fee": "16.00",
                    },
                    "recipient_address": {
                        "name": None,
                        "postal_code": "01001-000",
                        "address_line1": "****",
                        "region_info": [
                            {"address_level_name": "STATE", "address_name": "SP"},
                            {"address_level_name": "CITY", "address_name": "São Paulo"},
                        ],
                    },
                }
            ]
        },
    }

    with patch("app.core.service.tiktok_service.requests.request", return_value=detail_resp) as mock_req:
        pedido, produtos_criados = svc.import_order("TT-999")

    mock_req.assert_called_once()
    req_kwargs = mock_req.call_args.kwargs
    assert req_kwargs["method"] == "GET"
    assert req_kwargs["url"].endswith("/order/202309/orders")
    assert req_kwargs["params"]["ids"] == "TT-999"

    assert produtos_criados == ["SKU-REAL-1"]
    assert pedido.tiktok_order_id == "TT-999"
    assert pedido.tiktok_order_status == "AWAITING_SHIPMENT"
    assert isinstance(pedido.tiktok_historico, list)
    assert len(pedido.tiktok_historico) == 1
    assert pedido.tiktok_historico[0]["evento"] == "IMPORTACAO"
    assert pedido.tiktok_historico[0]["status"] == "AWAITING_SHIPMENT"
    assert pedido.total == 115.90
    assert pedido.valor_frete == 16.00
    assert pedido.endereco_cidade == "São Paulo"
    assert pedido.endereco_estado == "SP"
    assert "ID Tiktok: TT-999" in pedido.observacao


def test_verify_webhook_signature():
    app_key = "key_abc"
    app_secret = "secret_xyz"
    raw_body = b'{"type":1,"shop_id":"123"}'
    expected = hmac.new(
        app_secret.encode("utf-8"),
        (app_key + raw_body.decode("utf-8")).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    assert TiktokService.verify_webhook_signature(app_key, app_secret, raw_body, expected) is True
    assert TiktokService.verify_webhook_signature(app_key, app_secret, raw_body, expected.upper()) is True
    assert TiktokService.verify_webhook_signature(app_key, app_secret, raw_body, "invalid_sig") is False
    assert TiktokService.verify_webhook_signature(app_key, app_secret, raw_body, "") is False


def test_process_webhook_updates_status_deduplicates_and_rejects_invalid_signature():
    cfg = _make_config(
        id_empresa=1,
        shop_id="shop_555",
        app_key="key_555",
        app_secret="sec_555",
    )
    pedido = SimpleNamespace(
        id=10,
        id_empresa=1,
        tiktok_order_id="TT-555",
        tiktok_order_status="AWAITING_SHIPMENT",
        tiktok_historico=[{"evento": "IMPORTACAO", "status": "AWAITING_SHIPMENT"}],
    )

    payload = {
        "type": 1,
        "tts_notification_id": "notif_001",
        "shop_id": "shop_555",
        "timestamp": 1700001234,
        "data": {
            "order_id": "TT-555",
            "order_status": "IN_TRANSIT",
        },
    }
    raw_body = json.dumps(payload).encode("utf-8")
    valid_sig = hmac.new(
        cfg.app_secret.encode("utf-8"),
        (cfg.app_key + raw_body.decode("utf-8")).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    # 1) Assinatura inválida -> 401
    db_invalid = MagicMock()
    cfg_q_invalid = MagicMock()
    cfg_q_invalid.filter.return_value.first.return_value = cfg
    db_invalid.query.return_value = cfg_q_invalid

    with pytest.raises(HTTPException) as exc_info:
        TiktokService.process_webhook(db_invalid, raw_body, "bad_sig")
    assert exc_info.value.status_code == 401

    # 2) Assinatura válida -> atualiza status e histórico
    db_valid = MagicMock()
    cfg_q = MagicMock()
    cfg_q.filter.return_value.first.return_value = cfg
    ped_q = MagicMock()
    ped_q.filter.return_value.first.return_value = pedido
    db_valid.query.side_effect = [cfg_q, ped_q]

    res1 = TiktokService.process_webhook(db_valid, raw_body, valid_sig)
    assert res1 == {"status": "ok", "tts_notification_id": "notif_001"}
    assert pedido.tiktok_order_status == "IN_TRANSIT"
    assert len(pedido.tiktok_historico) == 2
    assert pedido.tiktok_historico[1]["tts_notification_id"] == "notif_001"
    db_valid.commit.assert_called_once()

    # 3) Mesmo tts_notification_id -> duplicado ignorado
    db_dup = MagicMock()
    cfg_q2 = MagicMock()
    cfg_q2.filter.return_value.first.return_value = cfg
    ped_q2 = MagicMock()
    ped_q2.filter.return_value.first.return_value = pedido
    db_dup.query.side_effect = [cfg_q2, ped_q2]

    res2 = TiktokService.process_webhook(db_dup, raw_body, valid_sig)
    assert res2 == {"status": "duplicate", "tts_notification_id": "notif_001"}
    assert len(pedido.tiktok_historico) == 2
    db_dup.commit.assert_not_called()


def _make_endpoint_test_client(mock_db, user_empresa_id=1):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.v1.endpoints import tiktok as tiktok_ep
    from app.core.db.database import get_db
    from app.api.dependencies import get_current_active_user

    app = FastAPI()
    app.include_router(tiktok_ep.router)
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_current_active_user] = lambda: SimpleNamespace(
        id=1, id_empresa=user_empresa_id
    )
    try:
        return TestClient(app)
    except TypeError:
        import asyncio
        from httpx import ASGITransport, AsyncClient

        class _CompatClient:
            def get(self, url, **kwargs):
                async def _call():
                    async with AsyncClient(
                        transport=ASGITransport(app=app), base_url="http://testserver"
                    ) as ac:
                        return await ac.get(url, **kwargs)

                return asyncio.run(_call())

            def post(self, url, **kwargs):
                async def _call():
                    async with AsyncClient(
                        transport=ASGITransport(app=app), base_url="http://testserver"
                    ) as ac:
                        return await ac.post(url, **kwargs)

                return asyncio.run(_call())

            def delete(self, url, **kwargs):
                async def _call():
                    async with AsyncClient(
                        transport=ASGITransport(app=app), base_url="http://testserver"
                    ) as ac:
                        return await ac.delete(url, **kwargs)

                return asyncio.run(_call())

        return _CompatClient()


def test_endpoint_tiktok_webhook_401_and_200():
    cfg = _make_config(
        id_empresa=1,
        shop_id="shop_ep_1",
        app_key="key_ep",
        app_secret="sec_ep",
    )
    pedido = SimpleNamespace(
        id=20,
        id_empresa=1,
        tiktok_order_id="TT-EP-1",
        tiktok_order_status="AWAITING_SHIPMENT",
        tiktok_historico=[],
    )
    payload = {
        "type": 1,
        "tts_notification_id": "notif_ep_001",
        "shop_id": "shop_ep_1",
        "timestamp": 1700002000,
        "data": {"order_id": "TT-EP-1", "order_status": "DELIVERED"},
    }
    raw_body = json.dumps(payload).encode("utf-8")
    valid_sig = hmac.new(
        cfg.app_secret.encode("utf-8"),
        (cfg.app_key + raw_body.decode("utf-8")).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    # 1) Assinatura inválida -> 401
    db_bad = MagicMock()
    cfg_q_bad = MagicMock()
    cfg_q_bad.filter.return_value.first.return_value = cfg
    db_bad.query.return_value = cfg_q_bad

    client_bad = _make_endpoint_test_client(db_bad)
    resp_bad = client_bad.post(
        "/tiktok/webhook",
        content=raw_body,
        headers={"Authorization": "invalid_signature", "Content-Type": "application/json"},
    )
    assert resp_bad.status_code == 401

    # 2) Assinatura válida -> 200
    db_ok = MagicMock()
    cfg_q_ok = MagicMock()
    cfg_q_ok.filter.return_value.first.return_value = cfg
    ped_q_ok = MagicMock()
    ped_q_ok.filter.return_value.first.return_value = pedido
    db_ok.query.side_effect = [cfg_q_ok, ped_q_ok]

    client_ok = _make_endpoint_test_client(db_ok)
    resp_ok = client_ok.post(
        "/tiktok/webhook",
        content=raw_body,
        headers={"Authorization": valid_sig, "Content-Type": "application/json"},
    )
    assert resp_ok.status_code == 200
    assert resp_ok.json() == {"status": "ok", "tts_notification_id": "notif_ep_001"}
    assert pedido.tiktok_order_status == "DELIVERED"


def test_endpoint_tiktok_sync_403_and_200():
    # 1) Sem access_token -> 403
    cfg_no_tok = _make_config(access_token=None)
    db_no_tok = _make_mock_db(cfg_no_tok)
    client_no_tok = _make_endpoint_test_client(db_no_tok)

    resp_403 = client_no_tok.post("/tiktok/sync")
    assert resp_403.status_code == 403

    # 2) Com access_token -> 200 e retorna shops
    cfg_ok = _make_config(access_token="tok_valid")
    db_ok = _make_mock_db(cfg_ok)
    client_ok = _make_endpoint_test_client(db_ok)

    shops_resp = MagicMock()
    shops_resp.status_code = 200
    shops_resp.json.return_value = {
        "code": 0,
        "data": {
            "shops": [{"id": "shop_99", "cipher": "cipher_99", "name": "Loja Sync"}]
        },
    }

    with patch("app.core.service.tiktok_service.requests.request", return_value=shops_resp):
        resp_200 = client_ok.post("/tiktok/sync")

    assert resp_200.status_code == 200
    body = resp_200.json()
    assert body["message"] == "Sincronizado com sucesso!"
    assert len(body["shops"]) == 1
    assert body["shops"][0]["id"] == "shop_99"


def test_endpoint_tiktok_teste_conexao_validation_and_live_check():
    # 1) Credenciais ausentes -> sucesso=False
    db_empty = _make_mock_db(None)
    client_empty = _make_endpoint_test_client(db_empty)

    resp_missing = client_empty.post("/tiktok/teste-conexao", json={"app_key": "", "app_secret": "sec"})
    assert resp_missing.status_code == 200
    assert resp_missing.json()["sucesso"] is False

    # 2) Credenciais preenchidas sem access_token salvo -> requer_autorizacao=True (sem "Simulada")
    resp_unauth = client_empty.post(
        "/tiktok/teste-conexao", json={"app_key": "k1", "app_secret": "s1"}
    )
    assert resp_unauth.status_code == 200
    body_unauth = resp_unauth.json()
    assert body_unauth["sucesso"] is True
    assert body_unauth["requer_autorizacao"] is True
    assert "Simulada" not in body_unauth["message"]

    # 3) Com access_token salvo -> testa conexão real via get_authorized_shops
    cfg_live = _make_config(access_token="tok_live")
    db_live = _make_mock_db(cfg_live)
    client_live = _make_endpoint_test_client(db_live)

    shops_resp = MagicMock()
    shops_resp.status_code = 200
    shops_resp.json.return_value = {
        "code": 0,
        "data": {
            "shops": [{"id": "shop_live", "cipher": "cipher_live", "name": "Loja Live"}]
        },
    }

    with patch("app.core.service.tiktok_service.requests.request", return_value=shops_resp):
        resp_live = client_live.post(
            "/tiktok/teste-conexao", json={"app_key": "k1", "app_secret": "s1"}
        )

    assert resp_live.status_code == 200
    body_live = resp_live.json()
    assert body_live["sucesso"] is True
    assert "Simulada" not in body_live["message"]
    assert len(body_live["shops"]) == 1
    assert body_live["shops"][0]["id"] == "shop_live"


def test_pedido_model_has_tiktok_invoice_columns():
    cols = models.Pedido.__table__.columns
    for col_name in ("tiktok_package_id", "tiktok_xml_enviado"):
        assert col_name in cols, f"Coluna ausente em Pedido: {col_name}"
        assert cols[col_name].info.get("tab") == "Integrações"
        assert cols[col_name].info.get("sub_tab") == "Tiktok Shop"

    assert cols["tiktok_package_id"].nullable is True
    assert cols["tiktok_xml_enviado"].default.arg is False


def test_tiktok_configuracao_schema_masks_secrets():
    now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
    cfg = schemas.TiktokConfiguracao(
        id=1,
        id_empresa=1,
        app_key="key_123",
        app_secret="sec",
        access_token="tok",
        refresh_token="ref",
        criado_em=now,
    )
    dumped = cfg.model_dump()
    assert dumped["app_secret"] == "********"
    assert dumped["access_token"] == "********"
    assert dumped["refresh_token"] == "********"

    cfg_none = schemas.TiktokConfiguracao(
        id=2,
        id_empresa=1,
        app_key="key_123",
        app_secret="",
        access_token=None,
        refresh_token=None,
        criado_em=now,
    )
    dumped_none = cfg_none.model_dump()
    assert dumped_none["app_secret"] is None
    assert dumped_none["access_token"] is None
    assert dumped_none["refresh_token"] is None


def test_pedido_schema_exposes_tiktok_fields():
    expected = (
        "tiktok_order_id",
        "tiktok_package_id",
        "tiktok_order_status",
        "tiktok_xml_enviado",
        "tiktok_historico",
    )
    for field_name in expected:
        assert field_name in schemas.PedidoBase.model_fields, f"Ausente em PedidoBase: {field_name}"
        assert field_name in schemas.PedidoUpdate.model_fields, f"Ausente em PedidoUpdate: {field_name}"
        assert field_name in schemas.Pedido.model_fields, f"Ausente em Pedido: {field_name}"


def test_import_order_sets_volumes_and_package_id():
    cfg = _make_config(
        shop_cipher="cipher_1",
        vendedor_padrao_id=5,
        situacao_pedido_inicial="orcamento",
    )
    db = MagicMock()

    cfg_query = MagicMock()
    cfg_query.filter.return_value.first.return_value = cfg

    dup_pedido_query = MagicMock()
    dup_pedido_query.filter.return_value.first.return_value = None

    prod_query = MagicMock()
    prod_query.filter.return_value.first.return_value = None

    db.query.side_effect = [cfg_query, dup_pedido_query, prod_query]

    def _refresh_side_effect(obj):
        if getattr(obj, "id", None) is None:
            obj.id = 101
        if isinstance(obj, models.Cadastro):
            obj.id_sequencial = 12
        if isinstance(obj, models.Produto):
            obj.id_sequencial = 34

    db.refresh.side_effect = _refresh_side_effect

    svc = TiktokService(db, id_empresa=1)

    detail_resp = MagicMock()
    detail_resp.status_code = 200
    detail_resp.json.return_value = {
        "code": 0,
        "data": {
            "orders": [
                {
                    "id": "TT-PKG-1",
                    "status": "AWAITING_SHIPMENT",
                    "packages": [{"id": "PKG_999"}],
                    "line_items": [
                        {
                            "seller_sku": "SKU-PKG-1",
                            "product_name": "Produto Teste",
                            "sale_price": "50.00",
                        }
                    ],
                    "payment": {"total_amount": "50.00", "shipping_fee": "0.00"},
                    "recipient_address": {
                        "postal_code": "01001-000",
                        "address_line1": "Rua Teste, 1",
                        "region_info": [
                            {"address_level_name": "STATE", "address_name": "SP"},
                            {"address_level_name": "CITY", "address_name": "São Paulo"},
                        ],
                    },
                }
            ]
        },
    }

    with patch("app.core.service.tiktok_service.requests.request", return_value=detail_resp):
        pedido, _ = svc.import_order("TT-PKG-1")

    assert pedido.volumes_quantidade == 1
    assert pedido.tiktok_package_id == "PKG_999"


def test_list_orders_requests_desc_create_time_and_paginates_cursor():
    cfg = _make_config(shop_cipher="cipher_1", filtros_padrao=None)
    db = MagicMock()
    cfg_query = MagicMock()
    cfg_query.filter.return_value.first.return_value = cfg
    dup_query = MagicMock()
    dup_query.filter.return_value.all.return_value = []
    db.query.side_effect = [cfg_query, dup_query]

    svc = TiktokService(db, id_empresa=1)

    page1_resp = MagicMock()
    page1_resp.status_code = 200
    page1_resp.json.return_value = {
        "code": 0,
        "data": {
            "next_page_token": "cursor_page_2",
            "orders": [
                {
                    "id": "TT-OLD",
                    "status": "COMPLETED",
                    "create_time": 1700000000,
                    "payment": {"total_amount": "40.00"},
                    "packages": [{"id": "PKG_1"}],
                },
                {
                    "id": "TT-MID",
                    "status": "IN_TRANSIT",
                    "create_time": 1700000500,
                    "payment": {"total_amount": "60.00"},
                },
            ],
        },
    }

    page2_resp = MagicMock()
    page2_resp.status_code = 200
    page2_resp.json.return_value = {
        "code": 0,
        "data": {
            "orders": [
                {
                    "id": "TT-NEW",
                    "status": "AWAITING_SHIPMENT",
                    "create_time": 1700001000,
                    "payment": {"total_amount": "90.00"},
                    "packages": [{"id": "PKG_3"}],
                },
            ],
        },
    }

    with patch(
        "app.core.service.tiktok_service.requests.request",
        side_effect=[page1_resp, page2_resp],
    ) as mock_req:
        result = svc.list_orders(limit=10, offset=0)

    assert mock_req.call_count == 2
    first_params = mock_req.call_args_list[0].kwargs["params"]
    second_params = mock_req.call_args_list[1].kwargs["params"]

    assert first_params["page_size"] == 100
    assert first_params["sort_field"] == "create_time"
    assert first_params["sort_order"] == "DESC"
    assert "page_token" not in first_params

    assert second_params["page_size"] == 100
    assert second_params["sort_field"] == "create_time"
    assert second_params["sort_order"] == "DESC"
    assert second_params["page_token"] == "cursor_page_2"

    assert result["total_count"] == 3
    assert [item["id"] for item in result["items"]] == ["TT-NEW", "TT-MID", "TT-OLD"]
    assert result["items"][0]["package_id"] == "PKG_3"
    assert result["items"][1]["package_id"] is None


def test_list_orders_filters_date_range_search_term_and_boolean():
    raw_orders = [
        {
            "id": "TT-1",
            "status": "AWAITING_SHIPMENT",
            "create_time": "2026-12-01T10:00:00Z",
            "payment": {"total_amount": "150.00"},
            "payment_method_name": "PIX",
            "buyer_email": "maria@example.com",
            "recipient_address": {"name": "Maria Silva"},
        },
        {
            "id": "TT-2",
            "status": "COMPLETED",
            "create_time": "2026-12-03T14:30:00Z",
            "payment": {"total_amount": "300.00"},
            "payment_method_name": "Credit Card",
            "buyer_email": "joao@example.com",
            "recipient_address": {"name": "João Souza"},
        },
        {
            "id": "TT-3",
            "status": "AWAITING_SHIPMENT",
            "create_time": "2026-12-05T23:50:00Z",
            "payment": {"total_amount": "80.00"},
            "payment_method_name": "Boleto",
            "buyer_email": "ana@example.com",
            "recipient_address": {"name": "Ana Costa"},
        },
        {
            "id": "TT-4",
            "status": "DELIVERED",
            "create_time": "2026-12-06T00:10:00Z",
            "payment": {"total_amount": "500.00"},
            "payment_method_name": "PIX",
            "buyer_email": "carlos@example.com",
            "recipient_address": {"name": "Carlos Lima"},
        },
    ]

    def _run_list(**kwargs):
        cfg = _make_config(shop_cipher="cipher_1", filtros_padrao=None)
        db = MagicMock()
        cfg_query = MagicMock()
        cfg_query.filter.return_value.first.return_value = cfg
        dup_query = MagicMock()
        dup_query.filter.return_value.all.return_value = [
            SimpleNamespace(tiktok_order_id="TT-1", observacao=None),
        ]
        db.query.side_effect = [cfg_query, dup_query]
        svc = TiktokService(db, id_empresa=1)

        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"code": 0, "data": {"orders": raw_orders}}
        with patch("app.core.service.tiktok_service.requests.request", return_value=resp) as mock_req:
            res = svc.list_orders(**kwargs)
        return res, mock_req

    # 1) search_term por order_id, buyer_email, order_status, payment_method, nome do comprador
    res_email, _ = _run_list(search_term="MARIA")
    assert [i["id"] for i in res_email["items"]] == ["TT-1"]

    res_id, _ = _run_list(search_term="tt-2")
    assert [i["id"] for i in res_id["items"]] == ["TT-2"]

    res_pm, _ = _run_list(search_term="credit")
    assert [i["id"] for i in res_pm["items"]] == ["TT-2"]

    res_status_term, _ = _run_list(search_term="delivered")
    assert [i["id"] for i in res_status_term["items"]] == ["TT-4"]

    res_name, _ = _run_list(search_term="joão")
    assert [i["id"] for i in res_name["items"]] == ["TT-2"]

    # 2) Intervalo de datas gte/lte em create_time (também repassado no body)
    date_filters = json.dumps([
        {"field": "create_time", "operator": "gte", "value": "2026-12-01"},
        {"field": "create_time", "operator": "lte", "value": "2026-12-05 23:59:59"},
    ])
    res_dates, mock_dates = _run_list(filters=date_filters)
    sent_body = json.loads(mock_dates.call_args.kwargs["data"].decode("utf-8"))
    assert "create_time_ge" in sent_body
    assert "create_time_lt" in sent_body
    assert [i["id"] for i in res_dates["items"]] == ["TT-3", "TT-2", "TT-1"]

    # 3) order_status equals (single -> vai no body) e lista
    res_st_single, mock_st = _run_list(
        filters=[{"field": "order_status", "operator": "equals", "value": "COMPLETED"}]
    )
    sent_st_body = json.loads(mock_st.call_args.kwargs["data"].decode("utf-8"))
    assert sent_st_body["order_status"] == "COMPLETED"
    assert [i["id"] for i in res_st_single["items"]] == ["TT-2"]

    res_st_list, _ = _run_list(
        filters=[{"field": "order_status", "operator": "equals", "value": ["AWAITING_SHIPMENT", "COMPLETED"]}]
    )
    assert [i["id"] for i in res_st_list["items"]] == ["TT-3", "TT-2", "TT-1"]

    # 4) ja_importado booleano ("true"/"false"/True/False)
    for true_val in ("true", True):
        res_imp, _ = _run_list(filters=[{"field": "ja_importado", "operator": "equals", "value": true_val}])
        assert [i["id"] for i in res_imp["items"]] == ["TT-1"]

    for false_val in ("false", False):
        res_nimp, _ = _run_list(filters=[{"field": "ja_importado", "operator": "equals", "value": false_val}])
        assert [i["id"] for i in res_nimp["items"]] == ["TT-4", "TT-3", "TT-2"]

    # 5) Ordenação explícita por payment_amount asc/desc e create_time asc
    res_amt_asc, _ = _run_list(sort_by="payment_amount", sort_order="asc")
    assert [i["id"] for i in res_amt_asc["items"]] == ["TT-3", "TT-1", "TT-2", "TT-4"]

    res_amt_desc, _ = _run_list(sort_by="payment_amount", sort_order="desc")
    assert [i["id"] for i in res_amt_desc["items"]] == ["TT-4", "TT-2", "TT-1", "TT-3"]

    res_ct_asc, _ = _run_list(sort_by="create_time", sort_order="asc")
    assert [i["id"] for i in res_ct_asc["items"]] == ["TT-1", "TT-2", "TT-3", "TT-4"]


def test_endpoint_tiktok_pedidos_preserves_403_and_passes_sort_params():
    db = _make_mock_db(_make_config(access_token="tok_ok"))
    client = _make_endpoint_test_client(db)

    # 1) HTTPException(403) deve ser preservada (não convertida em 400)
    with patch(
        "app.api.v1.endpoints.tiktok.TiktokService.list_orders",
        side_effect=HTTPException(status_code=403, detail="Token TikTok não autorizado"),
    ):
        resp_403 = client.get("/tiktok/pedidos")
    assert resp_403.status_code == 403

    # 2) Repasse de sort_by, sort_order e search_term para list_orders
    with patch(
        "app.api.v1.endpoints.tiktok.TiktokService.list_orders",
        return_value={"items": [], "total_count": 0, "extra": {}},
    ) as mock_list:
        resp_ok = client.get(
            "/tiktok/pedidos",
            params={
                "skip": 5,
                "limit": 20,
                "sort_by": "payment_amount",
                "sort_order": "asc",
                "search_term": "PIX",
            },
        )
    assert resp_ok.status_code == 200
    mock_list.assert_called_once_with(
        limit=20,
        offset=5,
        filters=None,
        sort_by="payment_amount",
        sort_order="asc",
        search_term="PIX",
    )

    # 3) Metadados de tiktok_pedidos com select em order_status e ja_importado
    from app.api.v1.endpoints.metadata import get_model_metadata

    meta = get_model_metadata("tiktok_pedidos", current_user=SimpleNamespace(id=1, id_empresa=1))
    fields_by_name = {f.name: f for f in meta.fields}

    assert fields_by_name["order_status"].type == "select"
    expected_statuses = {
        "ON_HOLD",
        "AWAITING_SHIPMENT",
        "PARTIALLY_SHIPPING",
        "AWAITING_COLLECTION",
        "IN_TRANSIT",
        "DELIVERED",
        "COMPLETED",
    }
    assert {opt["value"] for opt in fields_by_name["order_status"].options} == expected_statuses

    assert fields_by_name["ja_importado"].type == "select"
    assert fields_by_name["ja_importado"].options == [
        {"label": "Importado", "value": "true"},
        {"label": "Não Importado", "value": "false"},
    ]


def test_disconnect_clears_tokens_and_shop_fields():
    cfg = _make_config(
        access_token="tok_123",
        refresh_token="ref_456",
        shop_id="shop_789",
        shop_cipher="cipher_abc",
        seller_name="Loja Ativa",
        access_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        refresh_token_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
    )
    db = _make_mock_db(cfg)
    svc = TiktokService(db, id_empresa=1)

    res = svc.disconnect()

    assert res is True
    assert cfg.access_token is None
    assert cfg.refresh_token is None
    assert cfg.shop_id is None
    assert cfg.shop_cipher is None
    assert cfg.seller_name is None
    assert cfg.access_token_expires_at is None
    assert cfg.refresh_token_expires_at is None
    db.commit.assert_called_once()


def test_endpoint_tiktok_disconnect():
    cfg = _make_config(
        access_token="tok_ep",
        refresh_token="ref_ep",
        shop_id="shop_ep",
        shop_cipher="cipher_ep",
        seller_name="Loja EP",
    )
    db = _make_mock_db(cfg)
    client = _make_endpoint_test_client(db, user_empresa_id=1)

    resp = client.delete("/tiktok/connection")

    assert resp.status_code == 200
    assert cfg.access_token is None
    assert cfg.refresh_token is None
    assert cfg.shop_id is None
    assert cfg.shop_cipher is None
    assert cfg.seller_name is None
    assert cfg.access_token_expires_at is None
    assert cfg.refresh_token_expires_at is None
    db.commit.assert_called_once()


def test_endpoint_tiktok_auth_rejects_mismatched_state():
    cfg = _make_config()
    db = _make_mock_db(cfg)
    client = _make_endpoint_test_client(db, user_empresa_id=10)

    for bad_state in ("99", "tampered_non_numeric", "10_extra"):
        with patch("app.api.v1.endpoints.tiktok.TiktokService.authenticate") as mock_auth:
            resp = client.post(
                "/tiktok/auth",
                json={"code": "auth_code_123", "state": bad_state},
            )

        assert resp.status_code == 400, f"Expected 400 for state={bad_state!r}, got {resp.status_code}"
        mock_auth.assert_not_called()


def test_list_orders_supports_comma_separated_dropdown_filters_and_numeric_range_guard():
    raw_orders = [
        {
            "id": "TT-1",
            "status": "AWAITING_SHIPMENT",
            "create_time": "2026-12-01T10:00:00Z",
            "payment": {"total_amount": "150.00"},
        },
        {
            "id": "TT-2",
            "status": "COMPLETED",
            "create_time": "2026-12-03T14:30:00Z",
            "payment": {"total_amount": "300.00"},
        },
        {
            "id": "TT-3",
            "status": "DELIVERED",
            "create_time": "2026-12-05T23:50:00Z",
            "payment": {"total_amount": "80.00"},
        },
    ]

    def _run(filters=None, api_orders=raw_orders):
        cfg = _make_config(shop_cipher="cipher_1", filtros_padrao=None)
        db = MagicMock()
        cfg_query = MagicMock()
        cfg_query.filter.return_value.first.return_value = cfg
        dup_query = MagicMock()
        dup_query.filter.return_value.all.return_value = [
            SimpleNamespace(tiktok_order_id="TT-1", observacao=None),
        ]
        db.query.side_effect = [cfg_query, dup_query]
        svc = TiktokService(db, id_empresa=1)

        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"code": 0, "data": {"orders": api_orders}}
        with patch("app.core.service.tiktok_service.requests.request", return_value=resp) as mock_req:
            res = svc.list_orders(filters=filters)
        return res, mock_req

    # 1) Multi-select __dropdown__ envia valores separados por vírgula
    res_status, mock_status = _run(
        filters=[{"field": "order_status", "operator": "equals", "value": "AWAITING_SHIPMENT,COMPLETED"}]
    )
    sent_body = json.loads(mock_status.call_args.kwargs["data"].decode("utf-8"))
    assert "order_status" not in sent_body
    assert [i["id"] for i in res_status["items"]] == ["TT-2", "TT-1"]

    # 2) Comma-separated ja_importado "true,false" retorna importados e não importados
    res_imp_both, _ = _run(
        filters=[{"field": "ja_importado", "operator": "equals", "value": "true,false"}]
    )
    assert [i["id"] for i in res_imp_both["items"]] == ["TT-3", "TT-2", "TT-1"]

    # 3) Comma-separated neq / in também funciona
    res_neq, _ = _run(
        filters=[{"field": "order_status", "operator": "neq", "value": "AWAITING_SHIPMENT,DELIVERED"}]
    )
    assert [i["id"] for i in res_neq["items"]] == ["TT-2"]

    # 4) Operador numérico (gte/lte/gt/lt) em campo não numérico retorna False (sem fallback para ==)
    assert TiktokService._matches_single_filter(
        {"order_status": "COMPLETED"},
        {"field": "order_status", "operator": "gte", "value": "COMPLETED"},
    ) is False

    # 5) data["orders"] == None não lança TypeError
    res_null, _ = _run(api_orders=None)
    assert res_null["items"] == []
    assert res_null["total_count"] == 0


def test_upload_xml_posts_base64_to_fulfillment_202502_and_resolves_package_id():
    import base64

    xml_sample = "<nfeProc><NFe><infNFe>teste</infNFe></NFe></nfeProc>"
    expected_xml = '<?xml version="1.0" encoding="UTF-8"?>' + xml_sample
    expected_b64 = base64.b64encode(expected_xml.encode("utf-8")).decode("ascii")

    # Cenário 1: package_id ausente no pedido -> consulta GET /order/202309/orders?ids=...
    # extrai packages[0].id, salva em pedido.tiktok_package_id, envia POST /fulfillment/202502/invoice/upload
    cfg1 = _make_config(shop_cipher="cipher_1")
    pedido1 = SimpleNamespace(
        id=1,
        id_empresa=1,
        tiktok_order_id="TT-XML-1",
        tiktok_package_id=None,
        tiktok_xml_enviado=False,
        tiktok_historico=[],
    )
    db1 = MagicMock()
    cfg_q1 = MagicMock()
    cfg_q1.filter.return_value.first.return_value = cfg1
    ped_q1 = MagicMock()
    ped_q1.filter.return_value.first.return_value = pedido1
    db1.query.side_effect = [cfg_q1, ped_q1]

    svc1 = TiktokService(db1, id_empresa=1)

    order_detail_resp = MagicMock()
    order_detail_resp.status_code = 200
    order_detail_resp.json.return_value = {
        "code": 0,
        "data": {"orders": [{"id": "TT-XML-1", "packages": [{"id": "PKG_RESOLVED_1"}]}]},
    }
    upload_ok_resp = MagicMock()
    upload_ok_resp.status_code = 200
    upload_ok_resp.json.return_value = {"code": 0, "data": {}}

    with patch(
        "app.core.service.tiktok_service.requests.request",
        side_effect=[order_detail_resp, upload_ok_resp],
    ) as mock_req1:
        res1 = svc1.upload_xml("TT-XML-1", xml_sample, chave_acesso="35260000000000000000", numero_nf="123")

    assert res1["status"] == "success"
    assert pedido1.tiktok_package_id == "PKG_RESOLVED_1"
    assert pedido1.tiktok_xml_enviado is True
    assert len(pedido1.tiktok_historico) == 1
    assert pedido1.tiktok_historico[0]["evento"] == "ENVIO_XML"
    db1.commit.assert_called()

    assert mock_req1.call_count == 2
    get_call = mock_req1.call_args_list[0].kwargs
    assert get_call["method"] == "GET"
    assert get_call["url"].endswith("/order/202309/orders")
    assert get_call["params"]["ids"] == "TT-XML-1"

    post_call = mock_req1.call_args_list[1].kwargs
    assert post_call["method"] == "POST"
    assert post_call["url"].endswith("/fulfillment/202502/invoice/upload")
    sent_body = json.loads(post_call["data"].decode("utf-8"))
    assert sent_body == {
        "invoices": [
            {
                "package_id": "PKG_RESOLVED_1",
                "order_ids": ["TT-XML-1"],
                "file_type": "XML",
                "file": expected_b64,
            }
        ]
    }

    # Cenário 2: data.errors contém código 10007014 -> sucesso idempotente
    cfg2 = _make_config(shop_cipher="cipher_1")
    pedido2 = SimpleNamespace(
        id=2,
        id_empresa=1,
        tiktok_order_id="TT-XML-2",
        tiktok_package_id="PKG_EXIST_2",
        tiktok_xml_enviado=False,
        tiktok_historico=[],
    )
    db2 = MagicMock()
    cfg_q2 = MagicMock()
    cfg_q2.filter.return_value.first.return_value = cfg2
    ped_q2 = MagicMock()
    ped_q2.filter.return_value.first.return_value = pedido2
    db2.query.side_effect = [cfg_q2, ped_q2]

    svc2 = TiktokService(db2, id_empresa=1)
    upload_idemp_resp = MagicMock()
    upload_idemp_resp.status_code = 200
    upload_idemp_resp.json.return_value = {
        "code": 0,
        "data": {"errors": [{"code": 10007014, "message": "Invoice already uploaded"}]},
    }

    with patch("app.core.service.tiktok_service.requests.request", return_value=upload_idemp_resp):
        res2 = svc2.upload_xml("TT-XML-2", xml_sample)

    assert res2["status"] == "success"
    assert pedido2.tiktok_xml_enviado is True
    assert len(pedido2.tiktok_historico) == 1

    # Cenário 3: data.errors contém outro erro (21001028) -> status error sem marcar enviado
    cfg3 = _make_config(shop_cipher="cipher_1")
    pedido3 = SimpleNamespace(
        id=3,
        id_empresa=1,
        tiktok_order_id="TT-XML-3",
        tiktok_package_id="PKG_EXIST_3",
        tiktok_xml_enviado=False,
        tiktok_historico=[],
    )
    db3 = MagicMock()
    cfg_q3 = MagicMock()
    cfg_q3.filter.return_value.first.return_value = cfg3
    ped_q3 = MagicMock()
    ped_q3.filter.return_value.first.return_value = pedido3
    db3.query.side_effect = [cfg_q3, ped_q3]

    svc3 = TiktokService(db3, id_empresa=1)
    upload_err_resp = MagicMock()
    upload_err_resp.status_code = 200
    upload_err_resp.json.return_value = {
        "code": 0,
        "data": {"errors": [{"code": 21001028, "message": "Invalid XML format"}]},
    }

    with patch("app.core.service.tiktok_service.requests.request", return_value=upload_err_resp):
        res3 = svc3.upload_xml("TT-XML-3", xml_sample)

    assert res3["status"] == "error"
    assert "21001028" in res3["message"] or "Invalid XML format" in res3["message"]
    assert pedido3.tiktok_xml_enviado is False

    # Cenário 4: pedido sem packages -> status error descritivo
    cfg4 = _make_config(shop_cipher="cipher_1")
    pedido4 = SimpleNamespace(
        id=4,
        id_empresa=1,
        tiktok_order_id="TT-XML-4",
        tiktok_package_id=None,
        tiktok_xml_enviado=False,
        tiktok_historico=[],
    )
    db4 = MagicMock()
    cfg_q4 = MagicMock()
    cfg_q4.filter.return_value.first.return_value = cfg4
    ped_q4 = MagicMock()
    ped_q4.filter.return_value.first.return_value = pedido4
    db4.query.side_effect = [cfg_q4, ped_q4]

    svc4 = TiktokService(db4, id_empresa=1)
    no_pkg_resp = MagicMock()
    no_pkg_resp.status_code = 200
    no_pkg_resp.json.return_value = {
        "code": 0,
        "data": {"orders": [{"id": "TT-XML-4", "packages": []}]},
    }

    with patch("app.core.service.tiktok_service.requests.request", return_value=no_pkg_resp):
        res4 = svc4.upload_xml("TT-XML-4", xml_sample)

    assert res4["status"] == "error"
    assert "package" in res4["message"].lower()
    assert pedido4.tiktok_xml_enviado is False


def test_endpoint_tiktok_enviar_xml():
    # 1) Pedido não encontrado -> 404
    db_404 = MagicMock()
    q_404 = MagicMock()
    q_404.filter.return_value.first.return_value = None
    db_404.query.return_value = q_404
    client_404 = _make_endpoint_test_client(db_404)
    resp_404 = client_404.post("/tiktok/pedidos/999/enviar-xml")
    assert resp_404.status_code == 404

    # 2) Pedido sem tiktok_order_id -> 400
    ped_no_tid = SimpleNamespace(
        id=10,
        id_sequencial=10,
        id_empresa=1,
        tiktok_order_id=None,
        observacao="Pedido comum",
        xml_autorizado="<NFe/>",
    )
    db_no_tid = MagicMock()
    q_no_tid = MagicMock()
    q_no_tid.filter.return_value.first.return_value = ped_no_tid
    db_no_tid.query.return_value = q_no_tid
    client_no_tid = _make_endpoint_test_client(db_no_tid)
    resp_no_tid = client_no_tid.post("/tiktok/pedidos/10/enviar-xml")
    assert resp_no_tid.status_code == 400

    # 3) Pedido sem xml_autorizado -> 400
    ped_no_xml = SimpleNamespace(
        id=11,
        id_sequencial=11,
        id_empresa=1,
        tiktok_order_id="TT-11",
        observacao="",
        xml_autorizado=None,
    )
    db_no_xml = MagicMock()
    q_no_xml = MagicMock()
    q_no_xml.filter.return_value.first.return_value = ped_no_xml
    db_no_xml.query.return_value = q_no_xml
    client_no_xml = _make_endpoint_test_client(db_no_xml)
    resp_no_xml = client_no_xml.post("/tiktok/pedidos/11/enviar-xml")
    assert resp_no_xml.status_code == 400

    # 4) Sucesso usando fallback de observacao e chamando upload_xml
    cfg_ok = _make_config()
    ped_ok = SimpleNamespace(
        id=12,
        id_sequencial=12,
        id_empresa=1,
        tiktok_order_id=None,
        tiktok_package_id="PKG_12",
        observacao="Importado. ID Tiktok: TT-FALLBACK-12",
        xml_autorizado="<NFe>ok</NFe>",
        chave_acesso="35261111111111111111",
        numero_nf="1012",
    )
    db_ok = MagicMock()
    ped_q_ok = MagicMock()
    ped_q_ok.filter.return_value.first.return_value = ped_ok
    cfg_q_ok = MagicMock()
    cfg_q_ok.filter.return_value.first.return_value = cfg_ok
    db_ok.query.side_effect = [ped_q_ok, cfg_q_ok]

    client_ok = _make_endpoint_test_client(db_ok)
    with patch(
        "app.api.v1.endpoints.tiktok.TiktokService.upload_xml",
        return_value={"status": "success", "message": "XML transmitido!"},
    ) as mock_upload:
        resp_ok = client_ok.post("/tiktok/pedidos/12/enviar-xml")

    assert resp_ok.status_code == 200
    body_ok = resp_ok.json()
    assert body_ok["success"] is True
    assert ped_ok.tiktok_order_id == "TT-FALLBACK-12"
    mock_upload.assert_called_once_with(
        order_id="TT-FALLBACK-12",
        xml_content="<NFe>ok</NFe>",
        chave_acesso="35261111111111111111",
        numero_nf="1012",
        package_id="PKG_12",
    )


def test_process_webhook_invoice_status_change_topic_36():
    cfg = _make_config(
        id_empresa=1,
        shop_id="shop_inv_1",
        app_key="key_inv",
        app_secret="sec_inv",
    )
    pedido = SimpleNamespace(
        id=30,
        id_empresa=1,
        tiktok_order_id="TT123",
        tiktok_order_status="AWAITING_SHIPMENT",
        tiktok_package_id=None,
        tiktok_xml_enviado=False,
        tiktok_historico=[],
    )

    def _sign(raw_b):
        return hmac.new(
            cfg.app_secret.encode("utf-8"),
            (cfg.app_key + raw_b.decode("utf-8")).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    # 1) invoice_status == SUCCESS -> tiktok_xml_enviado=True, tiktok_package_id="PKG_1"
    payload_ok = {
        "type": 36,
        "tts_notification_id": "notif_inv_1",
        "shop_id": "shop_inv_1",
        "timestamp": 1700003000,
        "data": {
            "package_id": "PKG_1",
            "order_ids": ["TT123"],
            "invoice_status": "SUCCESS",
            "invalid_reason": "",
        },
    }
    raw_ok = json.dumps(payload_ok).encode("utf-8")
    db1 = MagicMock()
    cfg_q1 = MagicMock()
    cfg_q1.filter.return_value.first.return_value = cfg
    ped_q1 = MagicMock()
    ped_q1.filter.return_value.first.return_value = pedido
    db1.query.side_effect = [cfg_q1, ped_q1]

    res1 = TiktokService.process_webhook(db1, raw_ok, _sign(raw_ok))
    assert res1 == {"status": "ok", "tts_notification_id": "notif_inv_1"}
    assert pedido.tiktok_xml_enviado is True
    assert pedido.tiktok_package_id == "PKG_1"
    assert len(pedido.tiktok_historico) == 1
    assert pedido.tiktok_historico[0]["invoice_status"] == "SUCCESS"
    assert pedido.tiktok_historico[0]["package_id"] == "PKG_1"
    db1.commit.assert_called_once()

    # 2) invoice_status == INVALID com invalid_reason == CNPJ_NOT_MATCH -> tiktok_xml_enviado=False
    payload_inv = {
        "type": 36,
        "tts_notification_id": "notif_inv_2",
        "shop_id": "shop_inv_1",
        "timestamp": 1700003100,
        "data": {
            "package_id": "PKG_1",
            "order_ids": ["TT123"],
            "invoice_status": "INVALID",
            "invalid_reason": "CNPJ_NOT_MATCH",
        },
    }
    raw_inv = json.dumps(payload_inv).encode("utf-8")
    db2 = MagicMock()
    cfg_q2 = MagicMock()
    cfg_q2.filter.return_value.first.return_value = cfg
    ped_q2 = MagicMock()
    ped_q2.filter.return_value.first.return_value = pedido
    db2.query.side_effect = [cfg_q2, ped_q2]

    res2 = TiktokService.process_webhook(db2, raw_inv, _sign(raw_inv))
    assert res2 == {"status": "ok", "tts_notification_id": "notif_inv_2"}
    assert pedido.tiktok_xml_enviado is False
    assert len(pedido.tiktok_historico) == 2
    assert pedido.tiktok_historico[1]["invoice_status"] == "INVALID"
    assert pedido.tiktok_historico[1]["invalid_reason"] == "CNPJ_NOT_MATCH"
    db2.commit.assert_called_once()


def test_list_orders_excludes_unpaid_and_cancelled_and_paginates_past_excluded():
    cfg = _make_config(shop_cipher="cipher_1", filtros_padrao=None)
    db = MagicMock()
    cfg_query = MagicMock()
    cfg_query.filter.return_value.first.return_value = cfg
    dup_query = MagicMock()
    dup_query.filter.return_value.all.return_value = []
    db.query.side_effect = [cfg_query, dup_query]

    svc = TiktokService(db, id_empresa=1)

    page1_resp = MagicMock()
    page1_resp.status_code = 200
    page1_resp.json.return_value = {
        "code": 0,
        "data": {
            "next_page_token": "cursor_2",
            "total_count": 50,
            "orders": [
                {"id": "TT-U1", "status": "UNPAID", "create_time": 1700000500, "payment": {"total_amount": "10.00"}},
                {"id": "TT-C1", "status": "CANCELLED", "create_time": 1700000400, "payment": {"total_amount": "20.00"}},
                {"id": "TT-OK1", "status": "AWAITING_SHIPMENT", "create_time": 1700000100, "payment": {"total_amount": "30.00"}},
            ],
        },
    }

    page2_resp = MagicMock()
    page2_resp.status_code = 200
    page2_resp.json.return_value = {
        "code": 0,
        "data": {
            "total_count": 50,
            "orders": [
                {"id": "TT-U2", "status": "unpaid", "create_time": 1700000300, "payment": {"total_amount": "40.00"}},
                {"id": "TT-OK2", "status": "COMPLETED", "create_time": 1700000200, "payment": {"total_amount": "50.00"}},
            ],
        },
    }

    with patch(
        "app.core.service.tiktok_service.requests.request",
        side_effect=[page1_resp, page2_resp],
    ) as mock_req:
        result = svc.list_orders(limit=2, offset=0)

    assert mock_req.call_count == 2
    assert [i["id"] for i in result["items"]] == ["TT-OK2", "TT-OK1"]
    assert result["total_count"] == 2

    # Quando next_page_token ainda existe mas houve exclusões, não deve usar api_total_count inflado
    db2 = MagicMock()
    cfg_q2 = MagicMock()
    cfg_q2.filter.return_value.first.return_value = cfg
    dup_q2 = MagicMock()
    dup_q2.filter.return_value.all.return_value = []
    db2.query.side_effect = [cfg_q2, dup_q2]
    svc2 = TiktokService(db2, id_empresa=1)

    with patch(
        "app.core.service.tiktok_service.requests.request",
        return_value=page1_resp,
    ):
        result_limit1 = svc2.list_orders(limit=1, offset=0)

    assert [i["id"] for i in result_limit1["items"]] == ["TT-OK1"]
    assert result_limit1["total_count"] == 1


def test_normalize_uf_and_extract_region_field_with_district_info():
    assert TiktokService._normalize_uf("Rio Grande do Sul") == "RS"
    assert TiktokService._normalize_uf("RIO GRANDE DO SUL") == "RS"
    assert TiktokService._normalize_uf("São Paulo") == "SP"
    assert TiktokService._normalize_uf("Pernambuco") == "PE"
    assert TiktokService._normalize_uf("Paraná") == "PR"
    assert TiktokService._normalize_uf("Distrito Federal") == "DF"
    assert TiktokService._normalize_uf("BR-RS") == "RS"
    assert TiktokService._normalize_uf("rs") == "RS"
    assert TiktokService._normalize_uf("EX") == "EX"
    assert TiktokService._normalize_uf("Estado Desconhecido") is None
    assert TiktokService._normalize_uf("") is None
    assert TiktokService._normalize_uf(None) is None

    addr_district_info = {
        "district_info": [
            {"address_level": "L0", "address_level_name": "COUNTRY", "address_name": "Brasil"},
            {"address_level": "L1", "address_level_name": "STATE", "address_name": "Rio Grande do Sul", "iso_code": "BR-RS"},
            {"address_level": "L2", "address_level_name": "CITY", "address_name": "Porto Alegre"},
            {"address_level": "L3", "address_level_name": "DISTRICT", "address_name": "Costa e Silva"},
        ]
    }
    assert TiktokService._extract_region_field(addr_district_info, "state") == "RS"
    assert TiktokService._extract_region_field(addr_district_info, "city") == "Porto Alegre"
    assert TiktokService._extract_region_field(addr_district_info, "district") == "Costa e Silva"

    addr_levels_only = {
        "district_info": [
            {"address_level": "L1", "address_name": "Pernambuco"},
            {"address_level": "L2", "address_name": "Recife"},
            {"address_level": "L4", "address_name": "Santo Amaro"},
        ]
    }
    assert TiktokService._extract_region_field(addr_levels_only, "state") == "PE"
    assert TiktokService._extract_region_field(addr_levels_only, "city") == "Recife"
    assert TiktokService._extract_region_field(addr_levels_only, "district") == "Santo Amaro"


def test_import_order_brazilian_address_real_production_cases_and_customer_fields():
    def _run_import(order_payload):
        cfg = _make_config(
            shop_cipher="cipher_1",
            vendedor_padrao_id=5,
            situacao_pedido_inicial="orcamento",
        )
        db = MagicMock()
        cfg_q = MagicMock()
        cfg_q.filter.return_value.first.return_value = cfg
        dup_q = MagicMock()
        dup_q.filter.return_value.first.return_value = None
        cust_q = MagicMock()
        cust_q.filter.return_value.first.return_value = None
        prod_q = MagicMock()
        prod_q.filter.return_value.first.return_value = None
        db.query.side_effect = [cfg_q, dup_q, cust_q, prod_q]

        added_objs = []
        db.add.side_effect = lambda obj: added_objs.append(obj)

        def _refresh_side_effect(obj):
            if getattr(obj, "id", None) is None:
                obj.id = 200
            if isinstance(obj, models.Cadastro):
                obj.id_sequencial = 55
            if isinstance(obj, models.Produto):
                obj.id_sequencial = 77

        db.refresh.side_effect = _refresh_side_effect
        svc = TiktokService(db, id_empresa=1)

        detail_resp = MagicMock()
        detail_resp.status_code = 200
        detail_resp.json.return_value = {"code": 0, "data": {"orders": [order_payload]}}

        with patch("app.core.service.tiktok_service.requests.request", return_value=detail_resp):
            pedido, _ = svc.import_order(order_payload["id"])

        cliente = next(o for o in added_objs if isinstance(o, models.Cadastro))
        return pedido, cliente

    # Caso real 1: Pedido 587644593307879338 (logradouro 36 chars em address_line2, bairro em address_line1)
    pedido1, cliente1 = _run_import({
        "id": "587644593307879338",
        "status": "AWAITING_SHIPMENT",
        "buyer_email": None,
        "line_items": [{"seller_sku": "SKU-BR-1", "product_name": "Item 1", "sale_price": "100.00"}],
        "payment": {"total_amount": "100.00", "shipping_fee": "0.00"},
        "recipient_address": {
            "name": "Cliente RS",
            "postal_code": "91150247",
            "address_line1": "Costa e Silva",
            "address_line2": "Rua Marcos Antônio Silva dos Santos",
            "district_info": [
                {"address_level": "L1", "address_level_name": "STATE", "address_name": "Rio Grande do Sul"},
                {"address_level": "L2", "address_level_name": "CITY", "address_name": "Porto Alegre"},
                {"address_level": "L3", "address_level_name": "DISTRICT", "address_name": "Costa e Silva"},
            ],
        },
    })
    assert pedido1.endereco_cep == "91150247"
    assert pedido1.endereco_estado == "RS"
    assert pedido1.endereco_cidade == "Porto Alegre"
    assert pedido1.endereco_bairro == "Costa e Silva"
    assert pedido1.endereco_logradouro == "Rua Marcos Antônio Silva dos Santos"
    assert pedido1.endereco_numero == "S/N"
    assert len(pedido1.endereco_numero) <= 20
    assert cliente1.estado == "RS"
    assert cliente1.cidade == "Porto Alegre"
    assert cliente1.bairro == "Costa e Silva"
    assert cliente1.logradouro == "Rua Marcos Antônio Silva dos Santos"
    assert cliente1.numero == "S/N"

    # Caso real 2: Pedido 587625113231001158 (47 chars em address_line2 com vírgula + complemento)
    pedido2, cliente2 = _run_import({
        "id": "587625113231001158",
        "status": "AWAITING_SHIPMENT",
        "buyer_email": None,
        "line_items": [{"seller_sku": "SKU-BR-2", "product_name": "Item 2", "sale_price": "120.00"}],
        "payment": {"total_amount": "120.00", "shipping_fee": "0.00"},
        "recipient_address": {
            "name": "Cliente PE",
            "postal_code": "50040180",
            "address_line1": "Santo Amaro",
            "address_line2": "Rua Dois de Julho, edifício jardins da aurora",
            "district_info": [
                {"address_level": "L1", "address_level_name": "STATE", "address_name": "Pernambuco"},
                {"address_level": "L2", "address_level_name": "CITY", "address_name": "Recife"},
                {"address_level": "L3", "address_level_name": "DISTRICT", "address_name": "Santo Amaro"},
            ],
        },
    })
    assert pedido2.endereco_cep == "50040180"
    assert pedido2.endereco_estado == "PE"
    assert pedido2.endereco_cidade == "Recife"
    assert pedido2.endereco_bairro == "Santo Amaro"
    assert pedido2.endereco_logradouro == "Rua Dois de Julho"
    assert pedido2.endereco_complemento == "edifício jardins da aurora"
    assert pedido2.endereco_numero == "S/N"
    assert len(pedido2.endereco_numero) <= 20
    assert cliente2.complemento == "edifício jardins da aurora"
    assert cliente2.numero == "S/N"

    # Caso 3: BR layout com logradouro, número e complemento em address_line2/3/4
    parsed3 = TiktokService._parse_tiktok_address({
        "postal_code": "01310-100",
        "address_line1": "Bela Vista",
        "address_line2": "Avenida Paulista, 1578, Conj. 42",
        "district_info": [
            {"address_level_name": "STATE", "address_name": "São Paulo"},
            {"address_level_name": "CITY", "address_name": "São Paulo"},
        ],
    })
    assert parsed3["cep"] == "01310100"
    assert parsed3["estado"] == "SP"
    assert parsed3["cidade"] == "São Paulo"
    assert parsed3["bairro"] == "Bela Vista"
    assert parsed3["logradouro"] == "Avenida Paulista"
    assert parsed3["numero"] == "1578"
    assert parsed3["complemento"] == "Conj. 42"

    # Caso 4: Layout legado com address_line2 longo (> 20 chars) não pode estourar VARCHAR(20)
    parsed4 = TiktokService._parse_tiktok_address({
        "postal_code": "01001-000",
        "address_line1": "Rua das Palmeiras",
        "address_line2": "1234 Bloco Residencial Muito Comprido Mesmo",
        "region_info": [
            {"address_level_name": "STATE", "address_name": "SP"},
            {"address_level_name": "CITY", "address_name": "São Paulo"},
        ],
    })
    assert parsed4["logradouro"] == "Rua das Palmeiras"
    assert len(parsed4["numero"]) <= 20
    assert parsed4["numero"].startswith("1234")
    assert parsed4["complemento"] is not None


def test_import_order_calls_rollback_on_unexpected_exception():
    cfg = _make_config(
        shop_cipher="cipher_1",
        vendedor_padrao_id=5,
        situacao_pedido_inicial="orcamento",
    )
    db = MagicMock()
    cfg_q = MagicMock()
    cfg_q.filter.return_value.first.return_value = cfg
    dup_q = MagicMock()
    dup_q.filter.return_value.first.return_value = None
    db.query.side_effect = [cfg_q, dup_q]
    db.commit.side_effect = RuntimeError("DB truncation error")

    svc = TiktokService(db, id_empresa=1)
    detail_resp = MagicMock()
    detail_resp.status_code = 200
    detail_resp.json.return_value = {
        "code": 0,
        "data": {
            "orders": [
                {
                    "id": "TT-ERR-1",
                    "status": "AWAITING_SHIPMENT",
                    "recipient_address": {"postal_code": "01001000", "address_line1": "Rua X"},
                }
            ]
        },
    }

    with patch("app.core.service.tiktok_service.requests.request", return_value=detail_resp):
        with pytest.raises(RuntimeError, match="DB truncation error"):
            svc.import_order("TT-ERR-1")

    db.rollback.assert_called_once()


def test_tiktok_configuracao_transportadora_padrao_id_and_fk_mapping():
    cols = models.TiktokConfiguracao.__table__.columns
    assert "transportadora_padrao_id" in cols
    col = cols["transportadora_padrao_id"]
    assert col.nullable is True
    assert col.info.get("tab") == "Preferências"
    assert col.info.get("foreign_key_model") == "cadastros"
    assert col.info.get("foreign_key_label_field") == "nome_razao"

    assert "transportadora_padrao_id" in schemas.TiktokConfiguracaoBase.model_fields
    assert "transportadora_padrao_id" in schemas.TiktokConfiguracaoUpdate.model_fields
    cfg = schemas.TiktokConfiguracaoCreate(app_key="k", app_secret="s", transportadora_padrao_id=42)
    assert cfg.transportadora_padrao_id == 42
    cfg_upd = schemas.TiktokConfiguracaoUpdate(transportadora_padrao_id=77)
    assert cfg_upd.transportadora_padrao_id == 77
    assert schemas.TiktokConfiguracaoUpdate().transportadora_padrao_id is None

    import ast
    import inspect
    from app.core.db import sync as db_sync
    src = inspect.getsource(db_sync.run_one_time_id_sequencial_migration)
    tree = ast.parse(src)
    fk_tuples = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Tuple) and len(node.elts) == 3:
            if all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts):
                fk_tuples.add(tuple(e.value for e in node.elts))
    assert ("tiktok_configuracoes", "transportadora_padrao_id", "cadastros") in fk_tuples


def test_map_payment_method_variants():
    from app.core.db.models import FiscalPagamentoEnum

    assert TiktokService._map_payment_method("PIX") == (FiscalPagamentoEnum.pix, "PIX")
    assert TiktokService._map_payment_method("Pix Instantâneo") == (FiscalPagamentoEnum.pix, "PIX")
    assert TiktokService._map_payment_method("Credit Card") == (FiscalPagamentoEnum.cartao_credito, "CARTÃO DE CRÉDITO")
    assert TiktokService._map_payment_method("Cartão de Crédito") == (FiscalPagamentoEnum.cartao_credito, "CARTÃO DE CRÉDITO")
    assert TiktokService._map_payment_method("CCDC") == (FiscalPagamentoEnum.cartao_credito, "CARTÃO DE CRÉDITO")
    assert TiktokService._map_payment_method("Debit Card") == (FiscalPagamentoEnum.cartao_debito, "CARTÃO DÉBITO")
    assert TiktokService._map_payment_method("Débito") == (FiscalPagamentoEnum.cartao_debito, "CARTÃO DÉBITO")
    assert TiktokService._map_payment_method("Boleto Bancário") == (FiscalPagamentoEnum.boleto_bancario, "BOLETO BANCÁRIO")
    assert TiktokService._map_payment_method("tiktok_wallet") == (FiscalPagamentoEnum.outros, "TIKTOK_WALLET")
    assert TiktokService._map_payment_method("") == (FiscalPagamentoEnum.outros, "Outros")
    assert TiktokService._map_payment_method(None) == (FiscalPagamentoEnum.outros, "Outros")


def test_import_order_groups_line_items_sets_zero_ipi_weights_transportadora_and_payment():
    from app.core.db.models import FiscalPagamentoEnum

    cfg = _make_config(
        shop_cipher="cipher_1",
        vendedor_padrao_id=5,
        transportadora_padrao_id=88,
        caixa_padrao="Banco Itaú",
        situacao_pedido_inicial="orcamento",
    )
    prod_486 = SimpleNamespace(
        id=10, id_sequencial=100, sku="486-3", descricao="Produto 486",
        peso=0.250, ipi_aliquota=10.0,
    )
    prod_999 = SimpleNamespace(
        id=11, id_sequencial=101, sku="999-1", descricao="Produto 999",
        peso=0.500, ipi_aliquota=5.0,
    )

    db = MagicMock()
    cfg_q = MagicMock()
    cfg_q.filter.return_value.first.return_value = cfg
    dup_q = MagicMock()
    dup_q.filter.return_value.first.return_value = None
    cust_q = MagicMock()
    cust_q.filter.return_value.first.return_value = None
    prod_q1 = MagicMock()
    prod_q1.filter.return_value.first.return_value = prod_486
    prod_q2 = MagicMock()
    prod_q2.filter.return_value.first.return_value = prod_999

    # 1) cfg, 2) dup pedido, 3) cadastro por nome_razao, 4) prod 486-3 (cacheado no 2o grupo), 5) prod 999-1
    db.query.side_effect = [cfg_q, dup_q, cust_q, prod_q1, prod_q2]

    def _refresh(obj):
        if getattr(obj, "id", None) is None:
            obj.id = 500
        if isinstance(obj, models.Cadastro):
            obj.id_sequencial = 55

    db.refresh.side_effect = _refresh
    svc = TiktokService(db, id_empresa=1)

    order_payload = {
        "id": "TT-GRP-1",
        "status": "AWAITING_SHIPMENT",
        "buyer_nickname": "comprador_top",
        "payment_method_name": "PIX",
        "line_items": [
            {"seller_sku": "486-3", "product_name": "Produto 486", "sale_price": "21.99", "quantity": 1},
            {"seller_sku": "486-3", "product_name": "Produto 486", "sale_price": "21.99", "quantity": 1},
            {"seller_sku": "486-3", "product_name": "Produto 486", "sale_price": "19.99", "quantity": 1},
            {"seller_sku": "486-3", "product_name": "Produto 486", "sale_price": "21.99", "quantity": 1},
            {"seller_sku": "999-1", "product_name": "Produto 999", "sale_price": "10.00", "quantity": 2},
            {"seller_sku": "486-3", "product_name": "Produto 486", "sale_price": "21.99", "quantity": 1},
        ],
        "payment": {"total_amount": "142.95", "shipping_fee": "15.00"},
        "recipient_address": {
            "name": "Comprador Teste",
            "postal_code": "01310-100",
            "address_line1": "Bela Vista",
            "address_line2": "Avenida Paulista, 1578",
            "district_info": [
                {"address_level_name": "STATE", "address_name": "SP"},
                {"address_level_name": "CITY", "address_name": "São Paulo"},
            ],
        },
    }
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"code": 0, "data": {"orders": [order_payload]}}

    with patch("app.core.service.tiktok_service.requests.request", return_value=resp):
        pedido, produtos_criados = svc.import_order("TT-GRP-1")

    assert produtos_criados == []
    assert len(pedido.itens) == 3
    assert pedido.itens[0]["sku"] == "486-3"
    assert pedido.itens[0]["quantidade"] == 4
    assert pedido.itens[0]["valor_unitario"] == 21.99
    assert pedido.itens[0]["subtotal"] == 87.96
    assert pedido.itens[0]["ipi_aliquota"] == 0.0
    assert pedido.itens[0]["valor_ipi"] == 0.0
    assert pedido.itens[0]["total_com_ipi"] == 87.96

    assert pedido.itens[1]["sku"] == "486-3"
    assert pedido.itens[1]["quantidade"] == 1
    assert pedido.itens[1]["valor_unitario"] == 19.99
    assert pedido.itens[1]["subtotal"] == 19.99
    assert pedido.itens[1]["ipi_aliquota"] == 0.0
    assert pedido.itens[1]["valor_ipi"] == 0.0
    assert pedido.itens[1]["total_com_ipi"] == 19.99

    assert pedido.itens[2]["sku"] == "999-1"
    assert pedido.itens[2]["quantidade"] == 2
    assert pedido.itens[2]["subtotal"] == 20.00
    assert pedido.itens[2]["ipi_aliquota"] == 0.0
    assert pedido.itens[2]["valor_ipi"] == 0.0
    assert pedido.itens[2]["total_com_ipi"] == 20.00

    assert pedido.volumes_quantidade == 1
    assert pedido.volumes_peso_bruto == 2.25
    assert pedido.volumes_peso_liquido == 2.25
    assert pedido.id_transportadora == 88

    assert pedido.pagamento == FiscalPagamentoEnum.pix
    assert pedido.pagamento_descricao == "PIX"
    assert pedido.caixa_destino_origem == "Banco Itaú"
    assert pedido.pagamentos == [{
        "pagamento": "17",
        "pagamento_descricao": "PIX",
        "caixa_destino_origem": "Banco Itaú",
        "valor": 142.95,
        "ind_pag": 0,
    }]
    assert pedido.total_desconto == 142.95
    assert pedido.ipi_frete == 0
    assert pedido.total_frete == 15.0


def test_parse_tiktok_address_full_address_viacep_and_complement_dedup():
    # 1) Fallback offline de full_address sem ViaCEP
    with patch("app.core.service.tiktok_service.requests.get") as mock_get:
        parsed_full = TiktokService._parse_tiktok_address({
            "postal_code": "23860-000",
            "full_address": "Rua Espírito Santo, 21, Praia do Saco, Mangaratiba, RJ",
            "district_info": [
                {"address_level_name": "STATE", "address_name": "Rio de Janeiro"},
                {"address_level_name": "CITY", "address_name": "Mangaratiba"},
            ],
        })
    mock_get.assert_not_called()
    assert parsed_full["logradouro"] == "Rua Espírito Santo"
    assert parsed_full["numero"] == "21"
    assert parsed_full["bairro"] == "Praia do Saco"
    assert parsed_full["cidade"] == "Mangaratiba"
    assert parsed_full["estado"] == "RJ"

    # 2) Fallback offline de full_address com 3 partes (Rua, num, Bairro) + ViaCEP completa cidade/UF
    viacep_ok = MagicMock(status_code=200)
    viacep_ok.json.return_value = {
        "cep": "23860-000",
        "logradouro": "Rua Espírito Santo",
        "bairro": "Praia do Saco",
        "localidade": "Mangaratiba",
        "uf": "RJ",
    }
    with patch("app.core.service.tiktok_service.requests.get", return_value=viacep_ok) as mock_get:
        parsed_3parts = TiktokService._parse_tiktok_address({
            "postal_code": "23860000",
            "full_address": "Rua Espírito Santo,21,Praia do Saco",
        })
    mock_get.assert_called_once()
    assert parsed_3parts["logradouro"] == "Rua Espírito Santo"
    assert parsed_3parts["numero"] == "21"
    assert parsed_3parts["bairro"] == "Praia do Saco"
    assert parsed_3parts["cidade"] == "Mangaratiba"
    assert parsed_3parts["estado"] == "RJ"

    # 3) Limpeza de duplicatas no complemento (acentos/pontuação/espaços/concatenação)
    with patch("app.core.service.tiktok_service.requests.get") as mock_get:
        parsed_dedup = TiktokService._parse_tiktok_address({
            "postal_code": "23860-000",
            "address_line1": "Praia do Saco",
            "address_line2": "Rua Espírito Santo, 21",
            "address_line3": "Praia do Saco, Apto 102, Mangaratiba - RJ, 23860-000",
            "address_detail": "Praia do Saco Rua Espírito Santo 21",
            "district_info": [
                {"address_level_name": "STATE", "address_name": "RJ"},
                {"address_level_name": "CITY", "address_name": "Mangaratiba"},
                {"address_level_name": "DISTRICT", "address_name": "Praia do Saco"},
            ],
        })
    mock_get.assert_not_called()
    assert parsed_dedup["complemento"] == "Apto 102"

    # 4) ViaCEP erro/timeout retorna None graciosamente
    viacep_err = MagicMock(status_code=200)
    viacep_err.json.return_value = {"erro": True}
    with patch("app.core.service.tiktok_service.requests.get", return_value=viacep_err):
        assert TiktokService._lookup_viacep("00000000") is None

    with patch("app.core.service.tiktok_service.requests.get", side_effect=TimeoutError("timeout")):
        assert TiktokService._lookup_viacep("01001000") is None


def test_find_or_create_customer_fantasia_cpf_name_and_existing_update():
    cfg = _make_config()
    db = MagicMock()
    cfg_q = MagicMock()
    cfg_q.filter.return_value.first.return_value = cfg
    db.query.return_value = cfg_q
    svc = TiktokService(db, id_empresa=1)

    # 1) Novo cliente com buyer_nickname + cpf_name
    added = []
    db_new = MagicMock()
    db_new.query.return_value.filter.return_value.first.return_value = None
    db_new.add.side_effect = lambda obj: added.append(obj)
    svc.db = db_new

    novo = svc._find_or_create_customer({
        "buyer_nickname": "joao_shop",
        "cpf_name": "João da Silva",
        "cpf": "52998224725",
        "buyer_email": "joao@example.com",
        "recipient_address": {
            "name": "João Entrega",
            "postal_code": "01310-100",
            "address_line1": "Bela Vista",
            "address_line2": "Avenida Paulista, 100",
            "district_info": [
                {"address_level_name": "STATE", "address_name": "SP"},
                {"address_level_name": "CITY", "address_name": "São Paulo"},
            ],
        },
    })
    assert novo.nome_razao == "JOÃO DA SILVA"
    assert novo.fantasia == "JOAO_SHOP"
    assert novo.cpf_cnpj == "52998224725"

    # 2) Novo cliente sem buyer_user mas address.name != cpf_name -> fantasia = address.name
    novo2 = svc._find_or_create_customer({
        "cpf_name": "Maria Souza",
        "recipient_address": {
            "name": "Maria Recebedora",
            "postal_code": "01310-100",
            "address_line1": "Bela Vista",
            "address_line2": "Avenida Paulista, 200",
            "district_info": [
                {"address_level_name": "STATE", "address_name": "SP"},
                {"address_level_name": "CITY", "address_name": "São Paulo"},
            ],
        },
    })
    assert novo2.nome_razao == "MARIA SOUZA"
    assert novo2.fantasia == "MARIA RECEBEDORA"

    # 3) Cliente existente encontrado por cpf_cnpj -> preenche fantasia vazia, cpf_cnpj se zerado e endereço vazio/mascarado
    existing = SimpleNamespace(
        id=1,
        id_sequencial=50,
        cpf_cnpj="00000000000",
        nome_razao="CARLOS LIMA",
        fantasia=None,
        tipo_pessoa=models.CadastroTipoPessoaEnum.fisica,
        cep="",
        estado=None,
        cidade=None,
        bairro="****",
        logradouro="****",
        numero="",
        complemento=None,
    )
    db_ext = MagicMock()
    db_ext.query.return_value.filter.return_value.first.return_value = existing
    svc.db = db_ext

    updated = svc._find_or_create_customer({
        "buyer_username": "carlos_tt",
        "cpf_name": "Carlos Lima",
        "cpf": "52998224725",
        "recipient_address": {
            "name": "Carlos Lima",
            "postal_code": "01310-100",
            "address_line1": "Bela Vista",
            "address_line2": "Avenida Paulista, 500, Conj. 10",
            "district_info": [
                {"address_level_name": "STATE", "address_name": "SP"},
                {"address_level_name": "CITY", "address_name": "São Paulo"},
            ],
        },
    })
    assert updated is existing
    assert existing.fantasia == "CARLOS_TT"
    assert existing.cpf_cnpj == "52998224725"
    assert existing.cep == "01310100"
    assert existing.estado == "SP"
    assert existing.cidade == "São Paulo"
    assert existing.bairro == "Bela Vista"
    assert existing.logradouro == "Avenida Paulista"
    assert existing.numero == "500"
    assert existing.complemento == "Conj. 10"
    db_ext.commit.assert_called_once()

    # 4) Cliente existente encontrado via fallback por email ou nome_razao sem alterações não chama commit
    db_noop = MagicMock()
    q_email = MagicMock()
    q_email.filter.return_value.first.return_value = existing
    db_noop.query.side_effect = [q_email]
    svc.db = db_noop
    same_res = svc._find_or_create_customer({
        "buyer_nickname": "carlos_tt",
        "buyer_email": "carlos@example.com",
        "cpf_name": "Carlos Lima",
        "recipient_address": {
            "name": "Carlos Lima",
            "postal_code": "01310-100",
            "address_line1": "Bela Vista",
            "address_line2": "Avenida Paulista, 500, Conj. 10",
            "district_info": [
                {"address_level_name": "STATE", "address_name": "SP"},
                {"address_level_name": "CITY", "address_name": "São Paulo"},
            ],
        },
    })
    assert same_res is existing
    db_noop.commit.assert_not_called()

    # Fallback por nome_razao (cpf_cnpj zerado, sem email)
    db_by_name = MagicMock()
    q_name = MagicMock()
    q_name.filter.return_value.first.return_value = existing
    db_by_name.query.side_effect = [q_name]
    svc.db = db_by_name
    found_name = svc._find_or_create_customer({
        "cpf_name": "Carlos Lima",
        "recipient_address": {
            "postal_code": "01310-100",
            "address_line1": "Bela Vista",
            "address_line2": "Avenida Paulista, 500",
            "district_info": [
                {"address_level_name": "STATE", "address_name": "SP"},
                {"address_level_name": "CITY", "address_name": "São Paulo"},
            ],
        },
    })
    assert found_name is existing


def test_import_order_credit_card_ind_pag_1_and_empty_caixa():
    from app.core.db.models import FiscalPagamentoEnum

    cfg = _make_config(
        shop_cipher="cipher_1",
        vendedor_padrao_id=5,
        transportadora_padrao_id=None,
        caixa_padrao=None,
        situacao_pedido_inicial="orcamento",
    )
    db = MagicMock()
    cfg_q = MagicMock()
    cfg_q.filter.return_value.first.return_value = cfg
    dup_q = MagicMock()
    dup_q.filter.return_value.first.return_value = None
    prod_q = MagicMock()
    prod_q.filter.return_value.first.return_value = SimpleNamespace(
        id=1, id_sequencial=1, sku="SKU-CC", descricao="Prod CC", peso=0.0, ipi_aliquota=0.0
    )
    db.query.side_effect = [cfg_q, dup_q, prod_q]
    db.refresh.side_effect = lambda obj: setattr(obj, "id", 777)

    svc = TiktokService(db, id_empresa=1)
    resp = MagicMock(status_code=200)
    resp.json.return_value = {
        "code": 0,
        "data": {
            "orders": [{
                "id": "TT-CC-1",
                "status": "AWAITING_SHIPMENT",
                "payment_method_code": "CCDC",
                "line_items": [{"seller_sku": "SKU-CC", "product_name": "Prod CC", "sale_price": "50.00"}],
                "payment": {"total_amount": "60.00", "shipping_fee": "10.00"},
                "recipient_address": {
                    "postal_code": "01310-100",
                    "address_line1": "Bela Vista",
                    "address_line2": "Avenida Paulista, 10",
                    "district_info": [
                        {"address_level_name": "STATE", "address_name": "SP"},
                        {"address_level_name": "CITY", "address_name": "São Paulo"},
                    ],
                },
            }]
        },
    }
    with patch("app.core.service.tiktok_service.requests.request", return_value=resp):
        pedido, _ = svc.import_order("TT-CC-1")

    assert pedido.pagamento == FiscalPagamentoEnum.cartao_credito
    assert pedido.pagamento_descricao == "CARTÃO DE CRÉDITO"
    assert pedido.caixa_destino_origem is None
    assert pedido.pagamentos == [{
        "pagamento": "03",
        "pagamento_descricao": "CARTÃO DE CRÉDITO",
        "caixa_destino_origem": "",
        "valor": 60.0,
        "ind_pag": 1,
    }]
    assert pedido.volumes_peso_bruto is None
    assert pedido.volumes_peso_liquido is None
    assert pedido.id_transportadora is None


def test_find_or_create_customer_normalizes_existing_lowercase_and_matches_case_insensitively():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    models.Cadastro.__table__.create(bind=engine)
    models.TiktokConfiguracao.__table__.create(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        db.add(models.TiktokConfiguracao(id_empresa=1, app_key="k", app_secret="s"))
        existing_by_name = models.Cadastro(
            id_empresa=1,
            id_sequencial=10,
            cpf_cnpj="00000000000",
            nome_razao="joao silva",
            fantasia="joao_user",
            tipo_cadastro=models.CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=models.CadastroTipoPessoaEnum.fisica,
            cep="01310100",
            estado="SP",
            cidade="São Paulo",
            bairro="Bela Vista",
            logradouro="Avenida Paulista",
            numero="100",
            situacao=True,
        )
        existing_by_cpf = models.Cadastro(
            id_empresa=1,
            id_sequencial=11,
            cpf_cnpj="52998224725",
            nome_razao="maria oliveira",
            fantasia=None,
            tipo_cadastro=models.CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=models.CadastroTipoPessoaEnum.fisica,
            cep="01310100",
            estado="SP",
            cidade="São Paulo",
            bairro="Bela Vista",
            logradouro="Avenida Paulista",
            numero="200",
            situacao=True,
        )
        db.add_all([existing_by_name, existing_by_cpf])
        db.commit()

        svc = TiktokService(db, id_empresa=1)

        # Match por nome usando func.upper() mesmo quando cadastro antigo está em minúsculas
        matched_name = svc._find_or_create_customer({
            "cpf_name": "Joao Silva",
            "buyer_nickname": "joao_user",
            "recipient_address": {
                "postal_code": "01310-100",
                "address_line1": "Bela Vista",
                "address_line2": "Avenida Paulista, 100",
                "district_info": [
                    {"address_level_name": "STATE", "address_name": "SP"},
                    {"address_level_name": "CITY", "address_name": "São Paulo"},
                ],
            },
        })
        assert matched_name.id == existing_by_name.id
        assert matched_name.nome_razao == "JOAO SILVA"
        assert matched_name.fantasia == "JOAO_USER"

        # Match por CPF normaliza nome_razao existente e preenche fantasia em caixa alta
        matched_cpf = svc._find_or_create_customer({
            "cpf_name": "Maria Oliveira",
            "cpf": "52998224725",
            "buyer_username": "maria_tt",
            "recipient_address": {
                "postal_code": "01310-100",
                "address_line1": "Bela Vista",
                "address_line2": "Avenida Paulista, 200",
                "district_info": [
                    {"address_level_name": "STATE", "address_name": "SP"},
                    {"address_level_name": "CITY", "address_name": "São Paulo"},
                ],
            },
        })
        assert matched_cpf.id == existing_by_cpf.id
        assert matched_cpf.nome_razao == "MARIA OLIVEIRA"
        assert matched_cpf.fantasia == "MARIA_TT"
    finally:
        db.close()


def test_find_or_create_customer_deduplicates_formatted_cpf_cnpj_and_any_tipo_cadastro():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    models.Cadastro.__table__.create(bind=engine)
    models.TiktokConfiguracao.__table__.create(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        db.add(models.TiktokConfiguracao(id_empresa=1, app_key="k", app_secret="s"))
        cpf_formatado = models.Cadastro(
            id_empresa=1,
            id_sequencial=20,
            cpf_cnpj="113.384.697-11",
            nome_razao="pedro alves",
            fantasia=None,
            tipo_cadastro=models.CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=models.CadastroTipoPessoaEnum.fisica,
            cep="01310100",
            estado="SP",
            cidade="São Paulo",
            bairro="Bela Vista",
            logradouro="Avenida Paulista",
            numero="10",
            situacao=True,
        )
        cnpj_formatado = models.Cadastro(
            id_empresa=1,
            id_sequencial=21,
            cpf_cnpj="47.515.765/0001-28",
            nome_razao="empresa exemplo ltda",
            fantasia="empresa exemplo",
            tipo_cadastro=models.CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=models.CadastroTipoPessoaEnum.juridica,
            cep="01310100",
            estado="SP",
            cidade="São Paulo",
            bairro="Bela Vista",
            logradouro="Avenida Paulista",
            numero="20",
            situacao=True,
        )
        fornecedor_mesmo_cpf = models.Cadastro(
            id_empresa=1,
            id_sequencial=22,
            cpf_cnpj="529.982.247-25",
            nome_razao="fornecedor vip",
            fantasia=None,
            tipo_cadastro=models.CadastroTipoCadastroEnum.fornecedor,
            tipo_pessoa=models.CadastroTipoPessoaEnum.fisica,
            cep="01310100",
            estado="SP",
            cidade="São Paulo",
            bairro="Bela Vista",
            logradouro="Avenida Paulista",
            numero="30",
            situacao=True,
        )
        db.add_all([cpf_formatado, cnpj_formatado, fornecedor_mesmo_cpf])
        db.commit()

        svc = TiktokService(db, id_empresa=1)

        # 1) CPF formatado existente encontrado via order_data["cpf"] (sem criar duplicado)
        res_cpf = svc._find_or_create_customer({
            "cpf": "11338469711",
            "cpf_name": "Pedro Alves",
            "buyer_nickname": "pedro_tt",
            "recipient_address": {
                "postal_code": "01310-100",
                "address_line1": "Bela Vista",
                "address_line2": "Avenida Paulista, 10",
                "district_info": [
                    {"address_level_name": "STATE", "address_name": "SP"},
                    {"address_level_name": "CITY", "address_name": "São Paulo"},
                ],
            },
        })
        assert res_cpf.id == cpf_formatado.id
        assert res_cpf.nome_razao == "PEDRO ALVES"
        assert res_cpf.fantasia == "PEDRO_TT"

        # 2) CNPJ formatado existente encontrado via buyer_tax_id (sem criar duplicado)
        res_cnpj = svc._find_or_create_customer({
            "buyer_tax_id": "47515765000128",
            "cpf_name": "Empresa Exemplo LTDA",
            "recipient_address": {
                "postal_code": "01310-100",
                "address_line1": "Bela Vista",
                "address_line2": "Avenida Paulista, 20",
                "district_info": [
                    {"address_level_name": "STATE", "address_name": "SP"},
                    {"address_level_name": "CITY", "address_name": "São Paulo"},
                ],
            },
        })
        assert res_cnpj.id == cnpj_formatado.id
        assert res_cnpj.nome_razao == "EMPRESA EXEMPLO LTDA"
        assert res_cnpj.fantasia == "EMPRESA EXEMPLO"

        # 3) Cadastro existente com outro tipo_cadastro (fornecedor) e payment.cpf é reutilizado
        res_forn = svc._find_or_create_customer({
            "payment": {"cpf": "52998224725"},
            "cpf_name": "Outro Nome Qualquer",
            "recipient_address": {
                "postal_code": "01310-100",
                "address_line1": "Bela Vista",
                "address_line2": "Avenida Paulista, 30",
                "district_info": [
                    {"address_level_name": "STATE", "address_name": "SP"},
                    {"address_level_name": "CITY", "address_name": "São Paulo"},
                ],
            },
        })
        assert res_forn.id == fornecedor_mesmo_cpf.id
        assert db.query(models.Cadastro).count() == 3
    finally:
        db.close()


def test_find_or_create_customer_whitespace_nome_id_seq_backfill_and_dummy_cnpj_replacement():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    models.Cadastro.__table__.create(bind=engine)
    models.TiktokConfiguracao.__table__.create(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        db.add(models.TiktokConfiguracao(id_empresa=1, app_key="k", app_secret="s"))
        existing = models.Cadastro(
            id_empresa=1,
            id_sequencial=99,
            cpf_cnpj="00000000000000",
            nome_razao="   ",
            fantasia="   ",
            email="ws@example.com",
            tipo_cadastro=models.CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=models.CadastroTipoPessoaEnum.juridica,
            cep="01310100",
            estado="SP",
            cidade="São Paulo",
            bairro="Bela Vista",
            logradouro="Avenida Paulista",
            numero="100",
            situacao=True,
        )
        db.add(existing)
        db.commit()
        existing.id_sequencial = None
        db.commit()

        svc = TiktokService(db, id_empresa=1)
        res = svc._find_or_create_customer({
            "buyer_email": "ws@example.com",
            "cpf_name": "Fulano Whitespace",
            "buyer_nickname": "fulano_tt",
            "cpf": "52998224725",
            "recipient_address": {
                "postal_code": "01310-100",
                "address_line1": "Bela Vista",
                "address_line2": "Avenida Paulista, 100",
                "district_info": [
                    {"address_level_name": "STATE", "address_name": "SP"},
                    {"address_level_name": "CITY", "address_name": "São Paulo"},
                ],
            },
        })
        assert res.id == existing.id
        assert res.nome_razao == "FULANO WHITESPACE"
        assert res.fantasia == "FULANO_TT"
        assert res.id_sequencial == 1
        assert res.cpf_cnpj == "52998224725"
        assert res.tipo_pessoa == models.CadastroTipoPessoaEnum.fisica
    finally:
        db.close()


def test_parse_tiktok_address_avoids_duplicating_address_detail_with_complement_and_street_abbrev():
    with patch("app.core.service.tiktok_service.requests.get") as mock_get:
        parsed_same = TiktokService._parse_tiktok_address({
            "postal_code": "29360-000",
            "address_line1": "Centro",
            "address_line2": "Av. Nossa Senhora da Penha, 415",
            "address_line3": "Loja",
            "address_detail": "Centro Av. Nossa Senhora da Penha 415 Loja",
            "district_info": [
                {"address_level_name": "STATE", "address_name": "Espírito Santo"},
                {"address_level_name": "CITY", "address_name": "Castelo"},
            ],
        })
    mock_get.assert_not_called()
    assert parsed_same["bairro"] == "Centro"
    assert parsed_same["logradouro"] == "Av. Nossa Senhora da Penha"
    assert parsed_same["numero"] == "415"
    assert parsed_same["complemento"] == "Loja"

    with patch("app.core.service.tiktok_service.requests.get") as mock_get:
        parsed_expanded = TiktokService._parse_tiktok_address({
            "postal_code": "29360-000",
            "address_line1": "Centro",
            "address_line2": "Avenida Nossa Senhora da Penha, 415",
            "address_line3": "Loja",
            "address_detail": "Centro Av. Nossa Senhora da Penha 415 Loja",
            "district_info": [
                {"address_level_name": "STATE", "address_name": "Espírito Santo"},
                {"address_level_name": "CITY", "address_name": "Castelo"},
            ],
        })
    mock_get.assert_not_called()
    assert parsed_expanded["complemento"] == "Loja"


def test_parse_tiktok_address_line1_street_line2_number_with_line3_complement():
    with patch("app.core.service.tiktok_service.requests.get") as mock_get:
        parsed = TiktokService._parse_tiktok_address({
            "postal_code": "29360-000",
            "address_line1": "Av. Nossa Senhora da Penha",
            "address_line2": "415",
            "address_line3": "Loja",
            "address_detail": "Centro Av. Nossa Senhora da Penha 415 Loja",
            "district_info": [
                {"address_level_name": "STATE", "address_name": "Espírito Santo"},
                {"address_level_name": "CITY", "address_name": "Castelo"},
                {"address_level_name": "DISTRICT", "address_name": "Centro"},
            ],
        })
    mock_get.assert_not_called()
    assert parsed["logradouro"] == "Av. Nossa Senhora da Penha"
    assert parsed["numero"] == "415"
    assert parsed["bairro"] == "Centro"
    assert parsed["complemento"] == "Loja"


def test_parse_tiktok_address_extracts_from_address_detail_when_lines_empty_and_cep_unico():
    viacep_unico = MagicMock(status_code=200)
    viacep_unico.json.return_value = {
        "cep": "29360-000",
        "logradouro": "",
        "bairro": "",
        "localidade": "Castelo",
        "uf": "ES",
    }
    with patch("app.core.service.tiktok_service.requests.get", return_value=viacep_unico):
        parsed = TiktokService._parse_tiktok_address({
            "postal_code": "29360-000",
            "address_line1": "",
            "address_line2": "415",
            "address_line3": "Loja",
            "address_detail": "Centro Av. Nossa Senhora da Penha 415 Loja",
            "district_info": [
                {"address_level_name": "STATE", "address_name": "Espírito Santo"},
                {"address_level_name": "CITY", "address_name": "Castelo"},
            ],
        })
    assert parsed["cep"] == "29360000"
    assert parsed["estado"] == "ES"
    assert parsed["cidade"] == "Castelo"
    assert parsed["bairro"] == "Centro"
    assert parsed["logradouro"] == "Av. Nossa Senhora da Penha"
    assert parsed["numero"] == "415"
    assert parsed["complemento"] == "Loja"

    with patch("app.core.service.tiktok_service.requests.get") as mock_get:
        parsed_bom_jesus = TiktokService._parse_tiktok_address({
            "postal_code": "64900-000",
            "address_line1": "****",
            "address_line2": "1 Q7",
            "address_detail": "Cidade Jardim Rua das Samambaias 1 Q7 Casa de esquina",
            "district_info": [
                {"address_level_name": "STATE", "address_name": "Piauí"},
                {"address_level_name": "CITY", "address_name": "Bom Jesus"},
            ],
        })
    mock_get.assert_not_called()
    assert parsed_bom_jesus["bairro"] == "Cidade Jardim"
    assert parsed_bom_jesus["logradouro"] == "Rua das Samambaias"
    assert parsed_bom_jesus["numero"] == "1 Q7"
    assert parsed_bom_jesus["complemento"] == "Casa de esquina"


def test_import_order_falls_back_to_existing_customer_address_when_tiktok_omits_street_and_bairro():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    models.TiktokConfiguracao.__table__.create(bind=engine)
    models.Cadastro.__table__.create(bind=engine)
    models.Produto.__table__.create(bind=engine)
    models.Pedido.__table__.create(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        db.add(models.TiktokConfiguracao(
            id_empresa=1,
            app_key="k",
            app_secret="s",
            access_token="tok",
            access_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            shop_cipher="cipher_1",
            vendedor_padrao_id=5,
            situacao_pedido_inicial="orcamento",
        ))
        existing_cust = models.Cadastro(
            id_empresa=1,
            id_sequencial=55,
            cpf_cnpj="52998224725",
            nome_razao="MARIA PI",
            tipo_cadastro=models.CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=models.CadastroTipoPessoaEnum.fisica,
            cep="64900000",
            estado="PI",
            cidade="Bom Jesus",
            bairro="Cidade Jardim",
            logradouro="Rua das Samambaias",
            numero="1 Q7",
            complemento="Casa de esquina",
            situacao=True,
        )
        db.add(existing_cust)
        db.add(models.Produto(
            id_empresa=1,
            id_sequencial=77,
            sku="SKU-TT-ADDR",
            descricao="Produto Teste",
            unidade=models.ProdutoUnidadeEnum.un,
            tipo_produto=models.ProdutoTipoEnum.mercadoria_revenda,
            origem=models.ProdutoOrigemEnum.nacional,
            preco=100.0,
            custo=0.0,
            situacao=True,
        ))
        db.commit()

        svc = TiktokService(db, id_empresa=1)
        order_same_cep = {
            "id": "TT-ADDR-1",
            "status": "AWAITING_SHIPMENT",
            "cpf": "52998224725",
            "cpf_name": "Maria PI",
            "line_items": [{"seller_sku": "SKU-TT-ADDR", "product_name": "Produto Teste", "sale_price": "100.00"}],
            "payment": {"total_amount": "100.00", "shipping_fee": "0.00"},
            "recipient_address": {
                "name": "Maria PI",
                "postal_code": "64900-000",
                "address_line1": "****",
                "address_line2": "****",
                "district_info": [
                    {"address_level_name": "STATE", "address_name": "Piauí"},
                    {"address_level_name": "CITY", "address_name": "Bom Jesus"},
                ],
            },
        }
        detail_resp = MagicMock(status_code=200)
        detail_resp.json.return_value = {"code": 0, "data": {"orders": [order_same_cep]}}
        viacep_unico = MagicMock(status_code=200)
        viacep_unico.json.return_value = {"cep": "64900-000", "logradouro": "", "bairro": "", "localidade": "Bom Jesus", "uf": "PI"}

        with patch("app.core.service.tiktok_service.requests.request", return_value=detail_resp), \
             patch("app.core.service.tiktok_service.requests.get", return_value=viacep_unico):
            pedido, _ = svc.import_order("TT-ADDR-1")

        assert pedido.endereco_cep == "64900000"
        assert pedido.endereco_estado == "PI"
        assert pedido.endereco_cidade == "Bom Jesus"
        assert pedido.endereco_bairro == "Cidade Jardim"
        assert pedido.endereco_logradouro == "Rua das Samambaias"
        assert pedido.endereco_numero == "1 Q7"
        assert pedido.endereco_complemento == "Casa de esquina"

        # Negative guard: different CEP must NOT inherit old street/bairro from customer
        order_diff_cep = {
            "id": "TT-ADDR-2",
            "status": "AWAITING_SHIPMENT",
            "cpf": "52998224725",
            "cpf_name": "Maria PI",
            "line_items": [{"seller_sku": "SKU-TT-ADDR", "product_name": "Produto Teste", "sale_price": "100.00"}],
            "payment": {"total_amount": "100.00", "shipping_fee": "0.00"},
            "recipient_address": {
                "name": "Maria PI",
                "postal_code": "29360-000",
                "address_line1": "****",
                "address_line2": "****",
                "district_info": [
                    {"address_level_name": "STATE", "address_name": "Espírito Santo"},
                    {"address_level_name": "CITY", "address_name": "Castelo"},
                ],
            },
        }
        detail_resp2 = MagicMock(status_code=200)
        detail_resp2.json.return_value = {"code": 0, "data": {"orders": [order_diff_cep]}}
        viacep_castelo = MagicMock(status_code=200)
        viacep_castelo.json.return_value = {"cep": "29360-000", "logradouro": "", "bairro": "", "localidade": "Castelo", "uf": "ES"}
        with patch("app.core.service.tiktok_service.requests.request", return_value=detail_resp2), \
             patch("app.core.service.tiktok_service.requests.get", return_value=viacep_castelo):
            pedido2, _ = svc.import_order("TT-ADDR-2")

        assert pedido2.endereco_cep == "29360000"
        assert pedido2.endereco_logradouro is None
        assert pedido2.endereco_bairro is None
    finally:
        db.close()


