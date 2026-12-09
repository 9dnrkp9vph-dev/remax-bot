// [MEETS-SPLIT 09/12 אייל: כיוון ו'] יומן — טאבים פגישות / פולו-אפ / ביקרתי, ביקרתי בנכס / לא התקיימה / דיברתי איתו,
// תגיות לפני/אחרי פגישה, כפתורי גלולה עם שם (וואטסאפ · תיק הנכס · הערות), פרטי הנכס בשורה.
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(path.join(__dirname, '..', '..', 'effie_v2.py'), 'utf8');
const st = src.indexOf('V2_MEETS_HTML = ');
const js = src.slice(src.indexOf('<script>', st) + 8, src.indexOf('</script>', st));
function fn(name){
  const i = js.indexOf('function ' + name + '('); assert(i >= 0, 'missing ' + name);
  let j = js.indexOf('{', i), d = 0;
  for (; j < js.length; j++){ if (js[j] === '{') d++; else if (js[j] === '}' && --d === 0) break; }
  return js.slice(i, j + 1);
}
const vr = n => js.match(new RegExp('var ' + n + ' = [^\\n]*'))[0];
const blk = js.slice(js.indexOf('var AGENT_F = '), js.indexOf('function dLabel('));
const pad = n => ('0' + n).slice(-2);
const day = k => { const d = new Date(); d.setDate(d.getDate() + k); return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); };
const nodes = {};
const node = id => nodes[id] || (nodes[id] = {innerHTML: '', textContent: '', value: '', style: {}});
const calls = [], store = {};
const ctx = {MEETS: [
    {skey: 'm1', status: 'meeting', addr: 'מנחם בגין 28', date: day(-1) + 'T09:00', agent: 'רויטל', owner: 'דורית',
     wa: '972501111111', ophone: '0501111111', pk: 'id:1', price: '1,890,000 ₪', facts: "דירה · 4 חד' · 105 מ\"ר",
     note: 'להביא בלעדיות', onotes: 'משופצת, מרפסת שמש', link: 'https://y/item/1'},
    {skey: 'm2', status: 'meeting', addr: 'עפרה חזה 4', date: day(0) + 'T11:00', agent: 'חי', ophone: '0502222222', wa: '972502222222'},
    {skey: 'm3', status: 'meeting', addr: 'יקינטון 18', date: day(-3) + 'T10:00', agent: 'אלי', done: true, outcome: 'visited', pk: 'id:3'},
    {skey: 'm4', status: 'meeting', addr: 'הרצל 12', date: day(-5) + 'T10:00', agent: 'עוז', done: true},
    {skey: 'm5', status: 'meeting', addr: 'הגליל 7', date: day(-2) + 'T10:00', agent: 'עוז', done: true, outcome: 'no_show'},
    {skey: 'f1', status: 'followup', addr: 'אביגדור עשת 61', date: day(-1) + 'T09:00', agent: 'רוני', tag: 'before'},
    {skey: 'f2', status: 'followup', addr: 'דרך עכו 183', date: day(0) + 'T08:00', agent: 'עוז', tag: 'after', ophone: '0503333333'},
    {skey: 'f3', status: 'followup', addr: 'ורד 28', date: day(-4) + 'T08:00', agent: 'עוז', done: true, outcome: 'talked'},
    {skey: 'x::manual:1', status: 'meeting', addr: 'פגישה ידנית', date: day(0) + 'T15:00', agent: 'אלי', note: 'הערה'}],
  DRAFTS: [{client: 'לקוח טיוטא', kind: 'owner'}], MULTI: true, el: node,
  localStorage: {getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; }},
  POST: (u, d) => { calls.push([u, d]); return Promise.resolve({ok: true}); },
  toast(){}, load(){ calls.push(['load']); }, openSheet(h){ calls.push(['sheet', h]); }, closeSheet(){},
  encodeURIComponent, Date, String, Math, Promise};
vm.createContext(ctx);
vm.runInContext([vr('CAL_SVG'), vr('FU_SVG'), vr('LATE_SVG'), fn('esc'), fn('parseWhen'), fn('dayDiff'), fn('whoLine'),
  fn('itemRow'), fn('meetMatches'), fn('draftRow'), blk, fn('dLabel'), fn('agentOk'), fn('fillAgents'), fn('setAgent'),
  fn('rowsHtml'), fn('render'), fn('setTab'), fn('setTag'), fn('toggleNotes'), fn('isVisited'), fn('doneMeet'),
  fn('undoneMeet'), fn('moreMeet')].join('\n'), ctx);
node('mq').value = '';
let h;
const R = c => { vm.runInContext(c || 'render()', ctx); h = node('tabs').innerHTML + nodes.list.innerHTML; };

