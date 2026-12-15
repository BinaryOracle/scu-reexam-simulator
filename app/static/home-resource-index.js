const directoryPositions = new Map();

/** Drag only the trigger or heading; keep the trigger and open list within the viewport. */
function bindDirectoryPosition(host, panel, toggle, header, scope) {
  const win = host.ownerDocument.defaultView, doc = host.ownerDocument;
  let position = directoryPositions.get(scope), drag = null, suppressClick = false;
  const margin = 12, gap = 10;
  function place() {
    const rect = host.getBoundingClientRect();
    const width = rect.width, height = rect.height;
    const preferred = position || { x: rect.left, y: rect.top };
    const x = Math.max(margin, Math.min(preferred.x, win.innerWidth - width - margin));
    const y = Math.max(margin, Math.min(preferred.y, win.innerHeight - height - margin));
    host.style.left = `${x}px`; host.style.top = `${y}px`;
    host.style.right = 'auto'; host.style.bottom = 'auto';
    if (position) position = { x, y };
    if (panel.hidden) return;
    const above = y - margin - gap, below = win.innerHeight - y - height - margin - gap;
    const upward = above >= Math.min(300, win.innerHeight * .6) || above >= below;
    panel.style.maxHeight = `${Math.max(0, Math.min(win.innerHeight * .6, upward ? above : below))}px`;
    const panelWidth = panel.getBoundingClientRect().width;
    const panelLeft = Math.max(margin, Math.min(x + width - panelWidth, win.innerWidth - panelWidth - margin));
    panel.style.left = `${panelLeft - x}px`; panel.style.right = 'auto';
    panel.style.bottom = upward ? `${height + gap}px` : 'auto';
    panel.style.top = upward ? 'auto' : `${height + gap}px`;
  }
  function start(event) {
    if (drag || !event.isPrimary || event.button !== 0) return;
    suppressClick = false;
    if (event.currentTarget === header) event.preventDefault();
    const rect = host.getBoundingClientRect();
    drag = { id: event.pointerId, handle: event.currentTarget, x: event.clientX, y: event.clientY,
      origin: { x: rect.left, y: rect.top }, previous: position, moved: false };
    drag.handle.setPointerCapture(event.pointerId);
  }
  function move(event) {
    if (!drag || event.pointerId !== drag.id) return;
    const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 5) return;
    drag.moved = true; event.preventDefault();
    host.setAttribute('data-dragging', 'true');
    position = { x: drag.origin.x + dx, y: drag.origin.y + dy }; place();
  }
  function finish(cancel = false) {
    if (!drag) return;
    const ended = drag; drag = null;
    suppressClick = ended.moved && !cancel;
    if (cancel) { position = ended.previous || ended.origin; place(); position = ended.previous; }
    else if (ended.moved) directoryPositions.set(scope, position);
    host.removeAttribute('data-dragging');
    if (ended.handle.hasPointerCapture(ended.id)) ended.handle.releasePointerCapture(ended.id);
  }
  const end = event => { if (event.pointerId === drag?.id) finish(event.type !== 'pointerup'); };
  const lost = event => { if (event.pointerId === drag?.id) finish(true); };
  const key = event => { if (event.key === 'Escape' && drag) { event.preventDefault(); finish(true); } };
  const click = event => {
    if (suppressClick && event.detail !== 0) { suppressClick = false; event.preventDefault(); event.stopPropagation(); }
  };
  const resize = () => { finish(true); place(); if (position) directoryPositions.set(scope, position); };
  for (const handle of [toggle, header]) {
    handle.addEventListener('pointerdown', start);
    handle.addEventListener('lostpointercapture', lost);
  }
  host.addEventListener('click', click, true);
  doc.addEventListener('pointermove', move, { passive: false });
  doc.addEventListener('pointerup', end); doc.addEventListener('pointercancel', end);
  doc.addEventListener('keydown', key); win.addEventListener('resize', resize);
  place();
  return { place, dispose() {
    finish(true);
    for (const handle of [toggle, header]) {
      handle.removeEventListener('pointerdown', start); handle.removeEventListener('lostpointercapture', lost);
    }
    host.removeEventListener('click', click, true);
    doc.removeEventListener('pointermove', move); doc.removeEventListener('pointerup', end);
    doc.removeEventListener('pointercancel', end); doc.removeEventListener('keydown', key);
    win.removeEventListener('resize', resize);
  } };
}

