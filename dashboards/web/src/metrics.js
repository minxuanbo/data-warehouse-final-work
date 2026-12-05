export const sourceNames = {
  tencent: '腾讯',
  netease: '网易',
  jd: '京东',
  meituan: '美团',
};

export const sourceLabel = (source) => sourceNames[source] ?? source;
export const number = (value) => new Intl.NumberFormat('zh-CN').format(value);
export const percent = (count, base) => base ? (100 * count / base).toFixed(1) + '%' : '—';
export const dayLabel = (value) => String(value).replace(/^(\d{4})(\d{2})(\d{2})$/, '$1-$2-$3');
const compare = (a, b) => a.localeCompare(b, 'zh-CN');
export const distinct = (values) => [...new Set(values)].sort(compare);

export function rank(values) {
  const counts = new Map();
  for (const value of values) counts.set(value, (counts.get(value) ?? 0) + 1);
  return [...counts].sort(([a, an], [b, bn]) => bn - an || compare(a, b));
}

export function selectJobs(jobs, filters) {
  return jobs.filter((job) =>
    job.date_key === filters.day &&
    (!filters.source || job.source === filters.source) &&
    (!filters.category || job.category_group === filters.category) &&
    (!filters.education || job.education_group === filters.education) &&
    (!filters.experience || job.experience_group === filters.experience) &&
    ((!filters.province && !filters.city) || job.cities.some((place) =>
      (!filters.province || place.province_name === filters.province) &&
      (!filters.city || place.city_name === filters.city)
    ))
  );
}

export function skillPopulation(jobs, selected, mode) {
  return jobs.filter((job) => job.body_valid && (!selected.length ||
    (mode === 'all' ? selected.every((s) => job.skills.includes(s)) :
      selected.some((s) => job.skills.includes(s)))));
}

export function skillSummary(jobs) {
  const body = jobs.filter((job) => job.body_valid);
  const ranks = rank(body.flatMap((job) => job.skills));
  return {
    denominator: body.length,
    withoutSkills: body.filter((job) => job.skills.length === 0).length,
    ranks,
    count: (selected, mode) => skillPopulation(body, selected, mode).length,
  };
}

export function crossTable(jobs, level, filters) {
  const counts = new Map();
  const placeTotals = new Map();
  const categories = rank(jobs.map((job) => job.category_group));
  for (const job of jobs) {
    const places = new Set(job.cities.filter((place) =>
      (!filters.province || place.province_name === filters.province) &&
      (!filters.city || place.city_name === filters.city)
    ).map((place) => place[level]));
    if (!places.size) places.add('未映射');
    for (const place of places) {
      placeTotals.set(place, (placeTotals.get(place) ?? 0) + 1);
      const key = JSON.stringify([job.category_group, place]);
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
  }
  return {
    categories: categories.map(([name]) => name),
    places: [...placeTotals].sort(([a, an], [b, bn]) => bn - an || compare(a, b)).map(([name]) => name),
    cell: (category, place) => counts.get(JSON.stringify([category, place])) ?? 0,
    total: jobs.length,
  };
}
