(() => {
  'use strict';

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];

  function resolveApiBase() {
    if (window.FRAMELAB_API_BASE) return String(window.FRAMELAB_API_BASE).replace(/\/$/, '');
    if (location.protocol === 'file:' || location.origin === 'null') return 'http://127.0.0.1:8000';
    if (location.port === '8000') return '';
    if (location.hostname === '127.0.0.1' || location.hostname === 'localhost') return 'http://127.0.0.1:8000';
    return '';
  }
  const API = resolveApiBase();
  const apiUrl = (p) => `${API}${p}`;

  let project = null;
  let selectedClipId = null;
  let playhead = 0;
  let zoom = 100; // px per second = 40 * (zoom / 100)
  let playing = false;
  let playTimer = null;
  let exportPoll = null;
  const undoStack = [];
  const redoStack = [];

  const pxPerSec = () => 56 * (zoom / 100);
  const makeId = (p = 'clip') => `${p}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
  const fmtTime = (sec) => {
    const s = Math.max(0, Number(sec) || 0);
    const m = Math.floor(s / 60);
    const r = (s % 60).toFixed(1).padStart(4, '0');
    return `${String(m).padStart(2, '0')}:${r}`;
  };

  function toast(msg, detail = '', err = false) {
    const reg = $('#toastRegion');
    if (!reg) return;
    const t = document.createElement('div');
    t.className = `toast${err ? ' error' : ''}`;
    t.textContent = msg;
    if (detail) {
      const s = document.createElement('span');
      s.className = 'toast-sub';
      s.textContent = detail;
      t.append(s);
    }
    reg.append(t);
    setTimeout(() => t.remove(), 3800);
  }

  function snapshot() {
    if (!project) return;
    undoStack.push(JSON.stringify(project.clips));
    if (undoStack.length > 40) undoStack.shift();
    redoStack.length = 0;
  }

  function timelineDuration() {
    const clips = project?.clips || [];
    const maxEnd = clips.reduce((m, c) => Math.max(m, (c.timeline_start || 0) + (c.duration || 0)), 0);
    return Math.max(10, Math.ceil(maxEnd + 2));
  }

  async function refreshProjectList() {
    const sel = $('#mtOpenSelect');
    if (!sel) return;
    try {
      const res = await fetch(apiUrl('/api/projects'));
      if (!res.ok) return;
      const data = await res.json();
      sel.replaceChildren();
      const first = document.createElement('option');
      first.value = '';
      first.textContent = 'Open project…';
      sel.append(first);
      (data.projects || []).forEach(p => {
        const o = document.createElement('option');
        o.value = p.project_id;
        o.textContent = `${p.name} (${(p.clips || []).length} clips)`;
        if (project && p.project_id === project.project_id) o.selected = true;
        sel.append(o);
      });
    } catch {}
  }

  async function createNewProject() {
    try {
      const res = await fetch(apiUrl('/api/projects'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: $('#mtProjectName')?.value.trim() || 'Untitled Multi-Track Project',
          aspect_ratio: $('#mtAspect')?.value || '16:9',
          resolution: $('#mtRes')?.value || '720p',
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Could not create project');
      project = data;
      selectedClipId = null;
      undoStack.length = 0;
      redoStack.length = 0;
      playhead = 0;
      renderAll();
      refreshProjectList();
      toast('Project created', project.project_id);
    } catch (e) {
      toast('Could not create project', e.message, true);
    }
  }

  async function openProject(pid) {
    if (!pid) return;
    try {
      const res = await fetch(apiUrl(`/api/projects/${pid}`));
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Could not load project');
      project = data;
      selectedClipId = project.clips?.[0]?.id || null;
      undoStack.length = 0;
      redoStack.length = 0;
      playhead = 0;
      $('#mtProjectName').value = project.name || 'Untitled';
      $('#mtAspect').value = project.aspect_ratio || '16:9';
      $('#mtRes').value = project.resolution || '720p';
      renderAll();
      toast('Project opened', `${project.name} (${project.clips.length} clips)`);
    } catch (e) {
      toast('Could not open project', e.message, true);
    }
  }

  async function saveProject() {
    if (!project) return false;
    try {
      const res = await fetch(apiUrl(`/api/projects/${project.project_id}`), {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: $('#mtProjectName')?.value.trim() || project.name,
          aspect_ratio: $('#mtAspect')?.value || project.aspect_ratio,
          resolution: $('#mtRes')?.value || project.resolution,
          clips: project.clips,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Save failed');
      project = data;
      refreshProjectList();
      toast('Project saved', `${project.name} (${project.clips.length} clips)`);
      return true;
    } catch (e) {
      toast('Save failed', e.message, true);
      return false;
    }
  }

  function addAssetToTrack(asset, track, atTime = null) {
    if (!project) return;
    snapshot();
    const sameTrack = project.clips.filter(c => c.track === track);
    const endOfTrack = sameTrack.reduce((m, c) => Math.max(m, c.timeline_start + c.duration), 0);
    const dur = Math.max(0.5, Number(asset.duration) || 3.0);
    const clip = {
      id: makeId('clip'),
      asset_id: asset.id,
      label: asset.original_name,
      kind: asset.kind,
      track,
      timeline_start: atTime !== null ? Math.max(0, Number(atTime.toFixed(2))) : Number(endOfTrack.toFixed(2)),
      duration: Number(dur.toFixed(2)),
      source_start: 0,
      source_end: Number(dur.toFixed(2)),
      volume: 1.0,
      fade_in: 0,
      fade_out: 0,
      transition: 'none',
      transition_duration: 0.35,
      text: '',
      font_size: 42,
      color: '#ffffff',
    };
    project.clips.push(clip);
    selectedClipId = clip.id;
    renderAll();
  }

  function addTextClip(track) {
    if (!project) return toast('Create or open a project first', '', true);
    snapshot();
    const isTitle = track === 'T2';
    const clip = {
      id: makeId('txt'),
      asset_id: null,
      label: isTitle ? 'Title' : 'Caption',
      kind: 'text',
      track,
      timeline_start: Number(playhead.toFixed(2)),
      duration: 3.0,
      source_start: 0,
      source_end: 3.0,
      volume: 0,
      fade_in: 0,
      fade_out: 0,
      transition: 'none',
      transition_duration: 0.3,
      text: isTitle ? 'FrameLab Title' : 'Sample caption overlay',
      font_size: isTitle ? 48 : 30,
      color: '#ffffff',
    };
    project.clips.push(clip);
    selectedClipId = clip.id;
    renderAll();
    toast(isTitle ? 'Title added (T2)' : 'Caption added (T1)', 'Edit text in the Inspector.');
  }

  function renderAssets() {
    const list = $('#mtAssetList');
    if (!list) return;
    list.replaceChildren();
    const assets = project?.assets || [];
    if (!assets.length) {
      const empty = document.createElement('div');
      empty.className = 'media-empty';
      empty.textContent = 'Import video, image, or audio files. Drag onto any track.';
      list.append(empty);
      return;
    }
    assets.forEach(a => {
      const card = document.createElement('div');
      card.className = 'mt-asset-item';
      card.draggable = true;
      card.addEventListener('dragstart', e => {
        e.dataTransfer.setData('application/x-framelab-asset', a.id);
      });
      const title = document.createElement('strong');
      title.textContent = a.original_name;
      const info = document.createElement('small');
      info.textContent = `${a.kind.toUpperCase()} · ${a.duration}s${a.width ? ` · ${a.width}×${a.height}` : ''}`;
      const btns = document.createElement('div');
      btns.className = 'mt-asset-btns';
      const tracks = a.kind === 'audio' ? ['A1', 'A2', 'A3'] : ['V1', 'V2', 'V3'];
      tracks.forEach(tr => {
        const b = document.createElement('button');
        b.type = 'button';
        b.textContent = `+ ${tr}`;
        b.addEventListener('click', () => addAssetToTrack(a, tr));
        btns.append(b);
      });
      card.append(title, info, btns);
      list.append(card);
    });
  }

  function renderRulerAndTimeline() {
    const dur = timelineDuration();
    const pps = pxPerSec();
    const widthPx = Math.max(960, Math.ceil(dur * pps) + 60);
    const canvas = $('#mtTlCanvas');
    if (canvas) canvas.style.width = `${widthPx}px`;

    const ruler = $('#mtRuler');
    if (ruler) {
      ruler.replaceChildren();
      const step = dur > 30 ? 5 : 2;
      for (let t = 0; t <= dur; t += step) {
        const tick = document.createElement('span');
        tick.className = 'mt-tick';
        tick.style.left = `${t * pps}px`;
        tick.textContent = `${t}s`;
        ruler.append(tick);
      }
    }

    $$('.mt-lane').forEach(lane => lane.replaceChildren());
    (project?.clips || []).forEach(clip => {
      const lane = $(`.mt-lane[data-track="${clip.track}"]`);
      if (!lane) return;
      const el = document.createElement('button');
      el.type = 'button';
      const cls = clip.track.startsWith('A') ? ' audio' : (clip.track.startsWith('T') ? ' text' : '');
      el.className = `mt-clip${cls}${clip.id === selectedClipId ? ' selected' : ''}`;
      el.style.left = `${clip.timeline_start * pps}px`;
      el.style.width = `${Math.max(24, clip.duration * pps)}px`;
      el.textContent = clip.kind === 'text' ? (clip.text || clip.label) : clip.label;
      el.title = `${clip.label} (${clip.timeline_start}s → ${(clip.timeline_start + clip.duration).toFixed(2)}s)`;
      el.dataset.clipId = clip.id;

      el.addEventListener('click', (e) => {
        e.stopPropagation();
        selectedClipId = clip.id;
        renderRulerAndTimeline();
        renderInspector();
      });

      // Horizontal drag to reposition on track
      el.addEventListener('pointerdown', (e) => {
        if (e.button !== 0) return;
        const startX = e.clientX;
        const origStart = clip.timeline_start;
        let moved = false;
        const onMove = (ev) => {
          const dx = ev.clientX - startX;
          if (Math.abs(dx) > 4 && !moved) {
            moved = true;
            snapshot();
          }
          if (!moved) return;
          clip.timeline_start = Math.max(0, Number((origStart + dx / pps).toFixed(2)));
          el.style.left = `${clip.timeline_start * pps}px`;
        };
        const onUp = () => {
          window.removeEventListener('pointermove', onMove);
          window.removeEventListener('pointerup', onUp);
          if (moved) renderAll();
        };
        window.addEventListener('pointermove', onMove);
        window.addEventListener('pointerup', onUp);
      });

      lane.append(el);
    });

    const ph = $('#mtPlayhead');
    if (ph) ph.style.left = `${playhead * pps}px`;
    const scrub = $('#mtScrub');
    if (scrub) {
      scrub.max = String(dur);
      scrub.value = String(Math.min(dur, playhead));
    }
    const tc = $('#mtTimecode');
    if (tc) tc.textContent = `${fmtTime(playhead)} / ${fmtTime(dur)}`;
  }

  function renderInspector() {
    const empty = $('#mtInspEmpty');
    const form = $('#mtInspForm');
    const clip = (project?.clips || []).find(c => c.id === selectedClipId);
    if (!clip) {
      if (empty) empty.hidden = false;
      if (form) form.hidden = true;
      return;
    }
    if (empty) empty.hidden = true;
    if (form) form.hidden = false;
    $('#mtInspTitle').textContent = `[${clip.track}] ${clip.label}`;
    $('#mtInStart').value = String(clip.timeline_start);
    $('#mtInDur').value = String(clip.duration);
    $('#mtInSrcStart').value = String(clip.source_start ?? 0);
    $('#mtInSrcEnd').value = String(clip.source_end ?? clip.duration);
    $('#mtInVol').value = String(clip.volume ?? 1);
    $('#mtInTrans').value = clip.transition || 'none';
    $('#mtInFadeIn').value = String(clip.fade_in ?? 0);
    $('#mtInFadeOut').value = String(clip.fade_out ?? 0);
    const tp = $('#mtTextProps');
    if (tp) {
      tp.hidden = !clip.track.startsWith('T');
      if (!tp.hidden) {
        $('#mtInText').value = clip.text || '';
        $('#mtInFontSize').value = String(clip.font_size || 42);
        $('#mtInColor').value = clip.color || '#ffffff';
      }
    }
  }

  function updateMonitor() {
    const vid = $('#mtMonitorVideo');
    const img = $('#mtMonitorImg');
    const ov = $('#mtMonitorOverlay');
    const empty = $('#mtMonitorEmpty');
    const clips = project?.clips || [];
    const assets = Object.fromEntries((project?.assets || []).map(a => [a.id, a]));

    // Pick topmost active visual clip (V3 > V2 > V1)
    const activeV = ['V3', 'V2', 'V1']
      .flatMap(tr => clips.filter(c => c.track === tr && playhead >= c.timeline_start && playhead <= c.timeline_start + c.duration))
      [0];

    if (activeV) {
      const a = assets[activeV.asset_id];
      if (a?.kind === 'video') {
        img.hidden = true;
        empty.hidden = true;
        const srcUrl = apiUrl(a.url);
        if (vid.dataset.src !== srcUrl) {
          vid.src = srcUrl;
          vid.dataset.src = srcUrl;
        }
        const targetT = Math.max(0, (activeV.source_start || 0) + (playhead - activeV.timeline_start));
        if (Math.abs(vid.currentTime - targetT) > 0.25) {
          try { vid.currentTime = targetT; } catch {}
        }
        vid.hidden = false;
      } else if (a?.kind === 'image') {
        vid.hidden = true;
        empty.hidden = true;
        img.src = apiUrl(a.url);
        img.hidden = false;
      }
    } else if (!vid.dataset.exportActive) {
      vid.hidden = true;
      img.hidden = true;
      empty.hidden = false;
    }

    const activeT = clips.find(c => c.track.startsWith('T') && playhead >= c.timeline_start && playhead <= c.timeline_start + c.duration && c.text);
    if (activeT) {
      ov.textContent = activeT.text;
      ov.hidden = false;
    } else {
      ov.hidden = true;
    }
  }

  function renderAll() {
    renderAssets();
    renderRulerAndTimeline();
    renderInspector();
    updateMonitor();
  }

  function stopPlayback() {
    playing = false;
    if (playTimer) { clearInterval(playTimer); playTimer = null; }
    const b = $('#mtPlayBtn');
    if (b) b.textContent = '▶ Play';
  }

  let suppressAutoCreate = false;
  // Wire nav hook so opening Multi-Track Studio initializes cleanly
  $$('.nav-item').forEach(btn => {
    btn.addEventListener('click', () => {
      const mtView = $('#multitrackView');
      if (!mtView) return;
      if (btn.dataset.nav === 'Multi-Track Studio') {
        if ($('#editorView')) $('#editorView').hidden = true;
        if ($('#aiCreationView')) $('#aiCreationView').hidden = true;
        if ($('#styleProfilesView')) $('#styleProfilesView').hidden = true;
        if ($('#autoEditView')) $('#autoEditView').hidden = true;
        if ($('#navNotice')) $('#navNotice').hidden = true;
        mtView.hidden = false;
        refreshProjectList();
        if (!project && !suppressAutoCreate) createNewProject();
      } else {
        mtView.hidden = true;
        stopPlayback();
      }
    });
  });

  $('#mtNewBtn')?.addEventListener('click', createNewProject);
  $('#mtSaveBtn')?.addEventListener('click', saveProject);
  $('#mtOpenSelect')?.addEventListener('change', (e) => openProject(e.target.value));
  $('#mtImportBtn')?.addEventListener('click', () => $('#mtAssetInput')?.click());
  $('#mtAddCaptionBtn')?.addEventListener('click', () => addTextClip('T1'));
  $('#mtAddTitleBtn')?.addEventListener('click', () => addTextClip('T2'));

  $('#mtAssetInput')?.addEventListener('change', async (e) => {
    if (!project) await createNewProject();
    const files = [...(e.target.files || [])];
    e.target.value = '';
    for (const file of files) {
      const fd = new FormData();
      fd.append('file', file);
      try {
        const res = await fetch(apiUrl(`/api/projects/${project.project_id}/assets`), { method: 'POST', body: fd });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Upload failed');
        project.assets.push(data);
        toast('Asset imported', `${data.original_name} (${data.kind})`);
      } catch (err) {
        toast('Import failed', err.message, true);
      }
    }
    renderAll();
  });

  // Drop assets from Media Bin directly onto any track lane
  $$('.mt-lane').forEach(lane => {
    lane.addEventListener('dragover', e => { e.preventDefault(); lane.classList.add('drag-target'); });
    lane.addEventListener('dragleave', () => lane.classList.remove('drag-target'));
    lane.addEventListener('drop', e => {
      e.preventDefault();
      lane.classList.remove('drag-target');
      const aid = e.dataTransfer.getData('application/x-framelab-asset');
      if (!aid || !project) return;
      const asset = project.assets.find(a => a.id === aid);
      if (!asset) return;
      const rect = lane.getBoundingClientRect();
      const atTime = Math.max(0, (e.clientX - rect.left) / pxPerSec());
      addAssetToTrack(asset, lane.dataset.track, atTime);
    });
  });

  // Ruler scrubbing
  $('#mtRuler')?.addEventListener('click', (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    playhead = Math.max(0, Number(((e.clientX - rect.left) / pxPerSec()).toFixed(2)));
    renderRulerAndTimeline();
    updateMonitor();
  });
  $('#mtScrub')?.addEventListener('input', (e) => {
    playhead = Number(e.target.value);
    delete $('#mtMonitorVideo').dataset.exportActive;
    renderRulerAndTimeline();
    updateMonitor();
  });

  $('#mtPlayBtn')?.addEventListener('click', () => {
    if (playing) return stopPlayback();
    playing = true;
    $('#mtPlayBtn').textContent = '⏸ Pause';
    playTimer = setInterval(() => {
      playhead = Number((playhead + 0.1).toFixed(2));
      if (playhead >= timelineDuration()) {
        playhead = 0;
        stopPlayback();
      }
      renderRulerAndTimeline();
      updateMonitor();
    }, 100);
  });
  $('#mtStopBtn')?.addEventListener('click', () => {
    stopPlayback();
    playhead = 0;
    renderRulerAndTimeline();
    updateMonitor();
  });

  $('#mtInspApply')?.addEventListener('click', () => {
    const clip = (project?.clips || []).find(c => c.id === selectedClipId);
    if (!clip) return;
    snapshot();
    clip.timeline_start = Math.max(0, Number($('#mtInStart').value || 0));
    clip.duration = Math.max(0.2, Number($('#mtInDur').value || 1));
    clip.source_start = Math.max(0, Number($('#mtInSrcStart').value || 0));
    clip.source_end = Math.max(clip.source_start + 0.2, Number($('#mtInSrcEnd').value || clip.duration));
    clip.volume = Math.max(0, Math.min(2, Number($('#mtInVol').value || 1)));
    clip.transition = $('#mtInTrans').value;
    clip.fade_in = Math.max(0, Number($('#mtInFadeIn').value || 0));
    clip.fade_out = Math.max(0, Number($('#mtInFadeOut').value || 0));
    if (clip.track.startsWith('T')) {
      clip.text = $('#mtInText').value;
      clip.label = clip.text || clip.label;
      clip.font_size = Math.max(16, Math.min(140, Number($('#mtInFontSize').value || 42)));
      clip.color = $('#mtInColor').value || '#ffffff';
    }
    renderAll();
    toast('Clip updated', clip.label);
  });

  $('#mtSplitBtn')?.addEventListener('click', () => {
    const clip = (project?.clips || []).find(c => c.id === selectedClipId);
    if (!clip) return toast('Select a clip to split', '', true);
    const offset = playhead - clip.timeline_start;
    if (offset <= 0.25 || offset >= clip.duration - 0.25) {
      return toast('Move playhead inside the selected clip to split', '', true);
    }
    snapshot();
    const right = {
      ...clip,
      id: makeId('clip'),
      timeline_start: Number(playhead.toFixed(2)),
      duration: Number((clip.duration - offset).toFixed(2)),
      source_start: Number(((clip.source_start || 0) + offset).toFixed(2)),
    };
    clip.duration = Number(offset.toFixed(2));
    clip.source_end = Number(((clip.source_start || 0) + offset).toFixed(2));
    project.clips.push(right);
    selectedClipId = right.id;
    renderAll();
    toast('Clip split at playhead', `${fmtTime(playhead)}`);
  });

  $('#mtLeftBtn')?.addEventListener('click', () => {
    const clip = (project?.clips || []).find(c => c.id === selectedClipId);
    if (!clip) return;
    snapshot();
    clip.timeline_start = Math.max(0, Number((clip.timeline_start - 0.5).toFixed(2)));
    renderAll();
  });
  $('#mtRightBtn')?.addEventListener('click', () => {
    const clip = (project?.clips || []).find(c => c.id === selectedClipId);
    if (!clip) return;
    snapshot();
    clip.timeline_start = Number((clip.timeline_start + 0.5).toFixed(2));
    renderAll();
  });
  $('#mtDupBtn')?.addEventListener('click', () => {
    const clip = (project?.clips || []).find(c => c.id === selectedClipId);
    if (!clip) return;
    snapshot();
    const copy = { ...clip, id: makeId('clip'), timeline_start: Number((clip.timeline_start + clip.duration).toFixed(2)) };
    project.clips.push(copy);
    selectedClipId = copy.id;
    renderAll();
    toast('Clip duplicated');
  });
  $('#mtDelBtn')?.addEventListener('click', () => {
    if (!selectedClipId || !project) return;
    snapshot();
    project.clips = project.clips.filter(c => c.id !== selectedClipId);
    selectedClipId = null;
    renderAll();
    toast('Clip deleted');
  });

  $('#mtUndoBtn')?.addEventListener('click', () => {
    if (!undoStack.length || !project) return;
    redoStack.push(JSON.stringify(project.clips));
    project.clips = JSON.parse(undoStack.pop());
    selectedClipId = project.clips[0]?.id || null;
    renderAll();
    toast('Undone');
  });
  $('#mtRedoBtn')?.addEventListener('click', () => {
    if (!redoStack.length || !project) return;
    undoStack.push(JSON.stringify(project.clips));
    project.clips = JSON.parse(redoStack.pop());
    selectedClipId = project.clips[0]?.id || null;
    renderAll();
    toast('Redone');
  });

  $('#mtZoomIn')?.addEventListener('click', () => { zoom = Math.min(250, zoom + 25); $('#mtZoomLabel').textContent = `${zoom}%`; renderRulerAndTimeline(); });
  $('#mtZoomOut')?.addEventListener('click', () => { zoom = Math.max(50, zoom - 25); $('#mtZoomLabel').textContent = `${zoom}%`; renderRulerAndTimeline(); });

  $('#mtExportBtn')?.addEventListener('click', async () => {
    if (!project) return;
    const ok = await saveProject();
    if (!ok) return;
    const bar = $('#mtExportBar');
    const stage = $('#mtExportStage');
    const fill = $('#mtExportFill');
    const dl = $('#mtExportDownload');
    const pvBtn = $('#mtExportPreviewBtn');
    bar.hidden = false;
    dl.hidden = true;
    pvBtn.hidden = true;
    stage.textContent = 'Queuing export…';
    fill.style.width = '5%';

    try {
      const res = await fetch(apiUrl(`/api/projects/${project.project_id}/export`), { method: 'POST' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Export failed');
      if (exportPoll) clearInterval(exportPoll);
      exportPoll = setInterval(async () => {
        const pr = await fetch(apiUrl(`/api/projects/${project.project_id}/export`));
        if (!pr.ok) return;
        const job = await pr.json();
        stage.textContent = `${job.stage} (${job.progress}%)`;
        fill.style.width = `${job.progress}%`;
        if (job.status === 'completed' && job.output) {
          clearInterval(exportPoll);
          exportPoll = null;
          dl.href = apiUrl(job.output.download_url);
          dl.setAttribute('download', job.output.filename);
          dl.hidden = false;
          pvBtn.hidden = false;
          pvBtn.onclick = () => {
            const vid = $('#mtMonitorVideo');
            $('#mtMonitorImg').hidden = true;
            $('#mtMonitorEmpty').hidden = true;
            $('#mtMonitorOverlay').hidden = true;
            vid.dataset.exportActive = '1';
            vid.dataset.src = apiUrl(job.output.preview_url);
            vid.src = apiUrl(job.output.preview_url);
            vid.controls = true;
            vid.hidden = false;
            vid.load();
          };
          toast('Multi-track export complete', `${job.output.width}×${job.output.height} · ${job.output.duration}s`);
        } else if (job.status === 'failed') {
          clearInterval(exportPoll);
          exportPoll = null;
          toast('Export failed', job.error || 'See server logs.', true);
        }
      }, 1500);
    } catch (err) {
      stage.textContent = err.message;
      toast('Export failed', err.message, true);
    }
  });

  // Allow Phase 4 AI Auto Edit to open any generated project straight inside Multi-Track Studio
  window.FrameLabOpenMultiTrack = async (projectId) => {
    suppressAutoCreate = true;
    try {
      const navBtn = $('[data-nav="Multi-Track Studio"]');
      if (navBtn) navBtn.click();
      if (projectId) {
        await openProject(projectId);
        await refreshProjectList();
      }
    } finally {
      suppressAutoCreate = false;
    }
  };

  // Hooks for Phase 5 AI Editing Assistant (with Undo/Redo snapshot support)
  window.FrameLabSaveMultiTrack = saveProject;
  window.FrameLabGetMultiTrackState = () => ({
    project_id: project?.project_id || null,
    selected_clip_id: selectedClipId,
    playhead,
  });
  window.FrameLabApplyMultiTrackProject = (updatedProject) => {
    if (!updatedProject) return;
    snapshot();
    project = updatedProject;
    if (!project.clips.some(c => c.id === selectedClipId)) {
      selectedClipId = project.clips[0]?.id || null;
    }
    renderAll();
    refreshProjectList();
  };
})();

