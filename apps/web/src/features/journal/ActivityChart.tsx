import type { Overview } from "../../shared/lib/types";

export function ActivityChart({ data }: { data: Overview }) {
  const observedMax = Math.max(
    1,
    ...data.days.map((d) => d.health + d.planning + d.other),
  );
  const max = Math.max(2, Math.ceil(observedMax / 2) * 2);
  return (
    <figure className="activity-chart">
      <div className="chart-legend">
        <span>
          <i className="dot green" />
          健康
        </span>
        <span>
          <i className="dot gold" />
          计划
        </span>
        {data.days.some((d) => d.other > 0) && (
          <span>
            <i className="dot gray" />
            其他
          </span>
        )}
        <small>单位：条</small>
      </div>
      <div
        className="chart-plot"
        role="img"
        aria-label={`近七天健康记录 ${data.health} 条，计划记录 ${data.planning} 条，总计 ${data.total} 条`}
      >
        <div className="chart-grid">
          <span>{max}</span>
          <span>{Math.floor(max / 2)}</span>
          <span>0</span>
        </div>
        <div className="chart-bars">
          {data.days.map((d) => {
            const sum = d.health + d.planning + d.other;
            return (
              <div className="chart-column" key={d.date}>
                <span className="bar-value">{sum}</span>
                <div
                  className="bar-stack"
                  title={`${d.date}：健康 ${d.health}，计划 ${d.planning}，其他 ${d.other}`}
                >
                  <div
                    className="bar-segment green-bg"
                    style={{ height: `${(d.health / max) * 100}%` }}
                  />
                  <div
                    className="bar-segment gold-bg"
                    style={{ height: `${(d.planning / max) * 100}%` }}
                  />
                  <div
                    className="bar-segment gray-bg"
                    style={{ height: `${(d.other / max) * 100}%` }}
                  />
                  {sum === 0 && <div className="bar-empty" />}
                </div>
                <span className="bar-label">
                  {d.date.slice(5).replace("-", "/")}
                </span>
              </div>
            );
          })}
        </div>
      </div>
      <figcaption>
        {data.total
          ? "计划包含已安排事件，完成情况单独统计。"
          : "暂无记录，添加后会按实际数据呈现趋势。"}
      </figcaption>
      <details className="chart-details">
        <summary>查看图表数据</summary>
        <table>
          <caption>近七天生活事件</caption>
          <thead>
            <tr>
              <th>日期</th>
              <th>健康</th>
              <th>计划</th>
              <th>其他</th>
            </tr>
          </thead>
          <tbody>
            {data.days.map((d) => (
              <tr key={d.date}>
                <td>{d.date}</td>
                <td>{d.health}</td>
                <td>{d.planning}</td>
                <td>{d.other}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

export function ActivityRing({ data }: { data: Overview }) {
  const healthPercent = data.total ? (data.health / data.total) * 100 : 0;
  const planPercent = data.total ? (data.planning / data.total) * 100 : 0;
  const background = data.total
    ? `conic-gradient(var(--primary) 0% ${healthPercent}%, var(--gold) ${healthPercent}% ${healthPercent + planPercent}%, #abb9b1 ${healthPercent + planPercent}% 100%)`
    : "#e8eee9";
  return (
    <div className="ring-layout">
      <div
        className="activity-ring"
        style={{ background }}
        role="img"
        aria-label={`健康 ${data.health} 条，计划 ${data.planning} 条`}
      >
        <div>
          <strong>{data.total}</strong>
          <span>条记录</span>
        </div>
      </div>
      <div className="ring-legend">
        <p>
          <i className="dot green" />
          健康 <strong>{data.health}</strong>
        </p>
        <p>
          <i className="dot gold" />
          计划 <strong>{data.planning}</strong>
        </p>
        <p>
          <i className="dot gray" />
          其他 <strong>{data.total - data.health - data.planning}</strong>
        </p>
      </div>
    </div>
  );
}
