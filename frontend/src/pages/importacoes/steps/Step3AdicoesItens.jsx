import React from 'react';
import { ArrowLeft, ArrowRight, Plus, Trash2, Save, Loader2 } from 'lucide-react';
import { SEFAZ_FIELD_LIMITS } from '../../../utils/fiscalSanitizer';

const CFOPS_IMPORTACAO = [
  { code: '3101', label: '3101 - Compra p/ industrialização' },
  { code: '3102', label: '3102 - Compra p/ comercialização' },
  { code: '3126', label: '3126 - Compra p/ prestação de serviço (ISS)' },
  { code: '3551', label: '3551 - Compra de bem p/ ativo imobilizado' },
  { code: '3556', label: '3556 - Compra de material p/ uso/consumo' },
  { code: '3949', label: '3949 - Outra entrada de mercadoria' },
];

const Step3AdicoesItens = ({
  processo,
  setProcesso,
  produtos,
  onPrev,
  onSave,
  onNext,
  saving,
  isReadOnly,
}) => {
  const adicoes = processo.adicoes || [];
  const itens = processo.itens || [];

  const updateAdicao = (idx, field, value) => {
    setProcesso((prev) => {
      const next = [...(prev.adicoes || [])];
      next[idx] = { ...next[idx], [field]: value };
      return { ...prev, adicoes: next };
    });
  };

  const addAdicao = () => {
    const nextNum = adicoes.length > 0 ? Math.max(...adicoes.map((a) => Number(a.n_adicao || 0))) + 1 : 1;
    setProcesso((prev) => ({
      ...prev,
      adicoes: [
        ...(prev.adicoes || []),
        {
          n_adicao: nextNum,
          ncm: '',
          aliquota_ii: 0,
          aliquota_ipi: 0,
          aliquota_pis: 2.1,
          aliquota_cofins: 9.65,
          aliquota_icms: 18,
          aliquota_fcp: 0,
          reducao_bc_icms: 0,
          beneficio_fiscal: '',
          diferimento: false,
        },
      ],
    }));
  };

  const removeAdicao = (idx) => {
    setProcesso((prev) => ({
      ...prev,
      adicoes: (prev.adicoes || []).filter((_, i) => i !== idx),
    }));
  };

  const updateItem = (idx, field, value) => {
    setProcesso((prev) => {
      const next = [...(prev.itens || [])];
      const updated = { ...next[idx], [field]: value };
      // Ao vincular um produto do ERP, preenche NCM/Unidade/Descrição se estiverem vazios
      if (field === 'id_produto' && value) {
        const prod = produtos.find((p) => Number(p.id_sequencial) === Number(value));
        if (prod) {
          if (!updated.ncm && prod.ncm) updated.ncm = prod.ncm;
          if (!updated.unidade && prod.unidade) updated.unidade = prod.unidade;
          const prodDesc = prod.descricao || prod.nome;
          if (!updated.descricao && prodDesc) updated.descricao = prodDesc;
        }
      }
      next[idx] = updated;
      return { ...prev, itens: next };
    });
  };

  const addItem = () => {
    const defaultAdic = adicoes[0]?.n_adicao || 1;
    const nextSeq = Math.max(...itens.map((i) => Number(i.n_seq_adic || 0)), 0) + 1;
    setProcesso((prev) => ({
      ...prev,
      itens: [
        ...(prev.itens || []),
        {
          id_produto: null,
          n_adicao: defaultAdic,
          n_seq_adic: nextSeq,
          codigo_fabricante: '',
          descricao: '',
          ncm: adicoes[0]?.ncm || '',
          unidade: 'UN',
          quantidade: 1,
          peso_liquido: 0,
          valor_unitario_moeda: 0,
          cfop: '3102',
          numero_drawback: '',
        },
      ],
    }));
  };

  const removeItem = (idx) => {
    setProcesso((prev) => ({
      ...prev,
      itens: (prev.itens || []).filter((_, i) => i !== idx),
    }));
  };

  return (
    <div className="space-y-6">
      {/* Seção 1: Adições e Alíquotas */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <div>
            <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide">
              1. Adições da DI / DUIMP & Alíquotas (%)
            </h2>
            <p className="text-xs text-gray-500">
              As alíquotas configuradas em cada adição são aplicadas automaticamente aos itens vinculados.
            </p>
          </div>
          {!isReadOnly && (
            <button
              type="button"
              onClick={addAdicao}
              className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-semibold text-teal-700 bg-teal-50 border border-teal-200 rounded-lg hover:bg-teal-100"
            >
              <Plus className="w-3.5 h-3.5" />
              Nova Adição
            </button>
          )}
        </div>

        {adicoes.length === 0 ? (
          <div className="border border-dashed border-gray-300 rounded-lg p-6 text-center text-xs text-gray-500">
            Nenhuma adição cadastrada. Importe um XML na Etapa 1 ou clique em &ldquo;Nova Adição&rdquo;.
          </div>
        ) : (
          <div className="overflow-x-auto border border-gray-200 rounded-lg">
            <table className="min-w-full divide-y divide-gray-200 text-xs">
              <thead className="bg-gray-50 font-semibold text-gray-600 uppercase">
                <tr>
                  <th className="px-2.5 py-2 text-center w-14">Adic.</th>
                  <th className="px-2.5 py-2 text-left w-28">NCM</th>
                  <th className="px-2.5 py-2 text-right">II (%)</th>
                  <th className="px-2.5 py-2 text-right">IPI (%)</th>
                  <th className="px-2.5 py-2 text-right">PIS (%)</th>
                  <th className="px-2.5 py-2 text-right">COFINS (%)</th>
                  <th className="px-2.5 py-2 text-right">ICMS (%)</th>
                  <th className="px-2.5 py-2 text-right">FCP (%)</th>
                  <th className="px-2.5 py-2 text-right">Red. BC (%)</th>
                  <th className="px-2.5 py-2 text-center">Difer.</th>
                  {!isReadOnly && <th className="px-2 py-2 w-10" />}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 bg-white">
                {adicoes.map((adic, idx) => (
                  <tr key={idx}>
                    <td className="px-2 py-1.5 text-center">
                      <input
                        type="number"
                        min="1"
                        disabled={isReadOnly}
                        value={adic.n_adicao}
                        onChange={(e) => updateAdicao(idx, 'n_adicao', Number(e.target.value))}
                        className="w-12 text-center rounded border border-gray-300 py-1 tabular-nums disabled:bg-gray-100"
                      />
                    </td>
                    <td className="px-2 py-1.5">
                      <input
                        type="text"
                        maxLength={10}
                        disabled={isReadOnly}
                        value={adic.ncm || ''}
                        onChange={(e) => updateAdicao(idx, 'ncm', e.target.value)}
                        placeholder="00000000"
                        className="w-24 rounded border border-gray-300 px-2 py-1 font-mono disabled:bg-gray-100"
                      />
                    </td>
                    {[
                      'aliquota_ii',
                      'aliquota_ipi',
                      'aliquota_pis',
                      'aliquota_cofins',
                      'aliquota_icms',
                      'aliquota_fcp',
                      'reducao_bc_icms',
                    ].map((field) => (
                      <td key={field} className="px-1.5 py-1.5">
                        <input
                          type="number"
                          step="0.01"
                          min="0"
                          disabled={isReadOnly}
                          value={adic[field] ?? 0}
                          onChange={(e) => updateAdicao(idx, field, e.target.value)}
                          className="w-16 rounded border border-gray-300 px-1.5 py-1 text-right tabular-nums disabled:bg-gray-100"
                        />
                      </td>
                    ))}
                    <td className="px-2 py-1.5 text-center">
                      <input
                        type="checkbox"
                        disabled={isReadOnly}
                        checked={Boolean(adic.diferimento)}
                        onChange={(e) => updateAdicao(idx, 'diferimento', e.target.checked)}
                        className="rounded border-gray-300 text-teal-600 focus:ring-teal-500"
                      />
                    </td>
                    {!isReadOnly && (
                      <td className="px-2 py-1.5 text-center">
                        <button
                          type="button"
                          onClick={() => removeAdicao(idx)}
                          className="text-gray-400 hover:text-red-600"
                          title="Remover adição"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Seção 2: Itens e Vínculo com Produtos do ERP */}
      <div className="pt-4 border-t border-gray-200">
        <div className="flex items-center justify-between mb-3">
          <div>
            <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide">
              2. Itens da Importação & Vínculo ao Catálogo (Produto ERP)
            </h2>
            <p className="text-xs text-gray-500">
              Vincule cada item a um Produto do ERP para atualizar estoque e custo médio ponderado na emissão da NF-e.
            </p>
          </div>
          {!isReadOnly && (
            <button
              type="button"
              onClick={addItem}
              className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-semibold text-teal-700 bg-teal-50 border border-teal-200 rounded-lg hover:bg-teal-100"
            >
              <Plus className="w-3.5 h-3.5" />
              Novo Item
            </button>
          )}
        </div>

        {itens.length === 0 ? (
          <div className="border border-dashed border-gray-300 rounded-lg p-6 text-center text-xs text-gray-500">
            Nenhum item cadastrado. Importe um XML na Etapa 1 ou clique em &ldquo;Novo Item&rdquo;.
          </div>
        ) : (
          <div className="overflow-x-auto border border-gray-200 rounded-lg">
            <table className="min-w-full divide-y divide-gray-200 text-xs">
              <thead className="bg-gray-50 font-semibold text-gray-600 uppercase">
                <tr>
                  <th className="px-2 py-2 text-center w-14">Adic.</th>
                  <th className="px-2 py-2 text-left min-w-[200px]">Produto ERP</th>
                  <th className="px-2 py-2 text-left min-w-[120px]">Cód. Fabricante</th>
                  <th className="px-2 py-2 text-left min-w-[180px]">Descrição DI/NF-e</th>
                  <th className="px-2 py-2 text-left w-24">NCM</th>
                  <th className="px-2 py-2 text-left w-28">CFOP</th>
                  <th className="px-2 py-2 text-left w-16">UN</th>
                  <th className="px-2 py-2 text-right w-20">Qtd</th>
                  <th className="px-2 py-2 text-right w-20">Peso (kg)</th>
                  <th className="px-2 py-2 text-right w-24">Unit. ({processo.moeda})</th>
                  {!isReadOnly && <th className="px-2 py-2 w-10" />}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 bg-white">
                {itens.map((it, idx) => (
                  <tr key={idx} className="hover:bg-gray-50/50">
                    <td className="px-2 py-1.5 text-center">
                      <input
                        type="number"
                        min="1"
                        disabled={isReadOnly}
                        value={it.n_adicao ?? 1}
                        onChange={(e) => updateItem(idx, 'n_adicao', Number(e.target.value))}
                        className="w-12 text-center rounded border border-gray-300 py-1 tabular-nums disabled:bg-gray-100"
                      />
                    </td>
                    <td className="px-2 py-1.5">
                      <select
                        disabled={isReadOnly}
                        value={it.id_produto || ''}
                        onChange={(e) =>
                          updateItem(idx, 'id_produto', e.target.value ? Number(e.target.value) : null)
                        }
                        className={`w-full rounded border px-2 py-1 bg-white disabled:bg-gray-100 ${
                          it.id_produto ? 'border-gray-300' : 'border-amber-400 bg-amber-50/40'
                        }`}
                      >
                        <option value="">-- Vincular Produto --</option>
                        {produtos.map((p) => (
                          <option key={p.id_sequencial} value={p.id_sequencial}>
                            {p.sku ? `[${p.sku}] ` : ''}
                            {p.descricao || p.nome}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="px-2 py-1.5">
                      <input
                        type="text"
                        maxLength={SEFAZ_FIELD_LIMITS.cFabricante}
                        disabled={isReadOnly}
                        value={it.codigo_fabricante || ''}
                        onChange={(e) => updateItem(idx, 'codigo_fabricante', e.target.value)}
                        placeholder="Opcional"
                        className="w-full rounded border border-gray-300 px-2 py-1 font-mono disabled:bg-gray-100"
                      />
                    </td>
                    <td className="px-2 py-1.5">
                      <input
                        type="text"
                        disabled={isReadOnly}
                        value={it.descricao || ''}
                        onChange={(e) => updateItem(idx, 'descricao', e.target.value)}
                        className="w-full rounded border border-gray-300 px-2 py-1 disabled:bg-gray-100"
                      />
                      {(it.descricao || '').length > SEFAZ_FIELD_LIMITS.xProd && (
                        <span className="mt-0.5 inline-block text-[10px] font-medium text-amber-700 bg-amber-50 border border-amber-200 rounded px-1.5 py-0.5">
                          {(it.descricao || '').length}/{SEFAZ_FIELD_LIMITS.xProd} chars (XML truncará)
                        </span>
                      )}
                    </td>
                    <td className="px-2 py-1.5">
                      <input
                        type="text"
                        maxLength={10}
                        disabled={isReadOnly}
                        value={it.ncm || ''}
                        onChange={(e) => updateItem(idx, 'ncm', e.target.value)}
                        className="w-24 rounded border border-gray-300 px-1.5 py-1 font-mono disabled:bg-gray-100"
                      />
                    </td>
                    <td className="px-2 py-1.5">
                      <select
                        disabled={isReadOnly}
                        value={it.cfop || '3102'}
                        onChange={(e) => updateItem(idx, 'cfop', e.target.value)}
                        className="w-28 rounded border border-gray-300 px-1.5 py-1 bg-white font-mono disabled:bg-gray-100"
                      >
                        {CFOPS_IMPORTACAO.map((c) => (
                          <option key={c.code} value={c.code}>
                            {c.label}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="px-2 py-1.5">
                      <input
                        type="text"
                        maxLength={6}
                        disabled={isReadOnly}
                        value={it.unidade || 'UN'}
                        onChange={(e) => updateItem(idx, 'unidade', e.target.value)}
                        className="w-14 rounded border border-gray-300 px-1.5 py-1 text-center uppercase disabled:bg-gray-100"
                      />
                    </td>
                    <td className="px-2 py-1.5">
                      <input
                        type="number"
                        step="0.0001"
                        min="0"
                        disabled={isReadOnly}
                        value={it.quantidade ?? 1}
                        onChange={(e) => updateItem(idx, 'quantidade', e.target.value)}
                        className="w-20 rounded border border-gray-300 px-1.5 py-1 text-right tabular-nums disabled:bg-gray-100"
                      />
                    </td>
                    <td className="px-2 py-1.5">
                      <input
                        type="number"
                        step="0.001"
                        min="0"
                        disabled={isReadOnly}
                        value={it.peso_liquido ?? 0}
                        onChange={(e) => updateItem(idx, 'peso_liquido', e.target.value)}
                        className="w-20 rounded border border-gray-300 px-1.5 py-1 text-right tabular-nums disabled:bg-gray-100"
                      />
                    </td>
                    <td className="px-2 py-1.5">
                      <input
                        type="number"
                        step="0.0001"
                        min="0"
                        disabled={isReadOnly}
                        value={it.valor_unitario_moeda ?? 0}
                        onChange={(e) => updateItem(idx, 'valor_unitario_moeda', e.target.value)}
                        className="w-24 rounded border border-gray-300 px-1.5 py-1 text-right tabular-nums disabled:bg-gray-100"
                      />
                    </td>
                    {!isReadOnly && (
                      <td className="px-2 py-1.5 text-center">
                        <button
                          type="button"
                          onClick={() => removeItem(idx)}
                          className="text-gray-400 hover:text-red-600"
                          title="Remover item"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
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

        <div className="flex items-center gap-2.5">
          {!isReadOnly && (
            <button
              type="button"
              disabled={saving}
              onClick={onSave}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 disabled:opacity-60"
            >
              {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
              Salvar & Recalcular
            </button>
          )}
          <button
            type="button"
            disabled={saving}
            onClick={onNext}
            className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-semibold text-white bg-teal-600 rounded-lg hover:bg-teal-700 disabled:opacity-60"
          >
            Simular Custos & Tributos
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>
  );
};

export default Step3AdicoesItens;
