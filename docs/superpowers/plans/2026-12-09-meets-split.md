# Meets Split (פגישות / פולו-אפ / ביקרתי) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Split `/v2/meets` into tabs פגישות / פולו-אפ / ביקרתי, replace "בוצע" with outcome buttons (ביקרתי / לא התקיימה / דיברתי איתו), show property facts + WhatsApp / תיק הנכס / הערות as named pills (design ו'), add the listing link to Google Calendar events and an outcome column to the CRM meetings module.

**Architecture:** Server keeps `done` and adds `outcome` on the `nbStatus` record; `/api/newborn/meetings` adds per-row property info from the already-cached newborn rows (no extra client request). Front-end is the existing vanilla JS in `V2_MEETS_HTML`.

**Tech Stack:** Flask (`app.py`), `effie_v2.py` HTML-in-Python, tests = standalone python scripts (ast-extract + exec with stubs) and node scripts (vm), run by `tools/run_tests.py`.

**Spec:** `docs/superpowers/specs/2026-12-09-meets-split-design.md` · mockup `docs/handoff/mockups/meets-split-compact.html` (column ו).

## Global Constraints
- Colors only from CLAUDE.md palette; WhatsApp green `#157A43` on white text / `#E7F7EE` chip; gold pill `#F6EEDB`/`#7A5E1C`; delete stays red square in "עוד".
- Touch ≥44px for primary buttons; pills height ≥34 with spacing; no emoji.
- Never break `/v2` production; `lite=1` (home) path must stay fast (no newborn scan).
- Commit locally on main; message ends `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Use `f=a; f=${f}pp.py` in Bash.

## Review Focus
- Old records with `done=true` and no `outcome`: meeting → counts/visible as "ביקרתי"; followup → "בוצעו" in the follow-up tab.
- "החזר לפעיל" must clear `outcome` (else it reappears in ביקרתי).
- Manual meetings (`pkey` starts `manual:`) and newborn rows no longer in the pool: no תיק הנכס / facts, nothing crashes.
- Search still spans all tabs including done.
- Meeting tab late rows show "לא התקיימה"; non-late do not.

---

### Task 1: outcome on `/api/newborn/status/done`
**Files:** Modify `app.py` `api_newborn_status_done` · Test `tests/meets/test_meet_outcome.py` (new, same ast-extract pattern as `test_meet_reassign.py`).
- [ ] Test: body `{skey, done:true, outcome:'visited'}` → rec `outcome=='visited'`, `done True`; `outcome:'bogus'` → stored `''`; `{done:false}` → `outcome==''`, `done False`; response includes `outcome`.
- [ ] Run → FAIL. Implement: `outcome = d.get("outcome") if d.get("outcome") in ("visited","no_show","talked") else ""`; in `_mut` set `r["outcome"] = outcome if done else ""`; activity text by outcome ("ביקרתי בנכס"/"לא התקיימה"/"דיברתי"). Run → PASS.

### Task 2: property info + outcome in `/api/newborn/meetings`
**Files:** Modify `app.py` (new helper next to `_nb_owner_notes`, and `api_newborn_meetings`) · Test `tests/meets/test_meet_info.py`.
**Produces:** `_nb_meet_info(row) -> dict` keys `link, price, facts, onotes` (all str; `{}`-safe on None). `facts` = head of `תיאור נכס` before first `.` split on `·`, joined `' · '` (same regex as `_nb_cal_text`). Each meetings row gains `outcome`, `pk` (pkey only when the newborn row was found, else ''), `link`, `price`, `facts`, `onotes`.
- [ ] Test helper: row `{"תיאור נכס":"דירה · 4 חד' · 110 מ\"ר. משופצת","קישור":"https://y/item/x","מחיר":"1890000"}` → facts `"דירה · 4 חד' · 110 מ\"ר"`, onotes `"משופצת"`, link set; `None` → all ''.
- [ ] Implement helper; in the loop, when not `_lite` and pkey not manual, build `_nb_rows` once (existing code) and merge `_nb_meet_info`; keep existing note fallback. `lite=1` adds only `outcome`. Run → PASS.

### Task 3: listing link in Google Calendar description
**Files:** Modify `app.py` `_nb_cal_text` · Test `tests/meets/test_cal_link.py`.
- [ ] Test: row with `קישור` → description contains `"קישור לנכס: https://..."` after the phone line; row without → no such line.
- [ ] Implement (only http(s) links). Run → PASS.

### Task 4: CRM meetings outcome
**Files:** Modify `effie_v2.py` `crm_meeting_records`, `CRM_MODULES["meetings"]` columns/default_cols/views, views lambdas dict · Test `tests/meets/test_crm_outcome.py`.
- [ ] Test: meeting done+visited → `outcome=="התקיימה"`; done no outcome meeting → `"התקיימה"`; no_show → `"לא התקיימה"`; followup done → `""`; open → `""`. Views `visited`/`no_show` lambdas filter accordingly. `state` unchanged.
- [ ] Implement: column `("outcome","התקיימה?","status")` after state, in default_cols; views `("visited","התקיימו"),("no_show","לא התקיימו")`. Run → PASS.

### Task 5: `/v2/meets` front-end
**Files:** Modify `effie_v2.py` `V2_MEETS_HTML` (CSS + `itemRow`, `render`, `doneMeet`, `undoneMeet`, new `setTab`, `setTag`, `toggleNotes`, `moreMeet` gets "מודעה") · Test new `tests/meets/test_meets_split.js` (vm pattern of `test_meets_now.js`); update `test_meets_now.js` / `test_meet_delete.js` where labels changed.
**Interfaces:** state `TAB` ∈ `'meet'|'fu'|'visit'` (localStorage `v2st:meetsTab`), `TAGF` ∈ `''|'before'|'after'` (`v2st:meetsTag`), `NOTES_OPEN` {skey:true}. `doneMeet(i, outcome)` posts `{skey, done:true, outcome}`. `isVisited(m) = m.status==='meeting' && m.done && m.outcome!=='no_show'`.
- [ ] Tests (node): segment shows 3 tabs with counts (meet open, fu open, visited); TAB='meet' lists only meetings, late meeting has "ביקרתי" + "לא התקיימה", today meeting "ביקרתי בנכס" + "חייג"; TAB='fu' lists only followups, button "דיברתי איתו", tag filter row with counts, TAGF='after' hides 'before'; bottom link "לא התקיימו (N)" in meet, "בוצעו (N)" in fu; TAB='visit' lists visited meetings newest first incl. legacy done meeting, "החזר לפעיל"; card shows `price` + `facts`, pill "וואטסאפ" when `wa`, pill "תיק הנכס" with `/v2/newborn?k=` + encoded pk only when `pk`, none for manual; "הערות" toggles a block containing `note` and `onotes`; search q matches across tabs; `doneMeet(i,'no_show')` posts outcome.
- [ ] Run → FAIL. Implement per mockup column ו. Drafts only in TAB='meet'. Run all `tests/meets/*` → PASS. `node --check` on extracted script, `ast.parse` both files.

### Task 6: wrap up
- [ ] `python3 tools/run_tests.py` (background) → all pass.
- [ ] Decision-log line in remax-family worktree CLAUDE.md and remax-bot CLAUDE.md (short).
- [ ] Commit only my files (spec, plan, mockups, app.py, effie_v2.py, tests).
