import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, readdirSync, realpathSync, rmdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const skills = {
  'jarvis-io': [
    'scripts/doctor.mjs','scripts/jarvis.mjs','scripts/runtime.mjs','scripts/word.py','scripts/sheet.mjs','scripts/text.mjs',
    'scripts/draw.mjs', 'scripts/scan.mjs', 'scripts/read_cached.py','scripts/local_files.py','scripts/picture.py',
    'scripts/pdf_reader.py','references/pdf.md',
    'scripts/office_read.py','scripts/hwpx_reader.py','scripts/pptx_reader.py',
    'scripts/package_io.py','references/office.md',
    'windows/GUIDE.md', 'web/GUIDE.md',
    ...['scripts/window-io.mjs','scripts/window_frame.py','references/frame.md',
     'scripts/native.py','scripts/native_api.py','scripts/drag.py','references/drag.md','scripts/local_ocr.py','scripts/numerals.py',
     'scripts/paint_repeat.py','scripts/paint_reference.py','references/paint-repeat.md',
     'scripts/paint_live.py','references/paint-live.md',
     'scripts/changes.mjs','asm/changes.wat','asm/pixels.S','references/standalone.md',
     'scripts/jarvis_mcp.py','scripts/interaction.py','scripts/effects.py','scripts/visual.py','references/mcp.md']
      .map(name=>'windows/'+name),
    'windows/scripts/table_vision.py','windows/scripts/grid_digits.py','windows/scripts/caret_read.py',
    'windows/scripts/controls.py','windows/scripts/uia_point.py',
    'windows/scripts/plot_read.py',
    'scripts/grid_check.py',
    'scripts/office_edit.py','scripts/xml_edits.py','scripts/docx_edit.py',
    'scripts/tables.py','scripts/table_source.py','scripts/pdf_table.py',
    'scripts/chart_check.py',
    'scripts/find.mjs','scripts/search_scope.py',
    'scripts/confirm.py','web/scripts/evidence-pack.mjs','windows/scripts/document_focus.py',
    'references/research-workflow.md',
    'scripts/selftest.py','scripts/selftest.mjs',
    'scripts/fill.py',
    'web/scripts/series.mjs',
    'scripts/evidence.py','scripts/report.py','scripts/report_check.py','scripts/report_model.py',
    'scripts/report_book.mjs','scripts/report_word.py','references/reports.md',
    ...['scripts/public-table.mjs','references/tables.md','references/guard.md','references/vision.md','references/research.md',
      'references/research-simd.md','scripts/research.mjs','asm/research.wat'].map(name=>'web/'+name)
  ]
};

for (const [name, files] of Object.entries(skills)) {
  test(`shipped ${name} has its entry point, references and tools`, () => {
    const dir = join(root, 'skills', name);
    const doc = readFileSync(join(dir, 'SKILL.md'), 'utf8');
    const header = /^---\r?\n([\s\S]+?)\r?\n---\r?\n/.exec(doc);
    assert.ok(header, `${name}: missing front matter`);
    assert.equal(/^name:[ \t]*(\S+)[ \t]*$/m.exec(header[1])?.[1], name);
    assert.match(header[1], /^description:[ \t]*\S/m);
    const links = [...doc.matchAll(/\]\(((?:web\/|windows\/)?(?:references\/)?[\w.-]+\.md)\)/g)].map(m => m[1]);
    for (const file of new Set(['agents/openai.yaml', ...files, ...links])) {
      assert.ok(readFileSync(join(dir, file), 'utf8').trim(), `${name}/${file} is empty`);
    }
  });
}

test('real package passes read-only preflight for the single unified skill', t => {
  // Only the destination is temporary. Never synthesize missing package files.
  const home = mkdtempSync(join(realpathSync(tmpdir()), 'jarvis-io package '));
  t.after(() => rmdirSync(home));
  const result = spawnSync(process.execPath, [join(root, 'install.mjs'), '--check'], {
    cwd: home, encoding: 'utf8', windowsHide: true, timeout: 15000,
    env: { ...process.env, CODEX_HOME: home, NODE_OPTIONS: '' },
  });
  if (result.error) throw result.error;
  assert.equal(result.status, 1, result.stdout + result.stderr);
  const pending = [...result.stdout.matchAll(/^([\w-]+): install$/gm)].map(m => m[1]);
  assert.deepEqual(pending.sort(), Object.keys(skills).sort());
  assert.deepEqual(readdirSync(home), []);
});
