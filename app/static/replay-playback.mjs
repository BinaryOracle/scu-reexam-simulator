/** Ticket renewal and quality switching preserve the current playback position. */
export function attachReplayPlayback(video,{loadTicket,onSources=()=>{},onStatus=()=>{},onError=()=>{},initialPosition=0}){
  video.preload='auto';
  let disposed=false,refreshing=false,timer,metadata,selected=null,activeQuality='',expiresAt=0,sources=[],failures=0,lastPosition=initialPosition;
  const listeners=[];
  const listen=(event,handler)=>{video.addEventListener(event,handler);listeners.push([event,handler]);};
  const apply=(source,expiry)=>{
    const position=activeQuality?(video.error?lastPosition:video.currentTime):initialPosition;
    lastPosition=position;
    const resume=!video.paused;
    if(metadata)video.removeEventListener('loadedmetadata',metadata);
    metadata=()=>{if(disposed)return;if(position>0)video.currentTime=position;if(resume)void video.play().catch(()=>onStatus('点击播放继续观看。'));};
    video.addEventListener('loadedmetadata',metadata,{once:true});
    activeQuality=source.quality;expiresAt=expiry;video.src=source.url;
  };
  let ticketExpiry=0;
  const refresh=async(force=false)=>{
    if(disposed||refreshing)return;refreshing=true;
    try{
      const result=await loadTicket();if(disposed)return;
      sources=result.sources?.length?result.sources:[{quality:'original',label:'原画',url:result.url}];
      ticketExpiry=result.expires_at||Date.now()/1000+(result.expires_in||14400);
      const desired=sources.find(item=>item.quality===selected)||sources[0];
      if(force||activeQuality!==desired.quality||Date.now()/1000>=expiresAt-30)apply(desired,ticketExpiry);
      onSources(sources,activeQuality);
      if(result.optimizing)onStatus('流畅版本准备中，当前可观看原画。');
      clearTimeout(timer);
      const remaining=Math.max(1000,(expiresAt-Date.now()/1000-30)*1000);
      timer=setTimeout(()=>void refresh(),result.optimizing?Math.min(20000,remaining):remaining);
    }catch(error){if(!disposed){onStatus(error.message);onError(true);}}
    finally{refreshing=false;}
  };
  listen('waiting',()=>onStatus('正在缓冲…可选择流畅画质减少等待。'));
  listen('stalled',()=>onStatus('网络加载较慢，建议使用流畅画质。'));
  listen('timeupdate',()=>{if(!video.error&&Number.isFinite(video.currentTime))lastPosition=video.currentTime;});
  listen('playing',()=>{failures=0;onStatus('');onError(false);});
  listen('canplay',()=>onStatus(''));
  listen('error',()=>{if(disposed)return;if(!refreshing&&failures++<1)void refresh(true);else{onStatus('回放加载失败，请重新加载；若持续失败，请联系管理员。');onError(true);}});
  return {
    ready:refresh(),
    select(quality){if(disposed)return;const source=sources.find(item=>item.quality===quality);if(!source||quality===activeQuality)return;selected=quality;onStatus('正在切换画质…');apply(source,ticketExpiry);onSources(sources,quality);},
    retry(){failures=0;onError(false);return refresh(true);},
    dispose({release=true}={}){disposed=true;clearTimeout(timer);for(const [event,handler]of listeners)video.removeEventListener(event,handler);if(metadata)video.removeEventListener('loadedmetadata',metadata);video.pause();if(release){video.removeAttribute('src');video.load();}},
  };
}
