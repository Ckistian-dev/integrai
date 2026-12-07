import unittest
from unittest.mock import MagicMock, patch
from fastapi import HTTPException
from app.core.service.nfe_service import NFeService
from app.core.db.models import Empresa, EmpresaAmbienteSefazEnum, NfeInutilizacao

class TestNfeInutilizacaoService(unittest.TestCase):
    def setUp(self):
        self.mock_db = MagicMock()
        self.mock_empresa = MagicMock()
        self.mock_empresa.id = 1
        self.mock_empresa.cnpj = "12345678000195"
        self.mock_empresa.estado = "SP"
        self.mock_empresa.nfe_serie = 1
        self.mock_empresa.ambiente_sefaz = EmpresaAmbienteSefazEnum.homologacao
        self.mock_empresa.certificado_arquivo = b"fake-cert"
        self.mock_empresa.certificado_senha = "fake-password"
        self.mock_db.query(Empresa).filter().first.return_value = self.mock_empresa

    def test_valida_justificativa_curta(self):
        service = NFeService(self.mock_db, id_empresa=1)
        with self.assertRaises(HTTPException) as ctx:
            service.inutilizar_numeracao(modelo="55", serie=1, numero_inicial=1, numero_final=1, justificativa="Curta", id_usuario=1)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("15 caracteres", ctx.exception.detail)

    def test_valida_faixa_invalida(self):
        service = NFeService(self.mock_db, id_empresa=1)
        with self.assertRaises(HTTPException) as ctx:
            service.inutilizar_numeracao(modelo="55", serie=1, numero_inicial=10, numero_final=5, justificativa="Justificativa com mais de 15 caracteres", id_usuario=1)
        self.assertEqual(ctx.exception.status_code, 400)

    @patch("app.core.service.nfe_service.ComunicacaoSefaz")
    @patch("tempfile.NamedTemporaryFile")
    def test_inutilizacao_sucesso_homologado_102(self, mock_tmp, mock_sefaz_cls):
        mock_sefaz = MagicMock()
        mock_sefaz_cls.return_value = mock_sefaz
        # XML de retorno com cStat 102
        xml_retorno = """<retInutNFe xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
            <infInut>
                <cStat>102</cStat>
                <xMotivo>Inutilizacao de numero homologado</xMotivo>
                <nProt>135260000000001</nProt>
                <dhRecbto>2026-11-04T14:30:00-03:00</dhRecbto>
            </infInut>
        </retInutNFe>"""
        mock_sefaz.inutilizacao.return_value = xml_retorno.encode('utf-8')

        service = NFeService(self.mock_db, id_empresa=1)
        res = service.inutilizar_numeracao(
            modelo="55", serie=1, numero_inicial=100, numero_final=102,
            justificativa="Quebra de sequencia devido a falha de conexao", id_usuario=1
        )
        self.assertEqual(res["cstat"], "102")
        self.assertEqual(res["protocolo"], "135260000000001")
        self.assertTrue(res["sucesso"])
        self.mock_db.add.assert_called()
        self.mock_db.commit.assert_called()

    @patch("app.core.service.nfe_service.ComunicacaoSefaz")
    @patch("tempfile.NamedTemporaryFile")
    def test_inutilizacao_rejeicao_sefaz(self, mock_tmp, mock_sefaz_cls):
        mock_sefaz = MagicMock()
        mock_sefaz_cls.return_value = mock_sefaz
        # XML de retorno com cStat 206 (rejeição)
        xml_retorno = """<retInutNFe xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
            <infInut>
                <cStat>206</cStat>
                <xMotivo>Rejeicao: NF-e ja esta inutilizada na Base de Dados da SEFAZ</xMotivo>
                <dhRecbto>2026-11-04T14:30:00-03:00</dhRecbto>
            </infInut>
        </retInutNFe>"""
        mock_sefaz.inutilizacao.return_value = xml_retorno.encode('utf-8')

        service = NFeService(self.mock_db, id_empresa=1)
        res = service.inutilizar_numeracao(
            modelo="55", serie=1, numero_inicial=100, numero_final=100,
            justificativa="Tentativa de reutilizacao de numeracao cancelada", id_usuario=1
        )
        self.assertEqual(res["cstat"], "206")
        self.assertFalse(res["sucesso"])
        self.assertIn("ja esta inutilizada", res["xmotivo"])

    def test_listar_inutilizacoes(self):
        service = NFeService(self.mock_db, id_empresa=1)
        mock_query = MagicMock()
        self.mock_db.query.return_value = mock_query
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.offset.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [{"id": 1, "numero_inicial": 100}]

        resultado = service.listar_inutilizacoes(limit=10, offset=0)
        self.assertEqual(len(resultado), 1)
        self.assertEqual(resultado[0]["id"], 1)

    def test_valida_serie_limites_e_modelo_invalido(self):
        service = NFeService(self.mock_db, id_empresa=1)

        with self.assertRaises(HTTPException) as ctx_serie:
            service.inutilizar_numeracao(
                modelo="55", serie=1000, numero_inicial=1, numero_final=1,
                justificativa="Justificativa valida com mais de 15 caracteres", id_usuario=1
            )
        self.assertEqual(ctx_serie.exception.status_code, 400)

        with self.assertRaises(HTTPException) as ctx_mod:
            service.inutilizar_numeracao(
                modelo="99", serie=1, numero_inicial=1, numero_final=1,
                justificativa="Justificativa valida com mais de 15 caracteres", id_usuario=1
            )
        self.assertEqual(ctx_mod.exception.status_code, 400)

        with self.assertRaises(HTTPException) as ctx_just:
            service.inutilizar_numeracao(
                modelo="55", serie=1, numero_inicial=1, numero_final=1,
                justificativa="A" * 256, id_usuario=1
            )
        self.assertEqual(ctx_just.exception.status_code, 400)

        with self.assertRaises(HTTPException) as ctx_ano:
            service.inutilizar_numeracao(
                modelo="55", serie=1, numero_inicial=1, numero_final=1, ano=1999,
                justificativa="Justificativa valida com mais de 15 caracteres", id_usuario=1
            )
        self.assertEqual(ctx_ano.exception.status_code, 400)

    @patch("app.core.service.nfe_service.settings")
    @patch("app.core.service.nfe_service.ComunicacaoSefaz")
    @patch("tempfile.NamedTemporaryFile")
    def test_inutilizacao_serie_zero_e_ambiente_nao_producao_forca_homologacao(self, mock_tmp, mock_sefaz_cls, mock_settings):
        mock_settings.ENVIRONMENT = "development"
        self.mock_empresa.ambiente_sefaz = EmpresaAmbienteSefazEnum.producao

        mock_sefaz = MagicMock()
        mock_sefaz_cls.return_value = mock_sefaz
        xml_retorno = """<retInutNFe xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
            <infInut>
                <cStat>102</cStat>
                <xMotivo>Inutilizacao de numero homologado</xMotivo>
                <nProt>135260000000002</nProt>
                <dhRecbto>2026-11-04T14:30:00-03:00</dhRecbto>
            </infInut>
        </retInutNFe>"""
        resp = MagicMock()
        resp.status_code = 200
        resp.content = xml_retorno.encode("utf-8")
        mock_sefaz.inutilizacao.return_value = resp

        service = NFeService(self.mock_db, id_empresa=1)
        res = service.inutilizar_numeracao(
            modelo="55", serie=0, numero_inicial=6676, numero_final=6676,
            justificativa="Salto de numeracao na serie zero em homologacao", id_usuario=1
        )
        self.assertTrue(res["sucesso"])
        mock_sefaz_cls.assert_called_once()
        self.assertTrue(mock_sefaz_cls.call_args.kwargs["homologacao"])
        self.assertEqual(mock_sefaz.inutilizacao.call_args.kwargs["serie"], "0")

    @patch("app.core.service.nfe_service.ComunicacaoSefaz")
    @patch("tempfile.NamedTemporaryFile")
    def test_inutilizacao_http_500_ou_soap_fault_levanta_502_sem_persistir(self, mock_tmp, mock_sefaz_cls):
        mock_sefaz = MagicMock()
        mock_sefaz_cls.return_value = mock_sefaz

        resp_500 = MagicMock()
        resp_500.status_code = 500
        resp_500.content = b"<html>Internal Server Error</html>"
        mock_sefaz.inutilizacao.return_value = resp_500

        service = NFeService(self.mock_db, id_empresa=1)
        with self.assertRaises(HTTPException) as ctx_http:
            service.inutilizar_numeracao(
                modelo="55", serie=1, numero_inicial=6676, numero_final=6676,
                justificativa="Justificativa valida com mais de 15 caracteres", id_usuario=1
            )
        self.assertEqual(ctx_http.exception.status_code, 502)
        self.mock_db.add.assert_not_called()

        resp_fault = MagicMock()
        resp_fault.status_code = 200
        resp_fault.content = b"""<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope">
            <soap:Body>
                <soap:Fault><soap:Reason><soap:Text>Schema invalido</soap:Text></soap:Reason></soap:Fault>
            </soap:Body>
        </soap:Envelope>"""
        mock_sefaz.inutilizacao.return_value = resp_fault

        with self.assertRaises(HTTPException) as ctx_fault:
            service.inutilizar_numeracao(
                modelo="55", serie=1, numero_inicial=6676, numero_final=6676,
                justificativa="Justificativa valida com mais de 15 caracteres", id_usuario=1
            )
        self.assertEqual(ctx_fault.exception.status_code, 502)
        self.mock_db.add.assert_not_called()

    @patch("app.core.service.nfe_service.ComunicacaoSefaz")
    @patch("tempfile.NamedTemporaryFile")
    def test_inutilizacao_rejeicao_241_identifica_conflitos_no_erp(self, mock_tmp, mock_sefaz_cls):
        from app.core.db.models import Pedido

        mock_sefaz = MagicMock()
        mock_sefaz_cls.return_value = mock_sefaz
        xml_retorno = """<retInutNFe xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
            <infInut>
                <cStat>241</cStat>
                <xMotivo>Rejeicao: Um numero da faixa ja foi utilizado</xMotivo>
                <dhRecbto>2026-11-04T14:30:00-03:00</dhRecbto>
            </infInut>
        </retInutNFe>"""
        resp = MagicMock()
        resp.status_code = 200
        resp.content = xml_retorno.encode("utf-8")
        mock_sefaz.inutilizacao.return_value = resp

        pedido_conflito = Pedido(
            id=99, id_sequencial=99, id_empresa=1,
            numero_nf="6676",
            chave_acesso="41261112345678000195550020000066761123456789",
            status_sefaz="100 - Autorizado o uso da NF-e"
        )

        def query_side_effect(model_cls):
            q = MagicMock()
            if model_cls is Empresa:
                q.filter.return_value.first.return_value = self.mock_empresa
            elif model_cls is Pedido:
                q.filter.return_value.all.return_value = [pedido_conflito]
            else:
                q.filter.return_value.first.return_value = None
                q.filter.return_value.all.return_value = []
            return q

        self.mock_db.query.side_effect = query_side_effect

        service = NFeService(self.mock_db, id_empresa=1)
        res = service.inutilizar_numeracao(
            modelo="55", serie=1, numero_inicial=6676, numero_final=6676,
            justificativa="Tentativa de inutilizar nota 6676 na serie errada", id_usuario=1
        )
        self.assertEqual(res["cstat"], "241")
        self.assertFalse(res["sucesso"])
        self.assertIn("conflitos_erp", res)
        self.assertEqual(len(res["conflitos_erp"]), 1)
        self.assertEqual(res["conflitos_erp"][0]["numero_nf"], "6676")
        self.assertEqual(res["conflitos_erp"][0]["serie"], 2)

    @patch("app.core.service.nfe_service.settings")
    @patch("app.core.service.nfe_service.ComunicacaoSefaz")
    @patch("tempfile.NamedTemporaryFile")
    def test_inutilizacao_102_avanca_sequencial_em_producao(self, mock_tmp, mock_sefaz_cls, mock_settings):
        mock_settings.ENVIRONMENT = "production"
        self.mock_empresa.ambiente_sefaz = EmpresaAmbienteSefazEnum.producao
        self.mock_empresa.nfe_serie = 2
        self.mock_empresa.nfe_numero_sequencial = 6676

        mock_sefaz = MagicMock()
        mock_sefaz_cls.return_value = mock_sefaz
        xml_retorno = """<retInutNFe xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
            <infInut>
                <cStat>102</cStat>
                <xMotivo>Inutilizacao de numero homologado</xMotivo>
                <nProt>141260000000099</nProt>
                <dhRecbto>2026-11-04T14:30:00-03:00</dhRecbto>
            </infInut>
        </retInutNFe>"""
        resp = MagicMock()
        resp.status_code = 200
        resp.content = xml_retorno.encode("utf-8")
        mock_sefaz.inutilizacao.return_value = resp

        service = NFeService(self.mock_db, id_empresa=1)
        res = service.inutilizar_numeracao(
            modelo="55", serie=2, numero_inicial=6676, numero_final=6678,
            justificativa="Salto de numeracao em producao na serie 2", id_usuario=1
        )
        self.assertTrue(res["sucesso"])
        self.assertEqual(self.mock_empresa.nfe_numero_sequencial, 6679)

    def test_resolver_proximo_numero_nfe_pula_faixas_inutilizadas(self):
        from app.core.db.models import Pedido

        self.mock_empresa.nfe_serie = 2
        self.mock_empresa.nfe_numero_sequencial = 6676

        inut_homologada = NfeInutilizacao(
            id=10, id_empresa=1, modelo="55", serie=2,
            numero_inicial=6676, numero_final=6677, ano=2026,
            justificativa="Faixa inutilizada", sucesso=True
        )

        def query_side_effect(model_cls):
            q = MagicMock()
            if model_cls is Empresa:
                q.filter.return_value.first.return_value = self.mock_empresa
            elif model_cls is Pedido:
                q.filter.return_value.first.return_value = None
            elif model_cls is NfeInutilizacao:
                # Retorna inutilização quando o sequencial estiver na faixa 6676-6677
                def filter_side_effect(*args, **kwargs):
                    sub = MagicMock()
                    if self.mock_empresa.nfe_numero_sequencial in (6676, 6677):
                        sub.first.return_value = inut_homologada
                    else:
                        sub.first.return_value = None
                    return sub
                q.filter.side_effect = filter_side_effect
            return q

        self.mock_db.query.side_effect = query_side_effect

        service = NFeService(self.mock_db, id_empresa=1)
        proximo = service._resolver_proximo_numero_nfe(self.mock_empresa, serie_nf=2)
        self.assertEqual(proximo, 6678)
        self.assertEqual(self.mock_empresa.nfe_numero_sequencial, 6678)

    @patch("app.core.service.nfe_service.settings")
    @patch("app.core.service.nfe_service.ComunicacaoSefaz")
    @patch("tempfile.NamedTemporaryFile")
    def test_inutilizacao_102_em_homologacao_no_servidor_producao_nao_avanca_sequencial(self, mock_tmp, mock_sefaz_cls, mock_settings):
        mock_settings.ENVIRONMENT = "production"
        self.mock_empresa.ambiente_sefaz = EmpresaAmbienteSefazEnum.homologacao
        self.mock_empresa.nfe_serie = 1
        self.mock_empresa.nfe_numero_sequencial = 6676

        mock_sefaz = MagicMock()
        mock_sefaz_cls.return_value = mock_sefaz
        xml_retorno = """<retInutNFe xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
            <infInut>
                <cStat>102</cStat>
                <xMotivo>Inutilizacao de numero homologado</xMotivo>
                <nProt>141260000000100</nProt>
                <dhRecbto>2026-11-04T14:30:00-03:00</dhRecbto>
            </infInut>
        </retInutNFe>"""
        resp = MagicMock()
        resp.status_code = 200
        resp.content = xml_retorno.encode("utf-8")
        mock_sefaz.inutilizacao.return_value = resp

        service = NFeService(self.mock_db, id_empresa=1)
        res = service.inutilizar_numeracao(
            modelo="55", serie=1, numero_inicial=6676, numero_final=6676,
            justificativa="Teste de homologacao em servidor producao", id_usuario=1
        )
        self.assertTrue(res["sucesso"])
        self.assertEqual(self.mock_empresa.nfe_numero_sequencial, 6676)

    @patch("app.core.service.nfe_service.ComunicacaoSefaz")
    @patch("tempfile.NamedTemporaryFile")
    def test_inutilizacao_xml_malformado_ou_sem_cstat_levanta_502_sem_persistir(self, mock_tmp, mock_sefaz_cls):
        mock_sefaz = MagicMock()
        mock_sefaz_cls.return_value = mock_sefaz

        resp_malformado = MagicMock()
        resp_malformado.status_code = 200
        resp_malformado.content = b"<retInutNFe><quebrado"
        mock_sefaz.inutilizacao.return_value = resp_malformado

        service = NFeService(self.mock_db, id_empresa=1)
        with self.assertRaises(HTTPException) as ctx1:
            service.inutilizar_numeracao(
                modelo="55", serie=1, numero_inicial=6676, numero_final=6676,
                justificativa="Justificativa valida com mais de 15 caracteres", id_usuario=1
            )
        self.assertEqual(ctx1.exception.status_code, 502)
        self.mock_db.add.assert_not_called()

        resp_sem_cstat = MagicMock()
        resp_sem_cstat.status_code = 200
        resp_sem_cstat.content = b"<retInutNFe><infInut><xMotivo>Sem status</xMotivo></infInut></retInutNFe>"
        mock_sefaz.inutilizacao.return_value = resp_sem_cstat

        with self.assertRaises(HTTPException) as ctx2:
            service.inutilizar_numeracao(
                modelo="55", serie=1, numero_inicial=6676, numero_final=6676,
                justificativa="Justificativa valida com mais de 15 caracteres", id_usuario=1
            )
        self.assertEqual(ctx2.exception.status_code, 502)
        self.mock_db.add.assert_not_called()

    def test_sqlite_queries_reais_resolver_sequencial_e_conflitos_241(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from app.core.db.models import Base, Pedido, Cadastro, EstadoEnum, EmpresaCRTEnum, PedidoSituacaoEnum

        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(
            bind=engine,
            tables=[Empresa.__table__, Cadastro.__table__, Pedido.__table__, NfeInutilizacao.__table__]
        )
        Session = sessionmaker(bind=engine)
        db = Session()
        try:
            emp = Empresa(
                id=1, id_sequencial=1, cnpj="12345678000195", razao="Talatto Teste",
                cep="80000-000", estado=EstadoEnum.PR, crt=EmpresaCRTEnum.simples_nacional,
                nfe_serie=2, nfe_numero_sequencial=6675,
                certificado_arquivo=b"fake-cert", certificado_senha="fake-password",
                ambiente_sefaz=EmpresaAmbienteSefazEnum.producao
            )
            cli = Cadastro(id=1, id_sequencial=1, id_empresa=1, nome_razao="Cliente Teste", cpf_cnpj="12345678909")
            ped_6675 = Pedido(
                id=10, id_sequencial=10, id_empresa=1, id_cliente=1,
                situacao=PedidoSituacaoEnum.expedicao,
                numero_nf="6675", status_sefaz="100 - Autorizado o uso da NF-e",
                chave_acesso="41261112345678000195550020000066751123456789"
            )
            ped_nfce_6676 = Pedido(
                id=11, id_sequencial=11, id_empresa=1, id_cliente=1,
                situacao=PedidoSituacaoEnum.expedicao,
                numero_nf="6676", status_sefaz="100 - Autorizado",
                chave_acesso="41261112345678000195650010000066761123456789"
            )
            inut_6676_6677_s2 = NfeInutilizacao(
                id=1, id_empresa=1, modelo="55", serie=2,
                numero_inicial=6676, numero_final=6677, ano=2026,
                justificativa="Salto de numeracao homologado", sucesso=True, cstat="102"
            )
            inut_6678_s1 = NfeInutilizacao(
                id=2, id_empresa=1, modelo="55", serie=1,
                numero_inicial=6678, numero_final=6678, ano=2026,
                justificativa="Outra serie nao deve bloquear serie 2", sucesso=True, cstat="102"
            )
            inut_6678_rejeitada = NfeInutilizacao(
                id=3, id_empresa=1, modelo="55", serie=2,
                numero_inicial=6678, numero_final=6678, ano=2026,
                justificativa="Tentativa rejeitada nao deve bloquear", sucesso=False, cstat="241"
            )
            db.add_all([emp, cli, ped_6675, ped_nfce_6676, inut_6676_6677_s2, inut_6678_s1, inut_6678_rejeitada])
            db.commit()

            service = NFeService(db, id_empresa=1)
            # 6675 usado em pedido, 6676-6677 inutilizados na serie 2, 6678 livre na serie 2
            proximo = service._resolver_proximo_numero_nfe(emp, serie_nf=2)
            self.assertEqual(proximo, 6678)
            self.assertEqual(emp.nfe_numero_sequencial, 6678)

            # Conflitos para modelo 55 devem ignorar ped_nfce_6676 (modelo 65) e incluir ped_6675 (modelo 55, serie 2)
            conflitos = service._buscar_conflitos_inutilizacao_erp(6675, 6676, modelo_codigo="55")
            self.assertEqual(len(conflitos), 1)
            self.assertEqual(conflitos[0]["numero_nf"], "6675")
            self.assertEqual(conflitos[0]["serie"], 2)
        finally:
            db.close()
