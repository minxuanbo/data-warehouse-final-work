import assert from 'node:assert/strict';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { chromium } from 'playwright-core';

const base = process.env.DASHBOARD_TEST_URL || 'http://127.0.0.1:8766';
const output = resolve(process.argv[2] || '../../.local/web-dashboard-check');
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ channel: process.env.DASHBOARD_BROWSER || 'msedge', headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce' });
const page = await context.newPage();
const errors = [];
const network = new Set();
page.on('pageerror', (error) => errors.push(error.message));
page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
page.on('request', (request) => network.add(new URL(request.url()).origin));
const waitFor = (locator) => locator.waitFor({ timeout: 185_000 });
const stat = (name) => page.locator('.stat').filter({ hasText: name }).locator('.stat-value strong');

try {
  const response = await context.request.get(base + '/api/status');
  assert.equal(response.ok(), true);
  const status = await response.json();
  const indexResponse = await context.request.get(base + '/api/dashboard?view=published&release=' + status.published.id + '&day=latest', { timeout: 120_000 });
  assert.equal(indexResponse.ok(), true, await indexResponse.text().then((text) => text.slice(0, 150)));
  const data = await indexResponse.json();
  const latestDay = data.days.at(-1);
  const candidate = status.preview;
  await page.goto(base);
  await waitFor(page.locator('.bar-plot canvas'));
  assert.equal(await stat('核心岗位').textContent(), latestDay.core_posting_count.toLocaleString('zh-CN'));
  await page.screenshot({ path: join(output, 'desktop.png'), fullPage: true });
  assert.equal(await page.locator('.plot canvas').count(), 1);
  assert.equal(await page.getByRole('button', { name: '查看北京本科案例' }).count(), 0);

  const crossTable = page.getByLabel('地区方向交叉表');
  const firstColumn = crossTable.locator('thead th').first();
  const placeRow = crossTable.locator('tbody tr').first();
  assert.equal(await firstColumn.textContent(), '省份');
  assert.ok(await crossTable.locator('tbody tr').count() > 1);
  const place = await placeRow.getByRole('rowheader').textContent();
  const direction = await crossTable.locator('thead th').nth(1).textContent();
  const cell = await placeRow.getByRole('cell').first().textContent();
  const rotate = page.getByRole('button', { name: '交换行列' });
  await rotate.click();
  assert.equal(await firstColumn.textContent(), '方向');
  assert.equal(await crossTable.getByRole('columnheader').nth(1).textContent(), place);
  const directionRow = crossTable.getByRole('row').filter({
    has: page.getByRole('rowheader', { name: direction, exact: true }),
  });
  assert.equal(await directionRow.getByRole('cell').first().textContent(), cell);
  await rotate.click();

  const cohort = data.jobs.filter((job) => job.date_key === latestDay.date_key &&
    job.education_group === '本科' && job.cities.some((city) => city.city_name === '北京'));
  const developers = cohort.filter((job) => job.category_group === '开发');
  assert.ok(developers.length, 'The real case has development roles');
  await page.getByLabel('城市', { exact: true }).selectOption('北京');
  await page.getByLabel('学历', { exact: true }).selectOption('本科');
  assert.equal(await stat('核心岗位').textContent(), cohort.length.toLocaleString('zh-CN'));
  await page.getByRole('button', { name: /^开发\s+\d/ }).click();
  assert.equal(await stat('核心岗位').textContent(), developers.length.toLocaleString('zh-CN'));
  assert.equal(await firstColumn.textContent(), '城市');
  await rotate.click();
  assert.equal(await firstColumn.textContent(), '方向');
  await page.getByRole('link', { name: '技能与组合' }).click();
  await waitFor(page.locator('.heatmap-plot canvas').first());
  const body = developers.filter((job) => job.body_valid);
  const expectedAny = body.filter((job) => job.skills.includes('Python') || job.skills.includes('Java')).length;
  const expectedAll = body.filter((job) => job.skills.includes('Python') && job.skills.includes('Java')).length;
  if (status.published.id === 4 && latestDay.date_key === 20261130) {
    const reference = JSON.parse(await readFile('../../reports/analysis/business_cases_20261130/cases.json', 'utf8'));
    assert.equal(cohort.length, reference.B01.core_cohort_jobs);
    assert.equal(body.length, reference.B02.body_denominator);
    assert.equal(expectedAny, reference.B02.python_or_java_jobs);
    assert.equal(expectedAll, reference.B02.python_and_java_jobs);
  }
  await page.getByLabel('技能一', { exact: true }).selectOption('Python');
  await page.getByLabel('技能二', { exact: true }).selectOption('Java');
  assert.match(await page.getByText('当前命中', { exact: false }).textContent(), new RegExp(`${expectedAny} / ${body.length}`));
  await page.getByLabel('匹配方式').selectOption('all');
  assert.match(await page.getByText('当前命中', { exact: false }).textContent(), new RegExp(`${expectedAll} / ${body.length}`));
  assert.equal(await stat('有效正文').textContent(), String(body.length));
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: join(output, 'skills.png'), fullPage: true });
  const job = page.locator('tbody .table-link').first();
  await job.click();
  await waitFor(page.getByRole('heading', { name: '技能依据' }));
  await page.getByText('原始文件与数仓标识').click();
  assert.match(await page.locator('dialog .raw-reference dd').first().textContent(), /^[0-9a-f]{64}$/);
  assert.match(await page.getByRole('link', { name: '打开官网' }).getAttribute('href'), /^https?:\/\//);
  await page.screenshot({ path: join(output, 'evidence.png') });
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('dialog').count(), 0);

  await page.getByRole('link', { name: '门槛与证据' }).click();
  await waitFor(page.getByRole('heading', { name: '经验分布' }));
  await page.getByLabel('搜索岗位标题').fill('没有此岗位的浏览器验收用语');
  await waitFor(page.getByText('没有符合当前筛选的岗位。'));
  await page.getByRole('link', { name: '数据质量' }).click();
  await waitFor(page.getByRole('heading', { name: '来源覆盖' }));
  assert.equal(await page.locator('tbody tr').count(), latestDay.observed_source_count);
  let frozenCheck = null;
  if (candidate) {
    await page.getByRole('button', { name: '候选数据' }).click();
    await waitFor(page.getByText('未发布候选 ' + candidate.id, { exact: true }));
    await waitFor(page.getByText(candidate.day + ' 观察', { exact: true }));
    if (status.lastRun.day > candidate.day && status.lastRun.status !== 'passed') {
      await waitFor(page.getByText('尚未形成通过验收的四来源候选', { exact: false }));
    }
    for (const [day, observations, coreJobs] of [['2026-12-01', 4080, 1629], ['2026-12-02', 4100, 1619]]) {
      const historical = status.candidates.find((item) => item.day === day);
      if (!historical) continue;
      await page.getByLabel('候选版本', { exact: true }).selectOption(String(historical.id));
      await waitFor(page.getByText('未发布候选 ' + historical.id, { exact: true }));
      await waitFor(page.getByText(day + ' 观察', { exact: true }));
      assert.match(await page.getByRole('table').innerText(), /腾讯/);
      const rows = await page.locator('table tbody tr td:first-of-type').allTextContents();
      assert.equal(rows.reduce((total, value) => total + Number(value.replaceAll(',', '')), 0), observations);
      await page.getByRole('link', { name: '岗位方向', exact: true }).click();
      await page.getByRole('button', { name: '清除筛选' }).click();
      assert.equal(await stat('核心岗位').textContent(), coreJobs.toLocaleString('zh-CN'));
      await page.getByRole('link', { name: '数据质量' }).click();
    }
    const frozen = status.candidates.find((item) => item.label?.startsWith('多日观察窗口'));
    if (frozen) {
      const manifest = JSON.parse(await readFile('../../warehouse/reproduction_freeze_20261210.json', 'utf8'));
      const dates = Object.keys(manifest.included_days);
      await page.getByLabel('候选版本', { exact: true }).selectOption(String(frozen.id));
      await waitFor(page.getByText('未发布候选 ' + frozen.id, { exact: true }));
      const dayPicker = page.getByLabel('观察日', { exact: true });
      await waitFor(dayPicker);
      const visibleDates = (await dayPicker.locator('option').allTextContents()).filter((text) => dates.includes(text));
      assert.deepEqual(visibleDates, dates);
      for (const day of [dates[0], dates.at(-1)]) {
        await dayPicker.selectOption(day.replaceAll('-', ''));
        await waitFor(page.getByText(day + ' 观察', { exact: true }));
        const rows = await page.locator('table tbody tr td:first-of-type').allTextContents();
        const expected = Object.values(manifest.included_days[day].sources)
          .reduce((total, row) => total + row.source_postings, 0);
        assert.equal(rows.reduce((total, value) => total + Number(value.replaceAll(',', '')), 0), expected);
      }
      await page.screenshot({ path: join(output, 'frozen-quality.png'), fullPage: true });
      frozenCheck = { release: frozen.id, dates, checkedCoverageDates: [dates[0], dates.at(-1)] };
      await page.getByRole('link', { name: '门槛与证据' }).click();
      await page.getByLabel('城市', { exact: true }).selectOption('北京');
      await page.getByLabel('学历', { exact: true }).selectOption('本科');
      await page.getByLabel('岗位方向', { exact: true }).selectOption('开发');
      assert.equal(await stat('核心岗位').textContent(), '98');
      await waitFor(page.getByText('98 岗 · 学历：本科 · 最多展示 9 组', { exact: true }));
      const experience = page.getByRole('img', { name: /^经验分布条形图/ });
      const distribution = await experience.getAttribute('aria-label');
      for (const expected of ['3年以上 41 岗', '未注明 17 岗', '待确认 4 岗']) {
        assert.ok(distribution.includes(expected), distribution);
      }
      await page.getByLabel('经验', { exact: true }).selectOption('3年以上');
      assert.equal(await stat('核心岗位').textContent(), '41');
      assert.equal(await experience.getAttribute('aria-label'), distribution);
      await waitFor(page.getByText(/经验：3年以上 · 对照各学历/));
      const education = page.getByRole('img', { name: /^学历分布条形图/ });
      assert.match(await education.getAttribute('aria-label'), /本科 41 岗/);
      frozenCheck.beijingBachelorDevelopmentExperience = { jobs: 98, threeYearsOrMore: 41, unspecified: 17, pending: 4 };
    }
    await page.getByLabel('候选版本', { exact: true }).selectOption('');
  }
  const manualPoll = page.waitForResponse((reply) => reply.url().includes('/api/status') && reply.ok());
  await page.getByRole('button', { name: '刷新数据' }).click();
  await manualPoll;
  const automaticPoll = page.waitForResponse((reply) => reply.url().includes('/api/status') && reply.ok(), { timeout: 36_000 });
  await automaticPoll;

  await page.getByRole('button', { name: '已发布', exact: true }).click();
  await page.getByRole('link', { name: '岗位方向', exact: true }).click();
  await page.getByRole('button', { name: '清除筛选' }).click();
  for (const width of [1440, 1024, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await waitFor(page.locator('.bar-plot canvas'));
    await page.waitForFunction(() => {
      const plot = document.querySelector('.bar-plot');
      const canvas = plot?.querySelector('canvas');
      return canvas && Math.abs(canvas.getBoundingClientRect().width - plot.clientWidth) <= 1;
    });
    const sizing = await page.evaluate(() => ({
      document: document.documentElement.scrollWidth,
      screen: window.innerWidth,
      canvas: document.querySelector('.bar-plot canvas').getBoundingClientRect().width,
    }));
    assert.ok(sizing.document <= sizing.screen && sizing.canvas > 0, JSON.stringify(sizing));
    if (width === 390) await page.screenshot({ path: join(output, 'mobile.png'), fullPage: true });
  }
  assert.deepEqual(errors, []);
  assert.deepEqual([...network], [new URL(base).origin]);
  const result = {
    status: 'passed', published: status.published.id, preview: candidate, frozenCheck, observationDay: latestDay.date_key,
    observations: latestDay.source_posting_count, coreJobs: latestDay.core_posting_count,
    skillPairs: data.jobs.filter((job) => job.date_key === latestDay.date_key).reduce((n, y) => n + y.skills.length, 0),
    cohort: cohort.length, developers: developers.length, body: body.length, pythonOrJava: expectedAny,
    pythonAndJava: expectedAll, desktopAndMobileWidths: [1440, 1024, 768, 390, 320],
    checks: ['published and preview visibility', 'filtering', 'pivot rotation', 'skill denominator',
      'skill intersection and union', 'job drill-through and raw SHA-256', 'qualification cross-filtering and search',
      'coverage matrix', 'manual refresh', 'automatic 30-second polling', 'same-origin requests', 'no page errors'],
  };
  await writeFile(join(output, 'browser.json'), JSON.stringify(result, null, 2) + '\n');
  console.log(JSON.stringify(result));
} finally {
  await browser.close();
}
