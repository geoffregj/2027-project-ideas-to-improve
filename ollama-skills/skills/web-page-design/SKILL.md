---
name: web-page-design
description: Build a clean, good-looking single-file web page (HTML and CSS). Use for landing pages, forms, dashboards or any simple website.
---
# Web page design

Make ONE file, `~/Documents/pages/NAME.html`, with no outside libraries.

Rules
- Font: `system-ui, sans-serif`. Body 16-18px, line-height 1.6.
- Colors as CSS variables on `:root`: one background, one text, one accent. High contrast.
- Content in a centered box: `max-width: 720px; margin: auto; padding: 1rem`.
- Spacing steps: 8, 16, 24, 48 px. Round corners 8px.
- Mobile first. Add `<meta name="viewport" content="width=device-width, initial-scale=1">`.
- Dark mode: `@media (prefers-color-scheme: dark)` swaps the variables.
- Buttons and links need clear hover and focus styles.
- One main purpose per page. Short headings, short text.

Finish: tell the user the path. Open it with `xdg-open FILE`.
