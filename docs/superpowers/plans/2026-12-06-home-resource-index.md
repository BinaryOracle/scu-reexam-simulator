# Resource directory implementation plan

> Execute inline in the current session, following the approved resource directory design.

**Goal:** Let homepage readers jump between resource groups without changing the card layout.

**Architecture:** A homepage-only component derives directory entries from the rendered sections and the enabled layout blocks. It owns its event listeners, scroll tracking and cleanup. Dedicated CSS avoids changing shared resource and admin styles.

**Tech Stack:** Native JavaScript modules, CSS, Node test runner, browser verification.

## Constraints

- Default collapsed; hide for fewer than two displayed sections.
- Keep the warm neutral palette, existing grid and sidebar dimensions.
- Bound the long list to the viewport and avoid the theme control and mobile navigation.
- Exclude unrelated working-tree changes from commits and deployment.

## Task 1: Directory component

- [x] Add `tests/home_resource_index.test.mjs` covering filtering/order/counts, collapsed state, click navigation, Escape/outside close, active section, and disposal.
- [x] Run `node --test tests/home_resource_index.test.mjs`; observe the missing module failure.
- [x] Create `app/static/home-resource-index.js` exporting `mountHomeResourceIndex(root, blocks, sections)`, which returns a cleanup function. Use document-created buttons, textContent, aria-expanded/aria-current, and a bounded nav list. Track section positions through a single animation-frame callback for scroll/resize; remove listeners and pending frames on cleanup.
- [x] Add `app/static/home-resource-index.css` for the fixed compact entry, panel, current marker, focus states and responsive limits.
- [x] Rerun the component test until behavior passes.

## Task 2: Homepage integration and verification

- [x] In `app/static/home.js`, mount after `renderHomeBlocks`; pass only rendered sections from `content.children`. Dispose before rebuilding. Use view/session visibility changes to dispose when the homepage becomes hidden, including logout and delayed layout responses.
- [x] Add the new stylesheet in `app/static/index.html`; update the home module and app entry cache versions in `app/static/app.js` and `index.html`.
- [x] Update `docs/home-layout-access.md` with the public navigation behavior.
- [x] Run `node --test tests/home_resource_index.test.mjs tests/home_layout.test.mjs tests/home_loading.test.mjs tests/home_feedback.test.mjs` and `git diff --check` on task files.
- [ ] In a browser, check desktop and narrow-screen layout, long list scrolling, target alignment, repeated rendering and page hiding. Close the browser and temporary local server afterwards.

## Task 3: Publish

- [ ] Commit only this task's files and push the existing branch.
- [ ] Check the remote deployment revision and file hashes before replacing committed task files; preserve a remote backup and restart only `scu.service`.
- [ ] Verify HTTP health, delivered static files and cache entry versions. Update the deployment marker only when the deployed changes match the revision; report the result.
