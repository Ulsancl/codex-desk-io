#!/usr/bin/env node
import { createReadStream, lstatSync, readFileSync, writeFileSync } from 'node:fs';
import { once } from 'node:events';
import { join, parse, resolve, sep } from 'node:path';
import { pathToFileURL } from 'node:url';

const MiB = 1024 ** 2;
const decoder = () => new TextDecoder('utf-8', { fatal: true, ignoreBOM: true });
const device = /^(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³]) *(?:\.|$)/i;
const usage = 'Usage: node text.mjs create PLAN.json OUTPUT.txt | read INPUT.txt FIRST:LAST | patch INPUT.txt PLAN.json OUTPUT.txt';

function check(ok, message) {
  if (!ok) throw new Error(message);
}

function validate(text) {
  check(typeof text === 'string' && !/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]|\r(?!\n)/u.test(text),
    'Expected UTF-8 text without control characters or bare CR');
}

function local(name, output = false) {
  validate(name);
  check(name.trim() && !/^[\\/]{2}|[\t\r\n]/.test(name) && !name.replace(/^[a-z]:[\\/]/i, '').includes(':'),
    'Expected a local path without a URI, UNC prefix or alternate stream');
  const file = resolve(name);
  const { root } = parse(file);
  const parts = file.slice(root.length).split(sep);
  if (process.platform === 'win32') {
    check(/^[a-z]:\\$/i.test(root) && parts.every(p => !device.test(p) && !/[. ]$/.test(p)),
      'Unsupported Windows path');
  }
  let path = root;
  for (const part of parts) {
    path = join(path, part);
    if (output && path === file) break; // wx refuses existing entries, including links.
    const info = lstatSync(path);
    check(path === file ? info.isFile() : info.isDirectory(), 'No links, junctions or special files');
  }
  return file;
}

function load(name, maxMiB) {
  const path = local(name);
  check(lstatSync(path).size <= maxMiB * MiB, 'File size exceeds ' + maxMiB + ' MiB');
  const text = decoder().decode(readFileSync(path));
  validate(text);
  return text;
}

// Find the byte boundaries first. Do not decode extra lines read into the last block.
async function read(name, range) {
  const [first, last] = range.split(':').map(Number);
  check(/^[1-9]\d*:[1-9]\d*$/.test(range) && first <= last && Number.isSafeInteger(last), usage);
  const utf8 = decoder();
  let line = 1, pendingCR = '';
  function decode(bytes) {
    const block = pendingCR + utf8.decode(bytes, { stream: true });
    pendingCR = block.endsWith('\r') ? '\r' : '';
    const safe = pendingCR ? block.slice(0, -1) : block;
    validate(safe);
    return safe;
  }
  const stream = createReadStream(local(name), { highWaterMark: 256 * 1024 });
  for await (const chunk of stream) {
    let start = line >= first ? 0 : chunk.length;
    let end = chunk.length;
    for (let i = chunk.indexOf(10); i >= 0; i = chunk.indexOf(10, i + 1)) {
      if (++line === first) start = i + 1;
      if (line > last) {
        end = i + 1;
        break;
      }
    }
    if (start) decode(chunk.subarray(0, start));
    if (start < end) {
      if (!process.stdout.write(decode(chunk.subarray(start, end)))) await once(process.stdout, 'drain');
    }
    if (line > last) break;
  }
  validate(pendingCR + utf8.decode());
}

function fields(value, keys) {
  check(value && typeof value === 'object' && !Array.isArray(value)
    && Object.keys(value).every(key => keys.includes(key)), 'Invalid plan fields');
}

function plan(name) {
  const json = load(name, 2).replace(/^\uFEFF/, '');
  try { return JSON.parse(json); }
  catch { throw new Error('Invalid JSON plan'); }
}

function create(data) {
  fields(data, ['text', 'bom']);
  validate(data.text);
  check(data.bom === undefined || typeof data.bom === 'boolean', 'Expected a boolean bom');
  return (data.bom ? '\uFEFF' : '') + data.text;
}

function patch(input, data) {
  fields(data, ['replacements']);
  const { replacements } = data;
  check(Array.isArray(replacements) && replacements.length >= 1 && replacements.length <= 256,
    'Expected 1 to 256 replacements');
  const rules = new Map();
  let bytes = Buffer.byteLength(input);
  for (const item of replacements) {
    fields(item, ['from', 'to', 'expected']);
    const { from, to, expected } = item;
    validate(from);
    validate(to);
    check(from.length && from.length <= 4096 && !rules.has(from), 'Empty, long or duplicate match');
    check(Number.isSafeInteger(expected) && expected > 0 && expected <= input.length, 'Invalid expected count');
    bytes += expected * (Buffer.byteLength(to) - Buffer.byteLength(from));
    rules.set(from, { to, remaining: expected });
  }
  check(bytes >= 0 && bytes <= 64 * MiB, 'Invalid output size or over 64 MiB');
  const keys = [...rules.keys()].sort((a, b) => b.length - a.length);
  const ambiguous = new Set(keys.filter(k => keys.some(p => p !== k && k.startsWith(p))));
  const escaped = keys.map(k => k.replace(/[.*+?^$()|[\]{}\\]/g, '\\$&'));
  // Zero-width lookahead catches self-overlap as well as intersections between rules.
  const pattern = new RegExp('(?=(' + escaped.join('|') + '))', 'g');
  const output = Buffer.alloc(bytes);
  const start = Number(input.startsWith('\uFEFF'));
  pattern.lastIndex = start;
  let cursor = 0, offset = 0;
  for (const { 1: key, index } of input.matchAll(pattern)) {
    check(index >= cursor && !ambiguous.has(key), 'Overlapping or ambiguous matches');
    check(input[index - 1] !== '\r', 'Match splits CRLF');
    const rule = rules.get(key);
    check(--rule.remaining >= 0, 'More matches than expected');
    offset += output.write(input.slice(cursor, index), offset);
    offset += output.write(rule.to, offset);
    cursor = index + key.length;
  }
  check([...rules.values()].every(rule => !rule.remaining), 'Fewer matches than expected');
  offset += output.write(input.slice(cursor), offset);
  check(offset === bytes, 'Output size mismatch');
  return output;
}

export async function runText([action, a, b, c, ...rest]) {
  if (action === '--help') return console.log(usage);
  check(b && !rest.length, usage);
  if (action === 'read' && c === undefined) return read(a, b);
  const editing = action === 'patch' && c !== undefined;
  check(editing || (action === 'create' && c === undefined), usage);
  const output = local(editing ? c : b, true);
  const content = editing ? patch(load(a, 32), plan(b)) : create(plan(a));
  writeFileSync(output, content, { flag: 'wx', mode: 0o600 });
  console.log(JSON.stringify({ bytes: Buffer.byteLength(content) }));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  runText(process.argv.slice(2)).catch(error => {
    console.error(error.code || error.message);
    process.exitCode = 1;
  });
}
