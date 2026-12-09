import assert from 'node:assert/strict';
import {readFile, readdir} from 'node:fs/promises';
import {SourceTextModule, createContext} from 'node:vm';
import test from 'node:test';

const staticRoot = new URL('../app/static/', import.meta.url);
const apiImport = source => source.match(/from\s+['"](\.\/api\.js[^'"]*)['"]/)[1];

async function sessionFixture(initialToken) {
  const requests = [], events = [];
  const context = createContext({
    sessionStorage: {getItem: () => initialToken},
    location: {pathname: '/admin'}, FormData, Event,
    window: {dispatchEvent: event => events.push(event.type)},
    fetch: async (url, options) => {
      requests.push({url, authorization: options.headers.Authorization});
      return new Response(JSON.stringify([]), {status: 200});
    },
  });
  const modules = new Map();
  async function load(specifier) {
    if (modules.has(specifier)) return modules.get(specifier);
    const source = await readFile(new URL(specifier, staticRoot), 'utf8');
    const module = new SourceTextModule(source, {context});
    modules.set(specifier, module);
    await module.link(() => {throw new Error('Unexpected API dependency');});
    await module.evaluate();
    return module;
  }
  const shellSource = await readFile(new URL('app.js', staticRoot), 'utf8');
  const formSource = await readFile(new URL('coding-form.mjs', staticRoot), 'utf8');
  const shell = await load(apiImport(shellSource));
  const form = await load(apiImport(formSource));
  return {shell: shell.namespace, form: form.namespace, requests, events};
}

test('question suggestions use the session established by login after the editor module loads', async () => {
  const f = await sessionFixture(null);
  f.shell.state.token = 'new-login-token';
  await f.form.api('/coding/import/leetcode/suggestions?q=tree');
  assert.equal(f.requests[0].authorization, 'Bearer new-login-token');
  assert.deepEqual(f.events, []);
});

test('question suggestions use the replacement session after signing in again', async () => {
  const f = await sessionFixture('expired-token');
  f.shell.state.token = 'replacement-token';
  await f.form.api('/coding/import/luogu/suggestions?q=P1000');
  assert.equal(f.requests[0].authorization, 'Bearer replacement-token');
  assert.strictEqual(f.form.state, f.shell.state);
});

test('application modules import one shared API module URL', async () => {
  const imports = new Map();
  for (const name of await readdir(staticRoot)) {
    if (!/\.(?:js|mjs)$/.test(name)) continue;
    const source = await readFile(new URL(name, staticRoot), 'utf8');
    for (const match of source.matchAll(/from\s+['"](\.\/api\.js[^'"]*)['"]/g)) {
      const files = imports.get(match[1]) || [];
      files.push(name); imports.set(match[1], files);
    }
  }
  assert.equal(imports.size, 1, JSON.stringify(Object.fromEntries(imports)));
});
