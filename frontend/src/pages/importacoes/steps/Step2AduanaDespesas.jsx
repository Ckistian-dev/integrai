import React from 'react';
import { ArrowLeft, ArrowRight, Save, Loader2 } from 'lucide-react';
import { SEFAZ_FIELD_LIMITS } from '../../../utils/fiscalSanitizer';
import { isValidCnpj } from '../../../utils/validators';
import { formatCnpjForDisplay } from '../../../utils/fiscalFormHelpers';

const VIAS_TRANSPORTE = [
  { code: '1', label: '1 - Marítima' },
  { code: '2', label: '2 - Fluvial' },
  { code: '3', label: '3 - Lacustre' },
  { code: '4', label: '4 - Aérea' },
  { code: '5', label: '5 - Postal' },
  { code: '6', label: '6 - Ferroviária' },
  { code: '7', label: '7 - Rodoviária' },
  { code: '8', label: '8 - Conduto / Rede Transmissão' },
  { code: '9', label: '9 - Meios Próprios' },
  { code: '10', label: '10 - Entrada / Saída Ficta' },
];

const TIPOS_INTERMEDIO = [
  { code: '1', label: '1 - Importação por conta própria' },
  { code: '2', label: '2 - Importação por conta e ordem' },
  { code: '3', label: '3 - Importação por encomenda' },
];

const UFS = [
  'AC','AL','AP','AM','BA','CE','DF','ES','GO','MA','MT','MS','MG',
  'PA','PB','PR','PE','PI','RJ','RN','RS','RO','RR','SC','SP','SE','TO',
];

