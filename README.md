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
- Five reference video slots with local previews, replacement, removal and count validation.
- Raw video multi-upload and drag-and-drop, format checks, file sizes, metadata duration and removal.
- Native browser video preview with play, seek and mute controls.
- Editing prompt input and example prompt buttons with input validation.
- Expandable timeline foundation, clip selection, zoom, duplicate and basic clip removal.
- Export settings dialog that clearly reports rendering as unavailable.
- Clear phase messaging for features planned for later development.

## Not connected yet

Reference analysis, reusable AI style-profile generation, AI edit generation, project persistence, full timeline positioning/splitting/trimming/audio editing and rendered export require later phases. The app does not claim those operations have run.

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
