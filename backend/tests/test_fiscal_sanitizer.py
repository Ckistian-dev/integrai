import pytest
from datetime import datetime, timezone, timedelta
from decimal import Decimal

from app.fiscal.exceptions import FiscalValidationError, FiscalSchemaValidationError
from app.fiscal.sanitizer import (
    TZ_BR,
    SEFAZ_FIELD_SPECS,
    sanitize_sefaz_text,
    sanitize_sefaz_field,
    strip_accents,
    only_digits,
    only_alnum_upper,
    normalize_ie,
    normalize_gtin,
    normalize_email_nfe,
    normalize_placa,
    normalize_fone,
    normalize_id_estrangeiro,
    format_cpf_cnpj,
    format_cep,
    quantize_decimal_str,
    format_sefaz_datetime,
)


def test_sanitize_preserves_nfc_accents_and_fixes_nfd_and_whitespace():
    assert sanitize_sefaz_text("  Avenida Luz\r\nSala 2\tCentro  ") == "Avenida Luz Sala 2 Centro"
    assert sanitize_sefaz_text("Jose\u0301\u00a0Silva\u00ad") == "José Silva"
    assert sanitize_sefaz_text("“Teste” – Ok 🚀\x7f\x9f") == '"Teste" - Ok'
    assert sanitize_sefaz_text(None) == ""
    assert sanitize_sefaz_text("• Item — sub\u2212total ‘A’") == "- Item - sub-total 'A'"


def test_sanitize_long_fields_use_semicolon_sep_and_clean_truncation():
    txt = "Linha 1\n\nLinha 2\r\nLinha 3"
    assert sanitize_sefaz_text(txt, newline_sep="; ") == "Linha 1; Linha 2; Linha 3"
    truncated = sanitize_sefaz_text("A" * 58 + " BCDEF", max_len=60)
    assert len(truncated) <= 60
    assert not truncated.endswith(" ")
    truncated_semi = sanitize_sefaz_text("Item A\nItem B", max_len=8, newline_sep="; ")
    assert truncated_semi == "Item A"
    assert sanitize_sefaz_text("  ; Linha 1 ; ; Linha 2 ; ", newline_sep="; ") == "Linha 1; Linha 2"


def test_sanitize_events_raise_when_outside_bounds():
    with pytest.raises(FiscalValidationError):
        sanitize_sefaz_field(" " * 15, "xCorrecao")
    with pytest.raises(FiscalValidationError):
        sanitize_sefaz_field("A" * 1001, "xCorrecao")
    with pytest.raises(FiscalValidationError):
        sanitize_sefaz_field("curta", "xJust")
    with pytest.raises(FiscalValidationError):
        sanitize_sefaz_field("A" * 256, "xJust")
    with pytest.raises(FiscalValidationError):
        sanitize_sefaz_field("curta", "xJustContingencia")
    assert len(sanitize_sefaz_field("A" * 256, "xJustContingencia")) == 256
    assert len(sanitize_sefaz_field("Corrige\npeso bruto para 12kg", "xCorrecao")) >= 15


def test_sanitize_sefaz_field_specs_and_min_len():
    expected_keys = {
        "xNome", "xFant", "xLgr", "nro", "xCpl", "xBairro", "xMun", "xPais",
        "natOp", "xContato", "cProd", "xProd", "uCom", "uTrib", "infAdProd",
        "infAdFisco", "infCpl", "xCorrecao", "xJust", "xJustContingencia",
        "esp", "marca", "nVol", "nLacre", "nFat", "nDup", "RNTC", "nDI",
        "xLocDesemb", "cExportador", "cFabricante", "nDraw", "verProc",
        "email", "emailRespTec",
    }
    assert expected_keys.issubset(SEFAZ_FIELD_SPECS.keys())

    # Truncates safely on non-raise fields
    assert len(sanitize_sefaz_field("X" * 80, "xNome")) == 60
    assert len(sanitize_sefaz_field("P" * 150, "xProd")) == 120
    assert sanitize_sefaz_field("", "xCpl") == ""

    # min_len=2 raises when non-empty and < 2
    for key in ("xNome", "xLgr", "xBairro", "xMun", "xContato"):
        with pytest.raises(FiscalValidationError):
            sanitize_sefaz_field("A", key)
        assert sanitize_sefaz_field("", key) == ""


