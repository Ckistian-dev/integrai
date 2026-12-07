import unittest
from datetime import datetime
from app.core.db.models import NfeInutilizacao, Empresa, Usuario

class TestNfeInutilizacaoModel(unittest.TestCase):
    def test_model_fields_and_tablename(self):
        self.assertEqual(NfeInutilizacao.__tablename__, "nfe_inutilizacoes")
        
        agora = datetime.utcnow()
        inut = NfeInutilizacao(
            id_empresa=1,
            id_usuario=2,
            modelo="55",
            serie=1,
            numero_inicial=100,
            numero_final=105,
            ano=2026,
            justificativa="Quebra de numeracao por falha de transmissao",
            cstat="102",
            xmotivo="Inutilizacao de numero homologado",
            protocolo="135260000000001",
            data_recebimento=agora,
            xml_retorno="<retInutNFe/>",
            sucesso=True,
            created_at=agora
        )
        self.assertEqual(inut.id_empresa, 1)
        self.assertEqual(inut.id_usuario, 2)
        self.assertEqual(inut.modelo, "55")
        self.assertEqual(inut.serie, 1)
        self.assertEqual(inut.numero_inicial, 100)
        self.assertEqual(inut.numero_final, 105)
        self.assertEqual(inut.ano, 2026)
        self.assertEqual(inut.justificativa, "Quebra de numeracao por falha de transmissao")
        self.assertEqual(inut.xml_retorno, "<retInutNFe/>")
        self.assertTrue(inut.sucesso)
        self.assertEqual(inut.cstat, "102")
        self.assertEqual(inut.xmotivo, "Inutilizacao de numero homologado")
        self.assertEqual(inut.protocolo, "135260000000001")
        self.assertEqual(inut.data_recebimento, agora)
        self.assertEqual(inut.created_at, agora)

    def test_model_defaults(self):
        inut = NfeInutilizacao()
        self.assertEqual(inut.modelo, "55")
        self.assertEqual(inut.serie, 1)
        self.assertFalse(inut.sucesso)

    def test_empresa_update_schema_preserves_nfe_and_nfce_serie(self):
        from pydantic import ValidationError
        from app.core.db.schemas import EmpresaUpdate

        payload = EmpresaUpdate(nfe_serie=3, nfce_serie=0)
        self.assertEqual(payload.nfe_serie, 3)
        self.assertEqual(payload.nfce_serie, 0)

        with self.assertRaises(ValidationError):
            EmpresaUpdate(nfe_serie=-1)

        with self.assertRaises(ValidationError):
            EmpresaUpdate(nfe_serie=1000)

    def test_empresa_base_validates_serie_bounds(self):
        from pydantic import ValidationError
        from app.core.db.schemas import EmpresaBase

        base_ok = EmpresaBase(cnpj="12345678000195", razao="Empresa Teste", cep="80000-000", nfe_serie=0, nfce_serie=999)
        self.assertEqual(base_ok.nfe_serie, 0)
        self.assertEqual(base_ok.nfce_serie, 999)

        with self.assertRaises(ValidationError):
            EmpresaBase(cnpj="12345678000195", razao="Empresa Teste", cep="80000-000", nfe_serie=-1)

        with self.assertRaises(ValidationError):
            EmpresaBase(cnpj="12345678000195", razao="Empresa Teste", cep="80000-000", nfce_serie=1000)
