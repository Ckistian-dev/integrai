import React, { useState, useEffect, useRef, useMemo } from 'react';
import { Eye, EyeOff, Trash2, ChevronDown, ChevronUp, CheckCircle2, Upload, Download, Info, Plus, X, Palette, Brackets, Binary, Calculator } from 'lucide-react';
import AsyncSelect from 'react-select/async';
import Select from 'react-select';
import CreatableSelect from 'react-select/creatable';
import api from '../../api/axiosConfig';
import {
  isPedidoImportado,
  recalcularItemPedido,
  recalcularItemPorTotal,
  recalcularItemPorValorIpi,
} from '../../utils/pedidoCalculos';

import IMask from 'imask';
import { IMaskMixin, IMaskInput } from 'react-imask';
export { isValidCpf, isValidCnpj, isValidCpfCnpj } from '../../utils/validators';

export const MASKS = {
  'cep': '00000-000',
  'ncm': '0000.00.00',
  'cpf': '000.000.000-00',
  'cnpj': {
    mask: 'XX.XXX.XXX/XXXX-00',
    definitions: {
      'X': /[0-9a-zA-Z]/
    },
    prepareChar: (str) => str.toUpperCase()
  },
  'cnpj_cpf': [
    { mask: '000.000.000-00' },
    {
      mask: 'XX.XXX.XXX/XXXX-00',
      definitions: {
        'X': /[0-9a-zA-Z]/
      },
      prepareChar: (str) => str.toUpperCase()
    }
  ],
  'phone': [
    { mask: '(00) 0000-0000' },
    { mask: '(00) 0 0000-0000' },
  ],
  // Máscara de moeda (Numeric)
  'currency': {
    mask: 'R$ num',
    lazy: true, // Exibe a máscara (R$ __,__) imediatamente
    blocks: {
      num: {
        mask: Number,
        thousandsSeparator: '.',
        radix: ',',
        mapToRadix: ['.'],
        scale: 2,
        padFractionalZeros: false,
        normalizeZeros: false,
        autofix: true,
      }
    }
  },
  // Máscara de percentual (Numeric)
  'percent:2': {
    mask: Number,
    thousandsSeparator: '.',
    radix: ',',
    mapToRadix: ['.'],
    scale: 2,
    suffix: ' %',
    padFractionalZeros: false,
    normalizeZeros: false,
    lazy: false,
    autofix: true,
    min: 0,
    max: 999.99,
  },
  // Máscara decimal com 3 casas (Numeric)
  'decimal:3': {
    mask: Number,
    thousandsSeparator: '.',
    radix: ',',
    mapToRadix: ['.'],
    scale: 3,
    padFractionalZeros: false,
    normalizeZeros: false,
    lazy: false,
    autofix: true,
  },
  // Máscara decimal com 2 casas (Numeric) - Sem R$
  'decimal:2': {
    mask: Number,
    thousandsSeparator: '.',
    radix: ',',
    mapToRadix: ['.'],
    scale: 2,
    padFractionalZeros: false,
    normalizeZeros: false,
    lazy: false,
    autofix: true,
  }
};

export const REACT_SELECT_CUSTOM_STYLES = (error = false) => ({
  control: (provided, state) => ({
    ...provided,
    minHeight: '38px',
    height: '38px',
    maxHeight: '38px',
    borderRadius: '0.375rem',
    borderColor: error ? '#ef4444' : (state.isFocused ? '#3b82f6' : '#d1d5db'),
    boxShadow: state.isFocused ? '0 0 0 1px #3b82f6' : '0 1px 2px 0 rgb(0 0 0 / 0.05)',
    '&:hover': {
      borderColor: state.isFocused ? '#3b82f6' : '#9ca3af'
    },
    backgroundColor: state.isDisabled ? '#f3f4f6' : 'white',
    fontSize: '0.875rem',
  }),
  valueContainer: (provided) => ({
    ...provided,
    height: '38px',
    padding: '0 10px',
    display: 'flex',
    alignItems: 'center'
  }),
  singleValue: (provided) => ({
    ...provided,
    color: '#1f2937',
    margin: 0,
    padding: 0
  }),
  placeholder: (provided) => ({
    ...provided,
    color: '#9ca3af',
    margin: 0,
    padding: 0
  }),
  input: (provided) => ({
    ...provided,
    margin: '0px',
    padding: '0px'
  }),
  indicatorsContainer: (provided) => ({
    ...provided,
    height: '38px'
  }),
  indicatorSeparator: () => ({
    display: 'none'
  }),
  dropdownIndicator: (provided) => ({
    ...provided,
    padding: '6px',
    color: '#9ca3af'
  }),
  clearIndicator: (provided) => ({
    ...provided,
    padding: '4px 6px',
    color: '#9ca3af',
    cursor: 'pointer',
    '&:hover': {
      color: '#ef4444'
    }
  }),
  menu: (provided) => ({
    ...provided,
    zIndex: 50,
    borderRadius: '0.375rem',
    boxShadow: '0 10px 15px -3px rgb(0 0 0 / 0.1), 0 4px 6px -4px rgb(0 0 0 / 0.1)',
  }),
  option: (provided, state) => ({
    ...provided,
    backgroundColor: state.isSelected ? '#dde2eb' : (state.isFocused ? '#f3f4f6' : 'white'),
    color: '#1f2937',
    cursor: 'pointer',
    fontSize: '0.875rem',
    padding: '6px 10px',
  }),
  menuPortal: (base) => ({ ...base, zIndex: 9999 })
});

/**
 * Formata o texto de uma opção de dropdown:
 */
