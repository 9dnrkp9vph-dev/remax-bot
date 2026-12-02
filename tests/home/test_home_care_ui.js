// [CARE 02/12] כרטיס 'דורש טיפול' בבית — סדר, 5 שורות, כפתורים. node tests/home/test_home_care_ui.js
const fs = require('fs'), path = require('path'), vm = require('vm');
const src = fs.readFileSync(path.join(__dirname, '..', '..', 'effie_v2.py'), 'utf8');
const a = src.indexOf('var CARE_ALL = false'), b = src.indexOf('function careDraft(');
if (a < 0 || b < 0) { console.log('FAIL: קוד הכרטיס לא נמצא'); process.exit(1); }
const code = src.slice(a, src.indexOf('\n}\n', b) + 3);
let fails = 0;
const check = (c, m) => { console.log((c ? '  ✓ ' : '  ✗ ') + m); if (!c) fails++; };

const pad = n => ('0' + n).slice(-2);
const iso = (d, t) => d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + 'T' + t;
const today = new Date(), yest = new Date(Date.now() - 86400e3), twoAgo = new Date(Date.now() - 2 * 86400e3), tmrw = new Date(Date.now() + 86400e3);
const day0 = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
const list = { innerHTML: '' }, hd = { textContent: '' };
const ctx = {
  M: {}, el: id => (id === 'careList' ? list : null), window: {}, esc: s => String(s), document: { querySelector: () => hd },
  parseDMY: s => { const m = /(\d{4})-(\d{2})-(\d{2})/.exec(s || ''); return m ? new Date(+m[1], m[2] - 1, +m[3]) : null; },
  dayDiff: d => Math.round((day0(d) - day0(new Date())) / 86400e3),
  Date, Math, String, encodeURIComponent, console,
};
vm.createContext(ctx); vm.runInContext(code, ctx);
const now = Date.now() / 1000;
ctx.M.care = [
  { kind: 'draft', id: 'd1', client: 'טיוטא' },
  { kind: 'pastsell', key: 'ps:1', name: 'משה', phone: '0523333333', what: 'מפרסם למכירה: הגפן 3', past: 'עסקה: מוכר · 2021', date: now - 86400 },
  { kind: 'bsell', key: 'bs:1', name: 'יעל', phone: '', what: 'מפרסם: התאנה 2', link: 'https://x', date: now - 3600 },
  { kind: 'newmatch', row: '5', name: 'רון', n: 3 },
  { kind: 'like', row: '4', name: 'דנה', n: 1, phone: '0521111111', ts: now - 60 },
  { kind: 'sig', client: 'ישן', ts: now - 9 * 86400, token: 'T1' },
  { kind: 'sig', client: 'פחות ישן', ts: now - 3 * 86400, token: 'T2' },
  { kind: 'meet', status: 'meeting', date: iso(today, '15:00'), addr: 'היום אחה"צ' },
  { kind: 'meet', status: 'followup', date: iso(today, '09:00'), addr: 'היום בוקר' },
  { kind: 'meet', status: 'meeting', date: iso(twoAgo, '10:00'), addr: 'לפני יומיים' },
  { kind: 'meet', key: 'm:1', status: 'meeting', date: iso(yest, '10:00'), addr: 'אתמול' },
  { kind: 'meet', status: 'meeting', date: iso(tmrw, '10:00'), addr: 'מחר' },
];
const it = vm.runInContext('careItems()', ctx);
const order = it.map(c => c.it.addr || c.it.client || c.it.name);
check(JSON.stringify(order) === JSON.stringify(['אתמול', 'לפני יומיים', 'היום בוקר', 'היום אחה"צ', 'ישן', 'פחות ישן', 'דנה', 'יעל', 'משה', 'רון', 'טיוטא']),
  'סדר: באיחור (האחרון ראשון) → היום לפי שעה → חתימות (הישנה ראשונה) → מתאים → התאמות → טיוטות; מחר לא מוצג — ' + order.join(' | '));
check(it[0].ic === 'late' && /באיחור/.test(it[0].t) && it[0].btn[1] === '✓ בוצע', 'שורת איחור: אייקון אדום + בוצע');
check(it[2].ic === 'fu' && /פולו-אפ היום/.test(it[2].t), 'פולו-אפ של היום');
check(/9 ימים/.test(it[4].t) && it[4].btn[1] === 'תזכורת', 'חתימה: כמה ימים מחכה + תזכורת');
check(it[6].btn[1] === 'וואטסאפ' && /סימן מתאים/.test(it[6].t), 'מתאים: וואטסאפ לקונה');
check(/הקונה שלך יעל מפרסם נכס/.test(it[7].t) && it[7].btn[1] === 'למודעה' && it[7].it.key, 'קונה שלי מפרסם נכס: בלי טלפון → למודעה');
check(/לקוח עבר משה מפרסם נכס/.test(it[8].t) && /עסקה: מוכר/.test(it[8].s) && it[8].btn[1] === 'וואטסאפ', 'לקוח עבר מפרסם נכס: וואטסאפ + מה היה');
check(/3 התאמות חדשות לרון/.test(it[9].t) && it[9].btn[1] === 'לדף הקונה', 'התאמה חדשה ללקוח: לדף הקונה');
check(it[10].btn[1] === 'המשך', 'טיוטא: המשך');

vm.runInContext('careRender()', ctx);
check((list.innerHTML.match(/class="row"/g) || []).length === 5, '5 שורות בבית');
check(/עוד 6/.test(list.innerHTML) && /\/v2\/care/.test(list.innerHTML), "'עוד 6' מוביל לעמוד דורש טיפול");
check(hd.textContent === 'דורש טיפול · 11', 'כותרת עם המונה');
check((list.innerHTML.match(/class="cx"/g) || []).length === 1, 'בבית: כפתור הסרה לכל פריט עם מפתח');
ctx.window.CARE_PAGE = true; vm.runInContext('careRender()', ctx);
check((list.innerHTML.match(/class="row"/g) || []).length === 11, 'בעמוד: הכל');
check(/careSec red">באיחור/.test(list.innerHTML) && /careSec">מפרסמים נכס/.test(list.innerHTML) && /careSec">טיוטות להחתמה/.test(list.innerHTML), 'בעמוד: כותרות לפי סוג');
check((list.innerHTML.match(/class="cx"/g) || []).length === 3, 'בעמוד: כפתור הסרה לכל פריט עם מפתח');
ctx.window.CARE_PAGE = false;

ctx.M.care = []; vm.runInContext('careRender()', ctx);
check(/הכל מטופל/.test(list.innerHTML) && hd.textContent === 'דורש טיפול', 'מצב ריק מעוצב');

ctx.M.care = undefined; ctx.M.meets = [{ status: 'meeting', date: iso(yest, '10:00'), addr: 'מהיומן', skey: 'k' }];
ctx.M.drafts = [{ id: 'd', client: 'ט' }];
check(vm.runInContext('careItems()', ctx).length === 2, 'לפני שהשרת ענה — מהפגישות והטיוטות שכבר נטענו');

console.log(fails ? 'FAIL ' + fails : 'OK');
process.exit(fails ? 1 : 0);
