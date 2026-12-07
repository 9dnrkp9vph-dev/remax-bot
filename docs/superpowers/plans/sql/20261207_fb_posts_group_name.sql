-- [07/12 אייל] שם הקבוצה שהגרוקבוט פרסם בה (fb-ingest: group_name) — לרשימת הקבוצות בכרטיס הנכס.
-- תוספת עמודה בלבד לטבלה fb_posts. מקומה הקבוע: remax-family/supabase/migrations/ (ליד 20261130_fb_posts_agent.sql).
alter table fb_posts add column if not exists group_name text default '';
