"""XXE-safe parsers for Siscomex DI XML and Portal Único DUIMP JSON/XML payloads."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
from typing import Any, Optional

from lxml import etree
from pydantic import BaseModel, Field


class ParsedImportacaoAdicaoDTO(BaseModel):
    """Normalized addition (adição) data extracted from a DI or DUIMP."""

    n_adicao: int
    ncm: str
    aliquota_ii: Decimal = Decimal("0")
    aliquota_ipi: Decimal = Decimal("0")
    aliquota_pis: Decimal = Decimal("0")
    aliquota_cofins: Decimal = Decimal("0")
    aliquota_icms: Decimal = Decimal("0")
    codigo_exportador: Optional[str] = None
    codigo_fabricante: Optional[str] = None
    peso_liquido: Decimal = Decimal("0")
    valor_fob_moeda: Decimal = Decimal("0")
    valor_fob_brl: Decimal = Decimal("0")
    moeda: Optional[str] = None


class ParsedImportacaoItemDTO(BaseModel):
    """Normalized item/mercadoria data extracted from a DI or DUIMP."""

    nAdicao: int
    nSeqAdic: int
    ncm: str
    descricao: str
    quantidade: Decimal = Decimal("0")
    peso_liquido: Decimal = Decimal("0")
    valor_unitario_moeda: Decimal = Decimal("0")
    ii: Decimal = Decimal("0")
    ipi: Decimal = Decimal("0")
    pis: Decimal = Decimal("0")
    cofins: Decimal = Decimal("0")
    icms: Decimal = Decimal("0")
    codigo_exportador: Optional[str] = None
    codigo_fabricante: Optional[str] = None
    unidade: Optional[str] = None
    codigo_produto: Optional[str] = None


class ParsedImportacaoDTO(BaseModel):
    """Top-level normalized import declaration (DI or DUIMP)."""

    modalidade: str
    numero_documento: str
    data_registro: Optional[date] = None
    local_desembaraco: Optional[str] = None
    uf_desembaraco: Optional[str] = None
    via_transporte: Optional[str] = None
    moeda: Optional[str] = None
    taxa_cambio: Optional[Decimal] = None
    valor_afrmm: Decimal = Decimal("0")
    frete_total: Decimal = Decimal("0")
    seguro_total: Decimal = Decimal("0")
    valor_fob_total: Decimal = Decimal("0")
    valor_aduaneiro_total: Decimal = Decimal("0")
    peso_liquido_total: Decimal = Decimal("0")
    adicoes: list[ParsedImportacaoAdicaoDTO] = Field(default_factory=list)
    itens: list[ParsedImportacaoItemDTO] = Field(default_factory=list)


def _create_xxe_safe_parser() -> etree.XMLParser:
    """Return an lxml XMLParser configured to prevent XXE and network access."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
    )


def _parse_xml_root(xml_bytes: bytes, context_label: str) -> etree._Element:
    """Parse XML bytes safely with XXE protections and return the root element."""
    if not xml_bytes or not xml_bytes.strip():
        raise ValueError(f"Payload XML de {context_label} está vazio.")
    try:
        return etree.fromstring(xml_bytes, parser=_create_xxe_safe_parser())
    except etree.XMLSyntaxError as exc:
        raise ValueError(f"XML inválido/corrompido ao parsear {context_label}: {exc}") from exc


def _local_name(tag: Any) -> str:
    """Strip XML namespace prefix from a tag name if present."""
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _find_child(element: etree._Element, *tag_names: str) -> Optional[etree._Element]:
    """Find the first direct child matching any of the given local tag names."""
    wanted = set(tag_names)
    for child in element:
        if _local_name(child.tag) in wanted:
            return child
    return None


def _find_children(element: etree._Element, *tag_names: str) -> list[etree._Element]:
    """Find all direct children matching any of the given local tag names."""
    wanted = set(tag_names)
    return [child for child in element if _local_name(child.tag) in wanted]


def _get_text(element: Optional[etree._Element], *tag_names: str) -> Optional[str]:
    """Return stripped text of the first matching direct child, or None if absent/empty."""
    if element is None:
        return None
    child = _find_child(element, *tag_names)
    if child is None or child.text is None:
        return None
    text = child.text.strip()
    return text if text else None


