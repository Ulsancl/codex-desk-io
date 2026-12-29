#!/usr/bin/env node
import { constants, copyFile, lstat, mkdtemp, readFile, rmdir, stat, unlink } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { dirname, join, resolve, parse, sep } from 'node:path';
import { pathToFileURL } from 'node:url';

const usage = 'sheet.mjs create input.json output.xlsx | sheet.mjs create-read input.json output.xlsx A1:D20 [E22 ...] | sheet.mjs read input.xlsx SHEET A1:D20 [E22 ...] | sheet.mjs read-book input.xlsx SHEET RANGE [SHEET RANGE ...]';
const formats = { integer: '#,##0', decimal: '#,##0.00', percent: '0.0%', won: '"₩"#,##0' };
const font = { name: 'Malgun Gothic', size: 10, color: '#203846' };

function check(ok, message) {
  if (!ok) throw new Error(message);
}

export async function loadSheets() {
  // Resolve from a trusted explicit or bundled runtime before the local package tree.
  const modules = process.env.CODEX_NODE_MODULES || resolve(dirname(process.execPath), '..', 'node_modules');
  const require = createRequire(import.meta.url);
  let entry;
  try {
    entry = require.resolve('@oai/artifact-tool', { paths: [modules] });
  } catch (err) {
    if (err.code !== 'MODULE_NOT_FOUND') throw err;
    if (!process.env.CODEX_NODE_MODULES) {
      try { return await import('@oai/artifact-tool'); }
      catch (missing) { if (missing.code !== 'ERR_MODULE_NOT_FOUND') throw missing; }
    }
    throw new Error('Use the bundled Codex Node runtime or set CODEX_NODE_MODULES to its node_modules directory.');
  }
  return import(pathToFileURL(entry).href);
}

function label(value) {
  return typeof value === 'string' && value.trim() && value.length <= 100 &&
    !/[\x00-\x1f\ufffe\uffff\ud800-\udfff]/u.test(value) && !value.startsWith("'=");
}

function validSheet(name) {
  check(label(name) && name.length <= 31 && !/[:\\/?*\[\]]|^'|'$/.test(name), 'Invalid sheet name');
}

function fields(obj, keys) {
  check(obj && typeof obj === 'object' && !Array.isArray(obj) &&
    Object.keys(obj).every(k => keys.includes(k)), 'Invalid object or unknown option');
}

function literal(value) {
  return typeof value === 'string' && value.startsWith('=') ? "'" + value : value;
}

function width(value) {
  return String(value).replace(/[^\x00-\x7f]/gu, 'xx').length;
}

export function validate(input) {
  fields(input, ['sheet', 'title', 'columns', 'rows']);
  const { sheet = '자료', title, columns, rows } = input;
  validSheet(sheet);
  check(label(title), 'Provide a single-line title of 1–100 characters');
  check(Array.isArray(columns) && columns.length && columns.length <= 128, 'Expected 1–128 columns');
  check(Array.isArray(rows) && rows.length && rows.length * columns.length <= 100000,
    'Expected at least one row and at most 100000 data cells');
  const names = new Set();
  const cols = columns.map((raw, i) => {
    const col = typeof raw === 'string' ? { name: raw } : raw;
    fields(col, ['name', 'format', 'total']);
    const { name, format, total = false } = col;
    check(label(name) && name.trim() === name && !names.has(name.toLowerCase()), 'Use distinct nonempty column names');
    names.add(name.toLowerCase());
    check(format === undefined || (typeof format === 'string' && Object.hasOwn(formats, format)), 'Unknown number format');
    check(typeof total === 'boolean' && (!total || (i > 0 && format !== 'percent')), 'Invalid total column');
    return { name, format, total, width: Math.max(16, width(name) + 7), numeric: true, count: 0, sum: 0 };
  });
  for (const [i, row] of rows.entries()) {
    check(Array.isArray(row) && row.length === cols.length, 'Invalid width at data row ' + (i + 1));
    for (const [j, v] of row.entries()) {
      const c = cols[j];
      const bad = 'Invalid value at data row ' + (i + 1) + ', column ' + (j + 1);
      if (v === null) continue;
      if (typeof v === 'number') {
        check(Number.isFinite(v) && Math.abs(v) < 1e15, bad);
        if (c.format === 'integer' || c.format === 'won') check(Number.isInteger(v), bad);
        c.count++;
        c.sum += v;
        c.width = Math.max(c.width, String(v).length + 10);
      } else {
        check(!c.format && !c.total && (typeof v === 'boolean' || (typeof v === 'string' &&
          v.length <= 32767 && !/[\x00-\x08\x0b-\x1f\ufffe\uffff\ud800-\udfff]/u.test(v) &&
          !v.startsWith("'="))), bad);
        c.numeric = false;
        c.width = Math.max(c.width, width(v) + 5);
      }
    }
  }
  for (const c of cols) {
    if (c.total) {
      check(c.count > 0 && Math.abs(c.sum) < 1e15, 'A total requires numbers summing to less than 10^15 in magnitude');
      c.width = Math.max(c.width, String(c.sum).length + 10);
    }
    c.numeric &&= Boolean(c.count || c.format);
  }
  return { sheet, title, cols, rows };
}

