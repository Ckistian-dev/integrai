# SEFAZ XML Sanitization & XSD Validation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eliminate SEFAZ XML schema validation errors (rejections 215, 225, 493, `cvc-pattern-valid`, `cvc-minLength-valid`, `cvc-maxLength-valid`, `facet-valid`) across NF-e, events (CC-e, Cancelamento, Manifestação), and Inutilização via centralized border+pre-XML sanitization and hermetic XSD validation.

**Architecture:** Introduce `backend/app/fiscal/` containing the 28 official `PL_010i` SEFAZ XSD files, a declarative sanitizer/normalizer (`sanitizer.py`), and a two-stage cached `lxml.etree.XMLSchema` validator with Portuguese error translation (`xsd_validator.py`). Wire `NFeService`, Pydantic schemas, `generic.py`, marketplace/import services, `/metadata`, and frontend forms/modals (`fiscalSanitizer.js`) to this single source of truth.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy, PyNFe 0.6.x, `lxml` 6.x, `pytest`; React 18, Vite, Tailwind, `node:test` (`.mjs`).

**Spec:** `docs/superpowers/specs/2026-12-16-sefaz-xml-sanitization-xsd-validation-design.md`

## Global Constraints

- Preserve full legal names, product descriptions, addresses, and `observacoes_nf` in the database; enforce strict `max_length` at API/UI border only on bounded code/doc fields (`cep`, `cidade_ibge`, `ncm`, `cest`, `id_estrangeiro`, `veiculo_placa`, `veiculo_antt`, `email`), while showing soft `xml_max_length` counters on UI and truncating safely at XML generation.
- For Events (`xCorrecao` 15..1000, `xJust` 15..255), **block** with HTTP 400/422 if outside bounds after sanitization (never silently truncate legal justifications/corrections).
- During `emitir_nfe`, **block** with HTTP 400 if non-empty `gtin` (`cEAN`) is not valid (8, 12, 13, 14 digits or `SEM GTIN`) or if non-empty `dest.email` is invalid or > 60 chars.
- Support alphanumeric CNPJ (`[0-9A-Z]{12}[0-9]{2}`, IN RFB 2.229/2025) everywhere.
- Hermetic XSD validation: zero network access during XML validation or tests; all 28 `PL_010i` `.xsd` files live in `backend/app/fiscal/schemas/`.
- Preserve all existing passing tests (`pytest` and `node --test`).

## Review Focus

- NFD combining diacritics pasted from macOS/PDF (`"Jose\u0301"`) must NFC-compose to `"José"` before `[ -ÿ]` filtering rather than stripping `\u0301` into `"Jose"`.
- Newlines/tabs (`"Rua A\r\nSala 2\tCentro"`) must convert to separator (`" "` or `"; "`) **before** control-char stripping so words never concatenate (`"Rua ASala 2"`).
- Event `dhEvento` serialized on UTC Docker hosts must preserve Brasília `-03:00` offset (`TDateTimeUTC`) instead of using PyNFe's server `datetime.now().astimezone()`.
- Truncating text at `max_len` (e.g., 60) must never leave a trailing space or trailing `";"`/`"; "` separator, and must not break `minLength=2` on tags like `xNome`/`xLgr`/`xBairro` without raising a clear validation error.
- Empty/whitespace-only optional tags (e.g., `<xCpl>`, `<fone>` with `< 6` digits, `<email>` empty) must be omitted rather than serialized as empty tags that violate `minLength`/`pattern`.

---

### Task 1: Embed Official SEFAZ `PL_010i` XSD Schemas

**Files:**
- Create: `backend/app/fiscal/__init__.py`
- Create: `backend/app/fiscal/schemas/` (28 `.xsd` files from `nfephp-org/sped-nfe` `schemes/PL_010i`)
- Test: `backend/tests/test_fiscal_xsd_schemas_load.py`

