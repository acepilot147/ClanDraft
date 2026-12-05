---
name: verify
description: How to run and drive this repo's static pages for verification
---

# Verifying BuildTeam pages

Both pages are self-contained static HTML - no build step, no server.
Open them directly with `file:///e:/GitHub/BuildTeam/index.html` (or `list.html`) in a browser.

## Driving with Playwright

Use `playwright-core` with the system Chrome (`chromium.launch({ channel: "chrome" })`); no bundled browser download needed.

The draft game script in index.html is NOT wrapped in an IIFE, so all state and functions are page globals reachable from `page.evaluate`: `PLAYERS`, `slots`, `roll`, `rerollsLeft`, `blindMode`, `render()`, `newRun()`, `lockedNames()`, etc.

To force a deterministic hand instead of clicking Roll:

```js
await page.evaluate(() => {
  roll = [/* pick entries from PLAYERS by tier/name */];
  render();
});
await page.click('.card[data-pick="0"]');
```

## Gotchas

- Rare picks (S, S+, X) hold the roll on screen ~230-280ms for the selection animation before the slot locks; wait before asserting `slots`.
- Blind mode masks tiers: set `blindMode = true; render()` in evaluate (persisted key is `clanDraftBlindMode` in localStorage).
- `generate.js` only regenerates the embedded `PLAYERS`/`ROWS` arrays from CombinedLists.csv; all other HTML/CSS/JS is hand-edited.
- The Tier List and Stats ELO tables render in slices (first 200 rows, more as the shell scrolls or the last row's
  button is pressed). To read every row from the DOM call `listTable.showAll()` / `statsTable.showAll()` first.
  Sort headers are built once and updated in place; click `th[data-key="..."] button` (or anywhere in the `th`).
- The Draft's rating source is `draftSource` ("hand" / "stats", `setDraftSource(src)`), the Team Builder's is
  `teamSource` ("hand" / "stats:<era>", `setTeamSource(src)`); both persist in localStorage, so start checks from a
  fresh browser context.
- Tabs have addresses. From `file://` open a tab with the hash (`index.html#statelo`, `#howitworks`, `#tierlist`,
  `#teambuilder`; `#stats` and `#how` still work). Over http(s) the path decides (`/statelo`), which needs a server
  that serves index.html for the five tab paths (render.yaml does this on the site).
