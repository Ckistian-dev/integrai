from __future__ import annotations

from types import SimpleNamespace
from lxml import etree
import pytest

from app.fiscal.exceptions import FiscalSchemaValidationError
from app.fiscal.xsd_validator import (
    format_xsd_errors,
    validate_pre_sign,
    validate_signed,
)

NFE_NS = "http://www.portalfiscal.inf.br/nfe"
DS_NS = "http://www.w3.org/2000/09/xmldsig#"

CHAVE_SAMPLE = "41261212345678000195550010000000011000000019"

CCE_COND_USO = (
    "A Carta de Correcao e disciplinada pelo paragrafo 1o-A do art. 7o do Convenio S/N, "
    "de 15 de dezembro de 1970 e pode ser utilizada para regularizacao de erro ocorrido "
    "na emissao de documento fiscal, desde que o erro nao esteja relacionado com: "
    "I - as variaveis que determinam o valor do imposto tais como: base de calculo, "
    "aliquota, diferenca de preco, quantidade, valor da operacao ou da prestacao; "
    "II - a correcao de dados cadastrais que implique mudanca do remetente ou do "
    "destinatario; III - a data de emissao ou de saida."
)


def _attach_real_like_signature(container: etree._Element, ref_uri: str) -> None:
    sig = etree.SubElement(container, f"{{{DS_NS}}}Signature")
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
    ref = etree.SubElement(signed_info, f"{{{DS_NS}}}Reference", URI=f"#{ref_uri}")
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
    dv = etree.SubElement(ref, f"{{{DS_NS}}}DigestValue")
    dv.text = "2jmj7l5rSw0yVb/vlWAYkK/YBwk="
    sv = etree.SubElement(sig, f"{{{DS_NS}}}SignatureValue")
    sv.text = "SGVsbG8gd29ybGQ="
    ki = etree.SubElement(sig, f"{{{DS_NS}}}KeyInfo")
    x509_data = etree.SubElement(ki, f"{{{DS_NS}}}X509Data")
    cert = etree.SubElement(x509_data, f"{{{DS_NS}}}X509Certificate")
    cert.text = "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA"