**Interfaces:**
- Produces: `backend/app/fiscal/schemas/*.xsd` (`nfe_v4.00.xsd`, `enviNFe_v4.00.xsd`, `CCe_v1.00.xsd`, `envCCe_v1.00.xsd`, `eventoCancNFe_v1.00.xsd`, `envEventoCancNFe_v1.00.xsd`, `confRecebto_v1.00.xsd`, `envConfRecebto_v1.00.xsd`, `inutNFe_v4.00.xsd`, `envEvento_v1.00.xsd`, `consCad_v2.00.xsd`, `distDFeInt_v1.01.xsd`, `consSitNFe_v4.00.xsd`, `consStatServ_v4.00.xsd` and their 14 transitive includes/base schemas).

- [ ] **Step 1: Write the failing test**

```python
from pathlib import Path
from lxml import etree

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "app" / "fiscal" / "schemas"
ENTRY_SCHEMAS = [
    "nfe_v4.00.xsd",
    "enviNFe_v4.00.xsd",
    "CCe_v1.00.xsd",
    "envCCe_v1.00.xsd",
    "eventoCancNFe_v1.00.xsd",
    "envEventoCancNFe_v1.00.xsd",
    "confRecebto_v1.00.xsd",
    "envConfRecebto_v1.00.xsd",
    "inutNFe_v4.00.xsd",
    "envEvento_v1.00.xsd",
    "consCad_v2.00.xsd",
    "distDFeInt_v1.01.xsd",
    "consSitNFe_v4.00.xsd",
    "consStatServ_v4.00.xsd",
]


def test_all_pl010i_entry_schemas_compile_offline():
    assert SCHEMA_DIR.is_dir()
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    for name in ENTRY_SCHEMAS:
        xsd_path = SCHEMA_DIR / name
        assert xsd_path.is_file(), f"Missing XSD: {name}"
        doc = etree.parse(str(xsd_path), parser)
        schema = etree.XMLSchema(doc)
        assert schema is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_fiscal_xsd_schemas_load.py -v`
Expected: FAIL (`AssertionError: Missing XSD` / `SCHEMA_DIR` does not exist).

- [ ] **Step 3: Create `backend/app/fiscal/__init__.py` and download the 28 `PL_010i` `.xsd` files into `backend/app/fiscal/schemas/`**

Create empty `backend/app/fiscal/__init__.py` and fetch the 28 verified files from `https://raw.githubusercontent.com/nfephp-org/sped-nfe/master/schemes/PL_010i/` (and verify all `xs:include`/`xs:import` `schemaLocation` references resolve locally).

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/test_fiscal_xsd_schemas_load.py -v`
Expected: PASS (1 passed).

- [ ] **Step 5: Commit**

```bash
git add backend/app/fiscal/__init__.py backend/app/fiscal/schemas backend/tests/test_fiscal_xsd_schemas_load.py
git commit -m "feat(fiscal): embed official SEFAZ PL_010i XSD schemas"
```

---

### Task 2: Centralized Fiscal Sanitizer & Domain Normalizers

**Files:**
- Create: `backend/app/fiscal/exceptions.py`
- Create: `backend/app/fiscal/sanitizer.py`
- Test: `backend/tests/test_fiscal_sanitizer.py`

**Interfaces:**
- Produces (`backend/app/fiscal/exceptions.py`):
  - `class FiscalValidationError(ValueError)` with `field: Optional[str]`, `tag: Optional[str]`, `message: str`
  - `class FiscalSchemaValidationError(FiscalValidationError)` with `errors: list[dict[str, Any]]`
- Produces (`backend/app/fiscal/sanitizer.py`):
  - `SEFAZ_FIELD_SPECS: dict[str, SefazFieldSpec]`
  - `sanitize_sefaz_text(value: Any, *, max_len: Optional[int] = None, min_len: Optional[int] = None, newline_sep: str = " ", strip_accents: bool = False, field_label: Optional[str] = None, tag_name: Optional[str] = None, raise_on_length: bool = False) -> str`
  - `sanitize_sefaz_field(value: Any, spec_key: str, *, raise_on_length: Optional[bool] = None) -> str`
  - `strip_accents(value: Any) -> str`
  - `only_digits(value: Any, max_len: Optional[int] = None) -> str`
  - `only_alnum_upper(value: Any, max_len: Optional[int] = None) -> str`
  - `normalize_ie(value: Any, *, strict: bool = False) -> tuple[Optional[str], Optional[int]]`
  - `normalize_gtin(value: Any, *, field_label: str = "GTIN/EAN") -> str`
  - `normalize_email_nfe(value: Any, *, min_len: int = 1, max_len: int = 60, field_label: str = "E-mail") -> Optional[str]`
  - `normalize_placa(value: Any) -> Optional[str]`
  - `normalize_fone(value: Any, *, required: bool = False, field_label: str = "Telefone") -> Optional[str]`
  - `normalize_id_estrangeiro(value: Any) -> str`
  - `format_cpf_cnpj(value: Any) -> str`
  - `format_cep(value: Any) -> str`
  - `quantize_decimal_str(value: Any, decimals: int = 4, min_decimals: int = 0) -> str`
  - `format_sefaz_datetime(dt: datetime, tz: timezone = TZ_BR) -> str`

- [ ] **Step 1: Write the failing tests**

```python
import pytest
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from app.fiscal.exceptions import FiscalValidationError
from app.fiscal.sanitizer import (
    sanitize_sefaz_text,
    sanitize_sefaz_field,
    strip_accents,
    normalize_ie,
    normalize_gtin,
    normalize_email_nfe,
    normalize_placa,
    normalize_fone,
    normalize_id_estrangeiro,
    format_cpf_cnpj,
    quantize_decimal_str,
    format_sefaz_datetime,
)


