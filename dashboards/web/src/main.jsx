import { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  ArrowRight, BriefcaseBusiness, ChartBar, CircleHelp, ClipboardList, Database,
  FileText, Layers3, RefreshCw, ShieldCheck, SlidersHorizontal, Workflow,
} from 'lucide-react';
import { Direction, Entry, Evidence, Field, Quality, Skills } from './views';
import { dayLabel, distinct, number, selectJobs, skillSummary, sourceLabel } from './metrics';
import './styles.css';

const pages = {
  direction: { label: '岗位方向', description: '按地区和门槛筛选，比较核心数字技术岗位的方向。', icon: ChartBar },
  skills: { label: '技能与组合', description: '比较正文中的技能覆盖，并核对同一岗位中共同出现的技能。', icon: Workflow },
  entry: { label: '门槛与证据', description: '查看学历和经验分布，从岗位列表核对原文依据。', icon: ClipboardList },
  quality: { label: '数据质量', description: '核对观察日期、采集覆盖及批次来源。', icon: ShieldCheck },
};
const blank = { day: 0, source: '', province: '', city: '', category: '', education: '', experience: '' };
const noSkills = { first: '', second: '', mode: 'any' };
const pageFromHash = () => Object.hasOwn(pages, location.hash.slice(1)) ? location.hash.slice(1) : 'direction';

async function api(path, parameters = {}, signal) {
  const query = new URLSearchParams(parameters);
  const response = await fetch(`${path}?${query}`, { signal, cache: 'no-store' });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || '数据读取失败。');
  return data;
}

