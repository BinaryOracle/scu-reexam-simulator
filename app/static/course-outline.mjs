import {el} from './ui.js?v=20261114-ui-v17';

/** Build a lesson's heading navigation; dispose before replacing its content. */
export function mountMarkdownOutline(reading,markdown,content){
  const headings=[...markdown.querySelectorAll('h1,h2,h3,h4,h5,h6')].filter(heading=>heading.textContent.trim());
  if(headings.length<2)return ()=>{};
  const layout=el('div','','course-reading-layout');
  const toc=el('details','','course-reading-toc');
  const summary=el('summary','','course-reading-toc-summary');
  const label=el('span','本页目录','course-reading-toc-label');
  summary.append(label,el('span',`${headings.length} 个标题`,'course-reading-toc-count'));
  summary.title='展开或收起正文目录';
  const nav=el('nav');nav.setAttribute('aria-label','课程正文目录');
  const list=el('ol','','course-reading-toc-list');
  let disposed=false,frame=0,userOpen=null,expectedOpen=false,activeIndex=-1;
  const roots=[],stack=[],links=[],nodes=[];
  headings.forEach((heading,index)=>{
    heading.id=`course-heading-${index+1}`;
    heading.classList.add('course-reading-anchor');
    const level=Number(heading.tagName.slice(1));
    while(stack.length&&stack.at(-1).level>=level)stack.pop();
    const node={heading,index,level,children:[],parent:stack.at(-1)||null};nodes[index]=node;
    if(node.parent)node.parent.children.push(node);else roots.push(node);
    stack.push(node);
  });
  const renderNodes=(nodes,destination)=>nodes.forEach(node=>{
    const item=el('li','','course-reading-toc-item');
    const row=el('div','','course-reading-toc-row');
    let childList=null;
    if(node.children.length){
      childList=el('ol','','course-reading-toc-children');childList.id=`course-heading-group-${node.index+1}`;
      const toggle=el('button','−','course-reading-toc-toggle');toggle.type='button';toggle.setAttribute('aria-expanded','true');toggle.setAttribute('aria-controls',childList.id);
      toggle.setAttribute('aria-label',`收起“${node.heading.textContent.trim()}”下的标题`);
      toggle.addEventListener('click',()=>{
        childList.hidden=!childList.hidden;
        const expanded=!childList.hidden;
        toggle.textContent=expanded?'−':'+';toggle.setAttribute('aria-expanded',String(expanded));
        toggle.setAttribute('aria-label',`${expanded?'收起':'展开'}“${node.heading.textContent.trim()}”下的标题`);
      });
      row.append(toggle);
    }else row.append(el('span','','course-reading-toc-toggle-spacer'));
    const link=el('button',node.heading.textContent.trim(),'course-reading-toc-link');link.type='button';
    link.title=node.heading.textContent.trim();
    link.setAttribute('aria-controls',node.heading.id);links[node.index]=link;
    link.addEventListener('click',()=>{
      // The application owns the URL fragment; heading navigation only moves the reader.
      if(layout.getBoundingClientRect().width<820){userOpen=false;expectedOpen=false;toc.open=false;}
      for(let parent=node.heading.parentElement;parent&&parent!==markdown;parent=parent.parentElement){
        if(parent.tagName==='DETAILS')parent.open=true;
      }
      node.heading.setAttribute('tabindex','-1');node.heading.focus({preventScroll:true});
      node.heading.scrollIntoView({behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'start'});
      setActive(node.index);
    });
    row.append(link);item.append(row);
    node.item=item;
    if(childList){renderNodes(node.children,childList);item.append(childList);}
    destination.append(item);
  });
  renderNodes(roots,list);
  nav.append(list);toc.append(summary,nav);layout.append(toc,markdown);reading.append(layout);
  function setActive(index){
    if(index===activeIndex)return;
    activeIndex=index;
    let current=nodes[index];
    while(current?.parent){
      const group=current.parent;
      const childList=group.item?.children[1];
      if(childList?.hidden){
        childList.hidden=false;
        const toggle=group.item.children[0].children[0];toggle.textContent='−';toggle.setAttribute('aria-expanded','true');
        toggle.setAttribute('aria-label',`收起“${group.heading.textContent.trim()}”下的标题`);
      }
      current=group;
    }
    links.forEach((link,position)=>{
      const active=position===index;link.classList.toggle('is-active',active);
      if(active)link.setAttribute('aria-current','location');else link.removeAttribute('aria-current');
    });
    const link=links[index];
    if(toc.open&&list.clientHeight){
      const bounds=list.getBoundingClientRect(),target=link.getBoundingClientRect();
      if(target.top<bounds.top)list.scrollTop-=bounds.top-target.top;
      else if(target.bottom>bounds.bottom)list.scrollTop+=target.bottom-bounds.bottom;
    }
  }
  function updateActive(){
    frame=0;if(disposed)return;
    const top=content.classList.contains('is-reader-fullscreen')?content.getBoundingClientRect().top:0;
    let index=0;
    headings.forEach((heading,position)=>{
      if(heading.getClientRects().length&&heading.getBoundingClientRect().top<=top+102)index=position;
    });
    setActive(index);
  }
  function schedule(){if(!disposed&&!frame)frame=requestAnimationFrame(updateActive);}
  function resize(){
    if(disposed)return;
    expectedOpen=userOpen??layout.getBoundingClientRect().width>=820;
    if(toc.open!==expectedOpen)toc.open=expectedOpen;
    schedule();
  }
  function onToggle(){if(toc.open!==expectedOpen){userOpen=toc.open;expectedOpen=toc.open;}schedule();}
  function onSummaryClick(){userOpen=!toc.open;expectedOpen=userOpen;}
  summary.addEventListener('click',onSummaryClick);
  toc.addEventListener('toggle',onToggle);
  // Capture also receives the fullscreen reader's independent scroll events.
  document.addEventListener('scroll',schedule,{capture:true,passive:true});
  reading.addEventListener('load',schedule,true);
  reading.addEventListener('toggle',schedule,true);
  window.addEventListener('resize',resize,{passive:true});
  const observer=typeof ResizeObserver==='undefined'?null:new ResizeObserver(resize);
  observer?.observe(reading);
  setActive(0);resize();
  return ()=>{
    disposed=true;cancelAnimationFrame(frame);observer?.disconnect();
    document.removeEventListener('scroll',schedule,true);
    window.removeEventListener('resize',resize);
    reading.removeEventListener('load',schedule,true);
    reading.removeEventListener('toggle',schedule,true);
    toc.removeEventListener('toggle',onToggle);
    summary.removeEventListener('click',onSummaryClick);
  };
}