def test_sanitize_preserves_nfc_accents_and_fixes_nfd_and_whitespace():
    assert sanitize_sefaz_text("  Avenida Luz\r\nSala 2\tCentro  ") == "Avenida Luz Sala 2 Centro"
    assert sanitize_sefaz_text("Jose\u0301\u00a0Silva\u00ad") == "José Silva"
    assert sanitize_sefaz_text("“Teste” – Ok 🚀\x7f\x9f") == '"Teste" - Ok'


def test_sanitize_long_fields_use_semicolon_sep_and_clean_truncation():
    txt = "Linha 1\n\nLinha 2\r\nLinha 3"
    assert sanitize_sefaz_text(txt, newline_sep="; ") == "Linha 1; Linha 2; Linha 3"
    truncated = sanitize_sefaz_text("A" * 58 + " BCDEF", max_len=60)
    assert len(truncated) <= 60
    assert not truncated.endswith(" ")
    truncated_semi = sanitize_sefaz_text("Item A\nItem B", max_len=8, newline_sep="; ")
    assert truncated_semi == "Item A"


def test_sanitize_events_raise_when_outside_bounds():
    with pytest.raises(FiscalValidationError):
        sanitize_sefaz_field(" " * 15, "xCorrecao")
    with pytest.raises(FiscalValidationError):
        sanitize_sefaz_field("A" * 1001, "xCorrecao")
    with pytest.raises(FiscalValidationError):
        sanitize_sefaz_field("curta", "xJust")
    assert len(sanitize_sefaz_field("Corrige\npeso bruto para 12kg", "xCorrecao")) >= 15


def test_gtin_email_ie_placa_fone_id_estrangeiro_rules():
    assert normalize_gtin(None) == "SEM GTIN"
    assert normalize_gtin("") == "SEM GTIN"
    assert normalize_gtin("sem gtin") == "SEM GTIN"
    assert normalize_gtin("7891234567895") == "7891234567895"
    with pytest.raises(FiscalValidationError):
        normalize_gtin("12345")

    assert normalize_email_nfe("  ") is None
    assert normalize_email_nfe("User@Empresa.COM.br ") == "User@Empresa.COM.br"
    with pytest.raises(FiscalValidationError):
        normalize_email_nfe("email-invalido")
    with pytest.raises(FiscalValidationError):
        normalize_email_nfe("a@b.com; c@d.com")

    assert normalize_ie("isento") == (None, 2)
    assert normalize_ie("NAO INFORMADO") == (None, 9)
    assert normalize_ie("909.876.54-32") == ("9098765432", 1)

    assert normalize_placa("abc-1d23") == "ABC1D23"
    with pytest.raises(FiscalValidationError):
        normalize_placa("1234")

    assert normalize_fone("(41) 3333-4444") == "4133334444"
    assert normalize_fone("123") is None
    assert normalize_id_estrangeiro(" CN 9988 ") == "CN9988"
    with pytest.raises(FiscalValidationError):
        normalize_id_estrangeiro("AB12")


