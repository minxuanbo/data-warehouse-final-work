import { useEffect, useId, useRef, useState } from 'react';
import { ArrowDownUp, ArrowRight, ChevronLeft, ChevronRight, ExternalLink, X } from 'lucide-react';
import { Bars, SkillHeatmap } from './charts';
import { crossTable, dayLabel, distinct, number, percent, rank, skillPopulation, sourceLabel } from './metrics';

export function Field({ label, value, options, onChange, empty = '全部', format = String }) {
  const id = useId();
  return <div className="field">
    <label htmlFor={id}>{label}</label>
    <select id={id} value={value} onChange={(event) => onChange(event.target.value)}>
      {empty !== null && <option value="">{empty}</option>}
      {options.map((option) => <option key={option} value={option}>{format(option)}</option>)}
    </select>
  </div>;
}

export function Panel({ title, subtitle, action, children, className = '' }) {
  return <section className={`panel ${className}`}>
    <div className="panel-heading"><div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>{action}</div>
    {children}
  </section>;
}

export function Direction({ jobs, directionJobs, filters, setFilter, openSkills }) {
  const [rotated, rotate] = useState(false);
  const rows = rank(directionJobs.map((job) => job.category_group));
  const level = filters.province || filters.city ? 'city_name' : 'province_name';
  const matrix = crossTable(jobs, level, filters);
  const places = matrix.places.slice(0, 9);
  const tableRows = rotated ? matrix.categories : places;
  const tableColumns = rotated ? places : matrix.categories;
  const selectCategory = (category) => setFilter('category', filters.category === category ? '' : category);
  const pickPlace = (place) => {
    if (place !== '未映射') setFilter(level === 'city_name' ? 'city' : 'province', place);
  };

  return <>
    <div className="columns direction-columns">
      <Panel title="岗位方向分布" subtitle="点击方向限定分析范围，保留同一人群内其他方向供比较。">
        <Bars rows={rows} name="核心岗位" onSelect={selectCategory} active={filters.category} />
      </Panel>
      <Panel title="方向筛选" subtitle="按岗位数排序">
        {rows.length ? <div className="direction-list">{rows.map(([category, count]) =>
          <button key={category} type="button" aria-pressed={filters.category === category}
            onClick={() => selectCategory(category)}>
            <span>{category}</span><strong>{number(count)}</strong><span>{percent(count, directionJobs.length)}</span>
          </button>)}</div> : <p className="empty">可调整上方筛选扩大范围。</p>}
        <button type="button" className="text-button" onClick={openSkills}>查看当前范围的技能 <ArrowRight size={16} /></button>
      </Panel>
    </div>
    <Panel title={level === 'city_name' ? '城市与岗位方向' : '省份与岗位方向'}
      subtitle={`同一岗位可出现在多个地点。总计按岗位去重，当前 ${number(matrix.total)} 岗。`}
      action={<button type="button" className="secondary" onClick={() => rotate(!rotated)}>
        <ArrowDownUp size={15} /> 交换行列
      </button>}>
      {!places.length ? <p className="empty">该范围没有岗位。</p> : <div className="table-scroll" tabIndex="0" aria-label="地区方向交叉表">
        <table><thead><tr><th scope="col">{rotated ? '方向' : (level === 'city_name' ? '城市' : '省份')}</th>
          {tableColumns.map((item) => <th key={item} scope="col">{item}</th>)}</tr></thead>
          <tbody>{tableRows.map((item) => <tr key={item}>
            <th scope="row">{rotated || item === '未映射' ? item :
              <button type="button" className="table-link" onClick={() => pickPlace(item)}>{item}</button>}</th>
            {tableColumns.map((column) => <td key={column}>{matrix.cell(rotated ? item : column, rotated ? column : item)}</td>)}
          </tr>)}</tbody></table>
      </div>}
      {matrix.places.length > places.length && <p className="note">表中展示岗位数最多的 {places.length} 个地区。可从筛选栏查看其余地区。</p>}
    </Panel>
  </>;
}

export function Skills({ jobs, summary, selection, setSelection, onJob }) {
  const names = distinct(summary.ranks.map(([name]) => name));
  const selected = distinct([selection.first, selection.second].filter(Boolean));
  const matching = skillPopulation(jobs, selected, selection.mode);
  const matches = selected.length ? matching.length : summary.denominator - summary.withoutSkills;
  const choosePair = ([first, second]) => setSelection({ first, second, mode: 'all' });
  const set = (key, value) => setSelection({ ...selection, [key]: value });

  return <>
    <div className="columns">
      <Panel title="技能覆盖" subtitle={`正文分母 ${number(summary.denominator)} 岗，含 ${number(summary.withoutSkills)} 个零命中岗位。`}>
        <Bars rows={summary.ranks.slice(0, 9)} name="技能覆盖岗位" onSelect={(name) => set('first', name)} />
      </Panel>
      <Panel title="技能组合" subtitle="热力图单元格统计同时提及两项技能的岗位。点击单元格查看岗位。">
        <SkillHeatmap summary={summary} onPair={choosePair} />
      </Panel>
    </div>
    <Panel title="技能命中岗位" subtitle={`当前命中 ${number(matches)} / ${number(summary.denominator)} 岗（${percent(matches, summary.denominator)}）`}>
      <div className="skill-filter">
        <Field label="技能一" value={selection.first} options={names} onChange={(v) => set('first', v)} empty="请选择" />
        <Field label="技能二" value={selection.second} options={names.filter((name) => name !== selection.first || name === selection.second)}
          onChange={(v) => set('second', v)} empty="请选择" />
        <Field label="匹配方式" value={selection.mode} options={['any', 'all']} onChange={(v) => set('mode', v)}
          empty={null} format={(mode) => mode === 'all' ? '同时命中（交集）' : '任一命中（并集）'} />
      </div>
      <p className="note">技能选择只改变分子。正文中的必需、优先和提及依据可在岗位详情查看。</p>
      <JobList jobs={selected.length ? matching : matching.filter((job) => job.skills.length)} onJob={onJob}
        key={JSON.stringify([selection, matching.length])} />
    </Panel>
  </>;
}

