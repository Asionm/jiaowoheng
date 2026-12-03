import { useEffect, useState } from "react";
import type { Overview, Profile } from "../../shared/lib/types";
import { dayLabel, shiftDay, today } from "../../shared/lib/types";
import { Icon } from "../../shared/ui/Icon";
import { getOverview, generateReport } from "./api";
import { ActivityChart, ActivityRing } from "./ActivityChart";
import { SettingsPanel } from "./SettingsPanel";

const statuses = {
  planned: "计划",
  recorded: "已记录",
  completed: "已完成",
  estimated: "估算",
};
export function MinePage({
  user,
  onUpdate,
  onLogout,
}: {
  user: Profile;
  onUpdate: (u: Profile) => void;
  onLogout: () => void;
}) {
  const [tab, setTab] = useState<"daily" | "weekly" | "settings">("daily");
  const [day, setDay] = useState(today(user.timezone));
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    setNotice("");
    getOverview(day)
      .then((d) => {
        if (active) setData(d);
      })
      .catch((e: Error) => {
        if (active) setError(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [day, user.timezone, user.preferences.health_visible]);
  async function saveReport() {
    setSaving(true);
    setNotice("");
    try {
      await generateReport(day, tab === "weekly" ? "weekly" : "daily");
      setNotice("回顾已保存，可随记录变化再次更新。");
    } catch (e) {
      setNotice((e as Error).message);
    } finally {
      setSaving(false);
    }
  }
  return (
    <>
      <span className="eyebrow">MY LIFE · REFLECTION</span>
      <div className="profile-strip">
        <div className="avatar">{user.display_name.slice(0, 1)}</div>
        <div>
          <strong>{user.display_name}</strong>
          <span>
            @{user.username} · {user.timezone}
          </span>
        </div>
        <span className="profile-tag">
          <Icon name="leaf" size={14} /> 正在积累自己的节奏
        </span>
      </div>
      <div className="tabs" role="tablist" aria-label="我的内容">
        {(
          [
            ["daily", "每日时光"],
            ["weekly", "七天回顾"],
            ["settings", "偏好设置"],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            role="tab"
            aria-selected={tab === key}
            onClick={() => {
              setTab(key);
              setNotice("");
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {tab === "settings" ? (
        <>
          <SettingsPanel user={user} onUpdate={onUpdate} />
          <button className="button subtle logout-action" onClick={onLogout}>
            <Icon name="logout" />
            退出登录
          </button>
        </>
      ) : (
        <>
          <div className="date-toolbar">
            <div>
              <button
                className="icon-button previous"
                aria-label="前一天"
                onClick={() => setDay(shiftDay(day, -1))}
              >
                <Icon name="chevron" size={17} />
              </button>
              <label className="date-label">
                {dayLabel(day)}
                <input
                  type="date"
                  value={day}
                  aria-label="回顾日期"
                  onChange={(e) => {
                    if (e.target.value) setDay(e.target.value);
                  }}
                />
              </label>
              <button
                className="icon-button"
                aria-label="后一天"
                onClick={() => setDay(shiftDay(day, 1))}
              >
                <Icon name="chevron" size={17} />
              </button>
              <button
                className="text-button"
                onClick={() => setDay(today(user.timezone))}
              >
                今天
              </button>
            </div>
            <button
              className="text-button"
              disabled={saving || loading || !!error}
              onClick={saveReport}
            >
              {saving ? "保存中…" : "保存这份回顾"}
              <Icon name="arrow" size={16} />
            </button>
          </div>
          {notice && (
            <p className="notice" role="status">
              {notice}
            </p>
          )}
          {loading ? (
            <div className="card loading" role="status">
              正在整理你的记录…
            </div>
          ) : error ? (
            <div className="card error" role="alert">
              {error}
            </div>
          ) : (
            data && (
              <>
                {tab === "daily" && (
                  <section className="card reflection">
                    <span className="reflection-icon">
                      <Icon name="agent" size={24} />
                    </span>
                    <div>
                      <span className="eyebrow">这一刻的回顾</span>
                      <p>{data.summary}</p>
                      <small>基于你的记录整理 · 不推断未记录的生活</small>
                    </div>
                  </section>
                )}
                <div className="stats-grid">
                  {[
                    ["近七天记录", data.total, "chart"],
                    ["健康记录", data.health, "health"],
                    ["计划记录", data.planning, "planning"],
                    ["完成事件", data.completed, "check"],
                  ].map(([label, value, icon]) => (
                    <div className="stat-card" key={label}>
                      <div>
                        <span>{label}</span>
                        <Icon name={String(icon)} size={18} />
                      </div>
                      <strong>
                        {value}
                        <small>条</small>
                      </strong>
                    </div>
                  ))}
                </div>
                {tab === "weekly" && (
                  <div className="charts-grid">
                    <section className="card">
                      <div className="card-heading">
                        <div>
                          <h3>生活记录趋势</h3>
                          <span className="small-text muted">
                            {data.days[0].date} — {data.date}
                          </span>
                        </div>
                        <span className="soft-tag">近七天</span>
                      </div>
                      <ActivityChart data={data} />
                    </section>
                    <section className="card">
                      <div className="card-heading">
                        <h3>记录构成</h3>
                        <Icon name="chart" />
                      </div>
                      <ActivityRing data={data} />
                      <p className="small-text muted centered">
                        每一条记录，都是生活的一小块拼图。
                      </p>
                    </section>
                  </div>
                )}
                {tab === "daily" ? (
                  <section className="card timeline-card">
                    <div className="card-heading">
                      <h3>当天时间线</h3>
                      <span className="muted small-text">
                        最新 50 条 · {data.timezone}
                      </span>
                    </div>
                    {data.timeline.length ? (
                      <ol className="timeline">
                        {data.timeline.map((event) => (
                          <li key={event.id}>
                            <time>
                              {new Date(event.occurred_at).toLocaleTimeString(
                                "zh-CN",
                                {
                                  timeZone: data.timezone,
                                  hour: "2-digit",
                                  minute: "2-digit",
                                },
                              )}
                            </time>
                            <span
                              className={`timeline-icon ${event.source_module === "planning" ? "warm" : ""}`}
                            >
                              <Icon
                                name={
                                  event.source_module === "planning"
                                    ? "planning"
                                    : event.source_module === "health"
                                      ? "health"
                                      : "agent"
                                }
                                size={18}
                              />
                            </span>
                            <div>
                              <strong>{event.title}</strong>
                              <small>
                                {event.source_module === "planning"
                                  ? "计划"
                                  : event.source_module === "health"
                                    ? "健康"
                                    : "生活"}{" "}
                                · {statuses[event.status]}
                                {event.status === "planned"
                                  ? "，不代表已经完成"
                                  : ""}
                              </small>
                            </div>
                            <span className={`event-tag ${event.status}`}>
                              {statuses[event.status]}
                            </span>
                          </li>
                        ))}
                      </ol>
                    ) : (
                      <div className="empty-state">
                        <Icon name="clock" size={34} />
                        <h4>这一天，还留着空白。</h4>
                        <p>记录一件小事，时间线就会从这里开始。</p>
                      </div>
                    )}
                  </section>
                ) : (
                  <section className="card">
                    <div className="card-heading">
                      <h3>七天观察</h3>
                      <span className="soft-tag">记录汇总</span>
                    </div>
                    <p className="report-summary">{data.summary}</p>
                    <p className="muted small-text">
                      回顾仅反映已保存的生活事件；没有记录的日子不代表没有行动。点击“保存这份回顾”可保留当前快照。
                    </p>
                  </section>
                )}
              </>
            )
          )}
        </>
      )}
    </>
  );
}