function letter(col) {
  let s = '';
  for (; col > 0; col = Math.floor((col - 1) / 26)) s = String.fromCharCode(65 + (col - 1) % 26) + s;
  return s;
}

function rectangle(raw) {
  check(typeof raw==='string','Specify a cell address');
  const m = /^([A-Z]{1,3})([1-9]\d{0,6})(?::([A-Z]{1,3})([1-9]\d{0,6}))?$/i.exec(raw);
  check(m, 'Specify one A1 cell or rectangle');
  const col = s => [...s.toUpperCase()].reduce((n, c) => 26 * n + c.charCodeAt(0) - 64, 0);
  const x = col(m[1]), y = Number(m[2]), right = col(m[3] || m[1]), bottom = Number(m[4] || m[2]);
  check(right >= x && bottom >= y && right <= 16384 && bottom <= 1048576 &&
    (right - x + 1) * (bottom - y + 1) <= 5000, 'Specify up to 5000 cells inside A1:XFD1048576');
  return {range:raw.toUpperCase(),count:(right-x+1)*(bottom-y+1)};
}

export function address(raw) {
  return rectangle(raw).range;
}

function build(Workbook, { sheet, title, cols, rows }) {
  const book = Workbook.create({ defaultFont: font.name });
  const tab = book.worksheets.add(sheet);
  const end = letter(cols.length + 1), last = rows.length + 5;
  const total = cols.some(c => c.total);
  const range = a => tab.getRange(a);
  tab.showGridLines = false;
  range('A1').format.columnWidth = 2;
  range('B2').values = [[literal(title)]];
  range('B3').values = [[literal(sheet)]];
  range('B3').format.font = font;
  const heading = range('B2:' + end + '2');
  heading.format.font = { ...font, bold: true, size: 14, color: '#124D57' };
  heading.format.rowHeight = 28;
  heading.format.borders = { bottom: { style: 'thin', color: '#88B7B8' } };
  const header = range('B5:' + end + '5');
  header.values = [cols.map(c => literal(c.name))];
  const body = range('B6:' + end + last);
  body.values = rows.map(r => r.map(literal));
  const table = tab.tables.add('B5:' + end + last, true, 'JarvisRecords');
  table.showFilterButton = true;
  table.style = 'TableStyleLight1';
  const grid = range('B5:' + end + (last + Number(total)));
  grid.format.font = font;
  grid.format.verticalAlignment = 'center';
  grid.format.rowHeight = 18;
  header.format.font = { ...font, bold: true };
  header.format.horizontalAlignment = 'center';
  header.format.fill = '#E3F1F0';
  header.format.rowHeight = 23;
  cols[0].width = Math.max(cols[0].width, width(title) * 1.5 + 3, width(sheet) + 4);
  for (const [j, c] of cols.entries()) {
    const col = letter(j + 2);
    const data = range(col + '6:' + col + (last + Number(total)));
    data.format.columnWidth = Math.min(80, c.width);
    data.format.horizontalAlignment = c.numeric ? 'right' : 'left';
    if (c.format) data.setNumberFormat(formats[c.format]);
    if (c.total) range(col + (last + 1)).formulas = [['=SUM(' + col + '6:' + col + last + ')']];
  }
  if (cols.some(c => c.width > 80) || rows.some(r => r.some(v => typeof v === 'string' && v.includes('\n')))) {
    grid.format.wrapText = true;
    grid.format.autofitRows();
  }
  if (total) {
    const row = range('B' + (last + 1) + ':' + end + (last + 1));
    row.format.font = { ...font, bold: true };
    row.format.fill = '#E3F1F0';
    row.format.rowHeight = 22;
    range('B' + (last + 1)).values = [['합계']];
    range('B' + (last + 1)).format.horizontalAlignment = 'left';
  }
  if (rows.length > 20) tab.freezePanes.freezeRows(5);
  book.recalculate();
  return book;
}

