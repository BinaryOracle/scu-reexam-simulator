/** Progressive PDF/Office pages with selectable text, gesture zoom and bounded raster loading. */
import {el} from './ui.js?v=20261114-ui-v17';
import {previewControl as button} from './preview-window.mjs?v=20261205-floating-replay-v1';
import {bindPreviewGestures,preservePreviewAnchor} from './preview-gestures.mjs?v=20261205-workbook-pinch-v2';

/** Compute the resolution needed for the displayed page without exceeding the raster API limit. */
export function pageRasterScale(width,displayWidth,pixelRatio=1){return Math.min(4,Math.max(.5,Math.ceil(displayWidth*pixelRatio/width*4)/4));}

/** Mount authorized page images and text. Owners must dispose to cancel queued and active work. */
export function mountDocumentPages(container,{fetchPage,fetchText,name,signal}){
  let disposed=false,active=0,observer=null,resizeObserver=null,zoom=1,zoomTimer;
  const pages=[],pending=[],requests=new Set(),urls=new Set();
  const alive=()=>!disposed&&!signal?.aborted;
  const fitWidth=()=>Math.max(120,Math.min(980,container.clientWidth-44));
  const layout=page=>{
    const width=Math.round(fitWidth()*zoom);
    if(page.textLayer)page.textLayer.style.transform=`scale(${width/page.width})`;
    page.paper.style.width=`${width}px`;page.paper.style.aspectRatio=`${page.width} / ${page.height}`;
    page.section.style.width=`${Math.max(fitWidth(),width)}px`;page.toolbar.style.width=`${Math.min(fitWidth(),width)}px`;
  };
  const enqueue=page=>{
    if(!alive())return;
    page.wanted=pageRasterScale(page.width,fitWidth()*zoom,window.devicePixelRatio||1);
    if(page.scale>=page.wanted&&!page.failed)return;
    if(page.requestScale>=page.wanted&&!page.failed)return;
    if(!pending.includes(page))pending.push(page);
    drain();
  };
  const apply=async(page,response,scale)=>{
    const blob=await response.blob();if(!alive())return;
    page.width=Number(response.headers.get('X-Page-Width'))||595;page.height=Number(response.headers.get('X-Page-Height'))||842;
    const url=URL.createObjectURL(blob);urls.add(url);
    const image=el('img');image.alt=`${name} · 第 ${page.number} 页`;image.src=url;image.draggable=false;
    const old=page.url;page.paper.replaceChildren(image,...(page.textLayer?[page.textLayer]:[]));page.url=url;page.scale=scale;page.failed=false;page.status.textContent='';layout(page);
    if(old){URL.revokeObjectURL(old);urls.delete(old);}
  };
  const loadText=async page=>{
    if(!fetchText||page.textAttempted||!alive())return;
    page.textAttempted=true;
    const controller=new AbortController();requests.add(controller);
    try{
      const response=await fetchText(page.number,controller.signal);
      if(!response.ok)throw new Error('文字加载失败');
      const data=await response.json();if(!alive())return;
      const layer=el('div','','course-preview-text-layer');
      layer.style.width=`${data.width}px`;layer.style.height=`${data.height}px`;
      const context=document.createElement('canvas').getContext('2d');
      for(const item of data.spans){
        const span=el('span',item.text+(item.line_end?'\n':''));
        const [x,y,right,bottom]=item.bbox;
        Object.assign(span.style,{left:`${x}px`,top:`${y}px`,fontSize:`${item.size}px`,height:`${bottom-y}px`,lineHeight:`${bottom-y}px`});
        // Match the extracted advance rather than relying on the installed PDF font.
        if(context){context.font=`${item.size}px sans-serif`;const measured=context.measureText(item.text).width;
          if(measured)span.style.transform=`rotate(${Math.atan2(item.dir[1],item.dir[0])}rad) scaleX(${(right-x)/measured})`;}
        layer.append(span);
      }
      page.textLayer=layer;page.paper.append(layer);layout(page);
    }catch(error){
      if(alive()&&error.name!=='AbortError'){
        const retry=button('重试加载文字',()=>{retry.remove();page.textAttempted=false;void loadText(page);},'text-button');
        page.toolbar.append(retry);
      }
    }finally{requests.delete(controller);}
  };
  const load=async page=>{
    const controller=new AbortController();requests.add(controller);const scale=page.wanted;page.requestScale=scale;
    page.status.textContent=page.url?'正在优化清晰度…':'正在加载…';
    try{
      const response=await fetchPage(page.number,scale,controller.signal);
      if(!response.ok)throw new Error('页面加载失败');
      await apply(page,response,scale);await loadText(page);
    }catch(error){
      if(alive()&&error.name!=='AbortError'){page.failed=true;page.status.textContent='加载失败';if(!page.url)page.paper.replaceChildren(button('重新加载本页',()=>enqueue(page),'button secondary'));}
    }finally{requests.delete(controller);page.requestScale=0;}
  };
  function drain(){
    while(alive()&&active<3&&pending.length){
      const page=pending.shift();if(page.requestScale){pending.push(page);break;}active++;
      void load(page).finally(()=>{active--;if(alive()&&!page.failed&&page.scale<page.wanted)enqueue(page);drain();});
    }
  }
  const create=number=>{
    const section=el('section','','course-preview-sheet');section.dataset.page=String(number);
    const toolbar=el('div','','course-preview-page-toolbar');
    const paper=el('div',`第 ${number} 页`,'course-document-preview-page');
    const status=el('span','','course-preview-page-status');status.setAttribute('role','status');
    const page={number,section,toolbar,paper,status,width:595,height:842,scale:0,requestScale:0,failed:false,wanted:1.35,visible:false};
    toolbar.append(el('strong',`第 ${number} 页`),status);
    section.append(toolbar,paper);container.append(section);pages.push(page);layout(page);return page;
  };
  container.setAttribute('aria-label','文档预览，可使用 ⌘/Ctrl 加减号、Ctrl 加滚轮或双指捏合缩放，⌘/Ctrl 0 还原');
  const stopGestures=bindPreviewGestures(container,{getZoom:()=>zoom,onZoom:(value,point)=>{
    const y=point?.y??container.getBoundingClientRect().top+container.clientHeight/2;
    const page=pages.find(page=>{const rect=page.paper.getBoundingClientRect();return rect.top<=y&&rect.bottom>=y;})||pages.find(page=>page.visible)||pages[0];
    if(!page)return;
    preservePreviewAnchor(container,page.paper,()=>{zoom=value;for(const entry of pages)layout(entry);},point);
    clearTimeout(zoomTimer);zoomTimer=setTimeout(()=>{if(alive())for(const entry of pages)if(entry.visible)enqueue(entry);},160);
  }});
  const ready=(async()=>{
    const first=create(1);const controller=new AbortController();requests.add(controller);
    let response;
    try{response=await fetchPage(1,1.35,controller.signal);if(!response.ok)throw new Error('文档页面加载失败，请重试或下载原文件');await apply(first,response,1.35);void loadText(first);}
    finally{requests.delete(controller);}
    if(!alive())return;
    const count=Number(response.headers.get('X-Page-Count'))||1;
    for(let number=2;number<=count;number++)create(number);
    observer=typeof IntersectionObserver==='undefined'?null:new IntersectionObserver(entries=>{
      for(const entry of entries){const page=pages[Number(entry.target.dataset.page)-1];page.visible=entry.isIntersecting;if(page.visible)enqueue(page);}
    },{root:container,rootMargin:'500px 0px'});
    for(const page of pages){if(observer)observer.observe(page.section);else{page.visible=true;enqueue(page);}}
    resizeObserver=typeof ResizeObserver==='undefined'?null:new ResizeObserver(()=>{for(const page of pages){layout(page);if(page.visible)enqueue(page);}});
    resizeObserver?.observe(container);
  })();
  const dispose=()=>{if(disposed)return;disposed=true;stopGestures();clearTimeout(zoomTimer);observer?.disconnect();resizeObserver?.disconnect();pending.length=0;for(const controller of requests)controller.abort();for(const url of urls)URL.revokeObjectURL(url);urls.clear();signal?.removeEventListener('abort',dispose);};
  if(signal?.aborted)dispose();else signal?.addEventListener('abort',dispose,{once:true});
  return {ready,dispose};
}
