// [MEETS-NOW 01/12 אייל: 'תבנה את ג''] יומן ופולו-אפ — באיחור / היום / בהמשך, 'בוצעו' בתחתית, בורר סוכן, דחה למחר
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
const calls = [];
const ctx = {MEETS: [
    {skey: 'a', status: 'followup', addr: 'אחד העם 7', date: day(-1) + 'T08:00', agent: 'עוז', ophone: '0501111111'},
    {skey: 'b', status: 'meeting', addr: 'ארק אינשטיין 10', date: day(-2) + 'T11:30', agent: 'אור', done: true},
    {skey: 'c', status: 'meeting', addr: 'הגדוד העברי 6', date: day(0) + 'T09:00', agent: 'מירי', ophone: '0502222222'},
    {skey: 'd', status: 'followup', addr: 'עוזי חיטמן 1', date: day(0) + 'T11:00', agent: 'עוז', tag: 'before'},
    {skey: 'e', status: 'followup', addr: 'ורד 28', date: day(1) + 'T07:45', agent: 'רוני', tag: 'after'},
    {skey: 'f', status: 'meeting', addr: 'דליה 18', date: day(12) + 'T09:00', agent: 'רוני'},
    {skey: 'g', status: 'followup', addr: 'לאה גולדברג 6', date: day(-5) + 'T09:00', agent: 'עוז'},
    {skey: 'h', status: 'followup', addr: 'שיכון צבא קבע 5', date: day(-6) + 'T09:00', agent: 'עוז'},
    {skey: 'i', status: 'followup', addr: 'גאולה כהן 10', date: day(-7) + 'T09:00', agent: 'עוז'}],
  DRAFTS: [], MULTI: true, el: node, localStorage: {getItem: () => null, setItem(){}},
  POST: (u, d) => { calls.push([u, d]); return Promise.resolve({ok: true}); },
  toast(){}, load(){ calls.push(['load']); }, openSheet(){}, closeSheet(){}, Date, String, Math, Promise};
vm.createContext(ctx);
vm.runInContext([vr('CAL_SVG'), vr('FU_SVG'), vr('LATE_SVG'), fn('esc'), fn('parseWhen'), fn('dayDiff'), fn('whoLine'),
  fn('itemRow'), fn('meetMatches'), fn('draftRow'), blk, fn('dLabel'), fn('agentOk'), fn('fillAgents'), fn('setAgent'),
  fn('rowsHtml'), fn('isVisited'), fn('setTab'), fn('render'), fn('postponeMeet'), fn('doneMeet')].join('\n'), ctx);
node('mq').value = '';
// [MEETS-SPLIT 09/12] פגישות ופולו-אפ בטאבים נפרדים — כאן טאב הפולו-אפ (רוב הנתונים), אחר כך פגישות
vm.runInContext("setTab('fu')", ctx);
let h = nodes.list.innerHTML;
const pos = s => h.indexOf(s);
assert(pos('באיחור — צריך לסגור') >= 0 && pos('באיחור — צריך לסגור') < pos('>היום<'), 'באיחור למעלה');
assert(pos('>היום<') < pos('>בהמשך<'), 'היום לפני בהמשך');
assert(h.includes('אחד העם 7') && h.includes('עוד 1 באיחור'), '4 באיחור: 3 מוצגים + עוד 1');
assert(pos('עוזי חיטמן 1') > 0 && pos('עוזי חיטמן 1') < pos('>בהמשך<') && !h.includes('הגדוד העברי'), 'היום — רק פולו-אפ');
assert(h.includes('מחר · יום') && !h.includes('ורד 28'), 'בהמשך מקובץ ומקופל');
assert(h.includes('בוצעו (0)'));
assert(nodes.cnt.textContent === '1 היום');
assert(h.includes('postponeMeet(') && h.includes('doneMeet(') && h.includes('moreMeet('), 'כפתורים');
assert((h.match(/>חייג</g) || []).length === 0, 'חייג לא בבאיחור');
// פתיחת קבוצה
vm.runInContext("FOLD_OPEN['d1']=true; render()", ctx); h = nodes.list.innerHTML;
assert(h.includes('ורד 28') && h.includes('אחרי פגישה'));
// טאב פגישות: היום לפי שעה, חייג לשל היום עם טלפון, בעוד שבוע
vm.runInContext("setTab('meet')", ctx); h = nodes.list.innerHTML;
assert(h.includes('הגדוד העברי 6') && h.includes('בעוד שבוע ויותר') && !h.includes('ארק אינשטיין') && !h.includes('אחד העם'), 'טאב פגישות');
assert((h.match(/>חייג</g) || []).length === 1, 'חייג רק בשל היום עם טלפון');
// ביקרתי — פגישה ישנה שסומנה בוצע
vm.runInContext("setTab('visit')", ctx); h = nodes.list.innerHTML;
assert(h.includes('ארק אינשטיין') && !h.includes('באיחור') && h.includes('החזר לפעיל'), 'בוצע ישן בטאב ביקרתי בלי תווית באיחור');
vm.runInContext("setTab('fu')", ctx);
// בורר סוכן
vm.runInContext('fillAgents()', ctx);
assert(nodes.agSel.innerHTML.includes('כל הסוכנים') && nodes.agSel.innerHTML.includes('>רוני<') && nodes.agWrap.style.display === '');
vm.runInContext("setAgent('מירי')", ctx); h = nodes.list.innerHTML;
assert(!h.includes('אחד העם') && !h.includes('באיחור — צריך'), 'סינון סוכן');
vm.runInContext("setAgent('')", ctx);
// חיפוש — גם בבוצע
node('mq').value = 'ארק'; vm.runInContext('render()', ctx);
assert(nodes.list.innerHTML.includes('ארק אינשטיין') && nodes.cnt.textContent === '1 תוצאות');
node('mq').value = '';
// דחה למחר — אותה שעה, מחר
vm.runInContext('postponeMeet(0)', ctx);
const p = calls.find(c => c[0] === '/api/newborn/status/edit');
assert(p && p[1].skey === 'a' && p[1].date === day(1) + 'T08:00' && p[1].status === 'followup', JSON.stringify(p));
// סוכן רגיל — בלי בורר
ctx.MULTI = false; vm.runInContext('fillAgents()', ctx); assert(nodes.agWrap.style.display === 'none');
console.log('ok meets now');
