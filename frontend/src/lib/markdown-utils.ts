/**
 * Sanitize and repair markdown tables to ensure proper format
 */

/**
 * Extract table cells, handling || (empty cells) correctly
 */
function extractTableCells(line: string, preserveEmpty = false): string[] {
  // Split by | and process
  let cells = line.split('|').map((cell) => cell.trim());
  
  // Remove leading/trailing empty cells (from outer pipes)
  if (cells.length > 0 && cells[0] === '') cells.shift();
  if (cells.length > 0 && cells[cells.length - 1] === '') cells.pop();
  
  // Don't filter empty cells if preserveEmpty is true (needed for separator detection)
  if (!preserveEmpty) {
    cells = cells.filter((cell) => cell.length > 0);
  }
  
  return cells;
}

function isTableSeparatorLine(line: string): boolean {
  const cells = extractTableCells(line, true);
  return cells.length > 0 && cells.every((cell) => {
    const trimmed = cell.replace(/\s/g, '');
    return /^-+$/.test(trimmed);
  });
}

/**
 * Extract markdown tables from descriptive content
 * Removes descriptive headers and keeps only the actual markdown table
 */
function extractMarkdownTables(content: string): string {
  const lines = content.split('\n');
  const result: string[] = [];

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    
    // Skip explicit descriptive lines
    if (
      line.includes('Table Structure:') ||
      line.includes('Sheet:') ||
      line.includes('Columns:') ||
      line.includes('Data:') ||
      line.includes('Rows:') ||
      line.includes('Attributes:') ||
      line.includes('Following:') ||
      (line.trim().startsWith('[') && line.trim().endsWith(']')) ||
      (line.trim().startsWith('**') && !line.includes('|'))
    ) {
      continue;
    }

    // Keep table lines, non-empty text, and blank lines (blank lines are
    // required by markdown parsers to separate paragraphs from table blocks).
    if (line.trim().startsWith('|')) {
      result.push(line);
    } else if (line.trim().length > 0) {
      result.push(line);
    } else {
      // Preserve blank lines — they separate text blocks from tables.
      result.push('');
    }
  }

  return result.join('\n').trim();
}

/**
 * Repair broken markdown tables to proper format
 */
export function repairMarkdownTables(content: string): string {
  let cleaned = extractMarkdownTables(content);
  
  const lines = cleaned.split('\n');
  const result: string[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // Detect table start
    if (line.trim().startsWith('|')) {
      const tableLines: string[] = [];

      // Collect all consecutive table lines
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        tableLines.push(lines[i]);
        i++;
      }

      // Ensure a blank line before the table so remark-gfm treats it as a
      // block element (not an inline part of the preceding paragraph).
      if (result.length > 0 && result[result.length - 1] !== '') {
        result.push('');
      }

      // Process the table
      if (tableLines.length > 0) {
        const processedTable = processTable(tableLines);
        result.push(...processedTable);
      }

      // Ensure a blank line after the table.
      result.push('');
    } else if (line.trim().length > 0) {
      result.push(line);
      i++;
    } else {
      // Preserve blank lines between sections.
      if (result.length > 0 && result[result.length - 1] !== '') {
        result.push('');
      }
      i++;
    }
  }

  return result.join('\n');
}

/**
 * Process a block of table lines and ensure proper format
 */
function processTable(tableLines: string[]): string[] {
  // Parse all rows
  const allRows: string[][] = [];
  for (const tableLine of tableLines) {
    const cells = extractTableCells(tableLine, true);
    allRows.push(cells);
  }

  if (allRows.length === 0) {
    return tableLines;
  }

  // Determine max columns
  let maxCols = Math.max(...allRows.map((row) => row.length));
  if (maxCols === 0) maxCols = 1;

  // Find separator line index
  let sepIdx = -1;
  for (let j = 0; j < allRows.length; j++) {
    if (isTableSeparatorLine(tableLines[j])) {
      sepIdx = j;
      break;
    }
  }

  // Determine header and data
  let headerRow: string[];
  let dataRows: string[][] = [];

  if (sepIdx > 0) {
    // Separator found
    headerRow = allRows[0];
    dataRows = allRows.slice(sepIdx + 1);
  } else if (allRows.length > 1) {
    // No separator, assume first row is header
    headerRow = allRows[0];
    dataRows = allRows.slice(1);
  } else {
    // Only one row, treat as data with generated header
    headerRow = Array(maxCols).fill(`Col ${allRows[0].length}`);
    dataRows = [allRows[0]];
  }

  // Normalize header
  while (headerRow.length < maxCols) {
    headerRow.push('');
  }
  headerRow = headerRow.slice(0, maxCols);

  // Build result
  const result: string[] = [];
  result.push('| ' + headerRow.join(' | ') + ' |');
  
  const separators = Array(maxCols).fill('---');
  result.push('| ' + separators.join(' | ') + ' |');

  // Add data rows
  for (const row of dataRows) {
    const normalized = [...row];
    while (normalized.length < maxCols) {
      normalized.push('');
    }
    result.push('| ' + normalized.slice(0, maxCols).join(' | ') + ' |');
  }

  return result;
}

/**
 * Detect if content contains markdown tables
 */
export function containsMarkdownTable(content: string): boolean {
  return /^\s*\|.*\|.*$/m.test(content);
}

export function isComparisonPrompt(content: string): boolean {
  return /(difference between|differences between|compare|comparison|\bvs\b|versus|compare with|compare between)/i.test(
    content.trim(),
  );
}
