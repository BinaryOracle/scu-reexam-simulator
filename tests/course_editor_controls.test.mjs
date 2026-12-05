import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {closeCourseMenusOutsideClick} from '../app/static/course-menu.mjs';

const documentPreviewSource=readFileSync(new URL('../app/static/document-preview.js',import.meta.url),'utf8');
const source=readFileSync(new URL('../app/static/course-learning.js',import.meta.url),'utf8');
const previewSource=readFileSync(new URL('../app/static/preview-window.mjs',import.meta.url),'utf8');
const previewStyles=readFileSync(new URL('../app/static/preview-window.css',import.meta.url),'utf8');
const pageSource=readFileSync(new URL('../app/static/course-document-pages.mjs',import.meta.url),'utf8');
const styles=readFileSync(new URL('../app/static/course-learning.css',import.meta.url),'utf8');

test('closes open course menus on outside clicks and on menu action clicks',()=>{
  const first={open:true},second={open:true},other={open:true};
  const summary={parentElement:first};
  closeCourseMenusOutsideClick({target:{closest:()=>summary}},[first,second,other]);
  assert.equal(first.open,true);assert.equal(second.open,false);assert.equal(other.open,false);
  closeCourseMenusOutsideClick({target:{closest:()=>null}},[first]);
  assert.equal(first.open,false);
});

test('labels section and lesson editor actions as preview settings',()=>{
  assert.match(source,/编辑章节与预览/);
  assert.match(source,/编辑课时与预览/);
  assert.match(source,/允许本章预览/);
  assert.match(source,/允许预览本小节/);
  assert.match(source,/details\.course-menu-popover\[open\]/);
  assert.match(source,/course-menu-popover/);
});

test('lays out cover preview and upload controls without overlap',()=>{
  assert.match(styles,/\.course-cover-field\s*\{[^}]*display:\s*grid/s);
  assert.match(styles,/\.course-cover-actions\s*\{[^}]*display:\s*flex[^}]*flex-wrap:\s*wrap/s);
  assert.match(styles,/@media\s*\(max-width:\s*760px\)[\s\S]*?\.course-cover-field\s*\{[^}]*grid-template-columns:\s*minmax\(0,1fr\)/);
});

test('keeps preview checkboxes aligned with their labels in compact settings dialogs',()=>{
  assert.match(source,/dialog\.classList\.add\('course-settings-dialog'\)/);
  assert.match(source,/previewField\.classList\.add\('course-preview-toggle'\)/);
  assert.match(styles,/\.course-settings-dialog \.course-preview-toggle input\[type=checkbox\]\s*\{[^}]*width:\s*18px[^}]*height:\s*18px/s);
  assert.match(styles,/\.course-settings-dialog \.live-field:not\(\.course-preview-toggle\)\s*\{[^}]*margin:\s*0/s);
});

test('styles the lesson Markdown editor as a compact, clear edit-preview workspace',()=>{
  assert.match(styles,/\.course-settings-dialog \.course-markdown-heading\s*\{[^}]*display:\s*flex/s);
  assert.match(styles,/\.course-settings-dialog \.course-markdown-controls\s*\{[^}]*display:\s*inline-flex/s);
  assert.match(styles,/\.course-settings-dialog \.course-markdown-mode\.selected/);
  assert.match(styles,/\.course-settings-dialog \.course-markdown-editor\s*\{[^}]*min-height:\s*200px/s);
  assert.match(styles,/\.course-settings-dialog \.course-markdown-help\s*\{[^}]*margin:\s*0/s);
  assert.match(source,/edit\.classList\.toggle\('selected',!show\)/);
  assert.match(source,/showPreview\.classList\.toggle\('selected',show\)/);
});

test('lets managers resize long chapter lists and keeps lesson menus inside the visible area',()=>{
  assert.match(styles,/\.course-management-workbench \.course-lesson-list\s*\{[^}]*resize:\s*vertical/s);
  assert.match(styles,/\.course-menu-popover\.opens-up/);
  assert.match(source,/fitCourseMenu\(more,menu,lessonList\)/);
  assert.match(source,/拖动右下角调整当前章节高度/);
});

