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
  let activeStyleProfile = null;
  let activeEditJob = null;
  let editPollTimer = null;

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
      const title = document.createElement('span'); title.className = 'timeline-clip-title';
      const scoreTag = typeof item.score === 'number' ? ` ★${item.score.toFixed(2)}` : '';
      title.textContent = item.duration ? `${item.original_name || clip.file.name} (${item.source_start}s–${item.source_end}s)${scoreTag}` : clip.file.name;
      if (item.reason) block.title = item.reason;
      block.append(title);
      block.addEventListener('click', () => {
        selectedTimelineId = item.id;
        selectedClipId = clip.id;
        setPreviewClip(clip);
        renderClips();
        renderTimeline();
        updateSegmentInspector();
      });
      lane.append(block);
    });
    updateSegmentInspector();
  }
  function updateSegmentInspector() {
    const bar = $('#segInspector');
    if (!bar) return;
    const item = timelineItems.find(i => i.id === selectedTimelineId);
    if (!item || !item.clip_file) { bar.hidden = true; return; }
    bar.hidden = false;
    $('#segInspName').textContent = item.original_name || item.clip_file;
    $('#segStartInput').value = String(item.source_start ?? 0);
    $('#segEndInput').value = String(item.source_end ?? item.duration ?? 2);
    $('#segTransitionSelect').value = item.transition || 'clean-cut';
    $('#segInspScore').textContent = typeof item.score === 'number' ? `Score ${item.score.toFixed(2)} · ${item.reason || ''}` : '';
  }
  $('#segApplyBtn')?.addEventListener('click', () => {
    const item = timelineItems.find(i => i.id === selectedTimelineId);
    if (!item) return;
    const s = Math.max(0, Number($('#segStartInput').value || 0));
    const e = Math.max(s + 0.2, Number($('#segEndInput').value || s + 0.2));
    item.source_start = Number(s.toFixed(2));
    item.source_end = Number(e.toFixed(2));
    item.duration = Number((e - s).toFixed(2));
    item.transition = $('#segTransitionSelect').value;
    renderTimeline();
    showToast('Segment updated', `${item.original_name}: ${item.source_start}s–${item.source_end}s (${item.transition})`);
  });
  renderReferences();
  $('#addClipsButton').addEventListener('click', () => rawInput.click());
  $('#browseButton').addEventListener('click', () => rawInput.click());
  rawInput.addEventListener('change', () => { addRawFiles(rawInput.files); rawInput.value = ''; });
  const dropzone = $('#dropzone');
  dropzone.addEventListener('click', event => { if (!event.target.closest('button')) rawInput.click(); });
  for (const eventName of ['dragenter', 'dragover']) dropzone.addEventListener(eventName, event => { event.preventDefault(); dropzone.classList.add('dragover'); });
  for (const eventName of ['dragleave', 'drop']) dropzone.addEventListener(eventName, event => { event.preventDefault(); dropzone.classList.remove('dragover'); });
  dropzone.addEventListener('drop', event => addRawFiles(event.dataTransfer.files));

  $('#analyseButton').addEventListener('click', async () => {
    const selectedRefs = refs.filter(Boolean);
    if (!selectedRefs.length) return showToast('Add at least 1 reference video', 'Upload 1 to 5 reference videos first.', 'error');
    const btn = $('#analyseButton');
    btn.disabled = true;
    btn.textContent = 'Analysing…';
    try {
      const fd = new FormData();
      selectedRefs.forEach(file => fd.append('references', file));
      const res = await fetch(vcApiUrl('/api/style/analyse'), { method: 'POST', body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `Analysis failed (${res.status})`);
      applyStyleProfileToEditor(data);
      showToast('Style profile created', `${data.pacing.label} pacing · ${data.pacing.target_shot_duration}s shots · ${data.reference_count} ref${data.reference_count === 1 ? '' : 's'}.`);
    } catch (err) {
      showToast('Style analysis failed', err.message, 'error');
    } finally {
      btn.disabled = false;
      btn.innerHTML = '✦ &nbsp;Analyse style <span class="button-arrow">→</span>';
    }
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
    const target = button.dataset.nav;
    const notice = $('#navNotice');
    const editorView = $('#editorView');
    const aiView = $('#aiCreationView');
    const spView = $('#styleProfilesView');
    if (target === 'AI Video Creation') {
      if (editorView) editorView.hidden = true;
      if (spView) spView.hidden = true;
      if (aiView) aiView.hidden = false;
      notice.hidden = true;
      loadVideoCreationOptions();
      loadVideoCreationJobs();
    } else if (target === 'Style Profiles') {
      if (editorView) editorView.hidden = true;
      if (aiView) aiView.hidden = true;
      if (spView) spView.hidden = false;
      notice.hidden = true;
      loadStyleProfiles();
    } else if (target === 'Editor') {
      if (editorView) editorView.hidden = false;
      if (aiView) aiView.hidden = true;
      if (spView) spView.hidden = true;
      notice.hidden = true;
    } else {
      if (editorView) editorView.hidden = false;
      if (aiView) aiView.hidden = true;
      if (spView) spView.hidden = true;
      $('#navNoticeTitle').textContent = `${target} — coming soon`;
      $('#navNoticeText').textContent = navDescriptions[target] || 'This section is planned for a later phase.';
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
  $('#generateButton').addEventListener('click', async () => {
    if (!clips.length) return showToast('Add raw footage to continue', 'Import at least one source clip first.', 'error');
    if (!activeStyleProfile) return showToast('Select or create a style profile', 'Upload 1–5 reference videos and click Analyse style, or open Style Profiles.', 'error');
    const btn = $('#generateButton');
    btn.disabled = true;
    btn.textContent = 'Planning…';
    try {
      const fd = new FormData();
      fd.append('profile_id', activeStyleProfile.profile_id);
      clips.forEach(c => fd.append('raw_clips', c.file));
      const res = await fetch(vcApiUrl('/api/style/edits/plan'), { method: 'POST', body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `Edit planning failed (${res.status})`);
      activeEditJob = data;
      // Populate V1 timeline with editable style-driven segments
      timelineItems.length = 0;
      (data.segments || []).forEach(seg => {
        const matchClip = clips.find(c => c.file.name === seg.original_name) || clips[0];
        timelineItems.push({
          id: makeId(),
          sourceId: matchClip.id,
          kind: 'source',
          clip_file: seg.clip_file,
          original_name: seg.original_name,
          source_start: seg.source_start,
          source_end: seg.source_end,
          duration: seg.duration,
          transition: seg.transition,
          transition_duration: seg.transition_duration ?? 0.35,
          score: seg.score,
          reason: seg.reason,
        });
      });
      selectedTimelineId = timelineItems[0]?.id || null;
      renderTimeline();
      const statusEl = $('#exportStatus');
      if (statusEl) statusEl.innerHTML = `<span class="status-dot"></span> Ready to export ${data.segments.length} segments (${data.total_duration}s)`;
      const arSel = $('#exportAspect');
      if (arSel && data.aspect_ratio) arSel.value = data.aspect_ratio;
      showToast('Edit plan generated', `${data.segments.length} editable clips placed on V1 (${data.total_duration}s). Click Export to render.`);
    } catch (err) {
      showToast('Could not generate edit plan', err.message, 'error');
    } finally {
      btn.disabled = false;
      btn.innerHTML = '✦ &nbsp;Generate edit';
    }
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
    if (action === 'move-left' || action === 'move-right') {
      const idx = timelineItems.findIndex(item => item.id === selectedItem.id);
      const next = action === 'move-left' ? idx - 1 : idx + 1;
      if (idx < 0 || next < 0 || next >= timelineItems.length) return showToast('Cannot move further', '', 'error');
      const [moved] = timelineItems.splice(idx, 1);
      timelineItems.splice(next, 0, moved);
      renderTimeline();
      showToast('Segment reordered', `Moved to position ${next + 1} of ${timelineItems.length}.`); return;
    }
    if (action === 'duplicate') {
      const duplicate = {
        ...selectedItem,
        id: makeId(),
        kind: 'duplicate',
        duplicateOf: selectedItem.id,
      };
      timelineItems.push(duplicate);
      selectedTimelineId = duplicate.id;
      renderTimeline();
      showToast('Timeline instance duplicated', 'Copied segment trim and metadata so it exports in the edited timeline.'); return;
    }
    showToast(`${action === 'split' ? 'Split' : 'Trim'} is planned for Phase 5`, 'Precise clip editing is not connected in this prototype.');
  }));

  const exportDialog = $('#exportDialog');
  $('#exportTop').addEventListener('click', () => exportDialog.showModal());
  $('#dialogExport').addEventListener('click', async () => {
    if (!activeEditJob) return showToast('Generate an edit plan first', 'Analyse a reference style and click Generate edit.', 'error');
    const btn = $('#dialogExport');
    const statusEl = $('#exportStatus');
    const dlEl = $('#dialogDownload');
    btn.disabled = true;
    if (dlEl) dlEl.hidden = true;
    if (statusEl) statusEl.innerHTML = '<span class="status-dot"></span> Queuing export render…';
    try {
      const segments = timelineItems.filter(i => i.clip_file).map(i => ({
        clip_file: i.clip_file,
        source_start: i.source_start ?? 0,
        source_end: i.source_end ?? (i.duration || 3),
        transition: i.transition || 'clean-cut',
        transition_duration: i.transition_duration ?? 0.35,
        score: i.score,
        reason: i.reason || '',
      }));
      const res = await fetch(vcApiUrl(`/api/style/edits/${activeEditJob.edit_id}/render`), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          segments: segments.length ? segments : undefined,
          aspect_ratio: $('#exportAspect')?.value || activeEditJob.aspect_ratio,
          resolution: $('#exportResolution')?.value || '1080p',
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `Render failed (${res.status})`);
      activeEditJob = data;
      if (editPollTimer) window.clearInterval(editPollTimer);
      editPollTimer = window.setInterval(async () => {
        try {
          const pollRes = await fetch(vcApiUrl(`/api/style/edits/${activeEditJob.edit_id}`));
          if (!pollRes.ok) return;
          const job = await pollRes.json();
          activeEditJob = job;
          if (statusEl) statusEl.innerHTML = `<span class="status-dot"></span> ${job.stage} (${job.progress}%)`;
          if (job.status === 'completed' && job.output) {
            window.clearInterval(editPollTimer);
            editPollTimer = null;
            btn.disabled = false;
            if (dlEl) {
              dlEl.href = vcApiUrl(job.output.download_url);
              dlEl.setAttribute('download', job.output.filename);
              dlEl.hidden = false;
            }
            preview.src = vcApiUrl(job.output.preview_url);
            preview.hidden = false;
            $('.preview-empty').hidden = true;
            $('#previewFilename').textContent = job.output.filename;
            showToast('Export complete', `${job.output.width}×${job.output.height} · ${job.output.duration}s`);
          } else if (job.status === 'failed') {
            window.clearInterval(editPollTimer);
            editPollTimer = null;
            btn.disabled = false;
            showToast('Export failed', job.error || 'See server logs.', 'error');
          }
        } catch (err) {
          if (statusEl) statusEl.textContent = 'Connection interrupted; retrying export status…';
          console.warn('Could not poll style export status:', err.message);
        }
      }, 1500);
    } catch (err) {
      btn.disabled = false;
      if (statusEl) statusEl.textContent = err.message;
      showToast('Export failed', err.message, 'error');
    }
  });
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

  // ── AI Video Creation Module (connected to FastAPI + Motion Educator) ────
  function resolveApiBase() {
    if (window.FRAMELAB_API_BASE) return String(window.FRAMELAB_API_BASE).replace(/\/$/, '');
    if (location.protocol === 'file:' || location.origin === 'null') return 'http://127.0.0.1:8000';
    if (location.port === '8000') return '';
    // VS Code Live Server (5500), Vite (5173), or other local frontend dev servers
    if (location.hostname === '127.0.0.1' || location.hostname === 'localhost') return 'http://127.0.0.1:8000';
    return '';
  }
  const API_BASE = resolveApiBase();
  let vcOptionsLoaded = false;
  let vcVoices = [];
  let vcMediaFiles = [];
  let vcPollTimer = null;

  function vcApiUrl(path) {
    return `${API_BASE}${path}`;
  }

  function vcRenderVoices() {
    const langSel = $('#vcLanguage');
    const voiceSel = $('#vcVoice');
    if (!langSel || !voiceSel) return;
    const lang = langSel.value;
    const filtered = vcVoices.filter(v => v.language === lang);
    voiceSel.replaceChildren();
    filtered.forEach(v => {
      const opt = document.createElement('option');
      opt.value = v.id;
      opt.textContent = v.label;
      voiceSel.append(opt);
    });
  }

  function vcRenderMediaChips() {
    const host = $('#vcMediaChips');
    if (!host) return;
    host.replaceChildren();
    if (!vcMediaFiles.length) {
      const hint = document.createElement('span');
      hint.className = 'vc-muted-hint';
      hint.textContent = 'No media uploaded — animated template visuals will be used. Videos contribute extracted key frames.';
      host.append(hint);
      return;
    }
    vcMediaFiles.forEach((file, idx) => {
      const chip = document.createElement('span');
      chip.className = 'vc-chip';
      chip.append(document.createTextNode(file.name));
      const rm = document.createElement('button');
      rm.type = 'button';
      rm.textContent = '×';
      rm.setAttribute('aria-label', `Remove ${file.name}`);
      rm.addEventListener('click', () => {
        vcMediaFiles.splice(idx, 1);
        vcRenderMediaChips();
      });
      chip.append(rm);
      host.append(chip);
    });
  }

  async function loadVideoCreationOptions() {
    if (vcOptionsLoaded) return;
    const badge = $('#vcEngineBadge');
    try {
      const res = await fetch(vcApiUrl('/api/video-creation/options'));
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      vcVoices = data.voices || [];

      const langSel = $('#vcLanguage');
      if (langSel && data.languages?.length) {
        langSel.replaceChildren();
        data.languages.forEach(l => {
          const opt = document.createElement('option');
          opt.value = l.id;
          opt.textContent = l.label;
          langSel.append(opt);
        });
      }
      vcRenderVoices();

      const tmplSel = $('#vcTemplate');
      if (tmplSel && data.templates?.length) {
        tmplSel.replaceChildren();
        data.templates.forEach(t => {
          const opt = document.createElement('option');
          opt.value = t.key;
          opt.textContent = `${t.name} (${t.medium}${t.status === 'concept' ? ' · Concept' : ''})`;
          if (t.key === 'glass') opt.selected = true;
          tmplSel.append(opt);
        });
      }

      const arSel = $('#vcAspectRatio');
      if (arSel && data.aspect_ratios?.length) {
        arSel.replaceChildren();
        data.aspect_ratios.forEach(ar => {
          const opt = document.createElement('option');
          opt.value = ar.id;
          opt.textContent = ar.label;
          arSel.append(opt);
        });
      }

      const note = $('#vcProviderNote');
      if (note) {
        note.textContent = data.ai_script_configured
          ? `AI script provider (${data.ai_script_provider}) detected. Edit your script and render locally.`
          : 'No external LLM API key configured — enter your narration script directly for real Edge TTS + Motion Educator rendering.';
      }
      if (badge) {
        badge.classList.toggle('offline', !data.engine_available);
        badge.innerHTML = `<span class="status-dot"></span><span>${data.engine_available ? 'Motion Educator ready' : 'Engine incomplete'}</span>`;
        if (!data.engine_available && data.engine_health?.message) {
          badge.title = data.engine_health.message;
        }
      }
      const aiHint = $('#vcAiScriptHint');
      if (aiHint) {
        if (data.ai_script_configured) {
          aiHint.hidden = true;
        } else {
          aiHint.textContent = 'No AI script provider configured (GEMINI_API_KEY / OPENAI_API_KEY). Enter your script manually — real narration and rendering still work.';
          aiHint.hidden = false;
        }
      }
      vcOptionsLoaded = true;
    } catch {
      if (badge) {
        badge.classList.add('offline');
        badge.innerHTML = '<span class="status-dot"></span><span>Backend offline</span>';
      }
    }
  }

  function vcShowJobState(job) {
    if (!job) return;
    const pill = $('#vcStatusPill');
    const stage = $('#vcStageText');
    const pct = $('#vcProgressPct');
    const fill = $('#vcProgressFill');
    const jobIdEl = $('#vcJobId');
    const outMeta = $('#vcOutputMeta');
    const errBox = $('#vcErrorBox');
    const logOut = $('#vcLogOutput');
    const previewVideo = $('#vcPreviewVideo');
    const previewEmpty = $('#vcPreviewEmpty');
    const dlBtn = $('#vcDownloadBtn');
    const genBtn = $('#vcGenerateBtn');

    if (pill) pill.textContent = job.status ? job.status.toUpperCase() : 'IDLE';
    if (stage) stage.textContent = job.stage || 'Working…';
    if (pct) pct.textContent = `${job.progress ?? 0}%`;
    if (fill) fill.style.width = `${job.progress ?? 0}%`;
    if (jobIdEl) jobIdEl.textContent = `Job: ${job.job_id}`;
    if (logOut && Array.isArray(job.logs)) logOut.textContent = job.logs.join('\n');

    if (job.error) {
      if (errBox) { errBox.textContent = job.error; errBox.hidden = false; }
    } else if (errBox) {
      errBox.hidden = true;
      errBox.textContent = '';
    }

    if (job.status === 'completed' && job.output) {
      if (outMeta) {
        const mb = (job.output.size_bytes / (1024 * 1024)).toFixed(2);
        const delta = Number(job.output.duration_difference_sec || 0);
        outMeta.textContent = `${job.output.width}×${job.output.height} · requested ${job.output.requested_duration_sec}s · rendered ${job.output.duration}s (${delta >= 0 ? '+' : ''}${delta}s) · ${mb} MB`;
      }
      if (previewVideo && previewEmpty) {
        const pUrl = vcApiUrl(job.output.preview_url);
        if (previewVideo.dataset.jobId !== job.job_id) {
          previewVideo.src = pUrl;
          previewVideo.dataset.jobId = job.job_id;
          previewVideo.load();
        }
        previewVideo.hidden = false;
        previewEmpty.hidden = true;
      }
      if (dlBtn) {
        dlBtn.href = vcApiUrl(job.output.download_url);
        dlBtn.setAttribute('download', job.output.filename || `framelab-${job.job_id}.mp4`);
        dlBtn.classList.remove('disabled');
        dlBtn.setAttribute('aria-disabled', 'false');
      }
      if (genBtn) genBtn.disabled = false;
    } else if (job.status === 'failed') {
      if (genBtn) genBtn.disabled = false;
    }
  }

  function vcStartPolling(jobId) {
    if (vcPollTimer) window.clearInterval(vcPollTimer);
    const poll = async () => {
      try {
        const res = await fetch(vcApiUrl(`/api/video-creation/jobs/${jobId}`));
        if (!res.ok) return;
        const job = await res.json();
        vcShowJobState(job);
        if (job.status === 'completed' || job.status === 'failed') {
          window.clearInterval(vcPollTimer);
          vcPollTimer = null;
          loadVideoCreationJobs();
          if (job.status === 'completed') {
            showToast('Video generated successfully', `${job.output.width}×${job.output.height} · ${job.output.duration}s`);
          } else {
            showToast('Video generation failed', job.error || 'Check processing log.', 'error');
          }
        }
      } catch {
        // Keep polling transiently
      }
    };
    poll();
    vcPollTimer = window.setInterval(poll, 2000);
  }

  async function loadVideoCreationJobs() {
    const list = $('#vcHistoryList');
    if (!list) return;
    try {
      const res = await fetch(vcApiUrl('/api/video-creation/jobs'));
      if (!res.ok) return;
      const data = await res.json();
      const jobs = data.jobs || [];
      list.replaceChildren();
      if (!jobs.length) {
        const empty = document.createElement('div');
        empty.className = 'media-empty';
        empty.textContent = 'No generated videos yet.';
        list.append(empty);
        return;
      }
      jobs.forEach(job => {
        const row = document.createElement('div');
        row.className = 'vc-history-row';
        const info = document.createElement('div');
        info.className = 'vc-history-info';
        const title = document.createElement('strong');
        title.textContent = job.params?.topic || job.job_id;
        const meta = document.createElement('small');
        const parts = [job.status.toUpperCase(), job.params?.aspect_ratio, job.params?.language?.toUpperCase(), job.params?.template];
        if (job.output?.duration) parts.push(`${job.output.duration}s`);
        meta.textContent = parts.filter(Boolean).join(' · ');
        info.append(title, meta);

        const actions = document.createElement('div');
        actions.className = 'vc-history-actions';
        if (job.status === 'completed' && job.output) {
          const loadBtn = document.createElement('button');
          loadBtn.type = 'button';
          loadBtn.className = 'button button-quiet';
          loadBtn.textContent = 'Preview';
          loadBtn.addEventListener('click', () => vcShowJobState(job));
          const dl = document.createElement('a');
          dl.className = 'button button-quiet';
          dl.href = vcApiUrl(job.output.download_url);
          dl.setAttribute('download', job.output.filename || `framelab-${job.job_id}.mp4`);
          dl.textContent = '↓ MP4';
          actions.append(loadBtn, dl);
        } else if (job.status === 'running' || job.status === 'queued') {
          const trackBtn = document.createElement('button');
          trackBtn.type = 'button';
          trackBtn.className = 'button button-quiet';
          trackBtn.textContent = 'Track';
          trackBtn.addEventListener('click', () => vcStartPolling(job.job_id));
          actions.append(trackBtn);
        }
        row.append(info, actions);
        list.append(row);
      });
    } catch {
      // Backend may be offline
    }
  }

  function vcRequestedDuration() {
    const select = $('#vcDuration');
    const value = select?.value === 'custom' ? Number($('#vcCustomDuration')?.value) : Number(select?.value || 30);
    if (!Number.isInteger(value) || value < 15 || value > 600) throw new Error('Choose a duration from 15 to 600 seconds.');
    return value;
  }
  function vcUpdateDurationWarning() {
    const box = $('#vcDurationWarning');
    if (!box) return;
    try {
      const requested = vcRequestedDuration();
      const words = ($('#vcScript')?.value || '').trim().split(/\s+/).filter(Boolean).length;
      const estimate = words / 2.3;
      if (words && Math.abs(estimate - requested) > Math.max(8, requested * 0.2)) {
        box.textContent = `The script is estimated at about ${Math.round(estimate)} seconds for a ${requested}-second request. The video follows the narration length; it will not be stretched.`;
        box.hidden = false;
      } else box.hidden = true;
    } catch (err) {
      box.textContent = err.message;
      box.hidden = false;
    }
  }
  $('#vcDuration')?.addEventListener('change', () => {
    const custom = $('#vcCustomDuration');
    if (custom) custom.hidden = $('#vcDuration').value !== 'custom';
    vcUpdateDurationWarning();
  });
  $('#vcCustomDuration')?.addEventListener('input', vcUpdateDurationWarning);
  $('#vcLanguage')?.addEventListener('change', vcRenderVoices);
  $('#vcScript')?.addEventListener('input', event => {
    const text = event.target.value.trim();
    const words = text ? text.split(/\s+/).length : 0;
    const est = Math.round(words / 2.3);
    const meta = $('#vcScriptMeta');
    if (meta) meta.textContent = `${words} word${words === 1 ? '' : 's'} · ~${est}s`;
    vcUpdateDurationWarning();
  });
  $('#vcMediaBrowse')?.addEventListener('click', () => $('#vcMediaInput')?.click());
  $('#vcMediaInput')?.addEventListener('change', event => {
    const picked = [...(event.target.files || [])];
    if (picked.length) {
      vcMediaFiles.push(...picked);
      vcRenderMediaChips();
    }
    event.target.value = '';
  });
  $('#vcRefreshJobsBtn')?.addEventListener('click', loadVideoCreationJobs);
  $('#vcDraftScriptBtn')?.addEventListener('click', async () => {
    const topic = $('#vcTopic')?.value.trim() || '';
    if (!topic) return showToast('Enter a video topic first', 'Type a topic before drafting a script.', 'error');
    const btn = $('#vcDraftScriptBtn');
    const hint = $('#vcAiScriptHint');
    if (btn) btn.disabled = true;
    try {
      const res = await fetch(vcApiUrl('/api/video-creation/draft-script'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          topic,
          language: $('#vcLanguage')?.value || 'en',
          target_duration_sec: vcRequestedDuration(),
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `Draft failed (${res.status})`);
      const scriptEl = $('#vcScript');
      if (scriptEl) {
        scriptEl.value = data.script;
        scriptEl.dispatchEvent(new Event('input'));
      }
      if (hint) {
        hint.textContent = `Drafted with ${data.provider} (${data.word_count} words). Review and edit before generating.`;
        hint.hidden = false;
      }
      showToast('Script drafted', `Generated via ${data.provider}.`);
    } catch (err) {
      if (hint) {
        hint.textContent = err.message;
        hint.hidden = false;
      }
      showToast('AI script unavailable', err.message, 'error');
    } finally {
      if (btn) btn.disabled = false;
    }
  });
  $('#vcGenerateBtn')?.addEventListener('click', async () => {
    const topic = $('#vcTopic')?.value.trim() || '';
    const script = $('#vcScript')?.value.trim() || '';
    if (!topic) return showToast('Enter a video topic', 'Add a short title for your video.', 'error');
    if (!script) return showToast('Enter a narration script', 'Write the text that will be narrated.', 'error');

    let requestedDuration;
    try { requestedDuration = vcRequestedDuration(); }
    catch (err) { return showToast('Invalid duration', err.message, 'error'); }

    const fd = new FormData();
    fd.append('topic', topic);
    fd.append('script', script);
    fd.append('aspect_ratio', $('#vcAspectRatio')?.value || '16:9');
    fd.append('language', $('#vcLanguage')?.value || 'en');
    fd.append('voice', $('#vcVoice')?.value || 'en-US-AriaNeural');
    fd.append('template', $('#vcTemplate')?.value || 'glass');
    fd.append('include_music', String(Boolean($('#vcMusic')?.checked)));
    fd.append('include_text_overlays', String(Boolean($('#vcTextOverlays')?.checked)));
    fd.append('target_duration_sec', String(requestedDuration));
    vcMediaFiles.forEach(file => fd.append('media', file));

    const genBtn = $('#vcGenerateBtn');
    if (genBtn) genBtn.disabled = true;
    try {
      const res = await fetch(vcApiUrl('/api/video-creation/jobs'), { method: 'POST', body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
      vcShowJobState(data);
      vcStartPolling(data.job_id);
      showToast('Generation started', `Job ${data.job_id} is running.`);
    } catch (err) {
      if (genBtn) genBtn.disabled = false;
      showToast('Could not start generation', err.message, 'error');
    }
  });

  // ── Phase 2: Style Profiles view & Editor card helpers ───────────────────
  function applyStyleProfileToEditor(profile) {
    activeStyleProfile = profile;
    const empty = $('#profileEmpty');
    const loaded = $('#profileLoaded');
    if (empty) empty.hidden = true;
    if (loaded) loaded.hidden = false;
    if ($('#activeProfileName')) $('#activeProfileName').textContent = profile.name;

    const metrics = $('#activeProfileMetrics');
    if (metrics) {
      metrics.replaceChildren();
      const pills = [
        `${profile.pacing?.label || 'balanced'} pacing`,
        `${profile.pacing?.target_shot_duration ?? 3}s/shot`,
        `${profile.pacing?.cuts_per_min ?? 0} cuts/min`,
        `${profile.aspect_ratio || '9:16'}`,
        profile.color_grade?.warmth ? `${profile.color_grade.warmth} tone` : null,
        profile.audio?.avg_bpm ? `${profile.audio.avg_bpm} BPM` : null,
      ].filter(Boolean);
      pills.forEach(txt => {
        const span = document.createElement('span');
        span.className = 'profile-metric';
        span.textContent = txt;
        metrics.append(span);
      });
    }

    const swatches = $('#activeProfileSwatches');
    if (swatches) {
      swatches.replaceChildren();
      (profile.color_grade?.palette || []).slice(0, 6).forEach(hex => {
        const sw = document.createElement('span');
        sw.className = 'profile-swatch';
        sw.style.background = hex;
        sw.title = hex;
        swatches.append(sw);
      });
    }

    const thumbs = $('#activeProfileThumbs');
    if (thumbs) {
      thumbs.replaceChildren();
      const allPreviews = (profile.references || []).flatMap(r => r.previews || []).slice(0, 3);
      allPreviews.forEach(url => {
        const img = document.createElement('img');
        img.src = vcApiUrl(url);
        img.alt = 'Reference frame preview';
        thumbs.append(img);
      });
    }
  }

  $('#openProfilesBtn')?.addEventListener('click', () => {
    $('[data-nav="Style Profiles"]')?.click();
  });
  $('#spRefreshBtn')?.addEventListener('click', loadStyleProfiles);

  async function loadStyleProfiles() {
    const list = $('#spList');
    if (!list) return;
    try {
      const res = await fetch(vcApiUrl('/api/style/profiles'));
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const profiles = data.profiles || [];
      list.replaceChildren();
      if (!profiles.length) {
        const empty = document.createElement('div');
        empty.className = 'media-empty';
        empty.textContent = 'No saved style profiles yet. Upload 1–5 reference videos in the Editor and click Analyse style.';
        list.append(empty);
        return;
      }
      profiles.forEach(p => {
        const card = document.createElement('div');
        card.className = 'sp-card';
        const head = document.createElement('div');
        head.className = 'sp-card-head';
        const titleWrap = document.createElement('div');
        const strong = document.createElement('strong');
        strong.textContent = p.name;
        const small = document.createElement('small');
        small.textContent = `${p.reference_count} ref(s) · ${p.aspect_ratio} · ${p.pacing?.label} · ${p.pacing?.target_shot_duration}s/shot · ${p.color_grade?.warmth}`;
        titleWrap.append(strong, small);

        const actions = document.createElement('div');
        actions.className = 'sp-card-actions';
        const applyBtn = document.createElement('button');
        applyBtn.type = 'button';
        applyBtn.className = 'button button-primary';
        applyBtn.textContent = 'Apply to Editor';
        applyBtn.addEventListener('click', () => {
          applyStyleProfileToEditor(p);
          $('[data-nav="Editor"]')?.click();
          showToast('Style profile applied', p.name);
        });
        const delBtn = document.createElement('button');
        delBtn.type = 'button';
        delBtn.className = 'button button-quiet';
        delBtn.textContent = 'Delete';
        delBtn.addEventListener('click', async () => {
          await fetch(vcApiUrl(`/api/style/profiles/${p.profile_id}`), { method: 'DELETE' });
          if (activeStyleProfile?.profile_id === p.profile_id) activeStyleProfile = null;
          loadStyleProfiles();
          showToast('Style profile deleted');
        });
        actions.append(applyBtn, delBtn);
        head.append(titleWrap, actions);

        const thumbs = document.createElement('div');
        thumbs.className = 'sp-thumbs';
        (p.references || []).flatMap(r => r.previews || []).slice(0, 6).forEach(u => {
          const img = document.createElement('img');
          img.src = vcApiUrl(u);
          img.alt = 'Reference frame';
          thumbs.append(img);
        });

        const grid = document.createElement('div');
        grid.className = 'sp-edit-grid';
        const nameInput = document.createElement('input');
        nameInput.value = p.name;
        const shotInput = document.createElement('input');
        shotInput.type = 'number'; shotInput.step = '0.2'; shotInput.min = '0.8'; shotInput.max = '15';
        shotInput.value = String(p.pacing?.target_shot_duration ?? 3);
        const pacingSel = document.createElement('select');
        ['fast', 'balanced', 'slow'].forEach(v => {
          const o = document.createElement('option'); o.value = v; o.textContent = v; if (v === p.pacing?.label) o.selected = true; pacingSel.append(o);
        });
        const arSel = document.createElement('select');
        ['9:16', '16:9', '1:1'].forEach(v => {
          const o = document.createElement('option'); o.value = v; o.textContent = v; if (v === p.aspect_ratio) o.selected = true; arSel.append(o);
        });
        const brightInput = document.createElement('input');
        brightInput.type = 'number'; brightInput.step = '0.02'; brightInput.min = '-0.3'; brightInput.max = '0.3';
        brightInput.value = String(p.color_grade?.brightness ?? 0);
        const satInput = document.createElement('input');
        satInput.type = 'number'; satInput.step = '0.05'; satInput.min = '0.5'; satInput.max = '2.0';
        satInput.value = String(p.color_grade?.saturation ?? 1);
        const warmthSel = document.createElement('select');
        ['warm', 'neutral', 'cool'].forEach(v => {
          const o = document.createElement('option'); o.value = v; o.textContent = v; if (v === (p.color_grade?.warmth || 'neutral')) o.selected = true; warmthSel.append(o);
        });
        const transSel = document.createElement('select');
        ['hard-cut', 'clean-cut', 'dissolve', 'fade-black', 'wipe-left'].forEach(v => {
          const o = document.createElement('option'); o.value = v; o.textContent = v; if (v === (p.transitions?.style || 'clean-cut')) o.selected = true; transSel.append(o);
        });
        const transDurInput = document.createElement('input');
        transDurInput.type = 'number'; transDurInput.step = '0.1'; transDurInput.min = '0'; transDurInput.max = '1';
        transDurInput.value = String(p.transitions?.duration ?? 0.35);

        const wrap = (lbl, el) => { const l = document.createElement('label'); l.textContent = lbl; l.append(el); return l; };
        grid.append(
          wrap('Profile name', nameInput),
          wrap('Aspect ratio', arSel),
          wrap('Pacing', pacingSel),
          wrap('Target shot (s)', shotInput),
          wrap('Brightness (-0.3..0.3)', brightInput),
          wrap('Saturation (0.5..2.0)', satInput),
          wrap('Warmth tone', warmthSel),
          wrap('Transition style', transSel),
          wrap('Transition dur (s)', transDurInput),
        );

        const saveBtn = document.createElement('button');
        saveBtn.type = 'button';
        saveBtn.className = 'button button-quiet';
        saveBtn.textContent = 'Save changes';
        saveBtn.addEventListener('click', async () => {
          const res = await fetch(vcApiUrl(`/api/style/profiles/${p.profile_id}`), {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              name: nameInput.value,
              aspect_ratio: arSel.value,
              pacing: { label: pacingSel.value, target_shot_duration: Number(shotInput.value) },
              color_grade: { brightness: Number(brightInput.value), saturation: Number(satInput.value), warmth: warmthSel.value },
              transitions: { style: transSel.value, duration: Number(transDurInput.value) },
            }),
          });
          if (!res.ok) return showToast('Could not save profile', '', 'error');
          const updated = await res.json();
          if (activeStyleProfile?.profile_id === updated.profile_id) applyStyleProfileToEditor(updated);
          loadStyleProfiles();
          showToast('Style profile saved', updated.name);
        });
        actions.prepend(saveBtn);

        card.append(head);
        if (thumbs.childNodes.length) card.append(thumbs);
        card.append(grid);
        list.append(card);
      });
    } catch {
      list.textContent = 'Could not load style profiles. Ensure the backend is running.';
    }
  }
})();
