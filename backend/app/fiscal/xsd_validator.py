"""Preventive SEFAZ XSD validator and friendly Portuguese error translator."""

from __future__ import annotations

import copy
from pathlib import Path
import re
import threading
from typing import Any, Iterable, Literal, Optional

from lxml import etree

from app.fiscal.exceptions import FiscalSchemaValidationError

SCHEMA_DIR = Path(__file__).resolve().parent / "schemas"
DS_NS = "http://www.w3.org/2000/09/xmldsig#"

DocType = Literal["nfe", "enviNFe", "cce", "cancelamento", "manifestacao", "inutilizacao"]

_DOC_SCHEMA_MAP: dict[tuple[DocType, str], str] = {
    ("nfe", "NFe"): "nfe_v4.00.xsd",
    ("nfe", "enviNFe"): "enviNFe_v4.00.xsd",
    ("enviNFe", "enviNFe"): "enviNFe_v4.00.xsd",
    ("cce", "evento"): "CCe_v1.00.xsd",
    ("cce", "envEvento"): "envCCe_v1.00.xsd",
    ("cancelamento", "evento"): "eventoCancNFe_v1.00.xsd",
    ("cancelamento", "envEvento"): "envEventoCancNFe_v1.00.xsd",
    ("manifestacao", "evento"): "confRecebto_v1.00.xsd",
    ("manifestacao", "envEvento"): "envConfRecebto_v1.00.xsd",
    ("inutilizacao", "inutNFe"): "inutNFe_v4.00.xsd",
}

_DEFAULT_DOC_SCHEMA: dict[DocType, str] = {
    "nfe": "nfe_v4.00.xsd",
    "enviNFe": "enviNFe_v4.00.xsd",
    "cce": "CCe_v1.00.xsd",
    "cancelamento": "eventoCancNFe_v1.00.xsd",
    "manifestacao": "confRecebto_v1.00.xsd",
    "inutilizacao": "inutNFe_v4.00.xsd",
}

_SIGNABLE_TAGS = frozenset({"NFe", "evento", "inutNFe"})