const formatLabel = (text) => {
  if (!text) return '';

  // 1. Substitui _ por espaço e converte para minúsculas
  const withSpaces = text.toLowerCase().replace(/_/g, ' ');

  // 2. Capitaliza a primeira letra de cada palavra
  return withSpaces.split(' ')
    .map(word => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ');
};


/** * Componente de Input de Texto genérico * Adapta-se para text, email, number. * AGORA USAMOS React.forwardRef */
export const TextInput = React.forwardRef(({
  field,
  error,
  // Captura o inputRef que o IMask passa
  inputRef,
  // ⚠️ Desestruture e ignore as props de configuração do IMask ⚠️
  mask,
  radix,
  thousandsSeparator,
  mapToRadix,
  scale,
  padFractionalZeros,
  normalizeZeros,
  lazy,
  suffix,
  // Captura todas as outras props (inclui value, onChange, onAccept, onComplete, etc.)
  ...inputProps
}, ref) => {

  // Props específicas dos metadados
  const { label, name, type, required, placeholder, format_mask, max_length, xml_max_length } = field || {};

  // Acessa o ref que o IMaskInput espera: inputRef (do IMask) ou ref (do forwardRef padrão)
  const finalRef = inputRef || ref;

  // Se o tipo for 'number' e NÃO houver máscara, usa type='number' (para teclado móvel).
  // Se tiver máscara (format_mask), usamos 'text', pois o IMask gerencia a entrada.
  const inputType = (type === 'number' && !format_mask) ? 'number' : 'text';

  // ************ CORREÇÃO PARA ATRIBUTOS INVÁLIDOS E WARNINGS ************
  // Lista de props do IMask e outras customizadas que NÃO devem ir para o DOM <input>
  const invalidDomProps = [
    'modelName', 'formData', 'unmaskedValue', 'mask', 'radix', 'thousandsSeparator',
    'mapToRadix', 'scale', 'padFractionalZeros', 'normalizeZeros', 'typedValue',
    'lazy', 'suffix', 'blocks', 'autofix', 'definitions', 'overwrite'
  ];

  // Filtra as props para remover chaves numéricas (do IMask dynamic) e props inválidas
  const filteredInputProps = Object.keys(inputProps).reduce((acc, key) => {
    if (!/^\d+$/.test(key) && !invalidDomProps.includes(key)) {
      acc[key] = inputProps[key];
    }
    return acc;
  }, {});

  const currentLength = String(filteredInputProps.value ?? '').length;
  const showXmlLimitWarning = Boolean(xml_max_length && currentLength > xml_max_length);

  return (
    <div className="flex flex-col">
      <div className="flex items-center justify-between mb-1.5">
        {label ? (
          <label htmlFor={name} className="text-sm font-medium text-gray-700">
            {label} {required && <span className="text-red-500">*</span>}
          </label>
        ) : <div />}
        {error && <span className="text-xs font-semibold text-red-500 ml-auto pl-2">{error}</span>}
      </div>
      <input
        type={inputType}
        id={name}
        name={name}
        autoComplete="off"
        ref={finalRef}
        required={required}
        maxLength={max_length || undefined}
        placeholder={placeholder || field?.placeholder || ''}
        className={`w-full h-[38px] px-3 py-1.5 border border-gray-300 rounded-md shadow-2xs text-sm text-gray-800 bg-white placeholder-gray-400 
                    focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500
                    ${error ? 'border-red-500 focus:ring-red-500' : ''}`}
        {...filteredInputProps}
      />
      {showXmlLimitWarning && (
        <span className="mt-1 text-xs font-medium text-amber-700 bg-amber-50 border border-amber-200 rounded px-2 py-0.5 inline-flex items-center w-fit">
          {currentLength}/{xml_max_length} chars (XML SEFAZ truncará para {xml_max_length})
        </span>
      )}
    </div>
  );
});

/** * Componente de TextArea * Para campos de texto longo. */
export const TextAreaInput = ({ field, value, onChange, error, modelName, ...props }) => {
  const { label, name, required, placeholder, max_length, xml_max_length } = field || {};
  const currentLength = String(value ?? '').length;
  const showXmlLimitWarning = Boolean(xml_max_length && currentLength > xml_max_length);

  return (
    <div className="flex flex-col">
      <div className="flex items-center justify-between mb-1.5">
        <label htmlFor={name} className="text-sm font-medium text-gray-700">
          {label} {required && <span className="text-red-500">*</span>}
        </label>
        {error && <span className="text-xs font-semibold text-red-500 ml-auto pl-2">{error}</span>}
      </div>
      <textarea
        id={name}
        name={name}
        autoComplete="off"
        value={value || ''}
        onChange={onChange}
        required={required}
        maxLength={max_length || undefined}
        placeholder={placeholder || `Digite ${label.toLowerCase()}...`}
        rows={5}
        className={`w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm placeholder-gray-400 
                    focus:outline-none focus:ring-blue-500 focus:border-blue-500
                    ${error ? 'border-red-500' : ''}`}
        {...props}
      />
      {showXmlLimitWarning && (
        <span className="mt-1 text-xs font-medium text-amber-700 bg-amber-50 border border-amber-200 rounded px-2 py-0.5 inline-flex items-center w-fit">
          {currentLength}/{xml_max_length} chars (XML SEFAZ truncará para {xml_max_length})
        </span>
      )}
    </div>
  );
};


/** * Componente Wrapper para o input mascarado. * Ele herda todas as props do TextInput, mas adiciona a funcionalidade de máscara. */
export const MaskedInput = IMaskMixin(TextInput);


/** * Componente de Input Booleano (Dropdown Sim/Não) * Renderiza como um <select> com opções "Sim" e "Não". */
export const BooleanInput = ({ field, value, onChange, error, modelName, disabled, placeholder, ...props }) => {
  const { label, name, required } = field || {};

  const isSituacaoField = name ? name.toLowerCase().includes('situacao') : false;
  const trueLabel = isSituacaoField ? 'Ativo' : 'Sim';
  const falseLabel = isSituacaoField ? 'Inativo' : 'Não';

  const isTrue = value === true || value === 'true' || value === 1 || value === '1';

  const handleToggle = () => {
    if (disabled) return;
    onChange({
      target: {
        name: name,
        value: !isTrue,
      },
    });
  };

  return (
    <div className="flex flex-col">
      <div className="flex items-center justify-between mb-1.5">
        {label ? (
          <label htmlFor={name} className="text-sm font-medium text-gray-700">
            {label} {required && <span className="text-red-500">*</span>}
          </label>
        ) : <div />}
        {error && <span className="text-xs font-semibold text-red-500 ml-auto pl-2">{error}</span>}
      </div>

      {/* Caixa do Campo no Padrão do Sistema */}
      <div
        onClick={handleToggle}
        className={`w-full h-[38px] px-3 border border-gray-300 rounded-md shadow-2xs bg-white flex items-center justify-between cursor-pointer select-none hover:border-gray-400 focus-within:ring-2 focus-within:ring-teal-500 ${disabled ? 'opacity-50 cursor-not-allowed bg-gray-50' : ''
          } ${error ? 'border-red-500' : ''}`}
      >
        {/* Rótulo de Status na Esquerda */}
        <span className={`text-sm ${isTrue ? 'text-gray-800' : 'text-gray-500'}`}>
          {isTrue ? trueLabel : falseLabel}
        </span>

        {/* Toggle Switch Elegante em Teal no canto direito */}
        <div
          className={`relative inline-flex h-[18px] w-8 shrink-0 cursor-pointer rounded-full p-0.5 transition-colors duration-200 ease-in-out ${isTrue ? 'bg-teal-600' : 'bg-gray-200 border border-gray-300'
            }`}
        >
          <span
            className={`pointer-events-none inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow-xs ring-0 transition duration-200 ease-in-out ${isTrue ? 'translate-x-3.5' : 'translate-x-0'
              }`}
          />
        </div>
      </div>
    </div>
  );
};

/**
 * Componente para gerenciar itens de pedido (Produto + Quantidade)
 * Armazena como JSON: [{ id_produto: 1, quantidade: 10 }, ...]
 */
export const OrderItemsInput = ({ field, value, onChange, error, formData }) => {
  const { label, name, required } = field;
  // Garante que items seja um array
  const items = Array.isArray(value) ? value : [];

  const isComplemento = formData?.tipo_operacao === 'complemento' || formData?.tipo_operacao === 'Complementar';
  const isImportedOrder = isPedidoImportado(formData);

  const [expandedItems, setExpandedItems] = useState({});
  const [focusedInput, setFocusedInput] = useState(null);
  const productSelectRefs = useRef({});
  const pendingFocusIndexRef = useRef(null);

  useEffect(() => {
    const targetIndex = pendingFocusIndexRef.current;
    if (targetIndex !== null && productSelectRefs.current[targetIndex]) {
      productSelectRefs.current[targetIndex].focus();
      pendingFocusIndexRef.current = null;
    }
  }, [items.length]);
  const toggleExpand = (index) => {
    setExpandedItems(prev => ({ ...prev, [index]: !prev[index] }));
  };

  const calculateTotals = (item) =>
    recalcularItemPedido(item, { isImportedOrder, isComplemento });

  const calculateFromTotal = (item) =>
    recalcularItemPorTotal(item, { isImportedOrder, isComplemento });

  const calculateFromValorIpi = (item) =>
    recalcularItemPorValorIpi(item, { isImportedOrder, isComplemento });

  const handleAddItem = () => {
    const newItem = { id_produto: null, quantidade: 1, valor_unitario: null, ipi_aliquota: 0, valor_ipi: null, total_com_ipi: null };
    const newItems = [...items, newItem];
    pendingFocusIndexRef.current = newItems.length - 1;
    triggerChange(newItems);
  };

  const handleRemoveItem = (index) => {
    const newItems = items.filter((_, i) => i !== index);
    triggerChange(newItems);
  };

  const handleItemChange = (index, key, val) => {
    const newItems = [...items];
    let item = { ...newItems[index], [key]: val };

    if (key === 'total_com_ipi') {
      item = calculateFromTotal(item);
    } else if (key === 'valor_ipi') {
      item = calculateFromValorIpi(item);
    } else {
      item = calculateTotals(item);
    }

    newItems[index] = item;
    triggerChange(newItems);
  };

  const handleProductChange = (index, option) => {
    const newItems = [...items];
    const product = option ? option.original : null;
    const productPrice = (product && Number(product.preco) > 0) ? Number(product.preco) : null;

    let item = {
      ...newItems[index],
      id_produto: option ? option.value : null,
      sku: product ? product.sku : '',
      descricao: product ? product.descricao : '',
      valor_unitario: productPrice,
      peso: product ? Number(product.peso) : 0,
      ipi_aliquota: isImportedOrder ? 0 : (product ? Number(product.ipi_aliquota) : 0),
      ...(isImportedOrder ? { valor_ipi: null } : {})
    };

    item = calculateTotals(item);
    newItems[index] = item;
    triggerChange(newItems);
  };

  const triggerChange = (newItems) => {
    onChange({
      target: {
        name: name,
        value: newItems
      }
    });
  };

  return (
    <div className="flex flex-col space-y-3 md:col-span-3">
      {isComplemento && (
        <div className="bg-teal-50 border-l-4 border-teal-600 p-4 rounded-r-lg shadow-sm space-y-2 mb-2 animate-fade-in">
          <div className="flex items-center gap-2 text-teal-800 font-bold text-sm">
            <Info className="w-5 h-5 text-teal-600 shrink-0" />
            <span>Guia Rápido: Nota Fiscal Complementar (NFe)</span>
          </div>
          <div className="text-teal-950 text-xs leading-relaxed space-y-1.5">
            <p>
              Esta é uma <strong>Nota Fiscal Complementar (Finalidade 2)</strong>. Ela serve unicamente para acrescentar valores, quantidades ou tributos que foram declarados a menor na nota original.
            </p>
            <ul className="list-disc list-inside space-y-1.5 pl-1 pt-1 font-medium text-teal-850">
              <li>
                <strong className="text-teal-950">Apenas os itens complementados:</strong>
                Remova os produtos que não sofreram nenhuma alteração clicando na lixeira vermelha (<Trash2 className="w-3.5 h-3.5 inline text-red-500" />). A nota <strong>não</strong> deve duplicar a original inteira, sob risco de duplicar as vendas e impostos!
              </li>
              <li>
                <strong className="text-teal-950">Diferença de Preço ou Quantidade:</strong>
                Se o preço ou quantidade estavam menores na nota original, informe apenas a <strong>diferença</strong> neste rascunho.
              </li>
            </ul>
          </div>
        </div>
      )}

      <div className="space-y-3">
        {items.map((item, index) => (
          <div key={index} className="grid grid-cols-1 md:grid-cols-7 gap-x-3 gap-y-3 items-start">
            {/* Produto (3 cols) */}
            <div className="md:col-span-3 flex flex-col">
              {index === 0 && (
                <label className="mb-1.5 text-sm font-medium text-gray-700">
                  Produto
                </label>
              )}
              <AsyncProductSelect
                ref={(el) => {
                  productSelectRefs.current[index] = el;
                }}
                value={item.id_produto}
                onChange={(opt) => handleProductChange(index, opt)}
                error={!item.id_produto && error}
              />
            </div>

            {/* Quantidade (1 col) */}
            <div className="md:col-span-1 flex flex-col">
              {index === 0 && (
                <label className="mb-1.5 text-sm font-medium text-gray-700">
                  Qtd
                </label>
              )}
              <input
                type="number"
                value={item.quantidade}
                onChange={(e) => handleItemChange(index, 'quantidade', e.target.value === '' ? '' : Number(e.target.value))}
                className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-blue-500 focus:border-blue-500 text-sm text-gray-800 bg-white"
                placeholder="Qtd"
                min={isComplemento ? "0" : "1"}
              />
            </div>

            {/* Valor Unitário (1 col) */}
            <div className="md:col-span-1 flex flex-col">
              {index === 0 && (
                <label className="mb-1.5 text-sm font-medium text-gray-700">
                  Valor Unit. (R$)
                </label>
              )}
              <IMaskInput
                mask={MASKS['currency'].mask}
                blocks={{
                  num: { ...MASKS['currency'].blocks.num, padFractionalZeros: false }
                }}
                lazy={MASKS['currency'].lazy}
                value={
                  focusedInput?.index === index && focusedInput?.key === 'valor_unitario'
                    ? undefined
                    : (item.valor_unitario !== undefined && item.valor_unitario !== null && item.valor_unitario !== '' && Number(item.valor_unitario) !== 0
                      ? (!isNaN(Number(item.valor_unitario))
                        ? Number(item.valor_unitario).toFixed(2).replace('.', ',')
                        : String(item.valor_unitario).replace('.', ','))
                      : '')
                }
                unmask={true}
                onFocus={() => setFocusedInput({ index, key: 'valor_unitario' })}
                onBlur={() => setFocusedInput(null)}
                onAccept={(val, mask) => {
                  let rawVal = mask.unmaskedValue;
                  if (rawVal !== undefined && rawVal !== null && rawVal !== '') {
                    const parsed = parseFloat(String(rawVal).replace(',', '.'));
                    const hasExisting = item.valor_unitario !== '' && item.valor_unitario !== null && item.valor_unitario !== undefined;
                    if (!isNaN(parsed) && (!hasExisting || parsed !== Number(item.valor_unitario))) {
                      handleItemChange(index, 'valor_unitario', parsed);
                    }
                  } else if (
                    item.valor_unitario !== '' &&
                    item.valor_unitario !== null &&
                    item.valor_unitario !== undefined &&
                    Number(item.valor_unitario) !== 0
                  ) {
                    handleItemChange(index, 'valor_unitario', '');
                  }
                }}
                className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-blue-500 focus:border-blue-500 text-sm text-gray-800 bg-white"
                placeholder="0,00"
              />
            </div>

            {/* Valor IPI (1 col) */}
            <div className="md:col-span-1 flex flex-col">
              {index === 0 && (
                <label className="mb-1.5 text-sm font-medium text-gray-700">
                  Valor IPI (R$)
                </label>
              )}
              <IMaskInput
                mask={MASKS['currency'].mask}
                blocks={{
                  num: { ...MASKS['currency'].blocks.num, padFractionalZeros: false }
                }}
                lazy={MASKS['currency'].lazy}
                value={
                  item.valor_ipi !== undefined && item.valor_ipi !== null && item.valor_ipi !== '' && Number(item.valor_ipi) !== 0
                    ? (!isNaN(Number(item.valor_ipi))
                      ? Number(item.valor_ipi).toFixed(2).replace('.', ',')
                      : String(item.valor_ipi).replace('.', ','))
                    : ''
                }
                unmask={true}
                readOnly={true}
                className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-blue-500 focus:border-blue-500 text-sm text-gray-800 bg-white"
                placeholder="0,00"
              />
            </div>

            {/* Total com IPI + Lixeira (1 col) */}
            <div className="md:col-span-1 flex flex-col">
              {index === 0 && (
                <label className="mb-1.5 text-sm font-medium text-gray-700">
                  Total c/ IPI (R$)
                </label>
              )}
              <div className="flex items-center gap-1.5">
                <div className="flex-1 min-w-0">
                  <IMaskInput
                    mask={MASKS['currency'].mask}
                    blocks={{
                      num: { ...MASKS['currency'].blocks.num, padFractionalZeros: false }
                    }}
                    lazy={MASKS['currency'].lazy}
                    value={
                      focusedInput?.index === index && focusedInput?.key === 'total_com_ipi'
                        ? undefined
                        : (item.total_com_ipi !== undefined && item.total_com_ipi !== null && item.total_com_ipi !== '' && Number(item.total_com_ipi) !== 0
                          ? (!isNaN(Number(item.total_com_ipi))
                            ? Number(item.total_com_ipi).toFixed(2).replace('.', ',')
                            : String(item.total_com_ipi).replace('.', ','))
                          : '')
                    }
                    unmask={true}
                    onFocus={() => setFocusedInput({ index, key: 'total_com_ipi' })}
                    onBlur={() => setFocusedInput(null)}
                    onAccept={(val, mask) => {
                      let rawVal = mask.unmaskedValue;
                      if (rawVal !== undefined && rawVal !== null && rawVal !== '') {
                        const parsed = parseFloat(String(rawVal).replace(',', '.'));
                        const hasExisting = item.total_com_ipi !== '' && item.total_com_ipi !== null && item.total_com_ipi !== undefined;
                        if (!isNaN(parsed) && (!hasExisting || parsed !== Number(item.total_com_ipi))) {
                          handleItemChange(index, 'total_com_ipi', parsed);
                        }
                      } else if (
                        item.total_com_ipi !== '' &&
                        item.total_com_ipi !== null &&
                        item.total_com_ipi !== undefined &&
                        Number(item.total_com_ipi) !== 0
                      ) {
                        handleItemChange(index, 'total_com_ipi', '');
                      }
                    }}
                    className="w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-blue-500 focus:border-blue-500 text-sm font-semibold text-gray-800 bg-white"
                    placeholder="0,00"
                  />
                </div>
                {items.length > 1 && (
                  <button
                    type="button"
                    onClick={() => handleRemoveItem(index)}
                    className="p-2 text-gray-400 hover:text-red-600 transition-colors shrink-0"
                    title="Remover item"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                )}
              </div>
            </div>
          </div>
        ))}
      </div>

      <div className="pt-2">
        <button
          type="button"
          onClick={handleAddItem}
          className="w-full py-2.5 px-4 border border-dashed border-gray-300 hover:border-teal-600 bg-gray-50/60 hover:bg-teal-50/40 text-gray-600 hover:text-teal-700 rounded-md text-xs font-semibold flex items-center justify-center gap-2 transition-all shadow-2xs group"
        >
          <div className="p-1 rounded bg-white group-hover:bg-teal-600 text-gray-500 group-hover:text-white border border-gray-200 group-hover:border-teal-600 transition-colors shadow-2xs">
            <Plus className="w-3.5 h-3.5" />
          </div>
          <span>Adicionar Item ao Pedido</span>
        </button>
      </div>

      {error && <span className="mt-1 text-xs text-red-500">{error}</span>}
    </div>
  );
};

const AsyncProductSelect = React.forwardRef(({ value, onChange, error }, ref) => {
  const [selectedOption, setSelectedOption] = useState(null);

  const loadOptions = (inputValue, callback) => {
    api.get(`/generic/produtos`, {
      params: { search_term: inputValue, limit: 1000, situacao: 'true' }
    }).then(response => {
      const options = response.data.items.map(item => ({
        value: item.id_sequencial,
        label: item.descricao,
        original: item
      }));
      callback(options);
    }).catch(() => callback([]));
  };

  useEffect(() => {
    if (value && (!selectedOption || selectedOption.value !== value)) {
      api.get(`/generic/produtos/${value}`)
        .then(response => {
          const item = response.data;
          setSelectedOption({ value: item.id_sequencial, label: item.descricao, original: item });
        })
        .catch(() => setSelectedOption({ value, label: `Código #${value}` }));
    } else if (!value) {
      setSelectedOption(null);
    }
  }, [value]);

  return (
    <AsyncSelect
      ref={ref}
      cacheOptions
      defaultOptions
      loadOptions={loadOptions}
      value={selectedOption}
      onChange={(opt) => {
        setSelectedOption(opt);
        onChange(opt);
      }}
      autoComplete="off"
      placeholder="Buscar produto..."
      menuPortalTarget={document.body}
      styles={REACT_SELECT_CUSTOM_STYLES(!!error)}
      isClearable={true}
    />
  );
});

export const SelectInput = ({ field, value, onChange, error, options = [], modelName, formData, disabled, placeholder, ...props }) => {
  const { label, name, required } = field || {};

  const formattedOptions = React.useMemo(() => {
    return (options || []).map((opt) => ({
      value: typeof opt === 'object' ? opt.value : opt,
      label: typeof opt === 'object' ? formatLabel(opt.label || opt.value) : formatLabel(opt),
    }));
  }, [options]);

  const selectedOption = React.useMemo(() => {
    if (value === null || value === undefined || value === '') return null;
    const stringVal = String(value);
    return formattedOptions.find((opt) => String(opt.value) === stringVal) || { value, label: formatLabel(String(value)) };
  }, [value, formattedOptions]);

  const handleChange = (selected) => {
    const val = selected ? selected.value : null;
    onChange({
      target: {
        name: name,
        value: val,
      },
    });
  };

  return (
    <div className="flex flex-col">
      <div className="flex items-center justify-between mb-1.5">
        {label ? (
          <label htmlFor={name} className="text-sm font-medium text-gray-700">
            {label} {required && <span className="text-red-500">*</span>}
          </label>
        ) : <div />}
        {error && <span className="text-xs font-semibold text-red-500 ml-auto pl-2">{error}</span>}
      </div>
      <Select
        id={name}
        name={name}
        autoComplete="off"
        isDisabled={disabled}
        options={formattedOptions}
        value={selectedOption}
        onChange={handleChange}
        placeholder={placeholder || field?.placeholder || "Selecione..."}
        classNamePrefix="react-select"
        menuPortalTarget={document.body}
        styles={REACT_SELECT_CUSTOM_STYLES(!!error)}
        isClearable={true}
        {...props}
      />
    </div>
  );
};

/** * Componente de MultiSelect (Dropdown com múltipla seleção) */
export const MultiSelectInput = ({ field, value, onChange, error, options = [], modelName, ...props }) => {
  const { label, name, required } = field;

  // Garante que value seja um array
  const selectedValues = Array.isArray(value) ? value : [];

  // Mapeia os valores selecionados para objetos {label, value} que o react-select entende
  const selectedOptions = options.filter(opt => selectedValues.includes(opt.value));

  const handleChange = (selected) => {
    // selected é um array de objetos [{label, value}, ...] ou null
    const newValues = selected ? selected.map(opt => opt.value) : [];

    onChange({
      target: {
        name: name,
        value: newValues
      }
    });
  };

  return (
    <div className="flex flex-col">
      <label htmlFor={name} className="mb-1.5 text-sm font-medium text-gray-700">
        {label} {required && <span className="text-red-500">*</span>}
      </label>
      <Select
        isMulti
        name={name}
        autoComplete="off"
        closeMenuOnSelect={false}
        options={options}
        value={selectedOptions}
        onChange={handleChange}
        placeholder="Selecione..."
        className="basic-multi-select"
        classNamePrefix="select"
        menuPortalTarget={document.body}
        styles={REACT_SELECT_CUSTOM_STYLES(!!error)}
        {...props}
      />
      {error && <span className="mt-1 text-xs text-red-500">{error}</span>}
    </div>
  );
};

/**
 * Componente para construir filtros padrão dinâmicos (ex: Magento)
 * Armazena: [{ field: 'status', value: ['pending'] }, ...]
 */
export const DefaultFiltersInput = ({ field, value: activeFilters = [], onChange, error, options = [] }) => {
  const { label, name, required } = field;
  const [expandedField, setExpandedField] = useState(null);

  // Garante que activeFilters seja sempre um array
  const filters = Array.isArray(activeFilters) ? activeFilters : [];
  const availableFields = options || [];

  const handleFilterChange = (fieldName, newValue) => {
    let newFilters = [...filters];
    const existingIndex = newFilters.findIndex(f => f.field === fieldName);

    if (newValue === null || newValue === '' || (Array.isArray(newValue) && newValue.length === 0)) {
      // Remove o filtro se o valor for limpo
      newFilters = newFilters.filter(f => f.field !== fieldName);
    } else {
      if (existingIndex >= 0) {
        newFilters[existingIndex] = { ...newFilters[existingIndex], value: newValue };
      } else {
        newFilters.push({ field: fieldName, value: newValue });
      }
    }

    onChange({ target: { name, value: newFilters } });
  };

  const renderValueInput = (fieldConfig) => {
    const currentFilter = filters.find(f => f.field === fieldConfig.value);
    const currentValue = currentFilter ? currentFilter.value : '';

    const commonClasses = "w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none";

    // Data
    if (fieldConfig.type === 'date') {
      return (
        <input
          type="date"
          autoComplete="off"
          value={Array.isArray(currentValue) ? (currentValue[0] || '') : currentValue}
          onChange={(e) => handleFilterChange(fieldConfig.value, e.target.value)}
          className={commonClasses}
        />
      );
    }

    // Para todos os outros tipos (text, select, multiselect, etc), usamos CreatableSelect com suporte a múltiplos valores (OU)
    const selectOptions = fieldConfig.options || [];

    // Normaliza os valores atuais em um array de strings
    const currentArrayValues = Array.isArray(currentValue)
      ? currentValue
      : (typeof currentValue === 'string' && currentValue.trim() !== '' ? currentValue.split(',').map(s => s.trim()) : []);

    // Transforma os valores para o formato { value, label } exigido pelo CreatableSelect
    const selectedValues = currentArrayValues.map(v => {
      const foundOption = selectOptions.find(o => String(o.value) === String(v));
      return foundOption ? foundOption : { value: v, label: v };
    });

    return (
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-[11px] font-medium text-blue-600 bg-blue-50 px-2 py-0.5 rounded border border-blue-100">
            💡 Filtro com lógica "OU" (digite e pressione Enter para adicionar múltiplos valores)
          </span>
          {selectOptions.length > 0 && (
            <button
              type="button"
              onClick={() => handleFilterChange(fieldConfig.value, selectOptions.map(o => o.value))}
              className="text-[10px] uppercase tracking-wider text-blue-600 hover:text-blue-800 font-bold ml-2"
            >
              Selecionar Todos
            </button>
          )}
        </div>
        <CreatableSelect
          isMulti
          options={selectOptions}
          closeMenuOnSelect={false}
          value={selectedValues}
          onChange={(opts) => {
            const vals = opts ? opts.map(o => o.value) : [];
            handleFilterChange(fieldConfig.value, vals);
          }}
          placeholder={`Digite um ou mais valores para ${fieldConfig.label.toLowerCase()}...`}
          formatCreateLabel={(inputValue) => `Adicionar "${inputValue}"`}
          className="text-sm"
          menuPortalTarget={document.body}
          styles={{
            menuPortal: base => ({ ...base, zIndex: 9999 }),
            multiValue: (base) => ({
              ...base,
              backgroundColor: '#eff6ff',
              borderRadius: '0.375rem',
              border: '1px solid #bfdbfe'
            }),
            multiValueLabel: (base) => ({
              ...base,
              color: '#1e40af',
              fontWeight: 500,
              fontSize: '0.85rem'
            }),
            multiValueRemove: (base) => ({
              ...base,
              color: '#3b82f6',
              ':hover': {
                backgroundColor: '#dbeafe',
                color: '#1d4ed8'
              }
            })
          }}
        />
      </div>
    );
  };

  return (
    <div className="flex flex-col space-y-3 md:col-span-2">
      <div className="flex items-center justify-between">
        <label className="text-sm font-medium text-gray-700">
          {label} {required && <span className="text-red-500">*</span>}
        </label>
        <button
          type="button"
          onClick={() => onChange({ target: { name, value: [] } })}
          className="text-xs text-red-600 hover:text-red-800 font-bold uppercase tracking-wider"
        >
          Limpar Filtros
        </button>
      </div>

      <div className="space-y-2 max-h-[50vh] overflow-y-auto pr-2 custom-scrollbar border rounded-lg p-2 bg-gray-50/30">
        {availableFields.map((f) => {
          const isExpanded = expandedField === f.value;
          const currentFilter = filters.find(filter => filter.field === f.value);
          const hasActiveFilter = !!currentFilter;

          return (
            <div key={f.value} className={`border rounded-lg transition-all bg-white ${hasActiveFilter ? 'border-blue-200 shadow-sm' : 'border-gray-200'}`}>
              <button
                type="button"
                onClick={() => setExpandedField(isExpanded ? null : f.value)}
                className="w-full flex items-center justify-between p-3 text-left"
              >
                <div className="flex items-center gap-3">
                  <span className={`text-sm font-semibold ${hasActiveFilter ? 'text-blue-700' : 'text-gray-700'}`}>
                    {f.label}
                    {hasActiveFilter && f.type === 'multiselect' && Array.isArray(currentFilter.value) && (
                      <span className="ml-2 text-xs font-normal text-blue-500">
                        ({currentFilter.value.length})
                      </span>
                    )}
                  </span>
                  {hasActiveFilter && <CheckCircle2 size={14} className="text-blue-500" />}
                </div>
                {isExpanded ? <ChevronUp size={16} className="text-gray-400" /> : <ChevronDown size={16} className="text-gray-400" />}
              </button>

              {isExpanded && (
                <div className="px-3 pb-3 pt-0 animate-fade-in">
                  {renderValueInput(f)}
                </div>
              )}
            </div>
          );
        })}
        {availableFields.length === 0 && (
          <div className="text-center py-6 text-gray-500 text-sm">
            Nenhum filtro disponível para configuração.
          </div>
        )}
      </div>
      {error && <span className="mt-1 text-xs text-red-500">{error}</span>}
    </div>
  );
};


/** * Componente de Select Assíncrono com busca (para Foreign Keys) * Usa react-select/async */
export const AsyncSelectInput = ({ field, value, onChange, error, modelName, formData, ...props }) => {
  const { label, name, required, foreign_key_model, foreign_key_label_field } = field;

  // Estado para o objeto de seleção { value, label } e para o carregamento inicial
  const [selectedOption, setSelectedOption] = useState(null);
  const [isLoading, setIsLoading] = useState(false);

  // Helper para formatar o label (Exibe Fantasia junto com Razão Social para Cadastros)
  const getOptionLabel = (item) => {
    if (foreign_key_model === 'cadastros') {
      const razao = item.nome_razao || '';
      const fantasia = item.fantasia;
      if (fantasia && fantasia.trim() !== '' && fantasia !== razao) {
        return `${razao} (${fantasia})`;
      }
      return razao;
    }
    return item[foreign_key_label_field] || `Código #${item.id_sequencial ?? item.id}`;
  };

  // 1. Função para carregar opções (busca)
  const loadOptions = (inputValue, callback) => {
    if (!foreign_key_model || !foreign_key_label_field) return callback([]);

    // Filtros automáticos baseados no nome do campo para Cadastros
    const filters = [];
    if (foreign_key_model === 'cadastros') {
      if (name === 'id_vendedor' || name === 'vendedor') {
        filters.push({ field: 'tipo_cadastro', operator: 'equals', value: 'vendedor' });
      } else if (name === 'id_transportadora' || name === 'transportadora' || field.name === 'transportadora_padrao_id') {
        filters.push({ field: 'tipo_cadastro', operator: 'equals', value: 'transportadora' });
      } else if (name === 'id_cliente' || name === 'cliente') {
        filters.push({ field: 'tipo_cadastro', operator: 'equals', value: 'cliente' });
      } else if (name === 'id_fornecedor' || name === 'fornecedor') {
        // No módulo de Contas, permitimos selecionar qualquer cadastro (Fornecedor, Cliente, Transportadora)
        if (modelName !== 'contas') {
          filters.push({ field: 'tipo_cadastro', operator: 'equals', value: 'fornecedor' });
        }
      }
    }

    // Filtro dinâmico para Plano de Contas baseado no Tipo de Conta (Pagar/Receber)
    if (foreign_key_model === 'classificacao_contabil' && modelName === 'contas') {
      const tipoConta = formData?.tipo_conta;
      if (tipoConta === 'A Receber') {
        filters.push({ field: 'tipo_movimentacao', operator: 'equals', value: 'Entrada' });
      } else if (tipoConta === 'A Pagar') {
        filters.push({ field: 'tipo_movimentacao', operator: 'neq', value: 'Entrada' });
      }
    }

    const params = {
      search_term: inputValue,
      limit: 1000
    };

    if (filters.length > 0) {
      params.filters = JSON.stringify(filters);
    }

    api.get(`/generic/${foreign_key_model}`, {
      params
    }).then(response => {
      const options = response.data.items.map(item => ({
        value: item.id_sequencial ?? item.id,
        label: getOptionLabel(item)
      }));
      callback(options);
    }).catch(() => {
      callback([]);
    });
  };

  // 2. Efeito para carregar o label do valor inicial (quando 'value' é um ID)
  useEffect(() => {
    // Se temos um ID (value), mas ainda não temos o objeto de seleção correspondente
    if (value && (!selectedOption || selectedOption.value !== value)) {
      setIsLoading(true);
      api.get(`/generic/${foreign_key_model}/${value}`)
        .then(response => {
          const item = response.data;
          const fetchedLabel = getOptionLabel(item);
          const targetVal = item.id_sequencial ?? item.id;
          setSelectedOption({ value: targetVal, label: fetchedLabel });
          if (targetVal !== value && typeof onChange === 'function') {
            onChange({ target: { name, value: targetVal } });
          }
        })
        .catch(() => {
          setSelectedOption({ value: value, label: `ID ${value} (Não encontrado)` });
        })
        .finally(() => {
          setIsLoading(false);
        });
    } else if (!value && selectedOption) {
      // Se o valor for limpo externamente (ex: formulário resetado), limpa nosso estado
      setSelectedOption(null);
    }
  }, [value, foreign_key_model, foreign_key_label_field]); // Depende apenas do ID vindo de fora

  // 3. Handler para quando o usuário seleciona um item
  const handleChange = (newlySelectedOption) => {
    // O react-select nos dá o objeto { value, label } ou null
    setSelectedOption(newlySelectedOption);

    // Simula o evento onChange que o GenericForm espera
    onChange({
      target: {
        name: name,
        value: newlySelectedOption ? newlySelectedOption.value : null, // Envia apenas o ID
      },
    });
  };

  // 5. Estilização (básica, para combinar com os outros inputs)
  const customStyles = {
    control: (provided, state) => ({
      ...provided,
      minHeight: '42px', // Altura similar aos outros inputs
      borderColor: error ? '#ef4444' : (state.isFocused ? '#3b82f6' : '#d1d5db'),
      boxShadow: state.isFocused ? '0 0 0 1px #3b82f6' : '0 1px 2px 0 rgb(0 0 0 / 0.05)',
      '&:hover': {
        borderColor: state.isFocused ? '#3b82f6' : '#d1d5db'
      },
    }),
    menu: (provided) => ({
      ...provided,
      zIndex: 20 // Garante que o dropdown fique sobre outros campos
    }),
    menuPortal: (base) => ({ ...base, zIndex: 9999 })
  };

  return (
    <div className="flex flex-col">
      <div className="flex items-center justify-between mb-1.5">
        <label htmlFor={name} className="text-sm font-medium text-gray-700">
          {label} {required && <span className="text-red-500">*</span>}
        </label>
        {error && <span className="text-xs font-semibold text-red-500 ml-auto pl-2">{error}</span>}
      </div>
      <AsyncSelect
        id={name}
        name={name}
        autoComplete="off"
        cacheOptions
        defaultOptions // Carrega opções vazias no início
        loadOptions={loadOptions}
        value={selectedOption}
        onChange={handleChange}
        placeholder="Digite para buscar..."
        noOptionsMessage={({ inputValue }) =>
          inputValue ? "Nenhum resultado encontrado" : "Digite para buscar"
        }
        menuPortalTarget={document.body}
        loadingMessage={() => "Buscando..."}
        isLoading={isLoading}
        styles={REACT_SELECT_CUSTOM_STYLES(!!error)}
        isClearable
        {...props}
      />
    </div>
  );
};

/** * Componente de Input de Senha * Renderiza um campo type="password" com botão de "Mostrar/Ocultar" */
export const PasswordInput = ({ field, value, onChange, error, modelName, formData, disabled, placeholder, ...props }) => {
  const { label, name, required } = field || {};
  const [showPassword, setShowPassword] = useState(false);

  // Se o valor for um hash bcrypt antigo ($2b$ ou $2a$), esconde a hash e pede nova senha se desejar alterar
  const isLegacyBcryptHash = value && (String(value).startsWith('$2b$') || String(value).startsWith('$2a$'));
  const inputValue = isLegacyBcryptHash ? '' : (value || '');
  const activePlaceholder = isLegacyBcryptHash
    ? '(Senha salva - digite nova para alterar)'
    : (placeholder || field?.placeholder || '');

  const toggleShowPassword = () => {
    setShowPassword((prev) => !prev);
  };

  return (
    <div className="flex flex-col">
      <div className="flex items-center justify-between mb-1.5">
        {label ? (
          <label htmlFor={name} className="text-sm font-medium text-gray-700">
            {label} {required && <span className="text-red-500">*</span>}
          </label>
        ) : <div />}
        {error && <span className="text-xs font-semibold text-red-500 ml-auto pl-2">{error}</span>}
      </div>

      <div className="relative flex items-center">
        <input
          type={showPassword ? 'text' : 'password'}
          id={name}
          name={name}
          autoComplete="new-password"
          value={inputValue}
          onChange={onChange}
          required={required && !isLegacyBcryptHash}
          disabled={disabled}
          placeholder={activePlaceholder}
          className={`w-full h-[38px] px-3 py-1.5 pr-10 border border-gray-300 rounded-md shadow-2xs text-sm text-gray-800 bg-white placeholder-gray-400 
                      focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500
                      ${error ? 'border-red-500 focus:ring-red-500' : ''}
                      ${disabled ? 'bg-gray-100 cursor-not-allowed text-gray-400' : ''}`}
          {...props}
        />
        <button
          type="button"
          onClick={toggleShowPassword}
          disabled={disabled}
          className="absolute right-0 h-[38px] w-9 flex items-center justify-center text-gray-400 hover:text-gray-600 transition-colors"
          aria-label={showPassword ? "Ocultar senha" : "Mostrar senha"}
        >
          {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
        </button>
      </div>
    </div>
  );
};


/** * Componente para Data (calendário) e Data/Hora * Usa o input nativo do HTML5 (<input type="date" />) * que abre um pop-up de calendário. */
export const DateInput = ({ field, value, onChange, error, disabled, modelName, formData, ...props }) => {
  const { label, name, required } = field;

  // O tipo vindo do backend é 'date' or 'datetime'.
  // O tipo do input HTML é 'date' or 'datetime-local'.
  const inputType = field.type === 'datetime' ? 'datetime-local' : 'date';

  /**
   * Formata o valor para o input nativo.
   * O backend envia um ISO string (ex: "2025-11-06T19:56:05Z" ou "2025-11-06").
   * O input type="date" espera "YYYY-MM-DD".
   * O input type="datetime-local" espera "YYYY-MM-DDTHH:MM".
   * * Esta função converte o valor (que pode estar em UTC) para a string
   * no formato LOCAL correto que o input espera.
   */
  const formatValueForInput = (val) => {
    if (!val) return '';

    let dateStr = val;

    // FIX: Se o input for do tipo 'date' e o valor já estiver no formato 'YYYY-MM-DD',
    // retornamos diretamente. Isso evita que o new Date() processe o valor enquanto
    // o usuário digita, o que causava o bug de impedir a digitação manual.
    if (inputType === 'date' && typeof dateStr === 'string' && dateStr.length === 10 && !dateStr.includes('T')) {
      return dateStr;
    }

    // 1. Corrige o bug do JS Date() que trata "YYYY-MM-DD" como UTC.
    // Se for SÓ a data, adiciona a hora local para forçar o fuso correto.
    if (dateStr.length === 10 && !dateStr.includes('T')) {
      dateStr = `${dateStr}T00:00:00`;
    }

    const dateObj = new Date(dateStr);

    // Se a data for inválida, retorna vazio
    if (isNaN(dateObj.getTime())) {
      console.warn(`Valor de data inválido recebido: ${val}`);
      return '';
    }

    // 2. Extrai componentes LOCAIS (não UTC)
    const year = dateObj.getFullYear();
    const month = (dateObj.getMonth() + 1).toString().padStart(2, '0');
    const day = dateObj.getDate().toString().padStart(2, '0');

    if (inputType === 'date') {
      // Formato YYYY-MM-DD
      return `${year}-${month}-${day}`;
    } else {
      // Formato YYYY-MM-DDTHH:MM
      const hours = dateObj.getHours().toString().padStart(2, '0');
      const minutes = dateObj.getMinutes().toString().padStart(2, '0');
      return `${year}-${month}-${day}T${hours}:${minutes}`;
    }
  };

  const formattedValue = formatValueForInput(value);

  return (
    <div className="flex flex-col">
      <div className="flex items-center justify-between mb-1.5">
        {label ? (
          <label htmlFor={name} className="text-sm font-medium text-gray-700">
            {label} {required && <span className="text-red-500">*</span>}
          </label>
        ) : <div />}
        {error && <span className="text-xs font-semibold text-red-500 ml-auto pl-2">{error}</span>}
      </div>
      <input
        type={inputType}
        id={name}
        name={name}
        autoComplete="off"
        value={formattedValue}
        onChange={onChange}
        required={required}
        disabled={disabled}
        className={`w-full h-[38px] px-3 py-1.5 border border-gray-300 rounded-md shadow-2xs text-sm text-gray-800 bg-white placeholder-gray-400 
                    focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500
                    ${error ? 'border-red-500 focus:ring-red-500' : ''}
                    ${disabled ? 'bg-gray-100 cursor-not-allowed text-gray-400' : ''}`}
        {...props}
      />
    </div>
  );
};

/**
 * Formata o objeto ou lista de histórico em texto estruturado e bonito para download em .txt
 */
const formatHistoryTxt = (val, formData, fieldName = '') => {
  const lowerField = fieldName ? fieldName.toLowerCase() : '';
  const isMeli = Boolean(lowerField && (lowerField.includes('meli') || lowerField.includes('mercado')));
  const isShopee = Boolean(lowerField && lowerField.includes('shopee'));
  const isTiktok = Boolean(lowerField && lowerField.includes('tiktok'));
  const pedidoRef =
    (isMeli
      ? (formData?.meli_order_id || formData?.meli_shipment_id)
      : isShopee
      ? formData?.shopee_order_sn
      : isTiktok
      ? formData?.tiktok_order_id
      : formData?.id_pedido_intelipost) ||
    formData?.numero_pedido ||
    formData?.id_sequencial ||
    formData?.id ||
    '';

  const now = new Date();
  const dateFormatted = now.toLocaleDateString('pt-BR') + ' ' + now.toLocaleTimeString('pt-BR');

  let list = [];
  if (Array.isArray(val)) {
    list = val;
  } else if (val && typeof val === 'object') {
    list = [val];
  } else if (typeof val === 'string' && val.trim()) {
    try {
      const parsed = JSON.parse(val);
      if (Array.isArray(parsed)) list = parsed;
      else if (parsed && typeof parsed === 'object') list = [parsed];
      else return val;
    } catch {
      return val;
    }
  }

  const hasTiktokFields = isTiktok || list.some(
    (item) =>
      item &&
      typeof item === 'object' &&
      ('invoice_status' in item ||
        'invalid_reason' in item ||
        'order_status' in item ||
        'tts_notification_id' in item ||
        (item.evento && ['IMPORTACAO', 'ENVIO_XML'].includes(item.evento)))
  );

  const systemTitle = hasTiktokFields
    ? '              HISTÓRICO DE EVENTOS E STATUS - TIKTOK SHOP\n'
    : isShopee
    ? '              HISTÓRICO DE EVENTOS E STATUS - SHOPEE\n'
    : isMeli
    ? '              HISTÓRICO DE EVENTOS E RASTREAMENTO - MERCADO LIVRE\n'
    : '              HISTÓRICO DE OCORRÊNCIAS DE ENTREGA - INTELIPOST\n';

  let text = `================================================================================\n`;
  text += systemTitle;
  text += `================================================================================\n`;
  if (pedidoRef) {
    text += `Pedido / Referência           : ${pedidoRef}\n`;
  }
  text += `Data de Emissão do Relatório  : ${dateFormatted}\n`;
  text += `Total de Eventos Gravados     : ${list.length}\n`;
  text += `================================================================================\n\n`;

  if (list.length === 0) {
    text += `Nenhum evento foi registrado no histórico até o momento.\n`;
    return text;
  }

  const formatItemDate = (dStr) => {
    if (!dStr) return 'N/A';
    try {
      const d = new Date(dStr);
      return isNaN(d.getTime()) ? String(dStr) : d.toLocaleString('pt-BR');
    } catch {
      return String(dStr);
    }
  };

  list.forEach((item, idx) => {
    text += `--------------------------------------------------------------------------------\n`;
    text += ` EVENTO #${idx + 1}\n`;
    text += `--------------------------------------------------------------------------------\n`;
    if (item.status || item.state) {
      text += ` • Status                : ${item.status || 'N/A'}${item.state ? ` (${item.state})` : ''}\n`;
    }
    if (item.substatus !== undefined) {
      text += ` • Substatus             : ${item.substatus === null ? 'null (A caminho / Entregue)' : item.substatus}\n`;
    }
    if (item.nome_referencia || item.status_label) {
      text += ` • Referência / Descrição: ${item.nome_referencia || item.status_label}\n`;
    }
    if (item.micro_state) {
      text += ` • Detalhe (Micro State) : ${item.micro_state}\n`;
    }
    if (item.comentario || item.comment || item.provider_message) {
      text += ` • Mensagem / Comentário : ${item.comentario || item.comment || item.provider_message}\n`;
    }
    const rawTs =
      typeof item.timestamp === 'number' && item.timestamp < 1e12
        ? item.timestamp * 1000
        : item.timestamp;
    const evtDate = item.data_evento || item.event_date || item.date || item.data || rawTs;
    if (evtDate) {
      text += ` • Data do Evento        : ${formatItemDate(evtDate)}\n`;
    }
    const trackCode = item.tracking_code || item.tracking_number;
    if (trackCode) {
      text += ` • Código de Rastreio    : ${trackCode}\n`;
    }
    if (item.tracking_url) {
      text += ` • Link de Rastreio      : ${item.tracking_url}\n`;
    }
    if (item.shipment_id) {
      text += ` • ID Envio (Shipment)   : ${item.shipment_id}\n`;
    }
    if (item.service_id) {
      text += ` • Service ID            : ${item.service_id}\n`;
    }
    if (item.origem) {
      const origemMap = {
        'webhook_ml': 'Webhook Mercado Livre',
        'webhook_shopee': 'Webhook Shopee',
        'manual': 'Alteração Manual no ERP',
        'regra_automatica': 'Gatilho de Regra Automática',
        'api_request': 'Requisição API Shopee'
      };
      text += ` • Origem                : ${origemMap[item.origem] || 'Envio via ERP / Notificação'}\n`;
    }
    if (item.evento) {
      text += ` • Evento / Ação         : ${item.evento}\n`;
    }
    if (item.order_status) {
      text += ` • Status do Pedido      : ${item.order_status}\n`;
    }
    if (item.invoice_status) {
      text += ` • Status da NF-e        : ${item.invoice_status}\n`;
    }
    if (item.invalid_reason) {
      text += ` • Motivo da Rejeição    : ${item.invalid_reason}\n`;
    }
    if (item.package_id) {
      text += ` • ID do Pacote          : ${item.package_id}\n`;
    }
    if (Array.isArray(item.package_ids) && item.package_ids.length > 0) {
      text += ` • IDs dos Pacotes       : ${item.package_ids.join(', ')}\n`;
    }
    if (item.chave_acesso) {
      text += ` • Chave de Acesso NF-e  : ${item.chave_acesso}\n`;
    }
    if (item.numero_nf) {
      text += ` • Número da NF-e        : ${item.numero_nf}\n`;
    }
    if (item.tts_notification_id) {
      text += ` • ID Notificação TikTok : ${item.tts_notification_id}\n`;
    }
    if (item.status_shopee) {
      text += ` • Status Shopee         : ${item.status_shopee}\n`;
    }
    if (item.logistics_status) {
      text += ` • Status Logístico      : ${item.logistics_status}\n`;
    }
    if (item.status_retorno) {
      text += ` • Status de Retorno     : ${item.status_retorno.toUpperCase()}\n`;
    }
    if (item.sucesso !== undefined) {
      text += ` • Status de Execução    : ${item.sucesso ? 'Sucesso (200 OK)' : 'Falha'}\n`;
    }
    if (item.mensagem && item.mensagem !== item.comentario) {
      text += ` • Resposta / Retorno    : ${typeof item.mensagem === 'object' ? JSON.stringify(item.mensagem) : item.mensagem}\n`;
    }
    if (item.volume_number) {
      text += ` • Número do Volume      : ${item.volume_number}\n`;
    }
    if (item.payload) {
      text += ` • Payload Shopee (JSON) : ${typeof item.payload === 'object' ? JSON.stringify(item.payload) : item.payload}\n`;
    }
    const regDate = item.registrado_em || item.recebido_em;
    if (regDate) {
      text += ` • Registrado no ERP em  : ${formatItemDate(regDate)}\n`;
    }
    text += `\n`;
  });

  text += `================================================================================\n`;
  text += `                              FIM DO HISTÓRICO\n`;
  text += `================================================================================\n`;

  return text;
};

/** * Componente de Upload de Arquivo (Converte para Base64 / Suporta downloads) */
export const FileInput = ({ field, value, onChange, error, fileName, formData, onKeyDown, ...props }) => {
  const { label, name, required, placeholder } = field || {};
  const fileInputRef = React.useRef(null);

  const isMeliField = Boolean(name && (name.toLowerCase().includes('meli') || name.toLowerCase().includes('mercado')));
  const isShopeeField = Boolean(name && name.toLowerCase().includes('shopee'));
  const isTiktokField = Boolean(name && name.toLowerCase().includes('tiktok'));
  const isHistoryField = (name && name.toLowerCase().includes('historico')) || Array.isArray(value) || (typeof value === 'object' && value !== null);

  const handleFileChange = (e) => {
    const file = e.target.files[0];
    if (file) {
      if (field?.filename_field) {
        onChange({
          target: {
            name: field.filename_field,
            value: file.name,
          },
        });
      }

      const reader = new FileReader();
      reader.onload = () => {
        const base64String = reader.result.split(',')[1];
        onChange({
          target: {
            name: name,
            value: base64String,
          },
        });
      };
      reader.readAsDataURL(file);
    }
  };

  const handleTriggerClick = () => {
    fileInputRef.current?.click();
  };

  const handleDownload = (e) => {
    e.stopPropagation();
    if (!value) return;

    if (isHistoryField) {
      const formattedTxt = formatHistoryTxt(value, formData, name);
      let filePrefix = 'historico_intelipost';
      let pedidoRef = formData?.id_pedido_intelipost;

      if (isMeliField) {
        filePrefix = 'historico_mercadolivre';
        pedidoRef = formData?.meli_order_id || formData?.meli_shipment_id;
      } else if (isShopeeField) {
        filePrefix = 'historico_shopee';
        pedidoRef = formData?.shopee_order_sn;
      } else if (isTiktokField) {
        filePrefix = 'historico_tiktok';
        pedidoRef = formData?.tiktok_order_id;
      }

      pedidoRef = pedidoRef || formData?.numero_pedido || formData?.id_sequencial || formData?.id || 'pedido';
      const filename = `${filePrefix}_pedido_${pedidoRef}.txt`;

      const link = document.createElement('a');
      link.href = `data:text/plain;charset=utf-8,${encodeURIComponent(formattedTxt)}`;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      return;
    }

    let mimeType = 'text/plain';
    let extension = 'txt';
    let isBase64 = false;

    if (name && name.includes('xml')) {
      mimeType = 'application/xml';
      extension = 'xml';
    } else if (name && name.includes('pdf')) {
      mimeType = 'application/pdf';
      extension = 'pdf';
      isBase64 = true;
    } else if (name && name.includes('certificado')) {
      mimeType = 'application/x-pkcs12';
      extension = 'pfx';
      isBase64 = true;
    }

    const link = document.createElement('a');

    if (isBase64) {
      const cleanValue = String(value).replace(/^data:.*;base64,/, '');
      link.href = `data:${mimeType};base64,${cleanValue}`;
    } else {
      link.href = `data:${mimeType};charset=utf-8,${encodeURIComponent(value)}`;
    }

    link.download = `${name}_${new Date().getTime()}.${extension}`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  let displayText = fileName;
  if (!displayText) {
    let filePrefix = 'historico_intelipost.txt';
    let labelTerm = 'ocorrência(s)';
    let labelTermSingular = 'ocorrência';

    if (isMeliField) {
      filePrefix = 'historico_mercadolivre.txt';
      labelTerm = 'evento(s)';
      labelTermSingular = 'evento';
    } else if (isShopeeField) {
      filePrefix = 'historico_shopee.txt';
      labelTerm = 'evento(s)';
      labelTermSingular = 'evento';
    } else if (isTiktokField) {
      filePrefix = 'historico_tiktok.txt';
      labelTerm = 'evento(s)';
      labelTermSingular = 'evento';
    }

    if (Array.isArray(value)) {
      displayText = `${filePrefix} (${value.length} ${labelTerm})`;
    } else if (value && typeof value === 'object') {
      displayText = `${filePrefix} (1 ${labelTermSingular})`;
    } else if (value) {
      displayText = isHistoryField ? filePrefix : "Arquivo disponível";
    }
  }

  return (
    <div className="flex flex-col">
      {label && (
        <label htmlFor={name} className="mb-1.5 text-sm font-medium text-gray-700">
          {label} {required && <span className="text-red-500">*</span>}
        </label>
      )}

      <div className="relative">
        <input
          type="file"
          id={name}
          name={name}
          accept=".pfx,.xml,.pdf,.txt"
          ref={fileInputRef}
          onChange={handleFileChange}
          className="hidden"
        />

        <div
          onClick={handleTriggerClick}
          className={`w-full h-[38px] px-3 py-1.5 pr-20 border border-gray-300 rounded-md shadow-2xs 
                      cursor-pointer bg-white flex items-center text-sm text-gray-800
                      focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500
                      ${error ? 'border-red-500 focus:ring-red-500' : 'hover:border-gray-400'}`}
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              handleTriggerClick();
            }
            if (onKeyDown) onKeyDown(e);
          }}
        >
          <span className={`truncate ${!displayText ? 'text-gray-400' : 'text-gray-700'}`}>
            {displayText || placeholder || field?.placeholder || ''}
          </span>

          <div className="absolute inset-y-0 right-0 flex items-center pr-2 space-x-1">
            {value && (
              <button
                type="button"
                onClick={handleDownload}
                className="p-1 text-blue-600 hover:text-blue-800 hover:bg-blue-50 rounded-full transition-colors z-10"
                title="Baixar arquivo"
              >
                <Download className="w-4 h-4" />
              </button>
            )}
            <div className="p-1 pointer-events-none text-gray-400">
              <Upload className="w-4 h-4" />
            </div>
          </div>
        </div>
      </div>

      {error && <span className="mt-1 text-xs text-red-500">{error}</span>}
    </div>
  );
};

