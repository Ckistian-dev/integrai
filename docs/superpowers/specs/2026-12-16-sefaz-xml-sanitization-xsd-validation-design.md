# Design Spec: Sanitização Fiscal Centralizada e Validação Preventiva XSD SEFAZ

**Data:** 2026-12-16
**Status:** Spec consolidada pós-Builder Check (pronta para apresentação e planejamento)
**Escopo:** Backend (`backend/app/fiscal/`, `NFeService`, schemas Pydantic, endpoints, serviços de integração/importação, `/metadata`) e Frontend (`GenericForm`, `FormRenderer`, `InputFields`, modais fiscais e utilitários).

---

## 1. Contexto e Diagnóstico do Estado Atual

A auditoria na codebase revelou as seguintes causas-raiz para rejeições de Schema XML na SEFAZ (215, 225, 493, `cvc-pattern-valid`, `cvc-minLength-valid`, `cvc-maxLength-valid`, `facet-valid`):

1. **Ausência total de XSDs locais e de validação prévia:** Não há nenhum `.xsd` no repositório nem no `pynfe` instalado (`pynfe/processamento/validacao.py` referencia pasta inexistente no wheel e não é importado). Erros de schema só são vistos após rejeição da SEFAZ via `debug_xml_erro_schema()` (`nfe_service.py:58-116`).
2. **Bug de ordem e lacunas em `NFeService._limpar_texto` (`nfe_service.py:289-310`):**
   - Filtra `"\x20" <= c <= "\xff"` **antes** de `re.sub(r'\s+', ' ', ...)`, fazendo com que `\n`, `\r` e `\t` sejam apagados sem espaço (ex.: `"Linha 1\nLinha 2"` vira `"Linha 1Linha 2"`).
   - Mantém caracteres de controle C1 (`\x7f-\x9f`), soft-hyphen (`\xad`) e NBSP (`\xa0`) que causam falhas de parser/schema.
   - Não aplica `unicodedata.normalize("NFC", ...)` antes da filtragem — acentos NFD colados do macOS/PDF (`e\u0301`) perdem o diacrítico em vez de compor (`é`).
   - Aplicação parcial em `emitir_nfe`: faltam `max_len` em `emp_razao_clean`, `emp_fantasia_clean`, `emp_logradouro_clean`, `emp_numero_clean`, `emp_bairro_clean`, `emp_municipio_clean`, `logradouro_clean`, `numero_clean`, `bairro_clean`, `municipio_clean`, `email`, `observacoes_nf` (`infCpl`), `produto_db.sku` (`cProd`), `produto_db.descricao` (`xProd`), `inf_prod_final` (`infAdProd`), além de zero sanitização em `volumes_especie`/`marca`/`numeracao`, `infRespTec` e `cEAN`/`cEANTrib`.
3. **Eventos e Inutilização sem sanitização ou validação de schema:**
   - `cancelar_nfe` (`nfe_service.py:4299-4436`) e `corrigir_nfe` (`4438-4575`) repassam `justificativa` e `texto_correcao` crus ao PyNFe (`serializar_evento` não sanitiza nem valida `minLength=15` ou `maxLength` 255/1000).
   - `pynfe/processamento/serializacao.py:1832` calcula `tz = datetime.now().astimezone().strftime("%z")`, ignorando o fuso do objeto `data_emissao` (risco de horário inválido se o servidor estiver em UTC e `data_emissao` em `-03:00`).
   - `inutilizar_numeracao` (`nfe_service.py:6391-6685`) usa `re.sub(r"\D", "", ...)` no CNPJ (quebraria CNPJ alfanumérico) e passa `justificativa` crua para `ComunicacaoSefaz.inutilizacao`.
   - `manifestar_ciencia` (`nfe_service.py:5758-5797`) não inspeciona o retorno da SEFAZ nem verifica `nota is None`.
