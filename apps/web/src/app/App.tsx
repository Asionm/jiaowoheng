import { useEffect, useState } from "react";
import { AgentPage } from "../features/agent";
import { getMe, LoginPage, logout } from "../features/identity";
import { MinePage } from "../features/journal";
import { HealthPage } from "../features/health";
import { TaskPanel } from "../features/planning";
import type { Page, Profile } from "../shared/lib/types";
import { dayLabel, today } from "../shared/lib/types";
import { Icon } from "../shared/ui/Icon";

const pages: { key: Page; label: string; sub: string }[] = [
  { key: "agent", label: "Agent", sub: "你的日常助手" },
  { key: "health", label: "健康", sub: "好好照顾自己" },
  { key: "planning", label: "计划", sub: "给时间一点秩序" },
  { key: "mine", label: "我的", sub: "看见生活的轨迹" },
];
export function App() {
  const [composerRoot, setComposerRoot] = useState<HTMLDivElement | null>(null);
  const [page, setPage] = useState<Page>("agent");
  const [user, setUser] = useState<Profile | null>(null);
  const [loading, setLoading] = useState(true);
  const [logoutError, setLogoutError] = useState("");
  const [connectionError, setConnectionError] = useState("");
  useEffect(() => {
    document.querySelector<HTMLElement>(".viewport")?.scrollTo(0, 0);
  }, [page]);
  useEffect(() => {
    getMe()
      .then(setUser)
      .catch((e: Error) => {
        if (!e.message.includes("登录")) setConnectionError(e.message);
      })
      .finally(() => setLoading(false));
    const expire = () => {
      setUser(null);
      setPage("agent");
    };
    window.addEventListener("session-expired", expire);
    return () => window.removeEventListener("session-expired", expire);
  }, []);
  async function signOut() {
    if (!window.confirm("确认退出当前账号？已保存的记录会保留。")) return;
    try {
      await logout();
      setUser(null);
      setPage("agent");
      setLogoutError("");
    } catch (e) {
      setLogoutError((e as Error).message);
    }
  }
  if (loading)
    return (
      <div className="app-loading" role="status">
        <span className="brand-symbol">∿</span>
        <p>正在打开你的日常…</p>
      </div>
    );
  if (!user)
    return (
      <>
        {connectionError && (
          <p className="connection-error" role="alert">
            {connectionError}
          </p>
        )}
        <LoginPage
          onLogin={(u) => {
            setUser(u);
            setPage("agent");
            setConnectionError("");
          }}
        />
      </>
    );
  return (
    <div className="studio">
      <aside className="studio-side">
        <div className="side-eyebrow">JIA WO HENG / PRODUCT DESIGN V8</div>
        <h1>
          让生活有序，
          <br />
          <em>让每一天都有迹可循。</em>
        </h1>
        <p>
          Agent
          是核心，健康与计划是两大独立功能板块，「我的」负责时间线日报、周报与偏好设置。
        </p>
        <div className="side-list" aria-label="页面快速切换">
          {pages.map((p) => (
            <button
              key={p.key}
              className={`side-link ${page === p.key ? "active" : ""}`}
              aria-current={page === p.key ? "page" : undefined}
              onClick={() => setPage(p.key)}
            >
              <span className="side-icon">
                <Icon name={p.key} />
              </span>
              <span>
                <strong>{p.label}</strong>
                <small>{p.sub}</small>
              </span>
            </button>
          ))}
        </div>
        <div className="side-note">
          <strong>你的生活，由你安排</strong>
          <p>
            基础功能可直接操作，生活记录在「我的」回顾。涉及数据读取的授权可随时在设置中调整。
          </p>
        </div>
      </aside>
      <div className="device">
        <header className="topbar">
          <div className="brand">
            <span className="brand-mark">∿</span>交我衡
          </div>
          <span className="demo-tag">{dayLabel(today(user.timezone))}</span>
        </header>
        <main className="viewport">
          {logoutError && (
            <p className="error" role="alert">
              {logoutError}
            </p>
          )}
          <AgentPage
            user={user}
            navigate={setPage}
            active={page === "agent"}
            composerRoot={composerRoot}
          />
          <div className="page active" hidden={page === "agent"}>
            {page === "mine" && (
              <MinePage user={user} onUpdate={setUser} onLogout={signOut} />
            )}
            {page === "planning" && (
              <>
                <span className="eyebrow">CALENDAR & DAILY PLAN</span>
                <h2 className="page-title">
                  你的安排，
                  <br />
                  <em>不止今天。</em>
                </h2>
                <TaskPanel />
                <p className="microcopy">
                  日历、专注和提醒尚未接通；当前可以创建待办并在「我的」查看记录。
                </p>
              </>
            )}
            {page === "health" && (
              <HealthPage
                navigate={setPage}
                visible={user.preferences.health_visible}
              />
            )}
          </div>
        </main>
        <div ref={setComposerRoot} />
        <nav className="bottom-nav" aria-label="主要导航">
          {pages.map((p) => (
            <button
              key={p.key}
              className={page === p.key ? "active" : ""}
              aria-current={page === p.key ? "page" : undefined}
              onClick={() => setPage(p.key)}
            >
              <Icon name={p.key} size={20} />
              {p.label}
            </button>
          ))}
        </nav>
      </div>
    </div>
  );
}
