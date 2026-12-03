import type { Page } from "../../shared/lib/types";

export function HealthPage({
  navigate,
  visible,
}: {
  navigate: (page: Page) => void;
  visible: boolean;
}) {
  return (
    <>
      <span className="eyebrow">HEALTH & WELLBEING</span>
      <h2 className="page-title">
        关于健康，
        <br />
        <em>从简单记录开始。</em>
      </h2>
      <section className="health-intro">
        <div className="health-intro-icon" aria-hidden="true">
          🥗
        </div>
        <div>
          <strong>一餐，一次运动，一点心情</strong>
          <p>留意生活中的小事，也给自己一点照顾。</p>
          <button className="small-action" onClick={() => navigate("mine")}>
            查看我的记录 ↗
          </button>
        </div>
      </section>
      <div className="section-heading">
        <strong>今日健康概览</strong>
        <span className="hint">
          {visible ? "等待接入记录" : "健康展示已关闭"}
        </span>
      </div>
      {visible ? (
        <>
          <div className="metric-grid">
            {[
              ["🍚 饮食能量", "kcal · 餐食估算"],
              ["🏃 运动时长", "已记录的运动"],
              ["☁ 心理与睡眠", "用户自报"],
              ["🌱 生活碳足迹", "kgCO₂e · 已记录部分"],
            ].map(([label, unit], i) => (
              <div
                className={`metric ${i === 2 ? "soft" : i === 3 ? "soft-green" : ""}`}
                key={label}
              >
                <span>{label}</span>
                <strong>—</strong>
                <small>{unit}</small>
              </div>
            ))}
          </div>
          <section className="card health-status">
            <h3>健康记录尚未接通</h3>
            <p>饮食、运动、睡眠及碳足迹功能正在开发，当前不提供录入和估算。</p>
          </section>
        </>
      ) : (
        <section className="card health-status">
          <p>
            可在「我的 → 偏好设置」重新开启健康记录展示，历史记录不会因此删除。
          </p>
        </section>
      )}
    </>
  );
}
