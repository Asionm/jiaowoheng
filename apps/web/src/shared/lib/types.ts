import type { components } from "../../../../../packages/contracts/schema";

export type Profile = components["schemas"]["Profile"];
export type Preferences = components["schemas"]["Preferences"];
export type Overview = components["schemas"]["Overview"];
export type Message = components["schemas"]["Message"];
export type SavedReport = components["schemas"]["SavedReport"];
export type Page = "agent" | "health" | "planning" | "mine";

export function today(timezone: string) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

export function shiftDay(day: string, count: number) {
  const date = new Date(`${day}T12:00:00Z`);
  date.setUTCDate(date.getUTCDate() + count);
  return date.toISOString().slice(0, 10);
}

export function dayLabel(day: string) {
  return new Intl.DateTimeFormat("zh-CN", {
    month: "long",
    day: "numeric",
    weekday: "long",
  }).format(new Date(`${day}T12:00:00`));
}