function verify(book, { sheet, title, rows, cols }) {
  const tab = book.worksheets.getItem(sheet);
  const top = tab.getRange('B2:B3');
  check(top.values[0][0] === title && top.values[1][0] === sheet && !top.formulas.flat().some(Boolean), 'Title verification failed');
  const records = tab.getRangeByIndexes(4, 1, rows.length + 1, cols.length);
  check(!records.formulas.some(row => row.some(Boolean)), 'Unexpected formula in records');
  const values = records.values;
  check(cols.every((c, j) => values[0][j] === c.name), 'Header verification failed');
  const normalize = v => v === '' ? null : v;
  for (const [i, row] of rows.entries()) {
    check(row.every((v, j) => normalize(v) === normalize(values[i + 1][j])),
      'Round-trip mismatch at data row ' + (i + 1));
  }
  for (const [j, c] of cols.entries()) {
    if (!c.total) continue;
    const col = letter(j + 2), cell = tab.getRange(col + (rows.length + 6));
    const v = cell.values[0][0];
    const tolerance = ['integer', 'won'].includes(c.format) ? 0 : 1e-12 * Math.max(1, Math.abs(c.sum));
    check(cell.formulas[0][0] === '=SUM(' + col + '6:' + col + (rows.length + 5) + ')' &&
      typeof v === 'number' && Math.abs(v - c.sum) <= tolerance, 'Total verification failed');
  }
}

async function localPath(file, output = false) {
  check(typeof file === 'string' && !/^[\\/]{2}|[\r\n\0]/.test(file) &&
    !file.replace(/^[a-z]:[\\/]/i,'').includes(':'), 'Expected a local path');
  const abs = resolve(file);
  let dir = parse(abs).root;
  if (process.platform === 'win32') check(/^[a-z]:\\$/i.test(dir), 'Expected a local drive');
  const parts = abs.slice(dir.length).split(sep);
  for (const p of parts) {
    if (process.platform === 'win32') check(!/[. ]$|^(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]) *(?:\.|$)/i.test(p),'Unsupported path');
    dir = join(dir,p);
    if (output && dir === abs) break;
    check(!(await lstat(dir)).isSymbolicLink(),'No links or junctions');
  }
}

async function inputFile(file, suffix) {
  await localPath(file);
  check(file.toLowerCase().endsWith(suffix), 'Expected ' + suffix + ' file');
  const info = await stat(file);
  check(info.isFile() && info.size <= 32 * 1024 * 1024, 'Expected a regular file up to 32 MiB');
}

function selectedRanges(tab,ranges) {
  let cells=0;
  const areas=ranges.map(range=>{
    const rect=tab.getRange(range).values;
    cells+=rect.reduce((n,row)=>n+row.length,0);
    check(cells<=5000,'Select up to 5000 cells in total');
    return {range,values:rect};
  });
  check(Buffer.byteLength(JSON.stringify(areas))<=1024*1024,'Result exceeds 1 MiB, select fewer cells');
  return ranges.length===1 ? areas[0] : {areas};
}

