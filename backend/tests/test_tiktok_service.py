from datetime import datetime, timezone
from app.core.db import models, schemas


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
