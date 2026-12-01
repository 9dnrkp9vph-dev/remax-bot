// [01/12 אייל] עריכת טופס ממתין — signEditBoot על הקוד האמיתי של מסך ההחתמה: לקוח נעול, סוג הסכם נעול,
// בזוג שחציו נחתם רק הטופס שנשאר נשלח, והנכס נעול.
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(path.join(__dirname, '..', '..', 'effie_v2.py'), 'utf8');
const s0 = src.indexOf("V2_SIGN_HTML = r'''");
const page = src.slice(s0, src.indexOf("'''", s0 + 20));
function grab(sig){
  const i0 = page.indexOf(sig); assert(i0 > 0, 'חסר ' + sig);
  let d = 0; for (let k = page.indexOf('{', i0); k < page.length; k++){ if (page[k] === '{') d++; else if (page[k] === '}'){ d--; if (!d) return page.slice(i0, k + 1); } }
}
const defs = page.slice(page.indexOf('var DEALS_DEF = '), page.indexOf('function dstr('));
function make(kind){
  const nodes = {};
  const node = id => nodes[id] || (nodes[id] = {id, value: '', style: {}, textContent: '', dataset: {}, readOnly: false, parentNode: {style: {}}});
  const ctx = {KIND: kind, EDIT: null, MODE: 'remote', PROPS: [], toasts: [],
    el: node, toast: m => ctx.toasts.push(m), renderDeals(){}, renderProps(){},
    document: {querySelector: () => node('pBtns')}, String, Object};
  vm.createContext(ctx);
  vm.runInContext(defs + '\n' + grab('function togDeal(i){') + '\n' + grab('function signEditBoot(ed){') + '\n' + grab('function selectedDocs(){'), ctx);
  return {ctx, nodes, node};
}
const base = {ok: true, token: 'T', client: 'דנה כהן', phone: '0501234567', cid: '', caddr: '', cmail: '', notes: 'הערה',
  props: [{addr: 'הגפן 1', price: '1,500,000'}], fees: {}, excl_from: '01/12/2026', excl_to: '01/06/2027'};

// זוג ששני חלקיו ממתינים
let t = make('owner');
vm.runInContext('signEditBoot(' + JSON.stringify(Object.assign({}, base, {deal_types: ['OWNER_SALE', 'OWNER_EXCLUSIVE'], titles: ['מכירה', 'בלעדיות'],
  fees: {OWNER_SALE: ['1.5', '%']}, lock_props: false})) + ')', t.ctx);
let D = vm.runInContext('DEALS_DEF', t.ctx);
assert(D.find(d => d.k === 'sale').on && D.find(d => d.k === 'sale').val === '1.5');
assert(D.find(d => d.k === 'excl').on && D.find(d => d.k === 'excl').to === '01/06/2027' && !D.find(d => d.k === 'excl').hide);
assert(!D.find(d => d.k === 'rent').on);
['cName', 'cPhone', 'cId', 'cAddr', 'cMail'].forEach(id => assert(t.nodes[id].readOnly, 'נעול: ' + id));
assert(t.nodes.cName.value === 'דנה כהן' && t.nodes.go.textContent === 'שמור שינויים');
assert(t.nodes.rRemote.parentNode.style.display === 'none', 'אין בחירת אופן החתמה');
assert(t.nodes.pBtns.style.display !== 'none', 'נכסים פתוחים');
vm.runInContext('togDeal(0)', t.ctx);
assert(vm.runInContext('DEALS_DEF[0].on', t.ctx) && t.ctx.toasts.length === 1, 'סוג הסכם נעול');
let picks = vm.runInContext('selectedDocs().filter(function(pk){ return EDIT.deal_types.indexOf(pk[1]) >= 0; }).map(function(p){return p[1]})', t.ctx);
assert.deepStrictEqual(Array.from(picks), ['OWNER_SALE', 'OWNER_EXCLUSIVE']);

// המוכר נחתם — רק בלעדיות, נכס נעול
t = make('owner');
vm.runInContext('signEditBoot(' + JSON.stringify(Object.assign({}, base, {deal_types: ['OWNER_EXCLUSIVE'], titles: ['בלעדיות'],
  fees: {OWNER_EXCLUSIVE: ['2', '%']}, lock_props: true})) + ')', t.ctx);
D = vm.runInContext('DEALS_DEF', t.ctx);
assert(D.find(d => d.k === 'sale').on && D.find(d => d.k === 'sale').val === '2', 'העמלה מגיעה מהבלעדיות');
picks = vm.runInContext('selectedDocs().filter(function(pk){ return EDIT.deal_types.indexOf(pk[1]) >= 0; }).map(function(p){return p[1]})', t.ctx);
assert.deepStrictEqual(Array.from(picks), ['OWNER_EXCLUSIVE'], 'נשלח רק טופס הבלעדיות');
assert(t.nodes.pBtns.style.display === 'none' && /נעול/.test(t.nodes.propNote.textContent));

// הבלעדיות נחתמה — רק המוכר, שורת הבלעדיות מוסתרת
t = make('owner');
vm.runInContext('signEditBoot(' + JSON.stringify(Object.assign({}, base, {deal_types: ['OWNER_SALE'], titles: ['מכירה'], lock_props: true})) + ')', t.ctx);
D = vm.runInContext('DEALS_DEF', t.ctx);
assert(D.find(d => d.k === 'excl').hide && !D.find(d => d.k === 'excl').on);
picks = vm.runInContext('selectedDocs().filter(function(pk){ return EDIT.deal_types.indexOf(pk[1]) >= 0; }).map(function(p){return p[1]})', t.ctx);
assert.deepStrictEqual(Array.from(picks), ['OWNER_SALE']);

// מתעניין — קניה ושכירות (buyer_both), נכסים פתוחים
t = make('buyer');
vm.runInContext('signEditBoot(' + JSON.stringify(Object.assign({}, base, {deal_types: ['CLIENT_SALE'], titles: ['קניה/שכירות'],
  fees: {CLIENT_SALE: ['5000', '₪']}, lock_props: false, props: [{addr: 'א', price: ''}, {addr: 'ב', price: ''}]})) + ')', t.ctx);
D = vm.runInContext('DEALS_DEF', t.ctx);
assert(D.find(d => d.k === 'buy').on && D.find(d => d.k === 'buy').un === '₪' && D.find(d => d.k === 'rent').on);
assert(vm.runInContext('PROPS.length', t.ctx) === 2 && t.nodes.pBtns.style.display !== 'none');
console.log('ok sign edit ui');
