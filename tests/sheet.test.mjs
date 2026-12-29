import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtemp, readFile, readdir, rmdir, unlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { address, loadSheets, runSheet, validate } from '../skills/jarvis-io/scripts/sheet.mjs';

const script = fileURLToPath(new URL('../skills/jarvis-io/scripts/sheet.mjs', import.meta.url));
const input = {
  sheet: '자료', title: '재고 현황',
  columns: ['품목', { name: '수량', format: 'integer', total: true }],
  rows: [['연필', 3], ['볼펜', 2]],
};

test('read requires an explicit bounded rectangle', () => {
  assert.equal(address('a1:Ax100'), 'A1:AX100');
  assert.equal(address('XFD1048576'), 'XFD1048576');
  for (const bad of ['A1:AX101', 'XFE1', 'A1048577', 'A0', 'A:A', '3:4', 'Sheet!A1', 'B2:A1', 'A1,B1', '']) {
    assert.throws(() => address(bad));
  }
});

test('read-book validates pairs and total bounds before loading the workbook',async()=>{
  for(const request of [[],['Sheet'],['a','B1','b'],['a','A1:AX100','b','C1'],['a/b','A1'],
    ['a','XFE1'],Array(65).fill(['a','A1']).flat()])
    await assert.rejects(runSheet(['read-book','missing.xlsx',...request]),/sheet.mjs|5000|Invalid sheet/);
  await assert.rejects(runSheet(['read-book','//host/books.xlsx','자료','A1']),/local path/);
});
test('read-book preserves cross-sheet order, labels, blanks and repeated cells',async t=>{
  let api;
  try{api=await loadSheets()}catch(e){
    if(!e.message.includes('Use the bundled')||process.env.CODEX_NODE_MODULES)throw e;
    return t.skip('Codex spreadsheet runtime is unavailable');
  }
  const dir=await mkdtemp(join(tmpdir(),'desk-multisheet-'));
  const path=join(dir,'자료.xlsx');
  t.after(async()=>{
    for(const f of [path,path+'.inspect.ndjson']) await unlink(f).catch(e=>{if(e.code!=='ENOENT')throw e});
    await rmdir(dir);
  });
  const book=api.Workbook.create();
  book.worksheets.add('월별 자료').getRange('A1:B1').values=[['월',0]];
  book.worksheets.add('요약').getRange('B2').values=[[4.88]];
  await (await api.SpreadsheetFile.exportXlsx(book)).save(path);
  const out=await runSheet(['read-book',path,'요약','b2','월별 자료','A1:B1','요약','B2']);
  assert.deepEqual(out.areas,[{sheet:'요약',range:'B2',values:[[4.88]]},
    {sheet:'월별 자료',range:'A1:B1',values:[['월',0]]},{sheet:'요약',range:'B2',values:[[4.88]]}]);
  await assert.rejects(runSheet(['read-book',path,'요약','B2','없는 시트','A1']));
});

test('schema rejects silent truncation, ambiguous totals and formula instructions', () => {
  for (const invalid of [
    { sheet: '잘못/이름' }, { columns: ['A', 'a'] }, { rows: [[]] }, { rows: [] },
    { rows: [['a', '10']] }, { rows: [['a', 0.2]] }, { rows: [['a', null]] }, { rows: [['a', 1e16]] },
    { rows: [[{ formula: '=1' }, 2]] }, { rows: [['\u0001', 2]] }, { rows: [['\uD801', 2]] },
    { columns: ['a', { name: 'b', total: '=1' }] }, { columns: ['a', { name: 'b', formula: '=1' }] },
    { columns: ['a', { name: 'b', format: 'percent', total: true }] }, { formula: 'A1' },
    { rows: Array(50001).fill(['a', 0]) },
  ]) assert.throws(() => validate({ ...input, ...invalid }));
});

test('existing files are preserved even when input is missing', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'sheet-exclusive-'));
  const file = join(dir, 'existing.xlsx');
  t.after(async () => { await unlink(file); await rmdir(dir); });
  await writeFile(file, 'preserve');
  await assert.rejects(runSheet(['create', join(dir, 'missing.json'), file]), /already exists/);
  assert.equal(await readFile(file, 'utf8'), 'preserve');
});

