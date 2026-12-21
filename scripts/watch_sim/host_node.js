// watch_sim Node host: runs the ES5 runtime (scripts/watch_sim/runtime/*.js) and an app's JS SOURCE files in a fresh
// vm context that has the ES2015+ built-ins removed (the watch runs JerryScript v17, --profile=es5.1), then drives
// the steps.  Output: one '@@SIM {json}' line per event on stdout (parsed by scripts/watch_sim.py).
//
//   node scripts/watch_sim/host_node.js MANIFEST.json
// MANIFEST = {runtime: [paths], config: "<js that fills __sim.cfg/.layouts/.api>", app: [{name, path}],
//             steps: [...], es5: true, timeoutMs: 60000}
// App files are compiled one by one with their real file name (stack traces point at the source line) and wrapped
// as function (module, exports, require) {'use strict'; ...} on the first line, matching app_build.py's
// `jerry-snapshot generate --strict`.
'use strict';
const fs = require('fs');
const vm = require('vm');

const man = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ctx = vm.createContext({});

// ES2015+ library surface that a JerryScript es5.1 build does not have.  Deleting it makes a call fail here the
// way it would on the watch (TypeError: ... is not a function / ReferenceError).
const STRIP = `
(function (G) {
  var del = function (o, names) { for (var i = 0; i < names.length; i++) { try { delete o[names[i]]; } catch (e) {} } };
  del(G, ['Promise', 'Map', 'Set', 'WeakMap', 'WeakSet', 'WeakRef', 'FinalizationRegistry', 'Symbol', 'Proxy',
    'Reflect', 'ArrayBuffer', 'SharedArrayBuffer', 'DataView', 'Int8Array', 'Uint8Array', 'Uint8ClampedArray',
    'Int16Array', 'Uint16Array', 'Int32Array', 'Uint32Array', 'Float32Array', 'Float64Array', 'BigInt',
    'BigInt64Array', 'BigUint64Array', 'Atomics', 'globalThis', 'Intl', 'WebAssembly', 'AggregateError',
    'queueMicrotask', 'structuredClone', 'Iterator']);
  del(Object, ['assign', 'entries', 'values', 'fromEntries', 'is', 'setPrototypeOf', 'getOwnPropertySymbols',
    'getOwnPropertyDescriptors', 'hasOwn', 'groupBy']);
  del(Array, ['from', 'of', 'fromAsync']);
  del(Array.prototype, ['find', 'findIndex', 'findLast', 'findLastIndex', 'fill', 'includes', 'keys', 'values',
    'entries', 'copyWithin', 'flat', 'flatMap', 'at', 'toReversed', 'toSorted', 'toSpliced', 'with']);
  del(String, ['raw', 'fromCodePoint']);
  del(String.prototype, ['startsWith', 'endsWith', 'includes', 'repeat', 'padStart', 'padEnd', 'trimStart',
    'trimEnd', 'trimLeft', 'trimRight', 'codePointAt', 'normalize', 'at', 'replaceAll', 'matchAll',
    'isWellFormed', 'toWellFormed']);
  del(Number, ['isInteger', 'isFinite', 'isNaN', 'isSafeInteger', 'parseFloat', 'parseInt', 'EPSILON',
    'MAX_SAFE_INTEGER', 'MIN_SAFE_INTEGER']);
  del(Math, ['trunc', 'sign', 'cbrt', 'log2', 'log10', 'log1p', 'expm1', 'hypot', 'clz32', 'fround', 'imul',
    'sinh', 'cosh', 'tanh', 'asinh', 'acosh', 'atanh']);
})(this);
`;

function emit(line) { fs.writeSync(1, line + '\n'); }
ctx.__host = { name: 'node', emit: emit };
const opts = { timeout: man.timeoutMs || 60000 };

function run(code, filename) { return new vm.Script(code, { filename }).runInContext(ctx, opts); }

try {
  if (man.es5 !== false) { run(STRIP, 'watch_sim:es5-strip'); }
  for (const p of man.runtime) { run(fs.readFileSync(p, 'utf8'), p); }
  run(man.config, 'watch_sim:config');
  for (const f of man.app) {
    const src = fs.readFileSync(f.path, 'utf8').replace(/^﻿/, '');
    const fn = run('(function (module, exports, require) {' + (man.strict === false ? '' : "'use strict';") + src + '\n})', f.path);
    ctx.__sim.define(f.name, fn);
  }
  ctx.__steps = man.steps;
  run('__sim.main(__steps);', 'watch_sim:main');
} catch (e) {
  emit('@@SIM ' + JSON.stringify({ k: 'fatal', error: String((e && e.stack) || e) }));
  process.exitCode = 3;
}
