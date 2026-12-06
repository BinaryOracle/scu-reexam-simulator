import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
const source = await readFile(
  new URL("../app/static/admin-access.js", import.meta.url),
  "utf8",
);
const { adminAllowedViews, hasAdminPermission, FRONTEND_VIEW_ORDER } =
  await import(`data:text/javascript,${encodeURIComponent(source)}`);
test("backend grants filter navigation and preserve profile for zero grants", () => {
  assert.deepEqual(
    adminAllowedViews({ is_admin: true, admin_permissions: ["users"] }),
    ["users", "profile"],
  );
  assert.deepEqual(
    adminAllowedViews({ is_admin: true, admin_permissions: [] }),
    ["adminDenied", "profile"],
  );
  assert.equal(
    adminAllowedViews({
      is_admin: true,
      admin_permissions: ["users"],
    }).includes("administrators"),
    false,
  );
  assert.equal(
    adminAllowedViews({ is_admin: true, is_superadmin: true }).includes(
      "administrators",
    ),
    true,
  );
  assert.equal(
    hasAdminPermission(
      { is_admin: false, admin_permissions: ["courses"] },
      "courses",
    ),
    false,
  );
});
test("courses precede daily training and system settings is last backend module", () => {
  assert.deepEqual(FRONTEND_VIEW_ORDER.slice(0, 4), [
    "home",
    "trends",
    "live",
    "training",
  ]);
  const views = adminAllowedViews({ is_admin: true, is_superadmin: true });
  assert.equal(views.at(-2), "systemSettings");
});
test("ordinary user creation has no administrator selector or payload", async () => {
  const html = await readFile(
    new URL("../app/static/index.html", import.meta.url),
    "utf8",
  );
  const admin = await readFile(
    new URL("../app/static/admin.js", import.meta.url),
    "utf8",
  );
  assert.equal(html.includes("accountTypeAdmin"), false);
  assert.equal(html.includes("userRoleFilter"), false);
  assert.equal(admin.includes("is_admin: $("), false);
});

const vm = await import("node:vm");
const managementSource = (
  await readFile(
    new URL("../app/static/administrator-management.js", import.meta.url),
    "utf8",
  )
)
  .replace(/import\s[\s\S]*?from\s["'][^"']+["'];\n/g, "")
  .replace(/\bexport /g, "");
function managementFixture(save = async () => ({ id: 2 })) {
  class Element {
    constructor(tag, text = "", className = "") {
      Object.assign(this, {
        tag,
        textContent: text,
        className,
        children: [],
        listeners: {},
        dataset: {},
        value: "",
        checked: false,
        disabled: false,
        hidden: false,
      });
    }
    append(...nodes) {
      for (const node of nodes) {
        node.parent = this;
        this.children.push(node);
      }
    }
    replaceChildren(...nodes) {
      this.children = [];
      this.append(...nodes);
    }
    setAttribute(name, value) {
      this[name] = value;
    }
    addEventListener(name, fn) {
      (this.listeners[name] ||= []).push(fn);
    }
    async fire(name) {
      for (const fn of this.listeners[name] || [])
        await fn({ preventDefault() {} });
    }
    showModal() {
      this.open = true;
    }
    close() {
      this.open = false;
      void this.fire("close");
    }
    remove() {
      if (this.parent)
        this.parent.children = this.parent.children.filter(
          (node) => node !== this,
        );
    }
    focus() {}
    all() {
      return this.children.flatMap((child) => [child, ...child.all()]);
    }
  }
  const body = new Element("body");
  const root = new Element("section");
  root.id = "administrators";
  body.append(root);
  const calls = [];
  const notices = [];
  const el = (...args) => new Element(...args);
  const state = { user: { id: 1, is_admin: true, is_superadmin: true } };
  const context = vm.createContext({
    document: { body, addEventListener() {} },
    window: { dispatchEvent() {} },
    Event: class {},
    CustomEvent: class {},
    state,
    el,
    $: (id) => [root, ...body.all()].find((node) => node.id === id),
    button: (text, action, classes) =>
      Object.assign(el("button", text, classes), { action }),
    notify: (...args) => notices.push(args),
    confirmAction: async () => true,
    setTimeout: () => 0,
    api: async (path, options) => {
      calls.push({ path, options });
      if (options) return save(path, options);
      if (path.endsWith("/modules"))
        return [
          { id: "users", label: "用户管理", group: "用户与运营" },
          { id: "courses", label: "课程", group: "内容与教学" },
        ];
      return [
        {
          id: 1,
          username: "root",
          is_superadmin: true,
          is_active: true,
          admin_permissions: ["users", "courses"],
        },
      ];
    },
  });
  vm.runInContext(managementSource, context);
  context.setupAdministratorManagement();
  body.all().find((node) => node.id === "administratorStatus").value = "all";
  return {
    context,
    body,
    root,
    calls,
    notices,
    find: (text) => body.all().find((node) => node.textContent === text),
  };
}
test("new administrator saves explicit zero grants and editor failure preserves inputs", async () => {
  let fail = true;
  const fixture = managementFixture(async () => {
    if (fail) throw new Error("账号名称已存在");
    return { id: 2 };
  });
  await fixture.context.refreshAdministrators();
  fixture.find("新增管理员").action();
  const form = fixture.body.all().find((node) => node.tag === "form");
  const inputs = form.all().filter((node) => node.tag === "input");
  inputs[0].value = "operator";
  inputs[2].value = "secret123";
  await form.fire("submit");
  assert.equal(inputs[0].value, "operator");
  assert.equal(fixture.find("账号名称已存在").hidden, false);
  fail = false;
  await form.fire("submit");
  const request = fixture.calls
    .filter((call) => call.options?.method === "POST")
    .at(-1);
  assert.deepEqual(JSON.parse(request.options.body).admin_permissions, []);
  assert.equal(inputs[2].value, "");
});
test("permission select-all and clear track the saved modules; root editor protects grants", async () => {
  const fixture = managementFixture();
  await fixture.context.refreshAdministrators();
  fixture.find("新增管理员").action();
  await fixture.find("全选").action();
  assert.ok(fixture.find("已选 2 / 2 个模块"));
  await fixture.find("清空").action();
  assert.ok(fixture.find("已选 0 / 2 个模块"));
  fixture.context.clearAdministrators();
  await fixture.context.refreshAdministrators();
  fixture.find("编辑账号与权限").action();
  const form = fixture.body.all().find((node) => node.tag === "form");
  assert.equal(
    form
      .all()
      .filter((node) => node.tag === "input" && node.type === "checkbox")
      .length,
    1,
  );
  assert.equal(
    form.all().find((node) => node.type === "checkbox").disabled,
    true,
  );
  await form.fire("submit");
  const payload = JSON.parse(
    fixture.calls.find((call) => call.options?.method === "PATCH").options.body,
  );
  assert.equal("admin_permissions" in payload, false);
});

