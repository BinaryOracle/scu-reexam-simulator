import { el, button } from "./ui.js?v=20261114-ui-v17";
import { testCaseFormat } from "./test-case-formats.mjs?v=20261121-local-cases-v1";

/** Editable, per-user cases shared by practice and contests; empty old drafts refill from samples. */
export function createTestCaseEditor({ samples, key, storage = () => window.localStorage, platform, metadata }) {
  const casePanel = el("div", "", "editor-bottom-content coding-test-case-panel");
  let testCases;
  const defaultCases = (samples || []).slice(0, 50).map(sample => ({ input: sample.input || "", output: sample.output || "" }));
  try {
    const storedCases = JSON.parse(storage().getItem(key) || "null");
    testCases = Array.isArray(storedCases)
      ? storedCases.slice(0, 50).map(item => ({ input: typeof item?.input === "string" ? item.input.slice(0, 100000) : "", output: typeof item?.output === "string" ? item.output.slice(0, 100000) : "" }))
      : defaultCases;
    if (defaultCases.length && testCases.every(item => !item.input.trim() && !item.output.trim())) testCases = defaultCases;
  } catch { testCases = defaultCases; }
  if (!testCases.length) testCases = [{ input: "", output: "" }];
  let selectedCase = 0;
  const caseTabs = el("div", "", "coding-test-case-tabs");
  const caseFields = el("div", "", "coding-test-case-fields");
  const saveCases = () => { try { storage().setItem(key, JSON.stringify(testCases)); } catch { /* Keep edits in the current page if browser storage is unavailable. */ } };
  const renderCaseEditor = () => {
    selectedCase = Math.min(selectedCase, testCases.length - 1);
    caseTabs.replaceChildren();
    testCases.forEach((_, index) => {
      const tabItem = el("div", "", `coding-test-case-item${index === selectedCase ? " selected" : ""}`);
      const tab = button(`Case ${index + 1}`, () => { selectedCase = index; renderCaseEditor(); }, `coding-test-case-tab${index === selectedCase ? " selected" : ""}`);
      tab.setAttribute("aria-pressed", String(index === selectedCase)); tabItem.append(tab);
      if (testCases.length > 1) {
        const remove = button("×", () => {
          testCases.splice(index, 1);
          if (index < selectedCase) selectedCase--;
          else if (index === selectedCase) selectedCase = Math.max(0, index - 1);
          saveCases(); renderCaseEditor();
        }, "coding-test-case-remove");
        remove.title = `删除测试用例 ${index + 1}`; remove.setAttribute("aria-label", `删除测试用例 ${index + 1}`); tabItem.append(remove);
      }
      caseTabs.append(tabItem);
    });
    const addCase = button("+", () => { testCases.push({ input: "", output: "" }); selectedCase = testCases.length - 1; saveCases(); renderCaseEditor(); }, "coding-test-case-add");
    addCase.disabled = testCases.length >= 50;
    addCase.title = "添加测试用例"; addCase.setAttribute("aria-label", "添加测试用例"); caseTabs.append(addCase);
    const current = testCases[selectedCase];
    const inputField = el("textarea", current.input, "coding-test-case-value mono"); inputField.maxLength = 100000; inputField.setAttribute("aria-label", `测试用例 ${selectedCase + 1} 输入`); inputField.placeholder = caseFormat.input;
    const outputField = el("textarea", current.output, "coding-test-case-value mono"); outputField.maxLength = 100000; outputField.setAttribute("aria-label", `测试用例 ${selectedCase + 1} 期望输出`); outputField.placeholder = caseFormat.output;
    inputField.addEventListener("input", () => { current.input = inputField.value; saveCases(); });
    outputField.addEventListener("input", () => { current.output = outputField.value; saveCases(); });
    const inputGroup = el("label", "", "coding-test-case-group"); inputGroup.append(el("span", "输入", "coding-test-case-label"), inputField);
    const outputGroup = el("label", "", "coding-test-case-group"); outputGroup.append(el("span", "期望输出", "coding-test-case-label"), outputField);
    caseFields.replaceChildren(inputGroup, outputGroup);
  };
  const caseFormat = testCaseFormat(platform, metadata);
  const formatHelp = el("details", "", "muted coding-case-format");
  formatHelp.append(el("summary", `${caseFormat.label} · 格式说明`), el("p", caseFormat.hint));
  renderCaseEditor(); casePanel.append(formatHelp, caseTabs, caseFields);
  return { element: casePanel, read: () => testCases.map(item => ({ ...item })) };
}

/** Show each executed case with its input, expected output and actual output. */
export function renderRunResult(target, result) {
  const passed = result.passed_cases ?? 0; const total = result.total_cases ?? 0;
  target.replaceChildren(el("div", `通过 ${passed} / ${total}`, `coding-run-summary${result.status === "Accepted" ? " accepted" : " failed"}`));
  for (const [index, item] of (result.cases || []).entries()) {
    const row = el("details", "", "coding-run-case");
    row.append(el("summary", `Case ${index + 1} · ${item.status}`, item.status === "Accepted" ? "accepted" : "failed"));
    for (const [label, value] of [["输入", item.input], ["期望输出", item.expected_output], ["实际输出", item.actual_output]]) {
      const output = el("div", "", "coding-run-output"); output.append(el("span", label), el("pre", value || "（空）")); row.append(output);
    }
    target.append(row);
  }
  if (result.detail && !result.cases?.length) target.append(el("pre", result.detail, "submission-result-detail"));
}