function App() {
  const [page, setPage] = useState(pageFromHash);
  const [view, setView] = useState(() => localStorage.getItem('warehouse-web-view') === 'preview' ? 'preview' : 'published');
  const [candidateId, setCandidateId] = useState('');
  const [dayChoice, setDayChoice] = useState(null);
  const [status, setStatus] = useState(null);
  const [connection, setConnection] = useState({ loading: true, time: null, error: '' });
  const [refresh, setRefresh] = useState(0);
  const [index, setIndex] = useState(null);
  const [dataError, setDataError] = useState('');
  const [filters, setFilters] = useState(blank);
  const [selection, setSelection] = useState(noSkills);
  const [evidence, setEvidence] = useState(null);
  const candidates = status?.candidates ?? [];
  const selectedCandidate = candidates.find((item) => String(item.id) === candidateId);
  const release = (view === 'preview' ? selectedCandidate ?? status?.preview : status?.published)?.id;
  const versionKey = `${view}:${release}`;
  const requestedDay = dayChoice?.version === versionKey ? dayChoice.day : 'latest';
  const dataKey = `${versionKey}:${requestedDay}`;
  const data = index?.key === dataKey ? index.data : null;

  useEffect(() => {
    function sync() { setPage(pageFromHash()); }
    window.addEventListener('hashchange', sync);
    return () => window.removeEventListener('hashchange', sync);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let busy = false;
    async function poll() {
      if (busy) return;
      busy = true;
      setConnection((previous) => ({ ...previous, loading: true }));
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
        const state = await api('/api/status', {}, signal);
        setStatus(state);
        setConnection({
          loading: false,
          time: new Date(state.checkedAt),
          error: state.stale ? '数仓版本暂时无法确认，当前显示上次确认的版本。稍后会自动重试。' : '',
        });
      } catch {
        if (!controller.signal.aborted) setConnection((previous) => ({
          ...previous, loading: false,
          error: previous.time ? '数仓版本检查暂时中断，当前显示上次确认的版本。稍后会自动重试。'
            : '暂时无法检查数仓版本，稍后会自动重试。',
        }));
      } finally { busy = false; }
    }
    poll();
    const timer = window.setInterval(poll, 30_000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [refresh]);

  useEffect(() => {
    setSelection(noSkills);
    setEvidence(null);
  }, [dataKey]);

  useEffect(() => {
    if (!release) return;
    const controller = new AbortController();
    let retry;
    setDataError('');
    function load() {
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(90_000)]);
      api('/api/dashboard', { view, release, day: requestedDay }, signal).then((snapshot) => {
        setDataError('');
        setIndex({ key: dataKey, data: snapshot });
        setFilters((previous) => {
          const day = snapshot.loadedDay;
          const jobs = snapshot.jobs.filter((job) => job.date_key === day);
          const retain = (value, exists) => value && exists ? value : '';
          const places = jobs.flatMap((job) => job.cities);
          return {
            day, source: retain(previous.source, jobs.some((job) => job.source === previous.source)),
            category: retain(previous.category, jobs.some((job) => job.category_group === previous.category)),
            education: retain(previous.education, jobs.some((job) => job.education_group === previous.education)),
            experience: retain(previous.experience, jobs.some((job) => job.experience_group === previous.experience)),
            province: retain(previous.province, places.some((place) => place.province_name === previous.province)),
            city: retain(previous.city, places.some((place) => place.city_name === previous.city &&
              (!previous.province || place.province_name === previous.province))),
          };
        });
      }).catch((error) => {
        if (controller.signal.aborted) return;
        setDataError(error.name === 'TimeoutError' ? '读取版本超时，稍后会自动重试。' : error.message);
        retry = window.setTimeout(load, 15_000);
      });
    }
    load();
    return () => { controller.abort(); window.clearTimeout(retry); };
  }, [view, release, requestedDay, dataKey, refresh]);

  function switchView(next) {
    localStorage.setItem('warehouse-web-view', next);
    setView(next);
    setEvidence(null);
    setDataError('');
  }

  function setFilter(key, value) {
    if (key === 'day') setDayChoice({ version: versionKey, day: value });
    setFilters((current) => ({
      ...current, ...(key === 'day' ? blank : {}), [key]: value, ...(key === 'province' ? { city: '' } : {}),
    }));
    setSelection(noSkills);
  }

  function setPageAndHash(next) {
    setPage(next);
    location.hash = next;
  }

  function demo() {
    setFilters({ ...blank, day: filters.day, city: '北京', education: '本科' });
    setSelection(noSkills);
    setPageAndHash('direction');
  }

  async function openJob(job) {
    const request = { job, release, view };
    setEvidence({ request, job });
    try {
      const detail = await api('/api/evidence', { view, release, day: requestedDay, key: job.key });
      setEvidence((current) => current?.request === request ? { ...current, detail } : current);
    } catch (error) {
      setEvidence((current) => current?.request === request ? { ...current, error: error.message } : current);
    }
  }

  const dayJobs = data?.jobs.filter((job) => job.date_key === filters.day) ?? [];
  const daySummary = data?.days.find((item) => item.date_key === filters.day);
  const current = selectJobs(dayJobs, filters);
  const summary = skillSummary(current);
  const locations = dayJobs.flatMap((job) => job.cities);
  const sources = data?.inputs.filter((item) => item.date_key === filters.day).map((item) => item.source) ?? [];
  const filterOptions = {
    province: distinct(locations.map((place) => place.province_name)),
    city: distinct(locations.filter((place) => !filters.province || place.province_name === filters.province).map((place) => place.city_name)),
    category: distinct(dayJobs.map((job) => job.category_group)),
    education: distinct(dayJobs.map((job) => job.education_group)),
    experience: distinct(dayJobs.map((job) => job.experience_group)),
  };
  const last = status?.lastRun;
  const held = view === 'preview' && !selectedCandidate && last?.day && status.preview &&
    last.day > status.preview.day && last.status !== 'passed';

  return <>
    <a href="#content" className="skip-link" onClick={(event) => {
      event.preventDefault();
      document.getElementById('content').focus();
    }}>跳到分析内容</a>
    <div className="app-shell">
      <aside className="sidebar">
        <a href="#direction" className="brand" aria-label="岗位观察首页">
          <span className="brand-mark"><Layers3 size={22} /></span>
          <span><strong>岗位观察</strong><small>数字技术岗位数仓</small></span>
        </a>
        <nav aria-label="分析页面">
          {Object.entries(pages).map(([id, { label, icon: Icon }]) =>
            <a key={id} href={`#${id}`} aria-current={page === id ? 'page' : undefined}>
              <Icon size={19} aria-hidden="true" /><span>{label}</span>
            </a>)}
        </nav>
        <div className="side-note">
          <Database size={16} aria-hidden="true" /><span>SQL Server 数仓</span>
          <small>面向人才培训与就业指导</small>
        </div>
      </aside>
      <main id="content" tabIndex="-1">
        <div className="toolbar">
          <div className="version-tools">
            <div className="version-control" role="group" aria-label="数据版本">
              <button type="button" aria-pressed={view === 'published'} onClick={() => switchView('published')}>已发布</button>
              <button type="button" aria-pressed={view === 'preview'} onClick={() => switchView('preview')}>候选数据</button>
            </div>
            {view === 'preview' && candidates.length > 0 && <div className="candidate-picker">
              <Field label="候选版本" value={selectedCandidate?.id ?? ''} options={candidates.map((item) => item.id)}
                onChange={setCandidateId} empty={`跟随最新（${status.preview.day}）`}
                format={(id) => {
                  const item = candidates.find((candidate) => candidate.id === id);
                  return item.label ?? item.day;
                }} />
            </div>}
          </div>
          <div className="toolbar-right">
            <span className={`connection ${connection.error ? 'disconnected' : ''}`} aria-live="polite">
              <i aria-hidden="true" />{connection.error ? '连接异常' : connection.time ?
                `${connection.time.toLocaleTimeString('zh-CN', { hour12: false })} 已检查` : '连接数仓'}
            </span>
            <button type="button" className="icon-button refresh" aria-label="刷新数据" title="刷新数据"
              disabled={connection.loading} onClick={() => setRefresh((value) => value + 1)}>
              <RefreshCw size={17} />
            </button>
          </div>
        </div>
        <div className="workspace">
          <header className="intro" key={page} data-enter>
            <div><h1>{pages[page].label}</h1><p>{pages[page].description}</p></div>
            {data && daySummary && <button type="button" className="primary" onClick={demo}>
              查看北京本科案例 <ArrowRight size={17} />
            </button>}
          </header>
          {connection.error && <p className="notice" role="alert">{connection.error}</p>}
          {dataError && <p className="notice" role="alert">{dataError}</p>}
          {!data && !dataError && !connection.error && <div className="loading" role="status">
            {status && !release ? '该视图暂时没有可用版本，可切换查看已发布样本。' : '正在读取并核对数仓数据…'}
          </div>}
          {data && daySummary && <>
            <div className="scope-line">
              <strong>{view === 'preview' ? '未发布候选' : '已发布样本'} {release}</strong>
              <span>{dayLabel(filters.day)} 观察</span>
              <span className={`coverage ${daySummary.expected_source_count === daySummary.complete_source_count ? 'complete' : 'partial'}`}>
                完整覆盖 {daySummary.complete_source_count} / {daySummary.expected_source_count} 家
              </span>
            </div>
            {held && <p className="notice"><CircleHelp size={17} />
              {last.day} 尚未形成通过验收的四来源候选
              {last.missing.length ? `（${last.missing.map(sourceLabel).join('、')}待处理）` : ''}。当前显示 {status.preview.day} 的数据。
            </p>}
            <div className="filters">
              <div className="filter-heading"><SlidersHorizontal size={16} /><strong>{page === 'quality' ? '观察范围' : '分析范围'}</strong>
                {page !== 'quality' && <button type="button" className="text-button" onClick={() => {
                  setFilters({ ...blank, day: filters.day }); setSelection(noSkills);
                }}>清除筛选</button>}
              </div>
              <div className="filter-fields">
                {(view === 'published' || data.days.length > 1) &&
                  <Field label="观察日" value={filters.day} options={data.days.map((item) => item.date_key)}
                    onChange={(value) => setFilter('day', Number(value))} empty={null} format={dayLabel} />}
                {page !== 'quality' && <>
                  <Field label="来源" value={filters.source} options={sources} onChange={(value) => setFilter('source', value)} format={sourceLabel} />
                  {[['province', '省份'], ['city', '城市'], ['category', '岗位方向'], ['education', '学历'], ['experience', '经验']]
                    .map(([key, label]) => <Field key={key} label={label} value={filters[key]}
                      options={filterOptions[key]} onChange={(value) => setFilter(key, value)} />)}
                </>}
              </div>
            </div>
            {page !== 'quality' && <div className="stats">
              <Stat icon={BriefcaseBusiness} label="核心岗位" value={current.length} unit="岗" note="在当前筛选范围内按岗位去重" />
              <Stat icon={FileText} label="有效正文" value={summary.denominator} unit="岗" note="技能覆盖率及技能组合的分母" />
              <Stat icon={Workflow} label="有效技能关系" value={summary.ranks.reduce((sum, [, count]) => sum + count, 0)}
                unit="对" note="同一岗位的同一技能只计一次" />
            </div>}
            <div className="view">
              {page === 'direction' && <Direction jobs={current} directionJobs={selectJobs(dayJobs, { ...filters, category: '' })}
                filters={filters} setFilter={setFilter} openSkills={() => setPageAndHash('skills')} />}
              {page === 'skills' && <Skills jobs={current} summary={summary} selection={selection} setSelection={setSelection} onJob={openJob} />}
              {page === 'entry' && <Entry jobs={current}
                referenceJobs={selectJobs(dayJobs, { ...filters, education: '', experience: '' })}
                filters={filters} setFilter={setFilter} onJob={openJob} />}
              {page === 'quality' && <Quality data={data} day={filters.day} />}
            </div>
          </>}
        </div>
      </main>
    </div>
    {evidence && <Evidence selection={evidence} onClose={() => setEvidence(null)} />}
  </>;
}

function Stat({ icon: Icon, label, value, unit, note }) {
  return <section className="stat">
    <div className="stat-label"><span>{label}</span><span className="stat-icon"><Icon size={18} /></span></div>
    <div className="stat-value"><strong>{number(value)}</strong><span>{unit}</span></div>
    <p>{note}</p>
  </section>;
}

createRoot(document.getElementById('root')).render(<App />);
