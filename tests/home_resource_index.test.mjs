import assert from 'node:assert/strict';
import test from 'node:test';
import { mountHomeResourceIndex } from '../app/static/home-resource-index.js';

class Target {
  listeners = new Map();
  addEventListener(type, fn) { const set = this.listeners.get(type) || new Set(); set.add(fn); this.listeners.set(type, set); }
  removeEventListener(type, fn) { this.listeners.get(type)?.delete(fn); }
  fire(type, event = {}) { for (const fn of this.listeners.get(type) || []) fn(event); }
}
class Element extends Target {
  constructor(doc, tag) { super(); this.ownerDocument = doc; this.tagName = tag; this.children = []; this.attrs = new Map(); this.hidden = false; this.isConnected = true; this.top = 0; this.textContent = ''; }
  append(...nodes) { for (const node of nodes) { node.parentElement = this; this.children.push(node); } }
  setAttribute(key, value) { this.attrs.set(key, value); }
  getAttribute(key) { return this.attrs.get(key); }
  removeAttribute(key) { this.attrs.delete(key); }
  contains(node) { return node === this || this.children.some(child => child.contains(node)); }
  closest() { return this.hidden ? this : this.parentElement?.closest() || null; }
  querySelector(tag) { return this.children.find(node => node.tagName === tag) || null; }
  getBoundingClientRect() { return { top: this.top }; }
  focus() { this.ownerDocument.activeElement = this; }
  scrollIntoView(options) { this.scrolled = options; }
  remove() { this.parentElement.children = this.parentElement.children.filter(node => node !== this); this.isConnected = false; }
}
function fixture(blocks = [
  { id: 'first', title: '准备路线', enabled: true, items: [{ enabled: true }, { enabled: false }] },
  { id: 'hidden', title: '隐藏分组', enabled: false, items: [] },
  { id: 'second', title: '<基础与 AI>', enabled: true, items: [{ enabled: true }, { enabled: true }] },
]) {
  const doc = new Target(), win = new Target(), frames = new Map(); let sequence = 0, reduced = false;
  doc.createElement = tag => new Element(doc, tag);
  doc.defaultView = win; doc.documentElement = { scrollHeight: 2400 }; doc.activeElement = null;
  Object.assign(win, { innerHeight: 800, scrollY: 0,
    matchMedia: () => ({ matches: reduced }),
    requestAnimationFrame(fn) { const id = ++sequence; frames.set(id, fn); return id; },
    cancelAnimationFrame(id) { frames.delete(id); },
  });
  let observer;
  win.MutationObserver = class {
    constructor(fn) { this.callback = fn; this.disconnected = false; this.targets = new Map(); observer = this; }
    observe(target, options) { this.targets.set(target, options); }
    disconnect() { this.disconnected = true; }
  };
  const app = doc.createElement('main'), root = doc.createElement('section'); app.append(root);
  const sections = blocks.filter(block => block.enabled).map((_, i) => {
    const section = doc.createElement('section'), heading = doc.createElement('h2');
    heading.top = 300 + i * 700; section.append(heading); root.append(section); return section;
  });
  const dispose = mountHomeResourceIndex(root, blocks, sections);
  const host = root.children.find(node => node.className === 'home-resource-index');
  const toggle = host?.children[1], panel = host?.children[0], list = panel?.children[1];
  return { doc, win, root, app, host, toggle, panel, list, sections, frames, dispose,
    observer: () => observer, reduceMotion() { reduced = true; },
    flush() { const pending = [...frames.values()]; frames.clear(); pending.forEach(fn => fn()); },
    click(node) { node.fire('click'); },
  };
}

test('directory is collapsed and follows visible group order and resource counts', () => {
  const f = fixture();
  assert.equal(f.panel.hidden, true);
  assert.equal(f.toggle.getAttribute('aria-expanded'), 'false');
  assert.equal(f.list.children.length, 2);
  assert.deepEqual(f.list.children.map(item => item.children[1].textContent), ['准备路线', '<基础与 AI>']);
  assert.deepEqual(f.list.children.map(item => item.children[2].textContent), ['1', '2']);
  assert.equal(f.list.children[0].getAttribute('aria-current'), 'location');
});

test('open, jump and Escape preserve keyboard focus and reduced motion preference', () => {
  const f = fixture(); f.reduceMotion(); f.click(f.toggle);
  assert.equal(f.panel.hidden, false);
  assert.equal(f.doc.activeElement, f.list.children[0]);
  f.click(f.list.children[1]);
  assert.equal(f.panel.hidden, true);
  assert.equal(f.doc.activeElement, f.sections[1].children[0]);
  assert.equal(f.sections[1].children[0].scrolled.behavior, 'instant');
  f.click(f.toggle);
  let prevented = false;
  f.doc.fire('keydown', { key: 'Escape', preventDefault() { prevented = true; } });
  assert.equal(prevented, true);
  assert.equal(f.doc.activeElement, f.toggle);
  assert.equal(f.panel.hidden, true);
});

test('clicking outside and tabbing away close the panel without stealing focus', () => {
  const f = fixture(); f.click(f.toggle);
  f.doc.fire('pointerdown', { target: f.root });
  assert.equal(f.panel.hidden, true);
  f.click(f.toggle);
  f.host.fire('focusout', { relatedTarget: f.root });
  assert.equal(f.panel.hidden, true);
});

test('scroll tracking is coalesced and marks the section at the top or end of page', () => {
  const f = fixture();
  f.sections[1].children[0].top = 60;
  f.win.fire('scroll'); f.win.fire('scroll');
  assert.equal(f.frames.size, 1); f.flush();
  assert.equal(f.list.children[1].getAttribute('aria-current'), 'location');
  assert.equal(f.list.children[0].getAttribute('aria-current'), undefined);
  f.sections[1].children[0].top = 350; f.win.scrollY = 1600;
  f.win.fire('resize'); f.flush();
  assert.equal(f.list.children[1].getAttribute('aria-current'), 'location');
});

test('disposal cancels pending frames and removes listeners and controls exactly once', () => {
  const f = fixture(); f.win.fire('scroll'); f.dispose(); f.dispose();
  assert.equal(f.frames.size, 0);
  assert.equal(f.host.isConnected, false);
  assert.equal(f.win.listeners.get('scroll').size, 0);
  assert.equal(f.doc.listeners.get('keydown').size, 0);
  assert.equal(f.observer().disconnected, true);
});

test('hiding home or the workspace releases the directory and a later mount is independent', () => {
  const f = fixture();
  assert.equal(f.observer().targets.get(f.root).attributes, true);
  assert.equal(f.observer().targets.get(f.root).childList, true);
  assert.equal(f.observer().targets.get(f.app).attributes, true);
  f.app.hidden = true; f.observer().callback();
  assert.equal(f.host.isConnected, false);
  assert.equal(f.win.listeners.get('scroll').size, 0);
  f.app.hidden = false;
  const g = fixture(); assert.equal(g.panel.hidden, true); g.dispose();
});

test('a single group or an already hidden home needs no directory or observers', () => {
  const f = fixture([{ id: 'only', enabled: true, title: '唯一分组', items: [] }]);
  assert.equal(f.host, undefined); assert.equal(f.observer(), undefined); f.dispose();
  const g = fixture(); g.dispose(); g.root.hidden = true;
  mountHomeResourceIndex(g.root, [{ enabled: true }, { enabled: true }], g.sections)();
  assert.equal(g.root.children.some(node => node.className === 'home-resource-index'), false);
});
