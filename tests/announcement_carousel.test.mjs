import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import test from "node:test";

const source = readFileSync(new URL("../app/static/home.js", import.meta.url), "utf8");
const styles = readFileSync(new URL("../app/static/style.css", import.meta.url), "utf8");
const render = source.slice(source.indexOf("function renderNotices(root)"), source.indexOf("function navigate(view"));

class Node {
  constructor(tag, text = "", className = "") {
    Object.assign(this, { tag, textContent: text, className, childNodes: [], attributes: {}, style: {} });
    this.classList = {
      add: name => { if (!this.className.split(" ").includes(name)) this.className += ` ${name}`; },
      remove: name => { this.className = this.className.split(" ").filter(value => value !== name).join(" "); },
    };
    this.offsetWidth = 100;
  }
  get isConnected() { return true; }
  querySelector(selector) { return this.childNodes.find(node => node.className === selector.slice(1)) || null; }
  append(...nodes) { this.childNodes.push(...nodes); }
  setAttribute(name, value) { this.attributes[name] = value; }
}

function renderAnnouncements(notices) {
  const intervals = [];
  const clearedIntervals = [];
  const context = {
    notices,
    announcementIndex: 0,
    announcementTimer: null,
    announcementsUnavailable: false,
    setInterval: (callback, delay) => { intervals.push({ callback, delay }); return intervals.length; },
    clearInterval: id => clearedIntervals.push(id),
    el: (...args) => new Node(...args),
    button: (text, action, className) => Object.assign(new Node("button", text, className), { action }),
    openAnnouncement() {},
    openAnnouncementList() { context.listOpened = true; },
    refreshHome() {},
  };
  vm.createContext(context);
  vm.runInContext(render, context);
  const root = new Node("main");
  context.renderNotices(root);
  return { band: root.childNodes[0], intervals, clearedIntervals, context };
}

test("a single announcement remains readable and periodically rolls into view", () => {
  const { band, intervals } = renderAnnouncements([{ title: "平台功能与奖励规则说明" }]);
  const viewport = band.childNodes[1];
  assert.equal(viewport.childNodes[0].textContent, "平台功能与奖励规则说明");
  assert.equal(band.childNodes.length, 2);
  assert.equal(intervals.length, 1);
  assert.equal(intervals[0].delay, 5000);
  intervals[0].callback();
  assert.match(viewport.childNodes[0].className, /is-rolling/);
  assert.match(styles, /\.home-announcement-title\.is-rolling\s*\{\s*animation:\s*home-announcement-roll-in/);
  assert.equal(viewport.attributes["aria-live"], "polite");
});

test("multiple announcements roll automatically and the label opens the full list", () => {
  const { band, intervals, context } = renderAnnouncements([{ title: "第一条公告" }, { title: "第二条公告" }]);
  const viewport = band.childNodes[1];
  const controls = band.childNodes[2];
  assert.equal(viewport.childNodes[0].textContent, "第一条公告");
  assert.equal(controls.childNodes[0].textContent, "1 / 2");
  assert.equal(controls.childNodes.length, 1);
  band.childNodes[0].action();
  assert.equal(context.listOpened, true);
  assert.equal(intervals.length, 1);
  assert.equal(intervals[0].delay, 5000);
  intervals[0].callback();
  assert.equal(viewport.childNodes[0].textContent, "第二条公告");
  assert.equal(controls.childNodes[0].textContent, "2 / 2");
  assert.match(viewport.childNodes[0].className, /is-rolling/);
});
