(() => {
  'use strict';

  const REF_LIMIT = 5;
  const REF_TYPES = new Set(['mp4', 'mov', 'webm']);
  const RAW_TYPES = new Set(['mp4', 'mov', 'mkv', 'webm']);
  const refs = Array(REF_LIMIT).fill(null);
  const clips = [];
  const urls = new Set();
  const referenceUrls = new Map();
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const grid = $('#referenceGrid');
  const rawInput = $('#rawInput');
  const preview = $('#videoPreview');
  const toastRegion = $('#toastRegion');
  let selectedClipId = null;
  let zoom = 100;
  let toastTimer;

  function showToast(message, detail = '', type = '') {
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.append(document.createTextNode(message));
    if (detail) {
      const sub = document.createElement('span');
      sub.className = 'toast-sub';
      sub.textContent = detail;
      toast.append(sub);
    }
    toastRegion.append(toast);
    window.setTimeout(() => toast.remove(), 4300);
  }

  function extension(file) {
    return file.name.includes('.') ? file.name.split('.').pop().toLowerCase() : '';
  }
  function formatSize(bytes) {
    if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }
  function videoDuration(file) {
    const url = URL.createObjectURL(file);
    urls.add(url);
    const probe = document.createElement('video');
    probe.preload = 'metadata';
    probe.src = url;
    probe.onloadedmetadata = () => {
      file._duration = Number.isFinite(probe.duration) ? `${Math.floor(probe.duration / 60)}:${String(Math.floor(probe.duration % 60)).padStart(2, '0')}` : 'Duration unavailable';
      URL.revokeObjectURL(url);
      urls.delete(url);
      renderClips();
    };
    probe.onerror = () => { URL.revokeObjectURL(url); urls.delete(url); };
  }
  function createObjectURL(file) {
    const url = URL.createObjectURL(file);
    urls.add(url);
    return url;
  }

  function renderReferences() {
    referenceUrls.forEach(url => { URL.revokeObjectURL(url); urls.delete(url); });
    referenceUrls.clear();
    grid.replaceChildren();
    refs.forEach((file, index) => {
      const slot = document.createElement('div');
      slot.className = `ref-slot${file ? ' filled' : ''}`;
      slot.setAttribute('role', 'button');
      slot.tabIndex = 0;
      slot.setAttribute('aria-label', file ? `Reference ${index + 1}: ${file.name}. Click to replace.` : `Add reference video ${index + 1}`);
      const input = document.createElement('input');
      input.type = 'file';
      input.multiple = true;
      input.accept = '.mp4,.mov,.webm,video/mp4,video/quicktime,video/webm';
      input.setAttribute('aria-label', `Choose reference video ${index + 1}`);
      input.addEventListener('change', () => {
        const pickedFiles = [...(input.files || [])];
        if (!pickedFiles.length) return;
        let cursor = index;
        let accepted = 0;
        let rejected = 0;
        for (const picked of pickedFiles) {
          if (!REF_TYPES.has(extension(picked))) { rejected++; continue; }
          while (cursor < REF_LIMIT && refs[cursor] && cursor !== index) cursor++;
          if (cursor >= REF_LIMIT) break;
          refs[cursor] = picked;
          accepted++;
          cursor++;
        }
        if (accepted) showToast(`${accepted} reference${accepted === 1 ? '' : 's'} selected`, `${refs.filter(Boolean).length} of ${REF_LIMIT} slots filled.`);
        if (rejected) showToast(`${rejected} file${rejected === 1 ? '' : 's'} skipped`, 'References must be MP4, MOV or WebM.', 'error');
        if (accepted < pickedFiles.length - rejected && refs.filter(Boolean).length === REF_LIMIT) showToast('Reference limit reached', 'A maximum of five reference videos is supported.', 'error');
        renderReferences();
      });
      slot.append(input);
      const indexTag = document.createElement('span');
      indexTag.className = 'ref-index';
      indexTag.textContent = `R${String(index + 1).padStart(2, '0')}`;
      slot.append(indexTag);
      if (file) {
        const video = document.createElement('video');
        const refUrl = createObjectURL(file);
        referenceUrls.set(index, refUrl);
        video.src = refUrl;
        video.muted = true;
        video.playsInline = true;
        video.preload = 'metadata';
        slot.append(video);
        const filename = document.createElement('span');
        filename.className = 'ref-file';
        filename.textContent = file.name;
        slot.append(filename);
        const remove = document.createElement('button');
        remove.type = 'button'; remove.className = 'ref-remove'; remove.textContent = '×';
        remove.setAttribute('aria-label', `Remove reference ${index + 1}`);
        remove.addEventListener('click', event => { event.stopPropagation(); refs[index] = null; renderReferences(); });
        slot.append(remove);
      } else {
        const empty = document.createElement('span');
        empty.className = 'ref-empty';
        empty.innerHTML = '<b>＋</b><span>Add reel</span><small>Click to upload</small>';
        slot.append(empty);
      }
      slot.addEventListener('click', event => { if (event.target === input || event.target.closest('.ref-remove')) return; input.click(); });
      slot.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); input.click(); } });
      grid.append(slot);
    });
    const count = refs.filter(Boolean).length;
    $('#referenceCount').innerHTML = `${count} <span>/ 5</span>`;
  }

  function addRawFiles(fileList) {
    const files = [...fileList];
    if (!files.length) return;
    let added = 0;
    let rejected = 0;
    for (const file of files) {
      if (!RAW_TYPES.has(extension(file))) { rejected++; continue; }
      const duplicate = clips.some(item => item.file.name === file.name && item.file.size === file.size && item.file.lastModified === file.lastModified);
      if (duplicate) continue;
      const clip = { id: crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`, file, url: createObjectURL(file) };
      clips.push(clip);
      videoDuration(file);
      added++;
    }
    renderClips();
    if (added) showToast(`${added} clip${added === 1 ? '' : 's'} added`, 'Select a clip to load it in the preview.');
    if (rejected) showToast(`${rejected} file${rejected === 1 ? '' : 's'} skipped`, 'Raw clips must be MP4, MOV, MKV or WebM.', 'error');
  }

  function renderClips() {
    const list = $('#clipList');
    list.replaceChildren();
    $('#rawCount').textContent = `${clips.length} clip${clips.length === 1 ? '' : 's'}`;
    if (!clips.length) {
      const empty = document.createElement('div'); empty.className = 'media-empty'; empty.textContent = 'Your imported clips will appear here.'; list.append(empty); return;
    }
    clips.forEach(clip => {
      const row = document.createElement('div');
      row.className = `clip-row${clip.id === selectedClipId ? ' selected' : ''}`;
      row.tabIndex = 0; row.setAttribute('role', 'button'); row.setAttribute('aria-label', `Preview ${clip.file.name}`);
      const thumb = document.createElement('video'); thumb.className = 'clip-thumb'; thumb.src = clip.url; thumb.muted = true; thumb.preload = 'metadata';
      const meta = document.createElement('div'); meta.className = 'clip-meta';
      const name = document.createElement('strong'); name.textContent = clip.file.name;
      const info = document.createElement('small'); info.textContent = `${formatSize(clip.file.size)} · ${clip.file._duration || extension(clip.file).toUpperCase()}`;
      meta.append(name, info);
      const action = document.createElement('span'); action.className = 'clip-select'; action.textContent = clip.id === selectedClipId ? 'PREVIEWING' : 'PREVIEW';
      const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'clip-remove'; remove.textContent = '×'; remove.title = 'Remove clip'; remove.setAttribute('aria-label', `Remove ${clip.file.name}`);
      remove.addEventListener('click', event => { event.stopPropagation(); removeClip(clip.id); });
      row.append(thumb, meta, action, remove);
      row.addEventListener('click', () => selectClip(clip.id));
      row.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); selectClip(clip.id); } });
      list.append(row);
    });
  }

  function selectClip(id) {
    const clip = clips.find(item => item.id === id);
    if (!clip) return;
    selectedClipId = id;
    preview.src = clip.url;
    preview.hidden = false;
    $('.preview-empty').hidden = true;
    $('#previewFilename').textContent = clip.file.name;
    renderClips();
    addTimelineClip(clip);
  }

  function removeClip(id) {
    const index = clips.findIndex(item => item.id === id);
    if (index < 0) return;
    const [clip] = clips.splice(index, 1);
    if (selectedClipId === id) {
      selectedClipId = null; preview.pause(); preview.removeAttribute('src'); preview.load(); preview.hidden = true;
      $('.preview-empty').hidden = false; $('#previewFilename').textContent = 'No clip selected';
      const timelineClip = $(`[data-clip-id="${CSS.escape(id)}"]`); timelineClip?.remove(); updateTimelineEmpty();
    }
    URL.revokeObjectURL(clip.url); urls.delete(clip.url);
    renderClips();
    showToast('Clip removed from this workspace');
  }

  function addTimelineClip(clip) {
    const lane = $('.main-lane');
    const existing = $(`[data-clip-id="${CSS.escape(clip.id)}"]`);
    $$('.timeline-clip').forEach(item => item.classList.remove('selected'));
    if (existing) { existing.classList.add('selected'); return; }
    $('.lane-empty', lane)?.remove();
    const block = document.createElement('button');
    block.type = 'button'; block.className = 'timeline-clip selected'; block.dataset.clipId = clip.id;
    block.textContent = clip.file.name;
    block.style.left = `${8 + $$('.timeline-clip', lane).length * 140}px`;
    block.addEventListener('click', () => { $$('.timeline-clip').forEach(item => item.classList.remove('selected')); block.classList.add('selected'); selectedClipId = clip.id; renderClips(); });
    lane.append(block);
  }
  function updateTimelineEmpty() {
    const lane = $('.main-lane');
    if (!$$('.timeline-clip', lane).length) {
      const empty = document.createElement('span'); empty.className = 'lane-empty'; empty.textContent = 'Drop a clip here to start your edit'; lane.append(empty);
    }
  }
  function selectedTimelineBlock() { return $('.timeline-clip.selected'); }

  renderReferences();
  $('#addClipsButton').addEventListener('click', () => rawInput.click());
  $('#browseButton').addEventListener('click', () => rawInput.click());
  rawInput.addEventListener('change', () => { addRawFiles(rawInput.files); rawInput.value = ''; });
  const dropzone = $('#dropzone');
  dropzone.addEventListener('click', event => { if (!event.target.closest('button')) rawInput.click(); });
  dropzone.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); rawInput.click(); } });
  for (const eventName of ['dragenter', 'dragover']) dropzone.addEventListener(eventName, event => { event.preventDefault(); dropzone.classList.add('dragover'); });
  for (const eventName of ['dragleave', 'drop']) dropzone.addEventListener(eventName, event => { event.preventDefault(); dropzone.classList.remove('dragover'); });
  dropzone.addEventListener('drop', event => addRawFiles(event.dataTransfer.files));

  $('#analyseButton').addEventListener('click', () => {
    const count = refs.filter(Boolean).length;
    if (count < REF_LIMIT) return showToast('Add five reference videos first', `${count} of ${REF_LIMIT} references selected.`, 'error');
    showToast('Style analysis is planned for Phase 3', 'The references are selected, but no analysis has been run.');
  });

  $$('.mode-button').forEach(button => button.addEventListener('click', () => {
    $$('.mode-button').forEach(item => item.classList.toggle('selected', item === button));
    const mode = button.dataset.mode;
    showToast(`${mode === 'ai' ? 'AI Auto Edit' : 'Manual Edit'} mode selected`, mode === 'ai' ? 'Use the assistant prompt to prepare creative direction.' : 'The timeline foundation is ready for manual workflow development.');
  }));
  $$('.nav-item').forEach(button => button.addEventListener('click', () => {
    $$('.nav-item').forEach(item => item.classList.remove('active'));
    button.classList.add('active');
    if (button.dataset.nav !== 'Editor') showToast(`${button.dataset.nav} view`, 'This workspace section is planned for a later phase.');
    $('#sidebar').classList.remove('open');
  }));
  $$('.prompt-suggestions button').forEach(button => button.addEventListener('click', () => {
    const input = $('#promptInput');
    input.value = input.value.trim() ? `${input.value.trim()}\n${button.dataset.prompt}` : button.dataset.prompt;
    input.focus();
  }));
  $('#generateButton').addEventListener('click', () => {
    const prompt = $('#promptInput').value.trim();
    if (!clips.length) return showToast('Add raw footage to continue', 'Import at least one source clip first.', 'error');
    if (!prompt) return showToast('Describe the edit you want', 'Add a prompt or choose one of the suggestions.', 'error');
    showToast('Your edit brief is ready', 'AI editing is planned for Phase 4. No video was generated.');
  });

  function setZoom(next) {
    zoom = Math.max(50, Math.min(200, next));
    $('#timelineContent').style.width = `${810 * zoom / 100}px`;
    $('#zoomLevel').style.width = `${(zoom - 50) / 3}%`;
    $('#zoomLabel').textContent = `${zoom}%`;
  }
  $('#zoomIn').addEventListener('click', () => setZoom(zoom + 25));
  $('#zoomOut').addEventListener('click', () => setZoom(zoom - 25));
  $$('[data-action]').forEach(button => button.addEventListener('click', () => {
    const action = button.dataset.action;
    const block = selectedTimelineBlock();
    if (!block) return showToast('Select a timeline clip first', 'Choose an imported clip to add it to the timeline.', 'error');
    if (action === 'delete') {
      const id = block.dataset.clipId; block.remove();
      const clip = clips.find(item => item.id === id);
      if (clip) { selectedClipId = null; preview.pause(); preview.removeAttribute('src'); preview.load(); preview.hidden = true; $('.preview-empty').hidden = false; $('#previewFilename').textContent = 'No clip selected'; renderClips(); }
      updateTimelineEmpty(); showToast('Timeline clip removed'); return;
    }
    if (action === 'duplicate') {
      const copy = block.cloneNode(true); copy.classList.remove('selected'); copy.style.left = `${parseInt(block.style.left || '8', 10) + 138}px`; copy.dataset.clipId = `copy-${Date.now()}`; block.after(copy);
      copy.addEventListener('click', () => { $$('.timeline-clip').forEach(item => item.classList.remove('selected')); copy.classList.add('selected'); });
      showToast('Timeline clip duplicated', 'Prototype block only; media timing is not edited.'); return;
    }
    showToast(`${action === 'split' ? 'Split' : 'Trim'} is planned for Phase 5`, 'Precise clip editing is not connected in this prototype.');
  }));

  const exportDialog = $('#exportDialog');
  $('#exportTop').addEventListener('click', () => exportDialog.showModal());
  $('#dialogExport').addEventListener('click', () => showToast('Export is not connected yet', 'Local rendering is planned for a later phase.'));
  $('#mobileMenu').addEventListener('click', () => $('#sidebar').classList.toggle('open'));
  $('#previewMute').addEventListener('click', event => { preview.muted = !preview.muted; event.currentTarget.textContent = preview.muted ? '◖' : '◗'; event.currentTarget.title = preview.muted ? 'Unmute preview' : 'Mute preview'; });
  $('#previewFit').addEventListener('click', () => showToast('Preview uses contained aspect ratio', 'Your source video keeps its original dimensions.'));
  document.addEventListener('keydown', event => { if (event.key === 'Escape') $('#sidebar').classList.remove('open'); });
  window.addEventListener('beforeunload', () => urls.forEach(url => URL.revokeObjectURL(url)));
})();
