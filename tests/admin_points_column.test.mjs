import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../app/static/admin.js", import.meta.url), "utf8");

test("user list edits ordinary-user points and excludes administrators", () => {
  assert.match(source, /accountCell\("积分", "account-points-cell"\)/);
  assert.match(source, /accounts = refreshed.filter\(user => !user.is_admin\)/);
  assert.match(source, /body: JSON\.stringify\(\{ points: Number\(input\.value\) \}\)/);
  assert.match(source, /user\.points = Number\(input\.value\)/);
  assert.doesNotMatch(source, /accountCell\("面试次数"/);
});
