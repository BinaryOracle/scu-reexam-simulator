import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../app/static/interview.js", import.meta.url), "utf8");

test("PPT self-introduction transcript is omitted from interview review", () => {
  assert.match(source, /if \(compactTranscript && reviewing\) \{\s*if \(!isIntro\) reviewContainer\.append\(/);
  assert.match(source, /else if \(!compactTranscript && !isIntro\) panel\.append\(content\)/);
  assert.match(source, /回答回顾 · \$\{stageName\(answer, item\)\}/);
});