4. **Duplicação e inconsistências na borda (API/Schemas/Serviços) e Frontend:**
   - `unicodedata` (`NFD`/`NFKD`), validações de CPF/CNPJ (`validators.py`, `models.py`, `schemas.py`, `generic.py`), limpeza de IE e formatação de documento/CEP estão duplicados em múltiplos arquivos.
   - Schemas `*Update` e `CancelarNFeRequest`/`CorrigirNFeRequest`/`InutilizarNFeRequest` herdam direto de `pydantic.BaseModel` sem `str_strip_whitespace=True`.
   - `/metadata/{model_name}` não envia `max_length`; `GenericForm`/`FormRenderer`/`InputFields` não aplicam `maxLength` nem sanitização/trim; modais de Cancelamento e CC-e em `GenericList.jsx` validam `length < 15` **sem `.trim()`** e sem `maxLength` (255 / 1000).
5. **Parsers XML sem proteção anti-XXE:** `nfe_service.py` ainda chama `etree.fromstring` diretamente em 11 pontos em vez de `security_guard.safe_xml_fromstring`.

---

## 2. Objetivos, Não-Objetivos e Restrições

### Objetivos
- Centralizar toda sanitização, normalização e validação de tipos fiscais da SEFAZ em um único módulo backend (`app/fiscal/`) e espelhar limites/sanitização no frontend (`frontend/src/utils/fiscalSanitizer.js`).
- Embutir o pacote oficial de XSDs da SEFAZ (`PL_010i`, compatível com NF-e 4.00 + `IBSCBS` + `DFeReferenciado` + Eventos + Inutilização) em `backend/app/fiscal/schemas/`.
- Validar todo XML (NF-e, NFC-e quando aplicável, CC-e, Cancelamento, Manifestação, Inutilização) contra o XSD oficial antes de assinar e antes de transmitir à SEFAZ, retornando erro HTTP 400/422 legível em português indicando exatamente qual campo/tag falhou.
- Consolidar helpers duplicados de sanitização, formatação de CPF/CNPJ/CEP/IE e parsing seguro anti-XXE.

### Não-Objetivos (fora de escopo)
- Reescrever o cálculo tributário (`_encontrar_regra_tributaria`, DIFAL, IBS/CBS) ou alterar regras de negócio de emissão.
- Implementar emissão completa de NFC-e modelo 65 se ela ainda não existir (porém o validador/sanitizador suportará `mod=55` e `mod=65`, e o fluxo de inutilização já suporta ambos).
- Alterar colunas no banco de dados via Alembic migrations nesta entrega (sanitização ocorrerá na camada de aplicação/schemas/serviços/XML).

### Restrições
- Não quebrar contratos JSON existentes nem os testes já existentes em `backend/tests/` e `frontend/src/utils/*.test.mjs`.
- Suportar CNPJ alfanumérico (IN RFB 2.229/2025, `TCnpj`: `[0-9A-Z]{12}[0-9]{2}`).

---

## 3. Catálogo de Regras XSD SEFAZ (`PL_010i`) Mapeadas

Extraído diretamente de `PL_010i` (`tiposBasico_v4.00.xsd`, `leiauteNFe_v4.00.xsd`, `leiauteCCe_v1.00.xsd`, `leiauteEventoCancNFe_v1.00.xsd`, `leiauteConfRecebto_v1.00.xsd`, `leiauteInutNFe_v4.00.xsd`):

