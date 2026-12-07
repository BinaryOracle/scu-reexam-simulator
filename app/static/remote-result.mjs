import { el, statusBadge } from "./ui.js?v=20261114-ui-v17";

const terminal = new Set(["Accepted", "Wrong Answer", "Runtime Error", "Compile Error", "Time Limit Exceeded", "Memory Limit Exceeded", "Output Limit Exceeded", "Judge Error", "System Error", "Submission Failed"]);
const effects = { Accepted: "fireworks", "Wrong Answer": "flower", "Time Limit Exceeded": "flower", "Memory Limit Exceeded": "flower", "Output Limit Exceeded": "flower", "Compile Error": "bomb", "Runtime Error": "bomb", "Submission Failed": "bomb", "Judge Error": "bomb", "System Error": "bomb", "Sync Error": "bomb" };

/** Track the latest user-initiated submission; stale callbacks never replace its verdict. */
export function createSubmissionFeedback({ render, activate, isActive }) {
  let current = null;
  const visible = attempt => current === attempt && isActive();
  const show = (attempt, result, animate) => {
    if (!visible(attempt)) return;
    const effect = effects[result.status] || null;
    render(result, { effect, animate: animate && Boolean(effect) });
  };
  return {
    start(platformLabel) {
      const attempt = { id: null, result: { status: "Sending", platformLabel }, done: false };
      current = attempt;
      show(attempt, attempt.result, false); if (visible(attempt)) activate();
      return attempt;
    },
    bind(attempt, id) { if (visible(attempt)) attempt.id = id; },
    update(result) {
      const attempt = current;
      if (!attempt || !visible(attempt) || result.id !== attempt.id || attempt.done) return;
      if (attempt.result.status === "Judging" && result.status === "Submitted") return;
      const done = terminal.has(result.status);
      attempt.result = { ...result, platformLabel: attempt.result.platformLabel };
      attempt.done = done;
      // Pass the saved result through unchanged so diagnostics retain their exact text.
      show(attempt, result, done);
      if (done) activate();
    },
    fail(attempt, detail, { received = false } = {}) {
      if (!visible(attempt) || attempt.done) return;
      const status = received || attempt.result.remote_submission_id ? "Sync Error" : "Submission Failed";
      const animate = attempt.result.status !== status;
      attempt.result = { ...attempt.result, id: attempt.id, status, detail };
      show(attempt, attempt.result, animate); activate();
    },
    clear() { current = null; },
  };
}

/** Render a remote verdict and decorative, finite feedback without inserting provider HTML. */
export function renderRemoteResult(target, result, { effect = null, animate = false } = {}) {
  const card = el("section", "", "remote-result-card");
  card.dataset.status = result.status;
  const tone = result.status === "Accepted" ? "success" : effect === "bomb" ? "error" : terminal.has(result.status) ? "wrong" : "pending";
  card.dataset.tone = tone;
  const emblem = el("div", "", `remote-result-emblem${effect ? ` effect-${effect}` : ""}${animate ? " is-animated" : ""}`);
  emblem.setAttribute("aria-hidden", "true");
  const symbol = el("span", ({ fireworks: "🎆", flower: "🥀", bomb: "💣" })[effect] || (tone === "pending" ? "◷" : "!"), "remote-result-symbol");
  emblem.append(symbol);
  if (effect === "fireworks" || effect === "bomb") {
    const particles = el("span", "", "remote-result-particles");
    for (let index = 0; index < 12; index++) {
      const spark = el("i", "", "remote-result-spark");
      spark.style.setProperty("--angle", `${index * 30}deg`);
      spark.style.setProperty("--spark-color", ["#2b956b", "#e4ad43", "#628fcd", "#cd718a"][index % 4]);
      particles.append(spark);
    }
    emblem.append(particles);
    if (effect === "bomb") emblem.append(el("span", "💥", "remote-result-explosion"));
  }
  const text = el("div", "", "remote-result-copy");
  text.append(el("span", `远程评测${result.id ? ` · 提交 #${result.id}` : ""}`, "remote-result-eyebrow"));
  const titles = { Sending: "正在提交…", "Waiting for browser extension": "正在连接评测平台…", Submitted: "已提交，等待评测", Judging: "正在评测…", "Sync Error": "结果暂未同步" };
  const title = el("div", "", "remote-result-title");
  title.append(titles[result.status] ? el("strong", titles[result.status]) : statusBadge(result.status));
  text.append(title);
  const hints = {
    Accepted: "全部通过，继续挑战下一题吧！", "Wrong Answer": "再检查一下边界条件和输出格式。",
    "Submission Failed": "请按下方提示处理后再提交。", "Sync Error": "平台可能已经受理，请先检查提交记录，避免重复提交。",
    Sending: "正在通过浏览器插件发送代码。", "Waiting for browser extension": "请保持平台登录，等待浏览器插件响应。",
    Submitted: "收到最终结果后会自动更新。", Judging: "收到最终结果后会自动更新。",
  };
  if (hints[result.status]) text.append(el("p", hints[result.status], "remote-result-hint"));
  card.append(emblem, text);
  const nodes = [card];
  const count = /^通过(?:测试用例|公开样例)数[：:]\s*(\d+)\s*\/\s*(\d+)\s*$/m.exec(result.detail || "");
  if (count) nodes.push(el("p", `通过测试点 ${count[1]} / ${count[2]}`, "remote-result-count"));
  if (result.detail) nodes.push(el("pre", result.detail, "remote-result-detail"));
  target.replaceChildren(...nodes);
}
