{% macro candidate_release(release_column) -%}
exists (select 1 from {{ source('audit','model_build') }} candidate
        where candidate.release_id={{ release_column }} and candidate.status='ready'
        and not exists (select 1 from {{ source('audit','publication_history') }} publication
                        where publication.release_id=candidate.release_id))
{%- endmacro %}
