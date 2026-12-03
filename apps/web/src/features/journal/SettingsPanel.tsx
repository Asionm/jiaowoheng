import { useState, type FormEvent } from "react";
import { savePreferences, updateProfile } from "../identity";
import type { Preferences, Profile } from "../../shared/lib/types";
import { Icon } from "../../shared/ui/Icon";

const options: {
  key: keyof Preferences;
  title: string;
  description: string;
}[] = [
  {
    key: "proactive",
    title: "主动建议",
    description: "允许助手在需要时提出建议，执行前仍需确认。",
  },
  {
    key: "health_nudge",
    title: "健康关怀",
    description: "允许接入后的健康功能发起温和提醒。",
  },
  {
    key: "carbon_nudge",
    title: "低碳建议",
    description: "允许接入后的碳足迹功能提供出行与饮食建议。",
  },
  {
    key: "health_visible",
    title: "健康数据展示",
    description: "在个人回顾中展示健康记录；关闭不会删除历史。",
  },
  {
    key: "carbon_visible",
    title: "碳足迹展示",
    description: "保留碳足迹页面的展示偏好。",
  },
  {
    key: "weekly_summary",
    title: "每周总结",
    description: "保存自动总结偏好，当前可手动生成回顾。",
  },
  {
    key: "agent_health_access",
    title: "允许 Agent 读取健康数据",
    description: "仅在开启后，助手才能在回复中汇总你的健康记录。",
  },
  {
    key: "agent_planning_access",
    title: "允许 Agent 读取计划数据",
    description: "仅在开启后，助手才能在回复中汇总你的计划记录。",
  },
];

export function SettingsPanel({
  user,
  onUpdate,
}: {
  user: Profile;
  onUpdate: (u: Profile) => void;
}) {
  const [name, setName] = useState(user.display_name);
  const [timezone, setTimezone] = useState(user.timezone);
  const [prefs, setPrefs] = useState<Preferences>(user.preferences);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  async function save(event: FormEvent, profileOnly: boolean) {
    event.preventDefault();
    setBusy(true);
    setNotice("");
    setError("");
    try {
      const updated = profileOnly
        ? await updateProfile(name, timezone)
        : await savePreferences(prefs);
      onUpdate(updated);
      setNotice(
        profileOnly ? "个人资料已保存" : "偏好与授权已保存，下一次请求即生效",
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="settings-layout">
      <form className="card" onSubmit={(e) => save(e, true)}>
        <div className="card-heading">
          <h3>个人资料</h3>
          <Icon name="mine" />
        </div>
        <label className="field-label" htmlFor="display-name">
          称呼
        </label>
        <input
          id="display-name"
          value={name}
          maxLength={100}
          required
          onChange={(e) => setName(e.target.value)}
        />
        <label className="field-label" htmlFor="timezone">
          所在时区
        </label>
        <select
          id="timezone"
          value={timezone}
          onChange={(e) => setTimezone(e.target.value)}
        >
          {[
            ...new Set([
              user.timezone,
              "Asia/Shanghai",
              "UTC",
              "Asia/Tokyo",
              "America/New_York",
              "Europe/London",
            ]),
          ].map((z) => (
            <option key={z}>{z}</option>
          ))}
        </select>
        <p className="muted small-text">回顾与图表按你的时区划分日期。</p>
        <button className="button primary" disabled={busy || !name.trim()}>
          保存资料
        </button>
      </form>
      <form className="card" onSubmit={(e) => save(e, false)}>
        <div className="card-heading">
          <h3>偏好与数据授权</h3>
          <Icon name="settings" />
        </div>
        {options.map((option, index) => (
          <div key={option.key}>
            {index === 6 && (
              <h4 className="consent-heading">
                数据授权 <Icon name="lock" size={15} />
              </h4>
            )}
            <label className="setting-row">
              <span>
                <strong>{option.title}</strong>
                <small>{option.description}</small>
              </span>
              <input
                type="checkbox"
                role="switch"
                checked={Boolean(prefs[option.key])}
                onChange={(e) =>
                  setPrefs({ ...prefs, [option.key]: e.target.checked })
                }
              />
            </label>
          </div>
        ))}
        <button className="button primary settings-save" disabled={busy}>
          保存偏好与授权
        </button>
      </form>
      <div className="settings-notice" aria-live="polite">
        {notice && <p className="success">{notice}</p>}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}
