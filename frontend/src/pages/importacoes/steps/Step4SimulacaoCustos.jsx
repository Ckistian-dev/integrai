import React, { useEffect, useMemo, useState } from 'react';
import { RefreshCw, Loader2, AlertCircle, FileUp } from 'lucide-react';
import api from '../../../api/axiosConfig';
import { formatCountLabel } from '../../../utils/importacaoUiHelpers';

const formatBRL = (val) =>
  new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(Number(val || 0));

const produtoDetailCache = new Map();
const inFlightProdutoDetail = new Map();

const fetchProdutoDetail = (idProduto) => {
  const id = Number(idProduto);
  if (!id) return Promise.resolve(null);
  if (produtoDetailCache.has(id)) {
    return Promise.resolve(produtoDetailCache.get(id));
  }
  if (inFlightProdutoDetail.has(id)) {
    return inFlightProdutoDetail.get(id);
  }
  const req = api
    .get(`/generic/produtos/${id}`)
    .then((res) => {
      produtoDetailCache.set(id, res.data);
      return res.data;
    })
    .catch(() => null)
    .finally(() => {
      inFlightProdutoDetail.delete(id);
    });
  inFlightProdutoDetail.set(id, req);
  return req;
};

const Step4SimulacaoCustos = ({
  processo,
  onRecalculate,
  onGoToStep,
  recalculating = false,
  isDirty = false,
  isReadOnly = false,
}) => {
  const itens = useMemo(() => processo.itens || [], [processo.itens]);
  const [produtosById, setProdutosById] = useState(() => {
    const initial = {};
    produtoDetailCache.forEach((prod, id) => {
      initial[id] = prod;
    });
    return initial;
  });

  useEffect(() => {
    const uniqueIds = Array.from(
      new Set(itens.map((it) => Number(it?.id_produto)).filter((id) => Number.isFinite(id) && id > 0)),
    );
    const missing = uniqueIds.filter((id) => !produtoDetailCache.has(id));
    if (missing.length === 0) return undefined;

    let cancelled = false;
    Promise.all(missing.map((id) => fetchProdutoDetail(id))).then((results) => {
      if (cancelled) return;
      setProdutosById((prev) => {
        const next = { ...prev };
        missing.forEach((id, index) => {
          if (results[index]) {
            next[id] = results[index];
          }
        });
        return next;
      });
    });

    return () => {
      cancelled = true;
    };
  }, [itens]);

  const resumoCards = [
    { label: 'Valor aduaneiro', value: processo.total_valor_aduaneiro },
    { label: 'Total II', value: processo.total_ii },
    { label: 'Total IPI', value: processo.total_ipi },
    { label: 'Total PIS', value: processo.total_pis },
    { label: 'Total COFINS', value: processo.total_cofins },
    { label: 'Total ICMS', value: processo.total_icms },
    { label: 'Despesas acessórias', value: processo.total_outros_nfe },
    { label: 'Total da NF-e', value: processo.total_nf, highlight: true },
  ];

  const unlinkedCount = itens.filter((i) => !i.id_produto).length;

  const totaisTabela = useMemo(() => {
    return itens.reduce(
      (acc, it) => {
        const rateiosItem =
          Number(it.rateio_frete || 0) +
          Number(it.rateio_seguro || 0) +
          Number(it.rateio_afrmm || 0) +
          Number(it.rateio_siscomex || 0) +
          Number(it.rateio_despesas_aduaneiras || 0);
        acc.fob += Number(it.valor_fob_brl || 0);
        acc.rateios += rateiosItem;
        acc.aduaneiro += Number(it.valor_aduaneiro_brl || 0);
        acc.ii += Number(it.valor_ii || 0);
        acc.ipi += Number(it.valor_ipi || 0);
        acc.pisCofins += Number(it.valor_pis || 0) + Number(it.valor_cofins || 0);
        acc.icmsFcp += Number(it.valor_icms || 0) + Number(it.valor_fcp || 0);
        return acc;
      },
      { fob: 0, rateios: 0, aduaneiro: 0, ii: 0, ipi: 0, pisCofins: 0, icmsFcp: 0 },
    );
  }, [itens]);

  if (!processo.id_sequencial && !isDirty && itens.length === 0) {
    return (
      <div className="py-10 px-6 text-center max-w-lg mx-auto">
        <div className="w-12 h-12 rounded-full bg-gray-100 text-gray-500 flex items-center justify-center mx-auto mb-3">
          <FileUp className="w-6 h-6" />
        </div>
        <h2 className="text-base font-semibold text-gray-800">
          Nenhum rascunho pronto para simulação
        </h2>
        <p className="text-sm text-gray-500 mt-1.5">
          Preencha os dados da operação ou importe um arquivo DI/DUIMP na etapa inicial antes de simular impostos e custos.
        </p>
        {onGoToStep && (
          <div className="mt-5">
            <button
              type="button"
              onClick={() => onGoToStep(1)}
              className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-teal-600 hover:bg-teal-700 rounded-lg transition-colors"
            >
              Ir para 1. Origem e capa
            </button>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide">
            Conferência tributária e custo nacionalizado por item
          </h2>
          <p className="text-xs text-gray-500">
            Resumo dos tributos (ICMS &ldquo;por dentro&rdquo;), rateios de despesas e custo unitário final por item.
          </p>
        </div>
        {!isReadOnly && onRecalculate && (
          <button
            type="button"
            disabled={recalculating}
            onClick={onRecalculate}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-teal-700 bg-teal-50 border border-teal-200 rounded-lg hover:bg-teal-100 disabled:opacity-60 self-start sm:self-auto"
          >
            {recalculating ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
            Recalcular impostos e rateios
          </button>
        )}
      </div>

      {unlinkedCount > 0 && (
        <div className="flex items-center gap-2 bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-3.5 py-2.5 text-xs">
          <AlertCircle className="w-4 h-4 flex-shrink-0" />
          <span>
            <strong>{formatCountLabel(unlinkedCount, 'item', 'itens')}</strong> ainda não{' '}
            {unlinkedCount === 1 ? 'está vinculado' : 'estão vinculados'} a um produto do ERP. Eles constarão na NF-e, mas não atualizarão saldo ou custo de estoque.
          </span>
        </div>
      )}

      {/* Cards resumo */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5">
        {resumoCards.map((card) => (
          <div
            key={card.label}
            className={`rounded-lg border p-3 ${
              card.highlight
                ? 'bg-teal-50 border-teal-300 text-teal-900'
                : 'bg-gray-50 border-gray-200 text-gray-800'
            }`}
          >
            <div className="text-[11px] font-medium opacity-75 truncate" title={card.label}>
              {card.label}
            </div>
            <div className="text-sm font-bold tabular-nums mt-1">{formatBRL(card.value)}</div>
          </div>
        ))}
      </div>

      {/* Tabela de breakdown por item no padrão GenericList */}
      <div className="bg-white rounded-lg shadow-md border border-gray-200 overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 text-xs">
            <thead className="bg-gray-50 font-semibold text-gray-600 uppercase">
              <tr>
                <th className="px-3 py-2.5 text-left">Item / Produto</th>
                <th className="px-3 py-2.5 text-right">Qtd</th>
                <th className="px-3 py-2.5 text-right">FOB (R$)</th>
                <th className="px-3 py-2.5 text-right">Rateios</th>
                <th className="px-3 py-2.5 text-right">Valor aduaneiro</th>
                <th className="px-3 py-2.5 text-right">II</th>
                <th className="px-3 py-2.5 text-right">IPI</th>
                <th className="px-3 py-2.5 text-right">PIS + COFINS</th>
                <th className="px-3 py-2.5 text-right">ICMS + FCP</th>
                <th className="px-3 py-2.5 text-right">Custo unitário final</th>
                <th className="px-3 py-2.5 text-right">Custo atual ERP</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 bg-white">
              {itens.length === 0 ? (
                <tr>
                  <td colSpan={11} className="px-4 py-8 text-center text-gray-500">
                    <div>Nenhum item para simular. Adicione ou importe itens na Etapa 3.</div>
                    {onGoToStep && (
                      <button
                        type="button"
                        onClick={() => onGoToStep(3)}
                        className="mt-3 inline-flex items-center px-3 py-1.5 text-xs font-semibold text-teal-700 bg-teal-50 border border-teal-200 rounded-lg hover:bg-teal-100"
                      >
                        Ir para 3. Adições e itens
                      </button>
                    )}
                  </td>
                </tr>
              ) : (
                itens.map((it, idx) => {
                  const rowKey = it._clientKey || `step4-item-${idx}`;
                  const prod = it.id_produto ? produtosById[Number(it.id_produto)] : null;
                  const rateiosTotal =
                    Number(it.rateio_frete || 0) +
                    Number(it.rateio_seguro || 0) +
                    Number(it.rateio_afrmm || 0) +
                    Number(it.rateio_siscomex || 0) +
                    Number(it.rateio_despesas_aduaneiras || 0);
                  const pisCofins = Number(it.valor_pis || 0) + Number(it.valor_cofins || 0);
                  const icmsFcp = Number(it.valor_icms || 0) + Number(it.valor_fcp || 0);
                  const rawCustoAtual = prod?.custo ?? prod?.preco_custo ?? it.custo_anterior_snapshot;
                  const custoAtual = rawCustoAtual != null ? Number(rawCustoAtual) : null;
                  const custoFinal = Number(it.custo_unitario_landed || 0);
                  const variacaoPct =
                    custoAtual && custoAtual > 0 ? ((custoFinal - custoAtual) / custoAtual) * 100 : null;

                  return (
                    <tr key={rowKey} className="hover:bg-gray-50/70">
                      <td className="px-3 py-2.5">
                        <div className="font-semibold text-gray-900 truncate max-w-[220px]" title={it.descricao}>
                          {it.descricao || `Item #${idx + 1}`}
                        </div>
                        <div className="text-[11px] text-gray-500 font-mono">
                          Adic {it.n_adicao || '-'} • NCM {it.ncm || '-'} • CFOP {it.cfop || '3102'}
                        </div>
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums">
                        {Number(it.quantidade || 0)} {it.unidade || ''}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums">
                        {formatBRL(it.valor_fob_brl)}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-gray-600">
                        {formatBRL(rateiosTotal)}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums font-medium">
                        {formatBRL(it.valor_aduaneiro_brl)}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(it.valor_ii)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(it.valor_ipi)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(pisCofins)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(icmsFcp)}</td>
                      <td className="px-3 py-2.5 text-right tabular-nums font-bold text-teal-800">
                        {formatBRL(custoFinal)}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums">
                        {custoAtual !== null ? (
                          <div>
                            <div>{formatBRL(custoAtual)}</div>
                            {variacaoPct !== null && (
                              <div
                                className={`text-[10px] font-semibold ${
                                  variacaoPct > 5
                                    ? 'text-red-600'
                                    : variacaoPct < -5
                                    ? 'text-emerald-600'
                                    : 'text-gray-500'
                                }`}
                              >
                                {variacaoPct >= 0 ? '+' : ''}
                                {variacaoPct.toFixed(1)}%
                              </div>
                            )}
                          </div>
                        ) : (
                          <span className="text-gray-400">—</span>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
            {itens.length > 0 && (
              <tfoot className="bg-gray-50 border-t border-gray-200 font-semibold text-gray-700">
                <tr>
                  <td colSpan={2} className="px-3 py-2.5 text-left">
                    Totais ({formatCountLabel(itens.length, 'item', 'itens')})
                  </td>
                  <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(totaisTabela.fob)}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(totaisTabela.rateios)}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(totaisTabela.aduaneiro)}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(totaisTabela.ii)}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(totaisTabela.ipi)}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(totaisTabela.pisCofins)}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums">{formatBRL(totaisTabela.icmsFcp)}</td>
                  <td colSpan={2} className="px-3 py-2.5" />
                </tr>
              </tfoot>
            )}
          </table>
        </div>
      </div>
    </div>
  );
};

export default Step4SimulacaoCustos;
