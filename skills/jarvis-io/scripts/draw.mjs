#!/usr/bin/env node
import { lstatSync, readFileSync, writeFileSync } from 'node:fs';
import { extname, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const usage = 'Usage: node draw.mjs create PLAN.json OUTPUT.svg';
const valid = (ok, message) => { if (!ok) throw new Error(message); };

function fields(obj, allowed, where) {
  valid(obj && typeof obj === 'object' && !Array.isArray(obj), where + ' must be an object');
  for (const key of Object.keys(obj)) valid(allowed.includes(key), where + ' has an unknown field');
}

function number(n, key, min = -1e6, max = 1e6) {
  valid(Number.isFinite(n) && n >= min && n <= max, 'Invalid ' + key);
  return n;
}

function paint(value, key) {
  valid(typeof value === 'string' && /^(?:none|#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?)$/.test(value),
    key + ' must be none, #RGB or #RRGGBB');
  return value;
}

function escapeXml(value) {
  valid(typeof value === 'string' && !/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uD800-\uDFFF\uFFFE\uFFFF]/u.test(value),
    'Expected valid XML text');
  return value.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;').replaceAll("'", '&apos;');
}

// Only emit complete SVG commands. Arc flags must be separate tokens.
function pathData(d) {
  valid(typeof d === 'string' && d.length <= 65536 && /^[Mm]/.test(d.trim()), 'Expected a path starting with M or m');
  const sizes = { M: 2, L: 2, H: 1, V: 1, C: 6, S: 4, Q: 4, T: 2, A: 7, Z: 0 };
  const token = /[MmLlHhVvCcSsQqTtAaZz]|[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/g;
  let prev = 0, command, count = 0;
  function complete() {
    if (command && command !== 'Z') valid(count && count % sizes[command] === 0, 'Incomplete path command');
  }
  for (const match of d.matchAll(token)) {
    const raw = match[0], upper = raw.toUpperCase(), isCommand = Object.hasOwn(sizes, upper);
    const gap = d.slice(prev, match.index);
    valid((count && !isCommand ? /^[ \t\r\n]*(?:,[ \t\r\n]*)?$/ : /^[ \t\r\n]*$/).test(gap), 'Invalid path separator');
    prev = match.index + raw.length;
    if (isCommand) {
      complete();
      command = upper;
      count = 0;
    } else {
      valid(command && command !== 'Z', 'Unexpected path number');
      const arc = command === 'A', index = count % 7;
      if (arc && (index === 3 || index === 4)) valid(raw === '0' || raw === '1', 'Invalid arc flag');
      number(Number(raw), 'path coordinate', arc && index < 2 ? 0 : -1e6);
      count++;
    }
  }
  complete();
  valid(/^[ \t\r\n]*$/.test(d.slice(prev)), 'Invalid path ending');
  return d;
}

const geometry = {
  rect: ['x', 'y', 'width', 'height'], circle: ['cx', 'cy', 'r'], ellipse: ['cx', 'cy', 'rx', 'ry'],
  line: ['x1', 'y1', 'x2', 'y2'], polygon: ['points'], polyline: ['points'], path: ['d'], text: ['x', 'y', 'text']
};
const style = ['fill', 'stroke', 'strokeWidth', 'lineCap', 'lineJoin', 'opacity'];
const extras = { rect: ['rx', 'ry'], text: ['fontSize', 'fontFamily', 'fontWeight', 'anchor', 'letterSpacing'] };
const names = {
  strokeWidth: 'stroke-width', lineCap: 'stroke-linecap', lineJoin: 'stroke-linejoin', anchor: 'text-anchor',
  fontFamily: 'font-family', fontSize: 'font-size', fontWeight: 'font-weight', letterSpacing: 'letter-spacing'
};

function attribute(type, key, value) {
  switch (key) {
    case 'fill': case 'stroke': return paint(value, key);
    case 'opacity': return number(value, key, 0, 1);
    case 'lineCap': valid(['butt', 'square', 'round'].includes(value), 'Invalid lineCap'); return value;
    case 'lineJoin': valid(['miter', 'round', 'bevel'].includes(value), 'Invalid lineJoin'); return value;
    case 'anchor': valid(['start', 'middle', 'end'].includes(value), 'Invalid anchor'); return value;
    case 'fontFamily':
      valid(typeof value === 'string' && /^[\p{L}\p{M}\p{N} ,_-]{1,160}$/u.test(value), 'Invalid fontFamily');
      return value;
    case 'fontWeight': return number(value, key, 1, 1000);
    case 'strokeWidth': case 'rx': case 'ry': case 'width': case 'height': case 'r': case 'fontSize':
      return number(value, key, 0);
    case 'd': return pathData(value);
    case 'points':
      valid(Array.isArray(value) && value.length >= (type === 'polygon' ? 3 : 2), 'Too few points');
      return value.map(pair => {
        valid(Array.isArray(pair) && pair.length === 2, 'Expected [x,y]');
        return number(pair[0], 'x') + ',' + number(pair[1], 'y');
      }).join(' ');
    default: return number(value, key);
  }
}

function shape(item, index) {
  const type = item?.type;
  valid(typeof type === 'string' && Object.hasOwn(geometry, type), 'Invalid shape at index ' + index);
  const keys = [...geometry[type], ...(extras[type] ?? []), ...style];
  fields(item, ['type', ...keys], 'Shape ' + index);
  for (const key of geometry[type]) valid(Object.hasOwn(item, key), 'Missing ' + type + '.' + key);
  let tag = '<' + type;
  for (const key of keys) {
    if (key === 'text' || !Object.hasOwn(item, key)) continue;
    const value = attribute(type, key, item[key]);
    tag += ' ' + (names[key] ?? key) + '="' + escapeXml(String(value)) + '"';
  }
  return type === 'text' ? tag + '>' + escapeXml(item.text) + '</text>' : tag + '/>';
}

export function renderSvg(plan) {
  fields(plan, ['width', 'height', 'title', 'description', 'background', 'shapes'], 'Plan');
  const w = number(plan.width, 'width', 1, 32768), h = number(plan.height, 'height', 1, 32768);
  valid(Array.isArray(plan.shapes) && plan.shapes.length <= 10000, 'Expected at most 10000 shapes');
  const lines = ['<svg xmlns="http://www.w3.org/2000/svg" width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + ' ' + h + '">'];
  if ('title' in plan) lines.push('<title>' + escapeXml(plan.title) + '</title>');
  if ('description' in plan) lines.push('<desc>' + escapeXml(plan.description) + '</desc>');
  if ('background' in plan) lines.push(shape({ type: 'rect', x: 0, y: 0, width: w, height: h, fill: plan.background }, 'background'));
  plan.shapes.forEach((item, index) => lines.push(shape(item, index)));
  return lines.join('\n  ') + '\n</svg>\n';
}

function file(name, extension) {
  valid(extname(name).toLowerCase() === extension, 'Expected ' + extension + ' file');
  const full = resolve(name);
  if (process.platform === 'win32') {
    valid(/^[A-Za-z]:\\/.test(full) && !full.slice(2).includes(':') &&
      !/(?:^|\\)(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³]) *(?:\.|\\|$)/i.test(full), 'Expected local file');
  }
  return full;
}

export function runDraw(args) {
  if (args.length === 1 && args[0] === '--help') return console.log(usage);
  valid(args.length === 3 && args[0] === 'create', usage);
  const input = file(args[1], '.json'), output = file(args[2], '.svg');
  const info = lstatSync(input);
  valid(info.isFile() && info.size <= 4 * 1024 * 1024, 'Expected a regular plan file up to 4 MiB');
  const plan = JSON.parse(readFileSync(input, 'utf8').replace(/^\uFEFF/, ''));
  const svg = renderSvg(plan);
  writeFileSync(output, svg, { flag: 'wx' });
  console.log('Created SVG (' + plan.shapes.length + ' shapes)');
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try { runDraw(process.argv.slice(2)); }
  catch (error) {
    console.error(error instanceof SyntaxError ? 'Invalid JSON plan' : error.message);
    process.exitCode = 1;
  }
}
