import React, { useEffect, useMemo, useState } from 'react';
import AsyncSelect from 'react-select/async';
import { IMaskInput } from 'react-imask';
import { Plus, Trash2 } from 'lucide-react';
import { toast } from 'react-toastify';
import api from '../../../api/axiosConfig';
import { MASKS, REACT_SELECT_CUSTOM_STYLES } from '../../../components/ui/InputFields';
import { SEFAZ_FIELD_LIMITS } from '../../../utils/fiscalSanitizer';
import {
  ensureClientKeys,
  formatApiDecimalToBr,
  formatCountLabel,
  normalizeNcmInput,
  parseDecimalBrToApi,
  syncAdicaoRemoval,
} from '../../../utils/importacaoUiHelpers';

const CFOPS_IMPORTACAO = [
  { code: '3101', label: '3101 - Compra para industrialização' },
  { code: '3102', label: '3102 - Compra para comercialização' },
  { code: '3126', label: '3126 - Compra para prestação de serviço (ISS)' },
  { code: '3551', label: '3551 - Compra de bem para ativo imobilizado' },
  { code: '3556', label: '3556 - Compra de material para uso/consumo' },
  { code: '3949', label: '3949 - Outra entrada de mercadoria' },
];

const ALIQUOTA_FIELDS = [
  { key: 'aliquota_ii', header: 'II (%)', label: 'Alíquota de II (%)' },
  { key: 'aliquota_ipi', header: 'IPI (%)', label: 'Alíquota de IPI (%)' },
  { key: 'aliquota_pis', header: 'PIS (%)', label: 'Alíquota de PIS (%)' },
  { key: 'aliquota_cofins', header: 'COFINS (%)', label: 'Alíquota de COFINS (%)' },
  { key: 'aliquota_icms', header: 'ICMS (%)', label: 'Alíquota de ICMS (%)' },
  { key: 'aliquota_fcp', header: 'FCP (%)', label: 'Alíquota de FCP (%)' },
  { key: 'reducao_bc_icms', header: 'Red. BC (%)', label: 'Redução de base de cálculo ICMS (%)' },
];

const TABLE_INPUT_CLASS =
  'h-[38px] rounded-md border border-gray-300 px-2 text-sm text-gray-800 bg-white focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 disabled:bg-gray-100';

// Cache em memória compartilhado entre linhas e re-renderizações para evitar requisições duplicadas
const produtoOptionCache = new Map();
const inFlightProdutoRequests = new Map();
let defaultProdutoOptionsCache = null;
let inFlightDefaultProdutosPromise = null;

const formatProdutoOption = (item) => {
  if (!item || item.id_sequencial === undefined || item.id_sequencial === null) return null;
  const id = Number(item.id_sequencial);
  const nome = item.descricao || item.nome || `Produto #${id}`;
  return {
    value: id,
    label: item.sku ? `[${item.sku}] ${nome}` : nome,
    original: item,
  };
};

const mapProdutoItemsToOptions = (items) =>
  (Array.isArray(items) ? items : [])
    .map((item) => {
      const opt = formatProdutoOption(item);
      if (opt) produtoOptionCache.set(opt.value, opt);
      return opt;
    })
    .filter(Boolean);

const fetchProdutoOptionById = (idProduto) => {
  const id = Number(idProduto);
  if (!id) return Promise.resolve(null);
  if (produtoOptionCache.has(id)) {
    return Promise.resolve(produtoOptionCache.get(id));
  }
  if (inFlightProdutoRequests.has(id)) {
    return inFlightProdutoRequests.get(id);
  }
  const req = api
    .get(`/generic/produtos/${id}`)
    .then((res) => {
      const opt = formatProdutoOption(res.data) || { value: id, label: `Produto #${id}`, original: null };
      produtoOptionCache.set(id, opt);
      return opt;
    })
    .catch(() => ({ value: id, label: `Produto #${id}`, original: null }))
    .finally(() => {
      inFlightProdutoRequests.delete(id);
    });
  inFlightProdutoRequests.set(id, req);
  return req;
};

