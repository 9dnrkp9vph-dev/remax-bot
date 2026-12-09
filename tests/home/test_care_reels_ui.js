// [CARE-REEL 10/12] 'שלח סרטון ללקוח' בדורש טיפול — אשר · וואטסאפ · הורדה. node tests/home/test_care_reels_ui.js
const fs = require('fs'), path = require('path'), vm = require('vm');
const src = fs.readFileSync(path.join(__dirname, '..', '..', 'effie_v2.py'), 'utf8');
const a = src.indexOf('var CARE_IC = {'), b = src.indexOf('function careDraft(');
const code = src.slice(a, src.indexOf('\n}\n', b) + 3);
let fails = 0; const check = (c, m) => { console.log((c ? '  ✓ ' : '  ✗ ') + m); if (!c) fails++; };
const opened = [], posts = [], shared = [], list = { innerHTML: '' };
let canFiles = true;
const nav = { share: o => { shared.push(o); return Promise.resolve(); }, canShare: o => canFiles };
const ctx = { M: {}, el: id => (id === 'careList' ? list : null), window: { open: u => opened.push(u), File: function(){} }, esc: s => String(s),
  document: { querySelector: () => ({}) }, parseDMY: () => null, dayDiff: () => 0, toast: () => {}, navigator: nav,
  File: function(parts, name, o){ this.name = name; this.type = o.type; },
  fetch: u => Promise.resolve({ blob: () => Promise.resolve('BLOB:' + u) }),
  POST: (u, d) => { posts.push([u, d]); return Promise.resolve(u.indexOf('decide') > 0 ? { ok: true, msg: 'יעלה עכשיו', status: 'approved' } : { ok: true }); },
  location: { origin: 'https://x' }, Date, Math, String, encodeURIComponent, console };
vm.createContext(ctx); vm.runInContext(code, ctx);
const now = Date.now() / 1000;
ctx.M.care = [
  { kind: 'reel', key: 'v:9', addr: 'הגפן 5', link: 'https://www.instagram.com/reel/NEW/', ts: now - 3600, file: '/v2/social/vid/AB.mp4?dl=1', vstatus: 'published', vid: '9' },
  { kind: 'reel', key: 'v:4', addr: 'נעמי שמר', link: '', ts: now - 7200, file: '/v2/social/vid/RD.mp4?dl=1', vstatus: 'pending', vid: '4' },
  { kind: 'reel', key: 'v:7', addr: 'התאנה 2', link: 'https://www.facebook.com/reel/1', ts: now - 9000, vstatus: 'published', vid: '7' }];
const it = vm.runInContext('careItems()', ctx);
const lbl = c => c.btns.map(b => b[1]).join('|');
check(lbl(it[0]) === 'וואטסאפ|הורדה', 'פורסם ועם קובץ: וואטסאפ + הורדה');
check(lbl(it[1]) === 'אשר לפרסום|וואטסאפ|הורדה' && /ממתין לאישור/.test(it[1].s), 'ממתין: אשר + וואטסאפ + הורדה');
check(lbl(it[2]) === 'וואטסאפ', 'פורסם בלי קובץ: רק וואטסאפ');
vm.runInContext('careRender()', ctx);
check(/careReelOk\(1\)">אשר לפרסום/.test(list.innerHTML) && /careAct2\(0\)">הורדה/.test(list.innerHTML), 'הכפתורים בשורה משלהם');
(async () => {
  vm.runInContext('careReelOk(1)', ctx); await new Promise(r => setTimeout(r, 5));
  check(posts[0][0] === '/v2/api/social/video/decide' && posts[0][1].id === '4' && posts[0][1].action === 'pub', 'אשר → decide pub');
  check(ctx.M.care[1].vstatus === 'approved' && !/careReelOk/.test(list.innerHTML), 'אחרי אישור — הכפתור יורד');
  vm.runInContext('careAct(0)', ctx); await new Promise(r => setTimeout(r, 5));
  check(/^https:\/\/wa\.me\/\?text=/.test(opened[0]) && decodeURIComponent(opened[0]).includes('instagram.com/reel/NEW'), 'עם קישור — וואטסאפ עם הקישור');
  vm.runInContext('careRender()', ctx); const it2 = vm.runInContext('CARE_LIST', ctx), ix = it2.findIndex(c => c.it.key === 'v:4');
  vm.runInContext('careAct(' + ix + ')', ctx); await new Promise(r => setTimeout(r, 10));
  check(shared.length === 1 && shared[0].files[0].name === 'סרטון-נכס.mp4', 'בלי קישור — שיתוף הקובץ עצמו');
  canFiles = false; opened.length = 0;
  ctx.M.care.push({ kind: 'reel', key: 'v:3', addr: 'ב', link: '', ts: now - 99999, file: '/v2/social/vid/ZZ.mp4?dl=1', vstatus: 'approved', vid: '3' });
  vm.runInContext('careRender()', ctx); const it3 = vm.runInContext('CARE_LIST', ctx), j3 = it3.findIndex(c => c.it.key === 'v:3');
  vm.runInContext('careAct(' + j3 + ')', ctx); await new Promise(r => setTimeout(r, 10));
  check(opened.length === 1 && decodeURIComponent(opened[0]).includes('https://x/v2/social/vid/ZZ.mp4') && !opened[0].includes('dl%3D1'), 'אין שיתוף קבצים — קישור לקובץ בוואטסאפ');
  console.log(fails ? 'FAIL ' + fails : 'OK'); process.exit(fails ? 1 : 0);
})();
