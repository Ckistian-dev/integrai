import React, { useMemo, useState } from 'react';
import Select from 'react-select';
import { IMaskInput } from 'react-imask';
import { MASKS, REACT_SELECT_CUSTOM_STYLES } from '../../../components/ui/InputFields';
import { SEFAZ_FIELD_LIMITS } from '../../../utils/fiscalSanitizer';
import { isValidCnpj } from '../../../utils/validators';
import { formatCnpjForDisplay } from '../../../utils/fiscalFormHelpers';
import { formatApiDecimalToBr, parseDecimalBrToApi } from '../../../utils/importacaoUiHelpers';

const VIAS_TRANSPORTE = [
  { code: '1', label: '1 - Marítima' },
  { code: '2', label: '2 - Fluvial' },
  { code: '3', label: '3 - Lacustre' },
  { code: '4', label: '4 - Aérea' },
  { code: '5', label: '5 - Postal' },
  { code: '6', label: '6 - Ferroviária' },
  { code: '7', label: '7 - Rodoviária' },
  { code: '8', label: '8 - Conduto / Rede de transmissão' },
  { code: '9', label: '9 - Meios próprios' },
  { code: '10', label: '10 - Entrada / Saída ficta' },
];

const TIPOS_INTERMEDIO = [
  { code: '1', label: '1 - Importação por conta própria' },
  { code: '2', label: '2 - Importação por conta e ordem' },
  { code: '3', label: '3 - Importação por encomenda' },
];

const UFS = [
  'AC', 'AL', 'AP', 'AM', 'BA', 'CE', 'DF', 'ES', 'GO', 'MA', 'MT', 'MS', 'MG',
  'PA', 'PB', 'PR', 'PE', 'PI', 'RJ', 'RN', 'RS', 'RO', 'RR', 'SC', 'SP', 'SE', 'TO',
];

const DESPESAS_FIELDS = [
  { key: 'valor_frete_intl', label: 'Frete internacional (R$)' },
  { key: 'valor_seguro_intl', label: 'Seguro internacional (R$)' },
  { key: 'valor_siscomex', label: 'Taxa Siscomex (R$)' },
  { key: 'valor_capatazia', label: 'Capatazia / THC (R$)' },
  { key: 'valor_despachante', label: 'Honorários despachante (R$)' },
  { key: 'outras_despesas_aduaneiras', label: 'Outras despesas (R$)' },
];

const INPUT_CLASS =
  'w-full h-[38px] px-3 rounded-md border border-gray-300 text-sm text-gray-800 bg-white focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 disabled:bg-gray-100';
const LABEL_CLASS = 'block text-sm font-medium text-gray-700 mb-1.5';