const loadProdutoOptions = async (inputValue) => {
  const query = String(inputValue || '').trim();
  if (!query) {
    if (defaultProdutoOptionsCache) {
      return defaultProdutoOptionsCache;
    }
    if (!inFlightDefaultProdutosPromise) {
      inFlightDefaultProdutosPromise = api
        .get('/generic/produtos', {
          params: {
            search_term: '',
            limit: 50,
            situacao: 'true',
          },
        })
        .then((res) => {
          const options = mapProdutoItemsToOptions(res.data?.items);
          defaultProdutoOptionsCache = options;
          return options;
        })
        .catch(() => [])
        .finally(() => {
          inFlightDefaultProdutosPromise = null;
        });
    }
    return inFlightDefaultProdutosPromise;
  }

  try {
    const res = await api.get('/generic/produtos', {
      params: {
        search_term: query,
        limit: 50,
        situacao: 'true',
      },
    });
    return mapProdutoItemsToOptions(res.data?.items);
  } catch {
    return [];
  }
};

const ProdutoAsyncSelect = ({ inputId, ariaLabel, value, isDisabled, onChange }) => {
  const numericId = value ? Number(value) : null;
  const [resolvedOption, setResolvedOption] = useState(() =>
    numericId && produtoOptionCache.has(numericId) ? produtoOptionCache.get(numericId) : null,
  );

  useEffect(() => {
    if (!numericId) {
      setResolvedOption(null);
      return undefined;
    }
    if (produtoOptionCache.has(numericId)) {
      setResolvedOption(produtoOptionCache.get(numericId));
      return undefined;
    }
    let cancelled = false;
    fetchProdutoOptionById(numericId).then((opt) => {
      if (!cancelled) {
        setResolvedOption(opt);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [numericId]);

  const currentOption = numericId
    ? resolvedOption && Number(resolvedOption.value) === numericId
      ? resolvedOption
      : produtoOptionCache.get(numericId) || { value: numericId, label: `Produto #${numericId}`, original: null }
    : null;

  return (
    <AsyncSelect
      inputId={inputId}
      aria-label={ariaLabel}
      cacheOptions
      defaultOptions
      loadOptions={loadProdutoOptions}
      value={currentOption}
      onChange={(opt) => {
        if (opt?.value) {
          produtoOptionCache.set(Number(opt.value), opt);
          setResolvedOption(opt);
        } else {
          setResolvedOption(null);
        }
        onChange(opt);
      }}
      isDisabled={isDisabled}
      isClearable
      placeholder="Selecione um produto"
      noOptionsMessage={({ inputValue }) =>
        inputValue ? 'Nenhum produto encontrado' : 'Digite para buscar um produto'
      }
      loadingMessage={() => 'Buscando produtos...'}
      menuPortalTarget={typeof document !== 'undefined' ? document.body : null}
      styles={REACT_SELECT_CUSTOM_STYLES()}
    />
  );
};

const Step3AdicoesItens = ({ processo, setProcesso, isReadOnly }) => {
  const adicoes = useMemo(() => processo.adicoes || [], [processo.adicoes]);
  const itens = useMemo(() => processo.itens || [], [processo.itens]);

  const [focusedCell, setFocusedCell] = useState(null);
  const [draftCellValue, setDraftCellValue] = useState('');

  const adicaoOptions = useMemo(() => {
    const seen = new Set();
    const list = [];
    adicoes.forEach((ad) => {
      const numStr = ad?.n_adicao === null || ad?.n_adicao === undefined ? '' : String(ad.n_adicao).trim();
      if (!numStr || seen.has(numStr)) return;
      seen.add(numStr);
      list.push({
        value: numStr,
        label: ad.ncm ? `Adição ${numStr} (${ad.ncm})` : `Adição ${numStr}`,
      });
    });
    return list;
  }, [adicoes]);

  const updateAdicao = (idx, field, value) => {
    setProcesso((prev) => {
      const next = [...(prev.adicoes || [])];
      if (!next[idx]) return prev;
      next[idx] = { ...next[idx], [field]: value };
      return { ...prev, adicoes: next };
    });
  };

  const addAdicao = () => {
    const nextNum =
      adicoes.length > 0 ? Math.max(...adicoes.map((a) => Number(a.n_adicao || 0))) + 1 : 1;
    const [newAdicao] = ensureClientKeys(
      [
        {
          n_adicao: nextNum,
          ncm: '',
          aliquota_ii: '0.00',
          aliquota_ipi: '0.00',
          aliquota_pis: '2.10',
          aliquota_cofins: '9.65',
          aliquota_icms: '18.00',
          aliquota_fcp: '0.00',
          reducao_bc_icms: '0.00',
          beneficio_fiscal: '',
          diferimento: false,
        },
      ],
      'adic',
    );
    setProcesso((prev) => ({
      ...prev,
      adicoes: [...(prev.adicoes || []), newAdicao],
    }));
  };

  const removeAdicao = (idx) => {
    const result = syncAdicaoRemoval(adicoes, itens, idx);
    setProcesso((prev) => ({
      ...prev,
      adicoes: result.adicoes,
      itens: result.itens,
    }));
    if (result.affectedCount > 0) {
      toast.info(
        `${formatCountLabel(result.affectedCount, 'item vinculado perdeu', 'itens vinculados perderam')} a adição removida. Selecione outra adição na tabela de itens.`,
      );
    }
  };

  const updateItem = (idx, field, value) => {
    setProcesso((prev) => {
      const next = [...(prev.itens || [])];
      if (!next[idx]) return prev;
      next[idx] = { ...next[idx], [field]: value };
      return { ...prev, itens: next };
    });
  };

  const handleSelectProduto = (idx, option) => {
    const prod = option?.original || null;
    setProcesso((prev) => {
      const next = [...(prev.itens || [])];
      if (!next[idx]) return prev;
      const updated = {
        ...next[idx],
        id_produto: option ? Number(option.value) : null,
      };
      if (prod) {
        const prodNcm = normalizeNcmInput(prod.ncm);
        if (!updated.ncm && prodNcm) updated.ncm = prodNcm;
        if (!updated.unidade && prod.unidade) updated.unidade = prod.unidade;
        const prodDesc = prod.descricao || prod.nome;
        if (!updated.descricao && prodDesc) updated.descricao = prodDesc;
      }
      next[idx] = updated;
      return { ...prev, itens: next };
    });
  };

  const addItem = () => {
    const defaultAdic = adicoes[0]?.n_adicao ?? '';
    const nextSeq = Math.max(...itens.map((i) => Number(i.n_seq_adic || 0)), 0) + 1;
    const [newItem] = ensureClientKeys(
      [
        {
          id_produto: null,
          n_adicao: defaultAdic,
          n_seq_adic: nextSeq,
          codigo_fabricante: '',
          descricao: '',
          ncm: normalizeNcmInput(adicoes[0]?.ncm || ''),
          unidade: 'UN',
          quantidade: '1.0000',
          peso_liquido: '0.000',
          valor_unitario_moeda: '0.0000',
          cfop: '3102',
          numero_drawback: '',
        },
      ],
      'item',
    );
    setProcesso((prev) => ({
      ...prev,
      itens: [...(prev.itens || []), newItem],
    }));
  };

  const removeItem = (idx) => {
    setProcesso((prev) => ({
      ...prev,
      itens: (prev.itens || []).filter((_, i) => i !== idx),
    }));
  };

  const renderDecimalCell = ({
    cellKey,
    ariaLabel,
    rawValue,
    scale,
    emptyFallback,
    widthClass,
    onCommit,
  }) => {
    const hasValue = rawValue !== '' && rawValue !== null && rawValue !== undefined;
    const formatted = hasValue ? formatApiDecimalToBr(rawValue, scale) : '';
    const isFocused = focusedCell === cellKey;

    return (
      <IMaskInput
        aria-label={ariaLabel}
        {...MASKS['decimal:2']}
        scale={scale}
        min={0}
        unmask={false}
        disabled={isReadOnly}
        value={isFocused ? draftCellValue : formatted}
        onFocus={() => {
          setFocusedCell(cellKey);
          setDraftCellValue(formatted);
        }}
        onAccept={(val) => {
          if (isFocused) {
            setDraftCellValue(val);
          }
          if (val === '') return;
          const nextApi = parseDecimalBrToApi(val, scale);
          const prevApi = hasValue ? parseDecimalBrToApi(rawValue, scale) : '';
          if (nextApi !== prevApi) {
            onCommit(nextApi);
          }
        }}
        onBlur={() => {
          const trimmed = draftCellValue.trim();
          const normalized = trimmed === '' ? emptyFallback : parseDecimalBrToApi(trimmed, scale);
          const prevApi = parseDecimalBrToApi(rawValue ?? '', scale);
          setFocusedCell(null);
          const finalValue = normalized === '' ? emptyFallback : normalized;
          if (finalValue !== prevApi) {
            onCommit(finalValue);
          }
        }}
        placeholder={scale === 4 ? '0,0000' : scale === 3 ? '0,000' : '0,00'}
        className={`${TABLE_INPUT_CLASS} ${widthClass} text-right tabular-nums`}
      />
    );
  };

  return (
    <div className="space-y-6">
      {/* Seção 1: Adições e alíquotas */}
      <div>
        <div className="flex items-center justify-between mb-3 gap-3">
          <div>
            <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide">
              1. Adições da DI / DUIMP e alíquotas (%)
            </h2>
            <p className="text-xs text-gray-500">
              As alíquotas configuradas em cada adição são aplicadas automaticamente aos itens vinculados.
            </p>
          </div>
          {!isReadOnly && (
            <button
              type="button"
              onClick={addAdicao}
              className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-semibold text-teal-700 bg-teal-50 border border-teal-200 rounded-lg hover:bg-teal-100 whitespace-nowrap"
            >
              <Plus className="w-3.5 h-3.5" />
              Nova adição
            </button>
          )}
        </div>

        {adicoes.length === 0 ? (
          <div className="border border-dashed border-gray-300 rounded-lg p-6 text-center text-xs text-gray-500">
            Nenhuma adição cadastrada. Importe um arquivo na Etapa 1 ou clique em &ldquo;Nova adição&rdquo;.
          </div>
        ) : (
          <div className="bg-white rounded-lg border border-gray-200 shadow-sm overflow-hidden">
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200 text-xs">
                <thead className="bg-gray-50 font-semibold text-gray-600 uppercase">
                  <tr>
                    <th className="px-2.5 py-2.5 text-center w-16">Adic.</th>
                    <th className="px-2.5 py-2.5 text-left w-32">NCM</th>
                    {ALIQUOTA_FIELDS.map((f) => (
                      <th key={f.key} className="px-2 py-2.5 text-right">
                        {f.header}
                      </th>
                    ))}
                    <th className="px-2.5 py-2.5 text-center">Difer.</th>
                    {!isReadOnly && <th className="px-2 py-2.5 w-10" />}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 bg-white">
                  {adicoes.map((adic, idx) => {
                    const rowKey = adic._clientKey || `adic-${idx}`;
                    const normalizedNcm = normalizeNcmInput(adic.ncm || '');
                    return (
                      <tr key={rowKey} className="hover:bg-gray-50/50">
                        <td className="px-2 py-1.5 text-center">
                          <input
                            type="number"
                            min="1"
                            aria-label={`Número da adição ${idx + 1}`}
                            disabled={isReadOnly}
                            value={adic.n_adicao === '' || adic.n_adicao === null || adic.n_adicao === undefined ? '' : adic.n_adicao}
                            onChange={(e) =>
                              updateAdicao(
                                idx,
                                'n_adicao',
                                e.target.value === '' ? '' : Math.max(1, parseInt(e.target.value, 10) || 1),
                              )
                            }
                            onBlur={() => {
                              if (adic.n_adicao === '' || adic.n_adicao === null || adic.n_adicao === undefined) {
                                updateAdicao(idx, 'n_adicao', idx + 1);
                              }
                            }}
                            className={`${TABLE_INPUT_CLASS} w-14 text-center tabular-nums`}
                          />
                        </td>
                        <td className="px-2 py-1.5">
                          <IMaskInput
                            aria-label={`NCM da adição ${idx + 1}`}
                            mask={MASKS.ncm}
                            unmask={true}
                            disabled={isReadOnly}
                            value={normalizedNcm}
                            onAccept={(val) => {
                              const nextNcm = normalizeNcmInput(val);
                              if (nextNcm !== normalizedNcm) {
                                updateAdicao(idx, 'ncm', nextNcm);
                              }
                            }}
                            placeholder="0000.00.00"
                            className={`${TABLE_INPUT_CLASS} w-28 font-mono`}
                          />
                        </td>
                        {ALIQUOTA_FIELDS.map((field) => (
                          <td key={field.key} className="px-1.5 py-1.5">
                            {renderDecimalCell({
                              cellKey: `adic-${rowKey}-${field.key}`,
                              ariaLabel: `${field.label} da adição ${idx + 1}`,
                              rawValue: adic[field.key],
                              scale: 2,
                              emptyFallback: '0.00',
                              widthClass: 'w-20',
                              onCommit: (nextVal) => updateAdicao(idx, field.key, nextVal),
                            })}
                          </td>
                        ))}
                        <td className="px-2 py-1.5 text-center">
                          <input
                            type="checkbox"
                            aria-label={`Diferimento de ICMS da adição ${idx + 1}`}
                            disabled={isReadOnly}
                            checked={Boolean(adic.diferimento)}
                            onChange={(e) => updateAdicao(idx, 'diferimento', e.target.checked)}
                            className="h-4 w-4 rounded border-gray-300 text-teal-600 focus:ring-2 focus:ring-blue-500"
                          />
                        </td>
                        {!isReadOnly && (
                          <td className="px-2 py-1.5 text-center">
                            <button
                              type="button"
                              aria-label={`Remover adição ${adic.n_adicao || idx + 1}`}
                              onClick={() => removeAdicao(idx)}
                              className="p-1.5 rounded text-gray-400 hover:text-red-600 focus:outline-none focus:ring-2 focus:ring-blue-500"
                              title="Remover adição"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>

      {/* Seção 2: Itens e vínculo com produtos do ERP */}
      <div className="pt-4 border-t border-gray-200">
        <div className="flex items-center justify-between mb-3 gap-3">
          <div>
            <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide">
              2. Itens da importação e vínculo ao catálogo (Produto ERP)
            </h2>
            <p className="text-xs text-gray-500">
              Vincule cada item a um produto do ERP para atualizar estoque e custo médio ponderado na emissão da NF-e.
            </p>
          </div>
          {!isReadOnly && (
            <button
              type="button"
              onClick={addItem}
              className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-semibold text-teal-700 bg-teal-50 border border-teal-200 rounded-lg hover:bg-teal-100 whitespace-nowrap"
            >
              <Plus className="w-3.5 h-3.5" />
              Novo item
            </button>
          )}
        </div>

        {itens.length === 0 ? (
          <div className="border border-dashed border-gray-300 rounded-lg p-6 text-center text-xs text-gray-500">
            Nenhum item cadastrado. Importe um arquivo na Etapa 1 ou clique em &ldquo;Novo item&rdquo;.
          </div>
        ) : (
          <div className="bg-white rounded-lg border border-gray-200 shadow-sm overflow-hidden">
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200 text-xs">
                <thead className="bg-gray-50 font-semibold text-gray-600 uppercase">
                  <tr>
                    <th className="px-2 py-2.5 text-left w-32">Adição</th>
                    <th className="px-2 py-2.5 text-left min-w-[240px]">Produto ERP</th>
                    <th className="px-2 py-2.5 text-left min-w-[120px]">Cód. fabricante</th>
                    <th className="px-2 py-2.5 text-left min-w-[200px]">Descrição DI / NF-e</th>
                    <th className="px-2 py-2.5 text-left w-32">NCM</th>
                    <th className="px-2 py-2.5 text-left w-32">CFOP</th>
                    <th className="px-2 py-2.5 text-left w-16">UN</th>
                    <th className="px-2 py-2.5 text-right w-24">Qtd</th>
                    <th className="px-2 py-2.5 text-right w-24">Peso (kg)</th>
                    <th className="px-2 py-2.5 text-right w-28">Unit. ({processo.moeda || 'USD'})</th>
                    {!isReadOnly && <th className="px-2 py-2.5 w-10" />}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 bg-white">
                  {itens.map((it, idx) => {
                    const rowKey = it._clientKey || `item-${idx}`;
                    const itemAdicStr =
                      it.n_adicao === null || it.n_adicao === undefined ? '' : String(it.n_adicao).trim();
                    const hasMatchingAdic =
                      itemAdicStr !== '' && adicaoOptions.some((opt) => opt.value === itemAdicStr);
                    const normalizedItemNcm = normalizeNcmInput(it.ncm || '');
                    const descLength = (it.descricao || '').length;

                    return (
                      <tr key={rowKey} className="hover:bg-gray-50/50 align-top">
                        <td className="px-2 py-1.5">
                          <select
                            aria-label={`Adição do item ${idx + 1}`}
                            disabled={isReadOnly}
                            value={itemAdicStr}
                            onChange={(e) =>
                              updateItem(
                                idx,
                                'n_adicao',
                                e.target.value === '' ? '' : Number(e.target.value),
                              )
                            }
                            className={`${TABLE_INPUT_CLASS} w-32 ${
                              !it.n_adicao
                                ? 'border-red-500 focus:ring-red-500 focus:border-red-500'
                                : ''
                            }`}
                          >
                            <option value="">Selecione a adição</option>
                            {adicaoOptions.map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {opt.label}
                              </option>
                            ))}
                            {itemAdicStr !== '' && !hasMatchingAdic && (
                              <option value={itemAdicStr}>Adição {itemAdicStr} (não cadastrada)</option>
                            )}
                          </select>
                        </td>
                        <td className="px-2 py-1.5 min-w-[240px]">
                          <ProdutoAsyncSelect
                            inputId={`step3-item-produto-${rowKey}`}
                            ariaLabel={`Produto ERP do item ${idx + 1}`}
                            value={it.id_produto}
                            isDisabled={isReadOnly}
                            onChange={(opt) => handleSelectProduto(idx, opt)}
                          />
                        </td>
                        <td className="px-2 py-1.5">
                          <input
                            type="text"
                            aria-label={`Código do fabricante do item ${idx + 1}`}
                            maxLength={SEFAZ_FIELD_LIMITS.cFabricante}
                            disabled={isReadOnly}
                            value={it.codigo_fabricante || ''}
                            onChange={(e) => updateItem(idx, 'codigo_fabricante', e.target.value)}
                            placeholder="Opcional"
                            className={`${TABLE_INPUT_CLASS} w-full font-mono`}
                          />
                        </td>
                        <td className="px-2 py-1.5">
                          <input
                            type="text"
                            aria-label={`Descrição do item ${idx + 1}`}
                            disabled={isReadOnly}
                            value={it.descricao || ''}
                            onChange={(e) => updateItem(idx, 'descricao', e.target.value)}
                            className={`${TABLE_INPUT_CLASS} w-full`}
                          />
                          {descLength > SEFAZ_FIELD_LIMITS.xProd && (
                            <span className="mt-1 inline-block text-[11px] font-medium text-amber-700 bg-amber-50 border border-amber-200 rounded px-1.5 py-0.5">
                              {descLength} / {SEFAZ_FIELD_LIMITS.xProd} caracteres (limite do XML)
                            </span>
                          )}
                        </td>
                        <td className="px-2 py-1.5">
                          <IMaskInput
                            aria-label={`NCM do item ${idx + 1}`}
                            mask={MASKS.ncm}
                            unmask={true}
                            disabled={isReadOnly}
                            value={normalizedItemNcm}
                            onAccept={(val) => {
                              const nextNcm = normalizeNcmInput(val);
                              if (nextNcm !== normalizedItemNcm) {
                                updateItem(idx, 'ncm', nextNcm);
                              }
                            }}
                            placeholder="0000.00.00"
                            className={`${TABLE_INPUT_CLASS} w-28 font-mono`}
                          />
                        </td>
                        <td className="px-2 py-1.5">
                          <select
                            aria-label={`CFOP do item ${idx + 1}`}
                            disabled={isReadOnly}
                            value={it.cfop || '3102'}
                            onChange={(e) => updateItem(idx, 'cfop', e.target.value)}
                            className={`${TABLE_INPUT_CLASS} w-32 font-mono`}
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
                            aria-label={`Unidade do item ${idx + 1}`}
                            maxLength={SEFAZ_FIELD_LIMITS.uCom}
                            disabled={isReadOnly}
                            value={it.unidade ?? ''}
                            onChange={(e) => updateItem(idx, 'unidade', e.target.value)}
                            onBlur={(e) => {
                              if (e.target.value.trim() === '') {
                                updateItem(idx, 'unidade', 'UN');
                              }
                            }}
                            className={`${TABLE_INPUT_CLASS} w-16 text-center uppercase`}
                          />
                        </td>
                        <td className="px-2 py-1.5">
                          {renderDecimalCell({
                            cellKey: `item-${rowKey}-quantidade`,
                            ariaLabel: `Quantidade do item ${idx + 1}`,
                            rawValue: it.quantidade,
                            scale: 4,
                            emptyFallback: '1.0000',
                            widthClass: 'w-24',
                            onCommit: (nextVal) => updateItem(idx, 'quantidade', nextVal),
                          })}
                        </td>
                        <td className="px-2 py-1.5">
                          {renderDecimalCell({
                            cellKey: `item-${rowKey}-peso_liquido`,
                            ariaLabel: `Peso líquido do item ${idx + 1}`,
                            rawValue: it.peso_liquido,
                            scale: 3,
                            emptyFallback: '0.000',
                            widthClass: 'w-24',
                            onCommit: (nextVal) => updateItem(idx, 'peso_liquido', nextVal),
                          })}
                        </td>
                        <td className="px-2 py-1.5">
                          {renderDecimalCell({
                            cellKey: `item-${rowKey}-valor_unitario_moeda`,
                            ariaLabel: `Valor unitário em ${processo.moeda || 'USD'} do item ${idx + 1}`,
                            rawValue: it.valor_unitario_moeda,
                            scale: 4,
                            emptyFallback: '0.0000',
                            widthClass: 'w-28',
                            onCommit: (nextVal) => updateItem(idx, 'valor_unitario_moeda', nextVal),
                          })}
                        </td>
                        {!isReadOnly && (
                          <td className="px-2 py-1.5 text-center align-middle">
                            <button
                              type="button"
                              aria-label={`Remover item ${idx + 1}`}
                              onClick={() => removeItem(idx)}
                              className="p-1.5 rounded text-gray-400 hover:text-red-600 focus:outline-none focus:ring-2 focus:ring-blue-500"
                              title="Remover item"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default Step3AdicoesItens;
