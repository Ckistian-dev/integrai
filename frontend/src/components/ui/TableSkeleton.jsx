import React from 'react';

const widths = ['w-1/2', 'w-3/4', 'w-2/3', 'w-full', 'w-5/6'];

/**
 * Esqueleto de carregamento para linhas de tabela.
 * Aceita `columns` como número de colunas ou array de cabeçalhos/colunas.
 */
const TableSkeleton = ({ columns, rows = 5 }) => {
  const columnList =
    typeof columns === 'number'
      ? Array.from({ length: columns }, (_, i) => i)
      : (columns || []);

  return (
    <>
      {[...Array(rows)].map((_, rowIndex) => (
        <tr key={rowIndex} className="border-b border-gray-50">
          {columnList.map((col, colIndex) => (
            <td key={colIndex} className="px-6 py-5">
              {col !== '' && (
                <div
                  className={`h-3 bg-gray-200 rounded-full animate-pulse ${
                    colIndex === 0 ? 'w-12' : widths[(rowIndex + colIndex) % widths.length]
                  }`}
                ></div>
              )}
            </td>
          ))}
        </tr>
      ))}
    </>
  );
};

export default TableSkeleton;
