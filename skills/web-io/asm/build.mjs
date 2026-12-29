// Optional maintainer step. In a clean temporary directory run
// pnpm add --ignore-scripts --save-exact wabt@1.0.37
// Then run node /path/to/asm/build.mjs <temporary-directory> [--check].
import { readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { resolve } from 'node:path';

const [, , directory, flag] = process.argv;
if (!directory || (flag && flag !== '--check')) throw Error('Usage: node build.mjs <build-directory> [--check]');
const requireTool = createRequire(resolve(directory, 'package.json'));
if (requireTool('wabt/package.json').version !== '1.0.37') throw Error('Expected wabt@1.0.37');
const wabt = await requireTool('wabt')();
const wat = readFileSync(new URL('./research.wat', import.meta.url), 'utf8');
const mod = wabt.parseWat('research.wat', wat, { simd: true });
try {
  mod.resolveNames();
  mod.validate();
  const { buffer } = mod.toBinary({ write_debug_names: false });
  const data = Buffer.from(buffer).toString('base64');
  const target = new URL('../scripts/research.mjs', import.meta.url);
  const source = readFileSync(target, 'utf8');
  const marker = /^const WASM_BASE64 = '[A-Za-z0-9+/=]*';/gm;
  if (source.match(marker)?.length !== 1) throw Error('Missing or ambiguous binary marker');
  const output = source.replace(marker, "const WASM_BASE64 = '" + data + "';");
  if (output !== source) {
    if (flag === '--check') throw Error('Embedded research kernel differs from research.wat');
    writeFileSync(target, output);
  }
  console.log('research.wat and embedded kernel match (' + buffer.length + ' bytes)');
} finally {
  mod.destroy();
}