| Grupo / Tag | Tipo / Regra XSD | Limites & Padrão | Comportamento do Sistema |
|---|---|---|---|
| `TString` geral | `whiteSpace=preserve` | `[!-ÿ]{1}[ -ÿ]{0,}[!-ÿ]{1}\|[!-ÿ]{1}` | NFC -> normaliza pontuação tipográfica -> `\r\n/\n/\t` viram `" "` (ou `"; "` em campos longos) -> remove fora de `[\x20-\x7e\xa1-\xff]` -> colapsa espaços -> `.strip()` |
| `xNome`, `xLgr`, `xBairro`, `xMun` (emit/dest/transp), `xContato` | `TString` | `minLength=2`, `maxLength=60` | Sanitiza com espaço; trunca em 60 (`.strip()`); valida `len >= 2` |
| `xFant`, `nro`, `xCpl`, `xPais`, `natOp`, `cProd`, `esp`, `marca`, `nVol`, `nLacre`, `nFat`, `nDup`, `xLocDesemb`, `cExportador`, `cFabricante` | `TString` | `minLength=1`, `maxLength=60` (exceto `nDI`: 1..15; `nDraw`/`verProc`/`RNTC`: 1..20; `IM`: 1..15; `uCom`/`uTrib`: 1..6) | Sanitiza com espaço; trunca no `maxLength` da tag (`.strip()`) |
| `xProd` | `TString` | `minLength=1`, `maxLength=120` | Sanitiza com espaço; trunca em 120 (`.strip()`) |
| `infAdProd` | `TString` | `minLength=1`, `maxLength=500` | Sanitiza; trunca em 500 |
| `infAdFisco` | `TString` | `minLength=1`, `maxLength=2000` | Sanitiza com separador `"; "` para quebras de linha; trunca em 2000 |
| `infCpl` | `TString` | `minLength=1`, `maxLength=5000` | Sanitiza com separador `"; "` para quebras de linha; trunca em 5000 |
| `email` (`dest` / `infRespTec`) | `TString` | `1..60` (`dest`) / `6..60` (`infRespTec`) + formato email válido | Sanitiza; se `email` preenchido em `dest` for inválido ou > 60 chars, **bloqueia** emissão (HTTP 400 com campo/valor); em `infRespTec` garante `6..60` e formato válido; se vazio em `dest`, omite `<email>` |
| `idEstrangeiro` | `xs:string` | `([!-ÿ]{0}\|[!-ÿ]{5,20})?` (sem espaços!) | Remove espaços e chars fora de `[!-ÿ]`; se `< 5` chars quando preenchido, bloqueia com erro claro |
| `xCorrecao` (CC-e `110110`) | `xs:string` | `minLength=15`, `maxLength=1000`, `[!-ÿ]{1}[ -ÿ]{0,}[!-ÿ]{1}\|[!-ÿ]{1}` | Sanitiza com separador `"; "` para quebras de linha; **bloqueia** (HTTP 400/422) se `< 15` ou `> 1000` após sanitização |
| `xJust` (Cancelamento `110111`, Inutilização, Manifestação `210240`) | `TJust` | `minLength=15`, `maxLength=255` (contingência `ide`: `15..256`) | Sanitiza com espaço; **bloqueia** (HTTP 400/422) se `< 15` ou `> 255` após sanitização |
| `nSeqEvento` / `tpEvento` | `xs:string` | `nSeqEvento`: `1..20` (CC-e/Canc) ou `1..99` (Conf); `tpEvento`: `[0-9]{6}` | Validado na montagem e no XSD |
| `CNPJ` / `CPF` | `TCnpj` / `TCpf` | `[0-9A-Z]{12}[0-9]{2}` / `[0-9]{11}` | Remove não-alfanuméricos + upper; valida DV via `validators.py` |
| `IE` / `IEST` | `TIe` / `TIeDest` / `TIeST` | `ISENTO\|[0-9]{2,14}` ou `[0-9]{2,14}` | Remove não-alfanuméricos; normaliza `"ISENTO"`/`"ISENTA"` -> `ISENTO`; rejeita texto inválido |
| `CEP` / `cMun` / `CNAE` / `CEST` | `xs:string` | `CEP`: `[0-9]{8}`; `cMun`/`CNAE`/`CEST`: `[0-9]{7}` | Extrai dígitos e valida comprimento exato |
| `NCM` / `CFOP` | `xs:string` | `NCM`: `[0-9]{2}\|[0-9]{8}`; `CFOP`: `[1,2,3,5,6,7][0-9]{3}` | Extrai dígitos e valida padrão |
| `cEAN` / `cEANTrib` | `xs:string` | `SEM GTIN\|[0-9]{0}\|[0-9]{8}\|[0-9]{12,14}` | Se vazio (`None`/`""`/`"SEM GTIN"`) -> `"SEM GTIN"`; se preenchido e válido (8, 12, 13 ou 14 dígitos) mantém dígitos; se preenchido e inválido (ex.: `"12345"`, `"NAO TEM"`), **bloqueia** emissão (HTTP 400 informando produto/SKU e GTIN inválido) |
| `fone` | `xs:string` | `[0-9]{6,14}` | Extrai dígitos; se `< 6` ou `> 14` dígitos em campo opcional, omite `<fone>` (em `infRespTec` valida `6..14`) |
| `placa` | `TPlaca` | `[A-Z]{2,3}[0-9]{4}\|[A-Z]{3,4}[0-9]{3}\|[A-Z0-9]{7}` | Remove traços/espaços, upper; valida padrão |
| `TDateTimeUTC` (`dhEmi`, `dhSaiEnt`, `dhEvento`) | `TDateTimeUTC` | `YYYY-MM-DDThh:mm:ss(-03:00\|+00:00\|...)` | Formata usando o offset real da `datetime` (TZ_BR `-03:00` por padrão), nunca `datetime.now().astimezone()` do SO |

