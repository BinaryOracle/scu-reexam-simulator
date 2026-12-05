/** Run course content fetches with bounded concurrency, preserving each load's outcome. */
export async function runBoundedCourseLoads(loads,limit=3,isCurrent=()=>true){
  const results=new Array(loads.length);let next=0;
  const worker=async()=>{
    while(next<loads.length&&isCurrent()){
      const index=next++;
      try{results[index]={status:'fulfilled',value:await loads[index]()};}
      catch(reason){results[index]={status:'rejected',reason};}
    }
  };
  await Promise.all(Array.from({length:Math.min(limit,loads.length)},worker));
  return results;
}

/** Authorize and mount one player only on demand; dispose even a late mount after navigation. */
export function mountDeferredCourseMedia(player,activate,status,load){
  let disposed=false,loading=false,loaded=false,release=()=>{};
  const controller=new AbortController();
  const start=async()=>{
    if(disposed||loading||loaded)return;
    loading=true;activate.disabled=true;status.textContent='正在准备播放…';
    try{
      const cleanup=await load(controller.signal);
      if(disposed){cleanup?.();return;}
      release=cleanup||(()=>{});loaded=true;player.hidden=false;activate.hidden=true;status.textContent='';
    }catch(error){
      if(!disposed){status.textContent=`${error.message}，请点击重试。`;activate.textContent='重新加载视频';}
    }finally{loading=false;if(!disposed)activate.disabled=false;}
  };
  activate.addEventListener('click',start);
  return ()=>{disposed=true;controller.abort();activate.removeEventListener('click',start);release();};
}

/** Fetch protected Markdown images close to either the page or fullscreen reader viewport. */
export function mountLazyCourseImages(images,load){
  const controller=new AbortController(),seen=new Set(),pending=[];
  let draining=false;
  const drain=async()=>{
    if(draining)return;draining=true;
    while(pending.length&&!controller.signal.aborted){
      await runBoundedCourseLoads(pending.splice(0,3).map(image=>()=>load(image,controller.signal)),3,()=>!controller.signal.aborted);
    }
    draining=false;
  };
  const enqueue=image=>{
    if(controller.signal.aborted||seen.has(image))return;
    seen.add(image);observer?.unobserve(image);pending.push(image);void drain();
  };
  const observer=typeof IntersectionObserver==='undefined'?null:new IntersectionObserver(entries=>{
    for(const entry of entries)if(entry.isIntersecting)enqueue(entry.target);
  },{rootMargin:'500px 0px'});
  if(observer)images.forEach(image=>observer.observe(image));else images.forEach(enqueue);
  return ()=>{controller.abort();observer?.disconnect();pending.length=0;};
}