// ── טאב פגישות (ברירת מחדל) ──
R();
assert(h.includes('פגישות') && h.includes('פולו-אפ') && h.includes('ביקרתי'), 'שלושה טאבים');
assert(/פגישות<b>3<\/b>/.test(h) && /פולו-אפ<b>2<\/b>/.test(h) && /ביקרתי<b>2<\/b>/.test(h), 'מונים: 3 פגישות פתוחות, 2 פולו-אפ, 2 ביקרתי');
assert(h.includes('מנחם בגין 28') && h.includes('עפרה חזה 4') && !h.includes('אביגדור עשת'), 'רק פגישות');
assert(h.includes('באיחור — לסמן אם התקיימה'), 'כותרת באיחור לפגישות');
assert(h.includes("doneMeet(0,'visited')") && h.includes("doneMeet(0,'no_show')") && h.includes('לא התקיימה'), 'באיחור: ביקרתי + לא התקיימה');
assert(!h.includes("doneMeet(1,'no_show')") && h.includes('ביקרתי בנכס'), 'היום: ביקרתי בנכס, בלי לא התקיימה');
assert(h.includes('1,890,000 ₪') && h.includes('4 חד&#39;'), 'פרטי הנכס בשורה');
assert(h.includes('/v2/newborn?k=' + encodeURIComponent('id:1')) && h.includes('תיק הנכס'), 'תיק הנכס לנכס נולד');
assert((h.match(/תיק הנכס/g) || []).length === 1, 'תיק הנכס רק כשיש pk (לא בידנית / בלי נכס)');
assert(h.includes('וואטסאפ') && h.includes('wa.me/972501111111'), 'וואטסאפ בשורה הראשית');
assert(h.includes('toggleNotes(0)') && h.includes('הערות'), 'כפתור הערות');
assert(!h.includes('משופצת'), 'הערות סגורות כברירת מחדל');
assert(h.includes('לא התקיימו (1)') && h.includes('טיוטות להחתמה'), 'קישור לא התקיימו + טיוטות בטאב פגישות');
assert(nodes.cnt.textContent === '2 היום', 'מונה היום (פגישות)');
R('toggleNotes(0)');
assert(h.includes('להביא בלעדיות') && h.includes('משופצת, מרפסת שמש'), 'הערות נפתחות: של הסוכן + מהמודעה');
R('SHOW_DONE=true; render()');
assert(h.includes('הגליל 7') && !h.includes('יקינטון 18') && h.includes('החזר לפעיל'), 'לא התקיימו — רק no_show');
R('SHOW_DONE=false; render()');

// ── טאב פולו-אפ + תגיות ──
R("setTab('fu')");
assert(store['v2st:meetsTab'] === 'fu', 'הטאב נשמר');
assert(h.includes('אביגדור עשת 61') && h.includes('דרך עכו 183') && !h.includes('מנחם בגין'), 'רק פולו-אפ');
assert(h.includes('דיברתי איתו') && h.includes("doneMeet(5,'talked')") && !h.includes('ביקרתי בנכס'), 'דיברתי איתו');
assert(h.includes('postponeMeet(5)'), 'דחה למחר בפולו-אפ באיחור');
assert(/לפני פגישה<b>1<\/b>/.test(h) && /אחרי פגישה<b>1<\/b>/.test(h), 'שורת תגיות עם מונים');
assert(h.includes('בוצעו (1)') && !h.includes('טיוטות להחתמה'), 'בוצעו + בלי טיוטות');
R("setTag('after')");
assert(h.includes('דרך עכו 183') && !h.includes('אביגדור עשת'), 'סינון אחרי פגישה');
R("setTag('')");

// ── טאב ביקרתי ──
R("setTab('visit')");
assert(h.includes('יקינטון 18') && h.includes('הרצל 12') && !h.includes('הגליל 7') && !h.includes('ורד 28'), 'ביקרתי: visited + פגישה ישנה שבוצעה');
assert(h.indexOf('יקינטון 18') < h.indexOf('הרצל 12'), 'מהחדש לישן');
assert(h.includes('undoneMeet(2)') && h.includes('החזר לפעיל'), 'החזר לפעיל');

// ── חיפוש: בכל הטאבים ──
node('mq').value = 'ורד'; R();
assert(h.includes('ורד 28') && nodes.cnt.textContent === '1 תוצאות', 'חיפוש חוצה טאבים');
node('mq').value = '';

// ── פעולות ──
vm.runInContext("doneMeet(0,'no_show')", ctx);
let p = calls.find(c => c[0] === '/api/newborn/status/done');
assert(p && p[1].skey === 'm1' && p[1].done === true && p[1].outcome === 'no_show', JSON.stringify(p));
vm.runInContext('moreMeet(0)', ctx);
const sh = calls.filter(c => c[0] === 'sheet').pop()[1];
assert(sh.includes('https://y/item/1') && sh.includes('מודעה') && sh.includes('postponeMeet(0)'), 'עוד: מודעה + דחה למחר לפגישה באיחור');
console.log('ok meets split');
// [09/12] פח מחיקה בכרטיס (אייקון על #FBEDED)
vm.runInContext("setTab('meet')", ctx); h = node('tabs').innerHTML + nodes.list.innerHTML;
assert(h.includes('class="pill del" onclick="delMeet(0)"') && h.includes('</svg>מחק</button>') && h.includes('>עוד</button>'), 'מחק ועוד בכרטיס');
console.log('ok meets delete pill');