---

## 4. Arquitetura da Solução

### 4.1 Pacote Fiscal Backend (`backend/app/fiscal/`)
Criar um pacote dedicado e desacoplado de banco de dados para normalização, schemas e validação XML:

1. **`backend/app/fiscal/schemas/`** *(Decisão de Arquitetura)*:
   - Embutir os **28 arquivos XSD oficiais da SEFAZ (`PL_010i`)** obtidos do pacote público `nfephp-org/sped-nfe` (`schemes/PL_010i`, compatível com `IBSCBS` e `DFeReferenciado`): `nfe_v4.00.xsd`, `enviNFe_v4.00.xsd`, `leiauteNFe_v4.00.xsd`, `tiposBasico_v4.00.xsd`, `DFeTiposBasicos_v1.00.xsd`, `tiposBasico_v1.03.xsd`, `xmldsig-core-schema_v1.01.xsd`, `CCe_v1.00.xsd`, `envCCe_v1.00.xsd`, `leiauteCCe_v1.00.xsd`, `eventoCancNFe_v1.00.xsd`, `envEventoCancNFe_v1.00.xsd`, `leiauteEventoCancNFe_v1.00.xsd`, `confRecebto_v1.00.xsd`, `envConfRecebto_v1.00.xsd`, `leiauteConfRecebto_v1.00.xsd`, `inutNFe_v4.00.xsd`, `leiauteInutNFe_v4.00.xsd`, `envEvento_v1.00.xsd`, `leiauteEvento_v1.00.xsd`, `consCad_v2.00.xsd`, `leiauteConsultaCadastro_v2.00.xsd`, `distDFeInt_v1.01.xsd`, `tiposDistDFe_v1.01.xsd`, `consSitNFe_v4.00.xsd`, `leiauteConsSitNFe_v4.00.xsd`, `consStatServ_v4.00.xsd`, `leiauteConsStatServ_v4.00.xsd`.
   - Resolver `xs:include`/`xs:import` exclusivamente no diretório local (sem acesso de rede em runtime ou testes).