TAG_LABELS_PT: dict[str, str] = {
    # Identificação / Nota
    "NFe": "Nota Fiscal Eletrônica (NFe)",
    "infNFe": "Dados da NF-e (infNFe)",
    "enviNFe": "Lote de NF-e (enviNFe)",
    "cUF": "Código da UF (cUF)",
    "cNF": "Código Numérico da NF-e (cNF)",
    "natOp": "Natureza da Operação (natOp)",
    "mod": "Modelo do Documento Fiscal (mod)",
    "serie": "Série (serie)",
    "nNF": "Número da NF-e (nNF)",
    "dhEmi": "Data/Hora de Emissão (dhEmi)",
    "dhSaiEnt": "Data/Hora de Saída/Entrada (dhSaiEnt)",
    "tpNF": "Tipo de Operação (tpNF)",
    "idDest": "Identificador de Destino (idDest)",
    "cMunFG": "Município do Fato Gerador (cMunFG)",
    "tpImp": "Formato de Impressão DANFE (tpImp)",
    "tpEmis": "Tipo de Emissão (tpEmis)",
    "cDV": "Dígito Verificador (cDV)",
    "tpAmb": "Ambiente SEFAZ (tpAmb)",
    "finNFe": "Finalidade de Emissão (finNFe)",
    "indFinal": "Consumidor Final (indFinal)",
    "indPres": "Presença do Comprador (indPres)",
    "procEmi": "Processo de Emissão (procEmi)",
    "verProc": "Versão do Processo (verProc)",
    "xJust": "Justificativa (xJust)",
    "dhCont": "Data/Hora da Contingência (dhCont)",
    # Emitente / Destinatário / Endereço
    "emit": "Emitente (emit)",
    "dest": "Destinatário (dest)",
    "CNPJ": "CNPJ",
    "CPF": "CPF",
    "idEstrangeiro": "ID Estrangeiro (idEstrangeiro)",
    "xNome": "Razão Social / Nome (xNome)",
    "xFant": "Nome Fantasia (xFant)",
    "IE": "Inscrição Estadual (IE)",
    "IEST": "Inscrição Estadual ST (IEST)",
    "IM": "Inscrição Municipal (IM)",
    "CNAE": "CNAE",
    "CRT": "Código de Regime Tributário (CRT)",
    "indIEDest": "Indicador da IE do Destinatário (indIEDest)",
    "ISUF": "Inscrição SUFRAMA (ISUF)",
    "email": "E-mail (email)",
    "xLgr": "Logradouro (xLgr)",
    "nro": "Número do Endereço (nro)",
    "xCpl": "Complemento (xCpl)",
    "xBairro": "Bairro (xBairro)",
    "cMun": "Código IBGE do Município (cMun)",
    "xMun": "Município (xMun)",
    "UF": "UF",
    "CEP": "CEP",
    "cPais": "Código do País (cPais)",
    "xPais": "País (xPais)",
    "fone": "Telefone (fone)",
    # Produtos / Serviços / DI
    "det": "Item da NF-e (det)",
    "prod": "Produto (prod)",
    "cProd": "Código do Produto (cProd)",
    "cEAN": "Código de Barras GTIN/EAN (cEAN)",
    "xProd": "Descrição do Produto (xProd)",
    "NCM": "NCM",
    "CEST": "CEST",
    "cBenef": "Código de Benefício Fiscal (cBenef)",
    "CFOP": "CFOP",
    "uCom": "Unidade Comercial (uCom)",
    "qCom": "Quantidade Comercial (qCom)",
    "vUnCom": "Valor Unitário Comercial (vUnCom)",
    "vProd": "Valor Bruto do Produto (vProd)",
    "cEANTrib": "Código de Barras GTIN/EAN Tributável (cEANTrib)",
    "uTrib": "Unidade Tributável (uTrib)",
    "qTrib": "Quantidade Tributável (qTrib)",
    "vUnTrib": "Valor Unitário Tributável (vUnTrib)",
    "vFrete": "Valor do Frete (vFrete)",
    "vSeg": "Valor do Seguro (vSeg)",
    "vDesc": "Valor do Desconto (vDesc)",
    "vOutro": "Outras Despesas Acessórias (vOutro)",
    "indTot": "Indicador de Totalização (indTot)",
    "infAdProd": "Informações Adicionais do Produto (infAdProd)",
    "nDI": "Número da DI (nDI)",
    "dDI": "Data da DI (dDI)",
    "xLocDesemb": "Local de Desembaraço (xLocDesemb)",
    "UFDesemb": "UF de Desembaraço (UFDesemb)",
    "dDesemb": "Data de Desembaraço (dDesemb)",
    "cExportador": "Código do Exportador (cExportador)",
    "cFabricante": "Código do Fabricante (cFabricante)",
    "nDraw": "Número do Drawback (nDraw)",
    # Transporte / Volumes / Cobrança / Adicionais / Responsável Técnico
    "transp": "Transporte (transp)",
    "modFrete": "Modalidade do Frete (modFrete)",
    "placa": "Placa do Veículo (placa)",
    "RNTC": "RNTC / ANTT (RNTC)",
    "esp": "Espécie dos Volumes (esp)",
    "marca": "Marca dos Volumes (marca)",
    "nVol": "Numeração dos Volumes (nVol)",
    "nLacre": "Número do Lacre (nLacre)",
    "nFat": "Número da Fatura (nFat)",
    "nDup": "Número da Duplicata (nDup)",
    "infAdic": "Informações Adicionais (infAdic)",
    "infAdFisco": "Informações Adicionais de Interesse do Fisco (infAdFisco)",
    "infCpl": "Informações Complementares (infCpl)",
    "infRespTec": "Responsável Técnico (infRespTec)",
    "xContato": "Nome do Contato (xContato)",
    # Eventos / Inutilização / Assinatura
    "evento": "Evento NF-e (evento)",
    "envEvento": "Lote de Evento NF-e (envEvento)",
    "infEvento": "Dados do Evento (infEvento)",
    "cOrgao": "Código do Órgão (cOrgao)",
    "chNFe": "Chave de Acesso da NF-e (chNFe)",
    "dhEvento": "Data/Hora do Evento (dhEvento)",
    "tpEvento": "Tipo do Evento (tpEvento)",
    "nSeqEvento": "Sequencial do Evento (nSeqEvento)",
    "verEvento": "Versão do Evento (verEvento)",
    "detEvento": "Detalhamento do Evento (detEvento)",
    "descEvento": "Descrição do Evento (descEvento)",
    "xCorrecao": "Texto da Carta de Correção (xCorrecao)",
    "nProt": "Número do Protocolo (nProt)",
    "inutNFe": "Pedido de Inutilização (inutNFe)",
    "infInut": "Dados da Inutilização (infInut)",
    "xServ": "Serviço Solicitado (xServ)",
    "ano": "Ano (ano)",
    "nNFIni": "Número Inicial da NF-e (nNFIni)",
    "nNFFin": "Número Final da NF-e (nNFFin)",
    "Signature": "Assinatura Digital (Signature)",
    "SignedInfo": "Bloco SignedInfo da Assinatura (SignedInfo)",
    "SignatureValue": "Valor da Assinatura Digital (SignatureValue)",
    "KeyInfo": "Informações da Chave/Certificado (KeyInfo)",
}

