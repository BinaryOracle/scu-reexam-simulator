# Preview gesture correction

Replace PDF/Office page and training-image zoom buttons with standard content zoom inputs: Cmd/Ctrl plus/minus, Cmd/Ctrl 0, Ctrl-wheel, macOS trackpad pinch, Safari gesture events and touchscreen pinch. Ordinary wheel scrolling stays native. Only the active preview consumes shortcuts; editing fields and the background page keep their keyboard behavior. Keep the existing draggable/resizable nonmodal window.

Use a shared gesture listener and pointer anchor helper. Document pages share one zoom value, update their dimensions immediately, and request higher-resolution visible pages after a 160 ms pause. Closing a preview removes listeners, pending zoom timers and page requests. Retain the existing raster bounds and maximum of three requests.

- [x] Add input tests for ordinary scroll, modified wheel, keyboard reset/bounds, Safari/touch pinch, active-window selection and pointer anchoring.
- [x] Remove image/page zoom toolbars and bind shared inputs.
- [x] Check document raster updates, cancellation, image zoom, normal scrolling and background interaction in unit tests and Chromium.
- [x] Update import versions and user documentation.
- [x] Deploy with remote file checks, code/database backup, rollback and public HTTPS checks.

Validation: 57 focused Node tests passed. Chromium confirmed Cmd zoom/reset, real Ctrl-wheel events, ordinary scroll, unchanged browser viewport scale, image zoom, background clicks and preview teardown. Gesture-event tests cover Safari and touchscreen paths; physical trackpad hardware was not driven by automation. Twelve updated files and the homepage version were verified over public HTTPS. The production service is running; task-owned browser, HTTP server and SSH connection were closed.