export function Entry({ jobs, educationJobs, experienceJobs, filters, setFilter, onJob }) {
  const education = rank(educationJobs.map((job) => job.education_group));
  const experience = rank(experienceJobs.map((job) => job.experience_group)).slice(0, 9);
  const select = (field) => (name) => setFilter(field, filters[field] === name ? '' : name);
  return <>
    <div className="columns">
      <Panel title="学历分布" subtitle={`${number(educationJobs.length)} 岗 · 经验：${filters.experience || '全部'} · 对照各学历`}>
        <Bars rows={education} name="学历分布" onSelect={select('education')} active={filters.education} />
      </Panel>
      <Panel title="经验分布" subtitle={`${number(experienceJobs.length)} 岗 · 学历：${filters.education || '全部'} · 最多展示 9 组`}>
        <Bars rows={experience} name="经验分布" color="#ad633a" onSelect={select('experience')} active={filters.experience} />
      </Panel>
    </div>
    <Panel title="逐岗核对" subtitle="未注明、不限、偏好及冲突各有独立含义。打开岗位可查看原文和判断依据。">
      <JobList jobs={jobs} onJob={onJob} key={JSON.stringify(filters)} />
    </Panel>
  </>;
}

function JobList({ jobs, onJob }) {
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(0);
  const matching = jobs.filter((job) => job.title_raw.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
  const size = 10;
  const pages = Math.max(1, Math.ceil(matching.length / size));
  const index = Math.min(page, pages - 1);
  return <>
    <div className="list-tools">
      <label className="field"><span>搜索岗位标题</span>
        <input type="search" placeholder="输入岗位关键词" value={query}
          onChange={(event) => { setQuery(event.target.value); setPage(0); }} />
      </label>
      <span aria-live="polite">{number(matching.length)} 岗</span>
    </div>
    {matching.length ? <div className="table-scroll" tabIndex="0" aria-label="岗位列表">
      <table><thead><tr><th scope="col">岗位标题</th><th scope="col">来源</th>
        <th scope="col">学历</th><th scope="col">经验</th></tr></thead>
        <tbody>{matching.slice(index * size, (index + 1) * size).map((job) =>
          <tr key={job.key}><td><button type="button" className="table-link" onClick={() => onJob(job)}>
            {job.title_raw}
          </button></td><td>{sourceLabel(job.source)}</td><td>{job.education_group}</td><td>{job.experience_group}</td></tr>)}</tbody>
      </table>
    </div> : <p className="empty">没有符合当前筛选的岗位。</p>}
    {pages > 1 && <div className="pagination">
      <button type="button" className="icon-button" aria-label="上一页" disabled={!index} onClick={() => setPage(index - 1)}>
        <ChevronLeft size={18} /></button>
      <span>{index + 1} / {pages}</span>
      <button type="button" className="icon-button" aria-label="下一页" disabled={index + 1 >= pages} onClick={() => setPage(index + 1)}>
        <ChevronRight size={18} /></button>
    </div>}
  </>;
}

const coverageNames = { complete: '完整覆盖', partial: '部分覆盖', failed: '失败' };
const reasons = {
  business_total_changed_or_missing: '官网总数变化或缺失',
  duplicate_id_across_pages: '分页间存在重复 ID',
  unique_ids_do_not_match_business_total: '唯一岗位数与官网总数不符',
  page_length_disagrees_with_total: '分页返回量与总数不符',
};

export function Quality({ data, day }) {
  const summary = data.days.find((item) => item.date_key === day);
  const inputs = data.inputs.filter((item) => item.date_key === day);
  return <>
    <Panel title="来源覆盖" subtitle={`${dayLabel(day)}，观察到 ${summary.observed_source_count} / ${summary.expected_source_count} 家，完整覆盖 ${summary.complete_source_count} 家。`}>
      <div className="table-scroll" tabIndex="0" aria-label="来源覆盖矩阵"><table>
        <thead><tr><th scope="col">来源</th><th scope="col">仓内观察</th><th scope="col">唯一列表 ID</th>
          <th scope="col">覆盖状态</th><th scope="col">分页诊断</th></tr></thead>
        <tbody>{inputs.map((item) => <tr key={item.batch_id}>
          <th scope="row">{sourceLabel(item.source)}</th><td>{number(item.record_count)}</td>
          <td>{number(item.coverage_evidence.unique_listed_ids)}</td>
          <td><span className={`coverage ${item.coverage_status}`}>{coverageNames[item.coverage_status]}</span></td>
          <td>{item.coverage_evidence.reasons.map((reason) => reasons[reason] ?? reason).join('、') || '分页核对通过'}</td>
        </tr>)}</tbody>
      </table></div>
      <p className="note">{summary.comparison_note}。观察以官网当日留存样本为准。</p>
    </Panel>
    <Panel title="批次与数仓血缘" subtitle={`发布 ${data.release.release_id} · 规范化规则 ${data.release.normalization_version}`}>
      <ol className="lineage-steps"><li>官网原始响应</li><li>ODS 观察历史</li><li>DWD 岗位日事实及桥表</li><li>DWS 主题汇总</li><li>ADS 查询服务</li></ol>
      <div className="batch-list">{inputs.map((item) => <details key={item.batch_id}>
        <summary>{sourceLabel(item.source)} · 构建 {item.build_id}</summary>
        <dl><dt>批次</dt><dd>{item.batch_id}</dd><dt>输入修订</dt><dd>{item.source_revision}</dd>
          <dt>清单 SHA-256</dt><dd>{item.input_hash}</dd></dl>
      </details>)}</div>
    </Panel>
  </>;
}

const fieldNames = { description_raw: '岗位职责', requirements_raw: '任职要求',
  additional_requirements_raw: '补充要求', education_raw: '来源学历', experience_raw: '来源经验' };
const levels = { required: '必需', preferred: '优先', mentioned: '提及', unspecified: '未分级' };

export function Evidence({ selection, onClose }) {
  const dialog = useRef(null);
  useEffect(() => {
    const current = dialog.current;
    current.showModal();
    return () => current.close();
  }, []);
  const detail = selection.detail;
  return <dialog className="evidence-dialog" ref={dialog} aria-labelledby="evidence-title"
    onCancel={(event) => { event.preventDefault(); onClose(); }} onClick={(event) => {
      if (event.currentTarget === event.target) {
        const bounds = event.currentTarget.getBoundingClientRect();
        if (event.clientX < bounds.left || event.clientX > bounds.right ||
            event.clientY < bounds.top || event.clientY > bounds.bottom) onClose();
      }
    }}>
    <div className="dialog-heading"><div>
      <p className="note">{sourceLabel(selection.job.source)} · {dayLabel(selection.job.date_key)}</p>
      <h2 id="evidence-title">{selection.job.title_raw}</h2>
    </div><button type="button" className="icon-button" aria-label="关闭岗位证据" onClick={onClose}><X size={20} /></button></div>
    {selection.error && <p role="alert" className="empty">{selection.error}</p>}
    {!detail && !selection.error && <p role="status" className="empty">读取岗位原文…</p>}
    {detail && <>
      <div className="detail-meta"><span>{detail.category_group}</span><span>{detail.education_group} · {detail.education_basis_label}</span>
        <span>{detail.experience_group}</span>
        <a href={detail.source_url} target="_blank" rel="noopener noreferrer">打开官网 <ExternalLink size={14} /></a></div>
      {[
        ['岗位职责', detail.description], ['任职要求', detail.requirements], ['补充要求', detail.additional_requirements_raw],
      ].filter(([, text]) => text).map(([name, text]) => <section className="detail-section" key={name}>
        <h3>{name}</h3><p className="original">{text}</p>
      </section>)}
      <section className="detail-section"><h3>门槛依据</h3>
        <p>来源学历：{detail.education_raw || '未注明'} · 来源经验：{detail.experience_raw || '未注明'}</p>
        {detail.qualification_evidence.map((item, i) =>
          <blockquote key={i}><strong>{item.qualification_kind} · {fieldNames[item.evidence_field] ?? item.evidence_field}</strong>{item.evidence}</blockquote>)}
      </section>
      <section className="detail-section"><h3>技能依据</h3>
        {detail.skill_evidence.length ? detail.skill_evidence.map((item, i) =>
          <blockquote key={i}><strong>{item.skill_name} · {levels[item.requirement_level] ?? item.requirement_level}</strong>{item.evidence}</blockquote>) :
          <p>该岗位没有计入技能指标的证据。</p>}
      </section>
      <details className="detail-section"><summary>原始文件与数仓标识</summary>
        <dl><dt>来源岗位 ID</dt><dd>{detail.source_job_id}</dd><dt>批次</dt><dd>{detail.batch_id}</dd>
          <dt>分析构建</dt><dd>{detail.build_id}</dd>
          <dt>门槛规则</dt><dd>{detail.qualification_rule_version}</dd>
          {detail.raw_refs.map((item) => <div className="raw-reference" key={item.path}><dt>{item.path}</dt><dd>{item.sha256}</dd></div>)}
        </dl>
      </details>
    </>}
  </dialog>;
}