def _parse_decimal(
    raw: Any,
    *,
    integer_scale: int = 0,
    default: Decimal = Decimal("0"),
) -> Decimal:
    """Parse decimal or Siscomex fixed-width scaled integer string into Decimal."""
    if raw is None:
        return default
    if isinstance(raw, Decimal):
        return raw
    if isinstance(raw, (int, float)):
        return Decimal(str(raw))

    text = str(raw).strip()
    if not text:
        return default

    if "." in text or "," in text:
        if "." in text and "," in text:
            normalized = text.replace(".", "").replace(",", ".")
        else:
            normalized = text.replace(",", ".")
        try:
            return Decimal(normalized)
        except InvalidOperation as exc:
            raise ValueError(f"Valor numérico inválido: {text!r}") from exc

    if integer_scale > 0 and text.isdigit():
        # Siscomex XML encodes scaled decimals as zero-padded fixed-width integers.
        is_siscomex_scaled = len(text) >= integer_scale + 3 or (
            len(text) > 1 and text.startswith("0")
        )
        if is_siscomex_scaled:
            return Decimal(text) / (Decimal(10) ** integer_scale)

    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"Valor numérico inválido: {text!r}") from exc


def _parse_int(raw: Any, default: int = 0) -> int:
    """Parse integer value safely, returning default when missing."""
    if raw is None:
        return default
    text = str(raw).strip()
    if not text:
        return default
    try:
        return int(text)
    except ValueError as exc:
        raise ValueError(f"Valor inteiro inválido: {text!r}") from exc


def _parse_date(raw: Optional[str]) -> Optional[date]:
    """Parse date from YYYYMMDD or ISO YYYY-MM-DD formats."""
    if not raw:
        return None
    text = raw.strip()
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return None


def _locate_di_root(root: etree._Element) -> etree._Element:
    """Locate <declaracaoImportacao> whether root is ListaDeclaracoes or the DI itself."""
    if _local_name(root.tag) == "declaracaoImportacao":
        return root
    di_node = _find_child(root, "declaracaoImportacao")
    if di_node is not None:
        return di_node
    for elem in root.iter():
        if _local_name(elem.tag) == "declaracaoImportacao":
            return elem
    raise ValueError(
        "XML de DI inválido: elemento <declaracaoImportacao> não encontrado."
    )


