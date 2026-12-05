/** Pointer and keyboard sorting within one list; cancelled drags never change data. */
export function bindLayoutSort(list, onReorder, announce) {
  let drag = null;
  let frame = 0;
  const rows = () => Array.from(list.children);
  function mark() {
    for (const row of rows()) row.classList.remove('layout-drop-before', 'layout-drop-after');
    const others = rows().filter(row => row !== drag.row);
    if (!others.length) return;
    if (drag.to < others.length) others[drag.to].classList.add('layout-drop-before');
    else others.at(-1).classList.add('layout-drop-after');
  }
  function locate(y) {
    const others = rows().filter(row => row !== drag.row);
    drag.to = others.findIndex(row => {
      const rect = row.getBoundingClientRect();
      return y < rect.top + rect.height / 2;
    });
    if (drag.to === -1) drag.to = others.length;
    mark();
  }
  function scroll() {
    if (!drag?.active || drag.keyboard) return;
    const edge = 64;
    const height = window.innerHeight;
    const delta = drag.y < edge ? -Math.min(16, (edge - drag.y) / 4)
      : drag.y > height - edge ? Math.min(16, (drag.y - height + edge) / 4) : 0;
    if (delta) { window.scrollBy(0, delta); locate(drag.y); }
    frame = window.requestAnimationFrame(scroll);
  }
  function finish(commit) {
    if (!drag) return;
    const ended = drag;
    drag = null;
    window.cancelAnimationFrame(frame);
    ended.row.classList.remove('layout-dragging');
    ended.handle.setAttribute('aria-pressed', 'false');
    for (const row of rows()) row.classList.remove('layout-drop-before', 'layout-drop-after');
    if (ended.pointerId !== undefined && ended.handle.hasPointerCapture(ended.pointerId)) {
      ended.handle.releasePointerCapture(ended.pointerId);
    }
    if (commit && ended.active && ended.from !== ended.to) {
      onReorder(ended.from, ended.to);
      list.isConnected && ended.handle.focus();
    } else {
      announce(ended.active ? '排序已取消，顺序未改变。' : '');
    }
  }
  function handleFor(event) {
    const handle = event.target.closest('.layout-drag-handle');
    return handle && !handle.disabled && rows().some(row => row.contains(handle)
      && handle.closest('.layout-item, .layout-block') === row) ? handle : null;
  }
  function start(handle, keyboard, pointerId, y) {
    const row = handle.closest('.layout-item, .layout-block');
    drag = { handle, row, from: rows().indexOf(row), to: rows().indexOf(row),
      active: keyboard, keyboard, pointerId, y, startY: y };
    if (keyboard) {
      row.classList.add('layout-dragging');
      handle.setAttribute('aria-pressed', 'true');
      announce('已选中，使用上下方向键移动，按空格或回车确认，Esc 取消。');
      mark();
    }
  }
  function down(event) {
    if (drag || event.button !== 0 || event.isPrimary === false) return;
    const handle = handleFor(event);
    if (!handle) return;
    event.preventDefault();
    handle.focus();
    start(handle, false, event.pointerId, event.clientY);
    handle.setPointerCapture(event.pointerId);
  }
  function move(event) {
    if (!drag || drag.keyboard || event.pointerId !== drag.pointerId) return;
    drag.y = event.clientY;
    if (!drag.active) {
      if (Math.abs(drag.y - drag.startY) < 5) return;
      drag.active = true;
      drag.row.classList.add('layout-dragging');
      drag.handle.setAttribute('aria-pressed', 'true');
      frame = window.requestAnimationFrame(scroll);
    }
    locate(drag.y);
  }
  function up(event) {
    if (!drag || drag.keyboard || event.pointerId !== drag.pointerId) return;
    if (drag.active) locate(event.clientY);
    finish(true);
  }
  function cancel(event) {
    if (drag && event.pointerId === drag.pointerId) finish(false);
  }
  function key(event) {
    if (event.key === 'Escape' && drag) { event.preventDefault(); finish(false); return; }
    const handle = handleFor(event);
    if (!handle) return;
    if (event.key === ' ' || event.key === 'Enter') {
      event.preventDefault();
      if (drag?.keyboard) finish(true);
      else if (!drag) start(handle, true);
    } else if (drag?.keyboard && ['ArrowUp', 'ArrowDown'].includes(event.key)) {
      event.preventDefault();
      drag.to = Math.max(0, Math.min(rows().length - 1, drag.to + (event.key === 'ArrowUp' ? -1 : 1)));
      mark();
      announce(`将移动到第 ${drag.to + 1} 项，共 ${rows().length} 项。`);
    }
  }
  const events = { pointerdown: down, pointermove: move, pointerup: up,
    pointercancel: cancel, lostpointercapture: cancel, keydown: key };
  for (const [name, listener] of Object.entries(events)) list.addEventListener(name, listener);
  return () => {
    finish(false);
    for (const [name, listener] of Object.entries(events)) list.removeEventListener(name, listener);
  };
}
