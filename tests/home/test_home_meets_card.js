// [HOME-MEETS 09/12] כרטיס 'יומן ופולו-אפ' בבית — סדר, מונים, כפתורים. node tests/home/test_home_meets_card.js
const fs = require('fs'), path = require('path'), vm = require('vm');
const src = fs.readFileSync(path.join(__dirname, '..', '..', 'effie_v2.py'), 'utf8');
const a = src.indexOf('var MC_LIST = []'), b = src.indexOf('function mcPostpone(');
if (a < 0 || b < 0) { console.log('FAIL: קוד הכרטיס לא נמצא'); process.exit(1); }
const code = src.slice(a, src.indexOf('\n}\n', b) + 3);
let fails = 0;
const check = (c, m) => { console.log((c ? '  ✓ ' : '  ✗ ') + m); if (!c) fails++; };
const pad = n => ('0' + n).slice(-2);
const iso = (d, t) => d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + 'T' + t;
const D = n => new Date(Date.now() + n * 86400e3);
const day0 = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
const box = { innerHTML: '' }, hd = { textContent: '' };
const posts = [];
const ctx = {
  M: {}, el: id => (id === 'mcList' ? box : id === 'mcHd' ? hd : null), esc: s => String(s),
  parseDMY: s => { const m = /(\d{4})-(\d{2})-(\d{2})/.exec(s || ''); return m ? new Date(+m[1], m[2] - 1, +m[3]) : null; },
  dayDiff: d => Math.round((day0(d) - day0(new Date())) / 86400e3),
  POST: (u, body) => { posts.push([u, body]); return Promise.resolve({ ok: true }); },
  toast: () => {}, renderDash: () => {}, Date, Math, String, console,
};
vm.createContext(ctx); vm.runInContext(code, ctx);
ctx.M.meets = [
  { status: 'meeting', date: iso(D(0), '15:00'), addr: 'היום אחה"צ', skey: 'a', ophone: '0521234567' },
  { status: 'followup', date: iso(D(0), '09:00'), addr: 'היום בוקר', skey: 'b', tag: 'before' },
  { status: 'meeting', date: iso(D(-2), '10:00'), addr: 'לפני יומיים', skey: 'c' },
  { status: 'followup', date: iso(D(-1), '10:00'), addr: 'אתמול', skey: 'd' },
  { status: 'meeting', date: iso(D(1), '11:00'), addr: 'מחר', skey: 'e' },
  { status: 'meeting', date: iso(D(3), '11:00'), addr: 'בעוד 3', skey: 'f' },
  { status: 'meeting', date: iso(D(-1), '12:00'), addr: 'בוצע', skey: 'g', done: true },
];
const it = vm.runInContext('mcItems()', ctx).map(c => c.m.addr);
check(JSON.stringify(it) === JSON.stringify(['אתמול', 'לפני יומיים', 'היום בוקר', 'היום אחה"צ', 'מחר']),
  'סדר: באיחור (האחרון ראשון) → היום לפי שעה → מחר; בלי בוצע ובלי מעבר למחר — ' + it.join(' | '));
const open = vm.runInContext('meetsCardRender()', ctx);
check(open === 4, 'מחזיר באיחור+היום למונה ליד התאריך (4)');
check(hd.textContent === 'יומן ופולו-אפ · 5', 'כותרת עם מונה — ' + hd.textContent);
check(/2 באיחור/.test(box.innerHTML) && /2 היום/.test(box.innerHTML) && /1 מחר/.test(box.innerHTML), 'שורת מונים');
check((box.innerHTML.match(/class="row"/g) || []).length === 5, '5 שורות');
check(/mcPostpone\(0\)">דחה למחר/.test(box.innerHTML), 'פולו-אפ באיחור: דחה למחר');
check(/mcDone\(1,'visited'\)">ביקרתי/.test(box.innerHTML), 'פגישה באיחור: ביקרתי');
check(/mcDone\(2,'talked'\)">דיברתי/.test(box.innerHTML), 'פולו-אפ היום: דיברתי');
check((box.innerHTML.match(/class="cph"/g) || []).length === 1 && /tel:0521234567/.test(box.innerHTML), 'חיוג רק להיום עם טלפון');
check(/לפני פגישה/.test(box.innerHTML), 'תגית לפני פגישה בפולו-אפ');
const tomorrowRow = box.innerHTML.split('class="row"')[5] || '';
check(!/class="cbt/.test(tomorrowRow), 'מחר — בלי כפתור');
vm.runInContext("mcDone(1,'visited')", ctx);
check(posts[0][0] === '/api/newborn/status/done' && posts[0][1].skey === 'c' && posts[0][1].outcome === 'visited', 'ביקרתי שולח outcome=visited');
vm.runInContext('mcPostpone(0)', ctx);
check(posts[1][0] === '/api/newborn/status/edit' && /T10:00$/.test(posts[1][1].date) && posts[1][1].skey === 'd', 'דחה למחר — אותה שעה');
ctx.M.meets = []; vm.runInContext('meetsCardRender()', ctx);
check(/היומן פנוי/.test(box.innerHTML) && hd.textContent === 'יומן ופולו-אפ', 'מצב ריק מעוצב');
console.log(fails ? 'FAIL ' + fails : 'OK'); process.exit(fails ? 1 : 0);