_SCHEMA_CACHE: dict[str, etree.XMLSchema] = {}
_SCHEMA_VALIDATE_LOCKS: dict[str, threading.Lock] = {}
_SCHEMA_LOCK = threading.Lock()

_ELEMENT_TAG_RE = re.compile(r"Element '(?:\{[^}]+\})?([^']+)'(?:, attribute '([^']+)')?:\s*(.*)", re.DOTALL)
_PATTERN_RE = re.compile(r"\[facet 'pattern'\]\s*The value '(.*?)' is not accepted by the pattern", re.DOTALL)
_MINLENGTH_RE = re.compile(
    r"\[facet 'minLength'\]\s*The value has a length of '(\d+)';.*?minimum length of '(\d+)'",
    re.DOTALL,
)
_MAXLENGTH_RE = re.compile(
    r"\[facet 'maxLength'\]\s*The value has a length of '(\d+)';.*?maximum length of '(\d+)'",
    re.DOTALL,
)
_ENUM_RE = re.compile(
    r"\[facet 'enumeration'\]\s*The value '(.*?)' is not an element of the set (\{.*?\})",
    re.DOTALL,
)
_MISSING_CHILD_RE = re.compile(
    r"Missing child element\(s\)\.\s*Expected is(?:\s+one of)?\s*\((.*?)\)",
    re.DOTALL,
)
_UNEXPECTED_ELEM_RE = re.compile(
    r"This element is not expected\.(?:\s*Expected is(?:\s+one of)?\s*\((.*?)\))?",
    re.DOTALL,
)
_ATOMIC_TYPE_RE = re.compile(
    r"'(.*?)' is not a valid value of the (?:atomic|local|union) type",
    re.DOTALL,
)
_EXPECTED_TAG_RE = re.compile(r"(?:\{[^}]+\})?([A-Za-z_][\w.-]*)")


def _localname(elem: etree._Element) -> str:
    tag = elem.tag
    if isinstance(tag, str) and "}" in tag:
        return tag.split("}", 1)[1]
    return str(tag)


def _label_for_tag(tag: Optional[str]) -> str:
    if not tag:
        return "Campo XML"
    return TAG_LABELS_PT.get(tag, tag)


def _truncate_value(val: str, limit: int = 80) -> str:
    compact = val.replace("\r", "\\r").replace("\n", "\\n")
    if len(compact) <= limit:
        return compact
    return compact[: limit - 3] + "..."