def test_decimal_datetime_and_cpf_cnpj_helpers():
    assert quantize_decimal_str(Decimal("10.123456"), decimals=4) == "10.1235"
    assert quantize_decimal_str(Decimal("10.0000"), decimals=4) == "10"
    assert format_cpf_cnpj("12345678000195") == "12.345.678/0001-95"
    dt = datetime(2026, 12, 16, 15, 0, 0, tzinfo=timezone.utc)
    assert format_sefaz_datetime(dt) == "2026-12-16T12:00:00-03:00"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_fiscal_sanitizer.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'app.fiscal.exceptions'`).

- [ ] **Step 3: Implement `backend/app/fiscal/exceptions.py` and `backend/app/fiscal/sanitizer.py`**

Implement `FiscalValidationError` and `FiscalSchemaValidationError` in `exceptions.py`, and implement `SEFAZ_FIELD_SPECS` (covering all mapped XSD fields from Spec §3) and every normalizer in `sanitizer.py` ensuring:
1. `unicodedata.normalize("NFC", ...)` runs first.
2. Typographic replacements + `\xa0` -> `" "` + newline/tab -> `newline_sep` run **before** `[ -ÿ]` character filtering (`0x20..0x7E` and `0xA1..0xFF`).
3. Whitespace collapse + `.strip()`, clean `";"` collapse when `newline_sep == "; "`, safe truncation stripping trailing spaces and dangling `";"`.
4. `raise_on_length=True` for `xCorrecao` (`15..1000`), `xJust` (`15..255`), `xJustContingencia` (`15..256`), `idEstrangeiro` (`0` or `5..20`), `xNome`/`xLgr`/`xBairro`/`xMun`/`xContato` (`min_len=2` validation when non-empty).

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/test_fiscal_sanitizer.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/fiscal/exceptions.py backend/app/fiscal/sanitizer.py backend/tests/test_fiscal_sanitizer.py
git commit -m "feat(fiscal): add centralized SEFAZ text sanitizer and domain normalizers"
```

---

### Task 3: Preventive XSD Validator & Friendly PT-BR Error Translator

**Files:**
- Create: `backend/app/fiscal/xsd_validator.py`
- Test: `backend/tests/test_fiscal_xsd_validator.py`

**Interfaces:**
- Consumes: `backend/app/fiscal/schemas/*.xsd`, `FiscalSchemaValidationError`
- Produces:
  - `validate_pre_sign(xml_elem: etree._Element, doc_type: Literal["nfe", "enviNFe", "cce", "cancelamento", "manifestacao", "inutilizacao"]) -> None`
  - `validate_signed(xml_elem: etree._Element, doc_type: Literal["nfe", "enviNFe", "cce", "cancelamento", "manifestacao", "inutilizacao"]) -> None`
  - `format_xsd_errors(error_log: Iterable[Any]) -> tuple[str, list[dict[str, Any]]]`

- [ ] **Step 1: Write the failing tests**

Test:
1. Valid `<NFe>` (without `<ds:Signature>`) passes `validate_pre_sign(root, "nfe")` and does NOT mutate `root` (no stub `<Signature>` left on `root`).
2. Unsigned `<NFe>` fails `validate_signed(root, "nfe")` with `FiscalSchemaValidationError` mentioning missing signature.
3. `<NFe>` with leading space in `<xNome>` (`" CLIENTE"`), invalid `<NCM>` (`"123"`), or `<xProd>` > 120 chars raises `FiscalSchemaValidationError` with friendly Portuguese label (`"Razão Social / Nome (xNome)"`, `"NCM"`, `"Descrição do Produto (xProd)"`).
4. `CCe` (`<evento>` with `<xCorrecao>` < 15 chars), `cancelamento` (`<xJust>` < 15 chars), `manifestacao` (`210210`), and `inutilizacao` (`<inutNFe>`) validate cleanly when valid and return friendly tag errors when invalid.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_fiscal_xsd_validator.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `backend/app/fiscal/xsd_validator.py`**