def _build_valid_nfe(
    *,
    dest_nome: str = "NF-E EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL",
    ncm: str = "61091000",
    xprod: str = "CAMISETA ALGODAO P",
) -> etree._Element:
    xml_str = f"""
    <NFe xmlns="{NFE_NS}">
      <infNFe Id="NFe{CHAVE_SAMPLE}" versao="4.00">
        <ide>
          <cUF>41</cUF>
          <cNF>00000001</cNF>
          <natOp>VENDA DE MERCADORIA</natOp>
          <mod>55</mod>
          <serie>1</serie>
          <nNF>1</nNF>
          <dhEmi>2026-12-16T12:00:00-03:00</dhEmi>
          <tpNF>1</tpNF>
          <idDest>1</idDest>
          <cMunFG>4106902</cMunFG>
          <tpImp>1</tpImp>
          <tpEmis>1</tpEmis>
          <cDV>9</cDV>
          <tpAmb>2</tpAmb>
          <finNFe>1</finNFe>
          <indFinal>1</indFinal>
          <indPres>1</indPres>
          <procEmi>0</procEmi>
          <verProc>1.0.0</verProc>
        </ide>
        <emit>
          <CNPJ>12345678000195</CNPJ>
          <xNome>EMPRESA EMITENTE LTDA</xNome>
          <enderEmit>
            <xLgr>RUA XV DE NOVEMBRO</xLgr>
            <nro>100</nro>
            <xBairro>CENTRO</xBairro>
            <cMun>4106902</cMun>
            <xMun>CURITIBA</xMun>
            <UF>PR</UF>
            <CEP>80010000</CEP>
            <cPais>1058</cPais>
            <xPais>BRASIL</xPais>
          </enderEmit>
          <IE>9098765432</IE>
          <CRT>1</CRT>
        </emit>
        <dest>
          <CPF>12345678901</CPF>
          <xNome>{dest_nome}</xNome>
          <enderDest>
            <xLgr>AVENIDA PAULISTA</xLgr>
            <nro>200</nro>
            <xBairro>BELA VISTA</xBairro>
            <cMun>3550308</cMun>
            <xMun>SAO PAULO</xMun>
            <UF>SP</UF>
            <CEP>01310100</CEP>
            <cPais>1058</cPais>
            <xPais>BRASIL</xPais>
          </enderDest>
          <indIEDest>9</indIEDest>
        </dest>
        <det nItem="1">
          <prod>
            <cProd>SKU001</cProd>
            <cEAN>SEM GTIN</cEAN>
            <xProd>{xprod}</xProd>
            <NCM>{ncm}</NCM>
            <CFOP>5102</CFOP>
            <uCom>UN</uCom>
            <qCom>1.0000</qCom>
            <vUnCom>100.0000</vUnCom>
            <vProd>100.00</vProd>
            <cEANTrib>SEM GTIN</cEANTrib>
            <uTrib>UN</uTrib>
            <qTrib>1.0000</qTrib>
            <vUnTrib>100.0000</vUnTrib>
            <indTot>1</indTot>
          </prod>
          <imposto>
            <ICMS>
              <ICMSSN102>
                <orig>0</orig>
                <CSOSN>102</CSOSN>
              </ICMSSN102>
            </ICMS>
            <PIS>
              <PISOutr>
                <CST>99</CST>
                <vBC>0.00</vBC>
                <pPIS>0.00</pPIS>
                <vPIS>0.00</vPIS>
              </PISOutr>
            </PIS>
            <COFINS>
              <COFINSOutr>
                <CST>99</CST>
                <vBC>0.00</vBC>
                <pCOFINS>0.00</pCOFINS>
                <vCOFINS>0.00</vCOFINS>
              </COFINSOutr>
            </COFINS>
          </imposto>
        </det>
        <total>
          <ICMSTot>
            <vBC>0.00</vBC>
            <vICMS>0.00</vICMS>
            <vICMSDeson>0.00</vICMSDeson>
            <vFCP>0.00</vFCP>
            <vBCST>0.00</vBCST>
            <vST>0.00</vST>
            <vFCPST>0.00</vFCPST>
            <vFCPSTRet>0.00</vFCPSTRet>
            <vProd>100.00</vProd>
            <vFrete>0.00</vFrete>
            <vSeg>0.00</vSeg>
            <vDesc>0.00</vDesc>
            <vII>0.00</vII>
            <vIPI>0.00</vIPI>
            <vIPIDevol>0.00</vIPIDevol>
            <vPIS>0.00</vPIS>
            <vCOFINS>0.00</vCOFINS>
            <vOutro>0.00</vOutro>
            <vNF>100.00</vNF>
          </ICMSTot>
        </total>
        <transp>
          <modFrete>9</modFrete>
        </transp>
        <pag>
          <detPag>
            <tPag>01</tPag>
            <vPag>100.00</vPag>
          </detPag>
        </pag>
      </infNFe>
    </NFe>
    """
    return etree.fromstring(xml_str.encode("utf-8"))


def _build_cce_evento(xcorrecao: str = "Correcao no endereco de entrega para Rua Nova 123") -> etree._Element:
    xml_str = f"""
    <evento xmlns="{NFE_NS}" versao="1.00">
      <infEvento Id="ID110110{CHAVE_SAMPLE}01">
        <cOrgao>41</cOrgao>
        <tpAmb>2</tpAmb>
        <CNPJ>12345678000195</CNPJ>
        <chNFe>{CHAVE_SAMPLE}</chNFe>
        <dhEvento>2026-12-16T12:00:00-03:00</dhEvento>
        <tpEvento>110110</tpEvento>
        <nSeqEvento>1</nSeqEvento>
        <verEvento>1.00</verEvento>
        <detEvento versao="1.00">
          <descEvento>Carta de Correcao</descEvento>
          <xCorrecao>{xcorrecao}</xCorrecao>
          <xCondUso>{CCE_COND_USO}</xCondUso>
        </detEvento>
      </infEvento>
    </evento>
    """
    return etree.fromstring(xml_str.encode("utf-8"))


def _build_cancelamento_evento(xjust: str = "Erro no preenchimento dos dados do pedido") -> etree._Element:
    xml_str = f"""
    <evento xmlns="{NFE_NS}" versao="1.00">
      <infEvento Id="ID110111{CHAVE_SAMPLE}01">
        <cOrgao>41</cOrgao>
        <tpAmb>2</tpAmb>
        <CNPJ>12345678000195</CNPJ>
        <chNFe>{CHAVE_SAMPLE}</chNFe>
        <dhEvento>2026-12-16T12:00:00-03:00</dhEvento>
        <tpEvento>110111</tpEvento>
        <nSeqEvento>1</nSeqEvento>
        <verEvento>1.00</verEvento>
        <detEvento versao="1.00">
          <descEvento>Cancelamento</descEvento>
          <nProt>141260000000001</nProt>
          <xJust>{xjust}</xJust>
        </detEvento>
      </infEvento>
    </evento>
    """
    return etree.fromstring(xml_str.encode("utf-8"))