def _get_schema_and_lock(doc_type: DocType, root_localname: str) -> tuple[etree.XMLSchema, threading.Lock]:
    if doc_type not in _DEFAULT_DOC_SCHEMA:
        raise ValueError(f"Tipo de documento fiscal não suportado para validação XSD: {doc_type}")

    filename = _DOC_SCHEMA_MAP.get((doc_type, root_localname), _DEFAULT_DOC_SCHEMA[doc_type])

    with _SCHEMA_LOCK:
        cached = _SCHEMA_CACHE.get(filename)
        if cached is not None:
            return cached, _SCHEMA_VALIDATE_LOCKS[filename]

        xsd_path = SCHEMA_DIR / filename
        if not xsd_path.is_file():
            raise FileNotFoundError(f"Arquivo XSD SEFAZ não encontrado: {xsd_path}")

        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        xsd_doc = etree.parse(str(xsd_path), parser)
        schema = etree.XMLSchema(xsd_doc)
        validate_lock = threading.Lock()
        _SCHEMA_CACHE[filename] = schema
        _SCHEMA_VALIDATE_LOCKS[filename] = validate_lock
        return schema, validate_lock


def _build_stub_signature(ref_uri: str) -> etree._Element:
    sig = etree.Element(f"{{{DS_NS}}}Signature", nsmap={"ds": DS_NS})
    signed_info = etree.SubElement(sig, f"{{{DS_NS}}}SignedInfo")
    etree.SubElement(
        signed_info,
        f"{{{DS_NS}}}CanonicalizationMethod",
        Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315",
    )
    etree.SubElement(
        signed_info,
        f"{{{DS_NS}}}SignatureMethod",
        Algorithm="http://www.w3.org/2000/09/xmldsig#rsa-sha1",
    )
    ref = etree.SubElement(signed_info, f"{{{DS_NS}}}Reference", URI=ref_uri)
    transforms = etree.SubElement(ref, f"{{{DS_NS}}}Transforms")
    etree.SubElement(
        transforms,
        f"{{{DS_NS}}}Transform",
        Algorithm="http://www.w3.org/2000/09/xmldsig#enveloped-signature",
    )
    etree.SubElement(
        transforms,
        f"{{{DS_NS}}}Transform",
        Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315",
    )
    etree.SubElement(
        ref,
        f"{{{DS_NS}}}DigestMethod",
        Algorithm="http://www.w3.org/2000/09/xmldsig#sha1",
    )
    etree.SubElement(ref, f"{{{DS_NS}}}DigestValue").text = "AAAA"
    etree.SubElement(sig, f"{{{DS_NS}}}SignatureValue").text = "AAAA"
    key_info = etree.SubElement(sig, f"{{{DS_NS}}}KeyInfo")
    x509_data = etree.SubElement(key_info, f"{{{DS_NS}}}X509Data")
    etree.SubElement(x509_data, f"{{{DS_NS}}}X509Certificate").text = "AAAA"
    return sig


def _iter_signable_containers(root: etree._Element) -> list[etree._Element]:
    local = _localname(root)
    if local in _SIGNABLE_TAGS:
        return [root]
    containers: list[etree._Element] = []
    for child in root:
        if isinstance(child.tag, str) and _localname(child) in _SIGNABLE_TAGS:
            containers.append(child)
    return containers


def _infer_ref_uri(container: etree._Element) -> str:
    for child in container:
        if isinstance(child.tag, str):
            ref_id = child.get("Id")
            if ref_id:
                return f"#{ref_id}"
    return "#NFe0"


def _inject_stub_signatures(root_copy: etree._Element) -> None:
    for container in _iter_signable_containers(root_copy):
        if container.find(f"{{{DS_NS}}}Signature") is None:
            container.append(_build_stub_signature(_infer_ref_uri(container)))


def _parse_expected_tags(raw_expected: str) -> list[str]:
    tags: list[str] = []
    for match in _EXPECTED_TAG_RE.finditer(raw_expected):
        tag = match.group(1)
        if tag not in tags:
            tags.append(tag)
    return tags


