/** Lazy, sandboxed Excel preview. The parent authorizes and transfers only workbook bytes. */
export function mountWorkbookPreview(frame,{bytes,name,signal}){
  const channel=crypto.randomUUID();let loaded=false,timer;
  frame.setAttribute('sandbox','allow-scripts');frame.setAttribute('referrerpolicy','no-referrer');
  let settle;
  const ready=new Promise((resolve,reject)=>{
    settle=reject;
    const onMessage=event=>{
      if(event.source!==frame.contentWindow||event.origin!=='null'||event.data?.channel!==channel)return;
      if(event.data.type==='ready'&&!loaded){loaded=true;frame.contentWindow.postMessage({channel,type:'workbook',bytes,xls:/\.xls$/i.test(name)},'*',[bytes]);}
      else if(event.data.type==='rendered'){cleanup();resolve();}
      else if(event.data.type==='error'){cleanup();reject(new Error('Excel 无法预览，请确认文件未损坏或加密，也可下载后查看'));}
    };
    const cleanup=()=>{clearTimeout(timer);window.removeEventListener('message',onMessage);};
    frame.addEventListener('preview-cleanup',cleanup,{once:true});
    window.addEventListener('message',onMessage);
    timer=setTimeout(()=>{cleanup();reject(new Error('Excel 预览超时，可重试或下载原文件'));},45000);
    frame.src=`/static/excel-preview.html?v=20261205-workbook-pinch-v2#${channel}`;
  });
  const dispose=()=>{frame.dispatchEvent(new Event('preview-cleanup'));frame.removeAttribute('src');settle(new DOMException('预览已关闭','AbortError'));signal?.removeEventListener('abort',dispose);};
  if(signal?.aborted)dispose();else signal?.addEventListener('abort',dispose,{once:true});
  return {ready,dispose};
}