Implement thread-safe cached `etree.XMLSchema` loading (`XMLParser(resolve_entities=False, no_network=True)`), deep-copy stub `<ds:Signature xmlns="http://www.w3.org/2000/09/xmldsig#">` insertion ONLY in `validate_pre_sign`, strict real `<ds:Signature>` requirement in `validate_signed`, and `TAG_LABELS_PT` + regex error translation (`cvc-pattern-valid`, `cvc-minLength-valid`, `cvc-maxLength-valid`, `cvc-enumeration-valid`, `cvc-complex-type`).

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/test_fiscal_xsd_validator.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/fiscal/xsd_validator.py backend/tests/test_fiscal_xsd_validator.py
git commit -m "feat(fiscal): add preventive XSD validator with PT-BR error translation"
```

---

### Task 4: Wire `NFeService` (NF-e, CC-e, Cancelamento, Manifestação, Inutilização, XXE) & Integration Tests

**Files:**
- Modify: `backend/app/core/service/nfe_service.py`
- Modify (only if existing mocked stubs fail real `validate_pre_sign`/`validate_signed`): `backend/tests/test_nfe_duplicidade_539.py`, `backend/tests/test_nfe_dest_razao_social_60.py`, `backend/tests/test_nfe_importacao_xml.py`, `backend/tests/test_importacao_no_auto_ipi.py`
- Create: `backend/tests/test_nfe_schema_integration.py`

**Interfaces:**
- Consumes: `app.fiscal.sanitizer.*`, `app.fiscal.xsd_validator.*`, `app.fiscal.exceptions.*`, `app.core.security_guard.safe_xml_fromstring`
- Preserves existing `NFeService` method signatures and return structures.

- [ ] **Step 1: Write failing integration tests in `backend/tests/test_nfe_schema_integration.py`**

Cover:
1. `emitir_nfe` with dirty strings (leading/trailing spaces, `\r\n` from Word, `\xa0` NBSP, emojis, NFD accents, >60 `xNome`/`xLgr`/`xBairro`/`xMun`, >120 `xProd`, >5000 `infCpl`, >4-decimal `quantidade`) -> emits XSD-valid `<NFe>` passing `nfe_v4.00.xsd`!
2. `emitir_nfe` with invalid `produto_db.gtin = "12345"` or invalid `cli_db.email = "invalido"` -> raises `HTTPException(status_code=400)` with clear message before signing/SEFAZ!
3. `corrigir_nfe` (CC-e): `" " * 15` raises HTTP 400; `"Corrige\nCFOP\tem item 1"` sanitizes to `"; "` separator, fixes `dhEvento` offset to `-03:00` even when `tz` mocked, validates against `CCe_v1.00.xsd`.
4. `cancelar_nfe`: `" " * 20` raises HTTP 400; valid `justificativa` with `\n`/smart quotes sanitizes and validates against `eventoCancNFe_v1.00.xsd`.
5. `manifestar_ciencia`: missing `nota` raises HTTP 404; non-135/136 SEFAZ response raises HTTP 400 without marking `"Ciencia Realizada"`; valid flow validates against `confRecebto_v1.00.xsd`.
6. `inutilizar_numeracao`: validates preview `<inutNFe>` against `inutNFe_v4.00.xsd`, rejects control-char/short `justificativa` after sanitization, and supports alphanumeric CNPJ via SOAP direct path while preserving numeric CNPJ `ComunicacaoSefaz.inutilizacao`.

- [ ] **Step 2: Run new tests to verify they fail**

Run: `cd backend && python -m pytest tests/test_nfe_schema_integration.py -v`
Expected: FAIL.

- [ ] **Step 3: Refactor `backend/app/core/service/nfe_service.py`**

Apply:
- Delegate `_limpar_formatacao` / `_limpar_texto` / `_to_decimal` / `format_doc` to `app.fiscal.sanitizer`.
- Apply `SEFAZ_FIELD_SPECS` bounds to Emitente, Cliente (national & `EX`), Transportadora, Veículo, Volumes, `natOp`, `infCpl`, Produtos (`cProd`, `xProd`, `cEAN`/`cEANTrib` strict via `normalize_gtin`, `uCom`/`uTrib`, `qCom`/`qTrib` quantized <= 4 decimals, `infAdProd`), `DI`/`adi`, `infRespTec` (`xContato`, `email`, `fone`), and `dest.email` (strict via `normalize_email_nfe`).
- Restore alphanumeric `<CNPJ>` in `lxml` tree if PyNFe's `so_numeros` stripped letters.
- Run `validate_pre_sign(root, "nfe")` before `AssinaturaA1.assinar` and `validate_signed(root_enviar, "nfe")` before `ComunicacaoSefaz.autorizacao`, logging `NfeErrorCode.SCHEMA_VALIDATION` and returning HTTP 400 on `FiscalValidationError`.
- Fix `cancelar_nfe`, `corrigir_nfe`, `manifestar_ciencia` (`dhEvento` `-03:00` override after `serializar_evento`, sanitization, `validate_pre_sign`/`validate_signed`, `manifestar_ciencia` response check).
- Fix `inutilizar_numeracao` (sanitize `justificativa`, preview `<inutNFe>` `validate_pre_sign`, alphanumeric CNPJ path).
- Fix `importar_nfe_compra` (sanitize `nome_fornecedor`, `cep_val`, address/IE when auto-creating `Cadastro` via `app.fiscal.sanitizer`).
- Replace all 11 raw `etree.fromstring(...)` calls in `nfe_service.py` with `safe_xml_fromstring(...)`.
- Ensure existing tests (`test_nfe_duplicidade_539.py`, etc.) update mocked `AssinaturaA1` / `validate_signed` cleanly where they intentionally stubbed bare XML.

- [ ] **Step 4: Run integration tests and full backend `pytest` suite**

Run: `cd backend && python -m pytest -q`
Expected: All tests PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/core/service/nfe_service.py backend/tests/
git commit -m "feat(nfe): integrate centralized sanitization and preventive XSD validation"
```

