"""Centralized SEFAZ XML text sanitization, field specs, and domain normalizers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from typing import Any, Optional
import unicodedata

from app.fiscal.exceptions import FiscalValidationError

TZ_BR = timezone(timedelta(hours=-3))

_TYPOGRAPHIC_MAP = str.maketrans({
    "\xa0": " ",
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
    "\u201c": '"',
    "\u201d": '"',
    "\u2018": "'",
    "\u2019": "'",
    "\u2022": "-",
    "\u2026": "...",
})

_NEWLINE_TAB_RE = re.compile(r"[\r\n\t\v\f]+")
_MULTI_SPACE_RE = re.compile(r" +")
_MULTI_SEMI_RE = re.compile(r"(?:\s*;\s*)+")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PLACA_RE = re.compile(r"^([A-Z]{2,3}[0-9]{4}|[A-Z]{3,4}[0-9]{3}|[A-Z0-9]{7})$")
_GTIN_RE = re.compile(r"^(?:\d{8}|\d{12}|\d{13}|\d{14})$")

_IE_ISENTO_VALUES = frozenset({"ISENTO", "ISENTA", "ISENTOISENTA"})
_IE_NAO_CONTRIB_VALUES = frozenset({
    "NAOINFORMADO",
    "NAOPOSSUI",
    "SEMIE",
    "NAOCONTRIBUINTE",
    "ISENTODEIE",
    "SEM",
    "NULL",
    "NONE",
})


@dataclass(frozen=True)
class SefazFieldSpec:
    """Declarative specification for a SEFAZ XML text field."""

    tag: str
    min_len: int = 1
    max_len: Optional[int] = None
    newline_sep: str = " "
    strip_accents: bool = False
    raise_on_length: bool = False
    label_pt: str = ""


SEFAZ_FIELD_SPECS: dict[str, SefazFieldSpec] = {
    "xNome": SefazFieldSpec("xNome", min_len=2, max_len=60, label_pt="Razão Social / Nome"),
    "xFant": SefazFieldSpec("xFant", min_len=1, max_len=60, label_pt="Nome Fantasia"),
    "xLgr": SefazFieldSpec("xLgr", min_len=2, max_len=60, label_pt="Logradouro"),
    "nro": SefazFieldSpec("nro", min_len=1, max_len=60, label_pt="Número"),
    "xCpl": SefazFieldSpec("xCpl", min_len=1, max_len=60, label_pt="Complemento"),
    "xBairro": SefazFieldSpec("xBairro", min_len=2, max_len=60, label_pt="Bairro"),
    "xMun": SefazFieldSpec("xMun", min_len=2, max_len=60, label_pt="Município"),
    "xPais": SefazFieldSpec("xPais", min_len=2, max_len=60, label_pt="País"),
    "natOp": SefazFieldSpec("natOp", min_len=1, max_len=60, label_pt="Natureza da Operação"),
    "xContato": SefazFieldSpec("xContato", min_len=2, max_len=60, label_pt="Nome do Contato"),
    "cProd": SefazFieldSpec("cProd", min_len=1, max_len=60, label_pt="Código do Produto"),
    "xProd": SefazFieldSpec("xProd", min_len=1, max_len=120, label_pt="Descrição do Produto"),
    "uCom": SefazFieldSpec("uCom", min_len=1, max_len=6, label_pt="Unidade Comercial"),
    "uTrib": SefazFieldSpec("uTrib", min_len=1, max_len=6, label_pt="Unidade Tributável"),
    "infAdProd": SefazFieldSpec("infAdProd", min_len=1, max_len=500, label_pt="Informações Adicionais do Produto"),
    "infAdFisco": SefazFieldSpec(
        "infAdFisco", min_len=1, max_len=2000, newline_sep="; ", label_pt="Informações Adicionais de Interesse do Fisco"
    ),
    "infCpl": SefazFieldSpec(
        "infCpl", min_len=1, max_len=5000, newline_sep="; ", label_pt="Informações Complementares"
    ),
    "xCorrecao": SefazFieldSpec(
        "xCorrecao",
        min_len=15,
        max_len=1000,
        newline_sep="; ",
        raise_on_length=True,
        label_pt="Texto da Carta de Correção",
    ),
    "xJust": SefazFieldSpec(
        "xJust", min_len=15, max_len=255, raise_on_length=True, label_pt="Justificativa"
    ),
    "xJustContingencia": SefazFieldSpec(
        "xJust", min_len=15, max_len=256, raise_on_length=True, label_pt="Justificativa da Contingência"
    ),
    "esp": SefazFieldSpec("esp", min_len=1, max_len=60, label_pt="Espécie dos Volumes"),
    "marca": SefazFieldSpec("marca", min_len=1, max_len=60, label_pt="Marca dos Volumes"),
    "nVol": SefazFieldSpec("nVol", min_len=1, max_len=60, label_pt="Numeração dos Volumes"),
    "nLacre": SefazFieldSpec("nLacre", min_len=1, max_len=60, label_pt="Número do Lacre"),
    "nFat": SefazFieldSpec("nFat", min_len=1, max_len=60, label_pt="Número da Fatura"),
    "nDup": SefazFieldSpec("nDup", min_len=1, max_len=60, label_pt="Número da Duplicata"),
    "RNTC": SefazFieldSpec("RNTC", min_len=1, max_len=20, label_pt="RNTC / ANTT"),
    "nDI": SefazFieldSpec("nDI", min_len=1, max_len=15, label_pt="Número da DI"),
    "xLocDesemb": SefazFieldSpec("xLocDesemb", min_len=1, max_len=60, label_pt="Local de Desembaraço"),
    "cExportador": SefazFieldSpec("cExportador", min_len=1, max_len=60, label_pt="Código do Exportador"),
    "cFabricante": SefazFieldSpec("cFabricante", min_len=1, max_len=60, label_pt="Código do Fabricante"),
    "nDraw": SefazFieldSpec("nDraw", min_len=1, max_len=20, label_pt="Número do Drawback"),
    "verProc": SefazFieldSpec("verProc", min_len=1, max_len=20, label_pt="Versão do Processo"),
    "IM": SefazFieldSpec("IM", min_len=1, max_len=15, label_pt="Inscrição Municipal"),
    "email": SefazFieldSpec("email", min_len=1, max_len=60, label_pt="E-mail"),
    "emailRespTec": SefazFieldSpec("email", min_len=6, max_len=60, label_pt="E-mail do Responsável Técnico"),
}


def _remove_accents(text: str) -> str:
    """Strip combining diacritics from text using NFKD decomposition."""
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _is_sefaz_char(ch: str) -> bool:
    """Return True if char is in SEFAZ TString valid range [0x20..0x7E] or [0xA1..0xFF] excluding 0xAD."""
    code = ord(ch)
    if 0x20 <= code <= 0x7E:
        return True
    return 0xA1 <= code <= 0xFF and code != 0xAD


def strip_accents(value: Any) -> str:
    """Remove diacritical marks from value, returning empty string for None."""
    if value is None:
        return ""
    return _remove_accents(str(value))


def only_digits(value: Any, max_len: Optional[int] = None) -> str:
    """Extract ASCII digits from value, optionally truncating to max_len."""
    if value is None:
        return ""
    digits = "".join(ch for ch in str(value) if "0" <= ch <= "9")
    if max_len is not None:
        return digits[:max_len]
    return digits


def only_alnum_upper(value: Any, max_len: Optional[int] = None) -> str:
    """Extract ASCII uppercase alphanumeric characters from value after accent stripping."""
    if value is None:
        return ""
    stripped = _remove_accents(str(value)).upper()
    clean = "".join(ch for ch in stripped if ("0" <= ch <= "9") or ("A" <= ch <= "Z"))
    if max_len is not None:
        return clean[:max_len]
    return clean


def sanitize_sefaz_text(
    value: Any,
    *,
    max_len: Optional[int] = None,
    min_len: Optional[int] = None,
    newline_sep: str = " ",
    strip_accents: bool = False,
    field_label: Optional[str] = None,
    tag_name: Optional[str] = None,
    raise_on_length: bool = False,
) -> str:
    """Sanitize free text for SEFAZ TString compliance.

    Applies NFC normalization, typographic replacement, newline/tab conversion,
    [0x20..0x7E, 0xA1..0xFF] filtering (excluding 0xAD), whitespace collapse,
    safe truncation, and length validation.
    """
    if value is None:
        text = ""
    else:
        text = unicodedata.normalize("NFC", str(value))
        text = text.translate(_TYPOGRAPHIC_MAP)
        text = _NEWLINE_TAB_RE.sub(newline_sep, text)
        text = "".join(ch for ch in text if _is_sefaz_char(ch))
        if strip_accents:
            text = _remove_accents(text)
        text = _MULTI_SPACE_RE.sub(" ", text)
        if ";" in newline_sep:
            text = _MULTI_SEMI_RE.sub("; ", text).strip(" ;")
        else:
            text = text.strip()

    label = field_label or tag_name or "Campo"

    if raise_on_length:
        if min_len is not None and len(text) < min_len:
            raise FiscalValidationError(
                f"{label} deve ter no mínimo {min_len} caracteres após sanitização (atual: {len(text)}).",
                field=field_label,
                tag=tag_name,
            )
        if max_len is not None and len(text) > max_len:
            raise FiscalValidationError(
                f"{label} deve ter no máximo {max_len} caracteres após sanitização (atual: {len(text)}).",
                field=field_label,
                tag=tag_name,
            )
        return text

    if max_len is not None and len(text) > max_len:
        text = text[:max_len]
        text = text.rstrip(" ;") if ";" in newline_sep else text.rstrip()

    if text and min_len is not None and len(text) < min_len:
        raise FiscalValidationError(
            f"{label} deve ter no mínimo {min_len} caracteres quando preenchido (atual: {len(text)}).",
            field=field_label,
            tag=tag_name,
        )

    return text


def sanitize_sefaz_field(
    value: Any,
    spec_key: str,
    *,
    raise_on_length: Optional[bool] = None,
) -> str:
    """Sanitize a value using a declarative rule from SEFAZ_FIELD_SPECS."""
    spec = SEFAZ_FIELD_SPECS.get(spec_key)
    if spec is None:
        raise KeyError(f"Especificação SEFAZ desconhecida: {spec_key}")
    effective_raise = spec.raise_on_length if raise_on_length is None else raise_on_length
    return sanitize_sefaz_text(
        value,
        max_len=spec.max_len,
        min_len=spec.min_len,
        newline_sep=spec.newline_sep,
        strip_accents=spec.strip_accents,
        field_label=spec.label_pt or spec.tag,
        tag_name=spec.tag,
        raise_on_length=effective_raise,
    )


def normalize_ie(value: Any, *, strict: bool = False) -> tuple[Optional[str], Optional[int]]:
    """Normalize Inscrição Estadual and infer indIEDest (1=Contribuinte, 2=Isento, 9=Não Contribuinte)."""
    clean = only_alnum_upper(value)
    if not clean:
        return None, None
    if clean in _IE_ISENTO_VALUES:
        return None, 2
    if clean in _IE_NAO_CONTRIB_VALUES or set(clean) == {"0"}:
        return None, 9
    if strict and (len(clean) < 2 or len(clean) > 14):
        raise FiscalValidationError(
            f"Inscrição Estadual inválida: '{clean}'. Deve ter entre 2 e 14 caracteres.",
            field="Inscrição Estadual",
            tag="IE",
        )
    return clean, 1


def normalize_gtin(value: Any, *, field_label: str = "GTIN/EAN") -> str:
    """Normalize GTIN/EAN code to 'SEM GTIN' or a valid 8/12/13/14-digit string."""
    if value is None:
        return "SEM GTIN"
    raw = str(value).strip()
    if not raw or re.sub(r"\s+", " ", raw).upper() == "SEM GTIN":
        return "SEM GTIN"
    if not _GTIN_RE.fullmatch(raw):
        raise FiscalValidationError(
            f"{field_label} inválido: '{raw}'. Informe 8, 12, 13 ou 14 dígitos numéricos ou 'SEM GTIN'.",
            field=field_label,
            tag="cEAN",
        )
    return raw


def normalize_email_nfe(
    value: Any,
    *,
    min_len: int = 1,
    max_len: int = 60,
    field_label: str = "E-mail",
) -> Optional[str]:
    """Sanitize and validate a single NFe email address, returning None if empty."""
    cleaned = sanitize_sefaz_text(value)
    if not cleaned:
        return None
    if ";" in cleaned or "," in cleaned or not _EMAIL_RE.fullmatch(cleaned):
        raise FiscalValidationError(
            f"{field_label} inválido: '{cleaned}'. Informe um único endereço de e-mail válido.",
            field=field_label,
            tag="email",
        )
    if len(cleaned) < min_len or len(cleaned) > max_len:
        raise FiscalValidationError(
            f"{field_label} deve ter entre {min_len} e {max_len} caracteres (atual: {len(cleaned)}).",
            field=field_label,
            tag="email",
        )
    return cleaned


def normalize_placa(value: Any) -> Optional[str]:
    """Normalize and validate a Brazilian/Mercosul vehicle license plate."""
    cleaned = sanitize_sefaz_text(value)
    if not cleaned:
        return None
    plate = re.sub(r"[\s-]+", "", cleaned).upper()
    if not plate:
        return None
    has_letter = any("A" <= ch <= "Z" for ch in plate)
    has_digit = any("0" <= ch <= "9" for ch in plate)
    if not (_PLACA_RE.fullmatch(plate) and has_letter and has_digit):
        raise FiscalValidationError(
            f"Placa de veículo inválida: '{plate}'.",
            field="Placa",
            tag="placa",
        )
    return plate


def normalize_fone(
    value: Any,
    *,
    required: bool = False,
    field_label: str = "Telefone",
) -> Optional[str]:
    """Extract digits from a phone number and enforce SEFAZ [0-9]{6,14} bounds."""
    digits = only_digits(value)
    if not digits:
        if required:
            raise FiscalValidationError(
                f"{field_label} obrigatorio e invalido.",
                field=field_label,
                tag="fone",
            )
        return None
    if len(digits) < 6 or len(digits) > 14:
        if required:
            raise FiscalValidationError(
                f"{field_label} inválido: deve conter entre 6 e 14 dígitos (atual: {len(digits)}).",
                field=field_label,
                tag="fone",
            )
        return None
    return digits


def normalize_id_estrangeiro(value: Any) -> str:
    """Normalize foreign document identifier (idEstrangeiro): no spaces, [!-ÿ], 0 or 5..20 chars."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFC", str(value))
    clean = "".join(
        ch for ch in text
        if (0x21 <= ord(ch) <= 0x7E) or (0xA1 <= ord(ch) <= 0xFF and ord(ch) != 0xAD)
    )[:20]
    if clean and len(clean) < 5:
        raise FiscalValidationError(
            f"Identificador de estrangeiro deve ter entre 5 e 20 caracteres (atual: {len(clean)}).",
            field="ID Estrangeiro",
            tag="idEstrangeiro",
        )
    return clean


