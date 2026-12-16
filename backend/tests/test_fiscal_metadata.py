import unittest
from unittest.mock import MagicMock

import httpx

# Compatibilidade entre Starlette 0.36 e HTTPX 0.28
_orig_client_init = httpx.Client.__init__


def _compat_client_init(self, *args, app=None, **kwargs):
    return _orig_client_init(self, *args, **kwargs)


httpx.Client.__init__ = _compat_client_init

from fastapi.testclient import TestClient  # noqa: E402

from app.api.dependencies import get_current_active_user  # noqa: E402
from app.api.v1.endpoints.metadata import get_model_metadata  # noqa: E402
from app.api.v1.model_dispatch import get_registry_entry  # noqa: E402
from app.main import app  # noqa: E402


def _fields_by_name(metadata_obj):
    return {field.name: field for field in metadata_obj.fields}


class TestFiscalMetadata(unittest.TestCase):
    def setUp(self):
        self.mock_user = MagicMock()
        self.mock_user.id = 1
        self.mock_user.id_empresa = 1
        self.mock_user.perfil = "admin"
        self.mock_user.permissoes = {}
        app.dependency_overrides[get_current_active_user] = lambda: self.mock_user
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_cadastros_metadata_exposes_fiscal_limits_and_sanitize_hints(self):
        meta = get_model_metadata("cadastros", current_user=self.mock_user)
        fields = _fields_by_name(meta)

        expected_max_length = {
            "cpf_cnpj": 18,
            "id_estrangeiro": 20,
            "email": 60,
            "cep": 9,
            "cidade_ibge": 7,
            "codigo_pais": 4,
        }
        for name, expected_len in expected_max_length.items():
            self.assertIn(name, fields)
            self.assertEqual(fields[name].max_length, expected_len, msg=f"cadastros.{name}.max_length")
            self.assertTrue(fields[name].fiscal_sanitize, msg=f"cadastros.{name}.fiscal_sanitize")

        expected_xml_max = {
            "nome_razao": 60,
            "fantasia": 60,
            "nome_pais": 60,
            "logradouro": 60,
            "bairro": 60,
            "cidade": 60,
            "numero": 60,
            "complemento": 60,
        }
        for name, expected_len in expected_xml_max.items():
            self.assertIn(name, fields)
            self.assertEqual(fields[name].xml_max_length, expected_len, msg=f"cadastros.{name}.xml_max_length")
            self.assertIsNone(fields[name].max_length, msg=f"cadastros.{name} must not block DB length")
            self.assertTrue(fields[name].fiscal_sanitize, msg=f"cadastros.{name}.fiscal_sanitize")

    def test_produtos_metadata_exposes_fiscal_limits_and_sanitize_hints(self):
        meta = get_model_metadata("produtos", current_user=self.mock_user)
        fields = _fields_by_name(meta)

        self.assertEqual(fields["ncm"].max_length, 10)
        self.assertEqual(fields["cest"].max_length, 9)
        self.assertEqual(fields["cnpj_fabricante"].max_length, 18)
        self.assertTrue(fields["ncm"].fiscal_sanitize)
        self.assertTrue(fields["cest"].fiscal_sanitize)

        self.assertEqual(fields["descricao"].xml_max_length, 120)
        self.assertIsNone(fields["descricao"].max_length)
        self.assertTrue(fields["descricao"].fiscal_sanitize)

        self.assertEqual(fields["sku"].xml_max_length, 60)
        self.assertIsNone(fields["sku"].max_length)
        self.assertTrue(fields["sku"].fiscal_sanitize)

    def test_empresas_metadata_exposes_fiscal_limits_and_sanitize_hints(self):
        meta = get_model_metadata("empresas", current_user=self.mock_user)
        fields = _fields_by_name(meta)

        self.assertEqual(fields["cnpj"].max_length, 18)
        self.assertEqual(fields["cep"].max_length, 9)
        self.assertEqual(fields["cidade_ibge"].max_length, 7)

        for name in ("razao", "fantasia", "logradouro", "bairro", "cidade", "numero", "complemento"):
            self.assertEqual(fields[name].xml_max_length, 60, msg=f"empresas.{name}.xml_max_length")
            self.assertIsNone(fields[name].max_length)
            self.assertTrue(fields[name].fiscal_sanitize)

    def test_pedidos_metadata_exposes_fiscal_limits_and_sanitize_hints(self):
        meta = get_model_metadata("pedidos", current_user=self.mock_user)
        fields = _fields_by_name(meta)

        self.assertEqual(fields["endereco_cep"].max_length, 9)
        self.assertEqual(fields["veiculo_placa"].max_length, 8)
        self.assertEqual(fields["veiculo_antt"].max_length, 20)

        for name in (
            "endereco_logradouro",
            "endereco_bairro",
            "endereco_cidade",
            "endereco_numero",
            "endereco_complemento",
            "volumes_especie",
            "volumes_marca",
            "volumes_numeracao",
        ):
            self.assertEqual(fields[name].xml_max_length, 60, msg=f"pedidos.{name}.xml_max_length")
            self.assertIsNone(fields[name].max_length)
            self.assertTrue(fields[name].fiscal_sanitize)

        self.assertEqual(fields["observacoes_nf"].xml_max_length, 5000)
        self.assertIsNone(fields["observacoes_nf"].max_length)
        self.assertTrue(fields["observacoes_nf"].fiscal_sanitize)

    def test_http_endpoint_serializes_fiscal_metadata_and_avoids_non_fiscal_models(self):
        res = self.client.get("/api/v1/metadata/cadastros")
        self.assertEqual(res.status_code, 200)
        payload = res.json()
        by_name = {f["name"]: f for f in payload["fields"]}
        self.assertEqual(by_name["cep"]["max_length"], 9)
        self.assertEqual(by_name["nome_razao"]["xml_max_length"], 60)
        self.assertTrue(by_name["nome_razao"]["fiscal_sanitize"])

        res_users = self.client.get("/api/v1/metadata/usuarios")
        self.assertEqual(res_users.status_code, 200)
        user_fields = {f["name"]: f for f in res_users.json()["fields"]}
        self.assertIsNone(user_fields["email"]["max_length"])
        self.assertIsNone(user_fields["email"]["fiscal_sanitize"])

    def test_fiscal_metadata_map_only_references_real_model_columns(self):
        from app.api.v1.endpoints.metadata import FISCAL_METADATA_MAP

        for model_name, field_map in FISCAL_METADATA_MAP.items():
            entry = get_registry_entry(model_name)
            self.assertIsNotNone(entry, msg=f"Missing registry entry for {model_name}")
            columns = {col.name for col in entry["model"].__table__.columns}
            for field_name in field_map:
                self.assertIn(field_name, columns, msg=f"Unknown column {model_name}.{field_name}")
