"""Approved public sources and their distinct raw field semantics."""
SOURCES = {
    'tencent': {'name': '腾讯招聘', 'url': 'https://careers.tencent.com',
                'raw_fields': {'description_raw': 'Responsibility', 'requirements_raw': 'Requirement', 'additional_requirements_raw': 'ImportantItem'}},
    'netease': {'name': '网易招聘', 'url': 'https://hr.163.com',
                'raw_fields': {'description_raw': 'description', 'requirements_raw': 'requirement'}},
    'xiaomi': {'name': '小米招聘', 'url': 'https://hr.xiaomi.com',
               'raw_fields': {'description_raw': 'description', 'requirements_raw': 'requirement'}},
    'jd': {'name': '京东招聘', 'url': 'https://zhaopin.jd.com',
           'raw_fields': {'description_raw': 'workContent', 'requirements_raw': 'qualification'}},
    'meituan': {'name': '美团招聘', 'url': 'https://zhaopin.meituan.com',
                'raw_fields': {'description_raw': 'jobDuty', 'requirements_raw': 'jobRequirement'}},
}
BASELINE_SOURCES = frozenset(('tencent', 'netease'))
EXPANSION_SOURCES = frozenset(('tencent','netease','xiaomi','jd'))
MEITUAN_SOURCES = frozenset(('tencent','netease','jd','meituan'))
SOURCE_SETS = {'baseline-v1': BASELINE_SOURCES, 'expansion-xiaomi-v1': EXPANSION_SOURCES,
               'expansion-meituan-v1': MEITUAN_SOURCES}


def raw_posts(source, payload):
    if source == 'meituan':
        if payload.get('status') != 1: raise ValueError('Meituan raw business failure')
        data=payload['data']
        return data['list'] if 'list' in data else [data]
    if source == 'tencent':
        return [payload['Data']]
    if source == 'netease':
        data = payload['data']
        return data['list'] if 'list' in data else [data]
    if source == 'xiaomi':
        return payload['data']['list']
    if source == 'jd' and isinstance(payload, list):
        return payload
    raise ValueError('Unsupported source/raw response')


def raw_identity(source, post):
    key = {'tencent': 'PostId', 'netease': 'id', 'jd': 'requirementId', 'meituan':'jobUnionId'}.get(source)
    value = (post.get('jobPostId') or post.get('id')) if source == 'xiaomi' else post.get(key)
    if value is None:
        raise ValueError('Missing raw source identity')
    return str(value)