def parse_di_xml(xml_bytes: bytes) -> ParsedImportacaoDTO:
    """Parse a Siscomex DI XML payload into a normalized ParsedImportacaoDTO."""
    root = _parse_xml_root(xml_bytes, "DI")
    di = _locate_di_root(root)

    numero_di = _get_text(di, "numeroDI", "numero")
    if not numero_di:
        raise ValueError("XML de DI inválido: campo <numeroDI> obrigatório ausente.")

    data_registro = _parse_date(_get_text(di, "dataRegistro"))
    local_desembaraco = _get_text(
        di, "localDesembaraco", "nomeLocalDesembaraco", "urfDespachoNome"
    )
    uf_desembaraco = _get_text(di, "ufDesembaraco", "siglaUFDesembaraco")
    via_transporte = _get_text(di, "viaTransporte", "viaTransporteNome", "codigoViaTransporte")
    moeda = _get_text(di, "condicaoVendaMoedaNegociadaCodigo", "moeda")
    taxa_cambio_raw = _get_text(di, "taxaCambio")
    taxa_cambio = _parse_decimal(taxa_cambio_raw, integer_scale=4) if taxa_cambio_raw else None

    valor_afrmm = _parse_decimal(_get_text(di, "valorAFRMM", "afrmm"), integer_scale=2)
    frete_total = _parse_decimal(
        _get_text(di, "freteTotalDolares", "freteTotalReais", "frete"), integer_scale=2
    )
    seguro_total = _parse_decimal(
        _get_text(di, "seguroTotalDolares", "seguroTotalReais", "seguro"), integer_scale=2
    )
    valor_fob_total = _parse_decimal(
        _get_text(di, "valorFOBDolares", "localEmbarqueTotalDolares"), integer_scale=2
    )
    valor_aduaneiro_total = _parse_decimal(
        _get_text(di, "valorMercadoriaLocalDescarga", "valorAduaneiroTotal"), integer_scale=2
    )
    peso_liquido_total = _parse_decimal(
        _get_text(di, "dadosCargaPesoLiquido", "pesoLiquidoTotal"), integer_scale=5
    )

    adicoes: list[ParsedImportacaoAdicaoDTO] = []
    itens: list[ParsedImportacaoItemDTO] = []

    for ad_idx, ad_el in enumerate(_find_children(di, "adicao"), start=1):
        n_adicao = _parse_int(_get_text(ad_el, "numeroAdicao", "nAdicao"), default=ad_idx)
        ncm = _get_text(ad_el, "dadosMercadoriaCodigoNcm", "ncm") or ""
        aliquota_ii = _parse_decimal(
            _get_text(ad_el, "iiAliquotaAdValorem", "aliquotaII"), integer_scale=2
        )
        aliquota_ipi = _parse_decimal(
            _get_text(ad_el, "ipiAliquotaAdValorem", "aliquotaIPI"), integer_scale=2
        )
        aliquota_pis = _parse_decimal(
            _get_text(ad_el, "pisPasepAliquotaAdValorem", "aliquotaPIS"), integer_scale=2
        )
        aliquota_cofins = _parse_decimal(
            _get_text(ad_el, "cofinsAliquotaAdValorem", "aliquotaCOFINS"), integer_scale=2
        )
        aliquota_icms = _parse_decimal(
            _get_text(ad_el, "icmsAliquota", "aliquotaICMS"), integer_scale=2
        )
        codigo_exportador = _get_text(ad_el, "fornecedorCodigo", "codigoExportador")
        codigo_fabricante = _get_text(ad_el, "fabricanteCodigo", "codigoFabricante")
        ad_peso_liquido = _parse_decimal(
            _get_text(ad_el, "dadosMercadoriaPesoLiquido", "pesoLiquido"), integer_scale=5
        )
        ad_fob_moeda = _parse_decimal(
            _get_text(ad_el, "condicaoVendaValorMoeda", "valorFOBMoeda"), integer_scale=2
        )
        ad_fob_brl = _parse_decimal(
            _get_text(ad_el, "condicaoVendaValorReais", "valorFOBReais"), integer_scale=2
        )
        ad_moeda = _get_text(ad_el, "condicaoVendaMoedaNegociadaCodigo", "moeda") or moeda

        adicoes.append(
            ParsedImportacaoAdicaoDTO(
                n_adicao=n_adicao,
                ncm=ncm,
                aliquota_ii=aliquota_ii,
                aliquota_ipi=aliquota_ipi,
                aliquota_pis=aliquota_pis,
                aliquota_cofins=aliquota_cofins,
                aliquota_icms=aliquota_icms,
                codigo_exportador=codigo_exportador,
                codigo_fabricante=codigo_fabricante,
                peso_liquido=ad_peso_liquido,
                valor_fob_moeda=ad_fob_moeda,
                valor_fob_brl=ad_fob_brl,
                moeda=ad_moeda,
            )
        )

        for seq_idx, merc_el in enumerate(_find_children(ad_el, "mercadoria"), start=1):
            n_seq = _parse_int(
                _get_text(merc_el, "numeroSequencialItem", "nSeqAdic"), default=seq_idx
            )
            descricao = _get_text(merc_el, "descricaoMercadoria", "descricao") or ""
            quantidade = _parse_decimal(
                _get_text(merc_el, "quantidade", "quantidadeMercadoria"), integer_scale=5
            )
            peso_liquido = _parse_decimal(
                _get_text(merc_el, "pesoLiquido", "pesoLiquidoMercadoria"), integer_scale=5
            )
            valor_unit = _parse_decimal(
                _get_text(merc_el, "valorUnitarioCondicaoVenda", "valorUnitario", "valorUnitarioMoeda"),
                integer_scale=7,
            )
            unidade = _get_text(merc_el, "unidadeMedida", "unidade")
            codigo_produto = _get_text(merc_el, "codigoProduto", "codigo")

            itens.append(
                ParsedImportacaoItemDTO(
                    nAdicao=n_adicao,
                    nSeqAdic=n_seq,
                    ncm=_get_text(merc_el, "ncm") or ncm,
                    descricao=descricao,
                    quantidade=quantidade,
                    peso_liquido=peso_liquido,
                    valor_unitario_moeda=valor_unit,
                    ii=aliquota_ii,
                    ipi=aliquota_ipi,
                    pis=aliquota_pis,
                    cofins=aliquota_cofins,
                    icms=aliquota_icms,
                    codigo_exportador=_get_text(merc_el, "codigoExportador") or codigo_exportador,
                    codigo_fabricante=_get_text(merc_el, "codigoFabricante") or codigo_fabricante,
                    unidade=unidade,
                    codigo_produto=codigo_produto,
                )
            )

    if peso_liquido_total == Decimal("0") and adicoes:
        peso_liquido_total = sum((a.peso_liquido for a in adicoes), Decimal("0"))

    return ParsedImportacaoDTO(
        modalidade="DI",
        numero_documento=numero_di,
        data_registro=data_registro,
        local_desembaraco=local_desembaraco,
        uf_desembaraco=uf_desembaraco,
        via_transporte=via_transporte,
        moeda=moeda,
        taxa_cambio=taxa_cambio,
        valor_afrmm=valor_afrmm,
        frete_total=frete_total,
        seguro_total=seguro_total,
        valor_fob_total=valor_fob_total,
        valor_aduaneiro_total=valor_aduaneiro_total,
        peso_liquido_total=peso_liquido_total,
        adicoes=adicoes,
        itens=itens,
    )