def format_cpf_cnpj(value: Any) -> str:
    """Format a numeric CPF (11) or numeric/alphanumeric CNPJ (14) for display."""
    clean = only_alnum_upper(value)
    if len(clean) == 14:
        return f"{clean[:2]}.{clean[2:5]}.{clean[5:8]}/{clean[8:12]}-{clean[12:]}"
    if len(clean) == 11:
        return f"{clean[:3]}.{clean[3:6]}.{clean[6:9]}-{clean[9:]}"
    return clean


def format_cep(value: Any) -> str:
    """Format an 8-digit Brazilian postal code as XXXXX-XXX."""
    digits = only_digits(value)
    if len(digits) == 8:
        return f"{digits[:5]}-{digits[5:]}"
    return digits


def quantize_decimal_str(value: Any, decimals: int = 4, min_decimals: int = 0) -> str:
    """Quantize a numeric value to `decimals` places and strip trailing zeros down to `min_decimals`."""
    if value is None:
        dec = Decimal("0")
    elif isinstance(value, Decimal):
        dec = value
    else:
        val_str = str(value).strip().replace(",", ".")
        if not val_str or val_str == "None":
            dec = Decimal("0")
        else:
            try:
                dec = Decimal(val_str)
            except InvalidOperation as exc:
                raise FiscalValidationError(
                    f"Valor numérico inválido: '{value}'.",
                    field="Valor Decimal",
                ) from exc

    if not dec.is_finite():
        raise FiscalValidationError(
            "Valor decimal invalido para tag XML.",
            field="Valor Decimal",
        )

    quantizer = Decimal(1) if decimals <= 0 else Decimal(f"1e-{decimals}")
    quantized = dec.quantize(quantizer, rounding=ROUND_HALF_UP)
    if quantized == 0:
        quantized = Decimal(0)

    if decimals <= 0:
        return f"{quantized:.0f}"

    rendered = f"{quantized:.{decimals}f}"
    int_part, frac_part = rendered.split(".")
    eff_min = max(0, min(min_decimals, decimals))
    frac_trimmed = frac_part.rstrip("0")
    if len(frac_trimmed) < eff_min:
        frac_trimmed = frac_part[:eff_min]
    return f"{int_part}.{frac_trimmed}" if frac_trimmed else int_part


def format_sefaz_datetime(dt: datetime, tz: timezone = TZ_BR) -> str:
    """Format datetime in SEFAZ TDateTimeUTC format preserving the target timezone offset."""
    aware_dt = dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)
    return aware_dt.replace(microsecond=0).isoformat()