const Step2AduanaDespesas = ({
  processo,
  setProcesso,
  fornecedores,
  onPrev,
  onSave,
  onNext,
  saving,
  isReadOnly,
}) => {
  const handleChange = (field, value) => {
    setProcesso((prev) => ({ ...prev, [field]: value }));
  };

  const isTerceiro = processo.tipo_intermedio === '2' || processo.tipo_intermedio === '3';
  const cnpjTerceiroTrimmed = String(processo.cnpj_terceiro || '').trim();
  const isCnpjTerceiroInvalid = Boolean(cnpjTerceiroTrimmed && !isValidCnpj(cnpjTerceiroTrimmed));

  return (
    <div className="space-y-6">
      {/* Seção 1: Dados Aduaneiros e Desembaraço */}
      <div>
        <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide mb-3">
          1. Desembaraço Aduaneiro & Transporte
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-4 gap-4">
          <div>
            <label className="block text-xs font-semibold text-gray-700 mb-1">
              Data Registro DI/DUIMP
            </label>
            <input
              type="date"
              disabled={isReadOnly}
              value={processo.data_registro || ''}
              onChange={(e) => handleChange('data_registro', e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
            />
          </div>

          <div className="md:col-span-2">
            <label className="block text-xs font-semibold text-gray-700 mb-1">
              Local de Desembaraço
            </label>
            <input
              type="text"
              maxLength={SEFAZ_FIELD_LIMITS.xLocDesemb}
              disabled={isReadOnly}
              value={processo.local_desembaraco || ''}
              onChange={(e) => handleChange('local_desembaraco', e.target.value)}
              placeholder="Ex: PORTO DE SANTOS / AEROPORTO DE VIRACOPOS"
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-gray-700 mb-1">
              UF Desembaraço
            </label>
            <select
              disabled={isReadOnly}
              value={processo.uf_desembaraco || ''}
              onChange={(e) => handleChange('uf_desembaraco', e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
            >
              <option value="">Selecione...</option>
              {UFS.map((uf) => (
                <option key={uf} value={uf}>{uf}</option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-semibold text-gray-700 mb-1">
              Data do Desembaraço
            </label>
            <input
              type="date"
              disabled={isReadOnly}
              value={processo.data_desembaraco || ''}
              onChange={(e) => handleChange('data_desembaraco', e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-gray-700 mb-1">
              Via de Transporte (SEFAZ)
            </label>
            <select
              disabled={isReadOnly}
              value={processo.via_transporte || '1'}
              onChange={(e) => handleChange('via_transporte', e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
            >
              {VIAS_TRANSPORTE.map((v) => (
                <option key={v.code} value={v.code}>{v.label}</option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-semibold text-gray-700 mb-1">
              AFRMM (R$) {processo.via_transporte === '1' ? '(Marítima)' : ''}
            </label>
            <input
              type="number"
              step="0.01"
              min="0"
              disabled={isReadOnly}
              value={processo.valor_afrmm ?? 0}
              onChange={(e) => handleChange('valor_afrmm', e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm text-right tabular-nums focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-gray-700 mb-1">
              Código Exportador (DI)
            </label>
            <input
              type="text"
              maxLength={SEFAZ_FIELD_LIMITS.cExportador}
              disabled={isReadOnly}
              value={processo.codigo_exportador || ''}
              onChange={(e) => handleChange('codigo_exportador', e.target.value)}
              placeholder="Opcional"
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
            />
          </div>
        </div>
      </div>

      {/* Seção 2: Intermediação / Trading & Despachante */}
      <div className="pt-4 border-t border-gray-200">
        <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide mb-3">
          2. Intermediação (Trading) & Despachante
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="md:col-span-2">
            <label className="block text-xs font-semibold text-gray-700 mb-1">
              Forma de Intermediação (`tpIntermedio`)
            </label>
            <select
              disabled={isReadOnly}
              value={processo.tipo_intermedio || '1'}
              onChange={(e) => handleChange('tipo_intermedio', e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
            >
              {TIPOS_INTERMEDIO.map((t) => (
                <option key={t.code} value={t.code}>{t.label}</option>
              ))}
            </select>
          </div>

          <div className="md:col-span-2">
            <label className="block text-xs font-semibold text-gray-700 mb-1">
              Despachante Aduaneiro
            </label>
            <select
              disabled={isReadOnly}
              value={processo.id_despachante || ''}
              onChange={(e) =>
                handleChange('id_despachante', e.target.value ? Number(e.target.value) : null)
              }
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
            >
              <option value="">Padrão (Despachante Aduaneiro)</option>
              {fornecedores.map((f) => (
                <option key={f.id_sequencial} value={f.id_sequencial}>
                  {f.nome_razao}
                </option>
              ))}
            </select>
          </div>

          {isTerceiro && (
            <>
              <div>
                <label className="block text-xs font-semibold text-gray-700 mb-1">
                  CNPJ Adquirente / Encomendante
                </label>
                <input
                  type="text"
                  maxLength={18}
                  disabled={isReadOnly}
                  value={processo.cnpj_terceiro || ''}
                  onChange={(e) => handleChange('cnpj_terceiro', e.target.value)}
                  onBlur={(e) => handleChange('cnpj_terceiro', formatCnpjForDisplay(e.target.value))}
                  placeholder="00.000.000/0000-00"
                  className={`w-full rounded-lg border px-3 py-2 text-sm font-mono focus:outline-none focus:ring-2 disabled:bg-gray-100 ${
                    isCnpjTerceiroInvalid
                      ? 'border-red-500 focus:ring-red-500'
                      : 'border-gray-300 focus:ring-teal-500'
                  }`}
                />
                {isCnpjTerceiroInvalid && (
                  <p className="mt-1 text-[11px] font-semibold text-red-600">
                    CNPJ inválido (informe 14 caracteres válidos).
                  </p>
                )}
              </div>
              <div>
                <label className="block text-xs font-semibold text-gray-700 mb-1">
                  UF Terceiro (`UFTerceiro`)
                </label>
                <select
                  disabled={isReadOnly}
                  value={processo.uf_terceiro || ''}
                  onChange={(e) => handleChange('uf_terceiro', e.target.value)}
                  className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
                >
                  <option value="">Selecione...</option>
                  {UFS.map((uf) => (
                    <option key={uf} value={uf}>{uf}</option>
                  ))}
                </select>
              </div>
            </>
          )}
        </div>
      </div>

      {/* Seção 3: Despesas Aduaneiras & Critério de Rateio */}
      <div className="pt-4 border-t border-gray-200">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 mb-3">
          <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide">
            3. Frete, Seguro, Despesas Aduaneiras (em R$) & Critério de Rateio
          </h2>
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold text-gray-600">Critério de Rateio:</span>
            <select
              disabled={isReadOnly}
              value={processo.criterio_rateio || 'valor'}
              onChange={(e) => handleChange('criterio_rateio', e.target.value)}
              className="rounded-lg border border-gray-300 px-2.5 py-1.5 text-xs font-medium bg-white focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
            >
              <option value="valor">Proporcional ao Valor FOB</option>
              <option value="peso">Proporcional ao Peso Líquido</option>
              <option value="quantidade">Proporcional à Quantidade</option>
            </select>
          </div>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
          {[
            { key: 'valor_frete_intl', label: 'Frete Intl. (R$)' },
            { key: 'valor_seguro_intl', label: 'Seguro Intl. (R$)' },
            { key: 'valor_siscomex', label: 'Taxa Siscomex (R$)' },
            { key: 'valor_capatazia', label: 'Capatazia / THC (R$)' },
            { key: 'valor_despachante', label: 'Honorários Despachante (R$)' },
            { key: 'outras_despesas_aduaneiras', label: 'Outras Despesas (R$)' },
          ].map((item) => (
            <div key={item.key}>
              <label className="block text-xs font-semibold text-gray-700 mb-1 truncate" title={item.label}>
                {item.label}
              </label>
              <input
                type="number"
                step="0.01"
                min="0"
                disabled={isReadOnly}
                value={processo[item.key] ?? 0}
                onChange={(e) => handleChange(item.key, e.target.value)}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm text-right tabular-nums focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
              />
            </div>
          ))}
        </div>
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
            Próxima Etapa: Adições & Itens
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>
  );
};

export default Step2AduanaDespesas;
