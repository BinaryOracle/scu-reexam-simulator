/** Shared movable, nonmodal course and classroom document previews. */
import {state} from './api.js?v=20261122-session-guard-v1';
import {el,button} from './ui.js?v=20261114-ui-v17';
import {previewWindow} from './preview-window.mjs?v=20261205-floating-replay-v1';
import {mountDocumentPages} from './course-document-pages.mjs?v=20261205-copy-preview-v1';
import {mountWorkbookPreview} from './course-workbook.mjs?v=20261205-workbook-pinch-v2';

export async function previewDocument({name,endpoint,liveOwned=false}){
  const {dialog,body}=previewWindow('课程资料预览',name);
  dialog.classList.add('course-document-preview-dialog');
  if(liveOwned)dialog.dataset.liveOwned='true';
  const frame=el('iframe','','course-document-preview');frame.title=`预览：${name}`;
  frame.setAttribute('referrerpolicy','no-referrer');frame.setAttribute('sandbox','');
  const pageStack=el('div','','course-document-preview-pages');pageStack.hidden=true;
  const loading=el('div','','course-preview-loading');loading.setAttribute('role','status');loading.setAttribute('aria-live','polite');
  body.append(frame,pageStack,loading);
  const controller=new AbortController();let release=()=>{};const urls=new Set();
  dialog.addEventListener('close',()=>{controller.abort();release();for(const url of urls)URL.revokeObjectURL(url);},{once:true});
  const load=async()=>{
    release();release=()=>{};pageStack.replaceChildren();frame.removeAttribute('src');
    for(const url of urls)URL.revokeObjectURL(url);urls.clear();
    pageStack.hidden=true;frame.hidden=false;loading.hidden=false;
    loading.classList.remove('is-error');loading.replaceChildren(el('span','','course-preview-spinner'),el('span','正在加载预览…'));
    try{
      if(/\.(pdf|doc|docx|ppt|pptx)$/i.test(name)){
        frame.hidden=true;pageStack.hidden=false;
        const pages=mountDocumentPages(pageStack,{name,signal:controller.signal,
          fetchText:(pageNumber,signal)=>fetch(`${endpoint}/pages/${pageNumber}?text=true`,{headers:{Authorization:`Bearer ${state.token}`},signal}),
          fetchPage:(pageNumber,scale,signal)=>fetch(`${endpoint}/pages/${pageNumber}?scale=${scale}`,{headers:{Authorization:`Bearer ${state.token}`},signal})});
        release=pages.dispose;await pages.ready;
      }else{
        const response=await fetch(endpoint,{headers:{Authorization:`Bearer ${state.token}`},signal:controller.signal});
        if(!response.ok){let message='课程资料预览暂不可用，请重试或下载原文件';try{const result=await response.json();if(typeof result.detail==='string')message=result.detail;}catch(error){/* Keep the actionable message for non-JSON failures. */}throw new Error(message);}
        if(/\.xlsx?$/i.test(name)){
          const bytes=await response.arrayBuffer();if(!dialog.open)return;
          const workbook=mountWorkbookPreview(frame,{bytes,name,signal:controller.signal});release=workbook.dispose;await workbook.ready;
        }else{
          const blob=await response.blob();if(!dialog.open)return;
          const url=URL.createObjectURL(blob);urls.add(url);frame.src=url;
        }
      }
      if(dialog.open)loading.hidden=true;
    }catch(error){
      if(error.name==='AbortError'||!dialog.open)return;
      loading.classList.add('is-error');loading.replaceChildren(el('span',error.message||'预览加载失败，请重试'));loading.append(button('重试',load,'button secondary course-preview-retry'));
    }
  };
  void load();
}