def _extract_duimp_tax_rates(tributos_raw: Any) -> dict[str, Decimal]:
    """Normalize DUIMP tax structures (list of {tipo, aliquota} or dict) into lowercase keys."""
    rates = {
        "ii": Decimal("0"),
        "ipi": Decimal("0"),
        "pis": Decimal("0"),
        "cofins": Decimal("0"),
        "icms": Decimal("0"),
    }
    if not tributos_raw:
        return rates

    if isinstance(tributos_raw, dict):
        for key in list(rates.keys()):
            val = tributos_raw.get(key)
            if val is None:
                val = tributos_raw.get(key.upper())
            if val is not None:
                rates[key] = _parse_decimal(val)
        return rates

    if isinstance(tributos_raw, list):
        for entry in tributos_raw:
            if not isinstance(entry, dict):
                continue
            tipo = str(entry.get("tipo") or entry.get("tributo") or "").strip().lower()
            if tipo in ("pis/pasep", "pis_pasep"):
                tipo = "pis"
            if tipo in rates:
                rates[tipo] = _parse_decimal(
                    entry.get("aliquota") if entry.get("aliquota") is not None else entry.get("aliquotaAdValorem")
                )
    return rates


def _build_adicoes_from_items(
    itens: list[ParsedImportacaoItemDTO], moeda: Optional[str]
) -> list[ParsedImportacaoAdicaoDTO]:
    """Group DUIMP items by nAdicao to produce consistent ParsedImportacaoAdicaoDTO entries."""
    grouped: dict[int, list[ParsedImportacaoItemDTO]] = {}
    for item in itens:
        grouped.setdefault(item.nAdicao, []).append(item)

    adicoes: list[ParsedImportacaoAdicaoDTO] = []
    for n_adicao in sorted(grouped):
        group_items = grouped[n_adicao]
        first = group_items[0]
        peso_sum = sum((i.peso_liquido for i in group_items), Decimal("0"))
        fob_sum = sum((i.quantidade * i.valor_unitario_moeda for i in group_items), Decimal("0"))
        adicoes.append(
            ParsedImportacaoAdicaoDTO(
                n_adicao=n_adicao,
                ncm=first.ncm,
                aliquota_ii=first.ii,
                aliquota_ipi=first.ipi,
                aliquota_pis=first.pis,
                aliquota_cofins=first.cofins,
                aliquota_icms=first.icms,
                codigo_exportador=first.codigo_exportador,
                codigo_fabricante=first.codigo_fabricante,
                peso_liquido=peso_sum,
                valor_fob_moeda=fob_sum,
                moeda=moeda,
            )
        )
    return adicoes


