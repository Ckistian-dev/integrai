import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

import httpx
from fastapi import APIRouter
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

_orig_client_init = None


def _compat_client_init(self, *args, app=None, **kwargs):
    return _orig_client_init(self, *args, **kwargs)


def setUpModule():
    global _orig_client_init
    _orig_client_init = httpx.Client.__init__
    httpx.Client.__init__ = _compat_client_init


def tearDownModule():
    if _orig_client_init is not None:
        httpx.Client.__init__ = _orig_client_init


from fastapi.testclient import TestClient  # noqa: E402

from app.api.dependencies import get_current_active_user  # noqa: E402
from app.api.v1.endpoints.nfe import (  # noqa: E402
    CancelarNFeRequest,
    CorrigirNFeRequest,
    InutilizarNFeRequest,
)
from app.core.db import models, schemas  # noqa: E402
from app.core.db.database import get_db  # noqa: E402
from app.fiscal.exceptions import FiscalValidationError  # noqa: E402
from app.main import app  # noqa: E402


def _make_sqlite_cadastro_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    models.Cadastro.__table__.create(bind=engine)
    Session = sessionmaker(bind=engine)
    return Session()


class TestFiscalApiBorder(unittest.TestCase):
    def setUp(self):
        self.mock_user = MagicMock()
        self.mock_user.id = 1
        self.mock_user.id_empresa = 1
        self.mock_user.perfil = "admin"
        self.mock_user.permissoes = {}
        app.dependency_overrides[get_current_active_user] = lambda: self.mock_user
        app.dependency_overrides[get_db] = lambda: MagicMock()
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    # 1. NFe event endpoints & schemas
    @patch("app.core.service.nfe_service.NFeService.cancelar_nfe")
    def test_cancelar_nfe_rejects_blank_or_oversized_and_sanitizes(self, mock_cancelar):
        mock_cancelar.return_value = {"success": True, "status": "135"}

        res_blank = self.client.post(
            "/api/v1/nfe/cancelar/10",
            json={"justificativa": " " * 15},
        )
        self.assertIn(res_blank.status_code, (400, 422))
        mock_cancelar.assert_not_called()

        res_short_after_clean = self.client.post(
            "/api/v1/nfe/cancelar/10",
            json={"justificativa": "curto\n\t\xa0🔥   "},
        )
        self.assertIn(res_short_after_clean.status_code, (400, 422))
        mock_cancelar.assert_not_called()

        res_over = self.client.post(
            "/api/v1/nfe/cancelar/10",
            json={"justificativa": "X" * 256},
        )
        self.assertIn(res_over.status_code, (400, 422))
        mock_cancelar.assert_not_called()

        res_ok = self.client.post(
            "/api/v1/nfe/cancelar/10",
            json={"justificativa": "  Cancelamento\r\npor “erro”\tno pedido 🔥  "},
        )
        self.assertEqual(res_ok.status_code, 200)
        mock_cancelar.assert_called_once_with(10, 'Cancelamento por "erro" no pedido')

    @patch("app.core.service.nfe_service.NFeService.corrigir_nfe")
    def test_corrigir_nfe_rejects_blank_or_oversized_and_sanitizes(self, mock_corrigir):
        mock_corrigir.return_value = {"success": True, "status": "135"}

        res_blank = self.client.post(
            "/api/v1/nfe/corrigir/10",
            json={"correcao": " " * 15},
        )
        self.assertIn(res_blank.status_code, (400, 422))
        mock_corrigir.assert_not_called()

        res_over = self.client.post(
            "/api/v1/nfe/corrigir/10",
            json={"correcao": "X" * 1001},
        )
        self.assertIn(res_over.status_code, (400, 422))
        mock_corrigir.assert_not_called()

        res_ok = self.client.post(
            "/api/v1/nfe/corrigir/10",
            json={"correcao": "  Corrige\r\nCFOP\tem item 1\xa0😀  "},
        )
        self.assertEqual(res_ok.status_code, 200)
        mock_corrigir.assert_called_once_with(10, "Corrige; CFOP; em item 1")

    @patch("app.core.service.nfe_service.NFeService.inutilizar_numeracao")
    def test_inutilizar_nfe_rejects_blank_and_sanitizes(self, mock_inut):
        mock_inut.return_value = {"sucesso": True, "cstat": "102"}

        res_blank = self.client.post(
            "/api/v1/nfe/inutilizar",
            json={
                "modelo": "55",
                "serie": 1,
                "numero_inicial": 1,
                "numero_final": 1,
                "justificativa": " " * 15,
            },
        )
        self.assertIn(res_blank.status_code, (400, 422))
        mock_inut.assert_not_called()

        res_ok = self.client.post(
            "/api/v1/nfe/inutilizar",
            json={
                "modelo": "55",
                "serie": 1,
                "numero_inicial": 1,
                "numero_final": 1,
                "justificativa": "  Salto\r\nde numeracao\tna serie 1 🔥 ",
            },
        )
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(
            mock_inut.call_args.kwargs["justificativa"],
            "Salto de numeracao na serie 1",
        )

    def test_global_fiscal_validation_error_handler_returns_400(self):
        test_router = APIRouter()

        @test_router.get("/_test-fiscal-validation-error")
        def _raise_fiscal():
            raise FiscalValidationError("Campo inválido na borda", field="xJust", tag="xJust")

        routes_before = len(app.router.routes)
        app.include_router(test_router)
        try:
            res = self.client.get("/_test-fiscal-validation-error")
            self.assertEqual(res.status_code, 400)
            self.assertEqual(res.json()["detail"], "Campo inválido na borda")
        finally:
            del app.router.routes[routes_before:]

    # 2. EmpresaCreate / EmpresaUpdate & FieldMetadata & FiscalBaseModel
    def test_empresa_create_and_update_validate_cnpj_and_cep(self):
        # Invalid CNPJ check-digit
        with self.assertRaises(ValidationError):
            schemas.EmpresaCreate(cnpj="12345678000100", razao="EMPRESA TESTE", cep="80020-310")

        # Dummy zero CNPJ rejected on Create
        with self.assertRaises(ValidationError):
            schemas.EmpresaCreate(cnpj="00000000000000", razao="EMPRESA TESTE", cep="80020-310")

        # Invalid CEP
        with self.assertRaises(ValidationError):
            schemas.EmpresaCreate(cnpj="12345678000195", razao="EMPRESA TESTE", cep="123")

        # Valid alphanumeric CNPJ accepted
        emp_alnum = schemas.EmpresaCreate(
            cnpj="12.ABC.345/0001-88",
            razao="  Empresa\xa0Alfanumérica 🔥  ",
            cep="80020-310",
        )
        self.assertEqual(emp_alnum.razao, "Empresa Alfanumérica")
        self.assertEqual(emp_alnum.cep, "80020-310")

        # Partial EmpresaUpdate keeps working
        upd_partial = schemas.EmpresaUpdate(nfe_serie=3)
        self.assertEqual(upd_partial.nfe_serie, 3)

        # Invalid CNPJ / CEP rejected on EmpresaUpdate
        with self.assertRaises(ValidationError):
            schemas.EmpresaUpdate(cnpj="12345678000100")
        with self.assertRaises(ValidationError):
            schemas.EmpresaUpdate(cep="999")

        # Valid alphanumeric CNPJ accepted on EmpresaUpdate
        upd_alnum = schemas.EmpresaUpdate(cnpj="12ABC345000188", razao="  Nova\tRazão  ")
        self.assertEqual(upd_alnum.cnpj, "12ABC345000188")
        self.assertEqual(upd_alnum.razao, "Nova Razão")

        # EmpresaBase still accepts dummy zero CNPJ for legacy DB/response compatibility
        base_legacy = schemas.EmpresaBase(cnpj="00000000000000", razao="LEGACY", cep="80000-000")
        self.assertEqual(base_legacy.cnpj, "00000000000000")

    def test_fiscal_base_model_field_metadata_and_update_schemas_strip_and_clean(self):
        self.assertTrue(issubclass(schemas.EmpresaCreate, schemas.FiscalBaseModel))
        self.assertTrue(issubclass(schemas.EmpresaUpdate, schemas.FiscalBaseModel))
        self.assertTrue(issubclass(schemas.CadastroUpdate, schemas.FiscalBaseModel))
        self.assertTrue(issubclass(schemas.ProdutoUpdate, schemas.FiscalBaseModel))
        self.assertTrue(issubclass(schemas.PedidoUpdate, schemas.FiscalBaseModel))

        meta = schemas.FieldMetadata(
            name="cep",
            label="CEP",
            type="text",
            required=True,
            max_length=9,
            xml_max_length=8,
            fiscal_sanitize=True,
        )
        self.assertEqual(meta.max_length, 9)
        self.assertEqual(meta.xml_max_length, 8)
        self.assertTrue(meta.fiscal_sanitize)

        cad_upd = schemas.CadastroUpdate(
            nome_razao="  João\r\nda\tSilva\xa0😀  ",
            logradouro="  Rua\u2013Teste  ",
        )
        self.assertEqual(cad_upd.nome_razao, "João da Silva")
        self.assertEqual(cad_upd.logradouro, "Rua-Teste")

        prod_upd = schemas.ProdutoUpdate(descricao="  Produto\xa0“Premium”\nTeste 🚀  ")
        self.assertEqual(prod_upd.descricao, 'Produto "Premium" Teste')

        ped_upd = schemas.PedidoUpdate(observacoes_nf="  Linha 1\r\nLinha 2\t🔥  ")
        self.assertEqual(ped_upd.observacoes_nf, "Linha 1; Linha 2")

        cancel_req = CancelarNFeRequest(justificativa="  Justificativa\tcom\xa0espacos extras  ")
        self.assertEqual(cancel_req.justificativa, "Justificativa com espacos extras")

        corr_req = CorrigirNFeRequest(correcao="  Linha 1\nLinha 2 com tamanho minimo  ")
        self.assertEqual(corr_req.correcao, "Linha 1; Linha 2 com tamanho minimo")

        inut_req = InutilizarNFeRequest(
            modelo="55",
            serie=1,
            numero_inicial=1,
            numero_final=2,
            justificativa="  Inutilizacao\tcom   espacos suficientes  ",
        )
        self.assertEqual(inut_req.justificativa, "Inutilizacao com espacos suficientes")

    # 3. CadastroCreate / ProdutoCreate long text preservation & generic.py border
    def test_cadastro_and_produto_preserve_long_names_while_sanitizing(self):
        long_name = "EMPRESA COM RAZAO SOCIAL MUITO LONGA PARA TESTE DE PRESERVACAO NO BANCO " + ("X" * 30)
        long_street = "AVENIDA PRESIDENTE GETULIO VARGAS COM COMPLEMENTO EXTENSO NO CADASTRO " + ("Y" * 20)
        cad = schemas.CadastroCreate(
            tipo_pessoa=models.CadastroTipoPessoaEnum.juridica,
            cpf_cnpj="12.345.678/0001-95",
            nome_razao=f"  {long_name}\x07\xa0🔥  ",
            cep="80020-310",
            estado=models.EstadoEnum.PR,
            logradouro=f"  {long_street}\t  ",
        )
        self.assertGreater(len(cad.nome_razao), 60)
        self.assertEqual(cad.nome_razao, long_name)
        self.assertGreater(len(cad.logradouro), 60)
        self.assertEqual(cad.logradouro, long_street)

        long_desc = "DESCRICAO DE PRODUTO BEM DETALHADA COM MAIS DE CENTO E VINTE CARACTERES PARA GARANTIR QUE NAO TRUNCA NO ERP " + ("Z" * 40)
        prod = schemas.ProdutoCreate(
            sku="  SKU-001\xa0 ",
            descricao=f"  {long_desc}\r\n🔥  ",
        )
        self.assertEqual(prod.sku, "SKU-001")
        self.assertGreater(len(prod.descricao), 120)
        self.assertEqual(prod.descricao, long_desc)

    def test_generic_cadastros_create_and_update_preserve_long_name_and_normalize_duplicate_lookup(self):
        db = _make_sqlite_cadastro_session()
        try:
            app.dependency_overrides[get_db] = lambda: db
            existing = models.Cadastro(
                id_empresa=1,
                id_sequencial=1,
                tipo_pessoa=models.CadastroTipoPessoaEnum.juridica,
                cpf_cnpj="12.345.678/0001-95",
                nome_razao="EMPRESA EXISTENTE",
                tipo_cadastro=models.CadastroTipoCadastroEnum.cliente,
                cep="80020-310",
                estado=models.EstadoEnum.PR,
            )
            db.add(existing)
            db.commit()

            # Duplicate lookup catches unformatted CNPJ against formatted DB row
            res_dup = self.client.post(
                "/api/v1/generic/cadastros",
                json={
                    "tipo_pessoa": "juridica",
                    "cpf_cnpj": "12345678000195",
                    "nome_razao": "DUPLICADO",
                    "cep": "80020310",
                    "estado": "PR",
                },
            )
            self.assertEqual(res_dup.status_code, 400)
            self.assertIn("Já existe um cadastro", res_dup.json()["detail"])

            # Valid create with >60 chars nome_razao + control chars/NBSP/emoji
            long_razao = "RAZAO SOCIAL LONGA COM MAIS DE SESSENTA CARACTERES PRESERVADA NO CADASTRO"
            res_ok = self.client.post(
                "/api/v1/generic/cadastros",
                json={
                    "tipo_pessoa": "juridica",
                    "cpf_cnpj": "12ABC345000188",
                    "nome_razao": f"  {long_razao}\x07\xa0🔥  ",
                    "cep": "80020-310",
                    "estado": "PR",
                    "logradouro": "  Rua\tTeste\xa0Longa  " + ("L" * 60),
                },
            )
            self.assertEqual(res_ok.status_code, 200, res_ok.text)
            body = res_ok.json()
            self.assertEqual(body["nome_razao"], long_razao)
            self.assertGreater(len(body["nome_razao"]), 60)
            self.assertGreater(len(body["logradouro"]), 60)

            created_id = body["id"]
            # Update cannot steal formatted CNPJ from existing id=1
            res_upd_dup = self.client.put(
                f"/api/v1/generic/cadastros/{created_id}",
                json={"cpf_cnpj": "12345678000195"},
            )
            self.assertEqual(res_upd_dup.status_code, 400)

            # Update own record sanitizes strings cleanly
            res_upd_ok = self.client.put(
                f"/api/v1/generic/cadastros/{created_id}",
                json={"fantasia": "  Fantasia\r\nLimpa\xa0😀  "},
            )
            self.assertEqual(res_upd_ok.status_code, 200, res_upd_ok.text)
            self.assertEqual(res_upd_ok.json()["fantasia"], "FANTASIA LIMPA")
        finally:
            db.close()

    # 4. Consolidated service normalizers smoke tests
    def test_consolidated_service_normalizers(self):
        from app.api.v1.endpoints.intelipost import _normalize_intelipost_text
        from app.core.service.magento_service import MagentoService
        from app.core.service.meli_service import MeliService
        from app.core.service.tiktok_service import TiktokService

        self.assertEqual(_normalize_intelipost_text("  Sa\u0303o   Paulo  "), "SAO PAULO")
        self.assertEqual(MagentoService._normalize_text("Cartão Crédito / PIX!"), "cartao credito pix")
        self.assertEqual(MeliService._clean_address_value("  Rua\r\nTeste\xa0🔥  "), "Rua Teste")
        self.assertEqual(MeliService._clean_cep("80020-310"), "80020310")
        self.assertEqual(MeliService._normalize_uf("Paraná"), models.EstadoEnum.PR)
        self.assertEqual(TiktokService._normalize_uf("BR-São Paulo"), "SP")

    def test_legacy_over_length_read_schemas_raw_excluded_fields_and_newline_preservation(self):
        now = datetime(2026, 12, 17, 10, 0, 0)

        emp_read = schemas.Empresa(
            id=1,
            cnpj="12345678000195",
            razao="EMPRESA LEGADA " + ("R" * 80),
            cep="80020-310",
            cidade_ibge="4106902999",
            criado_em=now,
        )
        self.assertEqual(emp_read.cidade_ibge, "4106902999")
        self.assertGreater(len(emp_read.razao), 60)

        cad_read = schemas.Cadastro(
            id=1,
            id_empresa=1,
            nome_razao="CLIENTE LEGADO " + ("C" * 80),
            cpf_cnpj="123456789012345678901",
            email="legado@" + ("a" * 70) + ".com",
            cidade_ibge="4106902999",
            criado_em=now,
        )
        self.assertGreater(len(cad_read.cpf_cnpj), 18)
        self.assertGreater(len(cad_read.email), 60)
        self.assertGreater(len(cad_read.cidade_ibge), 7)

        prod_read = schemas.Produto(
            id=1,
            id_empresa=1,
            sku="SKU-LEGADO",
            descricao="PRODUTO LEGADO " + ("P" * 130),
            ncm="8471.30.12.999",
            cest="12.345.67.890",
            cnpj_fabricante="12345678901234567890",
            criado_em=now,
        )
        self.assertGreater(len(prod_read.ncm), 10)
        self.assertGreater(len(prod_read.cest), 9)
        self.assertGreater(len(prod_read.cnpj_fabricante), 18)

        ped_read = schemas.Pedido(
            id=1,
            id_empresa=1,
            veiculo_placa="PLACA-LEGADA-123",
            veiculo_antt="ANTT-LEGADO-" + ("X" * 20),
            endereco_cep="80020-310-999",
            criado_em=now,
        )
        self.assertGreater(len(ped_read.veiculo_placa), 8)
        self.assertGreater(len(ped_read.veiculo_antt), 20)
        self.assertGreater(len(ped_read.endereco_cep), 9)

        # _FISCAL_RAW_EXCLUDED_FIELDS keep raw chars (emojis, symbols, XML) untouched by SEFAZ filter
        raw_pass = "Senha#🚀\t!"
        raw_logo = "https://cdn.example.com/logo?a=1&b=🚀"
        raw_xml = "<nfeProc><infNFe>🚀\nLinha</infNFe></nfeProc>"
        emp_upd = schemas.EmpresaUpdate(certificado_senha=raw_pass, url_logo=raw_logo)
        self.assertEqual(emp_upd.certificado_senha, raw_pass)
        self.assertEqual(emp_upd.url_logo, raw_logo)
        ped_upd_raw = schemas.PedidoUpdate(xml_autorizado=raw_xml)
        self.assertEqual(ped_upd_raw.xml_autorizado, raw_xml)
        self.assertEqual(schemas.sanitize_fiscal_field_value("certificado_senha", raw_pass), raw_pass)
        self.assertEqual(schemas.sanitize_fiscal_field_value("url_logo", raw_logo), raw_logo)
        self.assertEqual(schemas.sanitize_fiscal_field_value("xml_autorizado", raw_xml), raw_xml)

        # Preserve \n on observacao / observacoes while sanitizing each line
        ped_obs = schemas.PedidoUpdate(observacao="  Linha 1\xa0🚀\n\n  Linha 2\t“Ok”  ")
        self.assertEqual(ped_obs.observacao, 'Linha 1\nLinha 2 "Ok"')
        imp_obs = schemas.ProcessoImportacaoUpdate(observacoes="  Obs A\r\nObs B 🔥  ")
        self.assertEqual(imp_obs.observacoes, "Obs A\nObs B")


if __name__ == "__main__":
    unittest.main()
