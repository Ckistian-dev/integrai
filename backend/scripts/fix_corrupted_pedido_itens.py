"""Repara pedidos.itens no banco de dados com descrição corrompida ou chaves de UI.

Uso:
  python -m scripts.fix_corrupted_pedido_itens --dry-run
  python -m scripts.fix_corrupted_pedido_itens
"""

import argparse
import logging

from app.core.db.database import engine
from app.core.db.sync import backfill_corrupted_pedido_itens


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Restaura descrições corrompidas e remove metadados de UI em pedidos.itens."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Apenas contabiliza quantos pedidos seriam corrigidos sem gravar alterações.",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    count = backfill_corrupted_pedido_itens(engine, dry_run=args.dry_run)
    if args.dry_run:
        print(f"Dry-run concluído: {count} pedido(s) seriam atualizados.")
    else:
        print(f"Reparo concluído: {count} pedido(s) atualizados no banco de dados.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