def _resolve_duimp_totals(
    *,
    adicoes: list[ParsedImportacaoAdicaoDTO],
    frete_total: Decimal,
    seguro_total: Decimal,
    taxa_cambio: Optional[Decimal],
    explicit_fob: Any,
    explicit_aduaneiro: Any,
) -> tuple[Decimal, Decimal]:
    """Compute DUIMP FOB and customs (aduaneiro) totals from explicit values or item sums."""
    valor_fob_total = (
        _parse_decimal(explicit_fob)
        if explicit_fob is not None
        else sum((a.valor_fob_moeda for a in adicoes), Decimal("0"))
    )
    if explicit_aduaneiro is not None:
        valor_aduaneiro_total = _parse_decimal(explicit_aduaneiro)
    else:
        cif_moeda = valor_fob_total + frete_total + seguro_total
        valor_aduaneiro_total = cif_moeda * taxa_cambio if taxa_cambio is not None else cif_moeda
    return valor_fob_total, valor_aduaneiro_total


def _parse_duimp_json(raw_bytes: bytes) -> ParsedImportacaoDTO:
    """Parse a Portal Único DUIMP JSON payload."""
    try:
        data = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"JSON de DUIMP inválido/corrompido: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("JSON de DUIMP inválido: payload raiz deve ser um objeto.")

    ident = data.get("identificacao") or {}
    if not isinstance(ident, dict):
        ident = {}

    numero = ident.get("numero") or ident.get("numeroDuimp") or data.get("numero")
    if not numero:
        raise ValueError("JSON de DUIMP inválido: número da DUIMP ausente.")

    valores = data.get("valores") or {}
    if not isinstance(valores, dict):
        valores = {}

    moeda = data.get("moeda") or ident.get("moeda")
    taxa_raw = data.get("taxaCambio") or valores.get("taxaCambio")
    taxa_cambio = _parse_decimal(taxa_raw) if taxa_raw is not None else None

    itens: list[ParsedImportacaoItemDTO] = []
    for idx, item_raw in enumerate(data.get("itens") or [], start=1):
        if not isinstance(item_raw, dict):
            continue
        produto = item_raw.get("produto") or {}
        mercadoria = item_raw.get("mercadoria") or {}
        exportador = item_raw.get("exportador") or {}
        fabricante = item_raw.get("fabricante") or {}

        n_adicao = _parse_int(item_raw.get("nAdicao") or item_raw.get("numeroAdicao"), default=1)
        n_seq = _parse_int(
            item_raw.get("numeroItem") or item_raw.get("nSeqAdic") or item_raw.get("sequencial"),
            default=idx,
        )
        ncm = str(produto.get("ncm") or item_raw.get("ncm") or "").strip()
        descricao = str(produto.get("descricao") or item_raw.get("descricao") or "").strip()
        codigo_produto = produto.get("codigo") or item_raw.get("codigoProduto")

        quantidade = _parse_decimal(
            mercadoria.get("quantidadeComercial")
            if mercadoria.get("quantidadeComercial") is not None
            else item_raw.get("quantidade")
        )
        peso_liquido = _parse_decimal(
            mercadoria.get("pesoLiquido")
            if mercadoria.get("pesoLiquido") is not None
            else item_raw.get("pesoLiquido")
        )
        valor_unit = _parse_decimal(
            mercadoria.get("valorUnitarioMoeda")
            if mercadoria.get("valorUnitarioMoeda") is not None
            else item_raw.get("valorUnitarioMoeda")
        )
        unidade = mercadoria.get("unidadeComercial") or item_raw.get("unidade")

        cod_exp = (
            exportador.get("codigo")
            if isinstance(exportador, dict)
            else item_raw.get("codigoExportador")
        )
        cod_fab = (
            fabricante.get("codigo")
            if isinstance(fabricante, dict)
            else item_raw.get("codigoFabricante")
        )
        tax_rates = _extract_duimp_tax_rates(
            item_raw.get("tributos") or item_raw.get("tributosAplicados")
        )

        itens.append(
            ParsedImportacaoItemDTO(
                nAdicao=n_adicao,
                nSeqAdic=n_seq,
                ncm=ncm,
                descricao=descricao,
                quantidade=quantidade,
                peso_liquido=peso_liquido,
                valor_unitario_moeda=valor_unit,
                ii=tax_rates["ii"],
                ipi=tax_rates["ipi"],
                pis=tax_rates["pis"],
                cofins=tax_rates["cofins"],
                icms=tax_rates["icms"],
                codigo_exportador=cod_exp,
                codigo_fabricante=cod_fab,
                unidade=unidade,
                codigo_produto=codigo_produto,
            )
        )

    adicoes = _build_adicoes_from_items(itens, moeda)
    peso_total = sum((i.peso_liquido for i in itens), Decimal("0"))
    frete_total = _parse_decimal(valores.get("frete") or data.get("frete"))
    seguro_total = _parse_decimal(valores.get("seguro") or data.get("seguro"))
    valor_fob_total, valor_aduaneiro_total = _resolve_duimp_totals(
        adicoes=adicoes,
        frete_total=frete_total,
        seguro_total=seguro_total,
        taxa_cambio=taxa_cambio,
        explicit_fob=valores.get("fob")
        or valores.get("valorFob")
        or valores.get("valorFobMoeda")
        or data.get("valorFobTotal"),
        explicit_aduaneiro=valores.get("valorAduaneiro")
        or valores.get("aduaneiro")
        or data.get("valorAduaneiroTotal"),
    )

    return ParsedImportacaoDTO(
        modalidade="DUIMP",
        numero_documento=str(numero).strip(),
        data_registro=_parse_date(ident.get("dataRegistro") or data.get("dataRegistro")),
        local_desembaraco=ident.get("localDesembaraco") or data.get("localDesembaraco"),
        uf_desembaraco=ident.get("ufDesembaraco") or data.get("ufDesembaraco"),
        via_transporte=ident.get("viaTransporte") or data.get("viaTransporte"),
        moeda=moeda,
        taxa_cambio=taxa_cambio,
        valor_afrmm=_parse_decimal(valores.get("afrmm") or data.get("valorAFRMM")),
        frete_total=frete_total,
        seguro_total=seguro_total,
        valor_fob_total=valor_fob_total,
        valor_aduaneiro_total=valor_aduaneiro_total,
        peso_liquido_total=peso_total,
        adicoes=adicoes,
        itens=itens,
    )