def _translate_single_error(err: Any) -> dict[str, Any]:
    raw_msg = str(getattr(err, "message", err) or "")
    line = getattr(err, "line", None)
    err_type = getattr(err, "type_name", None)

    tag: Optional[str] = None
    attr_name: Optional[str] = None
    detail = raw_msg

    m_elem = _ELEMENT_TAG_RE.match(raw_msg)
    if m_elem:
        tag = m_elem.group(1)
        attr_name = m_elem.group(2)
        detail = m_elem.group(3).strip()

    label = _label_for_tag(tag)
    if attr_name:
        label = f"{label} (atributo {attr_name})"

    m_min = _MINLENGTH_RE.search(detail)
    if m_min:
        actual_len, min_len = m_min.group(1), m_min.group(2)
        friendly = (
            f"{label}: tamanho inválido ({actual_len} caracteres); "
            f"o mínimo exigido pela SEFAZ é {min_len}."
        )
        return {
            "tag": tag,
            "label": label,
            "message": friendly,
            "raw_message": raw_msg,
            "line": line,
            "type": err_type,
        }

    m_max = _MAXLENGTH_RE.search(detail)
    if m_max:
        actual_len, max_len = m_max.group(1), m_max.group(2)
        friendly = (
            f"{label}: tamanho inválido ({actual_len} caracteres); "
            f"o máximo permitido pela SEFAZ é {max_len}."
        )
        return {
            "tag": tag,
            "label": label,
            "message": friendly,
            "raw_message": raw_msg,
            "line": line,
            "type": err_type,
        }

    m_enum = _ENUM_RE.search(detail)
    if m_enum:
        invalid_value = _truncate_value(m_enum.group(1))
        allowed = m_enum.group(2)
        friendly = (
            f"{label}: valor '{invalid_value}' não é permitido; "
            f"valores aceitos: {allowed}."
        )
        return {
            "tag": tag,
            "label": label,
            "value": invalid_value,
            "message": friendly,
            "raw_message": raw_msg,
            "line": line,
            "type": err_type,
        }

    m_pat = _PATTERN_RE.search(detail)
    if m_pat:
        invalid_value = _truncate_value(m_pat.group(1))
        friendly = (
            f"{label}: valor '{invalid_value}' fora do padrão exigido pela SEFAZ "
            "(verifique espaços nas extremidades, caracteres inválidos ou formato)."
        )
        return {
            "tag": tag,
            "label": label,
            "value": invalid_value,
            "message": friendly,
            "raw_message": raw_msg,
            "line": line,
            "type": err_type,
        }

    m_missing = _MISSING_CHILD_RE.search(detail)
    if m_missing:
        expected_tags = _parse_expected_tags(m_missing.group(1))
        if "Signature" in expected_tags:
            sig_label = _label_for_tag("Signature")
            friendly = (
                f"{label}: {sig_label} obrigatória ausente no documento XML."
            )
            return {
                "tag": "Signature",
                "label": sig_label,
                "message": friendly,
                "raw_message": raw_msg,
                "line": line,
                "type": err_type,
            }
        expected_labels = ", ".join(_label_for_tag(t) for t in expected_tags)
        friendly = f"{label}: elemento filho obrigatório ausente. Esperado: {expected_labels}."
        return {
            "tag": expected_tags[0] if len(expected_tags) == 1 else tag,
            "label": expected_labels if len(expected_tags) == 1 else label,
            "message": friendly,
            "raw_message": raw_msg,
            "line": line,
            "type": err_type,
        }

    m_unexp = _UNEXPECTED_ELEM_RE.search(detail)
    if m_unexp:
        expected_raw = m_unexp.group(1)
        if expected_raw:
            expected_labels = ", ".join(_label_for_tag(t) for t in _parse_expected_tags(expected_raw))
            friendly = f"{label}: tag inesperada ou fora de ordem no XML (esperado: {expected_labels})."
        else:
            friendly = f"{label}: tag inesperada ou fora de ordem no XML."
        return {
            "tag": tag,
            "label": label,
            "message": friendly,
            "raw_message": raw_msg,
            "line": line,
            "type": err_type,
        }

    m_atomic = _ATOMIC_TYPE_RE.search(detail)
    if m_atomic:
        invalid_value = _truncate_value(m_atomic.group(1))
        friendly = f"{label}: valor '{invalid_value}' incompatível com o tipo esperado pelo schema SEFAZ."
        return {
            "tag": tag,
            "label": label,
            "value": invalid_value,
            "message": friendly,
            "raw_message": raw_msg,
            "line": line,
            "type": err_type,
        }

    friendly = f"{label}: {detail}"
    return {
        "tag": tag,
        "label": label,
        "message": friendly,
        "raw_message": raw_msg,
        "line": line,
        "type": err_type,
    }


