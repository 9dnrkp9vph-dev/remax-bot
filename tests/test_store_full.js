// [STORE-FULL 02/12] אחסון מלא: 'כניסה כסוכן' חייבת להחליף טוקן. node tests/test_store_full.js
const fs = require('fs'), path = require('path'), vm = require('vm');
const src = fs.readFileSync(path.join(__dirname, '..', 'effie_v2.py'), 'utf8');
const code = src.slice(src.indexOf('/* [STORE-FULL 02/12]'), src.indexOf('/* [STORE-FULL] end */'));
const la = src.slice(src.indexOf('function loginAs(i){'), src.indexOf('function saveMember(i){'));
function run(withFix, quota) {
  class Storage {
    constructor() { this.d = new Map(); }
    get length() { return this.d.size; }
    key(i) { return [...this.d.keys()][i]; }
    getItem(k) { return this.d.has(k) ? this.d.get(k) : null; }
    removeItem(k) { this.d.delete(k); }
    setItem(k, v) {
      let t = 0; this.d.forEach((x, y) => { if (y !== k) t += x.length + y.length; });
      if (t + k.length + String(v).length > quota) throw new Error('QuotaExceededError');
      this.d.set(k, String(v));
    }
  }
  const ls = new Storage(); ls.setItem('fbTok', 'OLD'); ls.setItem('v2s:props:o', 'x'.repeat(quota - 60));
  const w = { localStorage: ls }, c = { window: w, localStorage: ls, Storage, JSON, String, location: {}, toast() {}, TOK: 'OLDTOKEN-LONG-ENOUGH-TO-OVERFLOW-THE-STORE',
    el: () => ({ _list: [{ name: 'א' }] }), POST: () => ({ then: f => f({ ok: true, token: 'NEW', name: 'א' }) }) };
  vm.createContext(c);
  if (withFix) { vm.runInContext(code, c); c.v2DropCache = w.v2DropCache; }
  vm.runInContext(la + ';loginAs(0)', c);
  return ls;
}
let bad = 0; const ck = (x, m) => { console.log((x ? '  ✓ ' : '  ✗ ') + m); if (!x) bad++; };
ck(run(false, 600).getItem('fbTok') === 'OLD', 'בלי התיקון: הטוקן לא מתחלף (שחזור התקלה)');
const l = run(true, 600);
ck(l.getItem('fbTok') === 'NEW' && /^OLDTOKEN/.test(l.getItem('fbTokAdmin')), 'עם התיקון: טוקן הסוכן נשמר, וגם טוקן המנהל לחזרה');
ck(l.getItem('v2s:props:o') === null, 'העותקים של המשתמש הקודם נמחקו');
console.log(bad ? 'FAIL' : 'OK'); process.exit(bad);
