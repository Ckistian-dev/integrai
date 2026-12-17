import unittest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.db import models
from app.core.db.database import Base
from app.core.db.sync import backfill_corrupted_pedido_itens


class TestBackfillCorruptedPedidoItens(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=self.engine)

        with Session(bind=self.engine) as session:
            emp = models.Empresa(
                id=1,
                fantasia="Talatto",
                razao="Talatto Ltda",
                cnpj="11111111000111",
                cep="14400-000",
                estado=models.EstadoEnum.SP,
            )
            session.add(emp)
            session.flush()

            prod1 = models.Produto(
                id=10,
                id_sequencial=501,
                id_empresa=1,
                sku="SKU-501",
                descricao="Produto Oficial 501",
            )
            prod2 = models.Produto(
                id=20,
                id_sequencial=502,
                id_empresa=1,
                sku="SKU-502",
                descricao="Produto Oficial 502",
            )
            session.add_all([prod1, prod2])

            # 1. Pedido corrompido pelo ProgramacaoPedidoModal (igual ao #8768)
            ped_corrompido = models.Pedido(
                id=100,
                id_sequencial=8768,
                id_empresa=1,
                situacao=models.PedidoSituacaoEnum.embalagem,
                itens=[
                    {
                        "id_produto": 501,
                        "descricao": "Erro ao carregar produto",
                        "quantidade": 1,
                        "numero_a_produzir": 1,
                        "numero_a_retirar": 0,
                        "temEstoque": False,
                        "estoqueOpcoes": [],
                        "retiradasSelecionadas": {},
                    }
                ],
            )
            # 2. Pedido com descricao vazia e sem sku
            ped_sem_desc = models.Pedido(
                id=101,
                id_sequencial=8769,
                id_empresa=1,
                situacao=models.PedidoSituacaoEnum.producao,
                itens=[
                    {
                        "id_produto": 502,
                        "descricao": "",
                        "quantidade": 2,
                    }
                ],
            )
            # 3. Pedido saudável que não deve ser alterado
            ped_ok = models.Pedido(
                id=102,
                id_sequencial=8770,
                id_empresa=1,
                situacao=models.PedidoSituacaoEnum.embalagem,
                itens=[
                    {
                        "id_produto": 501,
                        "sku": "SKU-501",
                        "descricao": "Descrição Customizada OK",
                        "quantidade": 3,
                    }
                ],
            )
            # 4. Pedido com produto inexistente no cadastro
            ped_orfao = models.Pedido(
                id=103,
                id_sequencial=8771,
                id_empresa=1,
                situacao=models.PedidoSituacaoEnum.embalagem,
                itens=[
                    {
                        "id_produto": 9999,
                        "descricao": "Erro ao carregar produto",
                        "quantidade": 1,
                    }
                ],
            )
            session.add_all([ped_corrompido, ped_sem_desc, ped_ok, ped_orfao])
            session.commit()

    def test_backfill_repairs_corrupted_items_and_is_idempotent(self):
        # Dry-run não deve persistir alterações
        dry_count = backfill_corrupted_pedido_itens(self.engine, dry_run=True)
        self.assertEqual(dry_count, 3)

        with Session(bind=self.engine) as session:
            p8768 = session.query(models.Pedido).filter_by(id_sequencial=8768).one()
            self.assertEqual(p8768.itens[0]["descricao"], "Erro ao carregar produto")

        # Execução real deve reparar os 3 pedidos afetados
        updated = backfill_corrupted_pedido_itens(self.engine, dry_run=False)
        self.assertEqual(updated, 3)

        with Session(bind=self.engine) as session:
            p8768 = session.query(models.Pedido).filter_by(id_sequencial=8768).one()
            item_8768 = p8768.itens[0]
            self.assertEqual(item_8768["descricao"], "Produto Oficial 501")
            self.assertEqual(item_8768["sku"], "SKU-501")
            self.assertNotIn("temEstoque", item_8768)
            self.assertNotIn("estoqueOpcoes", item_8768)
            self.assertNotIn("retiradasSelecionadas", item_8768)

            p8769 = session.query(models.Pedido).filter_by(id_sequencial=8769).one()
            self.assertEqual(p8769.itens[0]["descricao"], "Produto Oficial 502")
            self.assertEqual(p8769.itens[0]["sku"], "SKU-502")

            p8770 = session.query(models.Pedido).filter_by(id_sequencial=8770).one()
            self.assertEqual(p8770.itens[0]["descricao"], "Descrição Customizada OK")

            p8771 = session.query(models.Pedido).filter_by(id_sequencial=8771).one()
            self.assertEqual(p8771.itens[0]["descricao"], "Produto #9999")

        # Segunda execução deve ser 100% idempotente (0 alterações)
        second_run = backfill_corrupted_pedido_itens(self.engine, dry_run=False)
        self.assertEqual(second_run, 0)


if __name__ == "__main__":
    unittest.main()
