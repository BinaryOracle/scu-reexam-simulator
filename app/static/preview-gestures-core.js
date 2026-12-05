/** Shared browser inputs, loaded as a classic script in opaque workbook frames too. */
(()=>{
/** Content zoom inputs shared by document and image previews. Ordinary scrolling stays native. */
let activePreview=null;

/** Bind browser-style shortcuts, modified wheel and pinch; release all listeners on disposal. */
function bindPreviewGestures(viewport,{getZoom,onZoom,owner=viewport.closest?.('.preview-window')||viewport}){
  const listeners=[];let gesture=null,touch=null;
  const listen=(target,type,handler,options)=>{target.addEventListener(type,handler,options);listeners.push(()=>target.removeEventListener(type,handler,options));};
  const activate=()=>{activePreview=viewport;};
  const point=event=>Number.isFinite(event.clientX)&&Number.isFinite(event.clientY)?{x:event.clientX,y:event.clientY}:undefined;
  const change=(value,anchor)=>{const next=Math.max(.5,Math.min(3,value));if(next!==getZoom())onZoom(next,anchor);};
  const editing=target=>target?.isContentEditable||target?.closest?.('input,textarea,select,[contenteditable="true"]');
  viewport.setAttribute('tabindex','0');activate();
  listen(viewport,'pointerenter',activate);listen(owner,'pointerdown',activate);listen(viewport,'focusin',activate);
  const outside=event=>{if(activePreview===viewport&&!owner.contains(event.target))activePreview=null;};
  // Capture before the viewport's activation, so clicking inside a different preview selects it.
  listen(document,'pointerdown',outside,true);listen(document,'focusin',outside,true);
  listen(document,'keydown',event=>{
    if(activePreview!==viewport||event.defaultPrevented||editing(event.target)||!(event.ctrlKey||event.metaKey)||event.altKey)return;
    if(['+','=','Add'].includes(event.key)){event.preventDefault();change(getZoom()*1.2);}
    else if(['-','_','Subtract'].includes(event.key)){event.preventDefault();change(getZoom()/1.2);}
    else if(event.key==='0'){event.preventDefault();change(1);}
  });
  // Canvas widgets can stop bubbling wheel events; receive pinch before their scroll handlers.
  listen(viewport,'wheel',event=>{
    if(!(event.ctrlKey||event.metaKey))return;
    event.preventDefault();event.stopPropagation();activate();if(gesture)return;
    const unit=event.deltaMode===1?16:event.deltaMode===2?viewport.clientHeight:1;
    change(getZoom()*Math.exp(Math.max(-1,Math.min(1,-event.deltaY*unit*.01))),point(event));
  },{capture:true,passive:false});
  listen(viewport,'gesturestart',event=>{event.preventDefault();event.stopPropagation();activate();gesture={zoom:getZoom(),scale:event.scale||1};},{capture:true,passive:false});
  listen(viewport,'gesturechange',event=>{if(!gesture)return;event.preventDefault();event.stopPropagation();change(gesture.zoom*event.scale/gesture.scale,point(event));},{capture:true,passive:false});
  listen(viewport,'gestureend',event=>{event.preventDefault();event.stopPropagation();gesture=null;},{capture:true,passive:false});
  const touchPair=event=>{
    if(event.touches.length!==2)return null;
    const [a,b]=event.touches;return {distance:Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY),anchor:{x:(a.clientX+b.clientX)/2,y:(a.clientY+b.clientY)/2}};
  };
  listen(viewport,'touchstart',event=>{const pair=touchPair(event);if(pair?.distance){event.preventDefault();event.stopPropagation();activate();touch={...pair,zoom:getZoom()};}},{capture:true,passive:false});
  listen(viewport,'touchmove',event=>{const pair=touchPair(event);if(!touch||!pair)return;event.preventDefault();event.stopPropagation();change(touch.zoom*pair.distance/touch.distance,pair.anchor);},{capture:true,passive:false});
  const endTouch=()=>{touch=null;};listen(viewport,'touchend',endTouch);listen(viewport,'touchcancel',endTouch);
  return ()=>{for(const remove of listeners)remove();if(activePreview===viewport)activePreview=null;gesture=null;touch=null;};
}

/** Keep the same content point under the pointer (or viewport center) after a layout change. */
function preservePreviewAnchor(viewport,content,update,point){
  const bounds=viewport.getBoundingClientRect(),before=content.getBoundingClientRect();
  const x=point?.x??bounds.left+viewport.clientWidth/2,y=point?.y??bounds.top+viewport.clientHeight/2;
  const rx=(x-before.left)/Math.max(1,before.width),ry=(y-before.top)/Math.max(1,before.height);
  update();const after=content.getBoundingClientRect();
  viewport.scrollLeft+=after.left+rx*after.width-x;viewport.scrollTop+=after.top+ry*after.height-y;
}

globalThis.scuPreviewGestures={bindPreviewGestures,preservePreviewAnchor};
})();