const Step2AduanaDespesas = ({
  processo,
  setProcesso,
  fornecedores,
  isReadOnly,
}) => {
  const [focusedDecimalField, setFocusedDecimalField] = useState(null);
  const [draftDecimalValue, setDraftDecimalValue] = useState('');

  const handleChange = (field, value) => {
    setProcesso((prev) => ({ ...prev, [field]: value }));
  };

  const despachanteOptions = useMemo(() => {
    const nacionais = (fornecedores || [])
      .filter((f) => f && f.estado !== 'EX')
      .sort((a, b) => String(a.nome_razao || '').localeCompare(String(b.nome_razao || '')));
    return nacionais.map((f) => ({
      value: Number(f.id_sequencial),
      label: f.cpf_cnpj
        ? `${f.nome_razao} (${formatCnpjForDisplay(f.cpf_cnpj)})`
        : f.nome_razao,
    }));
  }, [fornecedores]);

  const selectedDespachanteOption = useMemo(() => {
    if (!processo.id_despachante) return null;
    const targetId = Number(processo.id_despachante);
    return (
      despachanteOptions.find((opt) => Number(opt.value) === targetId) || {
        value: targetId,
        label: `Despachante #${targetId}`,
      }
    );
  }, [despachanteOptions, processo.id_despachante]);

  const isTerceiro = processo.tipo_intermedio === '2' || processo.tipo_intermedio === '3';
  const cnpjTerceiroTrimmed = String(processo.cnpj_terceiro || '').trim();
  const isCnpjTerceiroInvalid = Boolean(cnpjTerceiroTrimmed && !isValidCnpj(cnpjTerceiroTrimmed));

  const renderDecimalInput = ({ id, field, label, title }) => {
    const rawApi = processo[field];
    const formatted =
      rawApi === '' || rawApi === null || rawApi === undefined ? '' : formatApiDecimalToBr(rawApi, 2);
    const isFocused = focusedDecimalField === field;

    return (
      <div key={field}>
        <label htmlFor={id} className={`${LABEL_CLASS} truncate`} title={title || label}>
          {label}
        </label>
        <IMaskInput
          id={id}
          {...MASKS['decimal:2']}
          min={0}
          unmask={false}
          disabled={isReadOnly}
          value={isFocused ? draftDecimalValue : formatted}
          onFocus={() => {
            setFocusedDecimalField(field);
            setDraftDecimalValue(formatted);
          }}
          onAccept={(val) => {
            if (isFocused) {
              setDraftDecimalValue(val);
            }
            const nextApi = val === '' ? '' : parseDecimalBrToApi(val, 2);
            const prevApi =
              rawApi === '' || rawApi === null || rawApi === undefined
                ? ''
                : parseDecimalBrToApi(rawApi, 2);
            if (nextApi !== prevApi) {
              handleChange(field, nextApi);
            }
          }}
          onBlur={() => {
            const normalized = draftDecimalValue.trim() === '' ? '' : parseDecimalBrToApi(draftDecimalValue, 2);
            const prevApi = parseDecimalBrToApi(rawApi ?? '', 2);
            setFocusedDecimalField(null);
            if (normalized !== prevApi) {
              handleChange(field, normalized);
            }
          }}
          placeholder="0,00"
          className={`${INPUT_CLASS} text-right tabular-nums`}
        />
      </div>
    );
  };

  return (
    <div className="space-y-6">
      {/* Seção 1: Dados aduaneiros e desembaraço */}
      <div>
        <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide mb-3">
          1. Desembaraço aduaneiro e transporte
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-4 gap-4">
          <div>
            <label htmlFor="step2-data-registro" className={LABEL_CLASS}>
              Data de registro DI/DUIMP
            </label>
            <input
              id="step2-data-registro"
              type="date"
              disabled={isReadOnly}
              value={processo.data_registro || ''}
              onChange={(e) => handleChange('data_registro', e.target.value)}
              className={INPUT_CLASS}
            />
          </div>

          <div className="md:col-span-2">
            <label htmlFor="step2-local-desembaraco" className={LABEL_CLASS}>
              Local de desembaraço
            </label>
            <input
              id="step2-local-desembaraco"
              type="text"
              maxLength={SEFAZ_FIELD_LIMITS.xLocDesemb}
              disabled={isReadOnly}
              value={processo.local_desembaraco || ''}
              onChange={(e) => handleChange('local_desembaraco', e.target.value)}
              placeholder="Ex: PORTO DE SANTOS / AEROPORTO DE VIRACOPOS"
              className={INPUT_CLASS}
            />
          </div>

          <div>
            <label htmlFor="step2-uf-desembaraco" className={LABEL_CLASS}>
              UF de desembaraço
            </label>
            <select
              id="step2-uf-desembaraco"
              disabled={isReadOnly}
              value={processo.uf_desembaraco || ''}
              onChange={(e) => handleChange('uf_desembaraco', e.target.value)}
              className={INPUT_CLASS}
            >
              <option value="">Selecione...</option>
              {UFS.map((uf) => (
                <option key={uf} value={uf}>
                  {uf}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="step2-data-desembaraco" className={LABEL_CLASS}>
              Data do desembaraço
            </label>
            <input
              id="step2-data-desembaraco"
              type="date"
              disabled={isReadOnly}
              value={processo.data_desembaraco || ''}
              onChange={(e) => handleChange('data_desembaraco', e.target.value)}
              className={INPUT_CLASS}
            />
          </div>

          <div>
            <label htmlFor="step2-via-transporte" className={LABEL_CLASS}>
              Via de transporte (SEFAZ)
            </label>
            <select
              id="step2-via-transporte"
              disabled={isReadOnly}
              value={processo.via_transporte || '1'}
              onChange={(e) => handleChange('via_transporte', e.target.value)}
              className={INPUT_CLASS}
            >
              {VIAS_TRANSPORTE.map((v) => (
                <option key={v.code} value={v.code}>
                  {v.label}
                </option>
              ))}
            </select>
          </div>

          {renderDecimalInput({
            id: 'step2-valor-afrmm',
            field: 'valor_afrmm',
            label: `AFRMM (R$)${processo.via_transporte === '1' ? ' (Marítima)' : ''}`,
          })}

          <div>
            <label htmlFor="step2-codigo-exportador" className={LABEL_CLASS}>
              Código do exportador (DI)
            </label>
            <input
              id="step2-codigo-exportador"
              type="text"
              maxLength={SEFAZ_FIELD_LIMITS.cExportador}
              disabled={isReadOnly}
              value={processo.codigo_exportador || ''}
              onChange={(e) => handleChange('codigo_exportador', e.target.value)}
              placeholder="Opcional"
              className={INPUT_CLASS}
            />
          </div>
        </div>
      </div>

      {/* Seção 2: Intermediação / Trading e despachante */}
      <div className="pt-4 border-t border-gray-200">
        <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide mb-3">
          2. Intermediação (trading) e despachante
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="md:col-span-2">
            <label htmlFor="step2-tipo-intermedio" className={LABEL_CLASS}>
              Forma de intermediação
            </label>
            <select
              id="step2-tipo-intermedio"
              disabled={isReadOnly}
              value={processo.tipo_intermedio || '1'}
              onChange={(e) => handleChange('tipo_intermedio', e.target.value)}
              className={INPUT_CLASS}
            >
              {TIPOS_INTERMEDIO.map((t) => (
                <option key={t.code} value={t.code}>
                  {t.label}
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-2">
            <label htmlFor="step2-despachante" className={LABEL_CLASS}>
              Despachante aduaneiro
            </label>
            <Select
              inputId="step2-despachante"
              isDisabled={isReadOnly}
              isClearable
              isSearchable
              options={despachanteOptions}
              value={selectedDespachanteOption}
              onChange={(option) =>
                handleChange('id_despachante', option ? Number(option.value) : null)
              }
              placeholder="Padrão (Despachante aduaneiro)"
              noOptionsMessage={() => 'Nenhum despachante nacional encontrado'}
              menuPortalTarget={typeof document !== 'undefined' ? document.body : null}
              styles={REACT_SELECT_CUSTOM_STYLES()}
            />
          </div>

          {isTerceiro && (
            <>
              <div>
                <label htmlFor="step2-cnpj-terceiro" className={LABEL_CLASS}>
                  CNPJ do adquirente / encomendante
                </label>
                <IMaskInput
                  id="step2-cnpj-terceiro"
                  mask={MASKS.cnpj.mask}
                  definitions={MASKS.cnpj.definitions}
                  prepareChar={MASKS.cnpj.prepareChar}
                  unmask={false}
                  disabled={isReadOnly}
                  value={formatCnpjForDisplay(processo.cnpj_terceiro || '')}
                  onAccept={(val) => {
                    const currentDisplay = formatCnpjForDisplay(processo.cnpj_terceiro || '');
                    if (val !== (processo.cnpj_terceiro || '') && val !== currentDisplay) {
                      handleChange('cnpj_terceiro', val);
                    }
                  }}
                  onBlur={(e) => {
                    const formatted = formatCnpjForDisplay(e.target.value);
                    if (formatted !== (processo.cnpj_terceiro || '')) {
                      handleChange('cnpj_terceiro', formatted);
                    }
                  }}
                  placeholder="00.000.000/0000-00"
                  className={`w-full h-[38px] px-3 rounded-md border text-sm font-mono text-gray-800 bg-white focus:outline-none focus:ring-2 disabled:bg-gray-100 ${
                    isCnpjTerceiroInvalid
                      ? 'border-red-500 focus:ring-red-500 focus:border-red-500'
                      : 'border-gray-300 focus:ring-blue-500 focus:border-blue-500'
                  }`}
                />
                {isCnpjTerceiroInvalid && (
                  <p className="mt-1 text-[11px] font-semibold text-red-600">
                    CNPJ inválido (informe 14 caracteres válidos).
                  </p>
                )}
              </div>
              <div>
                <label htmlFor="step2-uf-terceiro" className={LABEL_CLASS}>
                  UF do terceiro
                </label>
                <select
                  id="step2-uf-terceiro"
                  disabled={isReadOnly}
                  value={processo.uf_terceiro || ''}
                  onChange={(e) => handleChange('uf_terceiro', e.target.value)}
                  className={INPUT_CLASS}
                >
                  <option value="">Selecione...</option>
                  {UFS.map((uf) => (
                    <option key={uf} value={uf}>
                      {uf}
                    </option>
                  ))}
                </select>
              </div>
            </>
          )}
        </div>
      </div>

      {/* Seção 3: Despesas aduaneiras e critério de rateio */}
      <div className="pt-4 border-t border-gray-200">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 mb-3">
          <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide">
            3. Frete, seguro, despesas aduaneiras (em R$) e critério de rateio
          </h2>
          <div className="flex items-center gap-2">
            <label htmlFor="step2-criterio-rateio" className="text-sm font-medium text-gray-700 whitespace-nowrap">
              Critério de rateio:
            </label>
            <select
              id="step2-criterio-rateio"
              disabled={isReadOnly}
              value={processo.criterio_rateio || 'valor'}
              onChange={(e) => handleChange('criterio_rateio', e.target.value)}
              className="h-[38px] rounded-md border border-gray-300 px-3 text-sm text-gray-800 bg-white focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 disabled:bg-gray-100"
            >
              <option value="valor">Proporcional ao valor FOB</option>
              <option value="peso">Proporcional ao peso líquido</option>
              <option value="quantidade">Proporcional à quantidade</option>
            </select>
          </div>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
          {DESPESAS_FIELDS.map((item) =>
            renderDecimalInput({
              id: `step2-${item.key}`,
              field: item.key,
              label: item.label,
              title: item.label,
            })
          )}
        </div>
      </div>
    </div>
  );
};

export default Step2AduanaDespesas;