def _parse_duimp_xml(raw_bytes: bytes) -> ParsedImportacaoDTO:
    """Parse a Portal Único DUIMP XML payload using XXE-safe lxml."""
    root = _parse_xml_root(raw_bytes, "DUIMP")
    if _local_name(root.tag).lower() != "duimp":
        duimp_node = _find_child(root, "duimp", "DUIMP")
        if duimp_node is None:
            raise ValueError("XML de DUIMP inválido: elemento <duimp> não encontrado.")
        root = duimp_node

    ident = _find_child(root, "identificacao")
    numero = _get_text(ident, "numero", "numeroDuimp") or _get_text(root, "numero")
    if not numero:
        raise ValueError("XML de DUIMP inválido: número da DUIMP ausente.")

    valores = _find_child(root, "valores")
    moeda = _get_text(root, "moeda") or _get_text(ident, "moeda")
    taxa_raw = _get_text(root, "taxaCambio") or _get_text(valores, "taxaCambio")
    taxa_cambio = _parse_decimal(taxa_raw) if taxa_raw else None

    itens_el = _find_child(root, "itens")
    item_nodes = _find_children(itens_el, "item") if itens_el is not None else _find_children(root, "item")

    itens: list[ParsedImportacaoItemDTO] = []
    for idx, item_el in enumerate(item_nodes, start=1):
        trib_el = _find_child(item_el, "tributos")
        itens.append(
            ParsedImportacaoItemDTO(
                nAdicao=_parse_int(_get_text(item_el, "nAdicao", "numeroAdicao"), default=1),
                nSeqAdic=_parse_int(_get_text(item_el, "numeroItem", "nSeqAdic"), default=idx),
                ncm=_get_text(item_el, "ncm") or "",
                descricao=_get_text(item_el, "descricao") or "",
                quantidade=_parse_decimal(_get_text(item_el, "quantidade", "quantidadeComercial")),
                peso_liquido=_parse_decimal(_get_text(item_el, "pesoLiquido")),
                valor_unitario_moeda=_parse_decimal(_get_text(item_el, "valorUnitarioMoeda")),
                ii=_parse_decimal(_get_text(trib_el, "ii", "II")),
                ipi=_parse_decimal(_get_text(trib_el, "ipi", "IPI")),
                pis=_parse_decimal(_get_text(trib_el, "pis", "PIS")),
                cofins=_parse_decimal(_get_text(trib_el, "cofins", "COFINS")),
                icms=_parse_decimal(_get_text(trib_el, "icms", "ICMS")),
                codigo_exportador=_get_text(item_el, "codigoExportador"),
                codigo_fabricante=_get_text(item_el, "codigoFabricante"),
                unidade=_get_text(item_el, "unidade"),
                codigo_produto=_get_text(item_el, "codigoProduto"),
            )
        )

    adicoes = _build_adicoes_from_items(itens, moeda)
    peso_total = sum((i.peso_liquido for i in itens), Decimal("0"))
    frete_total = _parse_decimal(_get_text(valores, "frete") or _get_text(root, "frete"))
    seguro_total = _parse_decimal(_get_text(valores, "seguro") or _get_text(root, "seguro"))
    valor_fob_total, valor_aduaneiro_total = _resolve_duimp_totals(
        adicoes=adicoes,
        frete_total=frete_total,
        seguro_total=seguro_total,
        taxa_cambio=taxa_cambio,
        explicit_fob=_get_text(valores, "fob", "valorFob", "valorFobMoeda")
        or _get_text(root, "valorFobTotal"),
        explicit_aduaneiro=_get_text(valores, "valorAduaneiro", "aduaneiro")
        or _get_text(root, "valorAduaneiroTotal"),
    )

    return ParsedImportacaoDTO(
        modalidade="DUIMP",
        numero_documento=numero,
        data_registro=_parse_date(_get_text(ident, "dataRegistro") or _get_text(root, "dataRegistro")),
        local_desembaraco=_get_text(ident, "localDesembaraco") or _get_text(root, "localDesembaraco"),
        uf_desembaraco=_get_text(ident, "ufDesembaraco") or _get_text(root, "ufDesembaraco"),
        via_transporte=_get_text(ident, "viaTransporte") or _get_text(root, "viaTransporte"),
        moeda=moeda,
        taxa_cambio=taxa_cambio,
        valor_afrmm=_parse_decimal(_get_text(valores, "afrmm") or _get_text(root, "valorAFRMM")),
        frete_total=frete_total,
        seguro_total=seguro_total,
        valor_fob_total=valor_fob_total,
        valor_aduaneiro_total=valor_aduaneiro_total,
        peso_liquido_total=peso_total,
        adicoes=adicoes,
        itens=itens,
    )


def parse_duimp_payload(
    raw_bytes: bytes, content_type: str | None = None
) -> ParsedImportacaoDTO:
    """Parse a Portal Único DUIMP JSON or XML payload into ParsedImportacaoDTO."""
    if not raw_bytes or not raw_bytes.strip():
        raise ValueError("Payload de DUIMP está vazio.")

    ct = (content_type or "").lower()
    stripped = raw_bytes.lstrip()

    if "xml" in ct or (not ct and stripped.startswith(b"<")):
        return _parse_duimp_xml(raw_bytes)
    if "json" in ct or stripped.startswith((b"{", b"[")):
        return _parse_duimp_json(raw_bytes)

    raise ValueError(
        "Formato de payload DUIMP não reconhecido; esperado JSON ou XML."
    )
