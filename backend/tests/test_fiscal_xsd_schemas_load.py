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
