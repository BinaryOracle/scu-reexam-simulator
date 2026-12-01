const icons={
  enter:'M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5',
  exit:'M3 8h5V3m8 0v5h5M8 21v-5H3m18 0h-5v5'
};

/** Create an accessible fullscreen control that follows browser fullscreen state. */
export function createFullscreenControl(shell,{document,button,notify}){
  const update=()=>{
    const active=document.fullscreenElement===shell;
    node.innerHTML=`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${active?icons.exit:icons.enter}"/></svg>`;
    node.setAttribute('aria-label',active?'退出全屏':'进入全屏');
    node.setAttribute('aria-pressed',String(active));
    node.title=active?'退出全屏':'进入全屏';
  };
  const action=async()=>{
    try{
      if(document.fullscreenElement===shell)await document.exitFullscreen();
      else await shell.requestFullscreen();
    }catch{
      notify('浏览器未能切换到全屏，请检查浏览器权限后重试。');
    }
  };
  const node=button('',action,'live-header-button live-fullscreen-control');
  document.addEventListener('fullscreenchange',update);
  update();
  return {node,dispose:()=>document.removeEventListener('fullscreenchange',update)};
}
