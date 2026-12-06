import { api, state } from "./api.js?v=20261122-session-guard-v1";

let revision = 0;

export function renderHeaderPoints() {
  revision++;
  const balance = document.getElementById("headerPoints");
  const value = document.getElementById("headerPointsValue");
  balance.hidden = !state.token || !state.user;
  const points = state.user?.points;
  value.textContent = !balance.hidden && Number.isSafeInteger(points)
    ? points.toLocaleString("zh-CN")
    : "—";
}

export async function refreshHeaderPoints() {
  if (!state.token || !state.user) return;
  const request = ++revision, token = state.token, owner = state.user.id;
  try {
    const user = await api("/me");
    // A late response must not overwrite a newer balance or another account.
    if (request !== revision || token !== state.token || owner !== state.user?.id) return;
    state.user.points = user.points;
    renderHeaderPoints();
  } catch {
    // Keep the last known balance when a background refresh cannot connect.
  }
}