/** Section directory for home and its editor; the disposer releases controls and tracking. */
export function mountHomeResourceIndex(root, blocks, sections, { includeHidden = false, scope = 'home' } = {}) {
  const visible = includeHidden ? blocks : blocks.filter(block => block.enabled);
  if (visible.length < (includeHidden ? 1 : 2) || !root.isConnected || root.closest('[hidden]')) return () => {};
  const doc = root.ownerDocument, win = doc.defaultView;
  const node = (tag, text = '', className = '') => {
    const element = doc.createElement(tag);
    element.textContent = text;
    element.className = className;
    return element;
  };
  const host = node('aside', '', 'home-resource-index');
  const panel = node('nav', '', 'home-resource-index-panel');
  panel.id = `${scope}ResourceDirectory`; panel.hidden = true;
  panel.setAttribute('aria-label', includeHidden ? '首页编排资源目录' : '备考资源目录');
  const header = node('div', '', 'home-resource-index-heading');
  header.title = '拖动标题栏移动位置';
  header.append(node('strong', '⠿ 资源目录'), node('span', `${visible.length} 个分组`));
  const list = node('div', '', 'home-resource-index-list');
  panel.append(header, list);
  const toggle = node('button', '', 'home-resource-index-toggle');
  toggle.type = 'button';
  toggle.title = '点击展开资源目录，拖动可移动位置';
  toggle.setAttribute('aria-controls', panel.id);
  toggle.setAttribute('aria-expanded', 'false');
  const icon = node('span', '☷', 'home-resource-index-icon');
  icon.setAttribute('aria-hidden', 'true');
  toggle.append(icon, node('span', '资源目录'));
  host.append(panel, toggle);

  let active = 0, frame = null, disposed = false;
  const entries = visible.map((block, index) => {
    const heading = sections[index].querySelector('h2');
    heading.id = `${scope}-resource-${block.id}`;
    heading.tabIndex = -1;
    const control = node('button', '', 'home-resource-index-item');
    control.type = 'button';
    control.setAttribute('aria-controls', heading.id);
    const count = includeHidden ? block.items.length : block.items.filter(item => item.enabled).length;
    if (!block.enabled) control.setAttribute('data-hidden', 'true');
    const title = block.title + (includeHidden && !block.enabled ? ' · 已隐藏' : '');
    control.setAttribute('aria-label', `${title}，${count} 项资源`);
    const number = node('span', String(index + 1).padStart(2, '0'), 'home-resource-index-number');
    number.setAttribute('aria-hidden', 'true');
    control.append(number, node('span', title, 'home-resource-index-title'), node('span', String(count), 'home-resource-index-count'));
    control.addEventListener('click', () => {
      setOpen(false);
      heading.focus({ preventScroll: true });
      heading.scrollIntoView({ block: 'start', behavior: win.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
    });
    list.append(control);
    return { control, heading };
  });

  function setOpen(open) {
    panel.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    if (open) {
      positioning.place();
      entries[active].control.focus({ preventScroll: true });
      entries[active].control.scrollIntoView({ block: 'nearest', behavior: 'instant' });
    }
  }
  function updateActive() {
    frame = null;
    let next = 0;
    entries.forEach(({ heading }, index) => {
      if (heading.getBoundingClientRect().top <= 120) next = index;
    });
    if (win.scrollY > 0 && win.scrollY + win.innerHeight >= doc.documentElement.scrollHeight - 2) next = entries.length - 1;
    active = next;
    entries.forEach(({ control }, index) => {
      if (index === active) control.setAttribute('aria-current', 'location');
      else control.removeAttribute('aria-current');
    });
  }
  function scheduleUpdate() {
    if (frame === null) frame = win.requestAnimationFrame(updateActive);
  }
  const onToggle = () => setOpen(panel.hidden);
  const onOutside = event => { if (!host.contains(event.target)) setOpen(false); };
  const onFocusOut = event => { if (!host.contains(event.relatedTarget)) setOpen(false); };
  const onKey = event => {
    if (event.key !== 'Escape' || panel.hidden) return;
    event.preventDefault(); setOpen(false); toggle.focus({ preventScroll: true });
  };
  const observer = new win.MutationObserver(() => {
    if (!host.isConnected || root.closest('[hidden]')) dispose();
  });
  function dispose() {
    if (disposed) return;
    disposed = true;
    observer.disconnect();
    smallScreen?.removeEventListener?.('change', placeDirectory);
    positioning.dispose();
    if (frame !== null) win.cancelAnimationFrame(frame);
    win.removeEventListener('scroll', scheduleUpdate);
    win.removeEventListener('resize', scheduleUpdate);
    doc.removeEventListener('pointerdown', onOutside);
    doc.removeEventListener('keydown', onKey);
    host.removeEventListener('focusout', onFocusOut);
    toggle.removeEventListener('click', onToggle);
    host.remove();
  }
  const dock = !includeHidden && doc.querySelector?.('.topbar-summary');
  const smallScreen = dock && win.matchMedia('(max-width: 620px)');
  let positioning;
  function placeDirectory() {
    positioning?.dispose();
    setOpen(false);
    host.removeAttribute('style');
    panel.removeAttribute('style');
    const inline = smallScreen?.matches;
    toggle.title = inline ? '查看资源目录' : '点击展开资源目录，拖动可移动位置';
    header.title = inline ? '' : '拖动标题栏移动位置';
    if (inline) {
      dock.prepend(host);
      positioning = { place() {}, dispose() {} };
    } else {
      root.append(host);
      positioning = bindDirectoryPosition(host, panel, toggle, header, scope);
    }
  }
  placeDirectory();
  smallScreen?.addEventListener?.('change', placeDirectory);
  for (let ancestor = root.parentElement; ancestor; ancestor = ancestor.parentElement)
    observer.observe(ancestor, { attributes: true, attributeFilter: ['hidden'] });
  observer.observe(root, { childList: true, attributes: true, attributeFilter: ['hidden'] });
  toggle.addEventListener('click', onToggle);
  host.addEventListener('focusout', onFocusOut);
  doc.addEventListener('pointerdown', onOutside);
  doc.addEventListener('keydown', onKey);
  win.addEventListener('scroll', scheduleUpdate, { passive: true });
  win.addEventListener('resize', scheduleUpdate);
  updateActive();
  return dispose;
}
