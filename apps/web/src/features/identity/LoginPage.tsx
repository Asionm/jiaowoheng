import { useState, type FormEvent } from "react";
import type { Profile } from "../../shared/lib/types";
import { Icon } from "../../shared/ui/Icon";
import { login } from "./api";

export function LoginPage({ onLogin }: { onLogin: (user: Profile) => void }) {
  const [username, setUsername] = useState("jiaowoheng");
  const [password, setPassword] = useState("");
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onLogin((await login(username, password)).user);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-layout">
      <section className="login-story">
        <div className="wordmark">
          <span className="brand-symbol">∿</span> 交我衡{" "}
          <small>JIA WO HENG</small>
        </div>
        <div className="story-center">
          <span className="eyebrow light">A LITTLE MORE BALANCE</span>
          <h1>
            让生活有序，
            <br />
            让每一天
            <br />
            <em>有迹可循。</em>
          </h1>
          <p>
            照顾好身体，也照顾好时间。
            <br />
            在忙碌与从容之间，找到自己的节奏。
          </p>
          <div className="balance-art" aria-hidden="true">
            <div className="orbit orbit-one" />
            <div className="orbit orbit-two" />
            <span className="art-center">∿</span>
            <span className="orbit-tag tag-health">
              <Icon name="leaf" /> 好好生活
            </span>
            <span className="orbit-tag tag-plan">
              <Icon name="planning" /> 从容安排
            </span>
          </div>
        </div>
        <div className="story-foot">
          健康 · 计划 · 每一个平衡的日常 <span>© 2026 交我衡</span>
        </div>
      </section>
      <section className="login-form-side">
        <div className="login-form-wrap">
          <span className="login-badge">
            <span className="status-dot" /> 你的日常，从这里继续
          </span>
          <h2>欢迎回来</h2>
          <p className="muted">登录交我衡，接着照顾今天的自己。</p>
          <form onSubmit={submit} className="login-form">
            <label htmlFor="username">账号</label>
            <div className="input-icon">
              <Icon name="mine" />
              <input
                id="username"
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                maxLength={64}
              />
            </div>
            <label htmlFor="password">密码</label>
            <div className="input-icon">
              <Icon name="lock" />
              <input
                id="password"
                type={visible ? "text" : "password"}
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                maxLength={256}
              />
              <button
                type="button"
                className="icon-button"
                aria-label={visible ? "隐藏密码" : "显示密码"}
                aria-pressed={visible}
                onClick={() => setVisible(!visible)}
              >
                <Icon name="eye" />
              </button>
            </div>
            {error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
            <button className="button primary login-submit" disabled={busy}>
              {busy ? "正在登录…" : "进入交我衡"}
              <Icon name="arrow" />
            </button>
          </form>
          <div className="login-account">
            <Icon name="lock" />
            <div>
              <strong>本地初始账号</strong>
              <p>
                账号与密码均为 <code>jiaowoheng</code>
              </p>
            </div>
          </div>
          <p className="login-note">
            记录属于你。Agent 读取健康和计划数据前，
            <br />
            会先征求你的授权。
          </p>
        </div>
      </section>
    </div>
  );
}
