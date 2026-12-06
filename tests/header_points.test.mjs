import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../app/static/header-points.js", import.meta.url), "utf8")
  .replace(/^import[^\n]*\r?\n/gm, "")
  .replace(/export /g, "");

function harness(api = async () => ({ points: 60 })) {
  const state = { token: "first-session", user: { id: 1, points: 25 } };
  const nodes = { headerPoints: { hidden: true }, headerPointsValue: { textContent: "—" } };
  const actions = vm.runInNewContext(`${source}\n({ renderHeaderPoints, refreshHeaderPoints });`, {
    state, api, document: { getElementById: id => nodes[id] },
  });
  return { state, nodes, ...actions };
}

function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
}

test("balance renders actual points, including zero, and clears after logout", () => {
  const app = harness();
  app.state.user.points = 12000;
  app.renderHeaderPoints();
  assert.equal(app.nodes.headerPoints.hidden, false);
  assert.equal(app.nodes.headerPointsValue.textContent, "12,000");
  app.state.user.points = 0;
  app.renderHeaderPoints();
  assert.equal(app.nodes.headerPointsValue.textContent, "0");
  app.state.user.points = undefined;
  app.renderHeaderPoints();
  assert.equal(app.nodes.headerPointsValue.textContent, "—");
  app.state.token = null;
  app.renderHeaderPoints();
  assert.equal(app.nodes.headerPoints.hidden, true);
  assert.equal(app.nodes.headerPointsValue.textContent, "—");
});

test("refresh replaces the balance with server data instead of adding a reward", async () => {
  const app = harness(async path => {
    assert.equal(path, "/me");
    return { id: 1, points: 7 };
  });
  await app.refreshHeaderPoints();
  assert.equal(app.state.user.points, 7);
  assert.equal(app.nodes.headerPointsValue.textContent, "7");
});

test("out-of-order responses cannot overwrite a newer balance", async () => {
  const first = deferred(), second = deferred();
  const queue = [first.promise, second.promise];
  const app = harness(() => queue.shift());
  const older = app.refreshHeaderPoints();
  const newer = app.refreshHeaderPoints();
  second.resolve({ points: 90 });
  await newer;
  first.resolve({ points: 30 });
  await older;
  assert.equal(app.state.user.points, 90);
  assert.equal(app.nodes.headerPointsValue.textContent, "90");
});

test("a late response cannot overwrite points already refreshed by the profile", async () => {
  const pending = deferred();
  const app = harness(() => pending.promise);
  const refresh = app.refreshHeaderPoints();
  app.state.user.points = 12;
  app.renderHeaderPoints();
  pending.resolve({ points: 25 });
  await refresh;
  assert.equal(app.nodes.headerPointsValue.textContent, "12");
  assert.equal(app.state.user.points, 12);
});

test("late responses from another session or account are discarded", async () => {
  for (const changeAccount of [false, true]) {
    const pending = deferred();
    const app = harness(() => pending.promise);
    const refresh = app.refreshHeaderPoints();
    if (changeAccount) app.state.user = { id: 2, points: 80 };
    else app.state.token = "second-session";
    pending.resolve({ points: 999 });
    await refresh;
    assert.equal(app.state.user.points, changeAccount ? 80 : 25);
    assert.equal(app.nodes.headerPointsValue.textContent, "—");
  }
});

test("network failures preserve the last known balance and anonymous sessions do not fetch", async () => {
  let requests = 0;
  const app = harness(async () => { requests++; throw new Error("offline"); });
  app.renderHeaderPoints();
  await app.refreshHeaderPoints();
  assert.equal(app.nodes.headerPointsValue.textContent, "25");
  app.state.token = null;
  app.state.user = null;
  await app.refreshHeaderPoints();
  assert.equal(requests, 1);
});
