import { useEffect, useRef, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { request } from "../../shared/api/client";
import type { Message, Page, Profile } from "../../shared/lib/types";
import { Icon } from "../../shared/ui/Icon";

export function AgentPage({
  user,
  navigate,
  active,
  composerRoot,
}: {
  user: Profile;
  active: boolean;
  composerRoot: HTMLElement | null;
  navigate: (p: Page) => void;
}) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const pending = useRef<{ text: string; request_id: string } | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const scrollAfterSend = useRef(false);
  useEffect(() => {
    let active = true;
    request<Message[]>("/agent/messages")
      .then((data) => {
        if (active) setMessages(data);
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
  }, []);
  useEffect(() => {
    if (scrollAfterSend.current) {
      bottom.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      scrollAfterSend.current = false;
    }
  }, [messages.length]);
  async function send(event: FormEvent) {
    event.preventDefault();
    const content = text.trim();
    if (!content || busy) return;
    navigate("agent");
    setBusy(true);
    setError("");
    if (pending.current?.text !== content)
      pending.current = { text: content, request_id: crypto.randomUUID() };
    try {
      const result = await request<Message[]>("/agent/messages", {
        method: "POST",
        body: JSON.stringify({
          content,
          request_id: pending.current.request_id,
        }),
      });
      scrollAfterSend.current = true;
      setMessages((previous) => [
        ...previous.filter((m) => !result.some((r) => r.id === m.id)),
        ...result,
      ]);
      setText("");
      pending.current = null;
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="page active" hidden={!active}>
        <span className="eyebrow">YOUR PERSONAL AGENT</span>
        <h2 className="page-title">
          今天的生活，
          <br />
          <em>我和你一起安排。</em>
        </h2>
        <section className="agent-hero">
          <div className="hero-kicker">
            <span className="hero-spark">✦</span>
            <span>交我衡 Agent · 从这里开始</span>
          </div>
          <h3>
            把今天想做的事，
            <br />
            慢慢安排好。
          </h3>
          <p>
            可以和我聊聊安排，也可以先写下一件待办。你的生活记录，随时都能回来看看。
          </p>
          <div className="hero-evidence">
            <span>记录可回顾</span>
            <span>授权由你决定</span>
          </div>
          <div className="hero-actions">
            <button
              className="hero-accept"
              onClick={() => navigate("planning")}
            >
              写下今日待办 ↗
            </button>
            <button className="hero-dismiss" onClick={() => navigate("mine")}>
              看看我的记录
            </button>
          </div>
        </section>
        <div className="section-heading">
          <strong>我正在关注</strong>
          <span className="hint">健康与计划</span>
        </div>
        <div className="domain-grid">
          <button
            className="domain-card green"
            onClick={() => navigate("health")}
          >
            <span>♡ 健康</span>
            <strong>从记录开始</strong>
            <small>饮食 / 运动 / 心理 / 低碳</small>
          </button>
          <button
            className="domain-card sand"
            onClick={() => navigate("planning")}
          >
            <span>▦ 计划</span>
            <strong>写下待办</strong>
            <small>给今天一点清晰的方向</small>
          </button>
        </div>
        <div className="section-heading">
          <strong>不必问 AI，直接操作</strong>
        </div>
        <div className="quick-grid">
          <button onClick={() => navigate("health")}>
            <span>♡</span>看健康
          </button>
          <button onClick={() => navigate("planning")}>
            <span>✓</span>加待办
          </button>
          <button onClick={() => navigate("mine")}>
            <span>▤</span>今日日记
          </button>
          <button
            onClick={() => {
              setText("回顾最近的记录");
              document.getElementById("chat-text")?.focus();
            }}
          >
            <span>✦</span>聊聊近况
          </button>
        </div>
        <section className="card chat-card">
          <div className="card-heading">
            <div className="heading-with-icon">
              <Icon name="agent" />
              <h3>和交我衡聊聊</h3>
            </div>
            <span className="soft-tag">规则模式 · 未接入大模型</span>
          </div>
          <div
            className="chat-history"
            aria-live="polite"
            aria-busy={busy || loading}
          >
            {loading ? (
              <p className="muted">正在读取对话…</p>
            ) : messages.length ? (
              messages.map((m) => (
                <div key={m.id} className={`chat-message ${m.role}`}>
                  <span className="message-avatar">
                    {m.role === "user" ? user.display_name.slice(0, 1) : "✦"}
                  </span>
                  <div>
                    <small>{m.role === "user" ? "你" : "交我衡"}</small>
                    <p>{m.content}</p>
                  </div>
                </div>
              ))
            ) : (
              <div className="chat-empty">
                <Icon name="agent" size={32} />
                <h4>从一句话开始。</h4>
                <p>试试“回顾最近的记录”，或问问我能做什么。</p>
                <div className="prompt-chips">
                  {["回顾最近的记录", "你可以做什么？"].map((p) => (
                    <button key={p} onClick={() => setText(p)}>
                      {p}
                    </button>
                  ))}
                </div>
              </div>
            )}
            <div ref={bottom} />
          </div>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <div className="chat-footnote">
            <Icon name="lock" size={13} />
            <span>
              对话会保存到你的账号。当前支持记录回顾与功能指引，未执行任何业务修改。最近展示
              100 条消息。
            </span>
          </div>
        </section>
      </div>
      {composerRoot &&
        createPortal(
          <div className="composer-area">
            <div className="composer-caption">
              ✦ 交我衡 Agent · 随时聊聊你的日常
            </div>{" "}
            <form className="chat-composer" onSubmit={send}>
              <button
                type="button"
                className="attach-trigger"
                aria-label="照片功能尚未接通"
                disabled
                title="照片上传尚未接通"
              >
                ＋
              </button>
              <label className="sr-only" htmlFor="chat-text">
                给交我衡发消息
              </label>
              <textarea
                id="chat-text"
                placeholder="例如：帮我回顾最近的记录…"
                value={text}
                maxLength={4000}
                rows={1}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => {
                  if (
                    e.key === "Enter" &&
                    !e.shiftKey &&
                    !e.nativeEvent.isComposing
                  ) {
                    e.preventDefault();
                    if (text.trim() && !busy && !loading) void send(e);
                  }
                }}
              />
              <button
                className="send-button"
                disabled={busy || loading || !text.trim()}
                aria-label="发送消息"
              >
                {busy ? "…" : <Icon name="send" size={21} />}
              </button>
            </form>
            {!active && error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
          </div>,
          composerRoot,
        )}
    </>
  );
}
