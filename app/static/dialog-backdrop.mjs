/** Close a modal only after a pointer press and release both land on its backdrop. */
export function closeOnlyAfterBackdropPress(dialog) {
  let pressedBackdrop = false;
  const onBackdrop = event => {
    if (event.target !== dialog) return false;
    const rect = dialog.getBoundingClientRect();
    return event.clientX < rect.left || event.clientX > rect.right
      || event.clientY < rect.top || event.clientY > rect.bottom;
  };
  dialog.addEventListener('pointerdown', event => { pressedBackdrop = onBackdrop(event); });
  dialog.addEventListener('click', event => {
    if (pressedBackdrop && onBackdrop(event)) dialog.close();
    pressedBackdrop = false;
  });
  dialog.addEventListener('pointercancel', () => { pressedBackdrop = false; });
}
