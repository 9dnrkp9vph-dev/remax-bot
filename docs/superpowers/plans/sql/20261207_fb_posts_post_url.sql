-- [07/12 אייל] הקישור לפוסט שהגרוקבוט יצר בקבוצה / למודעת המרקטפלייס (fb-ingest: post_url).
-- תוספת עמודה בלבד לטבלה fb_posts. מקומה הקבוע: remax-family/supabase/migrations/ (ליד 20261130_fb_posts_agent.sql).
alter table fb_posts add column if not exists post_url text default '';