def _build_manifestacao_evento(tp_evento: str = "210210", desc_evento: str = "Ciencia da Operacao") -> etree._Element:
    xml_str = f"""
    <evento xmlns="{NFE_NS}" versao="1.00">
      <infEvento Id="ID{tp_evento}{CHAVE_SAMPLE}01">
        <cOrgao>91</cOrgao>
        <tpAmb>2</tpAmb>
        <CNPJ>12345678000195</CNPJ>
        <chNFe>{CHAVE_SAMPLE}</chNFe>
        <dhEvento>2026-12-16T12:00:00-03:00</dhEvento>
        <tpEvento>{tp_evento}</tpEvento>
        <nSeqEvento>1</nSeqEvento>
        <verEvento>1.00</verEvento>
        <detEvento versao="1.00">
          <descEvento>{desc_evento}</descEvento>
        </detEvento>
      </infEvento>
    </evento>
    """
    return etree.fromstring(xml_str.encode("utf-8"))


def _build_inutilizacao(
    xjust: str = "Quebra de sequencia numerica durante testes",
    cnpj: str = "12345678000195",
) -> etree._Element:
    xml_str = f"""
    <inutNFe xmlns="{NFE_NS}" versao="4.00">
      <infInut Id="ID4126{cnpj}55001000000010000000010">
        <tpAmb>2</tpAmb>
        <xServ>INUTILIZAR</xServ>
        <cUF>41</cUF>
        <ano>26</ano>
        <CNPJ>{cnpj}</CNPJ>
        <mod>55</mod>
        <serie>1</serie>
        <nNFIni>10</nNFIni>
        <nNFFin>10</nNFFin>
        <xJust>{xjust}</xJust>
      </infInut>
    </inutNFe>
    """
    return etree.fromstring(xml_str.encode("utf-8"))


def test_valid_unsigned_nfe_passes_pre_sign_without_mutating_root():
    root = _build_valid_nfe()
    validate_pre_sign(root, "nfe")

    # Original XML element must NOT be mutated with stub <ds:Signature>
    assert root.find(f"{{{DS_NS}}}Signature") is None
    assert len(list(root)) == 1


def test_unsigned_nfe_fails_validate_signed_mentioning_signature():
    root = _build_valid_nfe()
    with pytest.raises(FiscalSchemaValidationError) as exc_info:
        validate_signed(root, "nfe")

    msg = exc_info.value.message.lower()
    assert "assinatura" in msg or "signature" in msg
    assert len(exc_info.value.errors) >= 1


def test_signed_nfe_and_envi_nfe_pass_validate_signed():
    root = _build_valid_nfe()
    _attach_real_like_signature(root, f"NFe{CHAVE_SAMPLE}")
    validate_signed(root, "nfe")

    envi = etree.Element(f"{{{NFE_NS}}}enviNFe", versao="4.00")
    etree.SubElement(envi, f"{{{NFE_NS}}}idLote").text = "1"
    etree.SubElement(envi, f"{{{NFE_NS}}}indSinc").text = "1"
    envi.append(root)
    validate_signed(envi, "enviNFe")


def test_invalid_nfe_fields_raise_friendly_portuguese_labels():
    # Leading space in xNome
    root_xnome = _build_valid_nfe(dest_nome=" CLIENTE")
    with pytest.raises(FiscalSchemaValidationError) as exc_xnome:
        validate_pre_sign(root_xnome, "nfe")
    assert "Razão Social / Nome (xNome)" in exc_xnome.value.message

    # Invalid NCM
    root_ncm = _build_valid_nfe(ncm="123")
    with pytest.raises(FiscalSchemaValidationError) as exc_ncm:
        validate_pre_sign(root_ncm, "nfe")
    assert "NCM" in exc_ncm.value.message

    # xProd > 120 chars
    root_xprod = _build_valid_nfe(xprod="P" * 125)
    with pytest.raises(FiscalSchemaValidationError) as exc_xprod:
        validate_pre_sign(root_xprod, "nfe")
    assert "Descrição do Produto (xProd)" in exc_xprod.value.message


