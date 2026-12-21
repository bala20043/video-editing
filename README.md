# AI Video Editor

A dark, responsive Phase 1 frontend for an AI-assisted video editing workspace. The app is a browser-only prototype built with semantic HTML, CSS and vanilla JavaScript. Uploaded clips are previewed locally in the browser; no backend or AI service receives them.

## Technology

- HTML5
- CSS3
- Vanilla JavaScript
- Native browser video playback and file APIs

Google Fonts are optional. If they cannot load, the interface uses local system fonts.

## Project structure

```text
AI_Video_Editor/
├── assets/
│   ├── icons/
│   └── images/
├── index.html
├── styles.css
├── app.js
├── README.md
└── .gitignore
```

## Open in VS Code

1. Open the project folder in VS Code.
2. Install the **Live Server** extension if it is not installed.
3. Open `index.html`, then choose **Go Live** from the status bar (or right-click the file and choose **Open with Live Server**).
4. Open the local URL in Chrome or Microsoft Edge. Opening `index.html` directly also works for the browser-only features.

## Available in Phase 1

- Responsive dark editor workspace with sidebar navigation and AI/manual mode selection.
- Five reference video slots with multi-file selection, replacement, removal and count validation.
- Raw video multi-upload and drag-and-drop, extension checks, file sizes, metadata duration and removal.
- Native browser video preview with play, seek and mute controls.
- Editing prompt input and example prompt buttons with input validation.
- Timeline prototype with source media instances, independently selectable duplicate instances, zoom and timeline-only deletion. Duplicate blocks are prototype instances that reference the same source; independent content edits are not implemented.
- Timeline deletion leaves the source file in Project Media. Selecting it again adds the source instance back to the timeline. Removing source media removes its dependent timeline instances and releases its object URL.
- Clear coming-soon states for unfinished sidebar sections.
- Export settings dialog that clearly reports rendering as unavailable.
- Clear phase messaging for features planned for later development.

## Not connected yet

Reference analysis, reusable AI style-profile generation, AI edit generation, project persistence, full timeline positioning/splitting/trimming/audio editing and rendered export require later phases. Timeline duplicates reference the existing source clip and do not create copied media files. The app does not claim those operations have run.

## Roadmap

1. Professional frontend UI (current)
2. Project folder management and local skill/dependency setup
3. Reference video analysis and style profiles
4. Local AI-assisted automatic editing
5. Full manual multi-track editing
6. Natural-language editing assistant and revision workflow
7. Rendering, export, testing and packaging

## Notes

Video files are selected from the user's device and loaded with browser object URLs for preview. They are not copied to a managed project folder. The interface is a prototype and has no backend or external AI API integration.

## Testing status

The project has no browser automation dependency. The following checks were run during this review:

- `node --check app.js`, unique HTML IDs, referenced local assets, balanced CSS braces and `git diff --check` passed.
- Chrome responsive layout was inspected at 360px, 375px, 768px, 1024px and 1440px. No document-level horizontal overflow was measured at these widths.
- In Chrome, file-input and drag/drop events exercised raw upload, unsupported extension rejection, reference replacement/removal, timeline delete/re-add, duplicate/delete, navigation feedback, export dialog opening, and object URL revocation.
- A temporary 2-second MP4 was decoded in Chrome at 160×90, played past its first frame, and removed; preview mute state and object URL cleanup were also checked.
- Chrome reported no JavaScript runtime exceptions or `console.error` events during those checks. Operating-system file chooser behavior was not verified.
- Keyboard focus styling was checked in Chrome. Microsoft Edge was not installed in the available environment, so Edge behavior remains unverified.