test("administrator forms preserve backend username and password limits and order teaching before operations", async () => {
  const fixture = managementFixture();
  await fixture.context.refreshAdministrators();
  fixture.find("新增管理员").action();
  let form = fixture.body.all().find((node) => node.tag === "form");
  let inputs = form.all().filter((node) => node.tag === "input");
  assert.equal(inputs[0].maxLength, 200);
  assert.equal(inputs[2].minLength, 1);
  assert.equal(inputs[2].maxLength, 4096);
  assert.deepEqual(
    form
      .all()
      .filter((node) => node.tag === "legend")
      .map((node) => node.textContent),
    ["内容与教学", "用户与运营"],
  );
  inputs[0].value = "管".repeat(200);
  inputs[2].value = "x";
  await form.fire("submit");
  const created = JSON.parse(
    fixture.calls.find((call) => call.options?.method === "POST").options.body,
  );
  assert.equal(created.username.length, 200);
  assert.equal(created.password, "x");
  fixture.find("重置密码").action();
  form = fixture.body.all().find((node) => node.tag === "form");
  inputs = form.all().filter((node) => node.tag === "input");
  assert.ok(
    inputs.every((input) => input.minLength === 1 && input.maxLength === 4096),
  );
  inputs.forEach((input) => (input.value = "z"));
  await form.fire("submit");
  const reset = fixture.calls.find((call) => call.path.endsWith("/password"));
  assert.equal(JSON.parse(reset.options.body).password, "z");
});

test("revoking course management on the learner site closes its editor and returns to learner courses once", async () => {
  const { revokedAdminPermissions } = await import(
    `data:text/javascript,${encodeURIComponent(source)}`
  );
  const app = await readFile(
    new URL("../app/static/app.js", import.meta.url),
    "utf8",
  );
  const start = app.indexOf('window.addEventListener("access-denied",');
  const end = app.indexOf("configureShell();", start);
  let listener;
  const actions = [];
  const state = {
    adminMode: false,
    user: {
      is_admin: true,
      admin_permissions: ["courses"],
      can_training: true,
    },
  };
  const context = vm.createContext({
    state,
    currentView: "live",
    updatingAccess: false,
    revokedAdminPermissions,
    adminAllowedViews,
    allowedViews: () => ["live", "profile"],
    api: async () => ({ ...state.user, admin_permissions: [] }),
    configureAccess: () => actions.push("navigation"),
    document: {
      querySelectorAll: () => [{ close: () => actions.push("close-editor") }],
    },
    window: { addEventListener: (name, fn) => (listener = fn) },
    clearLive: () => actions.push("clear-courses"),
    writeAppRoute: (view, options) => actions.push([view, options.replace]),
    refreshLive: async () => {
      actions.push("learner-courses");
      await listener();
    },
    notify: (message) => actions.push(message),
  });
  vm.runInContext(app.slice(start, end), context);
  await listener();
  assert.ok(actions.includes("close-editor"));
  assert.ok(actions.includes("clear-courses"));
  assert.ok(
    actions.some(
      (action) => Array.isArray(action) && action[0] === "live" && action[1],
    ),
  );
  assert.equal(
    actions.filter((action) => action === "learner-courses").length,
    1,
  );
  assert.equal(state.user.can_training, true);
  assert.equal(context.updatingAccess, false);
});
