import { useEffect, useLayoutEffect, useRef } from 'react';
import { init, use } from 'echarts/core';
import { BarChart, HeatmapChart } from 'echarts/charts';
import { GridComponent, TooltipComponent, VisualMapComponent, AriaComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';

use([CanvasRenderer, BarChart, HeatmapChart, GridComponent, TooltipComponent, VisualMapComponent, AriaComponent]);

const font = 'system-ui, "Microsoft YaHei", sans-serif';
const axis = { color: '#51645a', fontSize: 12, fontFamily: font };
const motion = () => !window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function Chart({ option, onSelect, label, className = '' }) {
  const element = useRef(null);
  const chart = useRef(null);
  const action = useRef(onSelect);
  useLayoutEffect(() => { action.current = onSelect; }, [onSelect]);
  useEffect(() => {
    const current = init(element.current, null, { renderer: 'canvas' });
    chart.current = current;
    const observer = new ResizeObserver(() => {
      if (element.current?.clientWidth) current.resize();
    });
    observer.observe(element.current);
    current.on('click', ({ componentType, name, value }) => {
      if (componentType === 'series') action.current?.(name, value);
    });
    return () => { observer.disconnect(); current.dispose(); chart.current = null; };
  }, []);
  useEffect(() => {
    chart.current?.setOption({
      animation: motion(), animationDuration: 350, animationDurationUpdate: 200,
      textStyle: { fontFamily: font }, aria: { enabled: true, label: { description: label } },
      ...option,
    }, { notMerge: true });
  }, [option, label]);
  return <div className={`plot ${className}`} ref={element} role="img" aria-label={label} />;
}

export function Bars({ rows, name, unit = '岗', color = '#28785f', onSelect, active }) {
  if (!rows.length) return <p className="empty">当前筛选范围没有可展示的数据。</p>;
  const option = {
    grid: { left: 7, right: 54, top: 10, bottom: 25, containLabel: true },
    tooltip: { trigger: 'axis', renderMode: 'richText', confine: true, valueFormatter: (value) => value + ' ' + unit },
    xAxis: { type: 'value', minInterval: 1, axisLabel: axis, splitLine: { lineStyle: { color: '#e8ece6' } } },
    yAxis: { type: 'category', inverse: true, data: rows.map(([label]) => label),
      axisTick: { show: false }, axisLine: { show: false }, axisLabel: { ...axis, width: 103, overflow: 'truncate' } },
    series: [{ name, type: 'bar', barMaxWidth: 23, cursor: onSelect ? 'pointer' : 'default',
      label: { show: true, position: 'right', color: '#213a30', fontWeight: 650 },
      data: rows.map(([label, value]) => ({ value,
        itemStyle: { color: active && label !== active ? '#a0b9ad' : color, borderRadius: [0, 4, 4, 0] } })),
    }],
  };
  const values = rows.map(([label, count]) => `${label} ${count} ${unit}`).join('，');
  return <Chart className="bar-plot" option={option} onSelect={onSelect} label={`${name}条形图：${values}`} />;
}

export function SkillHeatmap({ summary, onPair }) {
  const labels = summary.ranks.slice(0, 6).map(([name]) => name);
  if (labels.length < 2) return <p className="empty">当前范围的技能不足两项。</p>;
  const cells = labels.flatMap((a, i) => labels.slice(0, i).map((b, j) => [j, i, summary.count([a, b], 'all')]));
  const maximum = Math.max(1, ...cells.map((cell) => cell[2]));
  const option = {
    grid: { left: 14, right: 18, top: 12, bottom: 33, containLabel: true },
    tooltip: { position: 'top', renderMode: 'richText', confine: true, formatter: ({ value: [x, y, count] }) =>
      labels[x] + ' × ' + labels[y] + '\n同时命中 ' + count + ' 岗' },
    xAxis: { type: 'category', data: labels, axisLabel: { ...axis, rotate: 35, interval: 0 }, axisTick: { show: false } },
    yAxis: { type: 'category', data: labels, inverse: true, axisLabel: axis, axisTick: { show: false } },
    visualMap: { show: false, min: 0, max: maximum, inRange: { color: ['#e4eee7', '#78a891', '#286f58'] } },
    series: [{ type: 'heatmap', data: cells, itemStyle: { borderColor: '#fff', borderWidth: 2 },
      label: { show: true, formatter: ({ value }) => value[2], color: '#0c241a' } }],
  };
  return <Chart className="heatmap-plot" option={option}
    onSelect={(_, [x, y]) => onPair([labels[x], labels[y]])} label="高频技能共同出现矩阵，可在下方用键盘选择技能组合" />;
}