def test_cce_cancelamento_manifestacao_and_inutilizacao_pre_sign_and_errors():
    # Valid CCe
    cce_ok = _build_cce_evento()
    validate_pre_sign(cce_ok, "cce")
    assert cce_ok.find(f"{{{DS_NS}}}Signature") is None

    # Invalid CCe (< 15 chars)
    cce_bad = _build_cce_evento(xcorrecao="Curta demais")
    with pytest.raises(FiscalSchemaValidationError) as exc_cce:
        validate_pre_sign(cce_bad, "cce")
    assert "Texto da Carta de Correção (xCorrecao)" in exc_cce.value.message

    # Valid Cancelamento
    canc_ok = _build_cancelamento_evento()
    validate_pre_sign(canc_ok, "cancelamento")

    # Invalid Cancelamento (< 15 chars)
    canc_bad = _build_cancelamento_evento(xjust="Curto")
    with pytest.raises(FiscalSchemaValidationError) as exc_canc:
        validate_pre_sign(canc_bad, "cancelamento")
    assert "Justificativa (xJust)" in exc_canc.value.message

    # Valid Manifestacao 210210
    manif_ok = _build_manifestacao_evento("210210", "Ciencia da Operacao")
    validate_pre_sign(manif_ok, "manifestacao")

    # Invalid Manifestacao tpEvento
    manif_bad = _build_manifestacao_evento("999999", "Ciencia da Operacao")
    with pytest.raises(FiscalSchemaValidationError) as exc_manif:
        validate_pre_sign(manif_bad, "manifestacao")
    assert "Tipo do Evento (tpEvento)" in exc_manif.value.message

    # Valid Inutilizacao (including alphanumeric CNPJ)
    inut_ok = _build_inutilizacao()
    validate_pre_sign(inut_ok, "inutilizacao")
    assert inut_ok.find(f"{{{DS_NS}}}Signature") is None

    inut_alnum = _build_inutilizacao(cnpj="AB12C345000195")
    validate_pre_sign(inut_alnum, "inutilizacao")

    # Invalid Inutilizacao (< 15 chars)
    inut_bad = _build_inutilizacao(xjust="Curta")
    with pytest.raises(FiscalSchemaValidationError) as exc_inut:
        validate_pre_sign(inut_bad, "inutilizacao")
    assert "Justificativa (xJust)" in exc_inut.value.message


def test_env_evento_envelope_and_format_xsd_errors():
    cce = _build_cce_evento()
    _attach_real_like_signature(cce, f"ID110110{CHAVE_SAMPLE}01")
    env_evento = etree.Element(f"{{{NFE_NS}}}envEvento", versao="1.00")
    etree.SubElement(env_evento, f"{{{NFE_NS}}}idLote").text = "1"
    env_evento.append(cce)
    validate_signed(env_evento, "cce")

    # Direct unit test on format_xsd_errors across cvc patterns
    fake_errors = [
        SimpleNamespace(
            line=10,
            type_name="SCHEMAV_CVC_PATTERN_VALID",
            message="Element '{http://www.portalfiscal.inf.br/nfe}xNome': [facet 'pattern'] The value ' CLIENTE' is not accepted by the pattern '[!-ÿ]{1}[ -ÿ]{0,}[!-ÿ]{1}|[!-ÿ]{1}'.",
        ),
        SimpleNamespace(
            line=11,
            type_name="SCHEMAV_CVC_MINLENGTH_VALID",
            message="Element '{http://www.portalfiscal.inf.br/nfe}xJust': [facet 'minLength'] The value has a length of '5'; this underruns the allowed minimum length of '15'.",
        ),
        SimpleNamespace(
            line=12,
            type_name="SCHEMAV_CVC_MAXLENGTH_VALID",
            message="Element '{http://www.portalfiscal.inf.br/nfe}xProd': [facet 'maxLength'] The value has a length of '125'; this exceeds the allowed maximum length of '120'.",
        ),
        SimpleNamespace(
            line=13,
            type_name="SCHEMAV_CVC_ENUMERATION_VALID",
            message="Element '{http://www.portalfiscal.inf.br/nfe}tpEvento': [facet 'enumeration'] The value '999999' is not an element of the set {'210200', '210210'}.",
        ),
        SimpleNamespace(
            line=14,
            type_name="SCHEMAV_CVC_COMPLEX_TYPE_2_4_B",
            message="Element '{http://www.portalfiscal.inf.br/nfe}NFe': Missing child element(s). Expected is one of ( {http://www.portalfiscal.inf.br/nfe}infNFeSupl, {http://www.w3.org/2000/09/xmldsig#}Signature ).",
        ),
    ]
    summary, items = format_xsd_errors(fake_errors)
    assert len(items) == 5
    assert "Razão Social / Nome (xNome)" in summary
    assert "Justificativa (xJust)" in summary
    assert "Descrição do Produto (xProd)" in summary
    assert "Tipo do Evento (tpEvento)" in summary
    assert "Assinatura Digital (Signature)" in summary