2. **`backend/app/fiscal/sanitizer.py`**:
   - **Catálogo `SEFAZ_FIELD_SPECS`**: dicionário declarativo mapeando cada campo/tag para `{min_len, max_len, newline_sep, strip_accents, pattern, label_pt}`.
   - **`sanitize_sefaz_text(value, *, max_len=None, min_len=None, newline_sep=" ", strip_accents=False, allow_empty=True, field_label=None, raise_on_length=False) -> str`**:
     1. Trata `None` -> `""`.
     2. `unicodedata.normalize("NFC", str(value))` para preservar acentos compostos (ex.: `e\u0301` -> `é`).
     3. Substitui pontuações tipográficas comuns (`–`, `—`, `−` -> `-`; `“`, `”` -> `"`; `‘`, `’` -> `'`; `•` -> `-`; `º`/`ª` mantidos pois estão em `\xba`/`\xaa`; `\xa0` NBSP -> `" "`).
     4. Substitui `\r\n`, `\r`, `\n`, `\t`, `\v`, `\f` por `newline_sep` (`" "` ou `"; "`).
     5. Remove caracteres fora da faixa válida SEFAZ: mantém apenas `\x20-\x7e` e `\xa1-\xff` (exclui `\x00-\x1f`, `\x7f-\x9f` controles C1, `\xad` soft-hyphen, emojis e símbolos Unicode > `\xff`).
     6. Se `strip_accents=True` (ex.: `natOp` legado ou normalização de comparação): aplica `NFKD` + remove combinings (`Mn`).
     7. Colapsa espaços consecutivos (`re.sub(r' +', ' ', ...)`) e aplica `.strip()`. Se `newline_sep == "; "`, colapsa também `"; ;"` / `";"` repetidos nas pontas.
     8. Valida/aplica `max_len` e `min_len`: se `raise_on_length=True` (para `xCorrecao`, `xJust`) lança `FiscalValidationError` amigável; caso contrário trunca em `max_len` e faz `.strip()` (removendo também separador `;` solto no final se houver).
   - **Helpers específicos consolidados** (substituindo duplicações em `nfe_service.py`, `magento_service.py`, `meli_service.py`, `shopee_service.py`, `tiktok_service.py`, `intelipost.py`, `cadastro_utils.py`):
     - `strip_accents(text: str) -> str`
     - `only_digits(value: str, max_len: int | None = None) -> str`
     - `only_alnum_upper(value: str, max_len: int | None = None) -> str`
     - `normalize_ie(value: str) -> tuple[Optional[str], Optional[int]]` (blacklist unificada `NAOINFORMADO`, `NAOPOSSUI`, `SEMIE`, etc., mais tratamento `ISENTO`/`ISENTA`).
     - `normalize_gtin(value: str) -> str` (retorna `'SEM GTIN'` apenas quando vazio/`None`/`'SEM GTIN'`; se preenchido com valor fora do padrão de 8, 12, 13 ou 14 dígitos, lança `FiscalValidationError`).
     - `normalize_email_nfe(value: str, min_len: int = 1, max_len: int = 60) -> Optional[str]` (retorna `None` quando vazio; se preenchido e inválido ou > `max_len`, lança `FiscalValidationError`).
     - `normalize_placa(value: str) -> Optional[str]`
     - `normalize_fone(value: str) -> Optional[str]` (retorna `None` se `< 6` dígitos para tags opcionais).
     - `format_cpf_cnpj(value: str) -> str` (helper único substituindo `format_doc` duplicado nos 3 geradores de PDF).
     - `sanitize_xml_tree_texts(root)` (passagem defensiva opcional antes da assinatura/validação, respeitando tags de texto sem quebrar assinatura).

