import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const source = await readFile(new URL("../app/static/interview.js", import.meta.url), "utf8");

class Element {
  constructor(tag, text = "", className = "") {
    Object.assign(this, { tag, textContent: text, className, children: [] });
    this.classList = { add() {}, toggle() {}, remove() {} };
  }
  append(...children) { this.children.push(...children); }
  prepend(...children) { this.children.unshift(...children); }
  replaceChildren(...children) { this.children = children; }
  setAttribute() {}
  addEventListener() {}
  querySelector(tag) { return this.all().find(node => node.tag === tag); }
  all() { return [this, ...this.children.flatMap(child => child.all())]; }
}

function render(stage, workflow, { admin = false, finished = true, hasAudio = false } = {}) {
  const requests = [];
  const item = { id: 7, workflow_version: workflow, expert_stage: 5,
    status: finished ? "finished" : "active", intro_completed: finished,
    started_at: "2026-12-08", presentation: {}, answers: Array.from({ length: 5 }) };
  const answer = { stage, question: `Question ${stage}`, question_choices: 2,
    subject: "data_structures", answer_text: "旧文字回答", has_audio: hasAudio };
  const context = vm.createContext({
    el: (...args) => new Element(...args),
    button: (text, action, className) => Object.assign(new Element("button", text, className), { action }),
    selectedStage: stage, reviewMode: () => admin, stageName: () => `Stage ${stage}`,
    presentationView: () => new Element("section", "PPT"), presentationControls: () => ({}),
    recordingBar: () => new Element("div", "录音"),
    drafts: new Map(), answerKey: () => "7:1", allowInteraction: () => true,
    endCurrentInterview() {}, switchStage: async () => requests.push("switch"),
    sessionAudio: { active: true, checkpoint: async () => requests.push("checkpoint") },
    api: async (path, options) => { requests.push([path, options.method]); return item; },
    saveAnswer: async () => requests.push("save-text"), uploading: false,
  });
  const start = source.indexOf("function renderAnswer(");
  const end = source.indexOf("function presentationControls()", start);
  vm.runInContext(source.slice(start, end), context);
  const review = new Element("section");
  const panel = context.renderAnswer(item, answer, finished || admin, review);
  return { nodes: [...panel.all(), ...review.all()], requests };
}

for (const workflow of [3, 4, 5]) {
  for (const mode of [{ admin: false, finished: true }, { admin: true, finished: true }, { admin: false, finished: false }]) {
    test(`workflow ${workflow}: no text answer review in ${JSON.stringify(mode)} across all five stages`, () => {
      for (let stage = 1; stage <= 5; stage++) {
        const { nodes } = render(stage, workflow, mode);
        assert.equal(nodes.some(node => node.tag === "textarea"), false, `stage ${stage}: text answer field`);
        assert.equal(nodes.some(node => /回答回顾|查看完整回答|文字回答|旧文字回答/.test(node.textContent)), false);
        assert.ok(nodes.some(node => node.textContent === "← 上一环节"));
        assert.ok(nodes.some(node => node.className.includes("stage-next-button")));
      }
    });
  }
}

test("completing the introduction checkpoints audio and advances without saving text", async () => {
  const { nodes, requests } = render(1, 5, { finished: false });
  await nodes.find(node => node.className.includes("stage-next-button")).action();
  assert.deepEqual(requests, ["checkpoint", ["/interviews/7/complete-introduction", "POST"], "switch"]);
});


test("historical stage audio remains accessible without a text review panel", () => {
  for (let stage = 1; stage <= 5; stage++) {
    const { nodes } = render(stage, 3, { hasAudio: true });
    assert.ok(nodes.some(node => node.textContent === "▷ 回听录音"));
    assert.equal(nodes.some(node => node.tag === "textarea"), false);
  }
});
