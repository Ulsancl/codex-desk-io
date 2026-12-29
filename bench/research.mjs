// Synthetic public release notes. No external data, network, UI, or disk writes.
import assert from 'node:assert/strict';
import { searchSources } from '../skills/jarvis-io/web/scripts/research.mjs';

const phrases = ['첫 베타', '정식 배포', '최종 후보', '다음 회의', '시험판 공개',
  '이전 버전', '누락된 문구', '지원 종료', '[소식]', '미정', '검토 중', '🚀'];
const cases = [
  ['brief-ko', 24, 12, phrases],
  ['archive-ko', 6, 3200, phrases],
  ['archive-en', 6, 3200, ['First beta', 'Released', 'Last candidate', 'Next meeting',
    'Preview build', 'Prior version', 'Not here', 'End of support', '[News]', 'TBD', 'Draft', '!']],
  ['repeated-ko', 6, 3200, ['버전', '공개', '작업', '월']],
];

function fixture(name, count, rows, queries) {
  const english = name.endsWith('-en');
  return Array.from({ length: count }, (_, page) => {
    const lines = Array.from({ length: rows }, (_, i) => english
      ? 'Report #' + i + ' | The working group published version ' + page + '.' + i + ' this month.'
      : '공지 제' + i + '호 | 작업반이 이달 공개한 버전 ' + page + '.' + i + '의 변경 사항을 월별로 안내합니다.');
    for (const j of [0, 1, 2, 3, 7, 8, 8, 11]) {
      if (queries[j]) lines[Math.floor(rows * (j + 1) / 12) - 1] += ' ' + queries[j];
    }
    return { id: 'p' + page, text: lines.join(page % 2 ? '\n' : '\r\n') };
  });
}

const backends = ['js', 'wasm-simd', 'auto'];
const report = [];
for (const [name, count, rows, queries] of cases) {
  const sources = fixture(name, count, rows, queries);
  const run = backend => searchSources(sources, queries, { backend });
  const reference = run('js').map(page => page.matches);
  const samples = { js: [], 'wasm-simd': [], auto: [] };
  for (const backend of backends) assert.deepEqual(run(backend).map(page => page.matches), reference);
  const batch = rows < 100 ? 40 : 3;
  for (let i = 0; i < 30; ++i) {
    for (let j = 0; j < 3; ++j) {
      const backend = backends[(i + j) % 3];
      const start = performance.now();
      for (let k = 0; k < batch; ++k) run(backend);
      if (i >= 9) samples[backend].push((performance.now() - start) / batch);
    }
  }
  const median = backend => +samples[backend].sort((a, b) => a - b)[10].toFixed(4);
  report.push({ name, sources: count, units: sources.reduce((n, page) => n + page.text.length, 0),
    phrases: queries.length, autoBackend: run('auto')[0].backend,
    jsMs: median('js'), simdMs: median('wasm-simd'), autoMs: median('auto') });
}
console.log(JSON.stringify({ node: process.version, arch: process.arch, samples: 21, report }, null, 2));