---

### Task 5: Border Consolidation (Pydantic Schemas, Endpoints, CRUD & Integration Services)

**Files:**
- Modify: `backend/app/core/db/schemas.py`
- Modify: `backend/app/api/v1/endpoints/nfe.py`
- Modify: `backend/app/api/v1/endpoints/generic.py`
- Modify: `backend/app/core/service/magento_service.py`, `meli_service.py`, `shopee_service.py`, `tiktok_service.py`, `importacao_service.py`
- Modify: `backend/app/api/v1/endpoints/intelipost.py`
- Test: `backend/tests/test_fiscal_api_border.py`

**Interfaces:**
- Produces in `schemas.py`: `FiscalBaseModel` (with `str_strip_whitespace=True` + fiscal text cleaning), `FieldMetadata` fields `max_length: Optional[int] = None`, `xml_max_length: Optional[int] = None`, `fiscal_sanitize: Optional[bool] = None`, and `EmpresaCreate`/`EmpresaUpdate` CNPJ+CEP check-digit validation.

- [ ] **Step 1: Write failing border tests in `backend/tests/test_fiscal_api_border.py`**

Test:
1. `POST /api/v1/nfe/cancelar/{id}` and `POST /api/v1/nfe/corrigir/{id}` reject `" " * 15` and >maxLength (255 / 1000) with 422/400, and sanitize newlines/NBSP/emojis before reaching `NFeService`.
2. `EmpresaCreate` / `EmpresaUpdate` reject invalid CNPJ check-digit or invalid CEP while accepting valid alphanumeric CNPJ and partial `EmpresaUpdate(nfe_serie=3)` (`test_nfe_inutilizacao_model.py` keeps passing).
3. `CadastroCreate` / `POST /generic/cadastros` preserves >60-char `nome_razao` while stripping leading/trailing/control chars and normalizing CPF/CNPJ duplicate lookup via `find_cadastro_by_cpf_cnpj`.
4. `CancelarNFeRequest`, `CorrigirNFeRequest`, `InutilizarNFeRequest`, `*Update` schemas strip whitespace automatically.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_fiscal_api_border.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement border consolidation**

