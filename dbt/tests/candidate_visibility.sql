-- Review-only services may never expose published or unready releases.
select c.release_id,'published_or_unready' as issue_code
from {{ ref('candidate_job_detail') }} c
join {{ source('audit','model_build') }} b on b.release_id=c.release_id
where b.status<>'ready' or c.is_unpublished_candidate<>1
 or exists(select 1 from {{ source('audit','publication_history') }} p where p.release_id=c.release_id)
union all
select release_id,'candidate_grain_duplicate'
from {{ ref('candidate_job_detail') }} group by release_id,date_key,job_key having count_big(*)<>1
union all
select f.release_id,'candidate_count_mismatch'
from (select release_id,count_big(*) as rows_expected from {{ source('dwd','fact_job_daily') }} group by release_id) f
join {{ source('audit','model_build') }} b on b.release_id=f.release_id and b.status='ready'
left join (select release_id,count_big(*) as rows_seen from {{ ref('candidate_job_detail') }} group by release_id) c
 on f.release_id=c.release_id
where not exists(select 1 from {{ source('audit','publication_history') }} p where p.release_id=f.release_id)
 and coalesce(c.rows_seen,0)<>f.rows_expected
