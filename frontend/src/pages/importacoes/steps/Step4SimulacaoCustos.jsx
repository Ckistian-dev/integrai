import React from 'react';
import { ArrowLeft, ArrowRight, RefreshCw, Loader2, AlertCircle } from 'lucide-react';

const formatBRL = (val) =>
  new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(Number(val || 0));

const Step4SimulacaoCustos = ({
  processo,
  produtos,
  onRecalculate,
  onPrev,
  onNext,
  saving,
  isReadOnly,
}) => {
  const itens = processo.itens || [];
  const produtosById = {};
  (produtos || []).forEach((p) => {
    produtosById[p.id_sequencial] = p;
  });

  const sefazCards = [
    { label: 'Valor Aduaneiro (vProd)', value: processo.total_valor_aduaneiro },
    { label: 'Total II (vII)', value: processo.total_ii },
    { label: 'Total IPI (vIPI)', value: processo.total_ipi },
    { label: 'Total PIS (vPIS)', value: processo.total_pis },
    { label: 'Total COFINS (vCOFINS)', value: processo.total_cofins },
    { label: 'Total ICMS (vICMS)', value: processo.total_icms },
    { label: 'Desp. Acessórias (vOutro)', value: processo.total_outros_nfe },
    { label: 'Total NF-e (vNF)', value: processo.total_nf, highlight: true },
  ];

  const unlinkedCount = itens.filter((i) => !i.id_produto).length;

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide">
            Conferência Tributária & Custo Landed por Item
          </h2>
          <p className="text-xs text-gray-500">
            Valores calculados pelo motor fiscal do ERP (ICMS &ldquo;por dentro&rdquo;, rateios e custo unitário final).
          </p>
        </div>
        {!isReadOnly && (
          <button
            type="button"
            disabled={saving}
            onClick={onRecalculate}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-teal-700 bg-teal-50 border border-teal-200 rounded-lg hover:bg-teal-100 disabled:opacity-60"
          >
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
            Recalcular Impostos & Rateios
          </button>
        )}
      </div>

      {unlinkedCount > 0 && (
        <div className="flex items-center gap-2 bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-3.5 py-2.5 text-xs">
          <AlertCircle className="w-4 h-4 flex-shrink-0" />
          <span>
            <strong>{unlinkedCount}</strong> item(ns) ainda não estão vinculados a um Produto do ERP. Eles constarão na NF-e, mas não atualizarão saldo/custo de estoque.
          </span>
        </div>
      )}

      {/* Resumo Total SEFAZ */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5">
        {sefazCards.map((card) => (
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

      {/* Tabela Densa de Breakdown por Item */}
      <div className="overflow-x-auto border border-gray-200 rounded-lg">
        <table className="min-w-full divide-y divide-gray-200 text-xs">
          <thead className="bg-gray-50 font-semibold text-gray-600 uppercase">
            <tr>
              <th className="px-3 py-2.5 text-left">Item / Produto</th>
              <th className="px-3 py-2.5 text-right">Qtd</th>
              <th className="px-3 py-2.5 text-right">FOB (BRL)</th>
              <th className="px-3 py-2.5 text-right">Rateios</th>
              <th className="px-3 py-2.5 text-right">V. Aduaneiro</th>
              <th className="px-3 py-2.5 text-right">II</th>
              <th className="px-3 py-2.5 text-right">IPI</th>
              <th className="px-3 py-2.5 text-right">PIS + COFINS</th>
              <th className="px-3 py-2.5 text-right">ICMS + FCP</th>
              <th className="px-3 py-2.5 text-right">Custo Unit. Landed</th>
              <th className="px-3 py-2.5 text-right">Custo Atual ERP</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 bg-white">
            {itens.length === 0 ? (
              <tr>
                <td colSpan={11} className="px-4 py-8 text-center text-gray-500">
                  Nenhum item para simular. Volte à Etapa 3 para adicionar ou importar itens.
                </td>
              </tr>
            ) : (
              itens.map((it, idx) => {
                const prod = it.id_produto ? produtosById[it.id_produto] : null;
                const rateiosTotal =
                  Number(it.rateio_frete || 0) +
                  Number(it.rateio_seguro || 0) +
                  Number(it.rateio_afrmm || 0) +
                  Number(it.rateio_siscomex || 0) +
                  Number(it.rateio_despesas_aduaneiras || 0);
                const pisCofins = Number(it.valor_pis || 0) + Number(it.valor_cofins || 0);
                const icmsFcp = Number(it.valor_icms || 0) + Number(it.valor_fcp || 0);
                const rawCustoAtual = prod?.custo ?? prod?.preco_custo;
                const custoAtual = rawCustoAtual != null ? Number(rawCustoAtual) : null;
                const custoLanded = Number(it.custo_unitario_landed || 0);
                const variacaoPct =
                  custoAtual && custoAtual > 0 ? ((custoLanded - custoAtual) / custoAtual) * 100 : null;

                return (
                  <tr key={idx} className="hover:bg-gray-50/70">
                    <td className="px-3 py-2.5">
                      <div className="font-semibold text-gray-900 truncate max-w-[220px]" title={it.descricao}>
                        {it.descricao || `Item #${idx + 1}`}
                      </div>
                      <div className="text-[11px] text-gray-500 font-mono">
                        Adic {it.n_adicao} • NCM {it.ncm || '-'} • CFOP {it.cfop || '3102'}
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
                      {formatBRL(custoLanded)}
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
        </table>
      </div>

      {/* Navegação */}
      <div className="flex items-center justify-between pt-4 border-t border-gray-200">
        <button
          type="button"
          disabled={saving}
          onClick={onPrev}
          className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50"
        >
          <ArrowLeft className="w-4 h-4" />
          Voltar
        </button>

        <button
          type="button"
          disabled={saving}
          onClick={onNext}
          className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-semibold text-white bg-teal-600 rounded-lg hover:bg-teal-700 disabled:opacity-60"
        >
          Próxima Etapa: Integração & Emissão
          <ArrowRight className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
};

export default Step4SimulacaoCustos;