3. **`backend/app/fiscal/xsd_validator.py`**:
   - **Cache thread-safe de `etree.XMLSchema`** carregados com `XMLParser(resolve_entities=False, no_network=True)`.
   - **Tipos de documento suportados:** `"nfe"` (`nfe_v4.00.xsd`), `"enviNFe"` (`enviNFe_v4.00.xsd`), `"cce"` (`CCe_v1.00.xsd` / `envCCe_v1.00.xsd`), `"cancelamento"` (`eventoCancNFe_v1.00.xsd` / `envEventoCancNFe_v1.00.xsd`), `"manifestacao"` (`confRecebto_v1.00.xsd` / `envConfRecebto_v1.00.xsd`), `"inutilizacao"` (`inutNFe_v4.00.xsd`).
   - **Validação em duas etapas transparentes:**
     - `validate_pre_sign(xml_elem, doc_type)`: para documentos cuja assinatura `<ds:Signature>` é exigida pelo XSD raiz (`nfe`, `cce`, `cancelamento`, `manifestacao`, `inutilizacao`), injeta em uma **cópia em memória** um `<ds:Signature>` sintético estruturalmente válido apenas para validar 100% da árvore contra o XSD oficial **antes** de assinar com o certificado A1 (assim também funciona em testes unitários sem `.pfx` real!).
     - `validate_signed(xml_elem, doc_type)`: valida o XML **real já assinado** (exigindo `<ds:Signature>` presente em produção — sem bypass) ou o envelope `<enviNFe>` / `<envEvento>` / `<inutNFe>` contra o XSD oficial imediatamente antes de enviar à SEFAZ. *(Decisão de Arquitetura: testes unitários legados que mockam `AssinaturaA1.assinar` retornando XML sem assinatura ou `SerializacaoXML.exportar` com stub mínimo terão seus mocks atualizados ou o `validate_signed` mockado no escopo isolado do teste, mantendo `validate_pre_sign` ativo nos testes que geram XML real.)*
   - **Tradutor amigável de `etree.XMLSchemaError` (`format_xsd_errors`):**
     - Mapeia nomes de tags XSD (`xNome`, `xLgr`, `xCorrecao`, `xJust`, `cEAN`, `NCM`, `CFOP`, `CEP`, `infCpl`, `dhEvento`, etc.) para rótulos humanos em português (ex.: `"Razão Social / Nome (xNome)"`, `"Texto da Carta de Correção (xCorrecao)"`, `"Código de Barras GTIN/EAN (cEAN)"`) e traduz mensagens `cvc-pattern-valid`, `cvc-minLength-valid`, `cvc-maxLength-valid`, `cvc-enumeration-valid`, `cvc-complex-type` (elemento faltante/fora de ordem), incluindo o trecho inválido com truncamento seguro.
     - Lança `FiscalSchemaValidationError` (convertida em `HTTPException(status_code=400/422)` + log estruturado com `NfeErrorCode.SCHEMA_VALIDATION`).

### 4.2 Conexão com `NFeService` e Fluxos de Emissão/Eventos
- `NFeService._limpar_texto` e `_limpar_formatacao` passam a delegar para `app.fiscal.sanitizer`.
- **`emitir_nfe`:**
  - Sanitiza todos os campos de `Emitente`, `Cliente` (nacional e `EX`), `Transportadora`, veículo (`placa`, `UF`, `RNTC`), volumes (`esp`, `marca`, `nVol`), `NotaFiscal` (`natOp`, `infCpl`, `infAdFisco`), produtos (`cProd`, `xProd`, `cEAN`, `cEANTrib`, `NCM`, `CEST`, `CFOP`, `uCom`, `uTrib`, `cBenef`, `infAdProd`), `DI`/`adi`, `infRespTec` com os limites exatos do XSD (`SEFAZ_FIELD_SPECS`).
  - Executa `validate_pre_sign(root, "nfe")` antes de `assinador.assinar(root)` e `validate_signed(root_enviar, "nfe")` + envelope `enviNFe` antes de `con.autorizacao(...)`.
- **`cancelar_nfe`, `corrigir_nfe`, `manifestar_ciencia`:**
  - Sanitizam `justificativa` (`15..255`), `texto_correcao` (`15..1000`, `newline_sep="; "`), `motivo`, `cnpj`.
  - Validam `minLength`/`maxLength` antes de serializar, corrigem a formatação do `dhEvento` com timezone `-03:00` (`TZ_BR`, sobrescrevendo o bug do PyNFe que usa `datetime.now().astimezone()` do servidor!), executam `validate_pre_sign` antes da assinatura e `validate_signed` antes de `con.evento(...)`.
  - Em `manifestar_ciencia`, validam `nota` existente (`404`) e verificam o retorno da SEFAZ (`cStat 128` -> `135`/`136`) antes de marcar `"Ciencia Realizada"`.