export async function runSheet(args) {
  const [cmd, input, target] = args;
  if(cmd==='read-book'){
    // Read a single snapshot. All requests and limits are checked before I/O.
    check(args.length>=4 && args.length%2===0 && args.length<=130,usage);
    const plan=[];
    let count=0;
    for(let i=2;i<args.length;i+=2){
      const sheet=args[i];
      validSheet(sheet);
      const rect=rectangle(args[i+1]);
      count+=rect.count;
      check(count<=5000,'Select up to 5000 cells in total');
      plan.push({sheet,range:rect.range});
    }
    await inputFile(input,'.xlsx');
    const {FileBlob,SpreadsheetFile}=await loadSheets();
    const book=await SpreadsheetFile.importXlsx(await FileBlob.load(input));
    const selected=new Map();
    for(const {sheet} of plan){
      if(selected.has(sheet))continue;
      const tab=book.worksheets.getItem(sheet);
      check(tab?.name===sheet,'Worksheet not found');
      selected.set(sheet,tab);
    }
    let bytes=2;
    const areas=plan.map(({sheet,range},index)=>{
      const area={sheet,range,values:selected.get(sheet).getRange(range).values};
      bytes+=Buffer.byteLength(JSON.stringify(area))+(index?1:0);
      check(bytes<=1024*1024,'Result exceeds 1 MiB, select fewer cells');
      return area;
    });
    return {areas};
  }
  if (cmd === 'read' && args.length >= 4) {
    validSheet(target);
    const ranges = args.slice(3).map(address);
    check(ranges.length<=64, 'Select up to 64 ranges');
    await inputFile(input, '.xlsx');
    const { FileBlob, SpreadsheetFile } = await loadSheets();
    let values;
    try {
      const book = await SpreadsheetFile.importXlsx(await FileBlob.load(input));
      const tab = book.worksheets.getItem(target);
      if (tab?.name === target) values=selectedRanges(tab,ranges);
    } catch { throw new Error('Cannot read the selected sheet and range in this workbook'); }
    check(values, 'Worksheet not found');
    return {sheet:target,...values};
  }
  const inspect=cmd==='create-read';
  check(inspect ? args.length>=4 : cmd==='create' && args.length===3,usage);
  const ranges=args.slice(3).map(address);
  check(ranges.length<=64,'Select up to 64 ranges');
  check(target.toLowerCase().endsWith('.xlsx'), 'Expected .xlsx destination');
  await localPath(target,true);
  const existing = await lstat(target).catch(error => {
    if (error.code !== 'ENOENT') throw error;
  });
  check(!existing, 'Destination already exists');
  await inputFile(input, '.json');
  let json;
  try { json = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(await readFile(input))); }
  catch { throw new Error('Cannot read UTF-8 JSON input'); }
  const spec = validate(json);
  const { Workbook, SpreadsheetFile, FileBlob } = await loadSheets();
  const output = await SpreadsheetFile.exportXlsx(build(Workbook, spec));
  // Some runtime versions write an inspection sidecar next to the export.
  const dir = await mkdtemp(join(tmpdir(), 'jarvis-sheet-'));
  const stage = join(dir, 'result.xlsx');
  try {
    await output.save(stage);
    if(inspect)await inputFile(stage,'.xlsx');
    const original=inspect?await readFile(stage):null;
    const saved=await SpreadsheetFile.importXlsx(await FileBlob.load(stage));
    verify(saved,spec);
    // All range checks run before publication. Reuse the verified reimport and
    // compare the actual destination bytes to the same staged workbook.
    const selected=inspect?selectedRanges(saved.worksheets.getItem(spec.sheet),ranges):{};
    await copyFile(stage, target, constants.COPYFILE_EXCL);
    if(inspect){
      await inputFile(target,'.xlsx');
      check(original.equals(await readFile(target)),'Destination differs from verified workbook. Inspect before retrying.');
      selected.copyMatched=true;
    }
    return { output: resolve(target), sheet: spec.sheet, rows: spec.rows.length, columns: spec.cols.length, verified: true, ...selected };
  } finally {
    for (const path of [stage, stage + '.inspect.ndjson']) {
      try { await unlink(path); } catch (e) { if (e.code !== 'ENOENT') throw e; }
    }
    await rmdir(dir);
  }
}

if (import.meta.main ?? (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href)) {
  const start = performance.now();
  console.log = console.error; // Keep runtime diagnostics separate from the JSON result.
  try {
    const result = await runSheet(process.argv.slice(2));
    process.stdout.write(JSON.stringify({ ok: true, ...result, ms: Math.round(performance.now() - start) }) + '\n');
  } catch (error) {
    console.error(JSON.stringify({ ok: false, error: error.message }));
    process.exitCode = 1;
  }
}
