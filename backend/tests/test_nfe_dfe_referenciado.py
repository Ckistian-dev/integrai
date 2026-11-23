import unittest
from unittest.mock import MagicMock
from lxml import etree
from app.core.service.nfe_service import NFeService
from app.core.db import models
from app.core.db.models import RegraTipoOperacaoEnum

class TestNFeDFeReferenciado(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.service = NFeService.__new__(NFeService)
        self.service.db = self.db
        self.service.id_empresa = 1

    def test_inject_dfe_referenciado_devolucao(self):
        """Testa injeção de DFeReferenciado no det e remoção de NFref no ide para devolução."""
        xml_template = """
        <NFe xmlns="http://www.portalfiscal.inf.br/nfe">
            <infNFe versao="4.00" Id="NFe12345">
                <ide>
                    <cUF>41</cUF>
                    <finNFe>4</finNFe>
                    <NFref>
                        <refNFe>41261047515765000128550050000066431567125223</refNFe>
                    </NFref>
                </ide>
                <det nItem="1">
                    <prod>
                        <cProd>61-6</cProd>
                        <xProd>PAINEL RIPADO</xProd>
                    </prod>
                    <imposto></imposto>
                </det>
            </infNFe>
        </NFe>
        """
        root = etree.fromstring(xml_template.encode('utf-8'))
        pedido = MagicMock()
        pedido.tipo_operacao = RegraTipoOperacaoEnum.devolucao_entrada
        pedido.chave_nfe_referencia = "41261047515765000128550050000066431567125223"

        # Mock ref_db in database
        ref_db = MagicMock()
        ref_db.xml_autorizado = """
        <nfeProc xmlns="http://www.portalfiscal.inf.br/nfe">
            <NFe>
                <infNFe>
                    <det nItem="1">
                        <prod><cProd>61-6</cProd></prod>
                    </det>
                </infNFe>
            </NFe>
        </nfeProc>
        """
        self.db.query.return_value.filter.return_value.first.return_value = ref_db

        self.service._inject_dfe_referenciado(root, pedido, fin_nfe=4)

        # 1. Verifica remoção do NFref do cabeçalho
        nfrefs = root.xpath('//*[local-name()="ide"]/*[local-name()="NFref"]')
        self.assertEqual(len(nfrefs), 0)

        # 2. Verifica adição do DFeReferenciado no det
        dfe_refs = root.xpath('//*[local-name()="det"]/*[local-name()="DFeReferenciado"]')
        self.assertEqual(len(dfe_refs), 1)

        chave_elem = dfe_refs[0].xpath('.//*[local-name()="chaveAcesso"]')
        nitem_elem = dfe_refs[0].xpath('.//*[local-name()="nItem"]')
        self.assertEqual(chave_elem[0].text, "41261047515765000128550050000066431567125223")
        self.assertEqual(nitem_elem[0].text, "1")

    def test_inject_dfe_referenciado_venda_normal_nao_injeta(self):
        """Testa que venda normal (finNFe=1) não sofre injeção de DFeReferenciado."""
        xml_template = """
        <NFe xmlns="http://www.portalfiscal.inf.br/nfe">
            <infNFe versao="4.00" Id="NFe12345">
                <ide>
                    <finNFe>1</finNFe>
                </ide>
                <det nItem="1">
                    <prod><cProd>10</cProd></prod>
                </det>
            </infNFe>
        </NFe>
        """
        root = etree.fromstring(xml_template.encode('utf-8'))
        pedido = MagicMock()
        pedido.tipo_operacao = RegraTipoOperacaoEnum.venda_mercadoria
        pedido.chave_nfe_referencia = None

        self.service._inject_dfe_referenciado(root, pedido, fin_nfe=1)

        dfe_refs = root.xpath('//*[local-name()="DFeReferenciado"]')
        self.assertEqual(len(dfe_refs), 0)

if __name__ == '__main__':
    unittest.main()

