/** Progressive PDF/Office pages with gesture zoom and at most three raster requests in flight. */
import {el} from './ui.js?v=20261114-ui-v17';
import {previewControl as button} from './preview-window.mjs?v=20261205-floating-replay-v1';
import {bindPreviewGestures,preservePreviewAnchor} from './preview-gestures.mjs?v=20261205-workbook-pinch-v2';

/** Compute the resolution needed for the displayed page without exceeding the raster API limit. */
export function pageRasterScale(width,displayWidth,pixelRatio=1){return Math.min(4,Math.max(.5,Math.ceil(displayWidth*pixelRatio/width*4)/4));}

/** Mount authorized page images. Closing the owner must call dispose to cancel queued and active work. */
export function mountDocumentPages(container,{fetchPage,name,signal}){
  let disposed=false,active=0,observer=null,resizeObserver=null,zoom=1,zoomTimer;
  const pages=[],pending=[],requests=new Set(),urls=new Set();
  const alive=()=>!disposed&&!signal?.aborted;
  const fitWidth=()=>Math.max(120,Math.min(980,container.clientWidth-44));
  const layout=page=>{
    const width=Math.round(fitWidth()*zoom);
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
    const old=page.url;page.paper.replaceChildren(image);page.url=url;page.scale=scale;page.failed=false;page.status.textContent='';layout(page);
    if(old){URL.revokeObjectURL(old);urls.delete(old);}
  };
  const load=async page=>{
    const controller=new AbortController();requests.add(controller);const scale=page.wanted;page.requestScale=scale;
    page.status.textContent=page.url?'正在优化清晰度…':'正在加载…';
    try{
      const response=await fetchPage(page.number,scale,controller.signal);
      if(!response.ok)throw new Error('页面加载失败');
      await apply(page,response,scale);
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
    try{response=await fetchPage(1,1.35,controller.signal);if(!response.ok)throw new Error('文档页面加载失败，请重试或下载原文件');await apply(first,response,1.35);}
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
