{{ config(materialized='table', as_columnstore=false,
    post_hook='CREATE UNIQUE CLUSTERED INDEX ix_cd_eligible_job_skill_grain ON {{ this }} (build_id,observation_key,skill_key)') }}
-- Rebuildable derived set, not source history. Materializing this deduplicated grain
-- avoids repeatedly expanding the full observation/evidence graph in pair joins.
select distinct j.build_id,j.batch_id,j.observation_key,j.version_key,s.skill_key,s.skill_name
from {{ ref('cd_job_detail') }} j
join {{ source('dwd','bridge_version_skill') }} b on b.build_id=j.build_id and b.version_key=j.version_key
join {{ source('dim','skill') }} s on s.skill_key=b.skill_key
where j.is_core=1 and j.body_valid=1 and b.eligible_for_metric=1