- Update `schemas.py`: add `FiscalBaseModel`, apply `str_strip_whitespace=True` and fiscal string cleaning to `*Update` schemas, add `EmpresaCreate`/`EmpresaUpdate` CNPJ+CEP validation, extend `FieldMetadata`.
- Update `nfe.py`: `CancelarNFeRequest`, `CorrigirNFeRequest`, `InutilizarNFeRequest` validate sanitized lengths (15..255, 15..1000, 15..255).
- Update `generic.py`: sanitize strings on both `create_item` and `update_item`, consolidate CPF/CNPJ validation via `app.utils.validators` + `find_cadastro_by_cpf_cnpj`.
- Consolidate duplicate `unicodedata` / `strip_accents` / IE normalization in `magento_service.py`, `meli_service.py`, `shopee_service.py`, `tiktok_service.py`, `importacao_service.py`, `intelipost.py` onto `app.fiscal.sanitizer`.

- [ ] **Step 4: Run border tests and full `pytest` suite**

Run: `cd backend && python -m pytest -q`
Expected: All tests PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/core/db/schemas.py backend/app/api/v1/endpoints/nfe.py backend/app/api/v1/endpoints/generic.py backend/app/api/v1/endpoints/intelipost.py backend/app/core/service/ backend/tests/test_fiscal_api_border.py
git commit -m "refactor(api): consolidate fiscal sanitization and validation at API border"
```

---

### Task 6: Expose `max_length`, `xml_max_length`, and `fiscal_sanitize` in `/metadata`

**Files:**
- Modify: `backend/app/api/v1/endpoints/metadata.py`
- Test: `backend/tests/test_fiscal_metadata.py`

**Interfaces:**
- Produces: `GET /api/v1/metadata/{model_name}` returns `max_length` for bounded code/doc fields (`cep`: 9, `cidade_ibge`: 7, `ncm`: 10, `cest`: 9, `id_estrangeiro`: 20, `email`: 60, `veiculo_placa`: 8, `veiculo_antt`: 20) and `xml_max_length` + `fiscal_sanitize=True` for truncated-in-XML text fields (`nome_razao`: 60, `razao`: 60, `fantasia`: 60, `descricao`: 120, `logradouro`/`endereco_logradouro`: 60, `bairro`/`endereco_bairro`: 60, `cidade`/`endereco_cidade`: 60, `numero`/`endereco_numero`: 60, `complemento`/`endereco_complemento`: 60, `observacoes_nf`: 5000).

- [ ] **Step 1: Write failing test in `backend/tests/test_fiscal_metadata.py`**

Assert `get_model_metadata("cadastros")`, `get_model_metadata("produtos")`, `get_model_metadata("empresas")`, `get_model_metadata("pedidos")` expose expected `max_length`, `xml_max_length`, and `fiscal_sanitize`.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_fiscal_metadata.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `FISCAL_METADATA_MAP` in `backend/app/api/v1/endpoints/metadata.py`**

Populate `max_length`, `xml_max_length`, and `fiscal_sanitize` on `FieldMetadata`.

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/test_fiscal_metadata.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/api/v1/endpoints/metadata.py backend/tests/test_fiscal_metadata.py
git commit -m "feat(metadata): expose fiscal max_length and xml_max_length hints"
```

---

### Task 7: Frontend `fiscalSanitizer.js` Utility + Unit Tests

**Files:**
- Create: `frontend/src/utils/fiscalSanitizer.js`
- Create: `frontend/src/utils/fiscalSanitizer.test.mjs`

