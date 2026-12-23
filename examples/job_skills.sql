-- 只读查询。请在已按四来源清单重建的独立库中执行，观察日为 2026-12-10。
DECLARE @release_id bigint = (SELECT release_id FROM audit.publication_pointer WHERE channel = 'sample');
SET NOCOUNT ON;
-- 1. 按岗位日去重，比较桥表连接前后的行数。
WITH f AS (
 SELECT release_id,date_key,job_key FROM dwd.fact_job_daily
 WHERE release_id=@release_id AND date_key=20261210 AND is_core=1
), pairs AS (
 SELECT f.release_id,f.date_key,f.job_key,COUNT_BIG(*) AS join_rows,
   COUNT(DISTINCT c.city_key) AS cities,COUNT(DISTINCT s.skill_key) AS skills
 FROM f LEFT JOIN dwd.bridge_daily_city c
 ON c.release_id=f.release_id AND c.date_key=f.date_key AND c.job_key=f.job_key
 LEFT JOIN dwd.bridge_daily_skill s
 ON s.release_id=f.release_id AND s.date_key=f.date_key AND s.job_key=f.job_key
 GROUP BY f.release_id,f.date_key,f.job_key
)
SELECT (SELECT COUNT(*) FROM f) AS core_jobs,SUM(join_rows) AS joined_rows,COUNT(*) AS distinct_job_days,
 SUM(CASE WHEN cities=2 AND skills=3 THEN 1 ELSE 0 END) AS two_cities_three_skills FROM pairs;

-- 2. 北京本科开发岗。保留有效正文中未命中词典的岗位。
WITH dev AS (
 SELECT f.release_id,f.date_key,f.job_key FROM dwd.fact_job_daily f
 JOIN dim.education e ON e.education_key=f.education_key
 JOIN dim.job_category g ON g.category_key=f.category_key
 WHERE f.release_id=@release_id AND f.date_key=20261210 AND f.is_core=1 AND f.body_valid=1
 AND e.education_name=N'本科' AND g.category_name=N'开发'
 AND EXISTS (SELECT 1 FROM dwd.bridge_daily_city b JOIN dim.city c ON b.city_key=c.city_key
 WHERE b.release_id=f.release_id AND b.date_key=f.date_key AND b.job_key=f.job_key AND c.city_name LIKE N'北京%')
), hits AS (
 SELECT d.job_key,COUNT(b.skill_key) cnt,
 MAX(CASE WHEN s.skill_name=N'Java' THEN 1 ELSE 0 END) j,
 MAX(CASE WHEN s.skill_name=N'MySQL' THEN 1 ELSE 0 END) m
 FROM dev d LEFT JOIN dwd.bridge_daily_skill b ON b.release_id=d.release_id AND b.date_key=d.date_key AND b.job_key=d.job_key
 LEFT JOIN dim.skill s ON s.skill_key=b.skill_key GROUP BY d.job_key
)
SELECT COUNT(*) AS denominator, COUNT(CASE WHEN cnt=0 THEN 1 END) AS zero_matches,
 SUM(j) AS java_jobs,SUM(m) AS mysql_jobs,SUM(j*m) AS both_jobs FROM hits;
