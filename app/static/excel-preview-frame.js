/** Isolated, read-only workbook analysis. Only authorized file bytes enter this frame. */
(()=>{
  const channel=location.hash.slice(1),$=id=>document.getElementById(id);
  const {columnName,headerDepth,workbookColumns,transformWorksheet,selectionStats,selectionText}=scuWorkbookTools;
  const viewport=$('workbook-viewport'),workbook=$('workbook'),panel=$('workbook-tools');
  const format=new Intl.NumberFormat('zh-CN',{maximumFractionDigits:6});
  let renderer=null,loaded=false,disposed=false,sources=[],states=[],displayed=[],active=0,zoom=1,resizeFrame=0,selection=null;
  const send=type=>parent.postMessage({channel,type},'*');
  const report=message=>{$('workbook-error').textContent=message;$('workbook-error').hidden=!message;};
  const resize=()=>{cancelAnimationFrame(resizeFrame);resizeFrame=requestAnimationFrame(()=>{if(!disposed&&renderer?.xs)renderer.xs.sheet.reload();});};
  const cleanStats=()=>{selection=null;$('copy-selection').disabled=true;$('copy-status').textContent='';$('selection-label').textContent='拖选单元格 · ⌘/Ctrl+C 复制';$('selection-stats').replaceChildren();};
  const editable=target=>target instanceof Element&&!!target.closest('input,textarea,select,[contenteditable="true"]');
  const copied=()=>{$('copy-status').textContent='已复制';};
  // The renderer disables native copy in read mode. Supply text without enabling workbook edits.
  document.addEventListener('copy',event=>{
    if(!selection||!event.clipboardData||(editable(event.target)&&!event.target.classList.contains('clipboard-buffer')))return;
    event.clipboardData.setData('text/plain',selectionText(displayed[active].sheet,selection));
    event.preventDefault();event.stopImmediatePropagation();copied();
  },true);
  $('copy-selection').addEventListener('click',()=>{
    if(!selection)return;
    const field=document.createElement('textarea'),previous=document.activeElement;
    field.className='clipboard-buffer';field.value=selectionText(displayed[active].sheet,selection);field.setAttribute('aria-label','复制选区内容');document.body.append(field);field.select();
    // A user-initiated copy command also works in this opaque-origin sandbox, without clipboard permissions.
    try{
      if(document.execCommand('copy'))copied();else $('copy-status').textContent='复制未完成，请选中表格后按 ⌘/Ctrl+C';
    }catch(error){$('copy-status').textContent='浏览器未允许复制，请选中表格后按 ⌘/Ctrl+C';}
    finally{field.remove();previous?.focus({preventScroll:true});}
  });
  function showStats(range,label){
    if(!displayed[active])return;
    const stats=selectionStats(displayed[active].sheet,range),fragment=document.createDocumentFragment();
    for(const [name,value] of [['计数',stats.count],['数值',stats.numericCount],['求和',stats.numericCount?stats.sum:null],['平均',stats.average],['最小',stats.min],['最大',stats.max]]){
      const item=document.createElement('span'),number=document.createElement('strong');
      item.textContent=name;number.textContent=value===null?'—':format.format(value);item.append(number);fragment.append(item);
    }
    $('selection-label').textContent=label;$('selection-stats').replaceChildren(fragment);
  }
  function selected(range){
    selection={...range};$('copy-selection').disabled=false;$('copy-status').textContent='';
    const {sri,sci,eri,eci}=range;
    const label=sri<0?`${columnName(sci)} 列`:sci<0?`${sri+1}–${eri+1} 行`:`${columnName(sci)}${sri+1}${sri===eri&&sci===eci?'':` : ${columnName(eci)}${eri+1}`}`;
    showStats(range,label);
  }
  function refreshTools(){
    const state=states[active],view=displayed[active];if(!state||!view)return;
    $('header-rows').value=state.headerRows;
    const select=$('filter-column'),previous=Number(select.value),columns=workbookColumns(sources[active],state.headerRows);
    select.replaceChildren(...columns.map(column=>{const option=document.createElement('option');option.value=column.index;option.textContent=column.label;return option;}));
    if(columns.some(column=>column.index===previous))select.value=previous;
    $('row-summary').textContent=`${sources[active].name||'工作表'} · ${view.visibleRows===view.totalRows?`${view.totalRows} 条数据`:`筛选出 ${view.visibleRows} / ${view.totalRows} 条`}`;
    for(const id of ['apply-filter','sort-asc','sort-desc','stats-column'])$(id).disabled=!columns.length;
    const tags=$('filter-tags');tags.replaceChildren();
    const tag=(label,remove)=>{const button=document.createElement('button');button.textContent=label+' ×';button.title='移除此条件';button.addEventListener('click',remove);tags.append(button);};
    for(const filter of state.filters){
      const operator=[...$('filter-operator').options].find(option=>option.value===filter.operator)?.textContent||filter.operator;
      tag(`${columnName(filter.column)} 列 ${operator} ${filter.value||''}`,()=>commit({...state,filters:state.filters.filter(item=>item.column!==filter.column)}));
    }
    if(state.sort)tag(`${columnName(state.sort.column)} 列 ${state.sort.direction==='asc'?'升序':'降序'}`,()=>commit({...state,sort:null}));
  }
  function commit(candidate){
    try{
      const media=renderer.workbookDataSource?._worksheets?.[active]?._media;
      if((candidate.filters.length||candidate.sort)&&media?.some(item=>item.type==='image'))throw new Error('此工作表含嵌入图片，请下载后筛选或排序，避免图片与数据错位；预览仍支持缩放和统计');
      // Validate every transformation before changing the visible workbook or saved view settings.
      const next=states.map((state,index)=>transformWorksheet(sources[index],index===active?candidate:state));
      states[active]=candidate;displayed=next;
      renderer.xs.loadData(next.map(view=>structuredClone(view.sheet)));
      if(active>0)renderer.xs.bottombar.clickSwap2(renderer.xs.bottombar.items[active]);
      renderer.sheetIndex=active;refreshTools();cleanStats();report('');resize();
    }catch(error){report(error.message||'无法调整表格，请清除条件后重试');$('header-rows').value=states[active].headerRows;}
  }
  const candidate=()=>({...states[active],headerRows:Number($('header-rows').value)});
  $('toggle-tools').addEventListener('click',()=>{panel.hidden=!panel.hidden;$('toggle-tools').setAttribute('aria-expanded',String(!panel.hidden));resize();});
  $('filter-operator').addEventListener('change',()=>{$('filter-value').disabled=['empty','notEmpty'].includes($('filter-operator').value);});
  $('header-rows').addEventListener('change',()=>commit(candidate()));
  $('apply-filter').addEventListener('click',()=>{
    const state=candidate(),column=Number($('filter-column').value),operator=$('filter-operator').value,value=$('filter-value').value;
    if(!['empty','notEmpty'].includes(operator)&&!value.trim()){report('请先输入筛选条件值');return;}
    commit({...state,filters:[...state.filters.filter(filter=>filter.column!==column),{column,operator,value}]});
  });
  $('filter-value').addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();$('apply-filter').click();}});
  for(const direction of ['asc','desc'])$('sort-'+direction).addEventListener('click',()=>commit({...candidate(),sort:{column:Number($('filter-column').value),direction}}));
  $('reset-view').addEventListener('click',()=>{commit({...candidate(),filters:[],sort:null});$('filter-value').value='';});
  $('stats-column').addEventListener('click',()=>{const column=Number($('filter-column').value);showStats({sri:states[active].headerRows,sci:column,eri:-1,eci:column},`${columnName(column)} 列 · 数据区`);});
  const unbind=scuPreviewGestures.bindPreviewGestures(viewport,{owner:document.body,getZoom:()=>zoom,onZoom:value=>{
    zoom=value;workbook.style.zoom=String(zoom);
    $('zoom-level').textContent=`${Math.round(zoom*100)}%`;resize();
  }});
  // The pinned canvas renderer reads physical event offsets; convert them to its local CSS pixels.
  const normalizePointer=event=>{
    if(zoom===1||!workbook.contains(event.target))return;
    const x=event.offsetX/zoom,y=event.offsetY/zoom;
    Object.defineProperties(event,{offsetX:{value:x},offsetY:{value:y}});
  };
  const mouseEvents=['mousedown','mousemove','mouseup','mouseout','dblclick','contextmenu'];
  for(const name of mouseEvents)viewport.addEventListener(name,normalizePointer,true);
  const observer=new ResizeObserver(resize);observer.observe(viewport);
  addEventListener('message',async event=>{
    if(event.source!==parent||event.data?.channel!==channel||event.data.type!=='workbook'||loaded||disposed)return;
    loaded=true;
    try{
      renderer=jsPreviewExcel.init(workbook,{
        xls:event.data.xls===true,minColLength:20,minRowLength:30,showContextmenu:false,
        transformData:data=>{sources=structuredClone(data);states=sources.map(sheet=>({headerRows:headerDepth(sheet),filters:[],sort:null}));displayed=sources.map((sheet,index)=>transformWorksheet(sheet,states[index]));return data;},
        cellSelected:({rowIndex,columnIndex})=>selected({sri:rowIndex,sci:columnIndex,eri:rowIndex,eci:columnIndex}),
        cellsSelected:({startRowIndex,startColumnIndex,endRowIndex,endColumnIndex})=>selected({sri:startRowIndex,sci:startColumnIndex,eri:endRowIndex,eci:endColumnIndex}),
      });
      await renderer.preview(event.data.bytes);if(disposed)return;
      const bar=renderer.xs.bottombar,swap=bar.swapFunc;
      bar.swapFunc=function(index){swap.call(this,index);active=index;report('');cleanStats();refreshTools();};
      refreshTools();$('toggle-tools').disabled=false;resize();send('rendered');
    }catch(error){if(!disposed){report('表格读取失败，请重试或下载原文件');send('error');}}
  });
  addEventListener('pagehide',()=>{disposed=true;unbind();for(const name of mouseEvents)viewport.removeEventListener(name,normalizePointer,true);observer.disconnect();cancelAnimationFrame(resizeFrame);renderer?.destroy();},{once:true});
  send('ready');
})();
