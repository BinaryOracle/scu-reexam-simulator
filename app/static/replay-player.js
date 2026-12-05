/** Shared replay controls for the course page and recording modal. */
import {api} from './api.js?v=20261122-session-guard-v1';
import {el,button} from './ui.js?v=20261114-ui-v17';
import {attachReplayPlayback} from './replay-playback.mjs?v=20261204-replay-v2';

export function mountReplayPlayback(video,target,rid,{initialPosition=0,releaseOnDispose=true}={}){
  const controls=el('div','','replay-controls');
  const label=el('label','','replay-quality');label.append(el('span','画质'));
  const select=el('select');select.setAttribute('aria-label','回放画质');label.append(select);label.hidden=true;
  const status=el('span','正在加载回放…','replay-status');status.setAttribute('role','status');
  const retry=button('重新加载',()=>void controller.retry(),'button secondary');retry.hidden=true;
  controls.append(label,status,retry);target.append(controls);
  const controller=attachReplayPlayback(video,{
    loadTicket:()=>api(`/live/recordings/${rid}/playback`,{method:'POST'}),initialPosition,
    onStatus:text=>status.textContent=text,
    onError:visible=>retry.hidden=!visible,
    onSources:(sources,quality)=>{select.replaceChildren(...sources.map(source=>{const option=el('option',source.label);option.value=source.quality;return option;}));select.value=quality;label.hidden=sources.length<2;},
  });
  select.addEventListener('change',()=>controller.select(select.value));
  return ()=>controller.dispose({release:releaseOnDispose});
}
