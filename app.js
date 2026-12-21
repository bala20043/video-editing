(() => {
  'use strict';

  const REF_LIMIT = 5;
  const REF_TYPES = new Set(['mp4', 'mov', 'webm']);
  const RAW_TYPES = new Set(['mp4', 'mov', 'mkv', 'webm']);
  const refs = Array(REF_LIMIT).fill(null);
  const clips = [];
  const urls = new Set();
  const referenceUrls = new Map();
  const timelineItems = [];
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const grid = $('#referenceGrid');
  const rawInput = $('#rawInput');
  const preview = $('#videoPreview');
  const toastRegion = $('#toastRegion');
  let selectedClipId = null;
  let selectedTimelineId = null;
  let zoom = 100;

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
  function videoDuration(clip) {
    const url = URL.createObjectURL(clip.file);
    urls.add(url);
    const probe = document.createElement('video');
    probe.preload = 'metadata';
    probe.src = url;
    probe.onloadedmetadata = () => {
      clip.duration = Number.isFinite(probe.duration) ? `${Math.floor(probe.duration / 60)}:${String(Math.floor(probe.duration % 60)).padStart(2, '0')}` : 'Duration unavailable';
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
      slot.setAttribute('role', 'group');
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
      const openButton = document.createElement('button');
      openButton.type = 'button';
      openButton.className = 'ref-open';
      openButton.setAttribute('aria-label', file ? `Replace reference ${index + 1}: ${file.name}` : `Add reference video ${index + 1}`);
      openButton.addEventListener('click', () => input.click());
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
        video.addEventListener('error', () => showToast('Reference preview unavailable', 'The selected file could not be decoded as a video by this browser.', 'error'), { once: true });
        openButton.append(video);
        const filename = document.createElement('span');
        filename.className = 'ref-file';
        filename.textContent = file.name;
        openButton.append(filename);
        const remove = document.createElement('button');
        remove.type = 'button'; remove.className = 'ref-remove'; remove.textContent = '×';
        remove.setAttribute('aria-label', `Remove reference ${index + 1}`);
        remove.addEventListener('click', event => { event.stopPropagation(); refs[index] = null; renderReferences(); });
        slot.append(remove);
      } else {
        const empty = document.createElement('span');
        empty.className = 'ref-empty';
        empty.innerHTML = '<b>＋</b><span>Add reel</span><small>Click to upload</small>';
        openButton.append(empty);
      }
      slot.append(openButton);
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
      const clip = { id: makeId(), file, url: createObjectURL(file), duration: null };
      clips.push(clip);
      videoDuration(clip);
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
      const openButton = document.createElement('button');
      openButton.type = 'button'; openButton.className = 'clip-open';
      openButton.setAttribute('aria-label', `Preview ${clip.file.name}`);
      openButton.setAttribute('aria-pressed', String(clip.id === selectedClipId));
      const thumb = document.createElement('video'); thumb.className = 'clip-thumb'; thumb.src = clip.url; thumb.muted = true; thumb.preload = 'metadata';
      const meta = document.createElement('div'); meta.className = 'clip-meta';
      const name = document.createElement('strong'); name.textContent = clip.file.name;
      const info = document.createElement('small'); info.textContent = `${formatSize(clip.file.size)} · ${clip.duration || extension(clip.file).toUpperCase()}`;
      meta.append(name, info);
      const action = document.createElement('span'); action.className = 'clip-select'; action.textContent = clip.id === selectedClipId ? 'PREVIEWING' : 'PREVIEW';
      const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'clip-remove'; remove.textContent = '×'; remove.title = 'Remove clip'; remove.setAttribute('aria-label', `Remove ${clip.file.name}`);
      remove.addEventListener('click', event => { event.stopPropagation(); removeClip(clip.id); });
      openButton.append(thumb, meta, action);
      row.append(openButton, remove);
      openButton.addEventListener('click', () => selectClip(clip.id));
      list.append(row);
    });
  }

  function selectClip(id) {
    const clip = clips.find(item => item.id === id);
    if (!clip) return;
    selectedClipId = id;
    setPreviewClip(clip);
    renderClips();
    addTimelineClip(clip);
  }

  function setPreviewClip(clip) {
    preview.src = clip.url;
    preview.hidden = false;
    $('.preview-empty').hidden = true;
    $('#previewFilename').textContent = clip.file.name;
  }

  function removeClip(id) {
    const index = clips.findIndex(item => item.id === id);
    if (index < 0) return;
    const [clip] = clips.splice(index, 1);
    if (selectedClipId === id) {
      selectedClipId = null; preview.pause(); preview.removeAttribute('src'); preview.load(); preview.hidden = true;
      $('.preview-empty').hidden = false; $('#previewFilename').textContent = 'No clip selected';
    }
    const removedTimelineItems = timelineItems.filter(item => item.sourceId === id);
    if (removedTimelineItems.some(item => item.id === selectedTimelineId)) selectedTimelineId = null;
    for (let itemIndex = timelineItems.length - 1; itemIndex >= 0; itemIndex--) {
      if (timelineItems[itemIndex].sourceId === id) timelineItems.splice(itemIndex, 1);
    }
    URL.revokeObjectURL(clip.url); urls.delete(clip.url);
    renderClips();
    renderTimeline();
    showToast('Clip removed from this workspace');
  }

  function addTimelineClip(clip) {
    let item = timelineItems.find(entry => entry.sourceId === clip.id && entry.kind === 'source');
    if (!item) {
      item = { id: makeId(), sourceId: clip.id, kind: 'source' };
      timelineItems.push(item);
    }
    selectedTimelineId = item.id;
    renderTimeline();
  }
  function makeId() {
    return globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  }
  function renderTimeline() {
    const lane = $('.main-lane');
    $$('.timeline-clip', lane).forEach(block => block.remove());
    if (!timelineItems.length) {
      const empty = document.createElement('span'); empty.className = 'lane-empty'; empty.textContent = 'Drop a clip here to start your edit'; lane.append(empty);
      return;
    }
    $('.lane-empty', lane)?.remove();
    timelineItems.forEach((item, index) => {
      const clip = clips.find(source => source.id === item.sourceId);
      if (!clip) return;
      const block = document.createElement('button');
      block.type = 'button';
      block.className = `timeline-clip${item.kind === 'duplicate' ? ' timeline-clip-copy' : ''}${item.id === selectedTimelineId ? ' selected' : ''}`;
      block.dataset.timelineId = item.id;
      block.dataset.sourceId = item.sourceId;
      block.setAttribute('aria-pressed', String(item.id === selectedTimelineId));
      block.setAttribute('aria-label', `${item.kind === 'duplicate' ? 'Duplicate' : 'Source'} timeline instance: ${clip.file.name}`);
      block.style.left = `${8 + index * 140}px`;
      if (item.kind === 'duplicate') {
        const badge = document.createElement('span'); badge.className = 'timeline-copy-badge'; badge.textContent = 'COPY'; block.append(badge);
      }
      const title = document.createElement('span'); title.className = 'timeline-clip-title'; title.textContent = clip.file.name; block.append(title);
      block.addEventListener('click', () => {
        selectedTimelineId = item.id;
        selectedClipId = clip.id;
        setPreviewClip(clip);
        renderClips();
        renderTimeline();
      });
      lane.append(block);
    });
  }
  renderReferences();
  $('#addClipsButton').addEventListener('click', () => rawInput.click());
  $('#browseButton').addEventListener('click', () => rawInput.click());
  rawInput.addEventListener('change', () => { addRawFiles(rawInput.files); rawInput.value = ''; });
  const dropzone = $('#dropzone');
  dropzone.addEventListener('click', event => { if (!event.target.closest('button')) rawInput.click(); });
  for (const eventName of ['dragenter', 'dragover']) dropzone.addEventListener(eventName, event => { event.preventDefault(); dropzone.classList.add('dragover'); });
  for (const eventName of ['dragleave', 'drop']) dropzone.addEventListener(eventName, event => { event.preventDefault(); dropzone.classList.remove('dragover'); });
  dropzone.addEventListener('drop', event => addRawFiles(event.dataTransfer.files));

  $('#analyseButton').addEventListener('click', () => {
    const count = refs.filter(Boolean).length;
    if (count < REF_LIMIT) return showToast('Add five reference videos first', `${count} of ${REF_LIMIT} references selected.`, 'error');
    showToast('Style analysis is planned for Phase 3', 'The references are selected, but no analysis has been run.');
  });

  $$('.mode-button').forEach(button => button.addEventListener('click', () => {
    $$('.mode-button').forEach(item => {
      const selected = item === button;
      item.classList.toggle('selected', selected);
      item.setAttribute('aria-pressed', String(selected));
    });
    const mode = button.dataset.mode;
    showToast(`${mode === 'ai' ? 'AI Auto Edit' : 'Manual Edit'} mode selected`, mode === 'ai' ? 'Use the assistant prompt to prepare creative direction.' : 'The timeline foundation is ready for manual workflow development.');
  }));
  const navDescriptions = {
    'Media Library': 'Central media browsing and project organization will be added in a later phase. Your current clips remain available in the editor’s Project Media panel.',
    'Style Profiles': 'Reusable style profiles will be available after reference analysis is implemented in Phase 3.',
    Settings: 'Application and project preferences are planned for a later phase.'
  };
  $$('.nav-item').forEach(button => button.addEventListener('click', () => {
    $$('.nav-item').forEach(item => {
      item.classList.remove('active');
      item.removeAttribute('aria-current');
    });
    button.classList.add('active');
    button.setAttribute('aria-current', 'page');
    const notice = $('#navNotice');
    if (button.dataset.nav === 'Editor') {
      notice.hidden = true;
    } else {
      $('#navNoticeTitle').textContent = `${button.dataset.nav} — coming soon`;
      $('#navNoticeText').textContent = navDescriptions[button.dataset.nav] || 'This section is planned for a later phase.';
      notice.hidden = false;
    }
    $('#sidebar').classList.remove('open');
    $('#mobileMenu').setAttribute('aria-expanded', 'false');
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
    const selectedItem = timelineItems.find(item => item.id === selectedTimelineId);
    if (!selectedItem) return showToast('Select a timeline clip first', 'Choose a timeline instance to edit.', 'error');
    if (action === 'delete') {
      const index = timelineItems.findIndex(item => item.id === selectedItem.id);
      if (index >= 0) timelineItems.splice(index, 1);
      selectedTimelineId = null;
      // Timeline deletion owns only this instance. Keep source selection, preview and its URL intact.
      renderTimeline();
      showToast('Timeline instance removed', 'The source clip remains in Project Media and can be added again.'); return;
    }
    if (action === 'duplicate') {
      const duplicate = { id: makeId(), sourceId: selectedItem.sourceId, kind: 'duplicate', duplicateOf: selectedItem.id };
      timelineItems.push(duplicate);
      selectedTimelineId = duplicate.id;
      renderTimeline();
      showToast('Timeline instance duplicated', 'This is another reference to the same source media; no file was copied.'); return;
    }
    showToast(`${action === 'split' ? 'Split' : 'Trim'} is planned for Phase 5`, 'Precise clip editing is not connected in this prototype.');
  }));

  const exportDialog = $('#exportDialog');
  $('#exportTop').addEventListener('click', () => exportDialog.showModal());
  $('#dialogExport').addEventListener('click', () => showToast('Export is not connected yet', 'Local rendering is planned for a later phase.'));
  $('#mobileMenu').addEventListener('click', event => {
    const isOpen = $('#sidebar').classList.toggle('open');
    event.currentTarget.setAttribute('aria-expanded', String(isOpen));
  });
  $('#helpButton').addEventListener('click', () => showToast('FrameLab help', 'Use Project Media to import clips. Select a clip to preview it and add its source to the timeline.'));
  $('#newProjectButton').addEventListener('click', () => showToast('Project creation is coming soon', 'This Phase 1 workspace supports the current Untitled project only.'));
  $('#currentProjectButton').addEventListener('click', () => showToast('Current project', 'Project switching and persistent project folders are planned for Phase 2.'));
  $('#previewMute').addEventListener('click', event => {
    preview.muted = !preview.muted;
    const button = event.currentTarget;
    button.textContent = preview.muted ? 'U' : 'M';
    button.title = preview.muted ? 'Unmute preview' : 'Mute preview';
    button.setAttribute('aria-label', button.title);
    button.setAttribute('aria-pressed', String(preview.muted));
  });
  preview.addEventListener('error', () => {
    if (selectedClipId) showToast('Video preview unavailable', 'This browser could not decode the selected clip. The source remains in Project Media.', 'error');
  });
  $('#previewFit').addEventListener('click', () => showToast('Preview uses contained aspect ratio', 'Your source video keeps its original dimensions.'));
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      $('#sidebar').classList.remove('open');
      $('#mobileMenu').setAttribute('aria-expanded', 'false');
    }
  });
  window.addEventListener('beforeunload', () => urls.forEach(url => URL.revokeObjectURL(url)));
})();
