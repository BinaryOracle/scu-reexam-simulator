import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import vm from 'node:vm';

const sources = Object.fromEntries(await Promise.all(['training', 'coding'].map(async name => [name,
  (await readFile(new URL(`../app/static/${name}.js`, import.meta.url), 'utf8'))
    .replace(/^import .*;\n/gm, '').replace(/^export /gm, ''),
])));

// Exercise the view handlers, filter controls and outgoing requests without a server.
function fixture(name) {
  class Element {
    constructor(tag, text = '', className = '') {
      Object.assign(this, { tag, textContent: String(text), className, children: [], attributes: {}, dataset: {}, style: {}, value: '', hidden: false });
      this.listeners = {};
      this.classList = {
        contains: value => this.className.split(' ').includes(value),
        toggle: (value, active) => {
          const values = new Set(this.className.split(' ').filter(Boolean));
          if (active ?? !values.has(value)) values.add(value); else values.delete(value);
          this.className = [...values].join(' ');
        },
      };
      this.classList.add = value => this.classList.toggle(value, true);
    }
    get isConnected() { return this === root || Boolean(this.parent?.isConnected); }
    append(...nodes) { for (const node of nodes) { node.parent = this; this.children.push(node); } }
    replaceChildren(...nodes) { for (const node of this.children) node.parent = null; this.children = []; this.append(...nodes); }
    setAttribute(key, value) { this.attributes[key] = String(value); }
    removeAttribute(key) { delete this.attributes[key]; }
    addEventListener(type, handler) { this.listeners[type] = handler; }
    reportValidity() { return true; }
    scrollIntoView() {}
  }
  const el = (...args) => new Element(...args);
  const root = el('section');
  const content = el('div'); content.id = `${name}Content`; root.append(content);
  const descendants = node => [node, ...node.children.flatMap(descendants)];
  const nodes = () => descendants(root);
  const calls = [];
  const context = vm.createContext({
    URLSearchParams,
    state: { user: { id: 1 }, token: 'test' },
    api: async (path, options) => { calls.push({ path, options }); if (path === '/training/sessions') return { id: 1, cards: [], status: 'completed', completed: true };
      return { items: [], page: 1, page_size: 20, total: 0, pages: 0 }; },
    $: id => id === name ? root : nodes().find(node => node.id === id),
    el,
    button: (text, action, classes) => Object.assign(el('button', text, classes), { action }),
    badge: text => el('span', text), emptyState: text => el('p', text),
    clearLearningMedia() {}, renderPagination() {}, createCodeDrafts: () => ({}),
    filterCodingQuestions: items => items,
    window: { addEventListener() {} },
    selectField: (label, options, value) => {
      const wrap = el('label', label), input = el('select'); input.value = value;
      input.setAttribute('aria-label', label); wrap.append(input); return { wrap, input };
    },
  });
  vm.runInContext(sources[name], context);
  if (name === 'training') {
    context.data = { can_training: true, sections: [{ id: 'interview', name: '面试篇' }],
      collections: ['data', 'os'].map((id, i) => ({ id, section_id: 'interview', name: ['数据结构', '操作系统'][i], count: 2, favorites: 0 })),
      completed: 0, goal: 5, recent_days: [], rewards: [], mastery: {}, max_round_questions: 100, default_round_size: 2 };
    vm.runInContext('homeData = data; render();', context);
  } else {
    context.data = { can_coding: true, progress: { solved: 0, total: 4 }, daily: {},
      stages: [1, 2].map(id => ({ id, title: `阶段${id}`, description: '', total: 2, solved: 0 })) };
    vm.runInContext('home = data; renderHome();', context);
  }
  return {
    calls,
    cards: () => nodes().filter(node => node.classList.contains(name === 'training' ? 'learning-category' : 'coding-stage')),
    picker: () => nodes().find(node => node.attributes['aria-label'] === (name === 'training' ? '题目集合' : '所属阶段')),
    async click(index) { await this.cards()[index].action(); },
    async begin() { await nodes().find(node => node.textContent === '开始训练 →').action(); },
  };
}

for (const name of ['training', 'coding']) {
  test(`${name}: clicking a selected card clears its highlight and restores all categories`, async () => {
    const f = fixture(name);
    await f.click(0);
    assert.equal(f.cards()[0].attributes['aria-pressed'], 'true');
    await f.click(0);
    assert.ok(f.cards().every(card => card.attributes['aria-pressed'] === 'false'));
    assert.ok(f.cards().every(card => !card.classList.contains('selected')));
    assert.equal(f.picker().value, '');
    if (name === 'training') {
      await f.begin();
      assert.equal(JSON.parse(f.calls.at(-1).options.body).collection_id, '');
    } else {
      assert.equal(new URLSearchParams(f.calls.at(-1).path.split('?')[1]).has('stage_id'), false);
    }
  });

  test(`${name}: selecting another card replaces the previous selection and submits the new filter`, async () => {
    const f = fixture(name);
    await f.click(0); await f.click(1);
    assert.deepEqual(f.cards().map(card => card.attributes['aria-pressed']), ['false', 'true']);
    assert.equal(f.cards()[0].classList.contains('selected'), false);
    assert.equal(f.cards()[1].classList.contains('selected'), true);
    assert.equal(f.picker().value, name === 'training' ? 'os' : '2');
    if (name === 'training') {
      await f.begin();
      assert.equal(JSON.parse(f.calls.at(-1).options.body).collection_id, 'os');
    } else {
      assert.equal(new URLSearchParams(f.calls.at(-1).path.split('?')[1]).get('stage_id'), '2');
    }
  });

  test(`${name}: a selection made in the dropdown can also be cleared by clicking its card`, async () => {
    const f = fixture(name);
    const picker = f.picker(); picker.value = name === 'training' ? 'data' : '1';
    await picker.listeners.change();
    assert.equal(f.cards()[0].attributes['aria-pressed'], 'true');
    await f.click(0);
    assert.equal(f.cards()[0].attributes['aria-pressed'], 'false');
    assert.equal(f.picker().value, '');
  });
}
