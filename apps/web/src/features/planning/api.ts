import type { components } from "../../../../../packages/contracts/schema";
import { request } from "../../shared/api/client";

export type Task = components["schemas"]["Task"];
export const listTasks = () => request<Task[]>("/planning/tasks");
export const createTask = (title: string) =>
  request<Task>("/planning/tasks", {
    method: "POST",
    body: JSON.stringify({ title }),
  });
