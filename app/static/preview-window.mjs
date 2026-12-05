/** Nonmodal document windows shared by course materials and training source images. */
import {el} from './ui.js?v=20261114-ui-v17';
import {bindPreviewGestures,preservePreviewAnchor} from './preview-gestures.mjs?v=20261205-workbook-pinch-v2';
/** Create a synchronous preview control; its disabled state belongs to the zoom controller. */
export function previewControl(label,action,classes=''){
  const node=el('button',label,classes);node.type='button';node.addEventListener('click',action);return node;
}
const button=previewControl;
const windows=[];
let layer=1100;

/** Open an independently movable, resizable preview without blocking the page behind it. */
export function previewWindow(title,description=''){
  const dialog=el('dialog','','account-dialog preview-window');
  const header=el('div','','dialog-header');
  const heading=el('div','','preview-window-heading');
  const label=el('h2',title);label.id=`preview-${crypto.randomUUID()}`;
  dialog.setAttribute('aria-labelledby',label.id);dialog.setAttribute('aria-modal','false');
  heading.append(label);if(description)heading.append(el('p',description,'preview-window-name'));
  const expand=button('放大预览',()=>togglePreviewWindow(dialog,expand),'button secondary preview-window-expand');
  expand.setAttribute('aria-pressed','false');
  const close=button('×',()=>dialog.close(),'icon-button');close.setAttribute('aria-label','关闭预览');
  header.append(heading,expand,close);
  const body=el('div','','dialog-body');dialog.append(header,body);
  (document.fullscreenElement||document.body).append(dialog);
  const previous=document.activeElement;
  const raise=()=>{const index=windows.indexOf(dialog);if(index!==-1)windows.splice(index,1);windows.push(dialog);dialog.style.zIndex=String(++layer);};
  raise();dialog.addEventListener('pointerdown',raise);
  const stopDrag=enablePreviewWindowDrag(dialog,header);
  const escape=event=>{if(event.key==='Escape'&&windows.at(-1)===dialog&&!document.querySelector('dialog:modal')){event.preventDefault();dialog.close();}};
  document.addEventListener('keydown',escape);
  const resize=()=>{if(dialog.classList.contains('is-expanded'))return;const rect=dialog.getBoundingClientRect();if(dialog.style.transform==='none'){dialog.style.left=`${Math.max(0,Math.min(rect.left,window.innerWidth-rect.width))}px`;dialog.style.top=`${Math.max(0,Math.min(rect.top,window.innerHeight-rect.height))}px`;}};
  window.addEventListener('resize',resize);
  dialog.addEventListener('close',()=>{
    stopDrag();document.removeEventListener('keydown',escape);window.removeEventListener('resize',resize);
    const index=windows.indexOf(dialog);if(index!==-1)windows.splice(index,1);
    dialog.dispatchEvent(new Event('preview-dispose'));dialog.remove();
    if(previous?.isConnected&&document.activeElement===document.body)previous.focus({preventScroll:true});
  },{once:true});
  dialog.show();return {dialog,body};
}

/** Preserve a moved/resized window's dimensions when toggling its expanded state. */
export function togglePreviewWindow(dialog,expand){
  const expanded=!dialog.classList.contains('is-expanded');
  const properties=['left','top','width','height','transform'];
  if(expanded){dialog.dataset.restoreStyle=JSON.stringify(Object.fromEntries(properties.map(key=>[key,dialog.style[key]])));for(const key of properties)dialog.style[key]='';}
  else{const saved=JSON.parse(dialog.dataset.restoreStyle||'{}');for(const key of properties)dialog.style[key]=saved[key]||'';delete dialog.dataset.restoreStyle;}
  dialog.classList.toggle('is-expanded',expanded);expand.textContent=expanded?'恢复窗口':'放大预览';expand.setAttribute('aria-pressed',String(expanded));return expanded;
}

/** Allow header dragging while leaving header controls and native resize handles interactive. */
export function enablePreviewWindowDrag(dialog,header){
  let drag=null;
  const start=event=>{
    if(event.button!==0||event.target.closest('button,a')||dialog.classList.contains('is-expanded'))return;
    const rect=dialog.getBoundingClientRect();drag={id:event.pointerId,x:event.clientX,y:event.clientY,left:rect.left,top:rect.top};
    dialog.style.left=`${rect.left}px`;dialog.style.top=`${rect.top}px`;dialog.style.transform='none';
    header.setPointerCapture(event.pointerId);event.preventDefault();
  };
  const move=event=>{if(!drag||drag.id!==event.pointerId)return;dialog.style.left=`${Math.max(0,Math.min(window.innerWidth-120,drag.left+event.clientX-drag.x))}px`;dialog.style.top=`${Math.max(0,Math.min(window.innerHeight-60,drag.top+event.clientY-drag.y))}px`;};
  const stop=()=>{if(drag&&header.hasPointerCapture(drag.id))header.releasePointerCapture(drag.id);drag=null;};
  header.addEventListener('pointerdown',start);header.addEventListener('pointermove',move);header.addEventListener('pointerup',stop);header.addEventListener('pointercancel',stop);header.addEventListener('lostpointercapture',stop);
  return stop;
}

/** Show an already-authorized source image with independent content zoom. The caller owns its URL. */
export function previewSourceImage(url,alt='参考答案原文'){
  const view=previewWindow('参考答案原文');view.dialog.classList.add('learning-image-dialog');
  const viewport=el('div','','preview-image-viewport');const image=el('img');image.src=url;image.alt=alt;
  viewport.setAttribute('aria-label','原文预览，可使用 ⌘/Ctrl 加减号、Ctrl 加滚轮或双指捏合缩放，⌘/Ctrl 0 还原');
  let zoom=1;
  viewport.append(image);view.body.append(viewport);image.style.width='100%';
  const stop=bindPreviewGestures(viewport,{getZoom:()=>zoom,onZoom:(value,point)=>{
    preservePreviewAnchor(viewport,image,()=>{zoom=value;image.style.width=`${zoom*100}%`;},point);
  }});
  view.dialog.addEventListener('close',stop,{once:true});return view;
}