export const ImageUploadOrUrlInput = ({ field, value, onChange, error, disabled, placeholder, fileName: externalFileName, ...props }) => {
  const { label, name, required } = field || {};
  const fileInputRef = React.useRef(null);
  const [internalFileName, setInternalFileName] = useState('');

  const handleFileChange = (e) => {
    const file = e.target.files[0];
    if (file) {
      setInternalFileName(file.name);
      if (field?.filename_field) {
        onChange({
          target: {
            name: field.filename_field,
            value: file.name,
          },
        });
      }
      const reader = new FileReader();
      reader.onload = () => {
        const rawBase64 = reader.result;
        // Embute o nome do arquivo no cabeçalho do Data URL: data:image/png;name=logo.png;base64,...
        const base64WithName = rawBase64.replace(/^data:(image\/[^;]+);base64,/, `data:$1;name=${encodeURIComponent(file.name)};base64,`);
        onChange({
          target: {
            name: name,
            value: base64WithName,
          },
        });
      };
      reader.readAsDataURL(file);
    }
  };

  const handleTextChange = (e) => {
    setInternalFileName('');
    onChange({
      target: {
        name: name,
        value: e.target.value,
      },
    });
  };

  const handleClear = (e) => {
    e.stopPropagation();
    setInternalFileName('');
    onChange({
      target: {
        name: name,
        value: '',
      },
    });
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleTriggerClick = () => {
    fileInputRef.current?.click();
  };

  const parseFileNameFromDataUrl = (val) => {
    if (!val || typeof val !== 'string') return null;
    const match = val.match(/;name=([^;]+);/);
    if (match && match[1]) {
      try {
        return decodeURIComponent(match[1]);
      } catch {
        return match[1];
      }
    }
    return null;
  };

  const hasValue = !!value;
  const isBase64 = value && String(value).startsWith('data:');
  const currentFileName = externalFileName || internalFileName || parseFileNameFromDataUrl(value) || 'imagem_anexada.png';

  // Se for base64, exibe o nome do arquivo na caixa de texto em vez da hash gigante
  const displayValue = isBase64 ? currentFileName : (value || '');


  return (
    <div className="flex flex-col">
      {label && (
        <label htmlFor={name} className="mb-1.5 text-sm font-medium text-gray-700">
          {label} {required && <span className="text-red-500">*</span>}
        </label>
      )}

      <div className="relative flex items-center">
        <input
          type="file"
          id={`${name}_file`}
          accept="image/*"
          ref={fileInputRef}
          onChange={handleFileChange}
          className="hidden"
          disabled={disabled}
        />

        <div
          className={`w-full h-[38px] px-2.5 border border-gray-300 rounded-md shadow-2xs bg-white 
                      flex items-center gap-2 text-sm text-gray-800 focus-within:ring-2 focus-within:ring-blue-500 focus-within:border-blue-500
                      ${error ? 'border-red-500 focus-within:ring-red-500' : ''}
                      ${disabled ? 'bg-gray-100 cursor-not-allowed text-gray-400' : ''}`}
        >
          {/* Visualização no início do campo antes da URL/Texto */}
          {hasValue && (
            <div className="w-6 h-6 rounded border border-gray-200 overflow-hidden bg-gray-50 flex items-center justify-center shrink-0">
              <img
                src={value}
                alt="preview"
                className="w-full h-full object-cover"
                onError={(e) => {
                  e.target.style.display = 'none';
                }}
              />
            </div>
          )}

          {/* Campo de Texto para colar a URL ou visualizar o Nome do Arquivo */}
          <input
            type="text"
            id={name}
            name={name}
            value={displayValue}
            onChange={handleTextChange}
            readOnly={isBase64}
            placeholder={placeholder || field?.placeholder || ''}
            disabled={disabled}
            className="flex-1 bg-transparent border-none outline-none focus:outline-none focus:ring-0 p-0 text-sm text-gray-800 placeholder-gray-400 min-w-0"
            {...props}
          />

          {/* Botões de Ação na Direita (Limpar e Upload) */}
          <div className="flex items-center gap-1 shrink-0">

            {hasValue && !disabled && (
              <button
                type="button"
                onClick={handleClear}
                className="p-1 text-gray-400 hover:text-red-500 rounded transition-colors"
                title="Limpar imagem"
              >
                <X className="w-4 h-4" />
              </button>
            )}
            <button
              type="button"
              onClick={handleTriggerClick}
              disabled={disabled}
              className="p-1 text-gray-400 hover:text-blue-600 rounded transition-colors"
              title="Carregar arquivo de imagem"
            >
              <Upload className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>

      {error && <span className="mt-1 text-xs text-red-500">{error}</span>}
    </div>
  );
};

/**
 * Componente de Seleção de Cores (Color Picker com Pop-up RGB/HEX)
 */
export const ColorInput = ({ field, value, onChange, error, disabled, placeholder, ...props }) => {
  const { label, name, required } = field || {};
  const colorInputRef = React.useRef(null);

  const colorValue = value || '#3b82f6';

  const handleNativeColorChange = (e) => {
    onChange({
      target: {
        name: name,
        value: e.target.value,
      },
    });
  };

  const handleTextChange = (e) => {
    onChange({
      target: {
        name: name,
        value: e.target.value,
      },
    });
  };

  const handleClear = (e) => {
    e.stopPropagation();
    onChange({
      target: {
        name: name,
        value: '',
      },
    });
  };

  const openPicker = () => {
    if (!disabled) {
      colorInputRef.current?.click();
    }
  };

  return (
    <div className="flex flex-col">
      {label && (
        <label htmlFor={name} className="mb-1.5 text-sm font-medium text-gray-700">
          {label} {required && <span className="text-red-500">*</span>}
        </label>
      )}

      <div className="relative flex items-center">
        <input
          type="color"
          ref={colorInputRef}
          value={colorValue.startsWith('#') && colorValue.length === 7 ? colorValue : '#3b82f6'}
          onChange={handleNativeColorChange}
          disabled={disabled}
          className="absolute opacity-0 pointer-events-none w-0 h-0"
        />

        <div
          className={`w-full h-[38px] px-2.5 border border-gray-300 rounded-md shadow-2xs bg-white 
                      flex items-center gap-2 text-sm text-gray-800 focus-within:ring-2 focus-within:ring-blue-500 focus-within:border-blue-500
                      ${error ? 'border-red-500 focus-within:ring-red-500' : ''}
                      ${disabled ? 'bg-gray-100 cursor-not-allowed text-gray-400' : ''}`}
        >
          {/* Amostra visual de cor que abre o pop-up RGB/HEX */}
          <button
            type="button"
            onClick={openPicker}
            disabled={disabled}
            className="w-6 h-6 rounded-md border border-gray-300 shadow-2xs shrink-0 cursor-pointer transition-transform hover:scale-105 active:scale-95 flex items-center justify-center overflow-hidden"
            style={{ backgroundColor: colorValue }}
            title="Clique para abrir a paleta de cores (RGB / HEX)"
          />

          {/* Campo de texto para visualizar/digitar o código HEX ou RGB */}
          <input
            type="text"
            id={name}
            name={name}
            value={value || ''}
            onChange={handleTextChange}
            placeholder={placeholder || field?.placeholder || '#000000 ou rgb(...)'}
            disabled={disabled}
            className="flex-1 bg-transparent border-none outline-none focus:outline-none focus:ring-0 p-0 text-sm font-mono text-gray-800 placeholder-gray-400 min-w-0"
            {...props}
          />

          {/* Botões de Ação na Direita */}
          <div className="flex items-center gap-1 shrink-0">
            {value && !disabled && (
              <button
                type="button"
                onClick={handleClear}
                className="p-1 text-gray-400 hover:text-red-500 rounded transition-colors"
                title="Limpar cor"
              >
                <X className="w-4 h-4" />
              </button>
            )}
            <button
              type="button"
              onClick={openPicker}
              disabled={disabled}
              className="p-1 text-gray-400 hover:text-blue-600 rounded transition-colors"
              title="Selecionar Cor"
            >
              <Palette className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>

      {error && <span className="mt-1 text-xs text-red-500">{error}</span>}
    </div>
  );
};

// --- Componente de Construtor de Fórmulas Simples e Genérico (Linha Única) ---

const VAR_FRIENDLY_NAMES = {
  'QTD_A_PROCESSAR': 'Qtd. Restante a Embalar',
  'QTD_TOTAL_PEDIDO': 'Qtd. Total do Pedido',
  'QTD_NESTE_VOLUME': 'Qtd. Neste Volume',
  'PESO_ITEM_UNICO': 'Peso do Item',
  'ALTURA_ITEM_UNICO': 'Altura do Item',
  'LARGURA_ITEM_UNICO': 'Largura do Item',
  'COMPRIMENTO_ITEM_UNICO': 'Comprimento do Item',
  'ACRESCIMO_EMBALAGEM': 'Acréscimo Embalagem'
};

const parseStringToTokens = (str) => {
  if (!str || !str.trim()) return [];
  const regex = /([a-zA-Z_][a-zA-Z0-9_]*)|(\d+(?:\.\d+)?)|(>=|<=|==|!=|[+\-*/()><=!])/g;
  const tokens = [];
  let match;

  while ((match = regex.exec(str)) !== null) {
    const val = match[0];
    if (match[1]) {
      tokens.push({ tipo: 'variavel', valor: val });
    } else if (match[2]) {
      tokens.push({ tipo: 'numero', valor: val });
    } else if (match[3]) {
      tokens.push({ tipo: 'operador', valor: val });
    }
  }
  return tokens;
};

export const FormulaBuilderInput = ({ label, formula = [], onChange, variaveisDisponiveis = [] }) => {
  const [typedValue, setTypedValue] = useState('');
  const [isDropdownOpen, setIsDropdownOpen] = useState(false);
  const dropdownRef = useRef(null);
  const inputRef = useRef(null);

  // Normaliza a prop 'formula' para um array de tokens
  const tokens = useMemo(() => {
    if (!formula) return [];
    if (Array.isArray(formula)) return formula;
    if (typeof formula === 'string') {
      const regex = /([a-zA-Z_][a-zA-Z0-9_]*)|(\d+(?:\.\d+)?)|(>=|<=|==|!=|[+\-*/()><=!])/g;
      const parsed = [];
      let match;
      while ((match = regex.exec(formula)) !== null) {
        if (match[1]) parsed.push({ tipo: 'variavel', valor: match[1] });
        else if (match[2]) parsed.push({ tipo: 'numero', valor: match[2] });
        else if (match[3]) parsed.push({ tipo: 'operador', valor: match[3] });
      }
      return parsed;
    }
    return [];
  }, [formula]);

  // Posicao do cursor de inserção no array de tokens (0 <= cursorIndex <= tokens.length)
  const [cursorIndex, setCursorIndex] = useState(tokens.length);

  // Garante que o cursorIndex não ultrapasse os limites ao alterar tokens externamente
  useEffect(() => {
    setCursorIndex((prev) => Math.min(prev, tokens.length));
  }, [tokens.length]);

  // Filtra as variáveis disponíveis baseado no texto digitado
  const filteredVars = useMemo(() => {
    if (!typedValue || !/[a-zA-Z_]/.test(typedValue)) return variaveisDisponiveis;
    const term = typedValue.toLowerCase().trim();
    return variaveisDisponiveis.filter((v) => {
      const friendlyName = (VAR_FRIENDLY_NAMES[v] || '').toLowerCase();
      const rawName = v.toLowerCase();
      return friendlyName.includes(term) || rawName.includes(term);
    });
  }, [typedValue, variaveisDisponiveis]);

  // Abre o dropdown se houver letras digitadas
  useEffect(() => {
    if (typedValue && /[a-zA-Z_]/.test(typedValue)) {
      setIsDropdownOpen(true);
    }
  }, [typedValue]);

  // Fecha o dropdown ao clicar fora
  useEffect(() => {
    const handleClickOutside = (e) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target)) {
        setIsDropdownOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const addTokenAtCursor = (token) => {
    const newTokens = [
      ...tokens.slice(0, cursorIndex),
      token,
      ...tokens.slice(cursorIndex)
    ];
    setTypedValue('');
    setIsDropdownOpen(false);
    setCursorIndex((prev) => prev + 1);
    onChange(newTokens);
  };

  const removeTokenAt = (index) => {
    if (index < 0 || index >= tokens.length) return;
    const newTokens = tokens.filter((_, i) => i !== index);
    if (cursorIndex > index) {
      setCursorIndex((prev) => Math.max(0, prev - 1));
    }
    onChange(newTokens);
  };

  // Trata navegação por setas (Left/Right/Home/End) e teclas Backspace/Delete
  const handleKeyDown = (e) => {
    if (e.key === 'ArrowLeft') {
      const isCaretAtStart = !inputRef.current || inputRef.current.selectionStart === 0;
      if (typedValue === '' || isCaretAtStart) {
        e.preventDefault();
        setCursorIndex((prev) => Math.max(0, prev - 1));
      }
      return;
    }

    if (e.key === 'ArrowRight') {
      const isCaretAtEnd = !inputRef.current || inputRef.current.selectionEnd === typedValue.length;
      if (typedValue === '' || isCaretAtEnd) {
        e.preventDefault();
        setCursorIndex((prev) => Math.min(tokens.length, prev + 1));
      }
      return;
    }

    if (e.key === 'Home') {
      e.preventDefault();
      setCursorIndex(0);
      return;
    }

    if (e.key === 'End') {
      e.preventDefault();
      setCursorIndex(tokens.length);
      return;
    }

    if (e.key === 'Backspace' && typedValue === '' && cursorIndex > 0) {
      e.preventDefault();
      removeTokenAt(cursorIndex - 1);
      return;
    }

    if (e.key === 'Delete' && typedValue === '' && cursorIndex < tokens.length) {
      e.preventDefault();
      removeTokenAt(cursorIndex);
      return;
    }

    const allowedKeys = [
      'Backspace', 'Delete', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Tab', 'Home', 'End', 'Enter',
      '0', '1', '2', '3', '4', '5', '6', '7', '8', '9', '.', ',', '+', '-', '*', '/', '(', ')',
      '>', '<', '=', '!', '&', '|', ' '
    ];

    const isLetter = e.key.length === 1 && /[a-zA-Z_]/.test(e.key);

    if (!allowedKeys.includes(e.key) && !isLetter && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
    }
  };

  const handleInputChange = (e) => {
    const val = e.target.value;
    const cleanVal = val.replace(/[^a-zA-Z0-9+\-*/().,><=!&|_ ]/g, '');

    const validOps = ['+', '-', '*', '/', '(', ')', '>=', '<=', '==', '!=', '>', '<', '='];
    if (cleanVal && validOps.includes(cleanVal.trim())) {
      addTokenAtCursor({ tipo: 'operador', valor: cleanVal.trim() });
      return;
    }

    setTypedValue(cleanVal);
  };

  const flushTypedNumberOrOp = () => {
    const trimmed = typedValue.trim();
    const validOps = ['+', '-', '*', '/', '(', ')', '>=', '<=', '==', '!=', '>', '<', '='];

    if (trimmed && !isNaN(parseFloat(trimmed)) && !/[a-zA-Z_]/.test(trimmed)) {
      addTokenAtCursor({ tipo: 'numero', valor: trimmed });
    } else if (trimmed && validOps.includes(trimmed)) {
      addTokenAtCursor({ tipo: 'operador', valor: trimmed });
    } else {
      setTypedValue('');
    }
  };

  const handleInputBlur = () => {
    setTimeout(() => {
      flushTypedNumberOrOp();
      setIsDropdownOpen(false);
    }, 150);
  };

  const handleInputKeyDown = (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      if (isDropdownOpen && filteredVars.length > 0) {
        addTokenAtCursor({ tipo: 'variavel', valor: filteredVars[0] });
      } else {
        flushTypedNumberOrOp();
      }
    } else if (e.key === ' ') {
      e.preventDefault();
      flushTypedNumberOrOp();
    } else {
      handleKeyDown(e);
    }
  };

  const renderTokenItem = (token, index) => {
    if (token.tipo === 'variavel') {
      return (
        <span
          key={index}
          onClick={(e) => {
            e.stopPropagation();
            setCursorIndex(index + 1);
            inputRef.current?.focus();
          }}
          className="font-bold text-gray-900 bg-gray-100 border border-gray-300 rounded px-2 py-0.5 text-xs inline-flex items-center shadow-2xs select-none cursor-pointer hover:bg-gray-200 transition-colors"
        >
          {VAR_FRIENDLY_NAMES[token.valor] || token.valor}
        </span>
      );
    }

    if (token.tipo === 'operador') {
      return (
        <span
          key={index}
          onClick={(e) => {
            e.stopPropagation();
            setCursorIndex(index + 1);
            inputRef.current?.focus();
          }}
          className="font-mono font-bold text-gray-700 px-0.5 cursor-pointer hover:text-blue-600 transition-colors text-sm"
        >
          {token.valor}
        </span>
      );
    }

    return (
      <span
        key={index}
        onClick={(e) => {
          e.stopPropagation();
          setCursorIndex(index + 1);
          inputRef.current?.focus();
        }}
        className="font-mono text-gray-800 font-medium px-0.5 cursor-pointer hover:text-blue-600 transition-colors text-sm"
      >
        {token.valor}
      </span>
    );
  };

  const renderInput = (isEnd = false) => (
    <input
      ref={inputRef}
      type="text"
      value={typedValue}
      onChange={handleInputChange}
      onKeyDown={handleInputKeyDown}
      onBlur={handleInputBlur}
      placeholder={tokens.length === 0 ? "Digite para buscar ou selecione..." : ""}
      style={!isEnd ? { width: typedValue ? `${typedValue.length * 8 + 4}px` : '2px' } : undefined}
      className={`${isEnd ? 'flex-1 min-w-[40px]' : 'inline-block min-w-0 shrink-0'} bg-transparent border-none outline-none focus:outline-none focus:ring-0 p-0 text-sm font-mono text-gray-800 placeholder-gray-400`}
      autoFocus
    />
  );

  return (
    <div className="flex flex-col" ref={dropdownRef}>
      {label && <label className="mb-1.5 text-sm font-medium text-gray-700">{label}</label>}

      {/* Único Campo de Fórmula com Estilo Padrão do Sistema */}
      <div className="relative">
        <div
          onClick={() => {
            setCursorIndex(tokens.length);
            inputRef.current?.focus();
          }}
          className="w-full min-h-[38px] px-3 py-1.5 border border-gray-300 rounded-md shadow-2xs bg-white flex flex-wrap items-center gap-1 text-sm cursor-text focus-within:ring-2 focus-within:ring-blue-500 focus-within:border-blue-500 transition-all"
        >
          {tokens.map((token, index) => (
            <React.Fragment key={index}>
              {cursorIndex === index && renderInput(false)}
              {renderTokenItem(token, index)}
            </React.Fragment>
          ))}

          {cursorIndex >= tokens.length && renderInput(true)}
        </div>

        {/* Setinha Chevron no canto direito dentro do próprio input */}
        <button
          type="button"
          onClick={() => setIsDropdownOpen((prev) => !prev)}
          className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600 cursor-pointer"
          title="Variáveis disponíveis"
        >
          <ChevronDown className="w-4 h-4" />
        </button>

        {/* Menu Dropdown anexado logo abaixo cobrindo a largura do campo (idêntico à imagem enviada) */}
        {isDropdownOpen && (
          <div className="absolute left-0 right-0 mt-1 w-full bg-white border border-gray-200 rounded-md shadow-lg z-50 max-h-56 overflow-y-auto text-sm">
            {filteredVars.length > 0 ? (
              filteredVars.map((v) => (
                <button
                  key={v}
                  type="button"
                  onMouseDown={(e) => {
                    e.preventDefault();
                    addTokenAtCursor({ tipo: 'variavel', valor: v });
                  }}
                  className="w-full text-left px-3 py-2 text-gray-700 hover:bg-gray-50 font-medium transition-colors block text-sm border-b border-gray-100 last:border-b-0 cursor-pointer"
                >
                  {VAR_FRIENDLY_NAMES[v] || v}
                </button>
              ))
            ) : (
              <div className="px-3 py-2 text-gray-400 italic text-center">
                Nenhuma variável encontrada
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export { RuleBuilderInput } from './RuleBuilderInput';
export { PackagingSimulationInput } from './PackagingSimulationInput';