- **`inutilizar_numeracao`** *(Decisão de Arquitetura)*:
  - Sanitiza `justificativa` (`15..255`), normaliza CNPJ com `only_alnum_upper`.
  - Constrói o `<inutNFe>` de pré-visualização e executa `validate_pre_sign(inut_xml, "inutilizacao")` antes de transmitir.
  - Para CNPJ numérico (14 dígitos), mantém a chamada a `ComunicacaoSefaz.inutilizacao(...)` preservando compatibilidade com `test_nfe_inutilizacao_service.py`; para CNPJ alfanumérico (IN RFB 2.229/2025), assina `<inutNFe>` com `AssinaturaA1` e envia via `ComunicacaoSefaz._construir_xml_soap("NFeInutilizacao4", ...)` + `_post(...)` para evitar que `so_numeros` do PyNFe remova letras.
- **Segurança XXE:** Substituir as 11 chamadas restantes de `etree.fromstring(...)` em `nfe_service.py` por `safe_xml_fromstring(...)`.

### 4.3 Borda de API, Schemas, Serviços e `/metadata`
- **Schemas Pydantic (`schemas.py` & `nfe.py`):**
  - Criar tipos/validadores reutilizáveis em `schemas.py` (`FiscalBaseModel` ou mixin com `str_strip_whitespace=True` + sanitização fiscal para campos de texto/documento) e aplicá-los também a `Empresa*`, `Cadastro*`, `Produto*`, `Pedido*`, `*Update`, `CancelarNFeRequest`, `CorrigirNFeRequest`, `InutilizarNFeRequest`.
  - Adicionar validação de CNPJ (dígito verificador) e CEP (8 dígitos) em `EmpresaBase`/`EmpresaUpdate` (respeitando payloads parciais de update quando `None`).
  - Consolidar `generic.py` (`create_item`/`update_item`) para sanitizar strings e reutilizar a validação unificada de CPF/CNPJ e busca de duplicidade (`cadastro_utils.find_cadastro_by_cpf_cnpj`).
- **Serviços de Integração (`magento_service.py`, `meli_service.py`, `shopee_service.py`, `tiktok_service.py`, `importacao_service.py`, `intelipost.py`):**
  - Consolidar `strip_accents` e sanitização de endereços/nomes/IE em `app.fiscal.sanitizer` sem alterar regras específicas de matching de cada marketplace.
- **Metadata (`backend/app/api/v1/endpoints/metadata.py` & `FieldMetadata` em `schemas.py`):**
  - Adicionar `max_length: Optional[int] = None` (limite estrito para campos de código/documento/CEP/IBGE/NCM/CEST/placa/RNTC/email/`id_estrangeiro`) e `xml_max_length: Optional[int] = None` (limite informativo SEFAZ para nomes/descrições/endereços/observações que permanecem completos no banco e são truncados apenas no XML) + `fiscal_sanitize: Optional[bool] = None` ao `FieldMetadata`.

### 4.4 Frontend (`frontend/src/`)
- Criar `frontend/src/utils/fiscalSanitizer.js` com:
  - `sanitizeSefazText(value, { maxLength, newlineSeparator, uppercase })` (mesmas regras de NFC, limpeza de controles/NBSP/aspas/travessões tipográficos, troca de quebras de linha e collapse de espaços).
  - `validateSefazTextLength(value, { minLength, maxLength, label, newlineSeparator })`.
  - Constantes `SEFAZ_FIELD_LIMITS` espelhadas para formulários/modais.