def format_xsd_errors(error_log: Iterable[Any]) -> tuple[str, list[dict[str, Any]]]:
    """Translate lxml XSD error log entries into a Portuguese summary and structured error list."""
    structured = [_translate_single_error(err) for err in error_log]
    if not structured:
        return "", []

    seen: list[str] = []
    for item in structured:
        msg = item["message"]
        if msg not in seen:
            seen.append(msg)

    if len(seen) == 1:
        summary = f"Erro de validação XML SEFAZ: {seen[0]}"
    else:
        joined = "; ".join(seen[:5])
        extra = f" (+{len(seen) - 5} erro(s))" if len(seen) > 5 else ""
        summary = f"Erros de validação XML SEFAZ: {joined}{extra}"

    return summary, structured


def _run_schema_validation(xml_elem: etree._Element, doc_type: DocType) -> None:
    schema, validate_lock = _get_schema_and_lock(doc_type, _localname(xml_elem))
    summary = ""
    errors: list[dict[str, Any]] = []
    with validate_lock:
        is_valid = schema.validate(xml_elem)
        if not is_valid:
            summary, errors = format_xsd_errors(schema.error_log)
    if not is_valid:
        first = errors[0] if errors else {}
        raise FiscalSchemaValidationError(
            summary or "Erro de validação do schema XML SEFAZ.",
            errors=errors,
            field=first.get("label"),
            tag=first.get("tag"),
        )


def validate_pre_sign(xml_elem: etree._Element, doc_type: DocType) -> None:
    """Validate XML structure and content against official SEFAZ XSD before digital signature.

    Operates on an in-memory deep copy when injecting a structural <ds:Signature> stub so the
    caller's XML element is never mutated.
    """
    if xml_elem is None or not isinstance(xml_elem, etree._Element):
        raise FiscalSchemaValidationError("Elemento XML inválido ou ausente para validação pré-assinatura.")

    xml_copy = copy.deepcopy(xml_elem)
    _inject_stub_signatures(xml_copy)
    _run_schema_validation(xml_copy, doc_type)


def validate_signed(xml_elem: etree._Element, doc_type: DocType) -> None:
    """Validate signed XML (requiring real <ds:Signature>) against official SEFAZ XSD."""
    if xml_elem is None or not isinstance(xml_elem, etree._Element):
        raise FiscalSchemaValidationError("Elemento XML inválido ou ausente para validação pós-assinatura.")

    _run_schema_validation(xml_elem, doc_type)

    for container in _iter_signable_containers(xml_elem):
        sig = container.find(f"{{{DS_NS}}}Signature")
        sig_val = sig.find(f"{{{DS_NS}}}SignatureValue") if sig is not None else None
        if sig is None or sig_val is None or not (sig_val.text or "").strip():
            sig_label = _label_for_tag("Signature")
            msg = f"Erro de validação XML SEFAZ: {sig_label} ausente ou vazia no documento."
            raise FiscalSchemaValidationError(
                msg,
                errors=[{"tag": "Signature", "label": sig_label, "message": msg}],
                field=sig_label,
                tag="Signature",
            )