**Interfaces:**
- Produces:
  - `SEFAZ_FIELD_LIMITS`
  - `sanitizeSefazText(value, { maxLength = null, newlineSeparator = ' ', uppercase = false } = {})`
  - `validateSefazEventText(value, { minLength = 15, maxLength, label, newlineSeparator = ' ' })`

- [ ] **Step 1: Write failing tests in `frontend/src/utils/fiscalSanitizer.test.mjs`**

Test leading/trailing spaces, Word/PDF `\r\n`/`\t` conversion (`" "` vs `"; "`), `\xa0`, smart quotes/dashes, NFD combining accents, emojis, C1 control chars, 15 spaces rejection, CC-e `15..1000`, Cancelamento/Inutilização `15..255`.

- [ ] **Step 2: Run test to verify it fails**

Run: `node --test frontend/src/utils/fiscalSanitizer.test.mjs`
Expected: FAIL (module not found).

- [ ] **Step 3: Implement `frontend/src/utils/fiscalSanitizer.js`**

- [ ] **Step 4: Run test to verify it passes**

Run: `node --test frontend/src/utils/fiscalSanitizer.test.mjs`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/utils/fiscalSanitizer.js frontend/src/utils/fiscalSanitizer.test.mjs
git commit -m "feat(frontend): add SEFAZ fiscal sanitizer utility and tests"
```

---

### Task 8: Wire Frontend Forms & Fiscal Modals (`GenericForm`, `InputFields`, `GenericList`, `ImportacaoWizard`)

**Files:**
- Modify: `frontend/src/components/ui/InputFields.jsx`
- Modify: `frontend/src/pages/GenericForm.jsx`
- Modify: `frontend/src/pages/GenericList.jsx`
- Modify: `frontend/src/pages/importacoes/ImportacaoWizard.jsx`
- Modify: `frontend/src/pages/importacoes/steps/Step1OrigemCapa.jsx`, `Step2AduanaDespesas.jsx`, `Step3AdicoesItens.jsx`
- Modify: `frontend/src/components/ui/ModalImportacaoDfe.jsx`

**Interfaces:**
- Consumes: `sanitizeSefazText`, `validateSefazEventText`, `SEFAZ_FIELD_LIMITS` from `frontend/src/utils/fiscalSanitizer.js`, plus `field.max_length`, `field.xml_max_length`, `field.fiscal_sanitize` from `/metadata`.

- [ ] **Step 1: Update `InputFields.jsx` (`TextInput` & `TextAreaInput`)**

Apply `maxLength={field.max_length || undefined}` and render a non-blocking amber counter badge when `field.xml_max_length` is present and `String(value || '').length > field.xml_max_length` (informing XML truncation limit without blocking input).

- [ ] **Step 2: Update `GenericForm.jsx`**

Sanitize fiscal string fields in `payload` before `POST`/`PUT` (without truncating unbounded DB fields), and parse FastAPI `422` `detail` lists into readable field errors/`toast.error`.

- [ ] **Step 3: Update `GenericList.jsx` Cancelamento & CC-e modals**

Apply `sanitizeSefazText` & `validateSefazEventText` (`.trim()` + control/newline cleaning, `minLength=15`, `maxLength=255` for Cancelamento and `1000` for CC-e, live character counter in both textareas).

- [ ] **Step 4: Update `ImportacaoWizard.jsx`, `Step1..3`, and `ModalImportacaoDfe.jsx`**

Sanitize/trim strings in `sanitizePayload` (`ImportacaoWizard.jsx`), add `maxLength` and CNPJ validation/sanitization on `numero_di` (15), `local_desembaraco` (60), `codigo_exportador` (60), `codigo_fabricante` (60), `cnpj_terceiro` (18), and sanitize `sku`/`descricao` in `ModalImportacaoDfe.jsx` before `POST /generic/produtos`.

- [ ] **Step 5: Verify full backend + frontend tests & build**

Run:
- `cd backend && python -m pytest -q`
- `node --test frontend/src/utils/*.test.mjs`
- `cd frontend && npm run lint && npm run build`
Expected: All pass with 0 errors.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/
git commit -m "feat(frontend): enforce fiscal sanitization, counters, and limits in forms and modals"
```
