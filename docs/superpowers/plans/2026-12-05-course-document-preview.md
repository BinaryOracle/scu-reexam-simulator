# Course document preview implementation plan

Goal: Preview Excel as a workbook, keep the course page interactive, let readers zoom individual PDF pages, and reuse the same floating window in daily training source-image previews.

Architecture: Use a nonmodal, movable preview window. Load the dedicated @js-preview/excel 1.7.14 renderer in a sandboxed iframe only for XLS/XLSX; the parent fetches the original authorized file and transfers bytes, never account credentials. PDF/Word/PPT keep progressive page rendering with independent zoom controls and bounded page requests.

Constraints: Preserve all existing working-tree changes. Do not deploy during this task. Shut down task-owned browsers and services after validation. Workbook and document access must retain current course authorization checks.

- [x] Add backend regression tests proving Excel returns original workbook bytes without invoking LibreOffice, revoked access remains blocked, PDF scale changes actual image dimensions, and invalid scales are rejected.
- [x] Return original Excel from the preview route and exclude it from PDF page conversion. Support bounded PDF raster scale and preserve page-count/dimension headers.
- [x] Extract a shared nonmodal preview window for course materials and daily training source images, keeping other dialogs modal. Preview windows remain draggable/resizable, support Escape and maximize/restore, and clean up on course exit.
- [x] Vendor the dedicated Excel renderer with version, integrity, and license notices. Use a sandboxed iframe and a source/channel-checked message protocol for workbook bytes and render status; support XLS and XLSX, sheet switching, and teardown.
- [x] Add progressive page controls for independent zoom, fit width, readable high-resolution rerenders, scrollable oversized pages, failed-page retry, stale-response protection, bounded concurrent loads, and request/object-URL cleanup.
- [x] Verify focused Python and Node tests, syntax checks, and actual browser interactions with multi-sheet XLS/XLSX, multipage PDF, background course clicks, window resizing and cleanup. Update the course documentation and cache versions.

Validation: backend document-preview tests (2) and course learning/access tests (59) pass. Focused Node tests cover independent page zoom, bounded requests, close cancellation, image zoom limits, and restored window dimensions. Browser checks rendered XLS/XLSX with two sheets, switched sheets, expanded/restored a training image preview, and exercised independent page controls. Temporary browser and server are closed after validation.