- **`GenericForm.jsx` / `FormRenderer.jsx` / `InputFields.jsx`:**
  - `TextInput` e `TextAreaInput` aplicam `maxLength={field.max_length}` apenas para campos estritamente limitados (código/documento/CEP/IBGE/NCM/CEST/placa/email/`id_estrangeiro`), e exibem aviso/contador visual discreto usando `field.xml_max_length` (ex.: `"68/60 chars (XML SEFAZ truncará para 60)"`) sem bloquear a digitação do nome/descrição completa no ERP.
  - No `handleSubmit` do `GenericForm.jsx`, sanitizar strings (trim, controles, quebras de linha, NBSP) de modelos fiscais (`cadastros`, `empresas`, `produtos`, `pedidos`) antes do envio sem truncar `nome_razao`/`razao`/`descricao`, e exibir mensagens detalhadas de `422` vindas do backend.
- **Modais Fiscais (`GenericList.jsx`, `ModalInutilizarNFe.jsx`, `ImportacaoWizard.jsx`, `Step1..3`):**
  - Modais de **Cancelamento** e **Carta de Correção (CC-e)** em `GenericList.jsx`: aplicar `sanitizeSefazText`, validação após `.trim()` (`>= 15`), `maxLength` (255 / 1000) e contador em tempo real (alinhando com `ModalInutilizarNFe.jsx`).
  - `ImportacaoWizard.jsx` (`sanitizePayload`) e `Step1`/`Step2`/`Step3`: aplicar `.trim()`, sanitização e `maxLength` nos campos aduaneiros (`numero_di`, `local_desembaraco`, `codigo_exportador`, `codigo_fabricante`).

---

## 5. Estratégia de Testes (TDD)

1. **Testes unitários do núcleo fiscal (`backend/tests/test_fiscal_sanitizer.py`, `backend/tests/test_fiscal_xsd_validator.py`):**
   - Espaços nas pontas (`' Avenida Luz   '`), quebras de linha/tabs colados do Word/PDF/WhatsApp (`"Linha 1\r\nLinha 2\tLinha 3"` -> sem colar palavras), NBSP (`\xa0`), aspas/travessões (`“Teste” – Ok`), emojis/Unicode fora de `[ -ÿ]`, acentos NFD (`e\u0301` -> `é` em NFC), controles C1 (`\x7f-\x9f`).
   - Truncamento seguro no `maxLength` sem deixar espaço ou `;` pendente no final.
   - Rejeição preventiva (`minLength < 15` após sanitização, ex.: 15 espaços em `xCorrecao`/`xJust`, acima de `maxLength`, `cEAN`/`NCM`/`CFOP`/`placa`/`CEP`/`CNPJ` inválidos).
   - Validação real contra os XSDs `PL_010i` (`nfe_v4.00.xsd`, `CCe_v1.00.xsd`, `eventoCancNFe_v1.00.xsd`, `confRecebto_v1.00.xsd`, `inutNFe_v4.00.xsd`) e verificação das mensagens amigáveis em português quando falha.
2. **Testes de integração em `NFeService` e endpoints (`backend/tests/test_nfe_schema_integration.py`):**
   - Emissão de NF-e (nacional, `EX`, devolução com `DFeReferenciado`, importação com `DI`/`II`) com dados sujos da entrada até o XML final validado contra `nfe_v4.00.xsd`.
   - `cancelar_nfe`, `corrigir_nfe` (CC-e), `manifestar_ciencia`, `inutilizar_numeracao` com sanitização, timezone `-03:00`, validação XSD e endpoints `/nfe/cancelar`, `/nfe/corrigir`, `/nfe/inutilizar`.
3. **Testes de unidade no frontend (`frontend/src/utils/fiscalSanitizer.test.mjs`):**
   - Executados com `node --test`, cobrindo sanitização de quebras de linha, NBSP, emojis, limites de CC-e (15..1000), Cancelamento/Inutilização (15..255) e 15 espaços.