test('offers editing directly in managed backend lesson previews',()=>{
  const study=source.slice(source.indexOf('async function renderStudy('));
  assert.match(study,/if\(state\.adminMode&&course\.can_manage\)status\.append\(button\('编辑课时'/);
  assert.match(study,/editLesson\(course,lesson,true,\(\)=>renderCoursePage\(\{kind:'study',id:lesson\.id\}\)\)/);
  assert.match(study,/if\(state\.adminMode&&course\.can_manage\)markdownEdits\.push\(item\.asset\)/);
  assert.match(study,/button\(label,\(\)=>editMarkdown\(course,lesson,asset\),'course-reading-edit'\)/);
  assert.match(source,/if\(onSaved\)await onSaved\(\);else await refreshManagedCourse\(course\.id,editor\)/);
});

test('places body editing inside the reading header alongside fullscreen',()=>{
  const reader=readFileSync(new URL('../app/static/course-reader.mjs',import.meta.url),'utf8');
  assert.match(reader,/if\(edits\)actions\.prepend\(edits\)/);
  assert.doesNotMatch(source,/markdown\.append\(tools\)/);
});

test('returns preview-only lessons to the public course outline instead of the protected enrolled route',()=>{
  const study=source.slice(source.indexOf('async function renderStudy('));
  assert.match(study,/const directoryRoute=lesson\.preview_only\?`\/preview\/\$\{course\.id\}`:`\/course\/\$\{course\.id\}`/);
  assert.match(study,/button\('← 课程目录',\(\)=>route\(directoryRoute\)/);
});

test('shows live percentage and transferred file size while a course video uploads',()=>{
  assert.match(source,/course-video-upload-dialog/);
  assert.match(source,/progress\.max=100/);
  assert.match(source,/uploadFile\([^;]+percent=>/s);
  assert.match(source,/正在上传.*%.*\/.*formatUploadSize/s);
  assert.match(styles,/\.course-video-upload-progress/);
});

test('opens document previews from the material row while keeping download separate',()=>{
  const study=source.slice(source.indexOf('async function renderStudy('));
  assert.match(study,/row\.setAttribute\('role','group'\)/);
  assert.match(study,/el\('button',item\.asset\.original_name,'course-material-name course-material-open'\)/);
  assert.match(study,/row\.addEventListener\('click',\(\)=>run\(\(\)=>previewAsset\(item\.asset\)\)\)/);
  assert.match(study,/download\.addEventListener\('click',event=>event\.stopPropagation\(\)\)/);
  assert.match(source,/function previewAsset\(asset\)/);
  assert.match(source,/assets\/\$\{asset\.id\}\/preview/);
  assert.match(styles,/course-document-preview/);
  const rowHover=styles.match(/#liveContent \.course-material-row-previewable:hover\{([^}]*)\}/)?.[1]||'';
  assert.doesNotMatch(rowHover,/padding|grid|transform/);
});

test('opens the preview dialog before waiting for the document response',()=>{
  const preview=documentPreviewSource;
  assert.ok(preview.indexOf("previewWindow('课程资料预览'")<preview.indexOf('await fetch('));
  assert.match(preview,/course-preview-loading/);
  assert.match(preview,/loading\.classList\.add\('is-error'\)/);
});

test('shows Office pages as they render and lazy-loads later pages',()=>{
  assert.match(documentPreviewSource,/endpoint\}\/pages\/\$\{pageNumber\}/);
  assert.match(pageSource,/new IntersectionObserver/);
  assert.match(documentPreviewSource,/course-document-preview-pages/);
  assert.match(styles,/\.course-document-preview-pages\s*\{[^}]*overflow:auto/s);
});

test('shares the movable nonmodal window between course and training previews',()=>{
  const training=readFileSync(new URL('../app/static/training-ui.js',import.meta.url),'utf8');
  assert.match(documentPreviewSource,/previewWindow\('课程资料预览'/);
  assert.match(training,/previewSourceImage\(url,img.alt\)/);
  assert.match(previewSource,/dialog.show\(\)/);
  assert.doesNotMatch(previewSource,/showModal/);
  assert.match(previewStyles,/\.account-dialog\.preview-window\s*\{[^}]*resize:both/s);
  assert.match(previewStyles,/\.account-dialog\.preview-window.is-expanded/);
  assert.match(previewSource,/恢复窗口/);
  assert.match(previewSource,/enablePreviewWindowDrag/);
});

test('keeps Markdown outline cleanup independent of completion tracking',()=>{
  assert.match(source,/import \{mountMarkdownOutline\} from '.\/course-outline\.mjs/);
  assert.match(source,/mountMarkdownOutline\(reading,markdown,content\)/);
  assert.match(source,/courseReaderCleanup=options=>\{resources\.abort\(\);outlineCleanup\(\);readerCleanup\(options\);\}/);
  assert.match(styles,/@container course-reading \(min-width:820px\)/);
  assert.match(styles,/\.course-reading-toc\s*\{[^}]*position:\s*sticky/s);
  assert.match(styles,/\.course-reading-toc-link\.is-active/);
});

test('does not abort large course uploads after a fixed three-minute timeout',()=>{
  const upload=readFileSync(new URL('../app/static/live-ui.js',import.meta.url),'utf8');
  assert.match(upload,/request\.timeout=0/);
  assert.doesNotMatch(upload,/request\.timeout=180000/);
});

test('streams large uploads through both HTTP and HTTPS nginx templates',()=>{
  for(const path of ['../deploy/linux/scu-app.conf','../deploy/linux/scu-app-https.conf']){
    const nginx=readFileSync(new URL(path,import.meta.url),'utf8');
    assert.match(nginx,/client_max_body_size\s+0;/);
    assert.match(nginx,/proxy_request_buffering\s+off;/);
    assert.doesNotMatch(nginx,/client_max_body_size\s+100m;/);
  }
});
