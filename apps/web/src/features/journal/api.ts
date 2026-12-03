import { request } from "../../shared/api/client";
import type { Overview, SavedReport } from "../../shared/lib/types";

export const getOverview = (day?: string) =>
  request<Overview>(`/journal/overview${day ? `?day=${day}` : ""}`);
export const generateReport = (day: string, kind: "daily" | "weekly") =>
  request<SavedReport>(`/journal/reports?day=${day}&kind=${kind}`, {
    method: "POST",
  });
