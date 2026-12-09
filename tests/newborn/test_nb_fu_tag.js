// [NB-FU-TAG 09/12] פולו-אפ שנקבע מכרטיס נכס נולד נשמר עם התגית 'לפני פגישה'. node tests/newborn/test_nb_fu_tag.js
const fs = require('fs'), path = require('path'), vm = require('vm');
const s = fs.readFileSync(path.join(__dirname, '..', '..', 'effie_v2.py'), 'utf8');
const a = s.indexOf('function stSet('), code = s.slice(a, s.indexOf('\n}\n', a) + 3);
let sent, fails = 0;
const ctx = { nbKitRows: () => [{ key: 'id:1', address: 'א', city: 'ב' }], el: () => null, toast: () => {},
  POST: (u, d) => { sent = d; return { then: () => {} }; } };
vm.createContext(ctx); vm.runInContext(code, ctx);
const check = (c, m) => { console.log((c ? '  ✓ ' : '  ✗ ') + m); if (!c) fails++; };
ctx.stSet(0, 'followup', '2026-12-10T07:45'); check(sent.tag === 'before', "פולו-אפ → tag='before'");
ctx.stSet(0, 'meeting', '2026-12-10T07:45'); check(sent.tag === '', 'פגישה → בלי תגית');
console.log(fails ? 'FAIL' : 'OK'); process.exit(fails ? 1 : 0);
