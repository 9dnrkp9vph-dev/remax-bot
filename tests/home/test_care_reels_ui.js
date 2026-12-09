// [CARE-REEL 10/12] 'שלח סרטון ללקוח' בכרטיס דורש טיפול — שורה, וואטסאפ מוכן, יורד מהרשימה. node tests/home/test_care_reels_ui.js
const fs = require('fs'), path = require('path'), vm = require('vm');
const src = fs.readFileSync(path.join(__dirname, '..', '..', 'effie_v2.py'), 'utf8');
const a = src.indexOf('var CARE_IC = {'), b = src.indexOf('function careDraft(');
const code = src.slice(a, src.indexOf('\n}\n', b) + 3);
let fails = 0; const check = (c, m) => { console.log((c ? '  ✓ ' : '  ✗ ') + m); if (!c) fails++; };
const opened = [], posts = [], list = { innerHTML: '' };
const ctx = { M: {}, el: id => (id === 'careList' ? list : null), window: { open: u => opened.push(u) }, esc: s => String(s),
  document: { querySelector: () => ({}) }, parseDMY: () => null, dayDiff: () => 0, toast: () => {},
  POST: (u, d) => { posts.push([u, d]); return Promise.resolve({ ok: true }); }, location: {}, Date, Math, String, encodeURIComponent, console };
ctx.window.CARE_PAGE = false; vm.createContext(ctx);
vm.runInContext(code, ctx);
ctx.open = u => opened.push(u); vm.runInContext('window.open = open', ctx);
const now = Date.now() / 1000;
ctx.M.care = [{ kind: 'reel', key: 'v:9', addr: 'הגפן 5, קרית ים', link: 'https://www.instagram.com/reel/NEW/', ts: now - 3600, owner: 'משה לוי', phone: '0523333333' },
              { kind: 'reel', key: 'v:7', addr: 'התאנה 2', link: 'https://www.facebook.com/reel/1', ts: now - 7200 }];
const it = vm.runInContext('careItems()', ctx);
check(/שלח סרטון ללקוח: הגפן 5/.test(it[0].t) && /לבעל הנכס: משה לוי/.test(it[0].s) && it[0].btn[1] === 'וואטסאפ', 'שורה: שלח סרטון ללקוח + בעל הנכס + וואטסאפ');
vm.runInContext('careRender(); careAct(0); careAct(1)', ctx);
check(/^https:\/\/wa\.me\/972523333333\?text=/.test(opened[0]) && decodeURIComponent(opened[0]).includes('שלום משה') && decodeURIComponent(opened[0]).includes('instagram.com/reel/NEW'), 'עם טלפון — הצ\'אט של בעל הנכס, ההודעה עם הקישור');
check(/^https:\/\/wa\.me\/\?text=/.test(opened[1]), 'בלי טלפון — בחירת איש קשר');
check(posts.length === 2 && posts[0][1].key === 'v:9', 'אחרי השליחה — יורד מהרשימה');
console.log(fails ? 'FAIL ' + fails : 'OK'); process.exit(fails ? 1 : 0);
