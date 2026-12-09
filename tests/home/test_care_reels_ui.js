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
ctx.M.care = [{ kind: 'reel', key: 'v:9', addr: 'הגפן 5, קרית ים', link: 'https://www.instagram.com/reel/NEW/', ts: now - 3600, file: '/v2/social/vid/AB.mp4?dl=1' },
              { kind: 'reel', key: 'v:7', addr: 'התאנה 2', link: 'https://www.facebook.com/reel/1', ts: now - 7200 }];
ctx.M.care.push({ kind: 'reel', key: 'v:4', addr: 'מוכן 1', link: '', ts: now - 9000, file: '/v2/social/vid/RD.mp4?dl=1' });
const it = vm.runInContext('careItems()', ctx);
const rdy = it.find(c => c.it.key === 'v:4');
check(rdy && rdy.btn[1] === 'הורדה' && !rdy.btn2 && /עוד לא עלה/.test(rdy.s), '[10/12] מוכן ועוד לא פורסם — רק הורדה');
check(/שלח סרטון ללקוח: הגפן 5/.test(it[0].t) && it[0].btn[1] === 'וואטסאפ' && it[0].btn2[1] === 'הורדה', 'שורה: שלח סרטון ללקוח + וואטסאפ + הורדה');
check(!it[1].btn2, 'בלי קובץ על השרת — בלי הורדה');
vm.runInContext('careRender()', ctx);
check(/careAct2\(0\)">הורדה/.test(list.innerHTML) && !/careAct2\(1\)/.test(list.innerHTML) && /careAct\(2\)">הורדה/.test(list.innerHTML), 'כפתור הורדה רק כשיש קובץ');
vm.runInContext('careAct2(0); careAct(0); careAct(1)', ctx);
check(opened[0] === '/v2/social/vid/AB.mp4?dl=1', 'הורדה פותחת את הקובץ');
check(/^https:\/\/wa\.me\/\?text=/.test(opened[1]) && decodeURIComponent(opened[1]).includes('instagram.com/reel/NEW') && /^https:\/\/wa\.me\/\?text=/.test(opened[2]), 'וואטסאפ לבחירת איש קשר, ההודעה עם הקישור');
check(posts.length === 2 && posts[0][1].key === 'v:9', 'אחרי השליחה — יורד מהרשימה');
console.log(fails ? 'FAIL ' + fails : 'OK'); process.exit(fails ? 1 : 0);