def test_gtin_email_ie_placa_fone_id_estrangeiro_rules():
    assert normalize_gtin(None) == "SEM GTIN"
    assert normalize_gtin("") == "SEM GTIN"
    assert normalize_gtin("   ") == "SEM GTIN"
    assert normalize_gtin("sem gtin") == "SEM GTIN"
    assert normalize_gtin("7891234567895") == "7891234567895"
    assert normalize_gtin("78912345") == "78912345"
    assert normalize_gtin("01234567890123") == "01234567890123"
    with pytest.raises(FiscalValidationError):
        normalize_gtin("12345")
    with pytest.raises(FiscalValidationError):
        normalize_gtin("NAO TEM")

    assert normalize_email_nfe("  ") is None
    assert normalize_email_nfe(None) is None
    assert normalize_email_nfe("User@Empresa.COM.br ") == "User@Empresa.COM.br"
    with pytest.raises(FiscalValidationError):
        normalize_email_nfe("email-invalido")
    with pytest.raises(FiscalValidationError):
        normalize_email_nfe("a@b.com; c@d.com")
    with pytest.raises(FiscalValidationError):
        normalize_email_nfe("a@b.com,c@d.com")
    with pytest.raises(FiscalValidationError):
        normalize_email_nfe("a@" + "b" * 58 + ".com", max_len=60)
    with pytest.raises(FiscalValidationError):
        normalize_email_nfe("a@b.c", min_len=6)

    assert normalize_ie(None) == (None, None)
    assert normalize_ie("") == (None, None)
    assert normalize_ie("isento") == (None, 2)
    assert normalize_ie("ISENTA") == (None, 2)
    assert normalize_ie("NAO INFORMADO") == (None, 9)
    assert normalize_ie("Não Possui") == (None, 9)
    assert normalize_ie("SEM IE") == (None, 9)
    assert normalize_ie("NAO CONTRIBUINTE") == (None, 9)
    assert normalize_ie("ISENTO DE IE") == (None, 9)
    assert normalize_ie("909.876.54-32") == ("9098765432", 1)
    with pytest.raises(FiscalValidationError):
        normalize_ie("1", strict=True)
    with pytest.raises(FiscalValidationError):
        normalize_ie("1" * 15, strict=True)

    assert normalize_placa(None) is None
    assert normalize_placa("  ") is None
    assert normalize_placa("abc-1d23") == "ABC1D23"
    assert normalize_placa("abc-1234") == "ABC1234"
    with pytest.raises(FiscalValidationError):
        normalize_placa("1234")
    with pytest.raises(FiscalValidationError):
        normalize_placa("1234567")
    with pytest.raises(FiscalValidationError):
        normalize_placa("ABCDEFG")

    assert normalize_fone("(41) 3333-4444") == "4133334444"
    assert normalize_fone("") is None
    assert normalize_fone(None) is None
    assert normalize_fone("---") is None
    assert normalize_fone("123") is None
    assert normalize_fone("1" * 15) is None
    with pytest.raises(FiscalValidationError):
        normalize_fone("", required=True)
    with pytest.raises(FiscalValidationError):
        normalize_fone(None, required=True)
    with pytest.raises(FiscalValidationError):
        normalize_fone("---", required=True)
    with pytest.raises(FiscalValidationError):
        normalize_fone("123", required=True)
    with pytest.raises(FiscalValidationError):
        normalize_fone("1" * 15, required=True)

    assert normalize_id_estrangeiro(None) == ""
    assert normalize_id_estrangeiro(" CN 9988 ") == "CN9988"
    assert len(normalize_id_estrangeiro("A" * 25)) == 20
    with pytest.raises(FiscalValidationError):
        normalize_id_estrangeiro("AB12")


def test_decimal_datetime_and_cpf_cnpj_helpers():
    assert quantize_decimal_str(Decimal("10.123456"), decimals=4) == "10.1235"
    assert quantize_decimal_str(Decimal("10.0000"), decimals=4) == "10"
    assert quantize_decimal_str(Decimal("0.0000"), decimals=4) == "0"
    assert quantize_decimal_str(Decimal("10.1000"), decimals=4, min_decimals=2) == "10.10"
    assert quantize_decimal_str(Decimal("10.0000"), decimals=4, min_decimals=2) == "10.00"
    for bad_decimal in ("NaN", Decimal("Infinity"), "-inf", Decimal("-Infinity")):
        with pytest.raises(FiscalValidationError):
            quantize_decimal_str(bad_decimal)
    assert format_cpf_cnpj("12345678000195") == "12.345.678/0001-95"
    assert format_cpf_cnpj("12345678901") == "123.456.789-01"
    assert format_cpf_cnpj("AB12C345000195") == "AB.12C.345/0001-95"
    assert format_cep("80010-010") == "80010-010"
    assert format_cep("80010010") == "80010-010"
    assert strip_accents("São José dos Pinhais") == "Sao Jose dos Pinhais"
    assert only_digits("12.345-678", max_len=5) == "12345"
    assert only_alnum_upper("ab-12.c3", max_len=4) == "AB12"

    dt = datetime(2026, 12, 16, 15, 0, 0, tzinfo=timezone.utc)
    assert format_sefaz_datetime(dt) == "2026-12-16T12:00:00-03:00"
    dt_naive = datetime(2026, 12, 16, 12, 0, 0)
    assert format_sefaz_datetime(dt_naive) == "2026-12-16T12:00:00-03:00"

    err = FiscalSchemaValidationError("Erro XSD", errors=[{"tag": "xNome"}])
    assert isinstance(err, FiscalValidationError)
    assert err.errors == [{"tag": "xNome"}]
