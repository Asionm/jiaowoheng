import { useEffect, useState, type FormEvent } from "react";
import { createTask, listTasks, type Task } from "./api";

export function TaskPanel() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [title, setTitle] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    listTasks()
      .then((data) => {
        if (active) setTasks(data);
      })
      .catch((e: Error) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, []);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!title.trim() || busy) return;
    setBusy(true);
    setError("");
    try {
      const task = await createTask(title.trim());
      setTasks((items) => [task, ...items]);
      setTitle("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card">
      <h2>计划 · 待办</h2>
      <p className="muted">写下一件想做的事，它也会出现在「我的」时间线里。</p>
      <form onSubmit={submit}>
        <label htmlFor="task-title">待办名称</label>
        <input
          id="task-title"
          value={title}
          maxLength={200}
          onChange={(e) => setTitle(e.target.value)}
          required
        />
        <button className="button primary" disabled={busy || !title.trim()}>
          {busy ? "保存中…" : "添加待办"}
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      <ul>
        {tasks.map((task) => (
          <li key={task.id}>
            {task.title} <small>待完成</small>
          </li>
        ))}
      </ul>
      {!tasks.length && !error && <p>暂无待办，添加第一条计划。</p>}
    </section>
  );
}
