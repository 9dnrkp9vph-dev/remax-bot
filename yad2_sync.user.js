// ==UserScript==
// @name         Yad2 Plus → Google Sheets Auto-Sync
// @namespace    eyal-yad2-sync
// @updateURL    https://script.google.com/macros/s/AKfycbxNnLyvMp2YicxUnRhQvcL2R2RC9pQ8L-XnvAL-2LM0BZT8CNEfCgakCHE4dcaxClnW/exec?key=crm-MuB-0WpGaAQ0m8l8T_f4&script=1
// @downloadURL  https://script.google.com/macros/s/AKfycbxNnLyvMp2YicxUnRhQvcL2R2RC9pQ8L-XnvAL-2LM0BZT8CNEfCgakCHE4dcaxClnW/exec?key=crm-MuB-0WpGaAQ0m8l8T_f4&script=1
// @version      16.3
// @description  Auto-scrape 07:00-23:00 (random edges) + Secretary panel + network JSON recorder + סורק בלעדיות משרדים (2×יום).
// @match        https://plus.yad2.co.il/*
// @match        https://www.yad2.co.il/realestate/*
// @match        https://www.yad2.co.il/realestate-plus*
// @grant        GM_xmlhttpRequest
// @grant        GM_setClipboard
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_openInTab
// @connect      script.google.com
// @connect      script.googleusercontent.com
// @connect      remax-bot.onrender.com
// @run-at       document-start
// ==/UserScript==

// ═══ v13.37 · טיימרים חסיני-רקע (אייל 27/09: "תחקור את המשרדים") ═══════════════════════════════════
// האבחון מיומן הריצות: סריקת המשרדים רצה בטאב www.yad2 שנפתח קדמי, אבל ברגע שעוברים לטאב אחר כרום
// חונק את הטיימרים של טאב מוסתר (אחרי 5 דק׳: פעם בדקה לשרשרת setTimeout) → כל עמוד ≈ דקה,
// משרד של 30 עמודים ≈ 30 דק׳, 9 משרדים ≈ 7 שעות ("cap" 426 דק׳ ב-26/09), והדופק (12 דק׳) נשבר → "died".
// טיימרים שרצים ב-Web Worker אינם נחנקים (הטריק המוכר של HackTimer). השים חי מחוץ ל-IIFE כדי
// לתפוס את ה-setTimeout הגלובלי לפני ההצללה; בלי Worker (בדיקות, CSP) — נופל לטיימרים הרגילים.
var __ysTimers=(function(){
  // נפילה: עטיפות שנפתרות בזמן הקריאה (לא בזמן הטעינה) — כך גם מנגנוני-בדיקה שמחליפים setTimeout אחרי הטעינה עובדים
  var G=(typeof globalThis!=='undefined')?globalThis:(typeof window!=='undefined'?window:this);
  var dyn=function(n){ return function(){ var f=G&&G[n]; return (typeof f==='function')?f.apply(G,arguments):undefined; }; };
  var nat={st:dyn('setTimeout'),ct:dyn('clearTimeout'),si:dyn('setInterval'),ci:dyn('clearInterval')};
  try{
    if(typeof Worker==='undefined'||typeof Blob==='undefined'||typeof URL==='undefined'||!URL.createObjectURL) return nat;
    var src="var T={};onmessage=function(e){var d=e.data;if(d.op==='set'){T[d.id]=setTimeout(function(){delete T[d.id];postMessage(d.id);},d.ms);}else if(d.op==='rep'){T[d.id]=setInterval(function(){postMessage(d.id);},d.ms);}else if(d.op==='clear'){clearTimeout(T[d.id]);clearInterval(T[d.id]);delete T[d.id];}};";
    var w=new Worker(URL.createObjectURL(new Blob([src],{type:'text/javascript'})));
    var cbs={}, seq=0;
    w.onmessage=function(e){ var id=e.data, c=cbs[id]; if(!c)return; if(!c.rep)delete cbs[id]; try{ c.fn.apply(null,c.args); }catch(err){ try{console.error('[yad2-sync] timer cb',err);}catch(x){} } };
    w.onerror=function(){};
    var st=function(fn,ms){ var id=++seq; cbs[id]={fn:fn,args:Array.prototype.slice.call(arguments,2),rep:false}; w.postMessage({op:'set',id:id,ms:Math.max(0,Number(ms)||0)}); return id; };
    var si=function(fn,ms){ var id=++seq; cbs[id]={fn:fn,args:Array.prototype.slice.call(arguments,2),rep:true}; w.postMessage({op:'rep',id:id,ms:Math.max(1,Number(ms)||1)}); return id; };
    var cl=function(id){ if(id==null)return; delete cbs[id]; try{ w.postMessage({op:'clear',id:id}); }catch(e){} };
    return {st:st,ct:cl,si:si,ci:cl,worker:true};
  }catch(e){ return nat; }
})();
(function(){
'use strict';
// v13.37: כל setTimeout/setInterval בסקריפט עובר דרך ה-Worker (הצללה בסקופ ה-IIFE)
var setTimeout=__ysTimers.st, clearTimeout=__ysTimers.ct, setInterval=__ysTimers.si, clearInterval=__ysTimers.ci;

const WEBHOOK='https://script.google.com/macros/s/AKfycbxNnLyvMp2YicxUnRhQvcL2R2RC9pQ8L-XnvAL-2LM0BZT8CNEfCgakCHE4dcaxClnW/exec';
const SECRET='yad2-d8DTagQ78wnBzt83xX-AZ3Pa';
const MIN_DELAY_MIN=8, MAX_DELAY_MIN=30, CHECK_MIN=25; // ריענון אוטומטי נדיר יותר = טביעת רגל נמוכה יותר
const FETCH_TIMEOUT_MS=25000;   // בקשה שלא חוזרת (חיבור תקוע) — נכשלת במקום להקפיא את הסריקה
const SCAN_MAX_MIN=20;   // גדל עם תקציב הפגינציה — אחרת שומר-הראש מרענן סריקה תקינה          // סריקה שנמשכת יותר מזה = תקועה → ריענון דף (מנקה הכול ומתחיל מחדש)
var VER='16.3'; // מוצג בפאנל ונשלח בסימן-החיים — כדי לדעת מרחוק איזו גרסה באמת רצה
var POST_RETRY_WAITS=[20000,45000]; // שמירה שנפלה על תקלת-גוגל רגעית: שני ניסיונות נוספים
// v13.15: שמירה של ~1,800 שורות לוקחת לשרת יותר מ-60ש׳ (קריאת גיליון + כתיבות תא-תא + העברה לאפליקציה).
// ב-60ש׳ הסורק התייאש, שלח שוב את כל השורות (פעמיים) — כל סריקה נשמרה 2-3 פעמים והפאנל דיווח
// "לא נשמר" בעוד שהכל נשמר (delistpreview 14/09: 17:40:36 + 17:42:16, אותן 1777 שורות).
var POST_TIMEOUT_MS=170000; // Apps Script מותר לו עד 6 דק׳; פסק-זמן = כנראה נשמר, לא שולחים שוב
const TOKENS_PER_SCAN=60;       // תקרת שליפות token/טלפון בסריקה אחת — חוסמת סריקה שנמשכת שעות
const ITEM_AGENTS_PER_SCAN=12;  // תקרת שליפות "מי הסוכן" מדף המודעה, פר משרד בכל סריקה (מצטבר יום-יום)
const EXTRA_DEALS=[{path:'rent',deal:'השכרה'},{path:'commercial',deal:'מסחרי'}];   // v13.45: רק בסניפי Family
const OFFICES_PER_RUN=12;       // כמה משרדים בסריקה אחת — יד2 חוסם (ShieldSquare) כשסורקים הרבה ברצף · v13.38 (אייל 27/09): 6→12 — שתי ריצות ביום מכסות את כל 22 משרדי הקריות (עם טיימרי ה-Worker משרד ≈ 3-4 דק׳)
const BLOCK_COOLDOWN_MIN=90;    // נחסמנו? מנוחה לפני ניסיון חדש (הסריקה תמשיך מהמשרד שנחסם)
// זיהוי חסימה: יד2/Radware מחזירים עמוד CAPTCHA במקום הדף. חובה להבדיל בין "משרד בלי מודעות" ל"נחסמנו".
function looksBlocked(html){
  var s=String(html||'').slice(0,4000);
  return /ShieldSquare|Radware|_Incapsula_|Incapsula|px-captcha|Request unsuccessful|captcha/i.test(s);
}
var paused=false;
var scanStart=0;                // מתי הסריקה הנוכחית התחילה (0 = לא רצה סריקה) — לשומר-הראש
var lastScanMsg='';             // תמצית מצב אחרונה — נשלחת בסימן-החיים כדי שנראה מרחוק מה קרה
// עוטף פונקציית-סיום כך שתופעל פעם אחת בלבד — חריגה/כשל לא ישאירו את הלופ תקוע ב-paused
function once(fn){var done=false;return function(){if(done)return;done=true;try{if(fn)fn.apply(null,arguments);}catch(e){log('once() error: '+e);}};}
// fetch עם תקרת זמן: חיבור שנתקע (Radware/רשת) נכשל אחרי FETCH_TIMEOUT_MS במקום לתקוע את הסריקה לנצח
function fetchT(W,url,opts){
  return new Promise(function(resolve,reject){
    var ctl=null,timer=null;
    try{ctl=new AbortController();}catch(e){}
    var o=Object.assign({credentials:'include'},opts||{});
    if(ctl)o.signal=ctl.signal;
    timer=setTimeout(function(){try{if(ctl)ctl.abort();}catch(e){}reject(new Error('timeout'));},FETCH_TIMEOUT_MS);
    W.fetch(url,o).then(function(r){return r.text();})
      .then(function(t){clearTimeout(timer);resolve(t);})
      .catch(function(e){clearTimeout(timer);reject(e);});
  });
}

const log=(...a)=>console.log('[yad2-sync]',new Date().toLocaleTimeString(),...a);
function rDelay(){return MIN_DELAY_MIN*60000+Math.random()*(MAX_DELAY_MIN-MIN_DELAY_MIN)*60000;}
function parsePrice(s){return s?s.replace(/[₪,\s]/g,''):'';}

// ===== network recorder (runs at document-start, before the app loads) =====
// תופס כל תשובת JSON שהאתר מקבל — כדי לאתר את ה-API הפנימי של רשימת הנכסים.
var NET=[];         // כללי (אבחון) — 40 אחרונים
var REQS=[];        // v13.32 · בקשות יוצאות (method+url+body) — לצוד את קריאת החלפת-הפרופיל (גם כשהתשובה אינה JSON)
function ckSnap(){ try{ var m=cookieMap(), out={}; ['mipo_token','mipo_phone_token','access_token','refresh_token','UserID'].forEach(function(k){ if(m[k]!==undefined) out[k]=String(m[k]).slice(0,18)+'…('+String(m[k]).length+')'; }); return out; }catch(e){ return {}; } }
function noteReq(m,u,body,hdr){ try{ m=String(m||'GET').toUpperCase(); u=String(u||''); if(/\.(png|jpe?g|gif|webp|svg|css|woff2?|ttf|ico|mp4)(\?|$)/i.test(u))return; var b=''; try{ b=(body==null)?'':(typeof body==='string'?body:(body&&body.toString?body.toString():'')); }catch(e){} var rec={m:m,url:u.slice(0,220),body:String(b).slice(0,600),t:Date.now()}; if(hdr&&Object.keys(hdr).length){ rec.hdr=hdr; } if(/yad2\.co\.il/.test(u)&&(m!=='GET'||/switch|office|user|login|token|auth/i.test(u))){ rec.ck=ckSnap(); } REQS.push(rec); if(REQS.length>60)REQS.shift(); try{ sessionStorage.setItem('ysReqs',JSON.stringify(REQS.slice(-40))); }catch(e){} }catch(e){} }
// v13.33 · הבקשות מלפני הריענון (החלפת פרופיל מרעננת את הדף ומחקה את הטבעת) + שובל שינויי cookies/localStorage
var REQS_PRE=[]; try{ REQS_PRE=JSON.parse(sessionStorage.getItem('ysReqs')||'[]')||[]; }catch(e){}
var _ckLast='', _cuLast='';
function cookieMap(){ var m={}; try{ String(document.cookie||'').split(';').forEach(function(c){ c=c.trim(); var i=c.indexOf('='); if(i>0) m[c.slice(0,i)]=c.slice(i+1); }); }catch(e){} return m; }
function trailPush(entry){ try{ var a=JSON.parse(sessionStorage.getItem('ysTrail')||'[]')||[]; entry.t=new Date().toLocaleTimeString('he-IL'); a.push(entry); sessionStorage.setItem('ysTrail',JSON.stringify(a.slice(-25))); }catch(e){} }
function trailTick(){
  try{
    var ck=String(document.cookie||'');
    if(ck!==_ckLast){ if(_ckLast){ var a=cookieMap(), b={}; _ckLast.split(';').forEach(function(c){ c=c.trim(); var i=c.indexOf('='); if(i>0) b[c.slice(0,i)]=c.slice(i+1); }); var ch=[]; Object.keys(a).concat(Object.keys(b)).forEach(function(k){ if(a[k]!==b[k] && ch.indexOf(k)<0 && !/^(_ga|_hj|ab\.storage|ttcsid|__rtbh|mp_|ph_|dicbo|_gcl|uzmx|__uzm)/.test(k)) ch.push(k); }); if(ch.length) trailPush({kind:'cookie',changed:ch.map(function(k){ return k+': '+String(b[k]||'').slice(0,14)+'… → '+String(a[k]||'').slice(0,14)+'…'; })}); } _ckLast=ck; }
    var cu=''; try{ cu=String(localStorage.getItem('currentYad2PlusUser')||''); }catch(e){}
    if(cu!==_cuLast){ if(_cuLast){ trailPush({kind:'currentYad2PlusUser',from:_cuLast.slice(0,160),to:cu.slice(0,160)}); } _cuLast=cu; }
  }catch(e){}
}
try{ trailTick(); setInterval(trailTick,700); window.addEventListener('beforeunload',function(){ trailPush({kind:'unload',href:String(location.href).slice(0,120)}); }); }catch(e){}
function trailGet(){ try{ return JSON.parse(sessionStorage.getItem('ysTrail')||'[]')||[]; }catch(e){ return []; } }
var LISTINGS=[];    // תשובות property/table — נשמרות בנפרד, לא נדרסות ע"י שיטפון חשיפות
var ADS={};         // orderId → תשובת office/ads (token+טלפון) — נשמרות פר-מודעה
function tap(url,text){
  try{
    if(!text||text.length<20||text.length>3000000)return;
    var c=text.charAt(0); if(c!=='{'&&c!=='[')return;
    var u=String(url||''), sliced=text.length>500000?text.slice(0,500000):text, now=Date.now();
    // רשימת נכסים — שומרים בנפרד כדי שלא תידרס
    if(u.indexOf('/api/v1/property/table')>-1){ LISTINGS.push({url:u,text:sliced,t:now}); if(LISTINGS.length>20)LISTINGS.shift(); }
    // תשובת מודעה בודדת (token/טלפון) — שומרים פר-orderId
    var m=u.match(/\/office\/\d+\/ads\/(\d+)/);
    if(m && /[Tt]oken|owner_phone|phone1/.test(sliced)){ ADS[m[1]]={url:u,text:sliced,t:now}; }
    NET.push({url:u,text:sliced,t:now});
    if(NET.length>40)NET.shift();
  }catch(e){}
}
function adsArr(){ var a=[]; for(var k in ADS) a.push(ADS[k]); return a; }
var SEEN_TPL=null;  // כתובת property/table האחרונה שנצפתה — נתפסת ברגע הבקשה (חסין לכל תקלת גוף)
function noteUrl(u){ u=String(u||''); if(u.indexOf('/api/v1/property/table')>-1) SEEN_TPL=u; }
try{window.__ysTap=tap;}catch(e){}
// הסוואה: גורם ל-fn.toString() להיראות כמו קוד מקורי, כדי שבדיקות "האם fetch עטוף?" לא יזהו אותנו
function nativeToString(fn,name){
  try{Object.defineProperty(fn,'toString',{value:function(){return 'function '+name+'() { [native code] }';},configurable:true,writable:true});}catch(e){}
  return fn;
}
try{window.__ysNative=nativeToString;}catch(e){}
(function installTap(){
  try{
    var W=(typeof unsafeWindow!=='undefined')?unsafeWindow:window;
    if(W.fetch){
      var of=W.fetch;
      W.fetch=nativeToString(function(){
        var args=arguments;
        try{noteUrl(args[0]&&args[0].url?args[0].url:args[0]);}catch(e){}
        try{ var _u=args[0]&&args[0].url?args[0].url:args[0], _i=args[1]||{}; var _h={}; try{ var hs=_i.headers||(args[0]&&args[0].headers); if(hs&&typeof hs.forEach==='function') hs.forEach(function(v,k){ _h[k]=String(v).slice(0,160); }); else if(hs&&typeof hs==='object') Object.keys(hs).forEach(function(k){ _h[k]=String(hs[k]).slice(0,160); }); }catch(e){} noteReq((_i.method||(args[0]&&args[0].method)||'GET'),_u,_i.body,_h); }catch(e){}
        return of.apply(this,args).then(function(res){
          try{res.clone().text().then(function(t){tap(res.url||args[0],t); try{ if(/switch-office/i.test(String(res.url||args[0]||''))) sessionStorage.setItem('ysSwitchResp',JSON.stringify({t:new Date().toLocaleTimeString('he-IL'),url:String(res.url||args[0]).slice(0,200),status:res.status,text:String(t||'').slice(0,4000),via:'fetch',ckAfter:ckSnap()})); }catch(e){} }).catch(function(){});}catch(e){}
          return res;
        });
      },'fetch');
    }
    if(W.XMLHttpRequest){
      var oo=W.XMLHttpRequest.prototype.open, os=W.XMLHttpRequest.prototype.send, osh=W.XMLHttpRequest.prototype.setRequestHeader;
      W.XMLHttpRequest.prototype.setRequestHeader=nativeToString(function(k,v){ try{ (this.__ysHdr=this.__ysHdr||{})[String(k)]=String(v).slice(0,160); }catch(e){} return osh.apply(this,arguments); },'setRequestHeader');
      W.XMLHttpRequest.prototype.open=nativeToString(function(m,u){this.__ysUrl=u;this.__ysMethod=m;try{noteUrl(u);}catch(e){}return oo.apply(this,arguments);},'open');
      W.XMLHttpRequest.prototype.send=nativeToString(function(){
        var x=this;
        try{ noteReq(x.__ysMethod,x.__ysUrl,arguments[0],x.__ysHdr); }catch(e){}
        try{x.addEventListener('load',function(){try{if(typeof x.responseText==='string')tap(x.__ysUrl,x.responseText);}catch(e){} try{ if(/switch-office/i.test(String(x.__ysUrl||''))) sessionStorage.setItem('ysSwitchResp',JSON.stringify({t:new Date().toLocaleTimeString('he-IL'),url:String(x.__ysUrl).slice(0,200),status:x.status,respHeaders:String(x.getAllResponseHeaders&&x.getAllResponseHeaders()||'').slice(0,1500),text:String(x.responseText||'').slice(0,4000),reqHeaders:x.__ysHdr||{},ckAfter:ckSnap()})); }catch(e){} });}catch(e){}
        return os.apply(this,arguments);
      },'send');
    }
    log('network tap installed');
  }catch(e){console.error('[yad2-sync] tap failed',e);}
})();

// מזהה אילו תשובות נראות כמו רשימת נכסים (מפתחות כתובת/מחיר/token וכו')
function scoreListingCandidates(net){
  var KEYS=['address','price','rooms','token','street','city','squaremeter','square_meter','adnumber','ad_number','phone','assetid','orderid','neighborhood','floor'];
  var out=[];
  (net||[]).forEach(function(rec){
    var j; try{j=JSON.parse(rec.text);}catch(e){return;}
    var best=null;
    (function walk(o,depth){
      if(!o||typeof o!=='object'||depth>6)return;
      if(Array.isArray(o)){
        if(o.length>=5&&o[0]&&typeof o[0]==='object'&&!Array.isArray(o[0])){
          var keys=Object.keys(o[0]);
          var low=keys.map(function(k){return k.toLowerCase();});
          var hits=0;
          KEYS.forEach(function(k){if(low.some(function(x){return x.indexOf(k)>-1;}))hits++;});
          if(hits>=2&&(!best||o.length>best.count))best={count:o.length,sample:o[0],keys:keys};
        }
        for(var i=0;i<Math.min(o.length,3);i++)walk(o[i],depth+1);
      }else{
        for(var k in o)walk(o[k],depth+1);
      }
    })(j,0);
    if(best)out.push({url:rec.url,count:best.count,keys:best.keys,sample:best.sample});
  });
  out.sort(function(a,b){return b.count-a.count;});
  return out;
}
// ===== API scrape (v3) — קורא ישירות מה-API הפנימי במקום מהטבלה =====
// תיאור הנכס: מפתחות ידועים, ואם אין — מחרוזת העברית הארוכה ביותר שאינה שדה מבני (כתובת/שכונה/עיר...)
function pickDesc(it){
  it=it||{};
  var known=it.info_text||it.description||it.search_text||it.text_information||it.freeText||it.additionalInfo_txt||it.adDescription||it.about||it.merchant_description||it.remarks;
  if(known&&String(known).trim()&&!looksJunk(known))return String(known).trim();
  var skip={};[it.address,it.neighborhood,it.city,it.HomeTypeText,it.action_title,it.contactPirson,it.owner_fullname,it.street].forEach(function(v){if(v)skip[String(v).trim()]=1;});
  var best='';
  for(var k in it){var v=it[k];if(typeof v==='string'&&v.length>=40&&!looksJunk(v)&&!skip[v.trim()]&&v.length>best.length)best=v;}
  return best.trim();
}
function mapApiRow(it){
  it=it||{};
  var phone=String(it.owner_phone||it.phone1||it.phone2||'').trim();
  var contact=String(it.contactPirson||it.owner_fullname||'').trim();
  var city=String(it.city==null?'':it.city).trim();
  var street=[it.address,it.homeNum].map(function(x){return String(x==null?'':x).trim();}).filter(Boolean).join(' ');
  var addr=[city,street].filter(Boolean).join(' ');
  return{
    deal_type:String(it.action_title||''),address:addr,property_type:String(it.HomeTypeText||''),
    rooms:it.rooms==null?'':it.rooms,floor:it.floor==null?'':it.floor,total_floors:it.totalFloors==null?'':it.totalFloors,
    price:String(it.price==null?'':it.price),contact:contact,phone:phone,price_update:'',
    sqm:it.squareMeter==null?'':it.squareMeter,neighborhood:String(it.neighborhood||''),
    link:'', // פורמט הקישור הציבורי טרם אומת (item/{orderId} נכשל) — יופעל כשנמצא את ה-token
    image:(it.images&&it.images.length)?String(it.images[0]):'',
    images:itemImages(it), // v13.39 (06/10, דף קונה): כל תמונות המודעה — מאותו JSON, בלי בקשה נוספת
    listing_date:String(it.modified||''), // תאריך עדכון המודעה ביד2 — התאריך ה"אמיתי" לתצוגה
    city:city, street:street, // עיר ורחוב בנפרד — לתצוגה עשירה כמו ב-CRM
    description:pickDesc(it)  // תיאור הנכס (טקסט חופשי מהמודעה)
  };
}
// בונה כתובות עמודים מתוך ה-URL שנתפס: skip מתקדם + שני סוגי עסקה (מכירה/השכרה)
function buildApiUrls(tpl,pagesPerAction){
  var urls=[];
  [1,2].forEach(function(act){
    var base=tpl.replace(/action_id=\d+(,\d+)*/,'action_id='+act);
    for(var p=0;p<pagesPerAction;p++){
      urls.push(base.replace(/\$skip=\d+/,'$skip='+(p*100)));
    }
  });
  return urls;
}
function latestApiTemplate(){
  for(var i=LISTINGS.length-1;i>=0;i--){ if(LISTINGS[i].url.indexOf('/api/v1/property/table')>-1)return LISTINGS[i].url; }
  for(var i=NET.length-1;i>=0;i--){ if(NET[i].url.indexOf('/api/v1/property/table')>-1)return NET[i].url; }
  return SEEN_TPL; // גיבוי אחרון — הכתובת שנתפסה ברגע הבקשה
}
// ===== פגינציה דרך הממשק של יד2 (v6.9) =====
// יד2 חוסם בעקביות בקשות-עמוד ששולחים בעצמנו (כל סריקה נעצרה על 100 מודעות מ-900/1,866).
// הפתרון: ללחוץ על "העמוד הבא" בממשק — יד2 טוען את העמוד בעצמו, ואת התשובה שלו אנחנו
// אוספים ממילא (הוא לא חוסם את הבקשות של עצמו). נופלים למשיכה הישנה אם אין פגינציה בדף.
var UI_PAGES_MAX=25, UI_PAGE_WAIT_MS=12000, UI_TOTAL_MS=720000;   // 12 דק': 4 עצרו ב-5/9, גם 7 עצרו ב-5/9 (01/09)
var UI_PAGER_WAIT_MS=20000;  // כמה לחכות שהטבלה של יד2 תיבנה לפני שמתייאשים מהפגינציה
// 🐞 v13.2 · יד2 מרנדר לפעמים פגינציה זמנית קטנה ("מתוך 2" = 155 מודעות המשרד) לפני
//    שהחיפוש המלא נפתר ("מתוך 9" = 851). התחלה מוקדמת סורקת 2 עמודים ומדווחת "הושלמה".
//    ממתינים ש-total יפסיק לגדול לפני שצועדים.
var PAGER_SETTLE_READS=3, PAGER_SETTLE_STEP_MS=1200, PAGER_SETTLE_MAX_MS=16000;
// טהור: מעדכן מצב-התייצבות בהינתן total חדש. st.done=true כש-total לא גדל שלוש קריאות ברצף.
function pagerSettleStep(st, total){
  st = st || {best:0, streak:0, done:false};
  if(typeof total==='number' && total>st.best){ st.best=total; st.streak=1; }   // גדל — סופרים מחדש
  else if(total===st.best){ st.streak++; }                                       // אותו total — עוד קריאה יציבה
  // total<best (רעד ירידה זמני) — שומרים best ולא מאפסים streak
  st.done = st.streak>=PAGER_SETTLE_READS;
  return st;
}
// אסינכרוני: מריץ pagerSettleStep עד יציבות או תקרת-זמן, ואז cb עם pageInfo טרי (ה-total הגדול)
function settlePager(info, cb){
  cb=once(cb);
  var st=pagerSettleStep(null, info.total), t0=Date.now();
  (function poll(){
    if(st.done || Date.now()-t0>=PAGER_SETTLE_MAX_MS){
      // שומרים את cur המקורי (ההמתנה לא משנה עמוד) ומחילים רק את ה-total שהתייצב;
      // uiWalkPages קורא ממילא pageInfo() טרי בכל עמוד. (מונע החזרת cur מיושן/מוקדם)
      cb({cur:info.cur, total:(st.best||info.total), el:info.el, curKnown:info.curKnown}); return;
    }
    setTimeout(function(){
      try{ var h=location.hash, hn=normalizeScanHash(h); if(hn!==h){ location.hash=hn; } }catch(e){}  // v13.4: יד2 מחזיר lastUpdate — מסירים שוב
      var pi=pageInfo();
      pagerSettleStep(st, pi?pi.total:st.best);
      poll();
    }, PAGER_SETTLE_STEP_MS);
  })();
}
// 🐞 v13.3 · יד2 טוען לפעמים סט חלקי (155 = "מתוך 2") במקום המלא (855 = "מתוך 9").
//    זו לא גדילה הדרגתית — הטעינה החלקית יציבה, וצריך *רענון* כדי לקבל טעינה מלאה
//    (אייל: "רק אחרי כמה פעמים של רענן הוא נתפס על 9"). מאטמטים את הרענון הידני:
//    זוכרים את מספר העמודים הגבוה שנראה (פר-מקור), ומרעננים כשטעינה נראית חלקית.
var PAGER_GOOD_KEY='yad2_pager_good_v1';     // {src: maxTotal} — הכי גבוה שהתקבל
var PAGER_RELOAD_KEY='yad2_pager_reload_v1'; // {n,ts} — מונה רענונים למניעת לולאה אינסופית
var PAGER_RELOAD_MAX=3, PAGER_RELOAD_TTL_MS=15*60000;
// טהור: האם total נראה "חלקי" מול המקסימום הידוע? (רק אם כבר ראינו לפחות 4 עמודים)
function pagerLooksShort(total, good){
  good=good||0; total=total||0;
  return good>=4 && total < Math.ceil(good*0.5);
}
// טהור: החלטת רענון בהינתן מונה קודם. מחזיר {reload,n,ts} — reload=false כשמיצינו/פג תוקף.
function pagerReloadDecide(state, nowTs){
  state = (state && state.ts && (nowTs-state.ts)<PAGER_RELOAD_TTL_MS) ? state : {n:0, ts:nowTs};
  if(state.n>=PAGER_RELOAD_MAX) return {reload:false, n:state.n, ts:state.ts};
  return {reload:true, n:state.n+1, ts:nowTs};
}
function pagerGoodGet(src){ try{var m=JSON.parse(localStorage.getItem(PAGER_GOOD_KEY)||'{}');return m[src]||0;}catch(e){return 0;} }
function pagerGoodSet(src,v){ try{var m=JSON.parse(localStorage.getItem(PAGER_GOOD_KEY)||'{}');m[src]=v;localStorage.setItem(PAGER_GOOD_KEY,JSON.stringify(m));}catch(e){} }
function pagerReloadGet(){ try{return JSON.parse(localStorage.getItem(PAGER_RELOAD_KEY)||'null');}catch(e){return null;} }
function pagerReloadSet(s){ try{localStorage.setItem(PAGER_RELOAD_KEY,JSON.stringify(s));}catch(e){} }
function pagerReloadClear(){ try{localStorage.removeItem(PAGER_RELOAD_KEY);}catch(e){} }
// 🐞 v13.4 · יד2 מחיל פילטר ברירת-מחדל lastUpdate=24h על new-properties (855→158, 9→2 עמ׳),
//    ומחזיר אותו לכתובת גם אחרי מחיקה ידנית (אין חיפוש שמור למחוק). מנטרלים אותו כדי
//    לתפוס את כל המלאי — הכרחי לזיהוי 'ירד מפרסום' (מבט 24ש' לא מבחין בין ירד לבין ישן).
//    טהור: מסיר lastUpdate ומאפס def_skip=0. פועל רק על new-properties. אידמפוטנטי.
function normalizeScanHash(h){
  h=String(h||'');
  if(h.indexOf('new-properties')===-1) return h;      // רק דף השוק הפרטי
  h=h.replace(/;lastUpdate=[^;]*/gi,'');               // הסר פילטר 24 שעות
  if(/;def_skip=\d+/i.test(h)) h=h.replace(/;def_skip=\d+/i,';def_skip=0');
  return h;
}
var PAGER_BACK_KEY='yad2_pager_back_v1';
var PAGER_KEY='yad2_pager_v1';   // זוכרים איזה חץ הוא "הבא" אחרי שהוכח
function lastTableSig(){
  for(var i=LISTINGS.length-1;i>=0;i--){
    if(String(LISTINGS[i].url).indexOf('/api/v1/property/table')>-1)return LISTINGS[i].url+'#'+LISTINGS[i].t;
  }
  return '';
}
// "עמוד X מתוך Y" — ממנו לומדים את המצב ואיפה הפגינציה יושבת
// ⚠️ יד2 מרנדר את מספר העמוד הנוכחי כשדה קלט — ולערך של input אין טקסט ב-DOM.
// לכן הטקסט שנראה בדף הוא "עמוד ‹ריק› מתוך 9", והמספר נשלף בנפרד (v7.7).
var PAGE_RE=/עמוד\s*(\d*)\s*מתוך\s*(\d+)/;
// המספר הנוכחי: קודם שדה קלט/בחירה, אחר כך צאצא שכל תוכנו מספר
function curFromEl(el){
  try{
    var ins=el.querySelectorAll?el.querySelectorAll('input,select'):[];
    for(var i=0;i<ins.length;i++){ var v=String(ins[i].value||'').trim(); if(/^\d+$/.test(v))return parseInt(v,10); }
    var kids=el.querySelectorAll?el.querySelectorAll('*'):[];
    for(var j=0;j<kids.length;j++){ var t=ownText(kids[j]); if(/^\d+$/.test(t))return parseInt(t,10); }
  }catch(e){}
  return 0;
}
// מה יש בתוך המחוון, כשהמספר לא נקרא — נוסע אליי בסימן-החיים
function pagerInside(el){
  try{
    var out=[], kids=el.querySelectorAll?el.querySelectorAll('*'):[];
    for(var i=0;i<kids.length && out.length<6;i++){
      var k=kids[i], tag=String(k.tagName||'?').toLowerCase();
      var val=(tag==='input'||tag==='select')?('='+String(k.value||'').slice(0,6)):'';
      var t=ownText(k).slice(0,8);
      out.push(tag+val+(t?(':'+t):''));
    }
    return out.join(',');
  }catch(e){ return '?'; }
}
// הטקסט הישיר של אלמנט (בלי צאצאים) — "עמוד 1 מתוך 9" יושב לפעמים כטקסט חופשי
// בתוך מכל שיש בו גם את החצים, ואז תנאי "עד 2 צאצאים" פסל אותו (v7.5).
function ownText(el){
  var t='';
  try{ for(var i=0;i<el.childNodes.length;i++){ var n=el.childNodes[i]; if(n.nodeType===3)t+=n.nodeValue; } }catch(e){}
  return t.trim();
}
function mkInfo(m, el){
  var cur = m[1] ? parseInt(m[1],10) : curFromEl(el);        // ריק בטקסט → מהשדה
  return {cur:cur, total:parseInt(m[2],10), el:el, curKnown:!!cur};
}
function pageInfo(){
  try{
    var els=document.querySelectorAll('div,span,p,li,button,nav,section,a');
    var best=null, bestLen=1e9;
    for(var i=0;i<els.length;i++){
      var el=els[i];
      var m=PAGE_RE.exec(ownText(el));                       // 1. טקסט ישיר — הכי מדויק
      if(m)return mkInfo(m,el);
      var tc=(el.textContent||'').trim();                    // 2. אחרת: ההתאמה הקטנה ביותר
      if(tc.length<bestLen){ var m2=PAGE_RE.exec(tc); if(m2){ best=mkInfo(m2,el); bestLen=tc.length; } }
    }
    if(best)return best;
  }catch(e){}
  return null;
}
// מה בכל זאת יש בדף? נוסע אליי בסימן-החיים כשהמחוון לא נמצא — במקום עוד סבב ניחושים.
function pagerHint(){
  try{
    var hits=[], els=document.querySelectorAll('div,span,p,li,button,nav,a');
    for(var i=0;i<els.length && hits.length<3;i++){
      var t=ownText(els[i]);
      if(t && t.length<40 && (t.indexOf('עמוד')>-1 || t.indexOf('מתוך')>-1)) hits.push(t);
    }
    var path=''; try{path=(location.pathname||'')+String(location.search||'').slice(0,40);}catch(e){}
    var body=''; try{body=(document.body.innerText||'').indexOf('מתוך')>-1?'"מתוך" קיים בדף':'"מתוך" לא בדף';}catch(e){}
    return 'נתיב '+path+' · '+body+(hits.length?(' · '+hits.join(' | ')):' · אין טקסט "עמוד"');
  }catch(e){ return 'רמז נכשל'; }
}
// מועמדים לחץ "הבא": אלמנטים לחיצים קטנים סביב טקסט הפגינציה
function pagerButtons(info){
  var out=[],node=info.el;
  for(var up=0;up<3&&node;up++){
    node=node.parentElement||node.parentNode;
    if(!node||!node.querySelectorAll)continue;
    var cands=node.querySelectorAll('button,[role="button"],a');
    for(var i=0;i<cands.length;i++){
      var c=cands[i];
      if(c===info.el)continue;
      if(c.offsetParent===null)continue;
      if((c.textContent||'').trim().length>3)continue;   // חצים בלבד
      if(out.indexOf(c)===-1)out.push(c);
    }
    if(out.length)break;
  }
  return out;
}
// עובר עמוד-עמוד דרך הממשק ומצרף הכול. done(rows, full) · rows=null → אין פגינציה, לגיבוי
// 🐞 סריקה שמתחילה בעמוד האחרון "מסיימת" מיד עם עמוד אחד — ומדווחת כיסוי מלא (תוקן ב-v7.3).
// הסריקה הקודמת משאירה את הטאב על העמוד האחרון, ולכן חייבים לחזור לעמוד 1 לפני שמתחילים.
function uiRewindToFirst(done, deadline){
  done=once(done);
  var tries=0;
  var backIdx=null; try{backIdx=JSON.parse(localStorage.getItem(PAGER_BACK_KEY)||'null');}catch(e){}
  (function back(){
    var cur=pageInfo();
    if(!cur){ done(false); return; }
    if(cur.cur<=1){ done(true); return; }
    if(++tries>UI_PAGES_MAX+2 || Date.now()>deadline){ done(false); return; }
    var btns=pagerButtons(cur);
    if(!btns.length){ done(false); return; }
    var order=[]; if(backIdx!=null&&btns[backIdx])order.push(backIdx);
    var fwd=null; try{fwd=JSON.parse(localStorage.getItem(PAGER_KEY)||'null');}catch(e){}
    for(var i=0;i<btns.length;i++)if(order.indexOf(i)===-1&&i!==fwd)order.push(i);
    if(fwd!=null&&btns[fwd]&&order.indexOf(fwd)===-1)order.push(fwd);
    var oi=0, attemptId=0;
    (function tryBtn(){
      if(oi>=order.length){ done(false); return; }
      var idx=order[oi++], myAttempt=++attemptId;
      var pi0=pageInfo(), pageBefore=pi0?pi0.cur:cur.cur;
      try{btns[idx].click();}catch(e){ tryBtn(); return; }
      var waited=0;
      (function wait(){
        if(myAttempt!==attemptId) return;     // מועמד חדש כבר נוסה — לא מזכים את החץ הלא נכון
        var pi=pageInfo();
        if(pi && pi.cur<pageBefore){                                   // זה חץ ה"אחורה"
          backIdx=idx;
          try{localStorage.setItem(PAGER_BACK_KEY,String(idx));}catch(e){}
          setTimeout(back, 600+Math.random()*600);                     // קצב אנושי
          return;
        }
        waited+=800;
        if(waited>=UI_PAGE_WAIT_MS){ tryBtn(); return; }
        setTimeout(wait,800);
      })();
    })();
  })();
}
// pgDiag — למה הפגינציה נעצרה. נוסע לפאנל ולסימן-החיים כדי שנדע מרחוק בלי גישה ל-DOM.
var pgDiag='';
// שתי פגינציות במקביל (סריקה מתוזמנת שכבר רצה + שמירה ידנית) לוחצות על אותם חצים,
// "לומדות" חצים הפוכים וגונבות זו לזו עמודים. רק אחת רצה בכל רגע (v7.3).
var uiPagingBusy=false;
function uiPaginateAll(onProg, done){
  if(uiPagingBusy){ if(done)done(null,false); return; }
  uiPagingBusy=true;
  var _d=once(done||function(){});
  done=function(rows,full){ uiPagingBusy=false; _d(rows,full); };
  pgDiag='';
  // v13.4: נטרל את פילטר lastUpdate=24h לפני שמתחילים — כך יד2 טוען את המבט המלא (9 עמ׳)
  var hashNorm=false;
  try{ var _h0=location.hash, _h1=normalizeScanHash(_h0); if(_h1!==_h0){ location.hash=_h1; hashNorm=true; } }catch(e){}
  // מה לעשות אחרי שהמחוון יציב: מזהה טעינה מלאה/חלקית, מרענן בעת הצורך, וצועד.
  function proceed(settled){
    var src=srcKey(), good=pagerGoodGet(src);
    if(settled.total>=good){ pagerGoodSet(src, settled.total); pagerReloadClear(); }        // טעינה מלאה
    else if(pagerLooksShort(settled.total, good)){                                            // v13.3: טעינה חלקית
      var dec=pagerReloadDecide(pagerReloadGet(), Date.now());
      if(dec.reload){
        pagerReloadSet(dec);
        pgDiag='טעינה חלקית ('+settled.total+'/'+good+' עמ׳) — מרענן ('+dec.n+'/'+PAGER_RELOAD_MAX+')';
        try{postHB('reload');}catch(e){}
        scanStart=0; paused=false;
        setTimeout(function(){try{location.reload();}catch(e){}},1200);   // רענון → סריקה חדשה
        done(null,false); return;
      }
      pagerGoodSet(src, settled.total); pagerReloadClear();               // מיצינו רענונים — מקבלים את המציאות
      if(onProg)onProg(settled.cur, settled.total, 0);
      uiWalkPages(settled, onProg, done, true);                           // חלקי → לא לסמן "ירד מפרסום"
      return;
    }
    if(onProg)onProg(settled.cur, settled.total, 0);
    uiWalkPages(settled, onProg, done);
  }
  // 🐞 הסריקה מתחילה עם טעינת הדף, כשהטבלה של יד2 עוד לא נבנתה — ואז "אין מחוון עמודים"
  //    והסריקה נופלת לתקרת ה-100. מחכים שהמחוון יופיע לפני שמתייאשים (v7.4).
  var waited=0;
  (function findPager(){
    var info=pageInfo();
    if(!info){
      waited+=1000;
      if(waited<UI_PAGER_WAIT_MS){ setTimeout(findPager,1000); return; }
      pgDiag='אין מחוון עמודים ('+Math.round(UI_PAGER_WAIT_MS/1000)+'ש׳) · '+pagerHint();
      done(null,false); return;
    }
    if(!info.total||info.total<2){ pgDiag='עמוד אחד'; done(null,false); return; }
    if(!info.curKnown){ pgDiag='המחוון נמצא (מתוך '+info.total+') אך מספר העמוד לא נקרא · '+pagerInside(info.el); done(null,false); return; }
    // v13.7: ההמתנה לייצוב (async) נחוצה רק כשיד2 עומד לגדול — כלומר נוטרל lastUpdate,
    //   או שה-total נראה חלקי מול מה שכבר ראינו. אחרת צועדים מיד (סינכרוני, כמו לפני v13.2).
    if(hashNorm || pagerLooksShort(info.total, pagerGoodGet(srcKey()))) settlePager(info, proceed);
    else proceed(info);
  })();
}
// הצעידה עצמה: מעמוד 1 עד האחרון, אוספת לפי orderId
function uiWalkPages(info, onProg, done, forcePartial){
  var acc={}, pages=0, t0=Date.now(), partial=!!forcePartial, startedAt=info.cur, pgPrefix='', stepId=0;
  if(forcePartial)pgPrefix='טעינה חלקית · ';
  var learned=null; try{learned=JSON.parse(localStorage.getItem(PAGER_KEY)||'null');}catch(e){}
  function absorb(){
    harvestApiRows().forEach(function(r){ var k=r._orderId||r.link||r.address; if(k&&!acc[k])acc[k]=r; });
  }
  function rows(){ return Object.keys(acc).map(function(k){return acc[k];}); }
  // חוזרים לתחילת הרשימה. אם לא הצלחנו — הסריקה חלקית, ואסור שתדווח כיסוי מלא
  // (דיווח-שווא הוא מה שסימן 796 נכסים פעילים כמועמדים ל"ירד מפרסום").
  uiRewindToFirst(function(rewound){
    var at=pageInfo();
    if(!rewound && at && at.cur>1){ partial=true; pgPrefix='לא הצלחתי לחזור לעמוד 1 (התחלתי ב-'+startedAt+') · '; }
    absorb();
    nextPage();
  }, t0+UI_TOTAL_MS);
  function nextPage(){
    var myStep=++stepId;
    var cur=pageInfo();
    if(!cur){ pgDiag=pgPrefix+'המחוון נעלם בעמוד '+pages; done(rows(), false); return; }
    if(onProg)onProg(cur.cur, cur.total, rows().length);
    var atEnd = cur.cur>=cur.total;
    if(atEnd || ++pages>UI_PAGES_MAX || Date.now()-t0>UI_TOTAL_MS){
      var mins=((Date.now()-t0)/60000).toFixed(1);
      pgDiag = pgPrefix + (atEnd ? ('עמודים 1-'+cur.total+' ב-'+mins+' דק׳'+(partial?' (חלקי)':''))
                                 : ('נעצר בעמוד '+cur.cur+'/'+cur.total+' אחרי '+mins+' דק׳ (תקרת זמן)'));
      done(rows(), atEnd && !partial);   // full=true רק אם כיסינו מעמוד 1 עד האחרון
      return;
    }
    var btns=pagerButtons(cur);
    if(!btns.length){ pgDiag=pgPrefix+'אין חצים ליד המחוון (עמוד '+cur.cur+'/'+cur.total+')'; done(rows(), false); return; }
    // סדר הניסיון: החץ שנלמד קודם, אחריו השאר, וחץ ה"אחורה" הידוע — אחרון.
    // בלי זה הצעידה קדימה לוחצת "אחורה" בכל עמוד ומתקוטטת עם עצמה (נתפס ב-v7.3).
    var back=null; try{back=JSON.parse(localStorage.getItem(PAGER_BACK_KEY)||'null');}catch(e){}
    var order=[]; if(learned!=null&&btns[learned])order.push(learned);
    for(var i=0;i<btns.length;i++)if(order.indexOf(i)===-1&&i!==back)order.push(i);
    if(back!=null&&btns[back]&&order.indexOf(back)===-1)order.push(back);
    var oi=0, attemptId=0;
    (function tryBtn(){
      if(myStep!==stepId) return;
      if(oi>=order.length){ pgDiag=pgPrefix+'החץ לא הזיז את העמוד '+cur.cur+'/'+cur.total+' ('+btns.length+' מועמדים)'; done(rows(), false); return; }
      var idx=order[oi++], myAttempt=++attemptId;
      // ⚠️ קוראים את המצב מחדש לפני כל מועמד: מועמד קודם עלול היה להזיז אחורה,
      // ואז השוואה מול מספר מיושן פוסלת גם את החץ הנכון (v7.3).
      var pi0=pageInfo(), pageBefore=pi0?pi0.cur:cur.cur, sigBefore=lastTableSig();
      try{btns[idx].click();}catch(e){ tryBtn(); return; }
      var waited=0;
      (function wait(){
        if(myStep!==stepId || myAttempt!==attemptId) return;  // צעד/מועמד חדש — הלולאה הזו מיושנת
        var pi=pageInfo();
        if(pi && pi.cur>pageBefore && lastTableSig()!==sigBefore){
          learned=idx;                                                   // גם בתוך הריצה, לא רק לפעם הבאה
          try{localStorage.setItem(PAGER_KEY,String(idx));}catch(e){}   // זה החץ הנכון
          absorb();
          setTimeout(nextPage, 900+Math.random()*900);                  // קצב אנושי בין עמודים
          return;
        }
        waited+=800;
        if(waited>=UI_PAGE_WAIT_MS){ tryBtn(); return; }
        setTimeout(wait,800);
      })();
    })();
  }
}
// משיכה אקטיבית של כל עמודי רשימת הנכסים (הפילטר הנוכחי) — לא מסתמך על תפיסה פסיבית.
// done(rows, full) — full=true אם נסרקו כל העמודים בהצלחה (לצורך זיהוי "ירד מפרסום").
function activeFetchAllPages(fetchFn, onProg, done){
  var tpl=latestApiTemplate();
  if(!tpl){ done(harvestApiRows(), false); return; }
  var skip=0, pages=0, ok=true, tries=0;
  (function next(){
    var url = tpl.indexOf('$skip=')>-1 ? tpl.replace(/\$skip=\d+/,'$skip='+skip)
                                       : tpl + (tpl.indexOf('?')>-1?'&':'?') + '$skip='+skip;
    fetchFn(url).then(function(txt){
      tries=0;
      tap(url,txt);
      var items=null; try{items=extractItems(JSON.parse(txt));}catch(e){}
      var n=items?items.length:0; pages++;
      if(onProg)onProg(pages,n);
      // קצב אנושי בין עמודים (1.2-2.6ש') — הקצב המהיר הקודם הוא מה שגרם ליד2 לחסום מעמוד 2
      if(n>=100 && skip<3000){ skip+=100; setTimeout(next, 1200+Math.random()*1400); }
      else { done(harvestApiRows(), ok); }
    }).catch(function(){
      // עמוד שנכשל (חסימה/רשת) — עד 2 נסיונות נוספים בהמתנה ארוכה, במקום לעצור על 100 מודעות
      if(tries<2){ tries++; setTimeout(next, 4000+tries*3000+Math.random()*2000); return; }
      ok=false; done(harvestApiRows(), false);
    });
  })();
}
// מחלץ מערך פריטים מתוך תשובת JSON כלשהי (מחפש מערך עם orderId/action_title)
function extractItems(j){
  var items=null;
  (function walk(o,d){if(!o||typeof o!=='object'||d>4)return;if(Array.isArray(o)&&o.length&&o[0]&&typeof o[0]==='object'&&('orderId'in o[0]||'action_title'in o[0])){if(!items||o.length>items.length)items=o;return;}if(!Array.isArray(o))for(var k in o)walk(o[k],d+1);else for(var x=0;x<Math.min(o.length,2);x++)walk(o[x],d+1);})(j,0);
  return items;
}
// ה-token של מודעה מגיע מ-office/{משרד}/ads/{orderId} — נשלח כשלוחצים על מודעה.
// אוספים אותם מ-NET (בלי בקשות משלנו) וממפים orderId → token.
function harvestTokens(net){
  var map={};
  (net||adsArr()).forEach(function(rec){
    var m=String(rec.url).match(/\/office\/\d+\/ads\/(\d+)/);
    if(!m)return;
    var tm=rec.text.match(/"(?:yad2_ad_token|Token|token)"\s*:\s*"([A-Za-z0-9]{5,14})"/);
    if(tm)map[m[1]]=tm[1];
  });
  return map;
}
// קישור ציבורי בפורמט של כפתור השיתוף של יד2: /realestate/item/{token} — בלי אזור, עובד לכל עיר
function cityArea(city){ return String(city||'').trim() ? 'ok' : ''; } // נשמר לתאימות; כל עיר תקפה
function itemLink(orderId,token,city){
  return token ? ('https://www.yad2.co.il/realestate/item/'+token) : '';
}
// אוסף נכסים מכל תשובות ה-API שכבר נתפסו (בזמן שהמשתמש מדפדף) — מאומת, לא נחסם
function harvestApiRows(net){
  var src=net||LISTINGS;
  var tokens=harvestTokens(net&&src), phones=harvestPhones(net&&src), cache=tokCache();
  var byId={};
  src.forEach(function(rec){
    if(String(rec.url).indexOf('/api/v1/property/table')<0)return;
    var j; try{j=JSON.parse(rec.text);}catch(e){return;}
    var items=extractItems(j); if(!items)return;
    items.forEach(function(it){
      var k=it.orderId||it.id||(it.city+it.address+it.homeNum);
      var row=mapApiRow(it);
      row._orderId=it.orderId; row._city=it.city; // פנימי — לשליפת token והתאמה
      var tok=tokens[it.orderId]||(cache[it.orderId]&&cache[it.orderId].t);
      if(tok) row.link=itemLink(it.orderId,tok,it.city); // קישור ישיר אמיתי
      var ph=phones[it.orderId]||(cache[it.orderId]&&cache[it.orderId].p);
      if(!hasRealPhone(row.phone) && ph) row.phone=ph; // טלפון אמין לפי orderId
      if(!row.description && cache[it.orderId] && cache[it.orderId].d) row.description=cache[it.orderId].d; // תיאור מתשובת המודעה
      byId[k]=row;
    });
  });
  return Object.keys(byId).map(function(k){return byId[k];});
}

// ===== שליפת token+טלפון עדינה מ-office/{משרד}/ads/{orderId} (בחירת אייל: כל המודעות) =====
var OFFICE_DEFAULT='5628636';
// v13.16: המשרד של הפרופיל הפעיל — לא ברירת המחדל. ראה officeIdSeen.
function officeId(){ return officeIdSeen()||OFFICE_DEFAULT; }
function tokCache(){try{return JSON.parse(localStorage.getItem('yad2_tokens_v1')||'{}');}catch(e){return {};}}
function tokCacheSave(c){try{localStorage.setItem('yad2_tokens_v1',JSON.stringify(c));}catch(e){}}
// פענוח מחרוזת JSON גולמית (\n, \", \/, \uXXXX) לטקסט קריא
function jsonUnesc(s){ try{ return JSON.parse('"'+String(s)+'"'); }catch(e){ return String(s).replace(/\\n/g,' ').replace(/\\"/g,'"').replace(/\\\//g,'/').replace(/\\t/g,' ').replace(/\\r/g,' ').trim(); } }
// פוסל ערך שאינו תיאור אמיתי: HTML / קונפיג / בלי עברית
// 🧹 v8.5 — התיאור שיד2 מחזיר הוא בלוק אחד משולש (אייל, 25/08):
//   [תקציר SEO: "שם מוכר ... נכס למכירה מסוג ... בכתובת ..."] + "תאור לקוח" + [התיאור האמיתי]
//   + [פרסומת המשרד: "ר/מקס family שמה לה למטרה ... פילוסופיית החברה ..."]
// שמרנו את כולו כי בחרנו את המחרוזת הארוכה ביותר. כאן חותכים לתיאור הנכס בלבד.
var DESC_OFFICE_RE=/ר\/?מקס|re\/?max|שמה לה למטרה|פילוסופיית החברה|יועצי הנדל|לתמוך ולסייע|להוביל את שוק|מעורבות ותרומה לקהילה|סוכנות\s+re/i;
function cleanAdDesc(t){
  var s=String(t||'').replace(/\s+/g,' ').trim();
  if(!s)return '';
  var m=s.match(/תי?אור\s+לקוח\s*[:\-]?\s*/);   // מכאן מתחיל התיאור שהסוכן כתב
  if(m)s=s.slice(m.index+m[0].length);
  var cut=s.search(DESC_OFFICE_RE);
  if(cut===0)return '';                              // הכל פרסומת משרד
  if(cut>0)s=s.slice(0,cut);
  if(/^שם מוכר/.test(s))return '';                   // נשאר רק תקציר ה-SEO — עדיף ריק מזבל
  s=s.replace(/[\s,;·\-]+$/,'').trim();
  return s.length>=12?s:'';                          // שבר קצר מדי אינו תיאור
}
function looksJunk(v){v=String(v||'');return /data-showcond|HomeTypeID|dependencyProp|<[a-zA-Z]/.test(v)||/^\s*[\[{]/.test(v)||!/[֐-׿]/.test(v);}
// תיאור מתשובת המודעה (office/ads): "Remark" מאומת → גיבויים → המחרוזת העברית הארוכה. תמיד פוסל HTML/קונפיג.
function adDesc(text){
  var s=String(text);
  var rm=s.match(/"Remark"\s*:\s*"((?:[^"\\]|\\.){2,4000})"/); // השדה המאומת
  if(rm){var v=jsonUnesc(rm[1]).trim();if(v&&!looksJunk(v))return v;}
  var m=s.match(/"(?:info_text|description|search_text|text_information|additionalInfo_txt|freeText|adDescription|about|remarks)"\s*:\s*"((?:[^"\\]|\\.){2,4000})"/); // גיבוי (בלי body/content שמכילים HTML)
  if(m){var v2=jsonUnesc(m[1]).trim();if(v2&&!looksJunk(v2))return v2;}
  var re=/"((?:[^"\\]|\\.){40,4000})"/g, mm, best='';
  while((mm=re.exec(s))){ var v3=jsonUnesc(mm[1]); if(!looksJunk(v3) && v3.length>best.length) best=v3; }
  return cleanAdDesc(best);
}
function parseAd(text){
  var t=(String(text).match(/"(?:yad2_ad_token|Token|token)"\s*:\s*"([A-Za-z0-9]{5,14})"/)||[])[1]||'';
  var pm=String(text).match(/"(?:owner_phone|phone1|phone)"\s*:\s*"([\d\-+ ]{7,})"/);
  var p=(pm&&pm[1].replace(/\D/g,'').length>=7)?pm[1].trim():'';
  return {t:t,p:p,d:adDesc(text)};
}
// צריך שליפה אם: אין token, או שיש token אבל התיאור עוד לא נוסה (dt) — כדי להשלים תיאור לרשומות ישנות ב-cache
function needTokens(rows){
  var cache=tokCache(),out=[],seen={};
  (rows||[]).forEach(function(r){
    var oid=r._orderId; if(!oid||seen[oid])return; seen[oid]=1;
    if(cache[oid]&&cache[oid].t&&cache[oid].dt)return;  // כבר ב-cache עם תיאור שנוסה
    // מודעה בלי קישור כלל קודמת למי שחסר לה רק תיאור: קישור הוא הזהות שהאפליקציה
    // מתבססת עליה, ותיאור הוא העשרה. בלי זה מלאי חדש נדחק לסוף התור (v10.0).
    out.push({orderId:oid,city:r._city,pri:(r.link?1:0)});
  });
  out.sort(function(a,b){return a.pri-b.pri;});
  return out;
}
// שליפה סדרתית עדינה (fetchFn מוזרק לבדיקות). onProg(i,total,ok). done(cache,ok)
function fetchTokens(list, fetchFn, onProg, done){
  var oid=officeId(), cache=tokCache(), i=0, ok=0;
  (function next(){
    if(i>=list.length){tokCacheSave(cache);done(cache,ok);return;}
    var item=list[i++];
    if(cache[item.orderId]&&cache[item.orderId].t&&cache[item.orderId].dt){onProg(i,list.length,ok);setTimeout(next,0);return;} // כבר ב-cache עם תיאור
    fetchFn('https://plus-api.yad2.co.il/office/'+oid+'/ads/'+item.orderId)
      .then(function(txt){var a=parseAd(txt);if(a.t){a.dt=1;cache[item.orderId]=a;ok++;tokCacheSave(cache);}onProg(i,list.length,ok);setTimeout(next,900+Math.random()*1600);})
      .catch(function(){onProg(i,list.length,ok);setTimeout(next,1200);});
  })();
}
// טלפונים אמינים מ-office/{משרד}/ads/{orderId} (התשובה מכילה owner_phone) — לפי orderId, בלי תלות בכתובת
function harvestPhones(net){
  var map={};
  (net||adsArr()).forEach(function(rec){
    var m=String(rec.url).match(/\/office\/\d+\/ads\/(\d+)/);
    if(!m)return;
    var pm=rec.text.match(/"(?:owner_phone|phone1|phone)"\s*:\s*"([\d\-+ ]{7,})"/);
    if(pm){var d=pm[1].replace(/\D/g,'');if(d.length>=7)map[m[1]]=pm[1].trim();}
  });
  return map;
}
// מיזוג טלפונים שנחשפו במסך (DOM) → נכסי-API. התאמה חסינה: כתובת מדויקת, ואם לא — הכלה של טוקנים (רחוב+מספר ⊆ כתובת מלאה)
function normTokens(a){return String(a||'').trim().split(/[\s,]+/).filter(Boolean).sort();}
function hasRealPhone(x){return String(x||'').replace(/\D/g,'').length>=7;}
function mergeDomPhones(apiRows,domRows){
  var dom=[],exact={};
  (domRows||[]).forEach(function(d){
    if(!hasRealPhone(d.phone))return;
    var t=normTokens(d.address); if(!t.length)return;
    dom.push({toks:t,phone:d.phone}); exact[t.join(' ')]=d.phone;
  });
  (apiRows||[]).forEach(function(r){
    if(hasRealPhone(r.phone))return;
    var toks=normTokens(r.address), key=toks.join(' ');
    if(exact[key]){r.phone=exact[key];return;}
    for(var i=0;i<dom.length;i++){
      var d=dom[i], small=d.toks.length<=toks.length?d.toks:toks, big=d.toks.length<=toks.length?toks:d.toks;
      if(small.length>=2 && small.every(function(t){return big.indexOf(t)>-1;})){r.phone=d.phone;break;}
    }
  });
  return apiRows;
}
// אבחון מבנה הטבלה — כותרות + דגימת שורות (כדי לראות איפה הטלפון החשוף והכתובת יושבים)
function domDump(){
  var f=findHeaders();
  var out={headersFound:!!f};
  if(f){
    out.kind=f.kind; out.headers=f.headers;
    var fd=findDataRows(f.headers.length);
    out.rowCount=fd.rows.length;
    out.sampleRows=Array.prototype.slice.call(fd.rows,0,4).map(function(row){
      var cells=row.querySelectorAll(fd.cellSel);
      return Array.prototype.map.call(cells,function(c){return String(c.textContent||'').trim().slice(0,28);});
    });
  }else{
    out.anyHeaders=Array.prototype.slice.call(document.querySelectorAll('th,[role="columnheader"]')).slice(0,25).map(function(h){return String(h.textContent||'').trim();});
  }
  try{ out.extractRowsCount=extractRows().length; out.extractSample=extractRows().slice(0,3); }catch(e){ out.extractError=String(e); }
  return out;
}
// צייד token-ים: מחפש שדות token קצרים (קישור ציבורי) בכל תשובה שנתפסה
function findTokens(net){
  var out=[];
  (net||[]).forEach(function(rec){
    var re=/"([A-Za-z0-9_]*[Tt]oken[A-Za-z0-9_]*)"\s*:\s*"([A-Za-z0-9]{5,12})"/g,m;
    while((m=re.exec(rec.text))&&out.length<20){out.push({url:String(rec.url).slice(0,140),field:m[1],token:m[2]});}
  });
  return out;
}
// מחפש קישורי מודעה קנוניים (/realestate/item/<area>/<token>) בכל תשובה שנתפסה
function findItemUrls(net){
  var out=[],seen={};
  (net||[]).forEach(function(rec){
    var re=/\/realestate\/item\/([a-z0-9-]+)\/([A-Za-z0-9]{5,14})/g,m;
    while((m=re.exec(rec.text))){var k=m[1]+'/'+m[2];if(!seen[k]){seen[k]=1;out.push({area:m[1],token:m[2],full:m[0]});}}
  });
  return out.slice(0,15);
}
// dump מלא של הפריט הראשון ברשימה — כדי לראות אם ה-token/area מוסתר בשדה כלשהו
function firstItemDump(net){
  for(var i=(net||[]).length-1;i>=0;i--){
    if(net[i].url.indexOf('/api/v1/property/table')<0)continue;
    try{var j=JSON.parse(net[i].text);var items=extractItems(j);if(items&&items[0])return items[0];}catch(e){}
  }
  return null;
}
// תשובות "פרטי מודעה" (אובייקט בודד עם orderId/id) — לא רשימות
function findDetails(net){
  var out=[];
  (net||[]).forEach(function(rec){
    if(rec.text.length>60000)return;
    if(!/"orderId"|"orderId2"/.test(rec.text))return;
    try{var j=JSON.parse(rec.text);}catch(e){return;}
    var hasList=false;
    (function walk(o,d){if(!o||typeof o!=='object'||d>5)return;if(Array.isArray(o)&&o.length>=5&&o[0]&&typeof o[0]==='object'){hasList=true;return;}if(!Array.isArray(o))for(var k in o)walk(o[k],d+1);})(j,0);
    if(!hasList)out.push({url:String(rec.url).slice(0,140),body:rec.text.slice(0,2500)});
  });
  return out.slice(-4);
}
try{window.__ysScore=scoreListingCandidates;window.__ysNet=NET;window.__ysMapApi=mapApiRow;window.__ysPickDesc=pickDesc;window.__ysApiUrls=buildApiUrls;window.__ysTokens=findTokens;window.__ysDetails=findDetails;window.__ysHarvest=harvestApiRows;window.__ysMergePhones=mergeDomPhones;window.__ysItemUrls=findItemUrls;window.__ysFirstItem=firstItemDump;window.__ysHarvestTokens=harvestTokens;window.__ysCityArea=cityArea;window.__ysHarvestPhones=harvestPhones;window.__ysMergePhones=mergeDomPhones;window.__ysParseAd=parseAd;window.__ysAdDesc=adDesc;window.__ysCleanAdDesc=cleanAdDesc;window.__ysDescHunt=descHunt;window.__ysNeedTokens=needTokens;window.__ysFetchTokens=fetchTokens;window.__ysTokCache=tokCache;window.__ysActiveFetch=activeFetchAllPages;window.__ysLatestTpl=latestApiTemplate;window.__ysPagerSettle=pagerSettleStep;window.__ysPagerShort=pagerLooksShort;window.__ysPagerReload=pagerReloadDecide;window.__ysNormHash=normalizeScanHash;}catch(e){} // לדיבוג/בדיקות
// ציד תיאור: כל צמד "שדה":"טקסט עברי ארוך" בכל תשובה שנתפסה — חושף איפה יושב התיאור ובאיזה endpoint
function descHunt(net){
  var out=[],seen={};
  (net||NET).forEach(function(rec){
    var re=/"([A-Za-z0-9_]{2,40})"\s*:\s*"((?:[^"\\]|\\.){45,})"/g,m;
    while((m=re.exec(rec.text))){
      if(/[֐-׿]/.test(m[2])){
        var key=String(rec.url).slice(0,80)+'|'+m[1];
        if(!seen[key]){seen[key]=1;out.push({url:String(rec.url).slice(0,140),field:m[1],sample:m[2].slice(0,140)});}
        if(out.length>=12)return;
      }
    }
  });
  return out.slice(0,12);
}
// דגימת גוף מלא של תשובות office/ads (שם עשוי לשבת התיאור)
function adSampleBodies(net){
  var out=[];
  (net||NET).forEach(function(rec){ if(/\/office\/\d+\/ads\/\d+/.test(String(rec.url))) out.push({url:String(rec.url).slice(0,120),len:rec.text.length,body:rec.text.slice(0,3000)}); });
  return out.slice(-2);
}
// v13.14 · רשימת כל בקשות הרשת שנתפסו — לאיתור ה-endpoint שמגיש את חיפה (שאין לו /property/table).
// v13.32 · ציד קריאת ההחלפה: (א) כל הבקשות הלא-GET האחרונות + GET עם office/user/profile בכתובת,
// (ב) גופי התשובות של קריאות החשבון/המשרד (מי המשרד הנבחר ואיפה זה נשמר), (ג) localStorage/sessionStorage/cookies
function recentRequests(){
  return (REQS||[]).filter(function(r){ return r.m!=='GET' || /office|user|profile|broker|login|switch|select|token|auth/i.test(r.url); })
    .slice(-30).map(function(r){ return {t:new Date(r.t).toLocaleTimeString('he-IL'),m:r.m,url:r.url.replace(/^https?:\/\//,''),body:r.body,hdr:r.hdr,ck:r.ck}; });
}
function switchHunt(){
  var out=[];
  (NET||[]).forEach(function(rec){
    var u=String(rec.url||'');
    if(/user\/ping|gw\.yad2\.co\.il\/office\/?(\?|$)|office-broker|office\/packages|account-manager|switch|select-office|profile|login|token/i.test(u))
      out.push({url:u.replace(/^https?:\/\//,'').slice(0,160),text:String(rec.text||'').slice(0,2500)});
  });
  return out.slice(-8);
}
// v14.8: הדוח לא מעתיק טוקנים — JWT (גישה/רענון) ועוגיות הכניסה מוסתרים (29/10: הדוח הודבק בצ'אט עם טוקן פעיל).
function ysRedact(txt){
  txt=String(txt||'').replace(/eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}/g,'[JWT מוסתר]');
  txt=txt.replace(/(\\?"k\\?"\s*:\s*\\?"(?:mipo_token|mipo_phone_token|[^"\\]*(?:token|session|auth)[^"\\]*)\\?"\s*,\s*\\?"v\\?"\s*:\s*\\?")[^"\\]*/gi,'$1[מוסתר]');
  return txt;
}
function storageDump(){
  var out={local:[],session:[],cookies:[]};
  try{ for(var i=0;i<localStorage.length;i++){ var k=localStorage.key(i); if(/^(gm_|yad2_|ys)/.test(k))continue; var v=String(localStorage.getItem(k)||''); out.local.push({k:k,len:v.length,v:v.slice(0,200)}); } }catch(e){}
  try{ for(var j=0;j<sessionStorage.length;j++){ var k2=sessionStorage.key(j); var v2=String(sessionStorage.getItem(k2)||''); out.session.push({k:k2,len:v2.length,v:v2.slice(0,200)}); } }catch(e){}
  try{ out.cookies=String(document.cookie||'').split(';').map(function(c){ c=c.trim(); var i2=c.indexOf('='); return {k:c.slice(0,i2),v:c.slice(i2+1,i2+81),len:c.length-i2-1}; }).filter(function(c){return c.k;}); }catch(e){}
  return out;
}
function netUrlList(){
  var seen={}, out=[];
  (NET||[]).forEach(function(rec){
    var u=String(rec.url||''); if(!u)return;
    if(/\.(png|jpe?g|gif|webp|svg|css|woff2?|ttf|ico|mp4)(\?|$)/i.test(u))return;   // דלג על נכסים סטטיים
    var short=u.replace(/^https?:\/\//,'').slice(0,150);
    if(seen[short])return; seen[short]=1;
    var txt=String(rec.text||''), isJson=false, hasArr=false, hasTok=false;
    try{ var j=JSON.parse(txt); isJson=true; var s=txt.slice(0,20000); hasArr=/\[\s*{/.test(s); hasTok=/"[a-z_]*token[a-z_]*"\s*:\s*"[A-Za-z0-9]{5,14}"/i.test(s); }catch(e){}
    out.push({url:short, bytes:txt.length, json:isJson, arr:hasArr, tok:hasTok});
  });
  return out.slice(0,40);
}
// v13.18: אבחון החלפת הפרופיל — מה הסורק רואה בכותרת ("0 מועמדים" בפרופיל חיפה, 14-15/09):
// המועמדים לפרופיל הפעיל, מה נלמד (store/second), שרשרת האבות של הפעיל, וכל הכפתורים/תמונות בכותרת.
function profileDiag(){
  var out={};
  try{
    var cands=profileCandidates();
    out.candidates=cands.slice(0,8).map(function(c){return {label:c.label,score:c.score,tag:c.el.tagName,cls:String(c.el.className||'').slice(0,60)};});
    out.active=profileLabel();
    try{out.store=profStore();}catch(e){}
    out.second=gmGet('ysProfileSecond',''); out.profCand=gmGet('ysProfCand','');
    out.triggers=accountTriggerCandidates().length;
    try{ out.switchLog=JSON.parse(gmGet('ysSwitchLog','[]')); }catch(e){}          // v13.27
    try{ out.scanMenuDump=JSON.parse(gmGet('ysMenuDump','null')); }catch(e){}       // v13.27: מה נראה בתפריט בזמן הסריקה
    // v13.25: כשהתפריט פתוח — מבנה הפריטים שלו (מה בדיוק יש בשורת המשרד ומי לחיץ)
    try{
      var mr=accountMenuRoot();
      if(mr){
        out.menuDump=[]; var me=mr.querySelectorAll('*');
        for(var mi=0; mi<me.length && out.menuDump.length<45; mi++){
          var x=me[mi]; var xc=''; try{ xc=getComputedStyle(x).cursor; }catch(e){}
          var d=0, q=x; while(q&&q!==mr){ q=q.parentElement; d++; }
          var xa=[]; try{ for(var ai=0; ai<x.attributes.length&&ai<8; ai++){ var an=x.attributes[ai].name; if(an!=='class'&&an!=='style')xa.push(an+'='+String(x.attributes[ai].value).slice(0,25)); } }catch(e){}
          out.menuDump.push({d:d,tag:x.tagName,cls:String(x.className||'').slice(0,60),cursor:xc,attrs:xa,text:(x.textContent||'').trim().replace(/\s+/g,' ').slice(0,40)});
        }
        out.menuItems=profileItems().map(function(x){ return {label:x.label,tag:x.el.tagName,cls:String(x.el.className||'').slice(0,60),targets:profileClickTargets(x.el,x.label).map(function(t){return t.tagName+'.'+String(t.className||'').slice(0,30);})}; });
      }
    }catch(e){ out.menuErr=String(e); }
    out.menuOpen=!!accountMenuRoot();
    var a=activeProfile();
    if(a&&a.el){ var chain=[],el=a.el; for(var up=0;up<7&&el;up++){
      var cur=''; try{ cur=getComputedStyle(el).cursor; }catch(e){}
      var attrs=[]; try{ for(var ai=0;ai<el.attributes.length&&ai<12;ai++){ var an=el.attributes[ai].name; if(an!=='class'&&an!=='style')attrs.push(an+(el.attributes[ai].value?('='+String(el.attributes[ai].value).slice(0,30)):'')); } }catch(e){}
      chain.push({tag:el.tagName,cls:String(el.className||'').slice(0,80),cursor:cur,attrs:attrs,text:(el.textContent||'').trim().replace(/\s+/g,' ').slice(0,60),kids:el.children?el.children.length:0}); el=el.parentElement; } out.chain=chain; }
    // אחים של הכפתור (למשל תמונת הפרופיל / חץ) — לפעמים המאזין יושב עליהם
    try{ var pp=accountPill(); if(pp&&pp.parentElement){ out.siblings=[]; var sb=pp.parentElement.children; for(var si=0;si<sb.length&&si<8;si++){ var s=sb[si]; var sc=''; try{ sc=getComputedStyle(s).cursor; }catch(e){} out.siblings.push({tag:s.tagName,cls:String(s.className||'').slice(0,60),cursor:sc,text:(s.textContent||'').trim().slice(0,30)}); } } }catch(e){}
    var hdr=document.querySelector('header')||document.body;
    var btns=hdr.querySelectorAll('button,[role="button"],img,a');
    out.headerButtons=[];
    for(var i=0;i<btns.length&&out.headerButtons.length<25;i++){ var b=btns[i]; if(b.offsetParent===null)continue;
      out.headerButtons.push({tag:b.tagName,cls:String(b.className||'').slice(0,60),text:(b.textContent||'').trim().replace(/\s+/g,' ').slice(0,40),aria:b.getAttribute('aria-label')||'',alt:b.getAttribute('alt')||'',src:b.tagName==='IMG'?String(b.getAttribute('src')||'').slice(-40):''}); }
  }catch(e){ out.err=String(e); }
  return out;
}
function copyNetReport(){
  // v13.26: הלחיצה על הכפתור סוגרת את תפריט Kendo (לחיצה מחוץ לתפריט) — ולכן הדוח מעולם לא תפס אותו
  // פתוח. פותחים אותו בעצמנו (עובד מאז 13.21), ממתינים לאנימציה, ואז מצלמים.
  status('פותח את תפריט החשבון לצילום…');
  var build=function(opened){
    var cands=scoreListingCandidates(NET);
    var report={note:'yad2 network capture',ver:VER,menuOpenedForReport:!!opened,profileDiag:profileDiag(),recentRequests:recentRequests(),requestsBeforeReload:(REQS_PRE||[]).filter(function(r){ return r.m!=='GET' || /office|user|profile|broker|login|switch|select|token|auth/i.test(r.url); }).map(function(r){ return {t:new Date(r.t).toLocaleTimeString('he-IL'),m:r.m,url:String(r.url).replace(/^https?:\/\//,''),body:r.body,hdr:r.hdr,ck:r.ck}; }),trail:trailGet(),switchResp:(function(){ try{ return JSON.parse(sessionStorage.getItem('ysSwitchResp')||'null'); }catch(e){ return null; } })(),switchHunt:switchHunt(),storage:storageDump(),netUrls:netUrlList(),candidates:cands.slice(0,1),domTable:domDump(),itemUrls:findItemUrls(NET),firstItemFull:firstItemDump(NET),tokens:findTokens(NET),details:findDetails(NET),descHunt:descHunt(NET),adSampleBodies:adSampleBodies(NET)};
    var txt=ysRedact(JSON.stringify(report,null,1));
    if(txt.length>80000)txt=txt.slice(0,80000)+'\n...[קוצץ]';
    try{GM_setClipboard(txt);status('✓ הועתק (אבחון טבלה+API'+(opened?'+תפריט':'')+') — הדבק בצ׳אט של קלוד');}
    catch(e){console.log(txt);status('העתקה נכשלה — הדוח בקונסול (F12)');}
  };
  try{ openAccountMenu(function(opened){ setTimeout(function(){ build(opened); }, 1200); }); }
  catch(e){ build(false); }
}

// ===== schedule: active 07:00-23:00 with random daily edges (v15.5: התחלה 07:00-07:05, בקשת אייל 18/11) =====
function edge(now,key,h1,m1,h2,m2){var ck='yad2_'+key+'_'+now.toDateString();var c=localStorage.getItem(ck);if(c)return parseInt(c);var v=(h1*60+m1)+Math.floor(Math.random()*((h2*60+m2)-(h1*60+m1)+1));localStorage.setItem(ck,String(v));return v;}
// חלון שקט יומי אקראי (60-120 דק', בין 09:00 ל-22:00) שבו לא סורקים כלל — הדפוס נראה אנושי, לא מכונתי
function quietWin(now){
  var ck='yad2_quiet_'+now.toDateString();
  var c=localStorage.getItem(ck);
  if(c){var p=c.split(',');return {s:parseInt(p[0]),e:parseInt(p[0])+parseInt(p[1])};}
  var start=540+Math.floor(Math.random()*(1200-540+1)); // 09:00–20:00
  var dur=60+Math.floor(Math.random()*61);               // 60–120 דק'
  localStorage.setItem(ck,start+','+dur);
  return {s:start,e:start+dur};
}
function inQuiet(d){d=d||new Date();var nm=d.getHours()*60+d.getMinutes();var w=quietWin(d);return nm>=w.s&&nm<w.e;}
function isActive(){var now=new Date();var nm=now.getHours()*60+now.getMinutes();return nm>=edge(now,'start',7,0,7,5)&&nm<edge(now,'stop',22,40,23,0)&&!inQuiet(now);}
function nextActive(){var now=new Date();var nm=now.getHours()*60+now.getMinutes();var t=new Date(now);var s=edge(now,'start',7,0,7,5);if(nm<s){t.setHours(0,s,0,0);}else{t.setDate(t.getDate()+1);t.setHours(0,edge(t,'start',7,0,7,5),0,0);}return t;}

// ===== scrape =====
function findHeaders(){
  for(const t of document.querySelectorAll('table')){
    const cells=t.querySelectorAll('thead th, thead td, tr:first-child th, tr:first-child td');
    const headers=Array.from(cells).map(h=>h.textContent.trim());
    if(headers.some(h=>h.includes('כתובת')||h.includes('טלפון')||h.includes('עסקה')))return{headers,kind:'table'};
  }
  const ah=Array.from(document.querySelectorAll('[role="columnheader"]')).map(h=>h.textContent.trim());
  if(ah.some(h=>h.includes('כתובת')||h.includes('טלפון')||h.includes('עסקה')))return{headers:ah,kind:'aria'};
  return null;
}
function findDataRows(N){
  const tr=Array.from(document.querySelectorAll('tr')).filter(r=>{if(r.querySelector('th'))return false;const c=r.querySelectorAll('td').length;return c>=N-1&&c<=N+2;});
  if(tr.length)return{rows:tr,cellSel:'td'};
  const ar=Array.from(document.querySelectorAll('[role="row"]')).filter(r=>{const c=r.querySelectorAll('[role="cell"],[role="gridcell"]');return c.length>=N-1&&c.length<=N+2;});
  if(ar.length)return{rows:ar,cellSel:'[role="cell"],[role="gridcell"]'};
  return{rows:[],cellSel:null};
}
function extractRows(){
  const f=findHeaders();if(!f)return[];
  const H=f.headers;
  const idx={deal_type:H.findIndex(h=>h.includes('עסקה')),address:H.findIndex(h=>h.includes('כתובת')),property_type:H.findIndex(h=>h.includes('סוג נכס')),rooms:H.findIndex(h=>h.includes('חדרים')),floor:H.findIndex(h=>h.trim()==='קומה'),total_floors:H.findIndex(h=>h.includes('מתוך')),price:H.findIndex(h=>h.includes('מחיר')),contact:H.findIndex(h=>h.includes('איש קשר')),phone:H.findIndex(h=>h.includes('טלפון')),date:H.findIndex(h=>h.includes('תאריך'))};
  const N=H.length;const{rows,cellSel}=findDataRows(N);
  if(!rows.length)return[];
  const data=[];
  rows.forEach(row=>{
    const cells=row.querySelectorAll(cellSel);if(!cells.length)return;
    const get=i=>(i>=0&&cells[i])?cells[i].textContent.trim():'';
    const dc=idx.date>=0?cells[idx.date]:null;
    const pu=dc?!!dc.querySelector('svg,img,i,[class*="icon"],[class*="reduced"],[class*="update"],[class*="orange"],[data-icon]'):false;
    const r={deal_type:get(idx.deal_type),address:get(idx.address),property_type:get(idx.property_type),rooms:get(idx.rooms),floor:get(idx.floor),total_floors:get(idx.total_floors),price:parsePrice(get(idx.price)),contact:get(idx.contact),phone:get(idx.phone),price_update:pu?'כן':''};
    if(r.address||r.phone)data.push(r);
  });
  return data;
}
// מזהה המלאי שנסרק — מתוך פרמטרי תבנית ה-API. שני פרופילים = שני מזהים,
// וכך "ירד מפרסום" בשרת לא חוצה בין המלאים.
// מזהה המשרד שנתפס בפועל מקריאות yad2 (לא ברירת המחדל) — משתנה בין פרופילים
// 🐞 15/09 (חיפה בלי קישור/תיאור): הפרופיל של חיפה קיבל את 5628636 (המשרד של הקריות/ברירת המחדל),
//    כל 27 שליפות ה-token החזירו {"message":"Invalid office id"} — והשליפות הכושלות *שלנו* נרשמו
//    ב-NET והנציחו את המזהה השגוי. עכשיו: (1) קריאת ads שהצליחה (יש token בתשובה) — מוכח;
//    (2) office_id= בקריאות הממשק של יד2 עצמו (searches/…) — המשרד שהפרופיל באמת עובד מולו; (3) ריק.
function officeIdSeen(){
  var i,m,t;
  for(i=NET.length-1;i>=0;i--){
    m=String(NET[i].url).match(/\/office\/(\d+)\/ads\//); if(!m)continue;
    t=String(NET[i].text||'');
    if(/Invalid office id/i.test(t))continue;                       // הכשל שלנו — לא ראיה
    return m[1];                                                     // קריאת ads שלא נדחתה — המשרד של הפרופיל
  }
  for(i=NET.length-1;i>=0;i--){ m=String(NET[i].url).match(/[?&]office_id=(\d+)/); if(m)return m[1]; }
  return '';
}
// ⚠️ אסור לזהות את הפרופיל הפעיל לפי מילות-מפתח ("פמילי"/"קריות") — כך זיהינו בטעות
// את הפרופיל *השני* כפעיל, וההחלפה סיננה בדיוק את היעד. במקום זה: ניקוד מועמדים בכותרת.
function profileCandidates(){
  var out=[];
  try{
    var els=document.querySelectorAll('button,[role="button"],a,span,div');
    for(var i=0;i<els.length;i++){
      var el=els[i], t=(el.textContent||'').trim().replace(/\s+/g,' ');
      if(!t||t.length<3||t.length>40)continue;
      if(!/[֐-׿]/.test(t))continue;
      if(notProfile(t))continue;
      if(el.children&&el.children.length>3)continue;
      if(el.offsetParent===null)continue;
      var score=1;
      if(/^[א-ת]{2,}\s+[א-ת]{2,}$/.test(t))score=3;                 // "אייל שמול" — שם אדם
      else if(/רי\/?מקס|פמילי|קריות|נדל/i.test(t))score=2;           // שם משרד
      out.push({el:el,label:t,score:score,i:i});
    }
  }catch(e){}
  out.sort(function(a,b){return b.score-a.score||a.i-b.i;});
  return out;
}
// v13.19 · כפתור החשבון של יד2 מזוהה לפי מבנה — SPAN.main_menu_name (מהדוח של אייל, 15/09) — ולא לפי
// ניחוש טקסט: כותרת הדף "נכסים חדשים" (שתי מילים, קודמת ב-DOM) נבחרה כ"פרופיל הפעיל" והלחיצות הלכו אליה.
function accountPill(){ try{ return (document.querySelector&&document.querySelector('.main_menu_name'))||null; }catch(e){ return null; } }
function activeProfile(){
  var p=accountPill();
  if(p){ var t=(p.textContent||'').trim().replace(/\s+/g,' '); if(t) return {el:p,label:t,score:9,i:-1}; }
  var c=profileCandidates(); return c.length?c[0]:null;
}
function profileLabel(){ var a=activeProfile(); return a?a.label:''; }
// מזהה המלאי שנסרק. ⚠️ החלפת פרופיל ביד2 *אינה* משנה את כתובת ה-API (נבדק 03/08),
// ולכן הזהות נשענת קודם על מזהה המשרד שנתפס, ואז על שם הפרופיל בדף.
// ⚠️ המזהה חייב להיות *יציב* בין סריקות. הגרסאות הקודמות שרשרו גם office/profile/action —
// והם משתנים לפי מה שנתפס בכל סריקה, כך שנוצרו 7 מזהים לאותם שני מלאים
// וזיהוי "ירד מפרסום" הושבת בפועל. עכשיו: האזור (area) בלבד — הוא המבדיל בין הפרופילים.
function srcKey(){
  if(NP_SRC) return NP_SRC;   // v14.0: האתר החדש — המקור נקבע לפי הסניף הפעיל (npRunScan)
  var t=latestApiTemplate()||'';
  var m=t.match(/[?&]area(?:ID|_id)?=([^&]+)/i);
  if(m)return 'area:'+decodeURIComponent(m[1]).trim();
  // אין אזור בכתובת — נופלים לזהות הפרופיל, רק כדי לא לאחד שני מלאים בטעות
  var oid=officeIdSeen(); if(oid)return 'office:'+oid;
  var lbl=profileLabel(); if(lbl)return 'profile:'+lbl;
  return 'default';
}
function postRows(rows,cb,scanFull){
  if(!rows.length){status('אין שורות');if(cb)cb('0');return;}
  var body=new URLSearchParams();body.append('secret',SECRET);body.append('data',JSON.stringify(rows));
  if(scanFull)body.append('scan','full'); // סריקה מלאה → זיהוי "ירד מפרסום" בשרת
  try{body.append('machine',machineId());}catch(e){}   // איזו מכונה סרקה — נוסע גם לאפליקציה
  try{body.append('src',srcKey());}catch(e){}   // מקור המלאי — מגדר את זיהוי הירידות לפרופיל הזה
  cb=once(cb); // גם timeout וגם onerror משחררים את הלופ — לא נשארים תקועים בהמתנה לתשובה
  // ⚠️ נמדד חי (13/08): גוגל מחזיר מדי פעם 404 + "לא ניתן לפתוח את הקובץ כרגע" על הפריסה עצמה —
  // הבקשה לא מגיעה בכלל לקוד בשרת, ולכן ניסיון חוזר בשרת לא יכול לעזור. מנסים שוב מכאן.
  // תשובה תקינה היא תמיד JSON; דף HTML של גוגל = תקלה רגעית ששווה ניסיון נוסף.
  var attempt=0;
  var isJson=function(t){ try{ var j=JSON.parse(t); return !!j && typeof j==='object'; }catch(e){ return false; } };
  var again=function(last){
    // לא מאריכים סריקה שכבר קרובה לתקרת הזמן — עדיף לסיים ולנסות בסריקה הבאה
    var late = scanStart && (Date.now()-scanStart) > (SCAN_MAX_MIN-4)*60000;
    if(attempt>=POST_RETRY_WAITS.length || late){ cb(last); return; }
    var w=POST_RETRY_WAITS[attempt]; attempt++;
    status('השרת לא זמין — ניסיון '+(attempt+1)+'/'+(POST_RETRY_WAITS.length+1)+' בעוד '+Math.round(w/1000)+'ש׳...');
    setTimeout(send,w);
  };
  var send=function(){
    GM_xmlhttpRequest({method:'POST',url:WEBHOOK,data:body.toString(),headers:{'Content-Type':'application/x-www-form-urlencoded'},timeout:POST_TIMEOUT_MS,
      onload:function(res){
        var t=res&&res.responseText;
        if(isJson(t)){log('POSTed '+rows.length+' → '+t);cb(t);return;}
        console.error('[yad2-sync] POST got HTML instead of JSON');again(t);
      },
      onerror:function(e){console.error('[yad2-sync] POST failed',e);again('שגיאה');},
      // פסק-זמן ≠ תקלה: הבקשה הגיעה לשרת והוא עדיין עובד עליה. שליחה חוזרת רק מכפילה את העומס
      // (ומאריכה את התור לנעילה). מדווחים "כנראה נשמר" — הסריקה הבאה מאמתת ממילא.
      ontimeout:function(){console.error('[yad2-sync] POST timeout after '+POST_TIMEOUT_MS+'ms');cb(JSON.stringify({timeout:1,ms:POST_TIMEOUT_MS}));}});
  };
  send();
}

// ===== secretary panel =====
function status(t){var s=document.getElementById('ys-status');if(s)s.textContent=t;log(t);}
// בניית הפאנל — עמידה בפני דף שעוד לא נטען ובפני SPA שמוחק אלמנטים.
// ⚠️ אסור שכשל כאן יפיל את הסריקה: מי שקורא לזה עוטף ב-try/catch, וגם אם הפאנל לא נבנה — הכול ממשיך.
function buildPanel(){
  if(!document.body)return false;                     // הדף עוד לא מוכן — ניסיון נוסף בטיק הבא
  if(document.getElementById('ys-panel'))return true; // כבר קיים
  var box=document.createElement('div');box.id='ys-panel';
  box.style.cssText='position:fixed;bottom:16px;left:16px;z-index:2147483647;background:#1e293b;color:#fff;padding:14px;border-radius:12px;box-shadow:0 6px 20px rgba(0,0,0,.35);font-family:-apple-system,Arial,sans-serif;width:215px;direction:rtl';
  var bs='display:block;width:100%;margin:6px 0;padding:12px;border:0;border-radius:8px;font-size:15px;font-weight:700;cursor:pointer;color:#fff';
  var mk=function(id,bg,txt,fn,extra){
    var b=document.createElement('button');b.id=id;b.type='button';
    b.style.cssText=bs+';background:'+bg+(extra||'');b.textContent=txt;
    b.addEventListener('click',function(){try{fn();}catch(e){log('כפתור '+id+' נכשל: '+e);}});
    return b;
  };
  var t=document.createElement('div');t.style.cssText='font-weight:800;margin-bottom:6px;font-size:15px';t.textContent='📋 מצב מזכירה · v'+VER;
  box.appendChild(t);
  // מחברים את המאזינים ישירות לאלמנטים שיצרנו — בלי getElementById (שם נפל קודם)
  box.appendChild(mk('ys-reveal','#2563eb','📞 חשוף מספרים',revealAll));
  box.appendChild(mk('ys-save','#16a34a','💾 שמור לגיליון',manualSave));
  box.appendChild(mk('ys-net','#7c3aed','🔎 JSON לניתוח',copyNetReport,';font-size:13px;padding:9px'));
  box.appendChild(mk('ys-dswitch','#0e7490','🔁 החלפת פרופיל ישירה',function(){ status('מחליף פרופיל דרך ה-API…'); privClaim(); (IS_NEWPLUS?npSwitch:directSwitch)(function(ok,why){ status(ok?'✓ הוחלף — הדף נטען מחדש':('⚠️ לא הוחלף: '+why)); }); },';font-size:13px;padding:9px'));
  box.appendChild(mk('ys-dsre','#334155','↺ אפשר החלפה ישירה',function(){ dsReEnable(); status('✓ ההחלפה הישירה פעילה שוב'); },';font-size:12px;padding:7px'));
  box.appendChild(mk('ys-cmakey','#334155',gmGet(NP_DEALS_KEY,'')?'🏷️ עסקאות באזור · פעיל':'🏷️ מפתח עסקאות באזור',function(){   // v15.1
    var v=prompt('מפתח העסקאות של אפי (ריק = כיבוי):',''); if(v===null)return;
    gmSet(NP_DEALS_KEY,String(v).trim()); status(String(v).trim()?'✓ עסקאות באזור — פעיל':'עסקאות באזור — כבוי');
    try{ document.getElementById('ys-cmakey').textContent=String(v).trim()?'🏷️ עסקאות באזור · פעיל':'🏷️ מפתח עסקאות באזור'; }catch(e){}
  },';font-size:12px;padding:7px'));
  // v13.31: הוסר כפתור 'הקלטת החלפה' — הפנה לפונקציה שלא קיימת (switchRecordStart) → buildPanel קרס והפאנל נעלם (אייל 24/09)
  box.appendChild(mk('ys-prof','#475569','👤 בחר פרופיל שני',function(){
    // v13.6: פותחים את תפריט החשבון בפועל ומרעננים את הרשימה חי — כדי שמה שמוצג הוא מה
    //        שהסורק *באמת* רואה עכשיו (לא ysProfCand ישן), וכדי לאבחן אם התפריט בכלל נפתח.
    status('פותח את תפריט החשבון…');
    openAccountMenu(function(opened){
      var all=profileItems();
      var cands=all.map(function(x){return x.label;}).slice(0,12);
      try{gmSet('ysProfCand',JSON.stringify(cands));}catch(e){}
      var cur=gmGet('ysProfileSecond','');
      var head = opened ? 'תפריט החשבון נפתח ✓' : '⚠️ תפריט החשבון לא נפתח (רואים אולי את תפריט הפעמון)';
      var list=cands.length?cands.map(function(l,i){return (i+1)+'. '+l;}).join('\n'):'(לא נמצאו פריטי פרופיל)';
      var ans=prompt(head+'\n\nמה השם המדויק של הפרופיל השני?\n\nמה שנראה עכשיו בתפריט:\n'+list+'\n\nהקלד מספר או שם מלא (ריק = ביטול הקיבוע):', cur||'');
      if(ans===null){ status('בוטל'); return; }
      ans=String(ans).trim();
      if(/^\d+$/.test(ans)&&cands[Number(ans)-1])ans=cands[Number(ans)-1];
      gmSet('ysProfileSecond',ans);
      status(ans?('✓ הפרופיל השני נקבע: '+ans):'✓ הקיבוע בוטל — חזרה לזיהוי אוטומטי');
    });
  },';font-size:12px;padding:7px'));
  box.appendChild(mk('ys-fam','#0f766e','🏠 סרוק רימקס פמילי',function(){
    var r=exclScanFamilyNow(exclForceArmed());
    status((r.ok?'✓ ':'⚠️ ')+r.msg);
  },';font-size:13px;padding:9px'));
  box.appendChild(mk('ys-offices','#b45309','🏢 סרוק משרדים עכשיו',function(){
    var r=exclScanNow(exclForceArmed());   // לחיצה שנייה תוך 30ש' = אילוץ
    status((r.ok?'✓ ':'⚠️ ')+r.msg);
  },';font-size:13px;padding:9px'));
  box.appendChild(mk('ys-nav','#7c3aed','🧭 נווט-ואסוף כל המשרדים (בטא)',function(){
    var r=navCollectStart('all');          // גילוי + כל המשרדים; ניווט אמיתי עוקף Radware
    status((r.ok?'✓ ':'⚠️ ')+r.msg);
  },';font-size:13px;padding:9px'));
  box.appendChild(mk('ys-nav-fam','#7c3aed','🧭 נווט-ואסוף רימקס בלבד',function(){
    var r=navCollectStart('fam');
    status((r.ok?'✓ ':'⚠️ ')+r.msg);
  },';font-size:12px;padding:7px'));
  var st=document.createElement('div');st.id='ys-status';st.style.cssText='font-size:12px;margin-top:8px;color:#cbd5e1';st.textContent='מוכן';
  box.appendChild(st);
  document.body.appendChild(box);
  return true;
}
// שומר-פאנל: מחזיר אותו אם הדף לא היה מוכן, או אם ה-SPA של יד2 מחק אותו ברינדור מחדש
function panelKeeper(){
  try{ if(!document.getElementById('ys-panel')) buildPanel(); }catch(e){}
}
function revealAll(){
  paused=true;
  var all=Array.from(document.querySelectorAll('button,[role="button"],a,span')).filter(function(el){return el.textContent.trim()==='הצגת מספר'&&el.offsetParent!==null;});
  var btns=all.filter(function(el){return !all.some(function(o){return o!==el&&el.contains(o);});});
  if(!btns.length){status('לא נמצאו כפתורים לחשיפה');return;}
  status('חושף 0/'+btns.length+'...');
  var i=0;
  (function next(){
    if(i>=btns.length){status('✓ נחשפו '+btns.length+'. עכשיו לחצי שמור');return;}
    try{btns[i].click();}catch(e){}
    i++;status('חושף '+i+'/'+btns.length+'...');
    // קצב אנושי: 0.9-2.7ש' בין חשיפות, והפסקה ארוכה (3-6ש') כל ~15 — כמו מזכירה אמיתית
    var d=900+Math.random()*1800; if(i%15===0)d+=3000+Math.random()*3000;
    setTimeout(next,d);
  })();
}
function hasPhone(r){return String(r&&r.phone||'').replace(/\D/g,'').length>=7;}
function saveRows(rows,dom,full,done){
  // ⚠️ שומרים רק כשברור שזו טבלת השוק (מפתח מקור עם area:N). עמוד "הנכסים שלי"
  // או כל עמוד אחר בפלוס מייצר מקור profile:/default — ואז השורות מזהמות את
  // המודעות הפרטיות. עדיף לא לשמור מאשר לשמור לא נכון (v8.7).
  var sk=''; try{sk=srcKey();}catch(e){}
  if(sk.indexOf('area:')===-1){
    var msg='לא נשמר — העמוד אינו טבלת השוק (מקור '+(sk||'לא ידוע')+')';
    lastScanMsg=msg; try{postHB('ok');}catch(e){}
    status('⚠️ '+msg);
    if(done)done(msg);
    return;
  }
  // ⚠️ ב-v11.1 השמירה הפרטית הושהתה כאן בזמן סריקת משרדים, על סמך הנחה שנעילת
  //    השרת מייצרת את "שגיאת השרת". המדידה (acts ב-v74) הפריכה: ההמתנה לנעילה
  //    היא 51-260ms. ובשטח ההשהיה עשתה נזק — 30 דק' רצופות בלי שמירה פרטית,
  //    כי סריקת המשרדים מתה ומשוגרת מחדש שוב ושוב. הוסרה ב-v11.2.
  if(!mayScan()){
    var omsg=scanOwnerMsg();
    lastScanMsg=omsg; status('⏸️ '+omsg);
    if(done)done(omsg);
    return;
  }
  mergeDomPhones(rows,dom);
  var withPhone=rows.filter(hasPhone).length, withLink=rows.filter(function(r){return r.link;}).length;
  status('שומר '+rows.length+' נכסים ('+withPhone+' טל׳, '+withLink+' קישורים)...');
  postRows(rows,function(resp){
    var m,ok=false;
    try{var j=JSON.parse(resp);
      if(j&&j.timeout){ m='השרת לא ענה תוך '+Math.round((j.ms||POST_TIMEOUT_MS)/1000)+'ש׳ — כנראה נשמר (אימות בסריקה הבאה)'; lastScanMsg=m; try{postHB('ok');}catch(e2){} throw new Error('timeout'); } // v13.15: לא שולחים שוב, לא "לא נשמר"
      m='נוספו '+j.added+' · פרטים '+(j.extras||0)+' · ירדו '+(j.delisted||0)+' · טל׳ '+withPhone+'/'+rows.length+' · קישורים '+withLink+' · מקור '+(j.src||'?');ok=true;}
    catch(e){
      if(e&&e.message==='timeout'){ if(pgDiag)m+=' · '+pgDiag; if(profSwitchNote)m+=profSwitchNote; status('⏳ '+m); if(done)done(m); return; }
      // הפאנל נשאר נקי; הפירוט (מה גוגל באמת החזיר) נשלח בסימן-החיים ונקרא מרחוק ב-?health=1
      var snip=String(resp||'').replace(/<[^>]*>/g,' ').replace(/\s+/g,' ').trim().slice(0,110);
      lastScanMsg='שגיאת שרת · '+(snip||'(תשובה ריקה)');
      try{postHB('ok');}catch(e2){}
      m='שגיאת שרת — לא נשמר (ננסה בסריקה הבאה)';
    } // תשובת HTML של גוגל במקום JSON: לא שופכים אותה לפאנל
    if(pgDiag)m+=' · '+pgDiag;   // למה הכיסוי הוא כזה — נראה גם בפאנל וגם מרחוק
    if(profSwitchNote)m+=profSwitchNote;
    if(ok){ lastScanMsg=m; try{postHB('ok');}catch(e2){} }   // שמירה מוצלחת גם היא מדווחת
    status((ok?'✓ ':'⚠️ ')+m);if(done)done(m);
  }, full);
}
// v13.44 (אייל 12/10, "אין נכסים" כמה פעמים ביום): מיד אחרי החלפת פרופיל הסריקה מתחילה לפני
// שהטבלה של יד2 נטענת ונגמרת ריקה, והסבב של אותו פרופיל הולך לאיבוד. סריקה ריקה מנסה שוב פעם אחת.
var EMPTY_RETRY_MS=60000;
// v14.1 · טאב סורק יחיד (אייל 15/10): טאב באתר הישן וטאב באתר החדש רצו יחד — כל אחד סרק והחליף סניף,
// וכל החלפה מזיזה את הסניף גם לטאב השני (הסניף הפעיל הוא של החשבון). רק הטאב שמחזיק את הנעילה סורק
// נכס נולד ומחליף סניפים. הנעילה מתחדשת כל דקה; טאב שנסגר משחרר אותה אחרי 3 דק׳. לחיצה ידנית לוקחת אותה.
var PRIV_LOCK_MS=3*60000;
var TAB_ID=(function(){ var r=Math.random().toString(36).slice(2,10); try{ var v=sessionStorage.getItem('ysTabId'); if(!v){ v=r; sessionStorage.setItem('ysTabId',v); } return v; }catch(e){ return r; } })();
function privLockRead(){ try{ return JSON.parse(gmGet('ysPrivTab','')||'null'); }catch(e){ return null; } }
function privClaim(){ try{ gmSet('ysPrivTab',JSON.stringify({id:TAB_ID,t:Date.now(),h:location.host})); }catch(e){} }
function privOwner(){
  var l=privLockRead();
  if(!l||!l.id||l.id===TAB_ID||(Date.now()-Number(l.t||0))>PRIV_LOCK_MS){ privClaim(); return true; }
  return false;
}
// v14.2 (16/10): טאב שעבר ל'הנכסים שלי' החזיק את הנעילה (לחיצה ידנית שם) וחידש אותה כל דקה —
// והטאב שעל 'נכסים חדשים' לא סרק מ-19:04 עד 12:29. מחדשים רק כשהעמוד הנוכחי הוא עמוד שאפשר לסרוק ממנו.
function privCanScan(){
  try{
    if(location.host==='www.yad2.co.il') return /^\/realestate-plus/.test(location.pathname||'');   // האתר החדש — API, מכל עמוד
    if(location.host==='plus.yad2.co.il') return /new-properties/.test(location.hash||'');          // האתר הישן — רק טבלת 'נכסים חדשים'
  }catch(e){}
  return false;
}
function privTick(){ var l=privLockRead(); if(l&&l.id===TAB_ID&&privCanScan()) privClaim(); }
function privOtherMsg(){ var l=privLockRead()||{}; return 'טאב אחר סורק נכס נולד ('+(l.h==='plus.yad2.co.il'?'האתר הישן':'האתר החדש')+') — הטאב הזה ממתין'; }
var scanDeps={};   // בדיקות בלבד: החלפת מקורות העמודים/השמירה (הקוד רץ בתוך IIFE)
// הסריקה המלאה — משמשת גם ידני וגם אוטומטי: כל העמודים + token/טלפון + זיהוי "ירד מפרסום"
function runFullScan(statusFn, done, emptyRetried){
  if(IS_NEWPLUS){ npRunScan(statusFn,done); return; }   // v14.0: באתר החדש — API ישירות (גם כפתור "שמור לגיליון")
  var dUi=scanDeps.uiPaginateAll||uiPaginateAll, dFetch=scanDeps.activeFetchAllPages||activeFetchAllPages,
      dExtract=scanDeps.extractRows||extractRows, dSave=scanDeps.saveRows||saveRows;
  var W=(typeof unsafeWindow!=='undefined')?unsafeWindow:window;
  var fetchFn=function(u){return fetchT(W,u);}; // עם תקרת זמן — בקשה תקועה לא מקפיאה את הסריקה
  // v13.17: סריקה אחת בכל רגע. 15/09: לחיצה על "סרוק" בזמן שהסריקה האוטומטית (שמתחילה לבד
  // אחרי F5) כבר רצה → שתי סריקות במקביל, שתי שמירות (15:56 + 15:57). הסריקה השנייה מוותרת.
  if(scanStart && (Date.now()-scanStart) < SCAN_MAX_MIN*60000){
    var _since=Math.round((Date.now()-scanStart)/60000);
    statusFn('⏳ סריקה כבר רצה ('+_since+' דק׳) — ממתין לסיומה');
    if(done)done(); return;
  }
  scanStart=Date.now(); lastScanMsg='רץ מ-'+new Date().toLocaleTimeString('he-IL',{hour:'2-digit',minute:'2-digit'});
  var fin=once(function(msg){ scanStart=0; if(msg)lastScanMsg=msg; if(done)done(); });
  try{
    statusFn('קורא את כל הנכסים...');
    var afterPages=function(rows, full){
      try{
        var dom=dExtract();
        if(!rows.length){ // אין API בכלל — נפילה אחרונה לטבלה
          rows=dom;
          if(!rows.length && !emptyRetried){
            statusFn('לא נמצאו נכסים — הטבלה עוד לא נטענה, מנסה שוב בעוד דקה');
            log('📭 סריקה ריקה — ניסיון חוזר בעוד '+Math.round(EMPTY_RETRY_MS/1000)+'ש׳');
            scanStart=0;   // ההמתנה לא נחשבת "סריקה רצה" — אחרת הניסיון החוזר ייחסם
            setTimeout(function(){ runFullScan(statusFn, done, true); }, EMPTY_RETRY_MS);
            return;
          }
          if(!rows.length){statusFn('לא נמצאו נכסים — הטבלה עוד לא נטענה');fin('אין נכסים');return;}
          dSave(rows,dom,false,function(m){fin(m);}); return;
        }
        // תקרת שליפות בסריקה אחת — השאר יושלמו בסריקות הבאות (מונע סריקה שנמשכת שעות)
        var needAll=needTokens(rows), need=needAll.slice(0,TOKENS_PER_SCAN);
        if(!need.length){ dSave(rows,dom,full,function(m){fin(m);}); return; }
        statusFn('משיג קישורים 0/'+need.length+(needAll.length>need.length?(' (מתוך '+needAll.length+', השאר בסריקה הבאה)'):'')+'…');
        fetchTokens(need, fetchFn,
          function(i,n,ok){ if(i%5===0||i===n) statusFn('משיג קישורים '+i+'/'+n+' ('+ok+' נמצאו)…'); },
          function(cache,ok){
            try{
              rows.forEach(function(r){var c=cache[r._orderId];if(c){if(!r.link&&c.t)r.link=itemLink(r._orderId,c.t,r._city);if(!hasPhone(r)&&c.p)r.phone=c.p;if(!r.description&&c.d)r.description=c.d;}});
              dSave(rows,dom,full,function(m){fin(m);});
            }catch(e){log('scan error (tokens): '+e);fin('שגיאה: '+e);}
          });
      }catch(e){log('scan error (pages): '+e);fin('שגיאה: '+e);}
    };
    // דרך א' (מועדפת): הממשק של יד2 טוען את העמודים — הבקשות שלו לא נחסמות.
    // דרך ב' (גיבוי): משיכה עצמית, שנעצרת על 100 מודעות כשיד2 חוסם.
    dUi(function(cur,total,n){ statusFn('עמוד '+cur+'/'+total+' · '+n+' נכסים...'); },
      function(uiRows, uiFull){
        if(uiRows && uiRows.length){ log('📄 פגינציה דרך הממשק: '+uiRows.length+' נכסים'+(uiFull?' (עד הסוף)':'')); afterPages(uiRows, uiFull); return; }
        dFetch(fetchFn, function(page,n){ statusFn('קורא עמוד '+page+' ('+n+' נכסים)...'); }, afterPages);
      });
  }catch(e){log('scan error (start): '+e);fin('שגיאה: '+e);}
}
function manualSave(){ privClaim(); paused=true; runFullScan(status, function(){paused=false;}); }   // v14.1: לחיצה = הטאב הזה סורק
// שומר-ראש: סריקה שנמשכת מעל SCAN_MAX_MIN דקות (חניקת טיימרים ברקע / בקשה תקועה / חסימת יד2)
// אינה "מתאוששת" מעצמה — ריענון הדף מנקה הכול ומתחיל סריקה חדשה מאפס.
function scanWatchdog(){
  if(!scanStart)return false;
  var mins=(Date.now()-scanStart)/60000;
  if(mins < SCAN_MAX_MIN)return false;
  log('⏱️ שומר-ראש: הסריקה תקועה '+mins.toFixed(1)+' דק׳ — מרענן את הדף');
  lastScanMsg='נתקע '+mins.toFixed(0)+' דק׳ → רוענן';
  postHB('stuck');
  scanStart=0; paused=false;
  setTimeout(function(){try{location.reload();}catch(e){}},1500); // שהיה ל-HB להישלח
  return true;
}

// ===== החלפת פרופיל אוטומטית (v6.7) =====
// החלפת הפרופיל ביד2 היא מצב-שרת ולא כתובת (נבדק 03/08), ולכן הדרך היחידה לסרוק את שני
// המלאים היא ללחוץ בתפריט החשבון. הכל עטוף: כשל בהחלפה = סורקים את הפרופיל הפעיל, בלי נזק.
var profSwitchNote='';
var exclHbTimer=null, exclHbStart=0;   // דופק טאב הסריקה — חייב להיעצר בסיום
var PROFILE_KEY='yad2_profiles_v1';   // {labels:[...], last:'<label>'}
var SWITCH_TIMEOUT_MS=25000;
function profStore(){try{return JSON.parse(localStorage.getItem(PROFILE_KEY)||'{}');}catch(e){return {};}}
// v13.23 · תוויות פרופיל: "פ פמילי קרית ים" ← אות-אווטאר + שם. משווים בלי האות ובלי רווחים כפולים.
function normLabel(l){ return String(l||'').replace(/^[א-ת]\s+/,'').replace(/\s+/g,' ').trim(); }
// byArea[area] = קבוצת תוויות שנצפו כ"הפעיל" באזור (מחרוזת ישנה → קבוצה)
function byAreaSet(st, area){ var v=st&&st.byArea&&area?st.byArea[area]:null; if(!v)return []; return Array.isArray(v)?v.slice():[String(v)]; }
function byAreaAdd(st, area, label){ if(!area||!label)return; st.byArea=st.byArea||{}; var s=byAreaSet(st, area); if(!inLabelSet(s,label)){ s.push(label); } st.byArea[area]=s.slice(-4); }
function inLabelSet(set, label){ var n=normLabel(label); for(var i=0;i<set.length;i++){ if(normLabel(set[i])===n)return true; } return false; }
var swTried=[];   // v13.24: תוויות שנלחצו בסבב ההחלפה הנוכחי ולא הגיבו
// v13.25 · כל יעדי הלחיצה האפשריים בשורת פרופיל, לפי סדר סבירות: הפנימי (k-link/a/button/טקסט) → השורה
// → ההורה → הסבא (עד שורש התפריט) → כל צאצא עם cursor:pointer. ייחודיים, בלי שורש התפריט עצמו.
function profileClickTargets(el, label){
  var out=[], seen=[];
  var add=function(x){ if(x&&typeof x.click==='function'&&seen.indexOf(x)<0){ seen.push(x); out.push(x); } };
  var root=null; try{ root=accountMenuRoot(); }catch(e){}
  try{ add(itemClickTarget(el,label)); }catch(e){}
  add(el);
  try{ var p=el.parentElement; for(var up=0; p&&p!==root&&up<2; up++){ if((p.textContent||'').indexOf('יציאה')>-1)break; add(p); p=p.parentElement; } }catch(e){}
  try{
    if(el.querySelectorAll){ var ds=el.querySelectorAll('*'); for(var i=0;i<ds.length&&i<12;i++){ var cur=''; try{ cur=getComputedStyle(ds[i]).cursor; }catch(e){} if(cur==='pointer'||/k-link|k-item|k-menu-link/.test(String(ds[i].className||'')))add(ds[i]); } }
  }catch(e){}
  return out;
}
// v13.27 · יומן החלפה (12 שורות אחרונות, ב-GM) — נקרא דרך "JSON לניתוח"; הפאנל מציג רק את השורה האחרונה
function switchLog(msg){
  try{ var a=[]; try{ a=JSON.parse(gmGet('ysSwitchLog','[]'))||[]; }catch(e){} a.push(new Date().toLocaleTimeString('he-IL',{hour:'2-digit',minute:'2-digit',second:'2-digit'})+' '+String(msg).slice(0,220)); gmSet('ysSwitchLog', JSON.stringify(a.slice(-12))); }catch(e){}
}
// v13.27 · תמונת מבנה של תפריט פתוח: כל אלמנט עם עומק/תג/מחלקה/סמן/attrs/טקסט (עד 45)
function menuDump(mr){
  var out=[]; try{
    var me=mr.querySelectorAll('*');
    for(var mi=0; mi<me.length && out.length<45; mi++){
      var x=me[mi]; var xc=''; try{ xc=getComputedStyle(x).cursor; }catch(e){}
      var d=0, q=x; while(q&&q!==mr){ q=q.parentElement; d++; }
      var xa=[]; try{ for(var ai=0; ai<x.attributes.length&&ai<8; ai++){ var an=x.attributes[ai].name; if(an!=='class'&&an!=='style')xa.push(an+'='+String(x.attributes[ai].value).slice(0,25)); } }catch(e){}
      out.push({d:d,tag:x.tagName,cls:String(x.className||'').slice(0,60),cursor:xc,attrs:xa,text:(x.textContent||'').trim().replace(/\s+/g,' ').slice(0,40)});
    }
  }catch(e){}
  return out;
}
// v13.28 · אחרי לחיצה על פרופיל: דיאלוג שנפתח (אישור מעבר?) — מתועד ביומן ונלחץ בו כפתור האישור;
// שינוי כתובת — מתועד. מחזיר true אם משהו זוהה (כדי לעדכן את נקודת הייחוס).
var _dlgSeen={};
function switchDialogProbe(hrefBefore){
  var found=false;
  try{
    if(hrefBefore && location.href!==hrefBefore){ switchLog('URL השתנה: '+String(location.href).slice(0,120)); found=true; }
    var sels='[role="dialog"],[role="alertdialog"],.modal.show,.modal.in,.k-dialog,.k-window,.swal2-container,.cdk-overlay-pane,.mat-dialog-container,.modal-dialog,.popup,.ys-none';
    var ds=document.querySelectorAll(sels);
    for(var i=0;i<ds.length;i++){
      var d=ds[i]; if(d.offsetParent===null)continue;
      var txt=(d.textContent||'').trim().replace(/\s+/g,' ');
      if(!txt||txt.length<3)continue;
      var key=txt.slice(0,80);
      if(_dlgSeen[key])continue; _dlgSeen[key]=1; found=true;
      switchLog('דיאלוג: '+txt.slice(0,160));
      // v13.30: דיאלוג של יציאה/סשן/כניסה — לעולם לא מאשרים אוטומטית (אישור = ניתוק)
      if(/יציאה|התנתק|להתנתק|פג|פקע|התחבר|כניסה|קוד אימות/.test(txt)){ switchLog('⛔ דיאלוג יציאה/סשן — לא נוגעים'); continue; }
      var btns=d.querySelectorAll('button,a,[role="button"]'), hit=null;
      for(var b=0;b<btns.length;b++){ var bt=(btns[b].textContent||'').trim(); if(/^(אישור|כן|המשך|עבור|החלף|מעבר|אשר|אוקיי|OK|Ok|ok|Yes)/.test(bt)){ hit=btns[b]; break; } }
      if(hit){ switchLog('לוחץ בדיאלוג: "'+(hit.textContent||'').trim().slice(0,30)+'"'); realClick(hit); }
      else switchLog('בדיאלוג כפתורים: '+Array.prototype.map.call(btns,function(x){return (x.textContent||'').trim().slice(0,20);}).filter(Boolean).slice(0,6).join('|'));
    }
  }catch(e){}
  return found;
}
// v13.29 · תוויות "פרופיל/סניף" שנראות כרגע על המסך (בכל הדף — רשימת הסניפים נפתחת מחוץ לתפריט):
// טקסט עברי 3-40 תווים, לא פקודה/התראה, אלמנט קטן (≤2 ילדים), נראה. ייחודי לפי תווית.
function visibleLabelList(){
  var out=[], seen={};
  try{
    var els=document.querySelectorAll('li,div,span,button,a,p');
    for(var i=0;i<els.length;i++){
      var el=els[i]; if(el.offsetParent===null)continue;
      if(el.children&&el.children.length>2)continue;
      var t=(el.textContent||'').trim().replace(/\s+/g,' ');
      if(!t||t.length<3||t.length>40)continue;
      if(!/[֐-׿]/.test(t))continue;
      if(notProfile(t))continue;
      if(/\d/.test(t))continue;   // מחירים/תאריכים/כתובות עם מספר — לא סניף
      var n=normLabel(t); if(seen[n])continue; seen[n]=1;
      out.push({el:el,label:t});
      if(out.length>=400)break;
    }
  }catch(e){}
  return out;
}
// v13.29 · סגירת תפריט החשבון אחרי ניסיון החלפה (אייל 17/09: "זה קורה ישר שאני פותח את הקישור" —
// התפריט נשאר פתוח על המסך שלו). Escape סוגר פופאפ של Kendo; אם עדיין פתוח — לחיצה על הכפתור (toggle).
function closeAccountMenu(){
  try{
    if(!accountMenuRoot())return;
    var host=accountPill()||document.body;
    var esc=function(t){ try{ t.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',code:'Escape',keyCode:27,which:27,bubbles:true,cancelable:true})); }catch(e){} };
    esc(host); esc(document.body);
    setTimeout(function(){ try{ if(accountMenuRoot()){ var c=accountTriggerCandidates(); if(c.length) realClick(c[0],{noKeys:true}); /* v13.30: בלי מקשים — Enter היה מפעיל את הפריט הממוקד */ } }catch(e){} }, 500);
  }catch(e){}
}
// v13.27 · בחירה במקלדת בתפריט Kendo פתוח: חץ למטה עד שהפריט הממוקד נושא את התווית, ואז Enter.
function keyboardPick(label){
  var n=normLabel(label), host=accountPill(); for(var u=0; host&&u<5; u++){ if(/k-menu-item|k-item/.test(String(host.className||'')))break; host=host.parentElement; }
  host=host||document.body;
  var kd=function(key,code){ try{ host.dispatchEvent(new KeyboardEvent('keydown',{key:key,code:key,keyCode:code,which:code,bubbles:true,cancelable:true})); }catch(e){} };
  var focusedEl=function(){ return document.querySelector('.k-focus,.k-state-focused,.k-item.k-hover,[aria-selected="true"]'); };
  var focused=function(){ var f=focusedEl(); return f?normLabel((f.textContent||'').trim()):''; };
  for(var i=0;i<6;i++){ if(focused()===n)break; kd('ArrowDown',40); }
  // v13.30: Enter רק כשהממוקד הוא באמת היעד ואינו פריט-פקודה (יציאה/הגדרות…); אחרת מחזירים את המיקוד
  // להתחלה (Home) כדי שלא יישאר על "יציאה" — כל Enter מאוחר יותר היה מפעיל אותו
  var f=focusedEl();
  if(focused()===n && f && !isLogoutish(f) && !notProfile(String(f.textContent||'').trim())) kd('Enter',13);
  else { kd('Home',36); try{ switchLog('מקלדת: היעד לא נמצא (ממוקד: "'+focused().slice(0,25)+'") — בלי Enter'); }catch(e){} }
}
// v13.24 · יעד הלחיצה בשורת פרופיל: האלמנט הפנימי שנושא את הטקסט/הקישור (k-link, a, button), ולא השורה
function itemClickTarget(el, label){
  try{
    if(!el||!el.querySelector)return el;
    var inner=el.querySelector('.k-link, a, button, [role="menuitem"], [role="button"]');
    if(inner)return inner;
    var n=normLabel(label), els=el.querySelectorAll('span,div,p,b,strong');
    for(var i=0;i<els.length;i++){ if(normLabel(els[i].textContent)===n && (!els[i].children||els[i].children.length<=1)) return els[i]; }
  }catch(e){}
  return el;
}
function profSave(o){try{localStorage.setItem(PROFILE_KEY,JSON.stringify(o));}catch(e){}}
// פריטי תפריט שאינם פרופיל. "עדכונים" נתפס בשטח (31/08) — הסורק לחץ עליו וההחלפה
// "לא הגיבה". כל מילה כאן היא פריט אמיתי מתפריט החשבון של יד2.
function notProfile(t){
  if(/צור קשר|יצירת קשר|יציאה|התנתק|מהמערכת|לצפיה בפרופיל|לצפייה בפרופיל|הגדרות|עזרה|עדכונים|הודעות|התראות|תמיכה|חיפושים שמורים|המודעות שלי|הנכסים שלי|חשבון|מרכז|תשלום|חשבונית|מנוי/.test(t))return true;
  // פקודות תפריט מתחילות בפועל ציווי ("סמנו הכל כנקרא" נתפס 01/09). שם פרופיל אינו פקודה.
  if(/^(סמנו|סמן|הצג|הצגת|ראה|צפה|מחק|נקה|בחר|עבור|הוסף|ערוך|שמור|שלח|פתח|סגור)(\s|$)/.test(t))return true;
  if(/כנקרא|כל ההתראות|כל ההודעות/.test(t))return true;
  // 🐞 v13.5 · פריטי הפעמון (התראות) דלפו לרשימת הפרופילים והוקדמו לפני "פמילי קרית ים"
  //    → הסורק "החליף" להתראה ולא לפרופיל השני (אייל, 10/09). מסננים תבניות התראה:
  //    "נכסים חדשים מחכים לך" · "לפני 12 שעות" · "ספטמבר 9 04:00" (חודש+יום / שעה HH:MM).
  if(/מחכים לך|^לפני\s+\d|\d{1,2}:\d{2}/.test(t))return true;
  if(/(ינואר|פברואר|מרץ|אפריל|מאי|יוני|יולי|אוגוסט|ספטמבר|אוקטובר|נובמבר|דצמבר)\s+\d/.test(t))return true;
  return false;
}
// כפתור החשבון בכותרת (מציג את שם הפרופיל הפעיל). v13.6: שם הפרופיל יושב לרוב ב-span
// לא-לחיץ בתוך הכפתור — מטפסים לאב הלחיץ (button/a/role=button) כדי שהלחיצה באמת תפתח תפריט.
function accountButton(){
  var a=activeProfile(); if(!a)return null;
  var el=a.el;
  for(var up=0; up<5 && el; up++){
    var tag=(el.tagName||'').toUpperCase();
    var role=el.getAttribute?el.getAttribute('role'):null;
    if(tag==='BUTTON'||tag==='A'||role==='button')return el;
    el=el.parentElement||el.parentNode;
  }
  return a.el;
}
// v13.6 · שורש התפריט של החשבון — מזוהה לפי החתימה "לצפייה בפרופיל שלך". הבלימה מכאן
// מבטיחה ש-profileItems קורא את תפריט החשבון (שם "פמילי קרית ים") ולא את תפריט הפעמון.
// האלמנט שנושא את החתימה "לצפייה בפרופיל שלך" — הוא יושב בשורה של הפרופיל *הנוכחי* (v13.22)
function accountMenuSig(){
  var els=document.querySelectorAll('div,span,p,li,a,button');
  for(var i=0;i<els.length;i++){ if(/לצפייה בפרופיל שלך|לצפיה בפרופיל שלך/.test(ownText(els[i]))) return els[i]; }
  return null;
}
function accountMenuRoot(){
  var sig=accountMenuSig();
  if(!sig){
    // v13.21: הפופאפ של Kendo נפתח מחוץ לכותרת (.k-animation-container / .k-menu-popup) — אם הוא
    // מכיל 'יציאה' (פריט קבוע בתפריט החשבון) זה תפריט החשבון גם בלי החתימה.
    try{
      var pops=document.querySelectorAll('.k-menu-popup,.k-animation-container,.k-popup');
      for(var p=0;p<pops.length;p++){ var pt=pops[p].textContent||''; if(pt.indexOf('יציאה')>-1 && /[֐-׿]/.test(pt) && pops[p].offsetParent!==null)return pops[p]; }
    }catch(e){}
    return null;
  }
  var root=sig;
  for(var up=0; up<7 && root.parentElement; up++){ root=root.parentElement; if((root.textContent||'').indexOf('יציאה')>-1)break; }
  return root;
}
// פריטי הפרופילים בתפריט הפתוח. v13.6: אם נמצא שורש תפריט החשבון — סורקים רק בתוכו
// (מבטל דליפת התראות הפעמון). אחרת נופלים לסריקת כל הדף (עם סינון notProfile).
function profileItems(){
  var out=[],seen={};
  var root=accountMenuRoot();
  // v13.21: בלי שורש תפריט אין פריטים. הנפילה הישנה ל"כל הדף" למדה כפרופילים את מסנני הדף
  //   ("סוג עסקהמכירהסוג עסקה") ואת הכתובות בטבלה — 1,603 "פרופילים" (16/09).
  if(!root)return out;
  var els=(root.querySelectorAll?root:document).querySelectorAll('button,[role="button"],a,li,div');
  for(var i=0;i<els.length;i++){
    var t=(els[i].textContent||'').trim().replace(/\s+/g,' ');
    if(!t||t.length<4||t.length>40)continue;
    if(notProfile(t))continue;
    if(!/[֐-׿]/.test(t))continue;
    if(els[i].children&&els[i].children.length>2)continue;
    if(els[i].offsetParent===null)continue;
    if(seen[t])continue; seen[t]=1;
    out.push({el:els[i],label:t});
  }
  return out;
}
// v13.7 · שם הפרופיל בכותרת אינו הטריגר — התפריט נפתח מהאווטאר. אוספים מועמדים ללחיצה
// (שם הפרופיל, אבותיו, וכל img/button בכותרת החשבון) ומנסים כל אחד עד שהתפריט נפתח.
// 🐞 v13.10 · תפריט החשבון של יד2 נפתח על mousedown/pointerdown, לא על click. el.click()
//   התוכנתי שולח רק "click" → התפריט לא נפתח ("תפריט החשבון לא נפתח"). שולחים רצף מלא.
// v13.30 · שומר-יציאה (אייל 24/09: "מסך הכניסה חוזר על עצמו בימים האחרונים"): אף לחיצה/מקש סינתטי
// לא נוחת על "יציאה"/"התנתקות" — לא על האלמנט, לא על ההורים הקרובים שלו (3 רמות; מיכל התפריט עצמו מוחרג
// כי הוא תמיד מכיל "יציאה").
var LOGOUT_RE=/יציאה|התנתק|logout|log out|sign ?out/i;
function isLogoutish(el){
  try{
    var e=el;
    for(var up=0; e&&up<4; up++){
      var t=String(e.textContent||'').trim();
      if(t && t.length<=40 && LOGOUT_RE.test(t)) return true;   // אלמנט קטן שכל תוכנו "יציאה" (או הורה קרוב שלו)
      if(up===0 && LOGOUT_RE.test(t) && t.length<=80) return true;
      e=e.parentElement||null;
    }
  }catch(e){}
  return false;
}
function realClick(el, opts){
  if(!el)return;
  opts=opts||{};
  if(isLogoutish(el)){ try{ switchLog('⛔ נחסם: יעד לחיצה הוא יציאה ("'+String(el.textContent||'').trim().slice(0,30)+'")'); }catch(e){} return; }
  try{
    if(typeof el.dispatchEvent==='function' && typeof MouseEvent!=='undefined'){
      // v13.20: גם אירועי ריחוף — תפריטים בכותרות Angular נפתחים לא פעם על hover ולא על לחיצה
      var seq=['pointerover','mouseover','mouseenter','pointerdown','mousedown','pointerup','mouseup','click'];
      for(var i=0;i<seq.length;i++){
        var type=seq[i];
        var Ev=(type.indexOf('pointer')===0 && typeof PointerEvent!=='undefined')?PointerEvent:MouseEvent;
        try{ el.dispatchEvent(new Ev(type,{bubbles:true,cancelable:true,view:(typeof window!=='undefined'?window:null)})); }catch(e){}
      }
      // v13.21: פריט Kendo Menu (aria-haspopup) נפתח גם מהמקלדת — חץ למטה — מסלול דטרמיניסטי
      // שלא תלוי ב-hoverDelay ובמיקום עכבר אמיתי.
      // v13.30: **בלי Enter ובלי מקשים כשהתפריט כבר פתוח** — Kendo מפעיל ב-Enter את הפריט הממוקד (לא את
      // הכפתור שקיבל את האירוע), ואחרי 6 חיצים-למטה של הבחירה-במקלדת הממוקד הוא הפריט האחרון = "יציאה".
      // זה המסלול שהתנתק את הסשן (17/09→24/09: keyboardPick + סגירת התפריט בלחיצה על הכפתור).
      try{
        var hp=el.getAttribute&&el.getAttribute('aria-haspopup');
        var menuOpen=false; try{ menuOpen=!!accountMenuRoot(); }catch(e){}
        if(hp==='true' && !opts.noKeys && !menuOpen && typeof KeyboardEvent!=='undefined'){
          try{ el.focus&&el.focus(); }catch(e){}
          try{ el.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',code:'ArrowDown',keyCode:40,which:40,bubbles:true,cancelable:true})); }catch(e){}
        }
      }catch(e){}
      return;
    }
  }catch(e){}
  try{ el.click(); }catch(e){}
}
function accountTriggerCandidates(){
  var out=[], seen=[];
  // 🐞 v13.8: המועמדים כללו גם את שורות הפרופילים עצמן → לחיצה עליהן החליפה יוזר כל שנייה.
  //    לעולם לא לוחצים על אלמנט שמכיל שם של פרופיל אחר; ומטפסים 3 רמות בלבד (לא עד מיכל התפריט).
  var active=profileLabel();
  var others=(profStore().labels||[]).concat([gmGet('ysProfileSecond','')]).filter(function(l){return l&&l!==active;});
  function isProfileRow(el){
    var t=(el.textContent||'').trim().replace(/\s+/g,' ');
    for(var i=0;i<others.length;i++){ if(others[i]&&t.indexOf(others[i])>-1)return true; }
    return false;
  }
  function add(el){ if(el&&typeof el.click==='function'&&seen.indexOf(el)<0&&!isProfileRow(el)){ seen.push(el); out.push(el); } }
  // v13.19: הכפתור המבני — הוא ואבותיו (עד 4), בלי סינון שמות (הסינון הישן פסל את הכפתור עצמו כי
  // "אייל שמול" נלמד בטעות כ"פרופיל אחר"). לא מטפסים לתוך מיכל שכולל את התפריט הפתוח ('יציאה').
  var pill=accountPill();
  if(pill){
    // v13.21 (מהדוח של אייל, 16/09): הכותרת היא Kendo Menu — SPAN.main_menu_name ← DIV[role=button] ←
    // SPAN.k-link ← LI.k-menu-item[aria-haspopup]. הפריט (LI) הוא מה ש-Kendo מאזין לו (ריחוף/מקלדת),
    // ולכן הוא ראשון; אחריו הכפתור הפנימי, הקישור, והשם עצמו.
    var chain=[], pe=pill;
    for(var pu=0; pu<5 && pe; pu++){
      if((pe.textContent||'').indexOf('יציאה')>-1)break;
      if(typeof pe.click==='function')chain.push(pe);
      pe=pe.parentElement||pe.parentNode;
    }
    var ga=function(el,a){ try{ return el.getAttribute?String(el.getAttribute(a)||''):''; }catch(e){ return ''; } };
    var rank=function(el){
      if(ga(el,'aria-haspopup')==='true'||ga(el,'role')==='menuitem'||/k-menu-item/.test(String(el.className||'')))return 0;
      if(ga(el,'role')==='button')return 1;
      if(/k-link/.test(String(el.className||'')))return 2;
      return 3;
    };
    chain.forEach(function(el,i){ el.__ysRank=rank(el)*10+i; });
    chain.sort(function(a,b){ return a.__ysRank-b.__ysRank; });
    return chain;
  }
  var a=activeProfile();
  if(a&&a.el){
    var el=a.el;
    for(var up=0; up<3 && el; up++){
      add(el);
      if(el.querySelectorAll){ var kids=el.querySelectorAll('img,button,[role="button"]'); for(var i=0;i<kids.length&&i<3;i++)add(kids[i]); }
      el=el.parentElement||el.parentNode;
    }
  }
  return out;
}
// v13.8 · קירור: החלפה מוצלחת עלולה לטעון את הדף מחדש, ואז הלולאה מחליפה שוב מיד → פינג-פונג.
// אחרי החלפה לא מחליפים שוב עד שעוברות SWITCH_COOLDOWN_MS (הסריקה הבאה, 8-30 דק', כבר מעבר לזה).
var SWITCH_COOLDOWN_MS=5*60000, SWITCH_TS_KEY='yad2_last_switch_v1';
function switchInCooldown(){ try{ return (Date.now()-Number(localStorage.getItem(SWITCH_TS_KEY)||0)) < SWITCH_COOLDOWN_MS; }catch(e){ return false; } }
function switchMark(){ try{ localStorage.setItem(SWITCH_TS_KEY, String(Date.now())); }catch(e){} }
// פותח את תפריט החשבון: מנסה מועמד-מועמד עד ש-accountMenuRoot() מופיע. done(true/false).
function openAccountMenu(done){
  done=once(done);
  if(accountMenuRoot()){ done(true); return; }
  var cands=accountTriggerCandidates(), i=0;
  (function tryNext(){
    if(accountMenuRoot()){ done(true); return; }
    if(i>=cands.length){ done(false); return; }
    realClick(cands[i]);   // v13.10: רצף mousedown/pointerdown — לא רק click · v13.21: + ריחוף + מקלדת
    i++;
    setTimeout(tryNext, 900);   // Kendo פותח אחרי hoverDelay + אנימציה
  })();
}

// ── v13.35 · החלפת פרופיל ישירה — בלי תפריט Kendo (אייל 26/09: "איך מטפלים בזה סופית?") ─────────
// מהקלטות 13.32-13.34: כל קריאה של יד2 נושאת Authorization: Bearer <mipo_token של הפרופיל הפעיל>;
// user/ping מחזיר ב-offices[] את הפרופיל השני עם access_token משלו; ההחלפה בתפריט = GET
// /api/v1/user/switch-office?loginBy=phone ואז reload, ואחריה mipo_token = הטוקן של היעד,
// access/refresh מונפקים מחדש, currentYad2PlusUser מתעדכן. כאן: אותה קריאה עם Bearer של היעד, בלי DOM.
// רשת ביטחון: גיבוי cookies+localStorage לפני; אחרי הריענון בודקים שהוחלף ושלא נפלנו לדף כניסה —
// אחרת משחזרים את הגיבוי, מרעננים, ומשביתים את המסלול הישיר ל-24 שעות (המסלול הישן נשאר כגיבוי).
var DS_COOKIES=['access_token','refresh_token','mipo_token','mipo_phone_token','UserID'];
var DS_PING='https://plus.yad2.co.il/api/v1/user/ping?cv=3.64&loginBy=phone';
var DS_SWITCH='https://plus.yad2.co.il/api/v1/user/switch-office?loginBy=phone';
// v14.3 (18/10): יד2 שומרים את עוגיות הכניסה על הדומיין כולו (yad2.co.il) — נבדק ב-cookieStore אצל אייל.
// הגרסה הקודמת כתבה גם עותק host-only ל-plus.yad2.co.il → נשלחו יחד טוקנים של שני הסניפים (שני
// חשבונות ביד2) → יד2 כתבו force_logout_because_emlog וניתקו, והכותרת תפחה עד 'Cookie Too Large'.
// עכשיו: מוחקים עותק host-only (אם יש) וכותבים רק על הדומיין — עותק אחד, במקום של יד2.
function dsCookieSet(k,v){ try{ var exp=new Date(Date.now()+365*86400000).toUTCString(), past='Thu, 01 Jan 1970 00:00:00 GMT'; document.cookie=k+'=; path=/; expires='+past; document.cookie=k+'='+v+'; path=/; expires='+exp+'; domain=.yad2.co.il'; }catch(e){} }
// ניקוי עותקי host-only שנשארו מגרסאות קודמות (קריאה בלי domain מוחקת רק host-only — לא את של יד2)
function dsHostDupClean(){ try{ var past='Thu, 01 Jan 1970 00:00:00 GMT', names=cookieNamesAll(), dup=DS_COOKIES.filter(function(k){ return names.filter(function(n){return n===k;}).length>1; }); DS_COOKIES.forEach(function(k){ document.cookie=k+'=; path=/; expires='+past; }); if(dup.length) switchLog('🧹 נוקו עוגיות כפולות: '+dup.join(',')); return dup; }catch(e){ return []; } }
function cookieNamesAll(){ var out=[]; try{ String(document.cookie||'').split(';').forEach(function(c){ c=c.trim(); var i=c.indexOf('='); if(i>0) out.push(c.slice(0,i)); }); }catch(e){} return out; }
function dsCookieDel(k){ try{ var past='Thu, 01 Jan 1970 00:00:00 GMT'; document.cookie=k+'=; path=/; expires='+past+'; domain=.yad2.co.il'; document.cookie=k+'=; path=/; expires='+past; }catch(e){} }
function dsCurrentUser(){ try{ return JSON.parse(localStorage.getItem('currentYad2PlusUser')||'null'); }catch(e){ return null; } }
function dsCookiesNow(){ var m=cookieMap(), out={}; DS_COOKIES.forEach(function(k){ if(m[k]!==undefined) out[k]=m[k]; }); return out; }
// היעד: הפרופיל ב-offices[] שאינו הנוכחי ויש לו טוקן
function dsPickTarget(ping, curCustId){
  var offs=(ping&&ping.data&&ping.data.offices)||[]; if(!Array.isArray(offs))return null;
  for(var i=0;i<offs.length;i++){ var o=offs[i]; if(o&&o.access_token&&String(o.custId||o.UserID)!==String(curCustId)) return o; }
  return null;
}
function dsIsJwt(v){ return /^eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(String(v||'')); }
// מה לכתוב אחרי switch-office: מה שהשרת כבר שינה (Set-Cookie) לא נוגעים; מה שלא — משלימים
// מהתשובה (JWT-ים) ומהיעד (mipo). המשתמש הפעיל = data מהתשובה אם יש בה custId, אחרת אובייקט היעד.
function dsPlan(resp, target, before, after){
  var set={}, d=(resp&&typeof resp==='object')?(resp.data&&typeof resp.data==='object'?resp.data:resp):{};
  var changed=function(k){ return String(before[k]||'')!==String(after[k]||''); };
  var tok=String(target.access_token||'');
  if(!changed('mipo_token') && after.mipo_token!==tok) set.mipo_token=tok;
  if(!changed('mipo_phone_token') && after.mipo_phone_token!==tok+'_') set.mipo_phone_token=tok+'_';
  var jwts=[]; (function walk(x,depth){ if(!x||typeof x!=='object'||depth>3)return; Object.keys(x).forEach(function(k){ var v=x[k]; if(typeof v==='string'&&dsIsJwt(v)) jwts.push({k:k.toLowerCase(),v:v}); else if(v&&typeof v==='object') walk(v,depth+1); }); })(resp,0);
  var pick=function(name){ var hit=jwts.filter(function(j){ return j.k.indexOf(name)>-1; })[0]; return hit?hit.v:''; };
  if(!changed('access_token')){ var a=pick('access')||(jwts.length===1?jwts[0].v:''); if(a) set.access_token=a; }
  if(!changed('refresh_token')){ var r=pick('refresh'); if(r) set.refresh_token=r; }
  var user=(d&&(d.custId||d.UserID))?d:target;
  var uid=String(user.UserID||user.custId||''); if(uid && !changed('UserID') && after.UserID!==uid) set.UserID=uid;
  return {set:set, user:user, jwtsFound:jwts.length, serverSetCookies:DS_COOKIES.filter(changed)};
}
function dsEnabled(){ try{ var until=Number(gmGet('ysDirectSwitchOff','0')||0); return !(until&&Date.now()<until); }catch(e){ return true; } }
// v14.1: 2 שעות במקום 24 — ההשבתה של 14/10 (שני טאבים שהחליפו זה לזה) תקעה את הסורק על חיפה יום שלם
var DS_OFF_MS=2*3600000;
function dsDisable(why){ try{ gmSet('ysDirectSwitchOff', String(Date.now()+DS_OFF_MS)); switchLog('⛔ החלפה ישירה הושבתה לשעתיים: '+why); }catch(e){} }
function dsReEnable(){ try{ gmSet('ysDirectSwitchOff','0'); switchLog('✓ החלפה ישירה הופעלה מחדש (ידני)'); }catch(e){} }
function dsFetch(url, bearer){
  var h={'Accept':'application/json, text/plain, */*','Client-Version':'3.64'}; if(bearer) h['Authorization']='Bearer '+bearer;
  return fetch(url,{method:'GET',headers:h,credentials:'include'}).then(function(r){ return r.text().then(function(t){ var j=null; try{ j=JSON.parse(t); }catch(e){} return {status:r.status,json:j,text:t}; }); });
}
function directSwitch(done){
  done=once(done);
  try{
    if(typeof fetch!=='function'){ done(false,'אין fetch'); return; }
    if(!dsEnabled()){ done(false,'מושבת'); return; }
    var cur=dsCurrentUser(); var curId=cur?(cur.custId||cur.UserID):'';
    var before=dsCookiesNow(); var bearer=before.mipo_token||'';
    if(!curId||!bearer){ done(false,'אין פרופיל/טוקן נוכחי'); return; }
    switchLog('🔁 ישירה: ping מ-'+curId);
    dsFetch(DS_PING, bearer).then(function(p){
      if(p.status!==200||!p.json){ done(false,'ping '+p.status); return; }
      var target=dsPickTarget(p.json, curId);
      if(!target){ done(false,'אין פרופיל שני ב-ping'); return; }
      try{ sessionStorage.setItem('ysSwitchBackup', JSON.stringify({cookies:before,user:localStorage.getItem('currentYad2PlusUser')||'',t:Date.now()})); }catch(e){}
      switchLog('🔁 ישירה: switch-office → '+(target.officeName||'')+' ('+(target.custId||'')+')');
      return dsFetch(DS_SWITCH, target.access_token).then(function(r){
        if(r.status<200||r.status>=300){ done(false,'switch-office '+r.status+' '+String(r.text||'').slice(0,80)); return; }
        var after=dsCookiesNow(); var plan=dsPlan(r.json, target, before, after);
        Object.keys(plan.set).forEach(function(k){ dsCookieSet(k, plan.set[k]); });
        try{ localStorage.setItem('currentYad2PlusUser', JSON.stringify(plan.user)); }catch(e){}
        try{ sessionStorage.setItem('ysSwitchPending', JSON.stringify({target:String(target.custId||target.UserID||''),from:String(curId),srcBefore:srcKey(),t:Date.now()})); }catch(e){}
        switchLog('🔁 ישירה: תשובה '+r.status+' · השרת שינה: '+(plan.serverSetCookies.join(',')||'-')+' · נכתבו: '+(Object.keys(plan.set).join(',')||'-')+' · JWT בתשובה: '+plan.jwtsFound);
        switchMark();
        setTimeout(function(){ try{ location.reload(); }catch(e){} }, 300);
        done(true,'reload');
      });
    }).catch(function(e){ done(false,'שגיאה: '+(e&&e.message||e)); });
  }catch(e){ done(false,'שגיאה: '+(e&&e.message||e)); }
}
// אחרי הריענון: אימות (הוחלף ולא נותקנו) או שחזור
function dsVerifyAfterReload(){
  var pend=null; try{ pend=JSON.parse(sessionStorage.getItem('ysSwitchPending')||'null'); }catch(e){}
  if(!pend)return;
  try{ sessionStorage.removeItem('ysSwitchPending'); }catch(e){}
  var cur=dsCurrentUser(); var nowId=cur?String(cur.custId||cur.UserID||''):'';
  var lo=false; try{ lo=looksLoggedOut(); }catch(e){}
  if(!lo && nowId===String(pend.target)){ switchLog('✓ ישירה: הוחלף '+pend.from+' → '+pend.target+' (src '+pend.srcBefore+' → '+srcKey()+')'); try{ sessionStorage.removeItem('ysSwitchBackup'); }catch(e){} return; }
  switchLog('✗ ישירה: אחרי ריענון '+(lo?'דף כניסה':'עדיין '+nowId)+' — משחזרים');
  dsRestoreBackup(); dsDisable('לא הוחלף / ניתוק'); setTimeout(function(){ try{ location.reload(); }catch(e){} }, 500);
}
function dsRestoreBackup(){
  var b=null; try{ b=JSON.parse(sessionStorage.getItem('ysSwitchBackup')||'null'); }catch(e){}
  if(!b)return false;
  try{ DS_COOKIES.forEach(function(k){ dsCookieDel(k); if(b.cookies&&b.cookies[k]!==undefined) dsCookieSet(k,b.cookies[k]); }); if(b.user) localStorage.setItem('currentYad2PlusUser', b.user); sessionStorage.removeItem('ysSwitchBackup'); }catch(e){}
  return true;
}

// מחליף לפרופיל שאינו הפעיל. done(true/false) — כשל לא מפיל כלום.
// profSwitchWhy — באיזה שלב בדיוק נכשלה ההחלפה. "נכשלה" לבד לא אומר כלום (v9.0).
var profSwitchWhy='';
function profileSwitch(done){
  done=once(done);
  // v13.35: קודם המסלול הישיר (API); רק אם לא יצא לדרך — התפריט הישן
  if(typeof fetch==='function' && dsEnabled()){
    directSwitch(function(ok,why){ if(ok){ done(true); return; } switchLog('ישירה לא יצאה לדרך ('+why+') — תפריט'); profileSwitchMenu(done); });
    return;
  }
  profileSwitchMenu(done);
}
function profileSwitchMenu(done){
  done=once(done);
  var before=srcKey(), active=profileLabel();
  var beforeOffice=(function(){try{return officeIdSeen()||'';}catch(e){return '';}})();
  var beforeSig=(function(){try{return lastTableSig();}catch(e){return '';}})();
  profSwitchWhy='';
  var btn=accountButton();
  if(!btn){ profSwitchWhy='אין כפתור חשבון'; log('👤 לא נמצא כפתור החשבון — סורקים את הפרופיל הפעיל'); done(false); return; }
  openAccountMenu(function(opened){    // v13.7: מנסה כמה טריגרים עד שהתפריט נפתח
    if(!opened){ profSwitchWhy='תפריט החשבון לא נפתח ('+accountTriggerCandidates().length+' מועמדים)'; log('👤 תפריט החשבון לא נפתח'); switchLog('תפריט לא נפתח · '+before); done(false); return; }
    // v13.27: התפריט פתוח *עכשיו* (בזמן סריקה — הכפתור בפאנל לא הצליח לפתוח אותו) — שומרים את מבנהו
    // ל-"JSON לניתוח", כדי לראות סוף-סוף מה יש בשורת המשרד ומי בה לחיץ.
    try{ var _mr=accountMenuRoot(); if(_mr){ gmSet('ysMenuDump', JSON.stringify({at:new Date().toLocaleTimeString('he-IL'), src:before, dump:menuDump(_mr), items:profileItems().map(function(x){ return {label:x.label,tag:x.el.tagName,cls:String(x.el.className||'').slice(0,60),targets:profileClickTargets(x.el,x.label).map(function(t){return t.tagName+'.'+String(t.className||'').slice(0,30);})}; })})); } }catch(e){}
  setTimeout(function(){
    var all=profileItems();
    // v13.19: "מי הפרופיל הפעיל" נקבע מהתפריט עצמו — השורה שלידה "לצפייה בפרופיל שלך" (מהצילום של
    // אייל, 15/09), לא מטקסט הכותרת: הכותרת מציגה "אייל שמול" בשני הפרופילים, ולכן הסינון לפי
    // active פסל תמיד את אותו פרופיל. נפילה: מה שנלמד לאזור הזה (byArea), ואז הכותרת כמו פעם.
    var current='', mroot=accountMenuRoot();
    // v13.22 (16/09: נלחץ "פ פמילי קרית ים" ולא הגיב — זה היה הנוכחי): הנוכחי = הפריט שחולק שורה עם
    // אלמנט החתימה — הפריט מכיל את החתימה, או שהשורה של החתימה (עד 3 אבות, לא השורש) מכילה את הפריט.
    var sig=accountMenuSig();
    if(sig){
      var srow=sig, su=0; while(srow.parentElement&&srow.parentElement!==mroot&&su<3){ srow=srow.parentElement; su++; }
      all.forEach(function(x){ if(current)return; try{
        if(x.el===sig||(x.el.contains&&x.el.contains(sig))||(srow!==mroot&&srow.contains&&srow.contains(x.el))) current=x.label;
      }catch(e){} });
    }
    // מטפסים מהפריט לשורה שלו — אבל לא עד שורש התפריט (הוא מכיל את הסימון תמיד)
    if(!current) all.forEach(function(x){ if(current)return; var pe=x.el, up=0; while(pe&&pe!==mroot&&up<3){ if(pe!==x.el&&/לצפי+ה בפרופיל/.test(pe.textContent||'')){ current=x.label; break; } pe=pe.parentElement||null; up++; } });
    // v13.23 (16/09 17:27, שוב "נלחץ פ פמילי קרית ים ולא הגיב"): החתימה "לצפייה בפרופיל שלך" יושבת
    //   *תמיד* על שורת החשבון האישי ("אייל שמול") — היא לא מסמנת את הפעיל. לכן: **מה שנלמד לאזור גובר**
    //   על החתימה. הנלמד הוא קבוצה (אותו משרד מופיע כ"פ פמילי קרית ים" בקריות וכ"רי/מקס פמילי קריות"
    //   בחיפה); השוואה אחרי הסרת אות-האווטאר ("פ "). כישלון-לחיצה מוסיף לקבוצה, הצלחה מוסיפה לאזור החדש.
    var stA=profStore(); stA.byArea=stA.byArea||{};
    var learned=byAreaSet(stA, before);
    if(learned.length){
      var hit=all.filter(function(x){ return inLabelSet(learned, x.label); });
      // v13.24: קבוצה שמתאימה ליותר מפריט אחד = ידע מורעל (20:00: כישלון-לחיצה לימד את המשרד כ"נוכחי"
      // בחיפה) — לא סומכים עליה, נופלים לחתימה/כותרת; הצלחה הבאה מחליפה את הקבוצה.
      if(hit.length===1) current=hit[0].label;
    }
    if(!current) current=active;
    var items=all.filter(function(x){return !current||normLabel(x.label)!==normLabel(current);});
    // v13.24: מה שכבר נלחץ בסריקה הזו ולא הגיב — לא לוחצים שוב; מנסים את האחר
    var untried=items.filter(function(x){ return !inLabelSet(swTried, x.label); });
    if(untried.length) items=untried;
    // נבחר ידנית פעם אחת? זה גובר על כל ניחוש (v9.7 — אחרי שיד2 הציג פריטי תפריט
    // משתנים: "עדכונים", "סמנו הכל כנקרא"...).
    var pinned=gmGet('ysProfileSecond','');
    if(pinned && (notProfile(pinned)||/\d/.test(pinned)||normLabel(pinned)===normLabel(current)||inLabelSet(learned,pinned))){ pinned=''; try{gmSet('ysProfileSecond','');}catch(e){} }  // v13.10: קיבוע-זבל — מבטלים · v13.21/23: גם קיבוע של הפרופיל הנוכחי/הנלמד
    if(pinned){
      var exact=items.filter(function(x){return x.label===pinned;});
      if(exact.length)items=exact;
    }
    // שומרים מה נראה בתפריט — כדי שאפשר יהיה לבחור, ולראות מרחוק מה יד2 מציג
    try{gmSet('ysProfCand',JSON.stringify(all.map(function(x){return x.label;}).slice(0,12)));}catch(e){}
    // מכירים כבר את שמות הפרופילים? הם קודמים לכל ניחוש מהתפריט.
    var known=(profStore().labels||[]).filter(function(l){return l&&l!==current;});
    if(known.length){
      var pref=items.filter(function(x){return known.indexOf(x.label)>-1;});
      if(pref.length)items=pref.concat(items.filter(function(x){return known.indexOf(x.label)===-1;}));
    }
    if(!items.length){ profSwitchWhy='אין פרופיל שני בתפריט ('+all.length+' פריטים)'; log('👤 לא נמצא פרופיל אחר בתפריט'); try{ closeAccountMenu(); }catch(e){} done(false); return; }
    // v13.19: התפריט הוא מקור האמת לשמות — מחליפים, לא צוברים (המאגר הישן צבר 1,603 "פרופילים":
    // כתובות, שמות, תאריכים — והם פסלו את כפתור החשבון עצמו). לא לומדים את טקסט הכותרת.
    var st=profStore(); st.labels=all.map(function(x){return x.label;}).filter(function(l){return !notProfile(l)&&!/\d/.test(l);}).slice(0,6);
    profSave(st);
    log('👤 מחליף פרופיל ל-'+items[0].label);
    swTried.push(items[0].label);
    try{ gmSet('ysSwitchAttemptAt', String(Date.now())); }catch(e){}   // v13.30: חותמת לראיה בדף הכניסה
    // v13.24: הלחיצה על האלמנט *הפנימי* של השורה (k-link / קישור / הטקסט עצמו) — המאזין של Kendo יושב
    // שם; אירוע על השורה החיצונית לא יורד אליו (בקריות "אייל שמול" נבחר כ-span פנימי ועבד, בחיפה
    // "רי/מקס פמילי קריות" נבחר כשורה חיצונית ולא הגיב).
    // v13.25 (20:19: גם היעד הפנימי "לא הגיב"): לא יודעים על איזה אלמנט בשורה יושב המאזין — לוחצים על
    // כל היעדים האפשריים בזה אחר זה (פנימי → השורה → ההורה → הסבא → כל צאצא עם סמן-יד), עם
    // בדיקת החלפה בין לבין. הלחיצה הראשונה שתופסת מסיימת.
    var targets=profileClickTargets(items[0].el, items[0].label), ti=0;
    var kbDone=false;
    var clickNext=function(){
      if(ti<targets.length){ var tg=targets[ti]; try{ realClick(tg); }catch(e){} switchLog('לחיצה '+(ti+1)+'/'+targets.length+' על '+tg.tagName+'.'+String(tg.className||'').slice(0,30)+' ← "'+items[0].label+'"'); ti++; return; }
      // v13.27: מיצינו לחיצות — מקלדת: חץ למטה עד שהפריט הממוקד הוא היעד, ואז Enter (מסלול Kendo)
      if(!kbDone){ kbDone=true; try{ keyboardPick(items[0].label); switchLog('מקלדת ← "'+items[0].label+'"'); }catch(e){} }
    };
    switchLog('פותח: '+before+' · נוכחי="'+current+'" · יעד="'+items[0].label+'" · פריטים='+all.map(function(x){return x.label;}).join('|'));
    // v13.29 (אייל 17/09: "המסך לא מתחלף — הוא רק נפתח לבחירת סניף"): לחיצה על שורת המשרד פותחת רשימת
    // סניפים, וצריך לחיצה שנייה על הסניף. תמונת התוויות הנראות לפני הלחיצה — כל תווית חדשה שמופיעה
    // אחריה היא מועמדת-סניף. מעדיפים סניף שנלמד לאזור אחר; אחרת הראשון.
    var baseLabels={}; try{ visibleLabelList().forEach(function(x){ baseLabels[normLabel(x.label)]=1; }); }catch(e){}
    var menuLabels=all.map(function(x){return x.label;});
    var otherAreaLabels=[]; try{ var stO=profStore(); Object.keys(stO.byArea||{}).forEach(function(a){ if(a!==before) otherAreaLabels=otherAreaLabels.concat(byAreaSet(stO,a)); }); }catch(e){}
    var branchPicked='', usedLearned=!!(learned.length && current && inLabelSet(learned,current));
    try{ clickNext(); }catch(e){ done(false); return; }
    var t0=Date.now(), tries=0, hrefBefore='', sigOnly=false; try{ hrefBefore=location.href; }catch(e){}
    (function wait(){
      // סימני הצלחה: (1) מפתח המקור (אזור) השתנה · (2) מזהה המשרד השתנה. v13.29: תשובת-טבלה חדשה לבדה
      // *אינה* הצלחה — הטבלה מתרעננת גם מדפדוף/מסננים (11:01: "הוחלף → area:6" מאזור 6 → ידע הפוך).
      var nowSrc=srcKey();
      var nowOffice=(function(){try{return officeIdSeen()||'';}catch(e){return '';}})();
      var nowSig=(function(){try{return lastTableSig();}catch(e){return '';}})();
      if(nowSrc!==before || (nowOffice&&beforeOffice&&nowOffice!==beforeOffice)){
        // v13.24: הצלחה *מחליפה* את הידע (לא מוסיפה) — מרפאת קבוצה שהורעלה מכישלון
        var st2=profStore(); st2.last=items[0].label; st2.byArea=st2.byArea||{};
        // v13.29: אם נבחר סניף — הוא התווית של האזור החדש (בתפריט של האזור הזה המשרד מופיע בשם הסניף)
        st2.byArea[nowSrc]=[branchPicked||items[0].label];
        // שני פריטים בלבד → האחר היה הפעיל באזור שממנו יצאנו
        if(all.length===2 && before && before!==nowSrc){ all.forEach(function(x){ if(normLabel(x.label)!==normLabel(items[0].label)) st2.byArea[before]=[x.label]; }); }
        profSave(st2);
        profSwitchWhy='';
        switchMark();   // v13.8: מתחיל קירור — לא מחליפים שוב מיד גם אם הדף נטען מחדש
        log('👤 הוחלף בהצלחה ל-'+items[0].label+' ('+nowSrc+')'); switchLog('✓ הוחלף '+before+' → '+nowSrc+(branchPicked?' דרך סניף "'+branchPicked+'"':'')+' (אחרי '+ti+' לחיצות'+(kbDone?'+מקלדת':'')+')');
        done(true); return;
      }
      if(nowSig&&nowSig!==beforeSig&&!sigOnly){ sigOnly=true; switchLog('טבלה התרעננה אבל המלאי לא התחלף — ממשיכים להמתין'); }
      // v13.29: רשימת סניפים שנפתחה אחרי הלחיצה על המשרד → בוחרים סניף
      if(!branchPicked){
        try{
          var fresh=visibleLabelList().filter(function(x){ var n=normLabel(x.label); return !baseLabels[n] && !inLabelSet(menuLabels,x.label) && n!==normLabel(active); });
          if(fresh.length){
            var want=fresh.filter(function(x){ return inLabelSet(otherAreaLabels,x.label); });
            var pick=(want[0]||fresh[0]);
            branchPicked=pick.label;
            switchLog('סניפים: '+fresh.map(function(x){return x.label;}).slice(0,6).join('|')+' → בוחר "'+pick.label+'"');
            try{ realClick(itemClickTarget(pick.el,pick.label)); }catch(e){}
            setTimeout(wait,1500); return;   // נותנים לסניף להיטען לפני היעד הבא
          }
        }catch(e){}
      }
      // v13.28: אחרי לחיצה — האם נפתח דיאלוג אישור / השתנתה הכתובת?
      try{ var dlg=switchDialogProbe(hrefBefore); if(dlg){ hrefBefore=location.href; } }catch(e){}
      // v13.25: כל שתי בדיקות (3ש׳) בלי שינוי — היעד הבא בשורה (לא אחרי בחירת סניף — מחכים לה)
      if(tries%2===1 && !branchPicked) clickNext();
      // תקרה כפולה: זמן *וגם* מספר נסיונות (מכשיר שנרדם מקפיא את השעון ותוקע את הלופ)
      if(++tries>=16 || Date.now()-t0>SWITCH_TIMEOUT_MS){
        profSwitchWhy='נלחץ "'+items[0].label+'" ולא הגיב · בתפריט: '+(gmGet('ysProfCand','[]')||'').slice(0,120);
        switchLog('✗ לא הגיב אחרי '+ti+' לחיצות'+(kbDone?'+מקלדת':'')+(branchPicked?' + סניף "'+branchPicked+'"':'')+' · src='+srcKey()+' office='+(officeIdSeen()||''));
        // v13.29: אם היעד נבחר על סמך ידע נלמד והלחיצה לא הגיבה — הידע היה שגוי (11:01 למד הפוך) → נמחק
        if(usedLearned && before){ try{ var stX=profStore(); if(stX.byArea){ delete stX.byArea[before]; profSave(stX); switchLog('ידע שגוי ל-'+before+' נמחק'); } }catch(e){} }
        // v13.22 · למידה מכישלון: פריט שנלחץ והמלאי לא השתנה הוא כמעט בוודאות הפרופיל *הנוכחי*
        // v13.24: רק כשאין ידע לאזור — כישלון שני באותו אזור לא מוסיף (זה מה שהרעיל את חיפה ב-20:00)
        else if(all.length>=2 && before && !byAreaSet(profStore(), before).length){ try{ var stF=profStore(); byAreaAdd(stF, before, items[0].label); profSave(stF); }catch(e){} }
        log('👤 ההחלפה לא נקלטה — ממשיכים עם מה שיש'); try{ closeAccountMenu(); }catch(e){} done(false); return;
      }
      setTimeout(wait,1500);
    })();
  },1200);
  });   // סוגר את openAccountMenu (v13.7)
}
// ===== auto loop — סריקה מלאה אוטומטית (זהה לידני, בלי מגע יד) =====
// v13.36 (אייל 27/09: "מסיים ולא עובר לפרופיל השני אוטומטית"): אחרי סריקה — אם הפרופיל השני לא נסרק
// ב-PAIR_MIN הדקות האחרונות, מחליפים אליו מיד (ההחלפה הישירה מרעננת, והקירור גורם לסריקה מיידית
// של הפרופיל החדש). כך שני האזורים טריים באותו סבב, ואין פינג-פונג: אחרי הזוג ממתינים כרגיל.
var PAIR_MIN=15;
function scanStampSave(src){ try{ var m=JSON.parse(localStorage.getItem('ysScanBySrc')||'{}')||{}; m[src||'?']=Date.now(); localStorage.setItem('ysScanBySrc',JSON.stringify(m)); }catch(e){} }
function pairDecision(src, stamps, now, active, enabled){
  if(!enabled||active)return false;
  var other=0; Object.keys(stamps||{}).forEach(function(k){ if(k!==src&&Number(stamps[k])>other) other=Number(stamps[k]); });
  return !other || (now-other) > PAIR_MIN*60000;
}
function afterAutoScan(){
  paused=false;
  // v13.44: סריקה שלא אספה כלום לא נחשבת "נסרק" — כך הזוג יחזור לפרופיל הזה בסבב הבא
  var src=srcKey(); if(lastScanMsg!=='אין נכסים') scanStampSave(src);
  var stamps={}; try{ stamps=JSON.parse(localStorage.getItem('ysScanBySrc')||'{}')||{}; }catch(e){}
  var act=userActive();
  if(pairDecision(src, stamps, Date.now(), act, dsEnabled()&&typeof fetch==='function')){
    log('🔁 סיימנו '+src+' — עוברים לפרופיל השני לסריקה מיידית');
    directSwitch(function(ok,why){ if(!ok){ log('לא הוחלף ('+why+') — ממתינים כרגיל'); scheduleNext(); } });
    return;
  }
  if(act) log('👤 המשתמש פעיל בלשונית — ההחלפה לפרופיל השני תחכה לסריקה הבאה');
  scheduleNext();
}
function waitScrape(attempt){
  attempt=attempt||0;
  if(attempt>30){log('rows never appeared');scheduleNext();return;}
  if(!latestApiTemplate()){ setTimeout(function(){waitScrape(attempt+1);},1000); return; } // ממתין שהטבלה/API ייטענו
  if(!privOwner()){ var _om=privOtherMsg(); log('⏸️ '+_om); lastScanMsg=_om; status('⏸️ '+_om); scheduleNext(); return; }   // v14.1
  paused=true; // חוסם ריענון אוטומטי בזמן הסריקה הארוכה
  swTried=[];   // v13.24: מחזור החלפה חדש — הניסיון השני של הסבב הזה לא יחזור על מה שלא הגיב
  log('auto full scan starting…');
  // v13.8: בתוך חלון הקירור (החלפה קרתה זה עתה, אולי הדף נטען מחדש) — לא מחליפים, סורקים.
  if(switchInCooldown()){ log('👤 קירור אחרי החלפה — סורקים את הפרופיל הנוכחי'); runFullScan(log, afterAutoScan); return; }
  // v13.29 (אייל 17/09: "זה קורה ישר אחרי שאני עובר לקרית ים"): כשאייל עובד בלשונית — לא נוגעים
  // בפרופיל (לא פותחים תפריט, לא מחליפים) — סורקים את מה שמולו. רק אחרי 10 דק׳ בלי מגע אמיתי.
  if(userActive()){ log('👤 המשתמש פעיל בלשונית — לא מחליפים פרופיל'); profSwitchNote=''; runFullScan(log, afterAutoScan); return; }
  // סירוגין בין הפרופילים: מחליפים ואז סורקים. בסריקה הבאה נחליף חזרה.
  profileSwitch(function(ok){
    // ההחלפה נכשלה? ניסיון שני (התפריט לפעמים נטען לאט), ואז מדווחים לשרת —
    // אחרת פרופיל אחד נסרק שוב ושוב ואיש לא יודע (אייל: "לא סורק את היוזר השני").
    if(ok){ profSwitchNote=''; runFullScan(log, afterAutoScan); return; }
    setTimeout(function(){
      profileSwitch(function(ok2){
        profSwitchNote = ok2 ? '' : (' · ⚠️ החלפת פרופיל: '+(profSwitchWhy||'נכשלה'));
        runFullScan(log, afterAutoScan);
      });
    }, 3000);
  });
}
function scheduleNext(){
  if(paused){setTimeout(scheduleNext,60000);return;}
  if(isActive()){
    var d=rDelay();log('next reload in '+(d/60000).toFixed(1)+' min');
    setTimeout(function(){if(paused){scheduleNext();return;}log('reloading now');location.reload();},d);
  }else{
    log('💤 מחוץ לשעות הפעילות. ישן עד '+nextActive().toLocaleString());sleepCheck();
  }
}
function sleepCheck(){
  setTimeout(function(){if(isActive()){log('☀️ מתעורר, מרענן');location.reload();}else sleepCheck();},CHECK_MIN*60000);
}

// ===== init (deferred — the script itself starts at document-start for the tap) =====
// ===== קצב אנושי (v8.1) =====
// רצף בקשות במרווח אחיד הוא מה שמסגיר מכונה. כאן: רוב ההמתנות קצרות, אחת מכל כמה
// ארוכה בהרבה ("הסחת דעת"), וכל 8-14 בקשות יש הפסקה אמיתית של חצי דקה עד דקה וחצי.
var _gapN=0, _gapNext=8+Math.floor(Math.random()*7);
function humanGap(base, spread){
  var d = base + Math.random()*spread;
  if(Math.random()<0.18) d *= 2.5+Math.random()*3.5;          // עצירה קצרה באמצע
  if(++_gapN >= _gapNext){                                     // הפסקה ארוכה, במרווחים לא קבועים
    _gapN=0; _gapNext=8+Math.floor(Math.random()*7);
    d += 25000+Math.random()*65000;
  }
  return Math.round(d);
}
// כמות משתנה בכל ריצה — מספר קבוע של שליפות בכל סריקה הוא חתימה בפני עצמו
function jitterCap(cap){ return Math.max(3, Math.round(cap*(0.6+Math.random()*0.4))); }
// ערבוב — סדר קבוע של משרדים גם הוא חתימה (סניפי Family נשארים ראשונים)
function shuffle(arr){
  var a=arr.slice();
  for(var i=a.length-1;i>0;i--){ var j=Math.floor(Math.random()*(i+1)); var t=a[i];a[i]=a[j];a[j]=t; }
  return a;
}
// ===== סורק בלעדיות משרדים (2×יום: רנדומלי 08-09 + 17-18) =====
// השיטה (אומתה 22/7 בפרויקט הזחילה): דפי משרד/סוכן ציבוריים → __NEXT_DATA__ → isAssetExclusive.
// התזמון רץ בטאב פלוס (פתוח כל היום); בשעה שנקבעה נפתח טאב רקע ל-www שסורק, שולח (feed=daily) ונסגר.
// מדריך המשרדים של הקריות — הסורק מגלה ממנו את כל המשרדים בכל סריקה (משרד חדש נכנס אוטומטית)
var EXCL_DIRECTORY='https://www.yad2.co.il/realestate/agencies?region=5&area=6';
// שלושת דפי הסוכנות של רימקס Family (אייל, 24/08). נתוני המשרד עצמו נשאבים מהם בלבד,
// והם תמיד נסרקים — גם אם גילוי המדריך נכשל וגם אם נגמרה תקרת המשרדים לריצה.
var FAMILY_IDS=['5625538','5628636','8532791'];
function isFamId(id){return FAMILY_IDS.indexOf(String(id||''))>-1;}
var EXCL_OFFICES=FAMILY_IDS.map(function(id){return {id:Number(id),name:'Re/max Family'};}); // רשת ביטחון
var EXCL_FLAG='ysExclScan';
var EXCL_FAM_FLAG='famonly';   // סריקת שלושת סניפי Family בלבד (כפתור ייעודי)
// חילוץ משרדים מדף המדריך: עוגני agency/{id} + שם המשרד מתוך הכרטיס (השורה העברית הארוכה בטקסט העוגן)
function exclParseDirectory(html){
  var out={},m,re=/<a[^>]+href="[^"]*\/realestate\/agency\/(\d+)[^"]*"[^>]*>([\s\S]*?)<\/a>/g;
  while((m=re.exec(String(html)))){
    var id=m[1];
    var txt=m[2].replace(/<[^>]*>/g,'\n');
    var name='';
    // שם המשרד = השורה הראשונה בכרטיס שנראית כשם (2-60 תווים, מכילה אותיות, לא מונה כמו "12 נכסים")
    txt.split(/\n+/).map(function(s){return htmlDecode(s).replace(/\s+/g,' ').trim();}).forEach(function(line){
      if(!name&&line.length>=2&&line.length<=60&&/[֐-׿A-Za-z]/.test(line)&&!/^\d/.test(line)&&!/נכסים|מודעות למכירה|מודעות להשכרה/.test(line))name=line;
    });
    if(!out[id])out[id]={id:Number(id),name:name||('משרד '+id)};
    else if(out[id].name.indexOf('משרד ')===0&&name)out[id].name=name;
  }
  // גיבוי: מזהים שמופיעים ב-HTML בלי עוגן תקני
  var re2=/\/realestate\/agency\/(\d+)/g;
  while((m=re2.exec(String(html)))){if(!out[m[1]])out[m[1]]={id:Number(m[1]),name:'משרד '+m[1]};}
  return Object.keys(out).map(function(k){return out[k];});
}
// גילוי כל המשרדים מהמדריך (מעומד) — עד שאין מזהים חדשים. done(offices, dirDiag)
function exclDiscoverOffices(fetchFn,done){
  var all={},page=1,perPage=[]; // perPage: כמה מזהים חדשים כל עמוד תרם (דיאגנוסטיקה: המדריך מעומד באמת? נגמר מוקדם?)
  function fin(){
    // גם אם המדריך לא החזיר אותם (או נחסם) — שלושת סניפי Family נכנסים תמיד, ובראש הרשימה
    FAMILY_IDS.forEach(function(id){ if(!all[id]) all[id]={id:Number(id),name:'Re/max Family'}; });
    var list=Object.keys(all).map(function(k){return all[k];});
    var fam=list.filter(function(o){return isFamId(o.id);});
    var rest=shuffle(list.filter(function(o){return !isFamId(o.id);}));   // סדר משתנה בכל ריצה
    list=fam.concat(rest);
    done(list,{pages:perPage.length,perPage:perPage,total:list.length,fam:FAMILY_IDS.length});
  }
  (function next(){
    fetchFn(EXCL_DIRECTORY+'&page='+page).then(function(html){
      var found=exclParseDirectory(html),fresh=0,info=exclDirInfo(html);
      found.forEach(function(o){
        if(!all[o.id]){all[o.id]=o;fresh++;}
        var x=info[o.id]; if(x){ if(x.main)all[o.id].main=1; if(x.count>(all[o.id].count||0))all[o.id].count=x.count; }
      });
      perPage.push(fresh);
      if(fresh&&page<30){page++;setTimeout(next,humanGap(1300,1500));}
      else fin();
    }).catch(fin);
  })();
}
// v16.1 (03/12, אייל: "כן תבנה את א"): המדריך של יד2 קיבל בלוק 'משרדי תיווך נוספים' ומחזיר ~180 משרדים
// במקום ~21 — אף סבב לא הסתיים ונפתחה ריצה מלאה בכל שעה. עכשיו כל סבב (בוקר/ערב) הוא תוכנית קבועה וסגורה:
// Family + עד 24 ראשיים (ממותגים בראש המדריך, ואחריהם הגדולים) + 6 קטנים מהתור, הוותיק ביותר ראשון.
// גילוי המדריך (עד 30 עמודים) — פעם ביום; המשכים והערב עובדים מהרשימה השמורה.
var OFF_REG_KEY='ysOffReg', OFF_PLAN_KEY='ysOffPlan', OFF_MAIN_MAX=24, OFF_SMALL_PER_ROUND=6, OFF_BIG=20, OFF_MAIN_DAYS=7, OFF_FORGET_DAYS=45;
// לכל משרד: main = מופיע לפני הכותרת 'משרדי תיווך נוספים', count = 'N נכסים מתאימים לך' בכרטיס
function exclDirInfo(html){
  var h=String(html).replace(/<script[\s\S]*?<\/script>/g,'');
  var cut=h.search(/משרדי תיווך נוספים/), out={}, m;
  var re=/<a[^>]+href="[^"]*\/realestate\/agency\/(\d+)[^"]*"[^>]*>([\s\S]*?)<\/a>/g;
  while((m=re.exec(h))){
    var c=/(\d[\d,]*)\s*נכסים/.exec(htmlDecode(m[2].replace(/<[^>]*>/g,' ')));
    var x=out[m[1]]||(out[m[1]]={main:0,count:0});
    if(cut>-1&&m.index<cut)x.main=1;
    if(c)x.count=Math.max(x.count,Number(c[1].replace(/,/g,'')));
  }
  return out;
}
function offReg(){ try{return JSON.parse(gmGet(OFF_REG_KEY,'null'))||{disc:'',o:{}};}catch(e){return {disc:'',o:{}};} }
function offRegSave(reg){ gmSet(OFF_REG_KEY,JSON.stringify(reg)); }
// מיזוג הגילוי למרשם. list כולל תמיד את Family — גילוי שהחזיר רק אותם נכשל, ולא נחשב 'בוצע היום'
function offRegMerge(reg,list,now){
  var real=0;
  list.forEach(function(o){
    if(isFamId(o.id))return; real++;
    var x=reg.o[o.id]||(reg.o[o.id]={t:0});
    if(o.name&&(!x.name||o.name.indexOf('משרד ')!==0))x.name=o.name;
    if(o.count)x.n=o.count;
    if(o.main)x.mt=now;
    x.s=now;
  });
  if(real){
    reg.disc=exclDayStr(now);
    Object.keys(reg.o).forEach(function(id){ if(now-(reg.o[id].s||0)>OFF_FORGET_DAYS*86400000)delete reg.o[id]; });
  }
  return real;
}
function offPlanBuild(reg,now){
  var all=Object.keys(reg.o).map(function(id){var x=reg.o[id];return {id:Number(id),name:x.name||('משרד '+id),n:x.n||0,t:x.t||0,main:(now-(x.mt||0))<OFF_MAIN_DAYS*86400000?1:0};});
  var big=all.filter(function(o){return o.main||o.n>=OFF_BIG;}).sort(function(a,b){return b.main-a.main||b.n-a.n||a.id-b.id;});
  var main=big.slice(0,OFF_MAIN_MAX), inMain={}; main.forEach(function(o){inMain[o.id]=1;});
  var small=all.filter(function(o){return !inMain[o.id];}).sort(function(a,b){return a.t-b.t||b.n-a.n||a.id-b.id;}).slice(0,OFF_SMALL_PER_ROUND);
  var pick=function(o){return {id:o.id,name:o.name};};
  return {date:exclDayStr(now),total:all.length,main:main.length,small:small.length,list:EXCL_OFFICES.map(pick).concat(shuffle(main).map(pick),small.map(pick))};
}
function offPlanGet(now){ var p=null; try{p=JSON.parse(gmGet(OFF_PLAN_KEY,'null'));}catch(e){} return p&&p.date===exclDayStr(now)&&p.list&&p.list.length?p:null; }
// נרשם בתחילת כל ניסיון — משרד שנחסם/נכשל לא נתקע בראש התור
function offMark(id,now){ if(isFamId(id))return; var reg=offReg(); if(reg.o[id]){reg.o[id].t=now;offRegSave(reg);} }
// done(offices, dirDiag): תוכנית קיימת → בלי בקשות; גילוי כבר בוצע היום → תוכנית מהמרשם; אחרת גילוי
function offPlanFor(fetchFn,done){
  var now=Date.now(),pl=offPlanGet(now);
  function go(p,d){ done(p.list.slice(),Object.assign({plan:1,total:p.total,main:p.main,small:p.small},d||{})); }
  if(pl){ go(pl,{resume:1}); return; }
  function build(reg,d){
    var p=offPlanBuild(reg,Date.now());
    if(p.main+p.small)gmSet(OFF_PLAN_KEY,JSON.stringify(p));
    go(p,d);
  }
  var reg=offReg();
  if(reg.disc===exclDayStr(now)){ build(reg); return; }
  exclDiscoverOffices(fetchFn,function(list,d){
    var rg=offReg(); offRegMerge(rg,list||[],Date.now()); offRegSave(rg); build(rg,{pages:d&&d.pages,perPage:d&&d.perPage});
  });
}
try{window.__ysOff={info:exclDirInfo,merge:offRegMerge,plan:offPlanBuild,planFor:offPlanFor,mark:offMark,reg:offReg};}catch(e){}
function gmGet(k,d){try{if(typeof GM_getValue==='function'){var v=GM_getValue(k);return v===undefined?d:v;}}catch(e){}try{var s=localStorage.getItem('gm_'+k);return s===null?d:s;}catch(e){return d;}}
function gmSet(k,v){try{if(typeof GM_setValue==='function'){GM_setValue(k,v);return;}}catch(e){}try{localStorage.setItem('gm_'+k,v);}catch(e){}}
// v15.7 (24/11, אייל: "הלפטופ רץ, יש שם ג'יבריש"): הזיכרון יובא מהמק ללפטופ דרך הגיבוי של Tampermonkey,
// והעברית שבו התקלקלה (UTF-8 שנקרא כ-Latin-1/Windows-1252). משחזרים בעלייה, לפני שסריקה קוראת אותו —
// אחרת תיאורים ותגיות שבורים נשלחים לאפי. מחרוזת שאי אפשר לשחזר מתרוקנת (לא נשלחת שבורה).
var MOJI_RE=/[Ã×][\u0080-¿Œ-Ÿˆ˜–-›€™]/g;
var MOJI_CP={0x20ac:0x80,0x201a:0x82,0x0192:0x83,0x201e:0x84,0x2026:0x85,0x2020:0x86,0x2021:0x87,0x02c6:0x88,0x2030:0x89,0x0160:0x8a,0x2039:0x8b,0x0152:0x8c,0x017d:0x8e,0x2018:0x91,0x2019:0x92,0x201c:0x93,0x201d:0x94,0x2022:0x95,0x2013:0x96,0x2014:0x97,0x02dc:0x98,0x2122:0x99,0x0161:0x9a,0x203a:0x9b,0x0153:0x9c,0x017e:0x9e,0x0178:0x9f};
var MOJI_KEYS=['ysNpFeat','ysFeat','ysExclLog','ysNav','ysExclRun','ysExclLease','ysSwitchLog','ysProfileSecond','ysProfCand','ysMenuDump','ysNpOther','ysGal','ysNpPhones'];
function mojiDecode(s){   // תווים → בייטים → UTF-8. null כשזה לא UTF-8 תקין
  var b=[], i, c;
  for(i=0;i<s.length;i++){ c=s.charCodeAt(i); if(c<256)b.push(c); else if(MOJI_CP[c])b.push(MOJI_CP[c]); else return null; }
  var out='', n=b.length, x, cp, need;
  for(i=0;i<n;){
    x=b[i++];
    if(x<0x80){ out+=String.fromCharCode(x); continue; }
    if(x>=0xc2&&x<=0xdf){ cp=x&0x1f; need=1; } else if(x>=0xe0&&x<=0xef){ cp=x&0x0f; need=2; } else if(x>=0xf0&&x<=0xf4){ cp=x&0x07; need=3; } else return null;
    while(need--){ if(i>=n||(b[i]&0xc0)!==0x80)return null; cp=(cp<<6)|(b[i++]&0x3f); }
    out+= cp>0xffff ? String.fromCharCode(0xd800+((cp-0x10000)>>10),0xdc00+((cp-0x10000)&0x3ff)) : String.fromCharCode(cp);
  }
  return out;
}
function mojiFix(s){
  if(typeof s!=='string'||!s)return s;
  var lead=(s.match(/[\u00c3\u00d7]/g)||[]).length; if(!lead)return s;
  var hits=(s.match(MOJI_RE)||[]).length;
  if(hits){ var d=mojiDecode(s); if(d!==null)return d; }
  return (lead>=5 && lead/s.length>0.15)?'':s;   // רצף של × ואי אפשר לשחזר = טקסט שבור; מעט = טקסט רגיל ('3×4')
}
function mojiWalk(v){
  if(typeof v==='string')return mojiFix(v);
  if(Array.isArray(v))return v.map(mojiWalk).filter(function(x){return x!=='';});
  if(v&&typeof v==='object'){ var o={}; Object.keys(v).forEach(function(k){ o[k]=mojiWalk(v[k]); }); return o; }
  return v;
}
function mojiRepair(get,set){
  var n=0;
  MOJI_KEYS.forEach(function(k){
    try{
      var raw=get(k); if(typeof raw!=='string'||!raw)return;
      if(!/[\u00c3\u00d7]/.test(raw))return;
      var out, j=null; try{ j=JSON.parse(raw); }catch(e){}
      out=(j&&typeof j==='object')?JSON.stringify(mojiWalk(j)):mojiFix(raw);
      if(out!==raw){ set(k,out); n++; }
    }catch(e){}
  });
  return n;
}
try{ var __mojiN=mojiRepair(function(k){return gmGet(k,'');},gmSet); if(__mojiN)console.log('[yad2-sync] תוקן טקסט שבור בזיכרון: '+__mojiN+' מפתחות'); }catch(e){}
try{ window.__ysMoji={fix:mojiFix,walk:mojiWalk,repair:mojiRepair}; }catch(e){}
// לוח זמנים יומי: רגע רנדומלי בחלון 08-09 ורגע רנדומלי בחלון 17-18 (rnd מוזרק לבדיקות)
function exclSchedule(dayStr,rnd){
  rnd=rnd||Math.random;
  var d=new Date(dayStr+'T00:00:00');
  var m=new Date(d);m.setHours(8,0,0,0);
  var e=new Date(d);e.setHours(17,0,0,0);
  return {date:dayStr,m:{t:m.getTime()+Math.floor(rnd()*3600000),done:false},e:{t:e.getTime()+Math.floor(rnd()*3600000),done:false}};
}
function exclDayStr(now){var d=new Date(now);var p=function(n){return (n<10?'0':'')+n;};return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate());}
// אילו סריקות הגיע זמנן (כולל השלמה אם הדפדפן היה סגור בחלון — catch-up); שתיהן יחד = סריקה אחת שמסמנת את שתיהן
function exclDue(state,now){
  var due=[];
  if(state&&state.m&&!state.m.done&&now>=state.m.t)due.push('m');
  if(state&&state.e&&!state.e.done&&now>=state.e.t)due.push('e');
  return due;
}
function exclLoadState(now){
  var day=exclDayStr(now);
  var st=null;try{st=JSON.parse(gmGet('ysExclSched','null'));}catch(e){}
  if(!st||st.date!==day){st=exclSchedule(day);gmSet('ysExclSched',JSON.stringify(st));}
  return st;
}
function exclSaveState(st){gmSet('ysExclSched',JSON.stringify(st));}
// __NEXT_DATA__ מתוך HTML (regex — בלי DOMParser, ניתן לבדיקה ב-node)
function exclParseNextData(html){
  var m=String(html).match(/<script id="__NEXT_DATA__"[^>]*>([\s\S]*?)<\/script>/);
  if(!m)return null;
  try{return JSON.parse(m[1]);}catch(e){return null;}
}
// מאתר את מערכי המודעות בכל מקום ב-JSON (אובייקטים עם token+price+address) — איחוד לפי token
function exclFindListings(nd){
  var out={},n=0;
  (function walk(o,d){
    if(!o||typeof o!=='object'||d>8)return;
    if(Array.isArray(o)){
      o.forEach(function(x){
        if(x&&typeof x==='object'&&x.token&&x.address&&(x.price!==undefined)){if(!out[x.token]){out[x.token]=x;n++;}}
        else walk(x,d+1);
      });
    }else{for(var k in o)walk(o[k],d+1);}
  })(nd,0);
  return Object.keys(out).map(function(t){return out[t];});
}
// מודעה מ-__NEXT_DATA__ (המודל המאומת) → שורת ייבוא. בלעדיות בלבד (inProperty.isAssetExclusive)
// כתובת התמונה הראשונה של מודעת משרד. המבנה של יד2 משתנה בין גרסאות, ולכן:
// קודם מפתחות מוכרים, ואם אין — הכתובת הראשונה בפריט שנראית כמו קובץ תמונה.
// ⚠️ אפס בקשות נוספות ליד2 — הכל מתוך ה-JSON שכבר נקרא.
// v13.39 (06/10, בקשת צ'אט "דף קונה"): כל כתובות התמונות של המודעה, לפי הסדר, בלי כפילויות, עד 30.
// אותם מקורות כמו itemImage (it.images / it.images.images / it.metaData.images / cover) — אפס בקשות נוספות.
var ITEM_IMAGES_MAX=30;
function itemImages(it){
  var out=[], seen={};
  function add(v){
    if(out.length>=ITEM_IMAGES_MAX||v==null)return;
    if(typeof v==='object'){ v=(typeof v.src==='string')?v.src:(typeof v.url==='string')?v.url:''; }
    v=String(v||'').trim();
    if(!/^https?:\/\//.test(v)||seen[v])return;
    seen[v]=1; out.push(v);
  }
  function addAll(a){ if(Array.isArray(a)) for(var i=0;i<a.length;i++) add(a[i]); }
  try{
    it=it||{};
    add(it.coverImage); add(it.cover_image); add(it.mainImage);
    var md=it.metaData||{};
    add(md.coverImage);
    addAll(md.images);
    if(Array.isArray(it.images)) addAll(it.images);
    else if(it.images&&typeof it.images==='object') addAll(it.images.images);
  }catch(e){}
  return out;
}
// v13.40 (07/10, אייל — אפשרות 1): הגלריה המלאה נמצאת רק בדף המודעה, לא בדף המשרד. הסורק כבר
// פותח דפי מודעות בשביל שם הסוכן (fetchItemAgents) — באותו רגע שומרים גם את כל התמונות, בלי בקשה
// נוספת. נשמר באחסון של Tampermonkey (בלי מגבלת 5MB של localStorage) ומוחל על כל שורה לפני השליחה,
// כדי שסריקה הבאה (תמונה אחת מדף המשרד) לא תדרוס את הגלריה באפליקציה.
// GALLERY_BACKFILL=false: לא פותחים דפים *בשביל* תמונות. true = משלים מודעות ישנות בתוך אותה תקרה
// (ITEM_AGENTS_PER_SCAN), בעדיפות אחרונה — יותר בקשות ליד2 מהיום, לכן כבוי עד החלטה של אייל.
// v13.41 (07/10, אייל: "תפעיל השלמה רק לנכסי פמילי" — לקראת אתר נכסים שיציג את כל נכסי המשרד):
// השלמה לסניפי Family בלבד (כ-470 מודעות, בתוך אותה תקרה — כיומיים ואז רק חדשות). שת"פ נשאר כבוי.
var GAL_KEY='ysGal', GAL_MAX_ENTRIES=4000, GALLERY_BACKFILL=false, GALLERY_BACKFILL_FAMILY=true;
// v15.4: דף שנפתח עם פחות מ-2 תמונות (מודעה שהועלתה עם תמונה אחת והתמונות נוספו אחר כך) לא נחשב 'גמור' לתמיד —
// נפתח שוב אחרי GAL_RETRY_DAYS, עד GAL_RETRY_MAX פתיחות בסך הכל, באותה תקרה ובעדיפות האחרונה
var GAL_RETRY_DAYS=3, GAL_RETRY_MAX=4;
// v15.6 (23/11, אייל: "תמונות שעודכנו ביד2 נשארות ישנות באפי ובאתר" → "כן תבנה את שתיהן"): גלריה גמורה
// של סניף Family נפתחת שוב (1) כשהתמונה הראשית בדף המשרד לא בגלריה השמורה ולא זו שנראתה ברענון הקודם,
// (2) כשהגלריה בת יותר מ-GAL_REFRESH_DAYS. בתוך אותה תקרה, עם מכסה לכל משרד בכל סריקה.
var GAL_REFRESH_DAYS=14, GAL_REFRESH_COVER_PER_SCAN=2, GAL_REFRESH_AGE_PER_SCAN=1;
function imgBase(u){ return String(u||'').split('?')[0].split('#')[0].split('/').pop(); }
// 'cover' | 'age' | ''
function galStaleWhy(e, row, now){
  if(!e||!e.u||e.u.length<2)return '';
  var cov=imgBase(row&&row.image);
  if(cov && cov!==e.c && !e.u.some(function(u){return imgBase(u)===cov;})) return 'cover';
  if((now-(e.t||0)) > GAL_REFRESH_DAYS*86400000) return 'age';
  return '';
}
function galIsDone(e, row, now){
  if(((row&&row.images&&row.images.length)||0)>1) return true;
  if(!e) return false;
  if(e.u&&e.u.length>1) return true;
  return (e.n||1)>=GAL_RETRY_MAX || (now-(e.t||0)) < GAL_RETRY_DAYS*86400000;
}
// v14.4 (20/10, אייל: 'למה לא מופיע מעלית?'): המאפיינים מסעיף "מה יש בנכס" בדף המודעה (inProperty.include*),
// מאותו דף שהסורק כבר פותח — נשמרים ב-GM (שורדים מחיקת נתוני אתר) ומתווספים לתגיות של השורה. רק 'כן' נספר.
// השלמה לסניפי Family: מודעה שעוד לא נקראו לה מאפיינים נפתחת בתוך אותה תקרה (FEAT_BACKFILL_FAMILY).
var FEAT_KEY='ysFeat', FEAT_MAX_ENTRIES=6000, FEAT_BACKFILL_FAMILY=true, FEAT_BACKFILL_ALL=true;   // ALL = גם שת"פ (אייל 20/10)
var FEAT_NAMES={includeElevator:'מעלית',includeSecurityRoom:'ממ"ד',includeBalcony:'מרפסת',includeParking:'חניה',
  includeWarehouse:'מחסן',includeAirconditioner:'מיזוג',includeBoiler:'דוד שמש',includeAccessibility:'גישה לנכים',
  includeBars:'סורגים',includeRenovated:'משופצת',includeTadiran:'מזגן תדיראן',includeFurniture:'ריהוט'};
function featLoad(){ try{ return JSON.parse(gmGet(FEAT_KEY,'{}'))||{}; }catch(e){ return {}; } }
function featSave(g){
  try{
    var keys=Object.keys(g);
    if(keys.length>FEAT_MAX_ENTRIES){
      keys.sort(function(a,b){return ((g[a]&&g[a].t)||0)-((g[b]&&g[b].t)||0);});
      keys.slice(0,keys.length-FEAT_MAX_ENTRIES).forEach(function(k){delete g[k];});
    }
    gmSet(FEAT_KEY, JSON.stringify(g));
  }catch(e){}
}
// null = הדף בלי "מה יש בנכס" (חסום/אחר) — לא נשמר; [] = נקרא ואין אף 'כן'
function itemFeatures(html, tok){
  var nd=exclParseNextData(html); if(!nd)return null;
  var mine=null, first=null;
  (function walk(o,d){
    if(mine||!o||typeof o!=='object'||d>12)return;
    if(Array.isArray(o)){o.forEach(function(x){walk(x,d+1);});return;}
    var ip=o.inProperty;
    if(ip&&typeof ip==='object'&&Object.keys(ip).some(function(k){return /^include/.test(k);})){
      if(tok&&String(o.token||'')===String(tok)){ mine=ip; return; }
      if(!first)first=ip;
    }
    for(var k in o)walk(o[k],d+1);
  })(nd,0);
  var ip=mine||first; if(!ip)return null;
  var out=[];
  Object.keys(FEAT_NAMES).forEach(function(k){ if(ip[k]===true)out.push(FEAT_NAMES[k]); });
  return out;
}
function applyFeatures(rows, fs){
  fs=fs||featLoad();
  (rows||[]).forEach(function(r){
    var tok=String(r.link||'').split('/').pop(), e=fs[tok];
    if(!e||!e.x||!e.x.length)return;
    var cur=String(r.tags||'').split(';').map(function(t){return t.trim();}).filter(Boolean);
    e.x.forEach(function(f){ if(cur.indexOf(f)<0)cur.push(f); });
    r.tags=cur.join(';');
  });
}
function galLoad(){ try{ return JSON.parse(gmGet(GAL_KEY,'{}'))||{}; }catch(e){ return {}; } }
function galSave(g){
  try{
    var keys=Object.keys(g);
    if(keys.length>GAL_MAX_ENTRIES){
      keys.sort(function(a,b){return ((g[a]&&g[a].t)||0)-((g[b]&&g[b].t)||0);});
      keys.slice(0,keys.length-GAL_MAX_ENTRIES).forEach(function(k){delete g[k];});
    }
    gmSet(GAL_KEY, JSON.stringify(g));
  }catch(e){}
}
// תמונות המודעה מדף המודעה: האובייקט עם ה-token של המודעה קודם; אחרת מערך images הארוך ביותר
// שלא שייך למודעה אחרת (דף מודעה מכיל גם "מודעות דומות" עם token משלהן — אותן מדלגים).
function itemPageImages(html, tok){
  var nd=null; try{ nd=exclParseNextData(html); }catch(e){}
  if(!nd)return [];
  var byTok=null, best=[];
  (function walk(o,d,anc){
    if(byTok||!o||typeof o!=='object'||d>14)return;
    if(Array.isArray(o)){ for(var i=0;i<o.length;i++)walk(o[i],d+1,anc); return; }
    var own=(typeof o.token==='string'&&o.token)?o.token:anc;
    if(tok&&o.token===tok){ var a=itemImages(o); if(a.length>1){ byTok=a; return; } }
    if((!own||own===tok)&&Array.isArray(o.images)){ var b=itemImages({images:o.images}); if(b.length>best.length)best=b; }
    for(var k in o){ if(o[k]&&typeof o[k]==='object')walk(o[k],d+1,own); }
  })(nd,0,'');
  return byTok||best;
}
// מחיל גלריות שמורות על שורות לפני שליחה (רק כשהשמורה ארוכה מהקיימת); image לא משתנה
function applyGallery(rows, g){
  g=g||galLoad(); var n=0;
  (rows||[]).forEach(function(r){
    var tok=String((r&&r.link)||'').split('/').pop();
    var e=tok&&g[tok];
    if(e&&e.u&&e.u.length>((r.images&&r.images.length)||0)){ r.images=e.u.slice(0,ITEM_IMAGES_MAX); n++; }
  });
  return n;
}
function itemImage(it){
  try{
    var direct=[it.coverImage, it.cover_image, it.mainImage,
      it.metaData&&it.metaData.coverImage, it.metaData&&it.metaData.images&&it.metaData.images[0],
      it.images&&(it.images[0]||it.images.images&&it.images.images[0])];
    for(var i=0;i<direct.length;i++){
      var v=direct[i];
      if(typeof v==='string'&&/^https?:\/\//.test(v))return v;
      if(v&&typeof v==='object'&&typeof v.src==='string')return v.src;
      if(v&&typeof v==='object'&&typeof v.url==='string')return v.url;
    }
    var found='';
    (function walk(o,d){
      if(found||!o||typeof o!=='object'||d>6)return;
      if(Array.isArray(o)){o.forEach(function(x){walk(x,d+1);});return;}
      for(var k in o){
        if(found)return;
        var v=o[k];
        if(typeof v==='string'){
          if(/^https?:\/\/[^\s"']+\.(?:jpe?g|png|webp)/i.test(v)&&!/logo|icon|sprite|avatar/i.test(v))found=v;
        } else walk(v,d+1);
      }
    })(it,0);
    return found;
  }catch(e){ return ''; }
}
function exclMapItem(it){
  it=it||{};var a=it.address||{};
  var g=function(o,k){return (o&&o[k]&&o[k].text!==undefined)?String(o[k].text):'';};
  var det=it.additionalDetails||{};
  var tags=(it.tags||[]).map(function(t){return t&&t.name?String(t.name):'';}).filter(Boolean).join(';');
  return{
    image:itemImage(it),
    images:itemImages(it), // v13.39 (06/10, דף קונה): כל תמונות המודעה
    agent:'',city:g(a,'city'),neighborhood:g(a,'neighborhood'),street:g(a,'street'),
    homeNum:(a.house&&a.house.number!=null)?String(a.house.number):'',
    type:(det.property&&det.property.text)?String(det.property.text):'',
    rooms:det.roomsCount!=null?String(det.roomsCount):'',sqm:det.squareMeter!=null?String(det.squareMeter):'',
    price:it.price!=null?String(it.price):'',tags:tags,
    link:'https://www.yad2.co.il/realestate/item/'+it.token,description:'',phone:''
  };
}
function exclIsExclusive(it){return !!(it&&it.inProperty&&it.inProperty.isAssetExclusive===true);}
// ===== סוכן אמיתי לכל מודעה (v6.0) =====
// "שם סוכן אמיתי" = לא ריק, לא 'משרד', לא '(לא משויך)', ולא שם המשרד עצמו — כי מה שמעניין זה מי הסוכן.
function isRealAgent(name, officeName){
  var s=String(name||'').trim();
  if(!s||s.length<2)return false;
  // ⚠️ בלי \b — ב-JS גבול-מילה לא עובד על עברית (אות עברית אינה \w). 'משרד' / 'משרד 4723809' = מציין-מקום.
  if(/^משרד(\s*\d+)?$/.test(s)||/\(לא משויך\)/.test(s)||/^סוכן \d+$/.test(s))return false;
  var o=String(officeName||'').trim();
  if(o && (s===o || s.indexOf(o)===0))return false;   // "מגה נדל"ן" כשם סוכן = בעצם המשרד
  return true;
}
var AGENT_CACHE_KEY='yad2_agents_v1';
function agentCache(){try{return JSON.parse(localStorage.getItem(AGENT_CACHE_KEY)||'{}');}catch(e){return {};}}
function agentCacheSave(c){try{localStorage.setItem(AGENT_CACHE_KEY,JSON.stringify(c));}catch(e){}}
// שם+טלפון הסוכן מדף המודעה הציבורי: מחפשים בכל ה-JSON אובייקט שנראה כמו "כרטיס סוכן"
// (שם + טלפון, ובונוס למספר רישיון) ומדלגים על כרטיס המשרד. מחזיר {a:שם, p:טלפון}.
function parseItemAgent(html, officeName){
  var nd=exclParseNextData(html); var best=null;
  var nameKey=/^(name|fullName|full_name|contactName|agentName|customerName|title)$/i;
  var phoneKey=/(phone|mobile|cell|tel)/i;
  var licKey=/(licen[cs]e|licenseNumber|license_number|rishayon)/i;
  function consider(o){
    var nm='',ph='',lic=false,agencyish=false;
    for(var k in o){
      var v=o[k];
      if(typeof v==='string'){
        if(!nm&&nameKey.test(k)&&v.trim().length>=2&&v.trim().length<=40&&/[֐-׿A-Za-z]/.test(v))nm=v.trim();
        if(!ph&&phoneKey.test(k)){var d=normPhone(v);if(d)ph=d;}
      }else if(typeof v==='number'&&phoneKey.test(k)){var d2=normPhone(String(v));if(!ph&&d2)ph=d2;}
      if(licKey.test(k)&&v)lic=true;
      if(/agency|office|merchant|company|brand/i.test(k)&&typeof v==='string'&&v.trim())agencyish=true;
    }
    if(!nm)return;
    if(!isRealAgent(nm,officeName))return;
    var score=(ph?2:0)+(lic?3:0)+(agencyish?1:0);
    if(!best||score>best.score)best={a:nm,p:ph,score:score};
  }
  (function walk(o,d){
    if(!o||typeof o!=='object'||d>10)return;
    if(Array.isArray(o)){o.forEach(function(x){walk(x,d+1);});return;}
    consider(o);
    for(var k in o)walk(o[k],d+1);
  })(nd,0);
  if(!best){ // גיבוי: שם צמוד ל"מס' רישיון" בטקסט הדף (כמו שמוצג למשתמש)
    var m=String(html).match(/([֐-׿][֐-׿' ]{2,30})\s*<[^>]*>\s*(?:מס['׳] רישיון|מספר רישיון)/);
    if(m&&isRealAgent(m[1],officeName)){var pm=String(html).match(/href="tel:([\d\-+ ]{7,20})"/);best={a:m[1].trim(),p:pm?normPhone(pm[1]):'',score:0};}
  }
  var desc=itemDesc(html);                       // התיאור מאותו דף — "חינם", בלי בקשה נוספת
  if(!best)return desc?{a:'',p:'',d:desc}:null;   // אין סוכן אבל יש תיאור? עדיין שווה לשמור
  return {a:best.a,p:best.p,d:desc};
}
// תיאור הנכס מדף המודעה: התיאור החופשי הארוך ביותר בעברית ב-__NEXT_DATA__, בלי זבל/HTML
function itemDesc(html){
  var nd=exclParseNextData(html); if(!nd)return '';
  var keys=/^(description|info_text|freeText|adDescription|about|remark|remarks|text|body_text)$/i;
  var best='';
  (function walk(o,d){
    if(!o||typeof o!=='object'||d>10)return;
    if(Array.isArray(o)){o.forEach(function(x){walk(x,d+1);});return;}
    for(var k in o){
      var v=o[k];
      if(typeof v==='string'){
        var t=v.trim();
        if(t.length>=25&&/[֐-׿]/.test(t)&&!looksJunk(t)&&(keys.test(k)||t.length>best.length+40)){
          if(t.length>best.length)best=t;
        }
      } else walk(v,d+1);
    }
  })(nd,0);
  return cleanAdDesc(best).slice(0,2000);   // תיאור הנכס בלבד, בלי SEO ובלי פרסומת המשרד
}
// שליפת דף מודעה עבור שורות בלי סוכן אמיתי — עדין, מוגבל בכמות, ועם cache לנצח (טוקן→סוכן)
function fetchItemAgents(rows, officeName, fetchFn, cap, onProg, done, stats, officeId){
  done=once(done);
  stats=stats||{};stats.tried=0;stats.ok=0;stats.fail=0;stats.blocked=0;
  var cache=agentCache(), gal=galLoad(), feat=featLoad(), need=[], seen={}, now=Date.now();
  stats.gal=0; stats.feat=0;
  var galFill=GALLERY_BACKFILL||(GALLERY_BACKFILL_FAMILY&&isFamId(officeId));
  var galRefresh=isFamId(officeId), refCover=[], refAge=[];
  var featFill=FEAT_BACKFILL_ALL||(FEAT_BACKFILL_FAMILY&&isFamId(officeId));
  (rows||[]).forEach(function(r){
    var tok=String(r.link||'').split('/').pop();
    if(!tok||seen[tok])return; seen[tok]=1;
    var c=cache[tok];
    // v13.40: השלמת גלריה למודעה שאין לה (כבוי כברירת מחדל — ראה GALLERY_BACKFILL)
    var galDone=galIsDone(gal[tok], r, now);
    var featDone=!!feat[tok];
    var stale=(galRefresh&&galDone)?galStaleWhy(gal[tok], r, now):'';
    var pushStale=function(){ if(stale==='cover')refCover.push({tok:tok,row:r,pri:3.5}); else if(stale==='age')refAge.push({tok:tok,row:r,pri:4,t:(gal[tok].t||0)}); };
    if(c&&c.a){ if((galFill&&!galDone)||(featFill&&!featDone))need.push({tok:tok,row:r,pri:3}); else pushStale(); return; }   // כבר יש סוכן ב-cache
    var noAgent=!isRealAgent(r.agent,officeName);
    // כשל נשמר עם מונה+חותמת: עד 3 ניסיונות. מודעה בלי שם סוכן חוזרת אחרי 6 שעות
    // (זה החוסר הבולט בסיכום), מודעה שחסר בה רק תיאור — אחרי יממה.
    if(c&&c.f){ if(c.f>=3 || (now-(c.t||0)) < (noAgent?6:24)*3600000) return; }
    if(!noAgent && r.phone && r.description){ if((galFill&&!galDone)||(featFill&&!featDone))need.push({tok:tok,row:r,pri:3}); else pushStale(); return; }   // יש סוכן+טלפון+תיאור → אין צורך
    // דירוג: קודם מי שאין לו שם סוכן, אחריו מי שחסר תיאור, ואז השאר
    need.push({tok:tok,row:r,pri:(noAgent?0:(r.description?2:1))});
  });
  // v15.6: רענון גלריות — תמונה ראשית שהשתנתה קודם, ואז הישנות ביותר; מכסה קטנה לכל משרד בכל סריקה
  refAge.sort(function(a,b){return a.t-b.t;});
  need=need.concat(refCover.slice(0,GAL_REFRESH_COVER_PER_SCAN), refAge.slice(0,GAL_REFRESH_AGE_PER_SCAN));
  need.sort(function(a,b){return a.pri-b.pri;});
  // סניפי רימקס Family — פי ארבעה, כי זה הסיכום שאייל עובד איתו (וסניף חדש מגיע ריק)
  var isFam=isFamId(officeId);
  need=need.slice(0, cap||jitterCap(isFam?ITEM_AGENTS_PER_SCAN*3:ITEM_AGENTS_PER_SCAN));
  if(!need.length){ applyAgents(rows,cache,officeName); applyFeatures(rows,feat); done(0); return; }
  var i=0, got=0;
  var fin=function(){ agentCacheSave(cache); galSave(gal); featSave(feat); applyAgents(rows,cache,officeName); applyGallery(rows,gal); applyFeatures(rows,feat); done(got); };
  (function next(){
    if(i>=need.length){ fin(); return; }
    var it=need[i++];
    fetchFn('https://www.yad2.co.il/realestate/item/'+it.tok).then(function(html){
      stats.tried++;
      if(looksBlocked(html)){ // ⚠️ חסימה — לא רושמים כשל (אחרת נמחקת המודעה מהתור לנצח); עוצרים
        stats.blocked++;
        if(!stats.sample)stats.sample={why:'blocked',len:String(html).length};
        if(onProg)onProg(i,need.length,got);
        fin(); return;
      }
      var gi=itemPageImages(html, it.tok);                   // v13.40: הגלריה — מאותו דף, בלי בקשה נוספת
      var pg=gal[it.tok], cov=imgBase(it.row&&it.row.image)||undefined;
      if(gi.length<2 && pg && pg.u && pg.u.length>1 && !exclParseNextData(html)){
        pg.c=cov;   // v15.6: דף שבור ברענון — הגלריה הקיימת נשארת, והתמונה הראשית נרשמת כדי לא לנסות שוב בכל סריקה
      } else {
        gal[it.tok]= gi.length>1 ? {u:gi, t:Date.now(), c:cov} : {u:[], t:Date.now(), c:cov, n:((pg&&!(pg.u&&pg.u.length>1))?(pg.n||1):0)+1};
      }
      if(gi.length>1)stats.gal++;
      var fx=itemFeatures(html, it.tok);                     // v14.4: "מה יש בנכס" — מאותו דף
      if(fx){ feat[it.tok]={x:fx,t:Date.now()}; stats.feat++; }
      else if(exclParseNextData(html)) feat[it.tok]={x:[],t:Date.now(),miss:1};   // דף תקין בלי "מה יש בנכס" — לא פותחים שוב
      var a=parseItemAgent(html, officeName);
      if(a){ cache[it.tok]={a:a.a,p:a.p,d:a.d||''}; got++; stats.ok++; }  // גם התיאור נשמר ב-cache
      else { var pf=cache[it.tok]; if(!(pf&&pf.a))cache[it.tok]={f:((pf&&pf.f)||0)+1,t:Date.now()}; stats.fail++;   // v14.4: לא מוחקים סוכן שכבר ידוע
             if(!stats.sample){ var tm=String(html).match(/<title>([^<]{0,60})/); stats.sample={why:'noagent',title:tm?tm[1]:'',nd:String(html).indexOf('__NEXT_DATA__')>-1,len:String(html).length}; } }
      if(onProg)onProg(i,need.length,got);
      setTimeout(next, humanGap(1400,2600));
    }).catch(function(e){
      stats.tried++;stats.fail++;
      var pf=cache[it.tok]; if(!(pf&&pf.a))cache[it.tok]={f:((pf&&pf.f)||0)+1,t:Date.now()};
      if(!stats.sample)stats.sample={why:'fetcherr',err:String(e&&e.message||e).slice(0,40)};
      if(onProg)onProg(i,need.length,got); setTimeout(next,humanGap(1800,2600));
    });
  })();
}
// מחיל את ה-cache על השורות: שם הסוכן וטלפונו גוברים על "משרד"/טלפון המשרד
function applyAgents(rows, cache, officeName){
  (rows||[]).forEach(function(r){
    var tok=String(r.link||'').split('/').pop();
    var a=cache&&cache[tok];
    if(!a)return;
    if(a.a&&!isRealAgent(r.agent,officeName))r.agent=a.a;
    if(a.p)r.phone=a.p;
    if(a.d&&!r.description)r.description=a.d;   // תיאור הנכס — מדף המודעה
  });
}
// מזהי סוכנים מדף המשרד + שם סוכן מדף הסוכן (h1; נפילה ל'סוכן <id>')
function exclBrokerIds(html){
  var ids={},m,re=/\/broker\/(\d+)/g;
  while((m=re.exec(String(html))))ids[m[1]]=1;
  return Object.keys(ids);
}
function exclBrokerName(html){
  var m=String(html).match(/<h1[^>]*>([\s\S]*?)<\/h1>/);
  if(!m)return'';
  return m[1].replace(/<[^>]*>/g,'').replace(/\s+/g,' ').trim();
}
// מפענח ישויות HTML בשמות (נדל&quot;ן → נדל"ן)
function htmlDecode(s){return String(s||'').replace(/&quot;/g,'"').replace(/&#x27;/gi,"'").replace(/&#39;/g,"'").replace(/&apos;/g,"'").replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&nbsp;/g,' ').replace(/&amp;/g,'&');}
// נרמול טלפון ישראלי: 972... → 0...; רק 9-10 ספרות נחשב טלפון
function normPhone(p){var d=String(p||'').replace(/\D/g,'');if(d.slice(0,3)==='972')d='0'+d.slice(3);return (d.length>=9&&d.length<=10)?d:'';}
// טלפונים מדף ציבורי (משרד/סוכן): קישורי tel: + מפתחות phone ב-JSON המוטמע. ייחודי, מנורמל.
function pagePhones(html){
  var s=String(html),out=[],m;
  var re=/href="tel:([\d+\-() ]{7,20})"/g;
  while((m=re.exec(s)))out.push(m[1]);
  var re2=/"[A-Za-z_]*[Pp]hone[A-Za-z_0-9]*"\s*:\s*"([\d+\-() ]{7,20})"/g;
  while((m=re2.exec(s)))out.push(m[1]);
  var seen={},res=[];
  out.forEach(function(p){var n=normPhone(p);if(n&&!seen[n]){seen[n]=1;res.push(n);}});
  return res;
}
// שם המשרד מדף המשרד (title / og:title) — גיבוי כשהמדריך לא חילץ שם
function exclOfficeName(html){
  var s=String(html);
  var m=s.match(/<title>([\s\S]*?)<\/title>/);
  if(m){var t=htmlDecode(m[1]).replace(/\s+/g,' ').replace(/\s*[|\-–—].*$/,'').trim();
    if(t&&t.length>=2&&t.length<=60&&!/^yad2$|^יד2$/i.test(t))return t;}
  var og=s.match(/property="og:title"\s+content="([^"]+)"/)||s.match(/content="([^"]+)"\s+property="og:title"/);
  if(og){var o=htmlDecode(og[1]).replace(/\s*[|\-–—].*$/,'').trim();if(o&&o.length<=60)return o;}
  return '';
}
// זחילת משרד שלם: סוכן-סוכן (שיוך שם) ואז עמודי המשרד (לא-משויכים). fetchFn מוזרק; קצב אנושי.
function exclCrawlOffice(office,fetchFn,onProg,done){
  var base='https://www.yad2.co.il/realestate/agency/'+office.id;
  var rows={},order=[]; // token → row
  var officePhone=''; // טלפון המשרד מדף הסוכנות — נופל אליו כשאין טלפון סוכן
  // דיאגנוסטיקה: התפלגות דגל הבלעדיות + דגימת שדות של מודעה ראשונה (לניתוח מרחוק דרך action=diag)
  var diag={id:office.id,name:office.name,items:0,exclTrue:0,exclFalse:0,noInProp:0,phones:0,sample:null,gaps:[]};
  // v13.42 (07/10, "ירד מפרסום" שגוי למודעות פעילות): דף סוכן/משרד שנחסם, שהגיע בלי __NEXT_DATA__ או
  // שנכשל ברשת נראה עד היום כמו "אין עוד מודעות" — הסניף נשלח כסריקה מלאה וכל המודעות שלא נאספו
  // סומנו "ירד" (שער 60% לא עוצר את זה: סוכן אחד = כמה אחוזים). עכשיו כל דף כזה נרשם כ"חור",
  // והסניף נשלח כסריקה חלקית (feed=partial): השורות מתעדכנות, אף מודעה לא מסומנת "ירד".
  function gap(where,why){ if(diag.gaps.length<20)diag.gaps.push(where+':'+why); }
  // v13.9: מחזיר כמה מודעות העמוד באמת הוסיף (חדשות או שודרגו). 0 = העמוד האחרון חוזר על
  //   עצמו — יד2 מחזיר את אותן מודעות אחרי הסוף האמיתי, והלולאות רצו עד עמוד 60 ("עמ׳ 43")
  //   ומתו. הלולאות עוצרות עכשיו על 0 במקום על "ריק".
  function addItems(items,agent,phone,deal){
    var touched=0;
    items.forEach(function(it){
      if(!it||!it.token)return;
      diag.items++;
      if(!it.inProperty)diag.noInProp++;
      else if(exclIsExclusive(it))diag.exclTrue++;else diag.exclFalse++;
      if(!diag.sample)diag.sample={keys:Object.keys(it).slice(0,40),inProperty:it.inProperty||null,tags:(it.tags||[]).map(function(t){return t&&t.name;}).filter(Boolean)};
      // 🐞 v8.4: עמוד 1 של המשרד נקרא לפני עמודי הסוכנים ומוסיף הכל כ"לא משויך".
      // ה-dedupe לפי token חסם אחר כך את השם האמיתי מעמוד הסוכן — ולכן מודעות
      // מעמוד 1 נשארו בלי שם סוכן לתמיד (אייל: "לקובי חמו 28 מודעות ומופיע 7").
      // עכשיו: שורה קיימת עם שם-מדומה מקבלת שדרוג כששם אמיתי מגיע.
      var ex=rows[it.token];
      if(ex){
        if(isRealAgent(agent,office.name) && !isRealAgent(ex.agent,office.name)){
          ex.agent=agent;
          if(phone)ex.phone=phone;
          diag.upgraded=(diag.upgraded||0)+1;
          touched++;
        }
        return;
      }
      var r=exclMapItem(it);r.agent=agent;r.excl=exclIsExclusive(it)?'1':'0';
      if(deal)r.deal=deal;   // v13.45: השכרה/מסחרי (סניפי Family); בלי = מכירה
      // טלפון הסוכן קודם; טלפון המשרד רק כנפילה (אייל: "מה שמעניין זה מי הסוכן, לא המשרד")
      r.phone=phone||officePhone||''; if(r.phone)diag.phones++;
      if(!diag.sampleItemKeys)diag.sampleItemKeys=Object.keys(it); // לאימות שדות הסוכן במודעה עצמה
      rows[it.token]=r;order.push(it.token);
      touched++;
    });
    return touched;
  }
  function pages(url,cb,collect){ // עובר עמודים עד עמוד ריק (תקרה 60)
    var p=1;
    (function next(){
      fetchFn(url+'?page='+p).then(function(html){
        if(looksBlocked(html)){ diag.blocked=1; cb(); return; }
        var nd=exclParseNextData(html);
        var items=nd?exclFindListings(nd):[];
        collect(items,html,p);
        if(onProg)onProg(office.name,url.split('/').slice(-2).join('/'),p,items.length);
        if(items.length&&p<60){p++;setTimeout(next,humanGap(1800,2200));} // קצב אנושי = פחות חסימות
        else cb();
      }).catch(function(){cb();});
    })();
  }
  // v13.45 (אייל 13/10: "למה הוא לא סורק במשרד שלנו גם נכסים להשכרה ונכסים מסחריים?"):
  // בסניפי Family — אחרי המכירה גם /rent ו-/commercial של הסניף (בלי דפי סוכנים: שם הסוכן
  // מגיע מדף המודעה, כמו לכל מודעה לא משויכת). diag.deals = סוגי העסקה שנסרקו עד הסוף —
  // ה-CRM מסמן "ירד מפרסום" רק בתוכם, כך שדף השכרה שנכשל לא מוריד מודעות השכרה.
  diag.deals=['מכירה'];
  var extras=isFamId(office.id)?EXTRA_DEALS:[];
  if(extras.length){
    var saleDone=done;
    done=function(rowsArr,d){
      // הדף הראשון נחסם/נכשל (אין מכירה בכלל) — לא ממשיכים, אחרת סנאפשוט של השכרה בלבד היה נשלח כסריקה מלאה
      if((d&&d.blocked)||!rowsArr||!rowsArr.length){ saleDone(rowsArr,d); return; }
      var di=0;
      (function nextDeal(){
        if(di>=extras.length){ saleDone(order.map(function(t){return rows[t];}),d); return; }
        var x=extras[di++], p=1;
        (function nextPage(){
          fetchFn(base+'/'+x.path+'?page='+p).then(function(h){
            var ndx=exclParseNextData(h);
            if(looksBlocked(h)||!ndx){ gap(x.path+'/'+p, looksBlocked(h)?'blocked':'nodata'); setTimeout(nextDeal,humanGap(1800,2200)); return; }
            var items=exclFindListings(ndx);
            var added=addItems(items,office.name+' (לא משויך)','',x.deal);
            if(onProg)onProg(office.name,x.path,p,items.length);
            if(added>0&&p<30){ p++; setTimeout(nextPage,humanGap(1800,2200)); }
            else { d.deals.push(x.deal); setTimeout(nextDeal,humanGap(1800,2200)); }
          }).catch(function(){ gap(x.path+'/'+p,'fetch'); setTimeout(nextDeal,1200); });
        })();
      })();
    };
  }
  // שלב 1: דף משרד ראשון — רשימת הסוכנים
  fetchFn(base+'/forsale?page=1').then(function(html){
    if(looksBlocked(html)){ diag.blocked=1; done([],diag); return; } // עמוד CAPTCHA — לא "משרד ריק"
    var nm=exclOfficeName(html); if(nm && (!office.name || office.name.indexOf('משרד ')===0)) office.name=nm; // שם אמיתי מדף המשרד אם המדריך נכשל
    officePhone=pagePhones(html)[0]||''; // טלפון המשרד (tel:/JSON) — ברירת המחדל לכל מודעות המשרד
    var bids=exclBrokerIds(html);
    // v15.0 (08/11, מודעות חיות סומנו "ירד מפרסום"): עמודי המשרד נעצרו בעמוד הראשון שלא הוסיף מודעה —
    // גם כשכל מודעותיו כבר נאספו מעמודי הסוכנים. סוכן בלי קישור /broker/ בעמוד 1 (המודעות שלו
    // בעמודים 3+) לא נאסף, והסניף נשלח כסריקה מלאה. עכשיו הסוף = עמוד שאין בו אף מודעה שלא
    // הופיעה כבר בעמודי *המשרד* (יד2 חוזר על העמוד האחרון אחרי הסוף — ההגנה של v13.9 נשמרת).
    var offSeen={};
    function offFresh(items){ var n=0; items.forEach(function(x){ if(x&&x.token&&!offSeen[x.token]){ offSeen[x.token]=1; n++; } }); return n; }
    var nd=exclParseNextData(html);if(nd){ var it1=exclFindListings(nd); offFresh(it1); addItems(it1,office.name+' (לא משויך)',''); }
    var bi=0;
    (function nextBroker(){
      if(bi>=bids.length){ // שלב 3: שאר עמודי המשרד — מה שלא שויך לסוכן
        var p=2;
        (function nextOfficePage(){
          fetchFn(base+'/forsale?page='+p).then(function(h){
            var nd2=exclParseNextData(h);var items=nd2?exclFindListings(nd2):[];
            if(looksBlocked(h)||!nd2){ gap('forsale/'+p, looksBlocked(h)?'blocked':'nodata'); diag.partial=true; done(order.map(function(t){return rows[t];}),diag); return; }
            var fresh=offFresh(items);
            addItems(items,office.name+' (לא משויך)','');
            if(onProg)onProg(office.name,'forsale',p,items.length);
            if(fresh>0&&p<60){p++;setTimeout(nextOfficePage,humanGap(1800,2200));}   // v15.0: סוף = עמוד בלי מודעה חדשה לעמודי המשרד
            else { if(fresh>0)gap('forsale/'+p,'cap');   // נעצרנו בתקרה ולא בסוף — לא סריקה מלאה
              diag.partial=diag.gaps.length>0; done(order.map(function(t){return rows[t];}),diag); }
          }).catch(function(){ gap('forsale/'+p,'fetch'); diag.partial=true; done(order.map(function(t){return rows[t];}),diag); });
        })();
        return;
      }
      var bid=bids[bi++];
      // שלב 2: עמודי הסוכן — הנכסים שלו על שמו (+טלפון הסוכן מהדף שלו, כשמופיע)
      fetchFn(base+'/broker/'+bid+'/forsale?page=1').then(function(h1){
        if(looksBlocked(h1)||!exclParseNextData(h1)){ gap('broker/'+bid+'/1', looksBlocked(h1)?'blocked':'nodata'); setTimeout(nextBroker,2500+Math.random()*2000); return; }
        var nm0=exclBrokerName(h1);
        var name=isRealAgent(nm0,office.name)?nm0:('סוכן '+bid); // h1 שהוא 'משרד'/שם המשרד = לא סוכן
        var bPhone=pagePhones(h1)[0]||'';
        var nd1=exclParseNextData(h1);if(nd1)addItems(exclFindListings(nd1),name,bPhone);
        var p=2;
        (function nextBp(){
          fetchFn(base+'/broker/'+bid+'/forsale?page='+p).then(function(h){
            var ndp=exclParseNextData(h);var items=ndp?exclFindListings(ndp):[];
            if(looksBlocked(h)||!ndp){ gap('broker/'+bid+'/'+p, looksBlocked(h)?'blocked':'nodata'); setTimeout(nextBroker,2500+Math.random()*2000); return; }
            var added=addItems(items,name,bPhone);
            if(onProg)onProg(office.name,'broker/'+bid,p,items.length);
            if(added>0&&p<40){p++;setTimeout(nextBp,1500+Math.random()*1500);}   // v13.9: 0 חדשות = סוף אמיתי
            else setTimeout(nextBroker,2500+Math.random()*2000);
          }).catch(function(){gap('broker/'+bid+'/'+p,'fetch');setTimeout(nextBroker,1200);});
        })();
      }).catch(function(){gap('broker/'+bid+'/1','fetch');setTimeout(nextBroker,1200);});
    })();
  }).catch(function(){done([],diag);});
}
// שליחת סנאפשוט משרד ל-CRM (feed=daily → ירידות/מחירים/תיאורים מטופלים בשרת)
// ניסיונות חוזרים לשמירת המשרד — 09/09: ריצה נקייה הושלמה אך השמירה קיבלה
// "http=200 <!DOCTYPE html>" (תקלת גוגל רגעית, אותן 404/HTML מזדמנות). הזרם
// הפרטי כבר מנסה-שוב (POST_RETRY_WAITS); שמירת המשרד לא — ולכן תקלה אחת איבדה
// את כל הסניף. עכשיו: עד 3 ניסיונות בהמתנה, ורק אז מדווחים את הראיה שנלכדה.
var EXCL_SAVE_WAITS=[8000,20000];
function exclPostOfficeOpts(officeName,officeId,rowsArr,opts,cb){ return exclPostOffice(officeName,officeId,rowsArr,cb,opts); }
function exclPostOffice(officeName,officeId,rowsArr,cb,opts){
  try{ applyGallery(rowsArr); }catch(e){}   // v13.40: גלריות שמורות — בכל מסלול סריקת משרדים
  // v13.42: סריקה חלקית (חור בדף סוכן/משרד) → feed=partial: Code.gs לא מסמן ירידות ולא מעביר scanFull
  var feed=(opts&&opts.partial)?'partial':'daily';
  var dealsQ=(opts&&opts.deals&&opts.deals.length)?('&deals='+encodeURIComponent(opts.deals.join(','))):'';   // v13.45: סוגי העסקה שנסרקו עד הסוף
  var body='secret='+encodeURIComponent(SECRET)+'&action=importexcl&feed='+feed+dealsQ+'&office='+encodeURIComponent(officeName)+'&officeId='+encodeURIComponent(officeId||'')+'&machine='+encodeURIComponent((function(){try{return machineId();}catch(e){return '';}})())+'&data='+encodeURIComponent(JSON.stringify(rowsArr));
  var attempt=0;
  (function send(){
    function fail(msg){
      if(attempt<EXCL_SAVE_WAITS.length){ var w=EXCL_SAVE_WAITS[attempt++]; setTimeout(send,w); return; }
      cb(msg,{});  // נגמרו הניסיונות — מדווחים את הראיה
    }
    GM_xmlhttpRequest({method:'POST',url:WEBHOOK,data:body,headers:{'Content-Type':'application/x-www-form-urlencoded'},timeout:60000,
      ontimeout:function(){ fail('שגיאת שרת — פסק זמן (60ש׳)'); },
      onload:function(r){
        var j=null;
        try{j=JSON.parse(r.responseText);}catch(e){}
        if(!j||typeof j!=='object'){
          // תשובה שאינה JSON = תקלת גוגל רגעית. שומרים חתימה קצרה (לא גוף HTML
          // גולמי — הוא הציף את הפאנל, אייל 09/09): קוד + סוג הדף אם מזוהה.
          var body=String(r&&r.responseText||'');
          var kind=/<!DOCTYPE|<html/i.test(body)?'דף HTML':(body?('תשובה לא-JSON'):'תשובה ריקה');
          var st=(r&&r.status)?(' http='+r.status):'';
          fail('שגיאת שרת'+st+' ('+kind+')');
          return;
        }
        cb(null,j);  // הצלחה
      },
      onerror:function(){ fail('network'); }});
  })();
}
// צד פלוס: טיימר דקה — כשמגיע הזמן, פותחים טאב רקע לסריקה
// הפעלה ידנית של סריקת המשרדים (כפתור בפאנל). אותו מסלול כמו המתוזמנת —
// מנקה את סימון "בוצע היום" ואת ההתקדמות, כדי שהסריקה תתחיל מהמשרד הראשון.
// מנוחה אחרי חסימת יד2 מכובדת: לחיצה ראשונה מזהירה, שנייה מאלצת.
var exclForceArm=0;
// "לחץ שוב" תקף 30 שניות. הגדרה אחת, כדי ששני הכפתורים והבדיקות יסכימו.
function exclForceArmed(){ return !!(exclForceArm && (Date.now()-exclForceArm)<30000); }
// סריקת שלושת הסניפים בלבד. אותן הגנות כמו הסריקה המלאה.
function exclScanFamilyNow(force){
  var now=Date.now();
  if(!mayScan())return {ok:false,msg:scanOwnerMsg()};
  var cool=Number(gmGet('ysExclCool','0'));
  if(now<cool && !force){
    exclForceArm=now;
    return {ok:false,msg:'יד2 חסם לאחרונה — מנוחה עוד '+Math.ceil((cool-now)/60000)+' דק׳. לחץ שוב כדי לסרוק בכל זאת'};
  }
  if(!force && !exclDeadNow(now)){
    // 🐞 09/09 (אייל: "שאני לוחץ סרוק שוב הוא לא סורק שוב") — ההודעה הבטיחה
    //    לחיצה שנייה, אבל exclForceArm נדלק רק במסלול המנוחה. בלי הדלקה כאן
    //    הלחיצה השנייה קיבלה אותו סירוב לנצח.
    exclForceArm=now;
    return {ok:false,msg:'סריקה פעילה — '+leaseWhy(now)+'. לחץ שוב כדי להפעיל בכל זאת'};
  }
  if(force){gmSet('ysExclCool','0');leaseClear();}
  // v13.43: בלי exclRunClear — סניפי Family לא מדולגים ממילא, וניקוי מחק את חלק א׳ של הריצה המלאה
  leaseOpen(now,'full');
  try{ GM_openInTab(EXCL_DIRECTORY+'#'+EXCL_FLAG+'-'+EXCL_FAM_FLAG,{active:true,insert:true}); }
  catch(e){ return {ok:false,msg:'פתיחת הטאב נכשלה: '+e}; }
  log('🏠 סריקת רימקס Family הופעלה ידנית'+(force?' (בכפייה)':''));
  return {ok:true,msg:'סורק את 3 סניפי רימקס Family — נפתח טאב, אל תסגור אותו'};
}
function exclScanNow(force){
  var now=Date.now();
  if(!mayScan())return {ok:false,msg:scanOwnerMsg()};
  var cool=Number(gmGet('ysExclCool','0'));
  if(now<cool && !force){
    var mins=Math.ceil((cool-now)/60000);
    exclForceArm=now;
    return {ok:false,msg:'יד2 חסם לאחרונה — מנוחה עוד '+mins+' דק׳. לחץ שוב כדי לסרוק בכל זאת'};
  }
  if(!force && !exclDeadNow(now)){
    exclForceArm=now;   // ראה ההערה במקבילה — ההודעה חייבת להיות מגובה בדגל
    return {ok:false,msg:'סריקה פעילה — '+leaseWhy(now)+'. לחץ שוב כדי להפעיל בכל זאת'};
  }
  if(force){gmSet('ysExclCool','0');leaseClear();}
  try{
    var st=exclLoadState(now); st.m.done=false; st.e.done=false; exclSaveState(st); // שתי הריצות "לא בוצעו"
  }catch(e){}
  try{ exclRunClear(); }catch(e){}          // מתחילים מהמשרד הראשון (סניפי Family בראש)
  leaseOpen(now,'full');
  try{ GM_openInTab(EXCL_DIRECTORY+'#'+EXCL_FLAG,{active:true,insert:true}); }
  catch(e){ return {ok:false,msg:'פתיחת הטאב נכשלה: '+e}; }
  log('🏢 סריקת משרדים הופעלה ידנית'+(force?' (בכפייה)':''));
  return {ok:true,msg:'סריקת משרדים התחילה — נפתח טאב, אל תסגור אותו'};
}
// גלאי תקיעה לסריקת המשרדים (v9.6). לסריקה הפרטית יש שומר-ראש; לזו לא היה —
// וטאב שנחנק ברקע (כרום מקפיא טיימרים בטאבי רקע) מת בשקט, בלי סיכום ובלי דיאגנוסטיקה.
// כאן: משחררים את הנעילה כדי שהכפתור והמתזמן יוכלו לשגר מחדש, ומדווחים לשרת.
// exclStallCheck הוסרה ב-v11.0. היא נועדה "לשחרר" נעילה תקועה — וזו בדיוק
// הייתה הבעיה: שומר שני שמנסה לתקן את הפרשנות של הראשון. לחכירה יש תפוגה
// מובנית, ולכן אין מצב שדורש שחרור חיצוני.
function exclSchedTick(){
  var now=Date.now(),st=exclLoadState(now),due=exclDue(st,now);
  try{leaseReap(now);}catch(e){}   // ריצה שמתה — לרשום ולנקות לפני שמחליטים
  var el=document.getElementById('ys-excl');
  if(!el){var host=document.getElementById('ys-status');if(host&&host.parentNode){el=document.createElement('div');el.id='ys-excl';el.style.cssText='font-size:11px;color:#94a3b8;margin-top:4px';host.parentNode.appendChild(el);}}
  var fmt=function(t){var d=new Date(t);return ('0'+d.getHours()).slice(-2)+':'+('0'+d.getMinutes()).slice(-2);};
  if(el){
    var last=gmGet('ysExclLast','');
    var qw=quietWin(new Date(now)),qs=Math.floor(qw.s/60),qm=qw.s%60,qe=Math.floor(qw.e/60),qem=qw.e%60;
    var quietStr=' · 🤫 שקט '+('0'+qs).slice(-2)+':'+('0'+qm).slice(-2)+'-'+('0'+qe).slice(-2)+':'+('0'+qem).slice(-2)+(inQuiet(new Date(now))?' (עכשיו)':'');
    el.textContent='🏢 בלעדיות: בוקר '+fmt(st.m.t)+(st.m.done?' ✓':'')+' · ערב '+fmt(st.e.t)+(st.e.done?' ✓':'')+quietStr+(last?' · '+String(last).slice(0,200):'');
  }
  if(!due.length){ famTick(now,st); return; }   // v13.17: בין הריצות המלאות — Family כל שעתיים
  if(!mayScan()){ lastScanMsg=scanOwnerMsg(); return; }
  // מכאן: סריקה אמורה לרוץ. אם היא לא רצה — רושמים למה, ומדווחים לשרת (v9.9).
  var skip='';
  if(inQuiet(new Date(now))) skip='חלון שקט';
  else if(now<Number(gmGet('ysExclCool','0'))) skip='מנוחה אחרי חסימת יד2 ('+Math.ceil((Number(gmGet('ysExclCool','0'))-now)/60000)+' דק׳)';
  else if(!exclDeadNow(now)){
    // המספרים עצמם בהודעה — בלי זה "נחשבת פעילה" הוא ניחוש, ואי אפשר לאבחן מרחוק
    skip='סריקה קודמת פעילה ('+leaseWhy(now)+')';
  }
  if(skip){
    var lastNag=Number(gmGet('ysExclSkipAt','0'));
    if(now-lastNag>30*60000){            // דיווח אחד ל-30 דק', לא בכל טיק
      gmSet('ysExclSkipAt',String(now));
      lastScanMsg='⏸️ סריקת משרדים ממתינה ('+due.join('+')+') — '+skip;
      try{postHB('ok');}catch(e){}
      log('⏸️ סריקת משרדים לא שוגרה: '+skip);
    }
    return;
  }
  // סריקה חיה? טאב הסריקה כותב heartbeat כל ~20ש'. טרי = לא פותחים כפול.
  // מת באמצע (חניקת טיימרים/קריסה)? אחרי 3 דק' בלי דופק משגרים מחדש — וההתקדמות נשמרת (resume).
  if(!exclDeadNow(now))return;
  leaseOpen(now,'full');
  gmSet('ysFamLast',String(now));   // ריצה מלאה מכסה גם את Family — מאפסת את שעון השעתיים
  // active:true — טאב רקע נחנק ע"י כרום אחרי 5 דק' (טיימר פעם בדקה) והסריקה לא מסתיימת לעולם.
  // במכונת המשרד אין משתמש ליד המסך, אז טאב קדמי לא מפריע — והסריקה רצה במלוא הקצב עד הסוף.
  try{GM_openInTab(EXCL_DIRECTORY+'#'+EXCL_FLAG,{active:true,insert:true});log('🏢 נפתח טאב סריקת בלעדיות ('+due.join('+')+')');}
  catch(e){log('GM_openInTab נכשל: '+e);}
}
// ═══ Family כל שעתיים (v13.17, אייל 15/09: "לוקח המון זמן לנכסים לעלות") ═══
// הריצות המלאות (בוקר/ערב, 21 משרדים) נשארות; ביניהן רצה סריקת 3 סניפי Family בלבד (~15 דק')
// כל שעתיים בשעות הפעילות — כך מודעה של סוכן שלנו עולה לאפליקציה תוך שעתיים ולא למחרת.
// famDue טהורה (נבדקת ב-node): כל התנאים שמונעים ריצה, ואז השעון.
var FAM_EVERY_MS=2*3600000, FAM_GUARD_MS=25*60000;
function famDue(now, lastFam, opts){
  opts=opts||{};
  if(!opts.active)return {ok:false,why:'מחוץ לשעות'};
  if(opts.quiet)return {ok:false,why:'חלון שקט'};
  if(!opts.mayScan)return {ok:false,why:'לא הבעלים'};
  if(now<Number(opts.cool||0))return {ok:false,why:'מנוחה אחרי חסימה'};
  if(!opts.leaseDead)return {ok:false,why:'סריקה פעילה'};
  // ריצה מלאה מתקרבת (עד 25 דק') — לא פותחים Family שתתנגש בה
  if(opts.nextFull && opts.nextFull-now>0 && opts.nextFull-now<FAM_GUARD_MS)return {ok:false,why:'ריצה מלאה בקרוב'};
  if(now-Number(lastFam||0)<FAM_EVERY_MS)return {ok:false,why:'עוד לא שעתיים'};
  return {ok:true,why:''};
}
function famTick(now,st){
  try{
    var nextFull=0;
    if(st){ ['m','e'].forEach(function(k){ if(st[k]&&!st[k].done&&st[k].t>now&&(!nextFull||st[k].t<nextFull))nextFull=st[k].t; }); }
    var d=famDue(now, gmGet('ysFamLast','0'), {active:isActive(), quiet:inQuiet(new Date(now)), mayScan:mayScan(),
      cool:gmGet('ysExclCool','0'), leaseDead:exclDeadNow(now), nextFull:nextFull});
    if(!d.ok)return;
    gmSet('ysFamLast',String(now));
    leaseOpen(now,'fam');   // v13.43: בלי exclRunClear — לא מוחקים התקדמות של ריצה מלאה
    GM_openInTab(EXCL_DIRECTORY+'#'+EXCL_FLAG+'-'+EXCL_FAM_FLAG,{active:true,insert:true});
    log('🏠 נפתח טאב סריקת Family (כל שעתיים)');
  }catch(e){ log('famTick: '+e); }
}
// ═══ חכירת ריצה (v11.0) ═══════════════════════════════════════════════
// מחליפה את ysExclLaunch + ysExclScanHB + ysExclDone. שלוש החותמות ההן היו
// מקור שני הבאגים של 01/09: שני שומרים פירשו את הצירוף אחרת, וכל אחד הניח
// שהשני משחרר. כאן: אובייקט אחד, פונקציה אחת שמחליטה, **ותפוגה מובנית** —
// ריצה לא יכולה להיחשב חיה יותר מ-25 דק' בשום צירוף, ולכן אין מה "לשחרר".
// ⏱️ מכוילים למדידה מ-08/09, לא להערכה: ריצה מלאה נמשכה 48-64 דק', ומשרד בודד
// (עמודים + הפוגות + שליפת סוכנים) לוקח דקות. הערכים הקודמים — דופק 3 דק' ותקרה
// 25 דק' — הכריזו ריצות חיות כמתות, וכל הכרזה כזו פתחה טאב מתחרה. בשיא רצו
// ארבעה סורקים במקביל (63.7/48.4/22.7/11.2 דק', כולם הסתיימו 21:24-21:36),
// וזה מה שגרם גם לחסימות יד2 וגם לגוגל להרוג את הבקשות שלנו.
// ⏱️ מכוילים למדידה מ-09/09: ריצה מלאה (3 סניפים + 6 משרדים) נמשכת 63-101 דק',
// וההפוגה הארוכה ביותר בקצב האנושי היא 25-90ש'. לכן **חלון הדופק הוא המדד** —
// 12 דק' הם פי 6 מהפוגה הסבירה. התקרה של 90 דק' הרגה ריצות שעבדו
// ("90.0 דק' · שומר מגה נדל\"ן"), והיא הייתה נחוצה רק כי הטיימר רענן את הדופק
// גם בלי התקדמות. מעכשיו הדופק = התקדמות אמיתית, והתקרה היא רשת ביטחון רחוקה.
var LEASE_KEY='ysExclLease', LEASE_BEAT_MS=12*60000, LEASE_MAX_MS=4*60*60000;
var leaseTimer=null, leaseMine='';
function leaseGet(){ try{return JSON.parse(gmGet(LEASE_KEY,'null'))||null;}catch(e){return null;} }
function leaseSet(l){ gmSet(LEASE_KEY,l?JSON.stringify(l):'null'); }
function leaseLive(now,l){
  l=(l===undefined)?leaseGet():l;
  if(!l||!l.start||l.end)return false;              // אין ריצה, או שהסתיימה
  if(now-(l.beat||l.start)>=LEASE_BEAT_MS)return false;  // הטאב מת
  if(now-l.start>=LEASE_MAX_MS)return false;        // תקרה קשה — זומבי פג מעצמו
  return true;
}
function leaseWhy(now){
  var l=leaseGet();
  if(!l||!l.start)return 'אין ריצה';
  if(l.end)return 'הריצה האחרונה הסתיימה לפני '+Math.round((now-l.end)/60000)+' דק׳';
  return 'דופק לפני '+Math.round((now-(l.beat||l.start))/1000)+'ש׳, רצה '+Math.round((now-l.start)/60000)+' דק׳';
}
function leaseOpen(now,kind){
  var l={id:String(now).slice(-6)+'-'+Math.random().toString(36).slice(2,6),kind:kind||'full',start:now,beat:now,end:0};
  leaseMine=l.id;
  leaseSet(l);
  if(leaseTimer)clearInterval(leaseTimer);
  leaseTimer=setInterval(function(){
    var c=leaseGet();
    if(!c||c.id!==l.id||c.end){                              // ריצה אחרת השתלטה
      leaseStop();
      if(location.hash.indexOf(EXCL_FLAG)>-1){ log('🛑 החכירה הוחלפה — סוגר את טאב הסריקה'); try{window.close();}catch(e){} }
      return;
    }
    if(Date.now()-c.start>=LEASE_MAX_MS){leaseStop();return;} // חורג — מפסיקים
    // ⚠️ בכוונה **לא** נוגעים ב-beat: דופק שנקבע ע"י טיימר אומר "הטאב קיים",
    //    וזה מה שאילץ תקרת זמן שהרגה ריצות עובדות. beat מתעדכן רק בהתקדמות
    //    אמיתית (leaseStep מכל שליפה), ולכן הוא מדד אמיתי לחיים.
  },20000);
  return l;
}
function leaseStop(){ if(leaseTimer){clearInterval(leaseTimer);leaseTimer=null;} }
// האם הטאב הזה עדיין בעל התור? אישור אייל מהשטח (09/09): "כל פעם נפתח חלון נוסף
// של סריקת משרדים". v11.4 מנע את יצירתם — אבל שום דבר לא סגר טאב שהוחלף, והוא
// המשיך לסרוק במקביל לנצח. טאב שאיבד את התור חייב לעצור ולסגור את עצמו.
function leaseOwn(){
  var l=leaseGet();
  if(!l||!l.start||l.end)return true;   // אין ריצה רשומה — אין ממי לקחת את התור
  if(!leaseMine)return true;            // לא פתחנו חכירה בעצמנו — לא חוסמים סריקה
  return l.id===leaseMine;              // עוצרים רק כשמישהו אחר באמת מחזיק אותה
}
// פירור-דרך: איפה הריצה נמצאת עכשיו. ריצה שמתה לא שולחת דיאגנוסטיקה (זו נשלחת
// רק בסיום מסודר), ולכן בלי זה "died" לא אומר איפה — וזה מה שחסר ב-19:55 (08/09).
function leaseStep(s){
  var l=leaseGet(); if(!l||l.end)return;
  l.step=String(s||'').slice(0,60); l.beat=Date.now(); leaseSet(l);
}
function leaseClose(){
  var l=leaseGet(); leaseStop();
  if(l&&!l.end){ l.end=Date.now(); leaseSet(l); }
}
function leaseClear(){ leaseStop(); leaseSet(null); }
// ריצה שמתה בלי סיום מסודר — נרשמת ביומן פעם אחת ומנוקה. בלי זה ריצה שנפלה
// באמצע לא משאירה שום עקבה, ו"האם הסריקה רצה?" חוזרת להיות ניחוש (08/09).
function leaseReap(now){
  var l=leaseGet();
  if(!l||!l.start||l.end)return false;
  if(leaseLive(now,l))return false;
  ledgerAdd({kind:l.kind||'full',ms:now-l.start,offices:0,ok:0,blocked:0,done:false,why:'died',step:l.step||'לא ידוע'});
  leaseClear();
  return true;
}
// ═══ יומן ריצות — 20 האחרונות. "האם סריקת המשרדים רצה?" מפסיקה להיות ניחוש.
var LEDGER_KEY='ysExclLog';
function ledgerGet(){ try{var a=JSON.parse(gmGet(LEDGER_KEY,'[]'));return Array.isArray(a)?a:[];}catch(e){return [];} }
function ledgerAdd(rec){
  var a=ledgerGet();
  rec.t=Date.now();
  a.unshift(rec);
  gmSet(LEDGER_KEY,JSON.stringify(a.slice(0,20)));
  try{ledgerPost(rec);}catch(e){}
}
function ledgerPost(rec){
  var body='secret='+encodeURIComponent(SECRET)+'&action=runlog&data='+encodeURIComponent(JSON.stringify(rec));
  GM_xmlhttpRequest({method:'POST',url:WEBHOOK,data:body,headers:{'Content-Type':'application/x-www-form-urlencoded'},onload:function(){},onerror:function(){}});
}
// מותר לשגר סריקה? רק אם אין דופק טרי (3 דק') וגם עברו 5 דק' מהשיגור הקודם (מרווח ביטחון)
// נשמרת לשם התאימות: "מותר לשגר?" = פשוט "אין חכירה חיה".
function exclScanDead(now){ return !leaseLive(now); }
// קריאה אחת שקוראת את שלוש החותמות — כדי ששום נקודת-בדיקה לא תשכח אחת מהן
function exclDeadNow(now){ return !leaseLive(now); }
// התקדמות הסריקה של היום (resume): שיגור-מחדש אחרי מוות ממשיך מהמשרד הבא, לא מהתחלה
function exclRunProg(now){
  var day=exclDayStr(now),pr=null;
  try{pr=JSON.parse(gmGet('ysExclRun','null'));}catch(e){}
  if(!pr||pr.date!==day)pr={date:day,ids:{}};
  return pr;
}
function exclRunSave(pr){gmSet('ysExclRun',JSON.stringify(pr));}
function exclRunClear(){gmSet('ysExclRun','null');gmSet(OFF_PLAN_KEY,'null');}
// שליחת דיאגנוסטיקת הסריקה (דגלי בלעדיות/טלפונים/מדריך) — לניתוח מרחוק; מיטב-מאמץ
function exclPostDiag(diagObj){
  try{
    var body='secret='+encodeURIComponent(SECRET)+'&action=diag&data='+encodeURIComponent(JSON.stringify(diagObj).slice(0,28000));
    GM_xmlhttpRequest({method:'POST',url:WEBHOOK,data:body,headers:{'Content-Type':'application/x-www-form-urlencoded'},onload:function(){},onerror:function(){}});
  }catch(e){}
}
// צד ציבורי: רצים רק כשנקראנו עם הדגל — סורקים את כל המשרדים, שולחים, מסמנים, סוגרים
// דופק טאב הסריקה — עם מפסק. עוצר בסיום, וגם מעצמו אחרי 25 דקות: טאב שנשכח פתוח
// היה משדר "אני חי" לנצח ומשתק את המתזמן (v10.2).
// כל שליפה של הסורק עוברת כאן, ולכן זו הנקודה הנכונה לשני הדברים:
// (1) רענון הדופק — 09/09: הדופק התרענן רק *בין* משרדים, וסניף עם 203 מודעות
//     (עמודים + עד 15 שליפות סוכן בקצב אנושי) חורג מ-12 דק' בקלות. הריצה
//     הוכרזה מתה בזמן שעבדה, וכל הכרזה כזו פתחה טאב מתחרה.
// (2) פסק זמן — ל-fetch לא היה timeout, ובקשה תקועה הקפיאה את הריצה לנצח.
var EXCL_FETCH_MS=25000;
function exclFetchFn(){
  return function(u){
    try{leaseStep(leaseGet()&&leaseGet().step||'שולף');}catch(e){}
    var ctl=null; try{ctl=new AbortController();}catch(e){}
    var opts={credentials:'include'};
    if(ctl)opts.signal=ctl.signal;
    return new Promise(function(res,rej){
      var done=false;
      var timer=setTimeout(function(){
        if(done)return; done=true;
        try{if(ctl)ctl.abort();}catch(e){}
        rej(new Error('פסק זמן ('+Math.round(EXCL_FETCH_MS/1000)+'ש׳)'));
      },EXCL_FETCH_MS);
      fetch(u,opts).then(function(r){return r.text();}).then(function(t){
        if(done)return; done=true; clearTimeout(timer);
        try{leaseStep(leaseGet()&&leaseGet().step||'שולף');}catch(e){}
        res(t);
      }).catch(function(e){
        if(done)return; done=true; clearTimeout(timer); rej(e);
      });
    });
  };
}
function exclRunPublic(){
  var fetchFn=exclFetchFn();
  // רק סניפי Family? מדלגים על גילוי המדריך ועל שאר המשרדים — סריקה קצרה וממוקדת.
  var famOnly=false; try{famOnly=location.hash.indexOf(EXCL_FAM_FLAG)>-1;}catch(e){}
  if(famOnly){
    leaseOpen(Date.now(), (typeof famOnly!=='undefined'&&famOnly)?'fam':'full');
    log('🏠 סורק רק את סניפי רימקס Family ('+EXCL_OFFICES.length+')');
    lastScanMsg='🏠 סריקת Family התחילה ('+EXCL_OFFICES.length+' סניפים)';
    try{postHB('ok');}catch(e){}
    exclScanOffices(EXCL_OFFICES.slice(), fetchFn, {famOnly:1, total:EXCL_OFFICES.length});
    return;
  }
  // דופק לטאב הסריקה — המתזמן בטאב פלוס יודע שהסריקה חיה ולא משגר כפול; מת → שיגור-מחדש עם resume
  leaseOpen(Date.now(), (typeof famOnly!=='undefined'&&famOnly)?'fam':'full');
  leaseStep('גילוי המדריך');
  log('🏢 מגלה משרדים מהמדריך…');
  lastScanMsg='🏢 סריקת משרדים התחילה';
  try{postHB('ok');}catch(e){}
  offPlanFor(fetchFn,function(offices,dirDiag){
    if(!offices.length){log('🏢 גילוי המדריך נכשל — נופלים לרשימה הקבועה');offices=EXCL_OFFICES;}
    log('🏢 בסבב '+offices.length+' משרדים (ראשיים '+dirDiag.main+', קטנים '+dirDiag.small+') מתוך '+dirDiag.total+' מוכרים');
    exclScanOffices(offices,fetchFn,dirDiag);
  });
}
// ═══ נווט-ואסוף (v13, בטא) ═══════════════════════════════════════════════
// Radware חוסם fetch ישיר לעמודי המשרד (אומת 09/09: דף "Verifying your browser").
// אבל ניווט אמיתי של הדפדפן עובר את האתגר — בדיוק כמו הזרם הפרטי, שלא נחסם
// חודשים. כאן: הטאב מנווט לעמוד /forsale?page=N של כל סניף, יד2 טוען בעצמו,
// ואנחנו קוראים את __NEXT_DATA__ מה-document הטעון (אותם פרסרים כמו ה-fetch).
// מכונת-מצבים חוצת-ניווטים: המצב ב-GM (ysNav), כל טעינה ממשיכה מהמקום.
var NAV_FLAG='ysnav';                 // בהאש של ה-URL — מסמן שזה טאב נווט-ואסוף
var NAV_KEY='ysNav';                  // מצב הריצה ב-GM
var NAV_PAGE_MAX=40;
var NAV_DIR_MAX=30;                   // עמודי המדריך בשלב הגילוי
function navState(){ try{return JSON.parse(gmGet(NAV_KEY,'null'))||null;}catch(e){return null;} }
function navSave(st){ gmSet(NAV_KEY, st?JSON.stringify(st):'null'); }
function navUrl(id,page){ return 'https://www.yad2.co.il/realestate/agency/'+id+'/forsale?page='+page+'#'+NAV_FLAG; }
function navDirUrl(page){ return EXCL_DIRECTORY+'&page='+page+'#'+NAV_FLAG; }
function navOfficeAt(state){ var o=state.offices&&state.offices[state.idx]; return o?(typeof o==='object'?o:{id:String(o),name:'Re/max Family'}):null; }
// מסדר את המשרדים: שלושת סניפי Family ראשונים (הדאטה שלנו נוחתת מוקדם), השאר אחריהם
function navArrange(list){
  var fam=list.filter(function(o){return isFamId(o.id);});
  var rest=list.filter(function(o){return !isFamId(o.id);});
  return fam.concat(rest);
}
// לב הלוגיקה — טהור וניתן-לבדיקה: בהינתן המצב ו-HTML הנוכחי, מה הצעד הבא.
// שני שלבים: 'discover' (מנווט את המדריך, מחלץ מזהי משרדים) ו-'offices' (סורק כל משרד).
// מחזיר {state, act:'navigate'|'post', url?, officeId?, officeName?, rows?, nextUrl?, thenDone?}.
function navCollectAdvance(state, html){
  if(state.phase==='discover'){
    var dir=[]; try{dir=exclParseDirectory(html)||[];}catch(e){}
    state.disc=state.disc||{};
    var fresh=0;
    dir.forEach(function(o){ if(o&&o.id&&!state.disc[o.id]){ state.disc[o.id]=o; fresh++; } });
    state.dirPage=state.dirPage||1;
    state.probe={phase:'discover', found:dir.length, total:Object.keys(state.disc).length, dirPage:state.dirPage};
    if(fresh>0 && state.dirPage<NAV_DIR_MAX){
      state.dirPage++;
      return {state:state, act:'navigate', url:navDirUrl(state.dirPage)};
    }
    // גילוי הסתיים — Family תמיד נכנס, מסדרים, ומתחילים לסרוק משרדים
    var all=state.disc||{};
    FAMILY_IDS.forEach(function(id){ if(!all[id]) all[id]={id:Number(id),name:'Re/max Family'}; });
    state.offices=navArrange(Object.keys(all).map(function(k){return all[k];}));
    state.phase='offices'; state.idx=0; state.page=1; state.rows={};
    if(!state.offices.length) return {state:state, act:'post', officeId:null, rows:[], thenDone:true, nextUrl:null};
    var o0=navOfficeAt(state);
    return {state:state, act:'navigate', url:navUrl(o0.id,1)};
  }
  // phase==='offices'
  var nd=null; try{nd=exclParseNextData(html);}catch(e){}
  var found = nd?exclFindListings(nd):[];   // מערך פריטים, כל אחד עם .token
  state.rows=state.rows||{};
  found.forEach(function(it){
    var tok=it&&it.token; if(!tok||state.rows[tok])return;
    var r=exclMapItem(it); r.excl=exclIsExclusive(it)?'1':'0';
    r.link='https://www.yad2.co.il/realestate/item/'+tok;
    state.rows[tok]=r;
  });
  var cur=navOfficeAt(state);
  state.probe={phase:'offices', items:found.length, hasNextData:!!nd, total:Object.keys(state.rows).length, office:cur&&cur.id, page:state.page};
  if(found.length>0 && state.page<NAV_PAGE_MAX){
    state.page++;
    return {state:state, act:'navigate', url:navUrl(cur.id, state.page)};
  }
  // סניף הסתיים — אוספים לשליחה, מתקדמים לסניף הבא
  var rows=Object.keys(state.rows).map(function(k){return state.rows[k];});
  state.idx++; state.page=1; state.rows={};
  var done=state.idx>=state.offices.length;
  var nxt=done?null:navOfficeAt(state);
  // v13.42: הסניף נגמר בדף בלי __NEXT_DATA__ (חסימה/דף שבור) ולא בדף תקין בלי מודעות → סריקה חלקית
  return {state:state, act:'post', officeId:cur&&cur.id, officeName:(cur&&cur.name)||'Re/max Family', rows:rows, thenDone:done, nextUrl:done?null:navUrl(nxt.id,1), partial:!nd};
}
// הפעלה מהפאנל (plus.yad2). mode:'all' = גילוי כל המשרדים ואז סריקה; אחרת 3 סניפי Family בלבד.
function navCollectStart(mode){
  var now=Date.now();
  if(!mayScan())return {ok:false,msg:scanOwnerMsg()};
  if(!exclForceArmed() && !exclDeadNow(now)){ exclForceArm=now; return {ok:false,msg:'סריקה פעילה — '+leaseWhy(now)+'. לחץ שוב כדי להפעיל בכל זאת'}; }
  leaseClear();
  var openUrl, msg;
  if(mode==='all'){
    navSave({phase:'discover', disc:{}, dirPage:1, offices:[], idx:0, page:1, rows:{}, t0:now});
    openUrl=navDirUrl(1); msg='נווט-ואסוף לכל המשרדים התחיל — מגלה מהמדריך, נפתח טאב, אל תסגור';
  } else {
    navSave({phase:'offices', offices:FAMILY_IDS.map(function(id){return {id:Number(id),name:'Re/max Family'};}), idx:0, page:1, rows:{}, t0:now});
    openUrl=navUrl(FAMILY_IDS[0],1); msg='נווט-ואסוף התחיל — '+FAMILY_IDS.length+' סניפים, נפתח טאב, אל תסגור';
  }
  leaseOpen(now,'nav');
  try{ GM_openInTab(openUrl,{active:true,insert:true}); }catch(e){ return {ok:false,msg:'פתיחת טאב נכשלה: '+e}; }
  return {ok:true,msg:msg};
}
// רץ על טאב www כשההאש מכיל ysnav — קורא את העמוד הטעון וממשיך את המכונה
function navCollectStep(){
  var st=navState();
  if(!st){ log('🧭 נווט-ואסוף: אין מצב — סוגר'); try{window.close();}catch(e){} return; }
  if(!leaseOwn()){ log('🧭 החכירה הוחלפה — סוגר'); try{window.close();}catch(e){} return; }
  var disc=(st.phase==='discover');
  leaseStep(disc?('נווט·גילוי עמ׳ '+(st.dirPage||1)):('נווט '+(st.idx+1)+'/'+(st.offices?st.offices.length:'?')+' עמ׳ '+st.page));
  var html=''; try{html=document.documentElement.outerHTML;}catch(e){}
  var blocked=false; try{blocked=looksBlocked(html);}catch(e){}
  var res=navCollectAdvance(st, blocked?'':html);   // עמוד חסום = 0 פריטים → סוגר את הסניף
  navSave(res.state);
  var pr=res.state.probe||{};
  if(disc) lastScanMsg='🧭 גילוי משרדים · עמ׳ '+(st.dirPage||1)+' · '+(pr.total||0)+' נמצאו'+(blocked?' · ⚠️ נחסם':'');
  else lastScanMsg='🧭 נווט '+(st.idx+1)+'/'+(st.offices?st.offices.length:'?')+' · עמ׳ '+st.page+' · '+(pr.items||0)+' פריטים'+(blocked?' · ⚠️ נחסם':'')+(pr.hasNextData===false?' · ⚠️ אין NEXT_DATA':'');
  try{postHB('ok');}catch(e){}
  if(res.act==='navigate'){
    setTimeout(function(){ try{location.href=res.url;}catch(e){} }, humanGap(2500,2500));
    return;
  }
  // act==='post' — שולחים את הסניף (אם יש שורות), ואז לסניף הבא או סיום
  var finish=function(){
    if(res.thenDone){
      navSave(null); leaseClose();
      lastScanMsg='🧭 נווט-ואסוף הושלם'; try{postHB('ok');}catch(e){}
      ledgerAdd({kind:'nav',ms:Date.now()-(st.t0||Date.now()),offices:(res.state.offices?res.state.offices.length:0),ok:(res.state.offices?res.state.offices.length:0),blocked:0,done:true});
      setTimeout(function(){try{window.close();}catch(e){}},3000);
    } else {
      setTimeout(function(){ try{location.href=res.nextUrl;}catch(e){} }, humanGap(3000,3000));
    }
  };
  if(res.rows&&res.rows.length && res.officeId){ exclPostOfficeOpts(res.officeName||'Re/max Family',res.officeId,res.rows,{partial:!!res.partial},function(){ finish(); }); }
  else finish();
}
// סיכום קומפקטי לפאנל: מונים + שמות שנשמרו, במקום שורה לכל משרד (v12.6 —
// אייל: הפאנל הוצף. הפירוט המלא נשאר בדיאגנוסטיקה, שנקראת מרחוק).
function exclRollup(summary){
  var saved=[],srverr=0,blocked=0,skipped=0,tot='',stopNote='',firstErr='';
  summary.forEach(function(e){
    e=String(e);
    if(e.indexOf('סה"כ:')===0){ tot=e; return; }
    if(/יד2 חסם|תקרת/.test(e)){ stopNote=e.slice(0,60); return; }   // סיבת עצירה — נשמרת קצר
    if(/✓/.test(e)){ saved.push(e.split(':')[0].trim()); return; }
    if(/שגיאת שרת|פסק זמן|network/.test(e)){ srverr++; if(!firstErr){var m=String(e).match(/(http=\d+[^·]*|פסק זמן[^·]*|network)/);firstErr=m?m[1].trim():'';} return; }
    if(/נחסם/.test(e)){ blocked++; return; }
    if(/דילוג|מנוחה/.test(e)){ skipped++; return; }
  });
  var parts=[];
  parts.push('נשמרו '+saved.length+(saved.length?' ('+saved.slice(0,4).join(', ')+(saved.length>4?'…':'')+')':''));
  if(srverr)parts.push(srverr+' שגיאת שרת'+(firstErr?' ('+firstErr+')':''));
  if(blocked)parts.push(blocked+' נחסמו');
  if(skipped)parts.push(skipped+' דילוג');
  if(stopNote)parts.push(stopNote);
  if(tot)parts.push(tot);
  return parts.join(' · ');
}
function exclScanOffices(OFFICES,fetchFn,dirDiag){
  // 🐞 08/09: חסימה של משרד אחד סגרה את כל הריצה (סניף 5628636 נחסם והסניף
  //    השלישי לא נסרק כלל). חסימה בודדת היא לרוב מקומית/רגעית; שלוש רצופות
  //    אומרות שיד2 סימן אותנו. blockRun = רצף, blockTot = סך הריצה.
  var i=0,summary=[],diags=[],doneThisRun=0,blocked=false,blockRun=0,blockTot=0,okTot=0,runT0=Date.now();
  var BLOCK_RUN_MAX=3;
  var prog=exclRunProg(Date.now()); // resume: משרדים שכבר נשלחו בריצה קטועה של היום — מדלגים
  // v16.2 (אייל 06/12): סניפי Family נסרקים פעם אחת בסבב, לא בכל ריצה שלו. רשומים בנפרד
  // (prog.fam) ורק בריצה מלאה — סריקת Family בלבד (כל שעתיים) לא נחסמת ולא חוסמת את הסבב.
  var famOnlyRun=!!(dirDiag&&dirDiag.famOnly);
  function offDone(o){ return isFamId(o.id) ? !!(!famOnlyRun&&prog.fam&&prog.fam[o.id]) : !!prog.ids[o.id]; }
  function offSetDone(id){ if(isFamId(id)){ if(!famOnlyRun){prog.fam=prog.fam||{};prog.fam[id]=1;} } else prog.ids[id]=1; }
  var skipped=OFFICES.filter(function(o){return offDone(o);}).length;
  log('🏢 סריקת בלעדיות מתחילה — '+OFFICES.length+' משרדים'+(skipped?(' (ממשיך ריצה קטועה, '+skipped+' כבר נסרקו)'):''));
  (function nextOffice(){
    // איבדנו את התור? ריצה אחרת השתלטה — עוצרים מיד וסוגרים את הטאב. בלי זה
    // טאב מוחלף ממשיך לסרוק במקביל, וזה מה שגרם לארבעה סורקים בו-זמנית (09/09).
    if(!leaseOwn()){
      ledgerAdd({kind:(dirDiag&&dirDiag.famOnly)?'fam':'full',ms:Date.now()-runT0,offices:OFFICES.length,ok:okTot,blocked:blockTot,done:false,why:'superseded'});
      log('🛑 ריצה אחרת השתלטה — עוצר וסוגר את הטאב');
      setTimeout(function(){try{window.close();}catch(e){}},500);
      return;
    }
    // נחסמנו (CAPTCHA) או שהגענו לתקרת המשרדים לריצה — עוצרים בלי לסמן את הנותרים כ"בוצעו".
    // ההתקדמות נשמרת, ובסריקה הבאה ממשיכים בדיוק מהמשרד הבא. חסימה → מנוחה לפני ניסיון חדש.
    // מדלגים מראש על מה שכבר נסרק בריצה הזו, כדי לדעת מי המשרד הבא באמת
    // סניפי Family נסרקים פעם אחת בסבב (prog.fam), ובסריקת Family בלבד — תמיד.
    while(i<OFFICES.length && offDone(OFFICES[i])) i++;
    var nxt=OFFICES[i]||null;
    // סניפי Family לא נספרים בתקרת המשרדים לריצה: הם המקור לנתוני המשרד שלנו,
    // שאר המשרדים הם מודיעין שוק ויכולים להמתין לריצה הבאה. חסימה עדיין עוצרת הכל.
    var famNext=!!(nxt && isFamId(nxt.id));
    if(blocked || (doneThisRun>=OFFICES_PER_RUN && !famNext)){
      var rest=OFFICES.filter(function(o){return !prog.ids[o.id]&&!isFamId(o.id);}).length;
      if(blocked){
        gmSet('ysExclCool',String(Date.now()+BLOCK_COOLDOWN_MIN*60000));
        summary.push('⛔ יד2 חסם — מנוחה '+BLOCK_COOLDOWN_MIN+' דק׳, נמשיך מ-'+rest+' משרדים');
        postHB('blocked');
      } else summary.push('⏸️ תקרת '+OFFICES_PER_RUN+' משרדים לסריקה — נותרו '+rest+' (סניפי Family נסרקו)');
      exclPostDiag({at:new Date().toISOString(),dir:dirDiag||null,blocked:blocked?1:0,offices:diags});
      var rollupStop='🏢 עצירה · '+exclRollup(summary);
      gmSet('ysExclLast',new Date().toLocaleTimeString('he-IL',{hour:'2-digit',minute:'2-digit'})+' '+rollupStop.slice(0,200));
      ledgerAdd({kind:(dirDiag&&dirDiag.famOnly)?'fam':'full',ms:Date.now()-runT0,offices:OFFICES.length,ok:okTot,blocked:blockTot,done:false,why:blocked?'blocked':'cap'});
      leaseClose();   // הריצה נגמרה
      lastScanMsg=rollupStop.slice(0,200);
      try{postHB(blocked?'blocked':'ok');}catch(e){}
      log('🏢 עצירה מסודרת: '+summary.join(' · '));
      setTimeout(function(){try{window.close();}catch(e){}},4000);
      return;
    }
    if(i>=OFFICES.length){
      // 🐞 v13.43 (08/10): ריצת Family בלבד סימנה את ריצת הבוקר כגמורה ומחקה את
      //    ההתקדמות שלה — חלק ב׳ של הבוקר בוטל ו-7 משרדים חיכו לערב. רק ריצה מלאה סוגרת.
      if(!(dirDiag&&dirDiag.famOnly)){
        var now=Date.now(),st=exclLoadState(now);
        exclDue(st,now).forEach(function(k){st[k].done=true;});
        exclSaveState(st);
        exclRunClear(); // הריצה הושלמה — הסריקה הבאה (ערב/מחר) מתחילה נקי
      }
      var exT=0,exF=0,phN=0;diags.forEach(function(d){exT+=d.exclTrue;exF+=d.exclFalse;phN+=d.phones;});
      summary.push('סה"כ: בלעדי '+exT+' · רגיל '+exF+' · טל '+phN);
      exclPostDiag({at:new Date().toISOString(),dir:dirDiag||null,offices:diags});
      var rollupDone='🏢 הושלמה · '+exclRollup(summary);
      gmSet('ysExclLast',new Date().toLocaleTimeString('he-IL',{hour:'2-digit',minute:'2-digit'})+' '+rollupDone.slice(0,200));
      ledgerAdd({kind:(dirDiag&&dirDiag.famOnly)?'fam':'full',ms:Date.now()-runT0,offices:OFFICES.length,ok:okTot,blocked:blockTot,done:true});
      leaseClose();
      lastScanMsg=rollupDone.slice(0,200);
      try{postHB('ok');}catch(e){}
      log('🏢 סריקה הושלמה: '+summary.join(' · '));
      setTimeout(function(){try{window.close();}catch(e){}},4000);
      return;
    }
    var office=OFFICES[i++];
    leaseStep('משרד '+i+'/'+OFFICES.length+' · '+office.name);
    if(offDone(office)){setTimeout(nextOffice,50);return;} // נסרק כבר בסבב — הלאה
    offMark(office.id,Date.now());
    exclCrawlOffice(office,fetchFn,function(name,part,page,n){
      // הפירור העמוק: כל עמוד מעדכן את שלב החכירה לתת-השלב האמיתי (סוכן/עמוד),
      // כדי שמוות בתוך משרד יצביע במדויק ולא רק "משרד N/M" (09/09).
      try{leaseStep('משרד '+i+'/'+OFFICES.length+' · '+part+' עמ׳ '+page);}catch(e){}
      log('🏢 '+name+' '+part+' עמ׳ '+page+': '+n);
    },function(rowsArr,diag){
      if(diag)diags.push(diag);
      if(diag&&diag.blocked){ // עמוד CAPTCHA — לא מסמנים "בוצע"
        blockRun++; blockTot++;
        summary.push(office.name+': ⛔ נחסם');
        if(blockRun>=BLOCK_RUN_MAX){
          blocked=true;
          log('⛔ '+blockRun+' חסימות רצופות — יד2 סימן אותנו, עוצר את הסריקה');
          setTimeout(nextOffice,500); return;
        }
        // חסימה בודדת: נסיגה ארוכה וממשיכים למשרד הבא. הריצה לא מתה בגלל עמוד אחד.
        // הנסיגה (2-4 דק') היא שטח עיוור — בלי leaseStep כאן, מוות בזמנה נראה
        // כאילו נתקע ב"שומר" של המשרד הקודם (09/09).
        try{leaseStep('משרד '+i+' נחסם — נסיגה '+blockRun+'/'+BLOCK_RUN_MAX);}catch(e){}
        log('⛔ '+office.name+' נחסם ('+blockRun+'/'+BLOCK_RUN_MAX+') — נסיגה וממשיכים למשרד הבא');
        setTimeout(nextOffice,120000+Math.random()*120000); return;
      }
      blockRun=0;   // עמוד תקין — הרצף נשבר
      log('🏢 '+office.name+': '+rowsArr.length+' מודעות נאספו');
      if(!rowsArr.length){summary.push(office.name+': 0 (דילוג)');offSetDone(office.id);if(!isFamId(office.id))doneThisRun++;exclRunSave(prog);setTimeout(nextOffice,4000+Math.random()*3000);return;} // אפס = לא שולחים (מגן על ה-delisting)
      // מי הסוכן? למודעות שלא שויכו לסוכן — שולפים מדף המודעה עצמו (שם + טלפון סוכן), מוגבל בכמות
      var agStats={};
      fetchItemAgents(rowsArr, office.name, fetchFn, ITEM_AGENTS_PER_SCAN,
        function(k,n,ok){ if(k%5===0||k===n) log("👤 "+office.name+" סוכנים "+k+"/"+n+" ("+ok+" נמצאו)"); },
        function(gotAgents){
          if(diag){ diag.agentsFetched=gotAgents; diag.ag=agStats; diag.noAgent=rowsArr.filter(function(r){return !isRealAgent(r.agent,office.name);}).length; }
          leaseStep('שומר '+office.name+' ('+rowsArr.length+')');
          if(diag&&diag.partial) log('⚠️ '+office.name+': סריקה חלקית ('+diag.gaps.length+' דפים חסרים: '+diag.gaps.slice(0,3).join(', ')+') — נשמרת בלי לסמן ירידות');
          exclPostOfficeOpts(office.name,office.id,rowsArr,{partial:!!(diag&&diag.partial),deals:(diag&&diag.deals)||null},function(err,res){
            // מדווחים גם מה *נבדק*, לא רק מה שנוסף: סריקה תקינה בלי מודעות חדשות
            // נראתה קודם כמו "0 · 0 · 0" — כאילו לא רצה כלל (אייל, 30/08).
            var up=(diag&&diag.upgraded)||0, ag=(res.exclAgentUpd||0)+gotAgents;
            // ⚠️ 09/09: כאן נזרקה הראיה. לוכד-הראיות של v11.7 מילא את err עם
            //    http=<status> ו-90 תווים מהתשובה, והשורה הזו הדפיסה 'שגיאה' יבש.
            summary.push(office.name+': '+(err?String(err).slice(0,60):(
              '✓ '+rowsArr.length+' נבדקו'
              +(res.exclAdded?(' · '+res.exclAdded+' חדשים'):'')
              +(up?(' · '+up+' שמות סוכן'):'')
              +(ag?(' · '+ag+' פרטי סוכן'):'')
              +(res.exclDelisted?(' · '+res.exclDelisted+' ירדו'):'')
              +((!res.exclAdded&&!up&&!ag&&!res.exclDelisted)?' · ללא שינוי':'')
            )));
            if(!err){okTot++;offSetDone(office.id);if(!isFamId(office.id))doneThisRun++;exclRunSave(prog);} // שגיאה → לא מסומן, יישלח שוב בשיגור הבא
            setTimeout(nextOffice,14000+Math.random()*10000); // הפוגה בין משרדים — 14-24ש' מרווח POST-ים כדי שגוגל לא תחסום-קצב (09/09)
          });
        }, agStats, office.id);
    });
  })();
}
try{window.__ysExclSchedule=exclSchedule;window.__ysExclDue=exclDue;window.__ysExclParseNextData=exclParseNextData;window.__ysExclFindListings=exclFindListings;window.__ysExclMapItem=exclMapItem;window.__ysItemImage=itemImage;window.__ysItemImages=itemImages;window.__ysItemPageImages=itemPageImages;window.__ysApplyGallery=applyGallery;window.__ysItemFeatures=itemFeatures;window.__ysApplyFeatures=applyFeatures;window.__ysFeatLoad=featLoad;window.__ysFeatSave=featSave;window.__ysGalLoad=galLoad;window.__ysGalIsDone=galIsDone;window.__ysGalSave=galSave;window.__ysGalConsts={GALLERY_BACKFILL:GALLERY_BACKFILL,GALLERY_BACKFILL_FAMILY:GALLERY_BACKFILL_FAMILY,GAL_MAX_ENTRIES:GAL_MAX_ENTRIES};window.__ysExclIsExclusive=exclIsExclusive;window.__ysExclBrokerIds=exclBrokerIds;window.__ysExclBrokerName=exclBrokerName;window.__ysExclOfficeName=exclOfficeName;window.__ysExclCrawlOffice=exclCrawlOffice;window.__ysExclLoadState=exclLoadState;window.__ysExclRunPublic=exclRunPublic;window.__ysExclParseDirectory=exclParseDirectory;window.__ysIsRealAgent=isRealAgent;window.__ysLooksBlocked=looksBlocked;window.__ysExclSchedTick=exclSchedTick;window.__ysFamDue=famDue;window.__ysFamTick=famTick;window.__ysSaveRows=saveRows;window.__ysPostHB=postHB;window.__ysTapForTest=tap;window.__ysConstsExcl={OFFICES_PER_RUN:OFFICES_PER_RUN,BLOCK_COOLDOWN_MIN:BLOCK_COOLDOWN_MIN,ITEM_AGENTS_PER_SCAN:ITEM_AGENTS_PER_SCAN};window.__ysParseItemAgent=parseItemAgent;window.__ysItemDesc=itemDesc;window.__ysFetchItemAgents=fetchItemAgents;window.__ysApplyAgents=applyAgents;window.__ysAgentCache=agentCache;window.__ysExclDiscoverOffices=exclDiscoverOffices;window.__ysFamilyIds=FAMILY_IDS;window.__ysIsFamId=isFamId;window.__ysExclScanNow=exclScanNow;window.__ysExclScanFamilyNow=exclScanFamilyNow;window.__ysLeaseLive=leaseLive;window.__ysLeaseWhy=leaseWhy;window.__ysLeaseOpen=leaseOpen;window.__ysLeaseClose=leaseClose;window.__ysLeaseClear=leaseClear;window.__ysLedgerAdd=ledgerAdd;window.__ysLedgerGet=ledgerGet;window.__ysLeaseReap=leaseReap;window.__ysLeaseStep=leaseStep;window.__ysLeaseOwn=leaseOwn;window.__ysExclFetchFn=exclFetchFn;window.__ysExclForceArmed=exclForceArmed;window.__ysExclForceArmSet=function(t){exclForceArm=t;};window.__ysProfCandKey='ysProfCand';window.__ysHumanGap=humanGap;window.__ysJitterCap=jitterCap;window.__ysShuffle=shuffle;window.__ysExclScanOffices=exclScanOffices;window.__ysExclRollup=exclRollup;window.__ysNavCollectAdvance=navCollectAdvance;window.__ysNavUrl=navUrl;window.__ysNavState=navState;window.__ysNavSave=navSave;window.__ysNavCollectStart=navCollectStart;window.__ysNavArrange=navArrange;window.__ysNavDirUrl=navDirUrl;window.__ysNavCollectStep=navCollectStep;window.__ysExclPostOffice=exclPostOffice;window.__ysExclPostOfficeOpts=exclPostOfficeOpts;window.__ysQuietWin=quietWin;window.__ysInQuiet=inQuiet;window.__ysIsActive=isActive;window.__ysPagePhones=pagePhones;window.__ysNormPhone=normPhone;window.__ysExclScanDead=exclScanDead;window.__ysExclRunProg=exclRunProg;window.__ysExclDayStr=exclDayStr;window.__ysBuildPanel=buildPanel;window.__ysPanelKeeper=panelKeeper;window.__ysInit=init;window.__ysStep=step;}catch(e){}

// ===== סימן-חיים + התאוששות SMS אוטומטית =====
var LOGIN_PHONE='0505709865';  // הנייד שממלאים אוטומטית בכניסה מחדש
var HB_MIN=10, lastHB=0, lastFill=0;
// v16.3 (08/12, צילום אייל): עמוד 'Are you for real?' (hCaptcha של יד2) נפתח בטאב עצמו אחרי ריענון/טאב חדש.
// הסורק המשיך לדווח 'ok' והכל עמד בשקט שעות. עכשיו: מזהים את העמוד, מדווחים 'captcha' (מייל לאייל)
// ולא נוגעים בדף — לא מרעננים ולא סורקים עד שאדם מסמן 'אני לא רובוט' ולוחץ Submit.
var captchaSince=0;
function looksCaptchaPage(){
  try{
    var t=(document.title||'')+' '+((document.body&&document.body.innerText)||'').slice(0,4000);
    return /Are you for real|Captcha Digest/i.test(t);
  }catch(e){ return false; }
}
// זהות מכונה קצרה (מק/ווינדוס + 4 תווים אקראיים, נשמרת מקומית). נוסעת בסימן-החיים
// כדי שאפשר יהיה לראות מרחוק איזו מכונה סורקת — ואם שתיים סורקות במקביל, זה יתגלה מיד.
function machineId(){
  try{
    // ⚠️ אחסון של טמפרמונקי (gm) ולא localStorage: הפאנל יושב על plus.yad2.co.il
    // וטאב הסריקה על www.yad2.co.il — שני origin נפרדים, ולכן נוצרו שני מזהים
    // לאותה מכונה (win-yahv / win-6krq). gm משותף לכל הסקריפט (v9.5).
    var k='yad2_machine_v1', v=gmGet(k,'')||localStorage.getItem(k);
    if(v && !gmGet(k,'')) gmSet(k,v);      // מיגרציה: מזהה קיים עובר לאחסון המשותף
    if(!v){
      var ua=String(navigator.userAgent||'');
      var os=/Windows/i.test(ua)?'win':(/Mac/i.test(ua)?'mac':'pc');
      v=os+'-'+Math.random().toString(36).slice(2,6);
      gmSet(k,v); try{localStorage.setItem(k,v);}catch(e){}
    }
    return v;
  }catch(e){ return '?'; }
}
// האם המכונה הזו מורשית לסרוק? ברירת מחדל: כן (עד שהשרת אומר במפורש שלא).
function mayScan(){ return gmGet('ysMayScan','1')!=='0'; }
function scanOwnerMsg(){
  var o=gmGet('ysScanOwner','');
  return 'סריקה מושבתת במכונה הזו'+(o?(' — הבעלות על '+o):'')+'. אפשר להעביר אותה מה-CRM';
}
function postHB(status){
  try{ if((status||'ok')==='ok' && looksCaptchaPage()) status='captcha'; }catch(e){}
  // last = תמצית מצב הסריקה (נקרא מרחוק ב-?health=1) כדי שנדע אם היא רצה/נתקעה בלי גישה למכשיר
  // הגרסה נוסעת עם סימן-החיים: ?health=1 מגלה מרחוק איזו גרסה רצה על כל מכונה
  var last='v'+VER+' '+machineId()+' · '+(scanStart?'סורק כרגע · ':'')+(lastScanMsg||'');
  // תשובת סימן-החיים נושאת את הבעלות על הסריקה. ברירת המחדל מתירנית בכוונה:
  // רק "אתה לא הבעלים" מפורש משתיק את המכונה. תשובה שבורה/דף שגיאה של גוגל
  // לא משנה דבר — אחרת תקלת רשת הייתה משביתה את הסריקה בשקט (09/09).
  try{GM_xmlhttpRequest({method:'POST',url:WEBHOOK,
    data:'secret='+encodeURIComponent(SECRET)+'&action=hb&status='+encodeURIComponent(status||'ok')
        +'&machine='+encodeURIComponent((function(){try{return machineId();}catch(e){return '';}})())
        +'&last='+encodeURIComponent(last.slice(0,200)),
    headers:{'Content-Type':'application/x-www-form-urlencoded'},timeout:30000,
    onload:function(r){
      var j=null; try{j=JSON.parse(r.responseText);}catch(e){}
      if(!j||typeof j!=='object'||typeof j.mayScan!=='boolean')return;   // לא הבנתי — לא נוגע
      gmSet('ysMayScan', j.mayScan?'1':'0');
      gmSet('ysScanOwner', String(j.owner||''));
    },onerror:function(){},ontimeout:function(){}});}catch(e){}
}
// מחוברים? יש API של נכסים = כן. אחרת, אם יש שדה טלפון/מסך כניסה = מנותקים
function looksLoggedOut(){
  // v14.8 (29/10, מייל 'יד2 ביקש התחברות' בזמן שהסורק עבד): באתר החדש כל טופס עם שדה טלפון
  // (לקוח/ליד) נראה כמו מסך כניסה. שם ניתוק אמיתי = שגיאת הרשאה מה-API (npAuthLost) בלבד.
  if(IS_NEWPLUS)return false;
  if(latestApiTemplate())return false;
  var body=document.body?(document.body.innerText||''):'';
  var hasLogin=/התחבר|כניסה|קוד אימות|SMS|הזן.{0,10}טלפון/i.test(body);
  return hasLogin && !!phoneField();
}
function phoneField(){return document.querySelector('input[type=tel],input[name*=phone i],input[id*=phone i],input[placeholder*=טלפון],input[placeholder*=נייד]');}
function otpField(){var f=document.querySelector('input[autocomplete=one-time-code],input[name*=code i],input[name*=otp i],input[placeholder*=קוד],input[maxlength="4"],input[maxlength="6"]');return f;}
// כתיבה לשדה React (native setter + אירועי input/change)
function setVal(el,val){try{var proto=Object.getPrototypeOf(el);var pd=Object.getOwnPropertyDescriptor(proto,'value');if(pd&&pd.set)pd.set.call(el,val);else el.value=val;el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));}catch(e){}}
function clickByText(words){var bs=document.querySelectorAll('button,[role=button],a,input[type=submit]');for(var i=0;i<bs.length;i++){var tx=((bs[i].innerText||bs[i].value||'')+'').trim();for(var j=0;j<words.length;j++){if(tx.indexOf(words[j])>-1){try{bs[i].click();return true;}catch(e){}}}}return false;}
function pollCode(){
  try{GM_xmlhttpRequest({method:'POST',url:WEBHOOK,data:'secret='+encodeURIComponent(SECRET)+'&action=getcode',headers:{'Content-Type':'application/x-www-form-urlencoded'},onload:function(r){
    var code='';try{code=(JSON.parse(r.responseText)||{}).code||'';}catch(e){}
    if(code){var f=otpField();if(f){setVal(f,code);log('🔐 הוזן קוד SMS');setTimeout(function(){clickByText(['אישור','התחבר','כניסה','המשך','שלח']);},400);}}
  },onerror:function(){}});}catch(e){}
}
function tryAutoLogin(){
  var now=Date.now();
  var ph=phoneField();
  if(ph && !ph.value && now-lastFill>180000){ // מילוי נייד + שליחת קוד — פעם ב-3 דק' לכל היותר
    lastFill=now; setVal(ph,LOGIN_PHONE); log('📱 מילאתי את הנייד, שולח קוד');
    setTimeout(function(){clickByText(['שלח קוד','קבל קוד','המשך','שלח']);},500);
  }
  pollCode(); // בכל מקרה — אם הקוד כבר הוזן בטופס, נכניס אותו
}
function healthTick(){
  if(looksCaptchaPage()){ // v16.3: עמוד אימות פתוח — לא מרעננים (ריענון רק יקפיץ אותו שוב), רק מדווחים
    var nc=Date.now();
    if(!captchaSince){ captchaSince=nc; log('🛑 יד2 מציג "אני לא רובוט" — הסריקה עומדת עד שמסמנים ולוחצים Submit'); lastHB=0; }
    if(nc-lastHB>HB_MIN*60000){ lastHB=nc; postHB('captcha'); }
    return;
  }
  if(captchaSince){ captchaSince=0; lastHB=0; }
  if(scanWatchdog())return; // סריקה תקועה → ריענון; אין טעם להמשיך את הבדיקות
  var lo=looksLoggedOut()||!!npAuthLost, now=Date.now();
  if(now-lastHB>HB_MIN*60000 || lo){ lastHB=now; postHB(lo?'logged_out':'ok'); }
  if(lo&&!npAuthLost)tryAutoLogin();
}
try{window.__ysLooksLoggedOut=looksLoggedOut;window.__ysSetVal=setVal;window.__ysClickByText=clickByText;window.__ysHealthTick=healthTick;window.__ysScanWatchdog=scanWatchdog;window.__ysOnce=once;window.__ysFetchT=fetchT;window.__ysSrcKey=srcKey;window.__ysPageInfo=pageInfo;window.__ysOwnText=ownText;window.__ysPagerHint=pagerHint;window.__ysCurFromEl=curFromEl;window.__ysPagerInside=pagerInside;window.__ysPagerButtons=pagerButtons;window.__ysUiPaginateAll=uiPaginateAll;window.__ysLastTableSig=lastTableSig;window.__ysListings=LISTINGS;window.__ysOfficeIdSeen=officeIdSeen;window.__ysOfficeId=officeId;window.__ysProfileLabel=profileLabel;window.__ysProfileSwitch=profileSwitchMenu;window.__ysProfileSwitchAuto=profileSwitch;window.__ysDirectSwitch=directSwitch;window.__ysTimersWorker=!!__ysTimers.worker;window.__ysPairDecision=pairDecision;window.__ysAfterAutoScan=afterAutoScan;window.__ysDsPlan=dsPlan;window.__ysDsPickTarget=dsPickTarget;window.__ysDsVerify=dsVerifyAfterReload;window.__ysDsRestore=dsRestoreBackup;window.__ysProfSwitchWhy=function(){return profSwitchWhy;};window.__ysAccountButton=accountButton;window.__ysAccountPill=accountPill;window.__ysNormLabel=normLabel;window.__ysOpenAccountMenu=openAccountMenu;window.__ysAccountMenuRoot=accountMenuRoot;window.__ysAccountTriggers=accountTriggerCandidates;window.__ysActiveProfile=activeProfile;window.__ysProfileItems=profileItems;window.__ysNotProfile=notProfile;window.__ysScanState=function(v,msg){if(v!==undefined)scanStart=v;if(msg!==undefined)lastScanMsg=msg;return {scanStart:scanStart,paused:paused,lastScanMsg:lastScanMsg};};window.__ysScanDeps=function(d){scanDeps=d||{};};window.__ysNp={switch:npSwitch,authErr:npIsAuthErr,authRecover:npAuthRecover,authLost:function(){return npAuthLost;},refresh:npRefreshToken,resetRefresh:function(){npRefreshAt=0;},mapItem:npMapItem,fetchAll:npFetchAll,fetchPhones:npFetchPhones,offices:npOffices,run:npRunScan,date:npDate,featPlan:npFeatPlan,fetchFeat:npFetchFeat,itemAddr:npItemAddr,dealsUrl:npDealsUrl,dealsList:npDealsList,dealsFor:npDealsFor,applyFeat:npApplyFeat,itemDesc:npItemDesc,itemImage:npItemImage,get area(){return NP_AREA;},src:function(v){if(v!==undefined)NP_SRC=v;return NP_SRC;},consts:{get NP_PHONES_PER_SCAN(){return NP_PHONES_PER_SCAN;},get NP_FEAT_PER_SCAN(){return NP_FEAT_PER_SCAN;}}};window.__ysPriv={canScan:privCanScan,owner:privOwner,claim:privClaim,read:privLockRead,tick:privTick,id:TAB_ID,LOCK_MS:PRIV_LOCK_MS};window.__ysDs={setCookie:dsCookieSet,hostClean:dsHostDupClean,enabled:dsEnabled,disable:dsDisable,reEnable:dsReEnable,OFF_MS:DS_OFF_MS};window.__ysManualSave=manualSave;window.__ysRedact=ysRedact;window.__ysRunFullScan=runFullScan;window.__ysPostHB=postHB;window.__ysPostRows=postRows;window.__ysVer=VER;window.__ysMachineId=machineId;window.__ysPgDiag=function(){return pgDiag;};window.__ysRewind=uiRewindToFirst;window.__ysConsts={FETCH_TIMEOUT_MS:FETCH_TIMEOUT_MS,SCAN_MAX_MIN:SCAN_MAX_MIN,TOKENS_PER_SCAN:TOKENS_PER_SCAN,POST_RETRY_WAITS:POST_RETRY_WAITS};}catch(e){}

// כל שלב באתחול עטוף בנפרד — כשל בפאנל (או בכל שלב אחר) לא מפיל את הסריקה, את סימן-החיים
// ולא את תזמון המשרדים. זו הסיבה שהפאנל "נעלם" והכול מת איתו בגרסאות קודמות.
// ═══ v14.0 · האתר החדש של Yad2+ (www.yad2.co.il/realestate-plus) ═══════════════════
// 14/10: יד2 העבירו את Yad2+ לאתר חדש; plus.yad2.co.il מפנה אליו והסריקה הפרטית נעצרה (19:14).
// באתר החדש הרשימה מגיעה מ-API מסודר (נבדק בקונסול אצל אייל, 14/10):
//   GET gw.yad2.co.il/plus-realestate-new-properties/?page=N&perPage=100&sort=updated_at&dir=desc
//   GET gw.yad2.co.il/plus-realestate-new-properties/<token>/phone   ← הטלפון (וירטואלי) — בקשה לכל מודעה
//   GET gw.yad2.co.il/plus-realestate-broker/   ← custId של הסניף הפעיל
//   POST gw.yad2.co.il/auth/broker/switch-office {custId}   ← החלפת סניף (ואז ריענון)
// אין דפדוף בממשק: עמוד-עמוד ישירות מה-API. טלפונים בהדרגה (תקרה לסריקה + זיכרון קבוע).
var IS_NEWPLUS=location.host==='www.yad2.co.il' && /^\/realestate-plus/.test(location.pathname||'');
var NP_API='https://gw.yad2.co.il/plus-realestate-new-properties/';
var NP_AREA={'5628636':'area:6','8532791':'area:5'};   // קריות=area:6 · חיפה=area:5 — אותם מקורות כמו באתר הישן (רצף ב-CRM)
var NP_PER_PAGE=100, NP_PAGES_MAX=40, NP_PHONES_PER_SCAN=25, NP_PHONE_CACHE_MAX=8000;
var NP_SRC='';   // מקור הסריקה הפעילה באתר החדש — srcKey מחזיר אותו
function npDate(s){ var m=String(s||'').match(/^(\d{4})-(\d{2})-(\d{2})/); return m?(m[3]+'/'+m[2]+'/'+m[1]):''; }
function npDeal(id){ return id===1?'למכירה':(id===2?'להשכרה':''); }
// פריט מה-API החדש → אותה שורה כמו mapApiRow (כדי ש-Code.gs והאפליקציה לא ירגישו בהבדל)
function npMapItem(it,phones){
  it=it||{}; var a=it.address||{}, tok=String(it.token||''), pc=(phones&&tok&&phones[tok])||null;
  var city=String(a.city||'').trim();
  var street=[a.street,a.houseNumber].map(function(x){return String(x==null?'':x).trim();}).filter(Boolean).join(' ');
  var r={
    deal_type:npDeal(it.subcategoryId), address:[city,street].filter(Boolean).join(' '),
    property_type:String((it.propertyType&&it.propertyType.text)||''),
    rooms:it.roomsCount==null?'':it.roomsCount, floor:it.floor==null?'':it.floor,
    total_floors:it.buildingTopFloor==null?'':it.buildingTopFloor,
    price:String(it.price==null?'':it.price), contact:String(it.contactName||'').trim(),
    phone:pc?String(pc.p||''):'', price_update:'',
    sqm:it.squareMeters==null?'':it.squareMeters, neighborhood:String(a.neighborhood||''),
    link:tok?('https://www.yad2.co.il/realestate/item/'+tok):'',
    image:'', images:[], listing_date:npDate(it.updatedAt),
    city:city, street:street, description:''
  };
  r._orderId=it.orderId; r._token=tok; r._hasPhone=!!it.hasPhone;
  return r;
}
// v14.5 (28/10, אייל: 'כן תבנה'): מאפייני נכס נולד (מעלית/ממ"ד/מרפסת…) והטקסט של בעל הנכס.
// רשימת Yad2+ החדשה לא מכילה אותם (בדיקת קונסול 28/10) — רק דף המודעה הציבורי. רק מודעות חדשות:
// בסריקה הראשונה של כל מקור (area:5/area:6) כל המודעות הקיימות נרשמות 'ישנות' בלי בקשה, ומאז
// עד NP_FEAT_PER_SCAN חדשות בכל סריקה. נשמר ב-GM ומוחל על כל סריקה (אחרת סריקה הבאה דורסת).
var NP_FEAT_KEY='ysNpFeat', NP_FEAT_INIT_KEY='ysNpFeatInit', NP_FEAT_PER_SCAN=10, NP_FEAT_MAX=8000, NP_FEAT_TRIES=3, NP_FEAT_DESC_MAX=1500;
function npFeatLoad(){ try{ return JSON.parse(gmGet(NP_FEAT_KEY,'{}'))||{}; }catch(e){ return {}; } }
function npFeatInitLoad(){ try{ return JSON.parse(gmGet(NP_FEAT_INIT_KEY,'{}'))||{}; }catch(e){ return {}; } }
function npFeatSave(m,init){
  try{ var ks=Object.keys(m); if(ks.length>NP_FEAT_MAX){ ks.sort(function(x,y){return ((m[x]&&m[x].t)||0)-((m[y]&&m[y].t)||0);}); ks.slice(0,ks.length-NP_FEAT_MAX).forEach(function(k){delete m[k];}); }
       gmSet(NP_FEAT_KEY,JSON.stringify(m)); if(init)gmSet(NP_FEAT_INIT_KEY,JSON.stringify(init)); }catch(e){}
}
// מה לפתוח בסריקה הזו. {s:1}=ישנה (לא נפתחת) · {x,d}=נקרא · {f:n}=נכשל n פעמים
function npFeatPlan(items,m,init,src,now){
  items=(items||[]).filter(function(it){ return it&&it.token; });
  if(!init[src]){
    items.forEach(function(it){ if(!m[it.token]) m[it.token]={s:1,t:now}; });
    init[src]=1; return [];
  }
  return items.filter(function(it){ var e=m[it.token]; return !e||(!e.x&&!e.s&&(e.f||0)<NP_FEAT_TRIES); }).slice(0,NP_FEAT_PER_SCAN);
}
// הטקסט של בעל הנכס — רק מתוך המודעה עצמה (לפי token), לא ממודעות 'דומות' באותו דף
function npItemDesc(html,tok){
  var nd=exclParseNextData(html); if(!nd)return '';
  var own=null;
  (function walk(o,d){
    if(own||!o||typeof o!=='object'||d>12)return;
    if(Array.isArray(o)){o.forEach(function(x){walk(x,d+1);});return;}
    if(String(o.token||'')===String(tok)&&(o.metaData||o.inProperty)){ own=o; return; }
    for(var k in o)walk(o[k],d+1);
  })(nd,0);
  if(!own)return '';
  var keys=/^(description|info_text|freeText|adDescription|about|remarks)$/i, best='';
  (function walk(o,d){
    if(!o||typeof o!=='object'||d>6)return;
    for(var k in o){ var v=o[k];
      if(typeof v==='string'){ var t=v.trim(); if(keys.test(k)&&t.length>best.length&&/[֐-׿]/.test(t)&&!looksJunk(t))best=t; }
      else walk(v,d+1); }
  })(own,0);
  return best.replace(/\s+/g,' ').trim().slice(0,NP_FEAT_DESC_MAX);
}
// v15.9 (26/11, אייל: 'גם תמונה אחת על כל נכס חדש למכירה' → 'כן תבנה'): התמונה הראשית של המודעה עצמה
// (לפי token, לא של מודעה 'דומה') — מאותו דף שכבר נפתח בשביל המאפיינים. אפס בקשות נוספות ליד2.
function npItemImage(html,tok){
  var nd=exclParseNextData(html); if(!nd)return '';
  var own=null;
  (function walk(o,d){
    if(own||!o||typeof o!=='object'||d>12)return;
    if(Array.isArray(o)){o.forEach(function(x){walk(x,d+1);});return;}
    if(String(o.token||'')===String(tok)&&(o.metaData||o.inProperty)){ own=o; return; }
    for(var k in o)walk(o[k],d+1);
  })(nd,0);
  if(!own)return '';
  var im=itemImages(own)[0]||'';
  return /^https?:\/\//.test(im)?im:'';
}
function npFetchFeat(fetchFn,need,m,onProg){
  var i=0, got=0;
  return new Promise(function(resolve){
    (function next(){
      if(i>=need.length){ resolve(got); return; }
      var tok=String(need[i++].token);
      // v14.6: דף ציבורי — בלי עוגיות הכניסה (חשד: הדף הציבורי מוחק את הכניסה ל-Yad2+)
      fetchFn('https://www.yad2.co.il/realestate/item/'+tok,{credentials:'omit'}).then(function(html){
        if(looksBlocked(html)){ log('🛡️ נכס נולד: דף מודעה חסום — עוצרים את המאפיינים לסריקה הזו'); resolve(got); return; }
        var fx=itemFeatures(html,tok);
        var okp=false;
        if(fx||exclParseNextData(html)){ m[tok]={x:fx||[],d:npItemDesc(html,tok),t:Date.now()}; var _im=npItemImage(html,tok); if(_im)m[tok].i=_im; got++; okp=true; }
        else m[tok]={f:((m[tok]&&m[tok].f)||0)+1,t:Date.now()};
        if(onProg)onProg(i,need.length,got);
        // v15.3: הזיכרון נשמר אחרי כל מודעה — סריקה שנקטעת באמצע (ריענון/החלפת סניף) לא פותחת שוב את אותן מודעות ולא מבקשת שוב עסקאות
        var after=function(){ npFeatSave(m); setTimeout(next,humanGap(1400,2600)); };
        if(okp) npDealsFor(fetchFn,tok,html,m).then(function(n){ if(n)log('🏷️ נכס נולד '+tok+': '+n+' עסקאות באזור נשלחו לאפי'); setTimeout(after,humanGap(1200,2000)); });
        else after();
      }).catch(function(){
        m[tok]={f:((m[tok]&&m[tok].f)||0)+1,t:Date.now()};
        if(onProg)onProg(i,need.length,got);
        npFeatSave(m);
        setTimeout(next,humanGap(1800,2600));
      });
    })();
  });
}
// v15.1 (13/11, אייל: 'בכל נכס ביד2 יש עסקאות שנמכרו באזור — הסורק יכול לשאוב' → 'כן רק לנכס נולד'):
// בדף המודעה שכבר נפתח (מאפיינים) יש את קודי הכתובת ונקודת הציון; בקשה אחת ל-latest-deals-completed
// (אותה בקשה שהדף עצמו שולח, limit=50 — נבדק בקונסול: 50 עסקאות, ~4 שנים) → לאפי, למאגר העסקאות של ה-CMA.
// רק במודעות שנפתחות בסריקה הזו (חדשות, עד NP_FEAT_PER_SCAN), פעם אחת למודעה. בלי מפתח (ysCmaKey) — כבוי.
var NP_DEALS_API='https://gw.yad2.co.il/latest-deals-completed/', NP_DEALS_LIMIT=200,   // v16.0 (01/12): נבדק בקונסול — limit=200 מחזיר 200 עסקאות בבקשה אחת (התקרה בצד אפי)
   
    NP_DEALS_POST='https://remax-bot.onrender.com/v2/api/cma/yad2_deals', NP_DEALS_KEY='ysCmaKey';
function npItemAddr(html,tok){
  var nd=exclParseNextData(html); if(!nd)return null;
  var own=null;
  (function walk(o,d){
    if(own||!o||typeof o!=='object'||d>12)return;
    if(Array.isArray(o)){o.forEach(function(x){walk(x,d+1);});return;}
    if(String(o.token||'')===String(tok)&&o.address&&typeof o.address==='object'){ own=o.address; return; }
    for(var k in o)walk(o[k],d+1);
  })(nd,0);
  if(!own)return null;
  var id=function(k){ var v=own[k]; return (v&&typeof v==='object')?(v.id==null?'':String(v.id)):''; };
  // v15.2 (13/11): רק הקריות וקרית חיים — סריקת חיפה מביאה מודעות מכל העיר, והאפליקציה מציגה רק את קרית חיים
  var tx=function(k){ var v=own[k]; return String((v&&typeof v==='object')?(v.text||''):(v||'')).replace(/קריית/g,'קרית'); };
  var cityT=tx('city'), nbT=tx('neighborhood');
  if(!/קרית (ביאליק|מוצקין|ים|אתא)/.test(cityT) && !/קרית חיים/.test(cityT+' '+nbT)) return null;
  var c=own.coords||{};
  var q={topArea:id('topArea'),area:id('area'),city:id('city'),neighborhood:id('neighborhood'),street:id('street')};
  if(!q.city||c.lat==null||c.lon==null)return null;
  q.coords=String(c.lat)+','+String(c.lon);
  return q;
}
function npDealsUrl(q){
  var p=['limit='+NP_DEALS_LIMIT,'page=1','sortBy=distance','order=asc'];
  ['topArea','area','city','neighborhood','street','coords'].forEach(function(k){ if(q[k])p.push(k+'='+encodeURIComponent(q[k])); });
  return NP_DEALS_API+'?'+p.join('&');
}
function npDealsList(j){
  var d=j&&j.data; if(Array.isArray(d))return d;
  if(d&&Array.isArray(d.results))return d.results;
  return [];
}
function npPostDeals(tok,deals){
  var key=gmGet(NP_DEALS_KEY,''); if(!key||!deals.length)return Promise.resolve(false);
  return new Promise(function(resolve){
    try{
      GM_xmlhttpRequest({method:'POST',url:NP_DEALS_POST,data:JSON.stringify({token:tok,deals:deals}),
        headers:{'Content-Type':'application/json','X-CMA-Key':key},timeout:30000,
        onload:function(r){ resolve(!!(r&&r.status===200)); },onerror:function(){resolve(false);},ontimeout:function(){resolve(false);}});
    }catch(e){ resolve(false); }
  });
}
// דף המודעה כבר אצלנו → קודי הכתובת → בקשת העסקאות → אפי. כל כשל — שקט (לא עוצר את המאפיינים)
function npDealsFor(fetchFn,tok,html,m){
  if(!gmGet(NP_DEALS_KEY,'')||(m[tok]&&m[tok].dl!=null))return Promise.resolve(0);
  var q=npItemAddr(html,tok); if(!q)return Promise.resolve(0);
  return fetchFn(npDealsUrl(q),{credentials:'omit'}).then(function(t){
    var j=null; try{ j=JSON.parse(t); }catch(e){}
    var arr=npDealsList(j);
    return npPostDeals(tok,arr).then(function(ok){ if(m[tok])m[tok].dl=ok?arr.length:-1; return ok?arr.length:0; });
  }).catch(function(){ return 0; });
}
function npApplyFeat(rows,m){
  (rows||[]).forEach(function(r){
    var e=m[String(r._token||'')]; if(!e)return;
    if(e.x&&e.x.length) r.tags=e.x.join(';');
    if(e.d&&!r.description) r.description=e.d;
    if(e.i&&!r.image&&/^https?:\/\//.test(String(e.i))){ r.image=String(e.i); r.images=[r.image]; }   // v15.9
  });
}
function npPhonesLoad(){ try{ return JSON.parse(gmGet('ysNpPhones','{}'))||{}; }catch(e){ return {}; } }
function npPhonesSave(m){
  try{ var ks=Object.keys(m); if(ks.length>NP_PHONE_CACHE_MAX){ ks.sort(function(x,y){return (m[x].t||0)-(m[y].t||0);}); ks.slice(0,ks.length-NP_PHONE_CACHE_MAX).forEach(function(k){delete m[k];}); }
       gmSet('ysNpPhones',JSON.stringify(m)); }catch(e){}
}
function npJson(fetchFn,url,opts){
  return fetchFn(url,opts).then(function(t){ var j=null; try{ j=JSON.parse(t); }catch(e){} if(!j||!j.data) throw new Error('bad '+String(t||'').slice(0,60)); return j.data; });
}
// הסניף הפעיל + הסניף השני (לסירוגין)
function npOffices(fetchFn){
  return npJson(fetchFn,'https://gw.yad2.co.il/plus-realestate-broker/').then(function(cur){
    return npJson(fetchFn,'https://gw.yad2.co.il/plus-realestate-broker/offices').catch(function(){ return {offices:[]}; }).then(function(o){
      var others=((o&&o.offices)||[]).map(function(x){return String(x.custId||'');}).filter(function(x){return x&&x!==String(cur.custId||'');});
      return {cur:String(cur.custId||''), other:others[0]||''};
    });
  });
}
// כל העמודים. מחזיר {items, full} — full=false כשעמוד נכשל באמצע (אז Code.gs לא מסמן "ירד מפרסום")
function npFetchAll(fetchFn,onProg){
  var items=[], p=1;
  return new Promise(function(resolve){
    (function next(){
      npJson(fetchFn,NP_API+'?page='+p+'&perPage='+NP_PER_PAGE+'&sort=updated_at&dir=desc').then(function(d){
        var arr=(d&&d.items)||[], pg=(d&&d.pagination)||{};
        items=items.concat(arr);
        var total=Number(pg.totalPages||0);
        if(onProg)onProg(p,total,items.length);
        if(arr.length && p<total && p<NP_PAGES_MAX){ p++; setTimeout(next,humanGap(1200,2000)); }
        else resolve({items:items, full: !!total && p>=total});
      }).catch(function(e){ log('📭 עמוד '+p+' נכשל: '+(e&&e.message||e)); resolve({items:items, full:false}); });
    })();
  });
}
// טלפונים: רק למודעות עם טלפון שעוד לא בזיכרון, החדשות קודם (הרשימה כבר ממוינת לפי עדכון), עד התקרה
function npFetchPhones(fetchFn,items,phones,onProg){
  var need=items.filter(function(it){ return it&&it.token&&it.hasPhone&&!phones[it.token]; }).slice(0,NP_PHONES_PER_SCAN);
  var i=0, got=0;
  return new Promise(function(resolve){
    (function next(){
      if(i>=need.length){ resolve(got); return; }
      var it=need[i++];
      npJson(fetchFn,NP_API+encodeURIComponent(it.token)+'/phone').then(function(d){
        var ph=String((d&&(d.phone||d.brokerPhone))||'').trim();
        if(ph){ phones[it.token]={p:ph, v:d.isVirtualPhoneNumber?1:0, t:Date.now()}; got++; }
      }).catch(function(){}).then(function(){ if(onProg)onProg(i,need.length,got); setTimeout(next,humanGap(1500,2600)); });
    })();
  });
}
// סריקה פרטית מלאה באתר החדש. statusFn/done כמו runFullScan.
function npRunScan(statusFn,done,_refreshed){
  var W=(typeof unsafeWindow!=='undefined')?unsafeWindow:window;
  var fetchFn=function(u,o){return fetchT(W,u,o);};
  if(scanStart && (Date.now()-scanStart) < SCAN_MAX_MIN*60000){ statusFn('⏳ סריקה כבר רצה — ממתין לסיומה'); if(done)done(); return; }
  scanStart=Date.now(); lastScanMsg='רץ מ-'+new Date().toLocaleTimeString('he-IL',{hour:'2-digit',minute:'2-digit'});
  var fin=once(function(msg){ scanStart=0; if(msg)lastScanMsg=msg; if(done)done(); });
  npOffices(fetchFn).then(function(of){
    npAuthLost=0;
    var src=NP_AREA[of.cur]||'';
    if(!src){ statusFn('⚠️ סניף לא מוכר ('+(of.cur||'?')+') — לא שומרים'); fin('סניף לא מוכר '+(of.cur||'')); return; }
    NP_SRC=src; gmSet('ysNpOther',of.other||'');
    statusFn('קורא את כל הנכסים ('+src+')...');
    return npFetchAll(fetchFn,function(p,t,n){ statusFn('עמוד '+p+'/'+(t||'?')+' · '+n+' נכסים...'); }).then(function(res){
      if(!res.items.length){ statusFn('לא נמצאו נכסים'); fin('אין נכסים'); return; }
      var phones=npPhonesLoad();
      return npFetchPhones(fetchFn,res.items,phones,function(i,n,g){ if(i%5===0||i===n) statusFn('טלפונים '+i+'/'+n+' ('+g+' נמצאו)…'); }).then(function(){
        npPhonesSave(phones);
        var feat=npFeatLoad(), finit=npFeatInitLoad();
        var fneed=npFeatPlan(res.items,feat,finit,src,Date.now());
        return npFetchFeat(fetchFn,fneed,feat,function(i,n,g){ if(i%5===0||i===n) statusFn('מאפיינים '+i+'/'+n+' ('+g+' נקראו)…'); }).then(function(){
          npFeatSave(feat,finit);
          var rows=res.items.map(function(it){ return npMapItem(it,phones); });
          npApplyFeat(rows,feat);
          if(!res.full) pgDiag='סריקה חלקית ('+rows.length+')';
          saveRows(rows,[],res.full,function(m){ fin(m); });
        });
      });
    });
  }).catch(function(e){
    var em=String(e&&e.message||e);
    statusFn('⚠️ '+em);
    if(npIsAuthErr(em) && !_refreshed){   // v14.9: קודם מחדשים את הכרטיס (15 דק') כמו שהאתר עושה, ומנסים שוב פעם אחת
      scanStart=0; statusFn('🔑 מחדש את הכרטיס מול יד2…');
      npRefreshToken(W).then(function(ok){
        if(ok){ npRunScan(statusFn,done,true); return; }
        if(npAuthRecover(statusFn)==='reload') return;
        fin(npAuthLost?'⚠️ נותק מיד2 — צריך להיכנס מחדש':('שגיאה: '+em));
      });
      return;
    }
    if(npIsAuthErr(em) && npAuthRecover(statusFn)==='reload'){ scanStart=0; return; }   // v14.6: הדף נטען מחדש
    fin(npAuthLost?'⚠️ נותק מיד2 — צריך להיכנס מחדש':('שגיאה: '+em));
  });
}
// v14.6 (28/10: הכניסה ל-Yad2+ נפלה פעמיים ביום — 'authentication failed, missing token'):
// ריענון אחד מחזיר בדרך כלל את הכניסה. אם נפל שוב תוך 30 דק׳ — לא מרעננים בלולאה: מסמנים
// 'מנותק', וסימן-החיים מדווח logged_out → מייל לאייל (checkAlive ב-Code.gs).
var npAuthLost=0, NP_AUTH_RELOAD_GAP=30*60000;
// v14.9 (29/10, מתוך דוח 'JSON לניתוח'): ב-Yad2+ כרטיס הגישה תקף 15 דקות, והאתר מחדש אותו
// בעצמו רק כשהטאב פעיל (POST auth/token/refresh עם עוגיות הכניסה). הסורק עושה אותה קריאה בדיוק
// כשמקבל 'missing token' ולפני החלפת סניף. לכל היותר פעם בדקה; הטוקן עצמו לא נקרא ולא נשמר.
var NP_REFRESH_GAP=60000, npRefreshAt=0;
function npRefreshToken(W){
  W=W||((typeof unsafeWindow!=='undefined')?unsafeWindow:window);
  var now=Date.now();
  if(now-npRefreshAt<NP_REFRESH_GAP) return Promise.resolve(false);
  npRefreshAt=now;
  return Promise.resolve().then(function(){
    return W.fetch('https://gw.yad2.co.il/auth/token/refresh',{method:'POST',credentials:'include',headers:{'Accept':'application/json, text/plain, */*','Content-Type':'application/json'},body:'{}'});
  }).then(function(r){ return r.text().then(function(t){ return {st:r.status,t:t}; }); }).then(function(x){
    var ok=false; try{ var j=JSON.parse(x.t); ok=x.st<400 && !!(j&&j.data&&j.data.access_token); }catch(e){}
    try{ switchLog('🔑 חידוש כרטיס '+(ok?'✓':'✗ ('+x.st+')')); }catch(e){}
    if(ok) npAuthLost=0;
    return ok;
  }).catch(function(){ try{ switchLog('🔑 חידוש כרטיס ✗ (רשת)'); }catch(e){} return false; });
}
function npIsAuthErr(msg){ return /authentication failed|missing\s+token|unauthori[sz]ed|"statusCode":401|\b401\b/i.test(String(msg||'')); }
function npAuthRecover(statusFn){
  var now=Date.now(), last=Number(gmGet('ysNpAuthReloadAt','0')||0);
  if(!last || now-last>NP_AUTH_RELOAD_GAP){
    gmSet('ysNpAuthReloadAt',String(now));
    lastScanMsg='🔑 יד2 ניתקו את הכניסה — מרעננים';
    if(statusFn)statusFn('🔑 יד2 ניתקו את הכניסה — מרעננים את הדף פעם אחת');
    try{ switchLog('🔑 missing token → ריענון'); }catch(e){}
    setTimeout(function(){ try{ location.reload(); }catch(e){} },1500);
    return 'reload';
  }
  npAuthLost=now; lastScanMsg='⚠️ נותק מיד2 — צריך להיכנס מחדש';
  if(statusFn)statusFn(lastScanMsg);
  try{ switchLog('🔑 missing token שוב אחרי ריענון → התראה'); }catch(e){}
  try{ postHB('logged_out'); }catch(e){}
  return 'alert';
}
// החלפה לסניף השני (POST ואז ריענון). מחזיר false אם אין סניף שני / נכשל.
// v14.7 (29/10, אייל: "מחיפה זה לא עובר לקריות — מרענן את חיפה"): הסניף השני נשמר בזיכרון רק
// אחרי סריקה. אחרי החלפה ידנית לחיפה, לפני שחיפה נסרקה, הזיכרון עדיין הצביע על חיפה עצמה —
// וה'החלפה' היתה לאותו סניף. עכשיו בודקים מול יד2 מי הסניף הנוכחי ומי השני, ממש לפני ההחלפה.
function npSwitch(done){
  var W=(typeof unsafeWindow!=='undefined')?unsafeWindow:window;
  var fetchFn=function(u,o){return fetchT(W,u,o);};
  npRefreshToken(W).then(function(){ return npOffices(fetchFn); }).then(function(of){ return of; },function(){ return null; }).then(function(of){
    var cur=of?String(of.cur||''):'', other=of?String(of.other||''):'';
    if(other) gmSet('ysNpOther',other);
    else{ var cached=String(gmGet('ysNpOther','')||''); if(cached && cached!==cur) other=cached; }
    if(!other){ if(done)done(false,'אין סניף שני'); return; }
    try{ gmSet('ysSwitchAttemptAt',String(Date.now())); }catch(e){}
    W.fetch('https://gw.yad2.co.il/auth/broker/switch-office',{method:'POST',credentials:'include',headers:{'Content-Type':'application/json'},body:JSON.stringify({custId:Number(other)})})
      .then(function(r){ return r.text(); }).then(function(t){
        var ok=false; try{ ok=!!(JSON.parse(t).data||{}).success; }catch(e){}
        switchLog((ok?'✓':'✗')+' אתר חדש: החלפה '+(cur||'?')+' → '+other);
        if(!ok){ if(done)done(false,'השרת סירב'); return; }
        if(done)done(true,'');
        setTimeout(function(){ try{ location.reload(); }catch(e){} },1500);
      }).catch(function(e){ if(done)done(false,String(e)); });
  });
}
function npAfterScan(){
  paused=false;
  var src=NP_SRC; if(src && lastScanMsg!=='אין נכסים') scanStampSave(src);
  var stamps={}; try{ stamps=JSON.parse(localStorage.getItem('ysScanBySrc')||'{}')||{}; }catch(e){}
  if(src && pairDecision(src, stamps, Date.now(), userActive(), true)){
    log('🔁 סיימנו '+src+' — עוברים לסניף השני');
    npSwitch(function(ok,why){ if(!ok){ log('לא הוחלף ('+why+') — ממתינים כרגיל'); npScheduleNext(); } });
    return;
  }
  npScheduleNext();
}
// בלי ריענון: הסריקה היא API בלבד, ולכן לא מפריעים לאייל אם הוא עובד בטאב
function npScheduleNext(){
  if(!isActive()){ log('💤 מחוץ לשעות הפעילות. ישן עד '+nextActive().toLocaleString()); setTimeout(npScheduleNext,10*60000); return; }
  var d=rDelay(); log('next scan in '+(d/60000).toFixed(1)+' min');
  setTimeout(function(){ if(!isActive()||!mayScan()){ npScheduleNext(); return; } if(!privOwner()){ var _om=privOtherMsg(); log('⏸️ '+_om); lastScanMsg=_om; status('⏸️ '+_om); npScheduleNext(); return; } paused=true; npRunScan(log,npAfterScan); },d);
}
function initNew(){
  try{ ['mousemove','mousedown','keydown','wheel','touchstart'].forEach(function(t){ document.addEventListener(t,noteUserInput,{passive:true,capture:true}); }); }catch(e){}
  step('פאנל', function(){ buildPanel(); setInterval(panelKeeper,5000); });
  log('starting Yad2 Plus sync v'+VER+' — האתר החדש (realestate-plus)');
  step('סימן-חיים', function(){ postHB('ok'); setInterval(healthTick,60000); setInterval(privTick,60000); });
  step('לופ סריקה', function(){
    if(!isActive()||!mayScan()){ npScheduleNext(); return; }
    setTimeout(function(){ if(!privOwner()){ var _om=privOtherMsg(); log('⏸️ '+_om); lastScanMsg=_om; status('⏸️ '+_om); npScheduleNext(); return; } paused=true; npRunScan(log,npAfterScan); },6000);
  });
  step('תזמון משרדים', function(){ setInterval(exclSchedTick,60000);setTimeout(exclSchedTick,5000); });
}
function step(name, fn){ try{ fn(); }catch(e){ log('⚠️ אתחול "'+name+'" נכשל: '+(e&&e.message||e)); } }
// v13.29 · מגע אמיתי של המשתמש (isTrusted בלבד — האירועים הסינתטיים שלנו לא נספרים)
var USER_IDLE_MS=3*60000, lastUserInput=0;   // v13.36: 3 דק׳ (ההחלפה הישירה = ריענון בלבד, בלי תפריט על המסך)
function noteUserInput(e){ try{ if(e&&e.isTrusted) lastUserInput=Date.now(); }catch(err){} }
function userActive(){ return !!lastUserInput && (Date.now()-lastUserInput) < USER_IDLE_MS; }
function init(){
  try{ ['mousemove','mousedown','keydown','wheel','touchstart'].forEach(function(t){ document.addEventListener(t,noteUserInput,{passive:true,capture:true}); }); }catch(e){}
  step('פאנל', function(){ buildPanel(); setInterval(panelKeeper,5000); }); // גם אם הדף לא מוכן — יחזור תוך 5ש'
  log('starting Yad2 Plus sync v6.9 (active 07:00-23:00)');
  step('סימן-חיים', function(){ postHB('ok'); setInterval(healthTick,60000); setInterval(privTick,60000); });
  step('לופ סריקה', function(){
    if(!isActive()){log('💤 מחוץ לשעות (07:00-23:00). ישן עד '+nextActive().toLocaleString());sleepCheck();}
    else setTimeout(function(){waitScrape(0);},3000);
  });
  step('תזמון משרדים', function(){ setInterval(exclSchedTick,60000);setTimeout(exclSchedTick,5000); });
}
function initPublic(){ // www.yad2.co.il — סורקים רק כשהטאב נפתח עם הדגל; גלישה רגילה לא מופרעת
  if(location.hash.indexOf(NAV_FLAG)>-1){ setTimeout(navCollectStep,2500+Math.random()*1500); return; }
  if(location.hash.indexOf(EXCL_FLAG)===-1)return;
  setTimeout(exclRunPublic,2500+Math.random()*2000);
}
var IS_PLUS=location.host==='plus.yad2.co.il';
var booted=false;
function boot(){
  if(booted)return;
  try{ if(IS_PLUS) dsHostDupClean(); }catch(e){}   // v14.3: עוגיות כפולות מגרסאות קודמות
  try{ if(IS_PLUS) setTimeout(dsVerifyAfterReload, 6000); }catch(e){}   // v13.35: אימות/שחזור אחרי החלפה ישירה
  // v13.30 · ראיה: דף כניסה נפתח — כמה זמן אחרי ניסיון ההחלפה האחרון? (נקרא ב"JSON לניתוח" → switchLog)
  try{ if(/login/i.test(location.pathname||'')){ var la=Number(gmGet('ysSwitchAttemptAt','0')||0); switchLog('⚠️ דף כניסה: '+String(location.pathname).slice(0,40)+(la?' · '+Math.round((Date.now()-la)/60000)+' דק׳ אחרי ניסיון החלפה':' · בלי ניסיון החלפה רשום')); } }catch(e){}                      // הגנה מאתחול כפול (טיימרים כפולים = סריקות כפולות)
  booted=true;
  try{ IS_PLUS?init():(IS_NEWPLUS?initNew():initPublic()); }catch(e){ log('🔴 boot נכשל: '+(e&&e.message||e)); }
}
// גם DOMContentLoaded וגם גיבוי בזמן — יד2 הוא SPA, ולפעמים ה-body נבנה אחרי האירוע
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',boot);
else boot();
setTimeout(function(){ if(!booted)boot(); else if(IS_PLUS||IS_NEWPLUS)panelKeeper(); }, 8000); // רשת ביטחון
})();