def test_pre_sign_envi_nfe_does_not_mutate_and_thread_safe_validation():
    from concurrent.futures import ThreadPoolExecutor

    nfe = _build_valid_nfe()
    envi = etree.Element(f"{{{NFE_NS}}}enviNFe", versao="4.00")
    etree.SubElement(envi, f"{{{NFE_NS}}}idLote").text = "1"
    etree.SubElement(envi, f"{{{NFE_NS}}}indSinc").text = "1"
    envi.append(nfe)

    validate_pre_sign(envi, "enviNFe")
    assert nfe.find(f"{{{DS_NS}}}Signature") is None

    with pytest.raises(FiscalSchemaValidationError) as exc_unsigned:
        validate_signed(envi, "enviNFe")
    assert "assinatura" in exc_unsigned.value.message.lower()

    def _validate_one(_: int) -> None:
        validate_pre_sign(_build_valid_nfe(), "nfe")
        validate_pre_sign(_build_cce_evento(), "cce")
        validate_pre_sign(_build_inutilizacao(), "inutilizacao")

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(_validate_one, range(8)))


def test_signed_nfe_with_empty_or_whitespace_signature_value_fails():
    for sig_text in ("", "   \n\t "):
        root = _build_valid_nfe()
        _attach_real_like_signature(root, f"NFe{CHAVE_SAMPLE}")
        sig_val = root.find(f"{{{DS_NS}}}Signature/{{{DS_NS}}}SignatureValue")
        assert sig_val is not None
        sig_val.text = sig_text

        with pytest.raises(FiscalSchemaValidationError) as exc_info:
            validate_signed(root, "nfe")

        assert "Assinatura Digital (Signature)" in exc_info.value.message
        assert "ausente ou vazia" in exc_info.value.message
        assert exc_info.value.tag == "Signature"
        assert len(exc_info.value.errors) == 1


def test_concurrent_same_doc_type_validation_isolates_error_log():
    from concurrent.futures import ThreadPoolExecutor
    import threading

    workers = 8
    rounds_per_worker = 20
    barrier = threading.Barrier(workers)

    def _worker(worker_id: int) -> None:
        barrier.wait(timeout=10)
        for step in range(rounds_per_worker):
            mode = (worker_id + step) % 3
            if mode == 0:
                validate_pre_sign(_build_valid_nfe(), "nfe")
            elif mode == 1:
                bad_ncm = _build_valid_nfe(ncm="123")
                with pytest.raises(FiscalSchemaValidationError) as exc_info:
                    validate_pre_sign(bad_ncm, "nfe")
                assert exc_info.value.errors, "Expected non-empty Portuguese errors"
                assert "NCM" in exc_info.value.message
                assert any("NCM" in err["message"] for err in exc_info.value.errors)
            else:
                bad_xnome = _build_valid_nfe(dest_nome=" CLIENTE")
                with pytest.raises(FiscalSchemaValidationError) as exc_info:
                    validate_pre_sign(bad_xnome, "nfe")
                assert exc_info.value.errors, "Expected non-empty Portuguese errors"
                assert "Razão Social / Nome (xNome)" in exc_info.value.message
                assert any(
                    "Razão Social / Nome (xNome)" in err["message"]
                    for err in exc_info.value.errors
                )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(_worker, range(workers)))


def test_invalid_inputs_and_doc_type_raise_clear_errors():
    with pytest.raises(FiscalSchemaValidationError):
        validate_pre_sign(None, "nfe")  # type: ignore[arg-type]
    with pytest.raises(FiscalSchemaValidationError):
        validate_signed(None, "nfe")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        validate_pre_sign(_build_valid_nfe(), "desconhecido")  # type: ignore[arg-type]

