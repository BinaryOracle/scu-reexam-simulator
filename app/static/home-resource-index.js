/** Homepage-only directory. The returned disposer releases all tracking and controls. */
export function mountHomeResourceIndex(root, blocks, sections) {
  const visible = blocks.filter(block => block.enabled);
  if (visible.length < 2 || !root.isConnected || root.closest('[hidden]')) return () => {};
  const doc = root.ownerDocument, win = doc.defaultView;
  const node = (tag, text = '', className = '') => {
    const element = doc.createElement(tag);
    element.textContent = text;
    element.className = className;
    return element;
  };
  const host = node('aside', '', 'home-resource-index');
  const panel = node('nav', '', 'home-resource-index-panel');
  panel.id = 'homeResourceDirectory'; panel.hidden = true;
  panel.setAttribute('aria-label', '备考资源目录');
  const header = node('div', '', 'home-resource-index-heading');
  header.append(node('strong', '资源目录'), node('span', `${visible.length} 个分组`));
  const list = node('div', '', 'home-resource-index-list');
  panel.append(header, list);
  const toggle = node('button', '', 'home-resource-index-toggle');
  toggle.type = 'button';
  toggle.setAttribute('aria-controls', panel.id);
  toggle.setAttribute('aria-expanded', 'false');
  const icon = node('span', '☷', 'home-resource-index-icon');
  icon.setAttribute('aria-hidden', 'true');
  toggle.append(icon, node('span', '资源目录'));
  host.append(panel, toggle);

  let active = 0, frame = null, disposed = false;
  const entries = visible.map((block, index) => {
    const heading = sections[index].querySelector('h2');
    heading.id = `home-resource-${block.id}`;
    heading.tabIndex = -1;
    const control = node('button', '', 'home-resource-index-item');
    control.type = 'button';
    control.setAttribute('aria-controls', heading.id);
    const count = block.items.filter(item => item.enabled).length;
    control.setAttribute('aria-label', `${block.title}，${count} 项资源`);
    const number = node('span', String(index + 1).padStart(2, '0'), 'home-resource-index-number');
    number.setAttribute('aria-hidden', 'true');
    control.append(number, node('span', block.title, 'home-resource-index-title'), node('span', String(count), 'home-resource-index-count'));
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
    if (frame !== null) win.cancelAnimationFrame(frame);
    win.removeEventListener('scroll', scheduleUpdate);
    win.removeEventListener('resize', scheduleUpdate);
    doc.removeEventListener('pointerdown', onOutside);
    doc.removeEventListener('keydown', onKey);
    host.removeEventListener('focusout', onFocusOut);
    toggle.removeEventListener('click', onToggle);
    host.remove();
  }
  root.append(host);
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