test('XLSX round-trip preserves Korean, literal text, zeros, blanks and live sums', async t => {
  let api;
  try { api = await loadSheets(); }
  catch (e) {
    if (!e.message.includes('Use the bundled') || process.env.CODEX_NODE_MODULES) throw e;
    return t.skip('Codex spreadsheet runtime is unavailable');
  }
  const dir = await mkdtemp(join(tmpdir(), 'sheet-test-'));
  const json = join(dir, '입력 자료.json'), out = join(dir, '테스트.xlsx');
  t.after(async () => {
    for (const f of [out, json]) await unlink(f).catch(e => { if (e.code !== 'ENOENT') throw e; });
    await rmdir(dir);
  });
  const rows = [['=1+2', 0], ['+1', 3], ['-10', null], ['@hi', -1], ['001', 4], ['연필', 2]];
  const spec = { ...input, title: '=1+1', columns: ['=Hi', input.columns[1]], rows };
  await writeFile(json, '\uFEFF' + JSON.stringify(spec));
  const cli = (...args) => JSON.parse(execFileSync(process.execPath, [script, ...args], {
    encoding: 'utf8', windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
  }));
  const created = cli('create', json, out);
  assert.equal(created.verified, true);
  assert.equal(created.rows, rows.length);
  const result = cli('read', out, '자료', 'B6:C12');
  assert.deepEqual(result.values, [...rows, ['합계', 8]]);
  const multiple = await runSheet(['read',out,'자료','B2','C12']);
  assert.deepEqual(multiple.areas,[{range:'B2',values:[['=1+1']]},{range:'C12',values:[[8]]}]);
  assert.deepEqual(Object.keys(result).sort(), ['ms', 'ok', 'range', 'sheet', 'values']);
  assert.equal((await readdir(dir)).length, 2);
  const book = await api.SpreadsheetFile.importXlsx(await api.FileBlob.load(out));
  const tab = book.worksheets.getItem('자료');
  assert.equal(tab.getRange('B2').values[0][0], '=1+1');
  assert.equal(tab.getRange('B5').values[0][0], '=Hi');
  assert.equal(tab.getRange('B2:C11').formulas.flat().some(Boolean), false);
  assert.equal(tab.getRange('C12').formulas[0][0], '=SUM(C6:C11)');
  assert.equal(tab.getRange('C6').format.numberFormat, '#,##0');
  tab.getRange('C6').values = [[10]];
  book.recalculate();
  assert.equal(tab.getRange('C12').values[0][0], 18);
});
test('nonlocal input and output are rejected before file access',async()=>{
  await assert.rejects(runSheet(['read','//remote/share.xlsx','자료','B2']),/local path/);
  await assert.rejects(runSheet(['create','none.json','//remote/report.xlsx']),/local path/);
});

test('create-read rejects an invalid or unbounded selection before writing',async()=>{
  for(const ranges of [[],['XFE5'],Array(65).fill('B2')])
    await assert.rejects(runSheet(['create-read','missing.json','unused.xlsx',...ranges]),/sheet.mjs|5000|64 ranges/);
});

test('create-read checks exported values and matches an independent read of the saved workbook',async t=>{
  try{await loadSheets()}catch(e){
    if (!e.message.includes('Use the bundled') || process.env.CODEX_NODE_MODULES) throw e;
    return t.skip('Codex spreadsheet runtime is unavailable');
  }
  const dir=await mkdtemp(join(tmpdir(),'desk-read-'));
  const json=join(dir,'spec.json'),out=join(dir,'검증.xlsx');
  t.after(async()=>{
    for(const f of [json,out]) await unlink(f).catch(e=>{if(e.code!=='ENOENT')throw e});
    await rmdir(dir);
  });
  await writeFile(json,JSON.stringify(input));
  await assert.rejects(runSheet(['create-read',json,out,'A1:AX100','C6']),/5000/);
  assert.deepEqual(await readdir(dir),['spec.json']);
  const ranges=['B2','B6:C7','C8'];
  const result=await runSheet(['create-read',json,out,...ranges]);
  assert.ok(result.verified&&result.copyMatched);
  assert.deepEqual(result.areas.map(v=>v.values),[[[input.title]],input.rows,[[5]]]);
  const again=await runSheet(['read',out,result.sheet,...ranges]);
  assert.deepEqual(result.areas,again.areas);
  await assert.rejects(runSheet(['create-read',json,out,'B2']),/already exists/);
});
