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

  let aeVideos = [];
  let aeVideoDurations = new Map();
  let aeMusic = null;
  let aeProjectId = null;
  let aePollTimer = null;
  let optionsLoaded = false;

  function aeFormatSeconds(value) {
    if (!Number.isFinite(value)) return 'unknown';
    const m = Math.floor(value / 60);
    return `${m}:${String(Math.floor(value % 60)).padStart(2, '0')}`;
  }
  function aeUpdateModeControls() {
    const mode = $('#aeMode')?.value || 'full';
    $('#aeTargetWrap').hidden = mode !== 'duration';
    $('#aeRangeStartWrap').hidden = mode !== 'range';
    $('#aeRangeEndWrap').hidden = mode !== 'range';
  }
  $('#aeMode')?.addEventListener('change', aeUpdateModeControls);
  aeUpdateModeControls();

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
    setTimeout(() => t.remove(), 4000);
  }

  function renderChips() {
    const vHost = $('#aeVideoChips');
    if (vHost) {
      vHost.replaceChildren();
      if (!aeVideos.length) {
        const h = document.createElement('span');
        h.className = 'vc-muted-hint';
        h.textContent = 'No raw videos uploaded yet.';
        vHost.append(h);
      } else {
        aeVideos.forEach((f, idx) => {
          const c = document.createElement('span');
          c.className = 'vc-chip';
          c.append(document.createTextNode(f.name));
          const rm = document.createElement('button');
          rm.type = 'button';
          rm.textContent = '×';
          rm.addEventListener('click', () => { aeVideos.splice(idx, 1); renderChips(); });
          c.append(rm);
          vHost.append(c);
        });
      }
    }

    const mHost = $('#aeMusicChip');
    if (mHost) {
      mHost.replaceChildren();
      if (!aeMusic) {
        const h = document.createElement('span');
        h.className = 'vc-muted-hint';
        h.textContent = 'Optional MP3, WAV, M4A, OGG, or FLAC track.';
        mHost.append(h);
      } else {
        const c = document.createElement('span');
        c.className = 'vc-chip';
        c.append(document.createTextNode(aeMusic.name));
        const rm = document.createElement('button');
        rm.type = 'button';
        rm.textContent = '×';
        rm.addEventListener('click', () => { aeMusic = null; renderChips(); });
        c.append(rm);
        mHost.append(c);
      }
    }
  }

  async function loadOptions() {
    if (optionsLoaded) return;
    try {
      const res = await fetch(apiUrl('/api/auto-edit/options'));
      if (!res.ok) throw new Error();
      const d = await res.json();
      const badge = $('#aeCapabilityBadge');
      if (badge) {
        const label = d.ai_planner_configured ? `Planner: ${d.ai_planner_provider}` : 'Planner: Local deterministic';
        badge.innerHTML = `<span class="status-dot"></span><span>${label}</span>`;
      }
      const subNote = $('#aeSubtitleNote');
      if (subNote) {
        subNote.textContent = d.transcription_available
          ? `Speech transcription available (${d.transcription_backend}).`
          : 'No local Whisper/faster-whisper installed — subtitles will not be fabricated automatically.';
        subNote.hidden = false;
      }
      optionsLoaded = true;
    } catch {
      const badge = $('#aeCapabilityBadge');
      if (badge) badge.innerHTML = '<span class="status-dot"></span><span>Backend offline</span>';
    }
  }

  function renderReport(data) {
    const host = $('#aeReport');
    if (!host) return;
    host.replaceChildren();
    host.hidden = false;
    const head = document.createElement('div');
    head.innerHTML = `<strong>Analysis Summary</strong> · Planner: ${data.planner?.mode} · Pacing: ${data.planner?.pacing} · Transition: ${data.planner?.transition}`;
    host.append(head);

    (data.analysis || []).forEach(a => {
      const row = document.createElement('div');
      row.className = 'ae-report-row';
      row.textContent = `${a.original_name}: ${a.scene_cuts} cuts · ${a.black_intervals.length} black · ${a.silence_intervals.length} silent · dropped ${a.dropped_black_windows} dark window(s)`;
      host.append(row);
    });
    const summary = document.createElement('div');
    summary.className = 'ae-report-row';
    const range = data.source_range ? ` · source ${data.source_range.start}–${data.source_range.end}s` : '';
    const target = data.requested_duration ? ` · requested ${data.requested_duration}s` : '';
    summary.textContent = `${data.edit_mode || 'duration'} mode · source ${data.original_duration}s · final timeline ${data.actual_duration}s${target}${range}`;
    host.insertBefore(summary, host.children[1] || null);
    (data.selected_clips || []).forEach((s, i) => {
      const row = document.createElement('div');
      row.className = 'ae-report-row';
      row.textContent = `#${i + 1} ${s.original_name} (${s.start}s–${s.end}s) ★${s.score.toFixed(2)} — ${s.reason}`;
      host.append(row);
    });
    if (data.subtitles_note) {
      const note = document.createElement('div');
      note.textContent = data.subtitles_note;
      host.append(note);
    }
  }

  function pollExport(projectId) {
    if (aePollTimer) clearInterval(aePollTimer);
    aePollTimer = setInterval(async () => {
      try {
        const res = await fetch(apiUrl(`/api/auto-edit/jobs/${projectId}`));
        if (!res.ok) return;
        const data = await res.json();
        const exp = data.export || {};
        $('#aeStatusPill').textContent = (exp.status || 'WORKING').toUpperCase();
        $('#aeStageText').textContent = exp.stage || 'Working…';
        $('#aeProgressPct').textContent = `${exp.progress ?? 0}%`;
        $('#aeProgressFill').style.width = `${exp.progress ?? 0}%`;

        if (exp.status === 'completed' && exp.output) {
          clearInterval(aePollTimer);
          aePollTimer = null;
          $('#aeGenerateBtn').disabled = false;
          const v = $('#aePreviewVideo');
          v.src = `${apiUrl(exp.output.preview_url)}?updated=${Date.now()}`;
          v.load();
          v.hidden = false;
          $('#aePreviewEmpty').hidden = true;
          const dl = $('#aeDownloadBtn');
          dl.href = apiUrl(exp.output.download_url);
          dl.setAttribute('download', exp.output.filename);
          dl.classList.remove('disabled');
          dl.setAttribute('aria-disabled', 'false');
          $('#aeOpenStudioBtn').disabled = false;
          toast('AI Auto Edit complete', `${exp.output.width}×${exp.output.height} · ${exp.output.duration}s`);
        } else if (exp.status === 'failed') {
          clearInterval(aePollTimer);
          aePollTimer = null;
          $('#aeGenerateBtn').disabled = false;
          $('#aeErrorBox').textContent = exp.error || 'Export failed.';
          $('#aeErrorBox').hidden = false;
          toast('Auto-edit failed', exp.error || '', true);
        }
      } catch (err) {
        $('#aeStageText').textContent = 'Connection interrupted; retrying export status…';
        console.warn('Could not poll Auto Edit export status:', err.message);
      }
    }, 1500);
  }

  // Sidebar navigation hook
  $$('.nav-item').forEach(btn => {
    btn.addEventListener('click', () => {
      const view = $('#autoEditView');
      if (!view) return;
      if (btn.dataset.nav === 'AI Auto Edit') {
        if ($('#editorView')) $('#editorView').hidden = true;
        if ($('#multitrackView')) $('#multitrackView').hidden = true;
        if ($('#aiCreationView')) $('#aiCreationView').hidden = true;
        if ($('#styleProfilesView')) $('#styleProfilesView').hidden = true;
        if ($('#navNotice')) $('#navNotice').hidden = true;
        view.hidden = false;
        loadOptions();
      } else {
        view.hidden = true;
      }
    });
  });

  $('#aeVideoBrowse')?.addEventListener('click', () => $('#aeVideoInput')?.click());
  $('#aeVideoInput')?.addEventListener('change', async (e) => {
    const incoming = [...(e.target.files || [])];
    aeVideos.push(...incoming);
    e.target.value = '';
    renderChips();
    await Promise.all(incoming.map(file => new Promise(resolve => {
      const video = document.createElement('video');
      const url = URL.createObjectURL(file);
      video.preload = 'metadata';
      video.onloadedmetadata = () => { aeVideoDurations.set(file, video.duration); URL.revokeObjectURL(url); resolve(); };
      video.onerror = () => { URL.revokeObjectURL(url); resolve(); };
      video.src = url;
    })));
    const durations = aeVideos.map(f => aeVideoDurations.get(f)).filter(Number.isFinite);
    const info = $('#aeSourceInfo');
    if (info) info.textContent = durations.length
      ? `Source duration: ${aeVideos.map(f => `${f.name}: ${aeFormatSeconds(aeVideoDurations.get(f))}`).join(' · ')}. Range mode must fit every uploaded source.`
      : 'Could not read source duration. Choose a supported video file.';
    if (durations.length) $('#aeRangeEnd').value = String(Math.floor(Math.min(30, ...durations) * 10) / 10);
  });
  $('#aeMusicBrowse')?.addEventListener('click', () => $('#aeMusicInput')?.click());
  $('#aeMusicInput')?.addEventListener('change', (e) => {
    aeMusic = (e.target.files || [])[0] || null;
    e.target.value = '';
    renderChips();
  });
  $$('[data-ae-preset]').forEach(b => {
    b.addEventListener('click', () => { $('#aeInstruction').value = b.dataset.aePreset; });
  });

  $('#aeOpenStudioBtn')?.addEventListener('click', () => {
    if (aeProjectId && window.FrameLabOpenMultiTrack) {
      window.FrameLabOpenMultiTrack(aeProjectId);
    }
  });

  function renderHistoryControls(project) {
    $('#aeUndoBtn').disabled = !(project.undo_stack || []).length;
    $('#aeRedoBtn').disabled = !(project.redo_stack || []).length;
  }
  async function applyHistory(action) {
    if (!aeProjectId) return;
    const undo = $('#aeUndoBtn'), redo = $('#aeRedoBtn');
    undo.disabled = redo.disabled = true;
    try {
      const res = await fetch(apiUrl(`/api/projects/${aeProjectId}/history/${action}`), { method: 'POST' });
      const project = await res.json();
      if (!res.ok) throw new Error(project.detail || `${action} failed.`);
      renderHistoryControls(project);
      if (!project.clips?.length) {
        const video = $('#aePreviewVideo');
        video.pause();
        video.removeAttribute('src');
        video.load();
        video.hidden = true;
        $('#aePreviewEmpty').hidden = false;
        $('#aeOpenStudioBtn').disabled = true;
        $('#aeDownloadBtn').classList.add('disabled');
        $('#aeDownloadBtn').setAttribute('aria-disabled', 'true');
        $('#aeStatusPill').textContent = 'UNDONE';
        $('#aeStageText').textContent = 'Edit undone. Redo to restore the generated timeline.';
        return;
      }
      const exportRes = await fetch(apiUrl(`/api/projects/${aeProjectId}/export`), { method: 'POST' });
      if (!exportRes.ok) {
        const error = await exportRes.json();
        throw new Error(error.detail || 'Could not refresh the preview export.');
      }
      $('#aeOpenStudioBtn').disabled = true;
      $('#aeDownloadBtn').classList.add('disabled');
      $('#aeDownloadBtn').setAttribute('aria-disabled', 'true');
      $('#aeStatusPill').textContent = 'RENDERING';
      $('#aeStageText').textContent = `Re-rendering after ${action}…`;
      pollExport(aeProjectId);
    } catch (err) {
      $('#aeErrorBox').textContent = err.message;
      $('#aeErrorBox').hidden = false;
      renderHistoryControls({ undo_stack: [], redo_stack: [] });
      toast(`${action} failed`, err.message, true);
    }
  }
  $('#aeUndoBtn')?.addEventListener('click', () => applyHistory('undo'));
  $('#aeRedoBtn')?.addEventListener('click', () => applyHistory('redo'));

  $('#aeGenerateBtn')?.addEventListener('click', async () => {
    if (!aeVideos.length) return toast('Upload raw footage first', 'Add at least one video file.', true);
    const btn = $('#aeGenerateBtn');
    btn.disabled = true;
    $('#aeErrorBox').hidden = true;
    $('#aeDownloadBtn').classList.add('disabled');
    $('#aeOpenStudioBtn').disabled = true;
    $('#aeStatusPill').textContent = 'ANALYSING';
    $('#aeStageText').textContent = 'Uploading footage and analyzing scenes, black frames, and silence…';
    $('#aeProgressPct').textContent = '0%';
    $('#aeProgressFill').style.width = '0%';

    const fd = new FormData();
    fd.append('instruction', $('#aeInstruction').value.trim() || 'Create an engaging highlight reel');
    const editMode = $('#aeMode').value;
    fd.append('edit_mode', editMode);
    if (editMode === 'duration') {
      const target = Number($('#aeTargetDur').value);
      if (!Number.isFinite(target) || target < 3 || target > 600) {
        btn.disabled = false;
        return toast('Invalid target duration', 'Choose a duration from 3 to 600 seconds.', true);
      }
      fd.append('target_duration', String(target));
    }
    if (editMode === 'range') {
      const start = Number($('#aeRangeStart').value), end = Number($('#aeRangeEnd').value);
      const sourceDurations = aeVideos.map(f => aeVideoDurations.get(f));
      if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end - start < 0.5 || sourceDurations.some(d => !Number.isFinite(d) || end > d)) {
        btn.disabled = false;
        return toast('Invalid source range', 'Enter a valid range within every uploaded video.', true);
      }
      fd.append('source_start', String(start));
      fd.append('source_end', String(end));
    }
    fd.append('aspect_ratio', $('#aeAspect').value || '16:9');
    fd.append('resolution', $('#aeRes').value || '720p');
    fd.append('include_title', String(Boolean($('#aeIncludeTitle').checked)));
    aeVideos.forEach(f => fd.append('raw_videos', f));
    if (aeMusic) fd.append('music_file', aeMusic);

    try {
      const res = await fetch(apiUrl('/api/auto-edit/jobs'), { method: 'POST', body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `Auto-edit failed (${res.status})`);
      aeProjectId = data.project_id;
      $('#aeProjectId').textContent = `Project: ${aeProjectId}`;
      $('#aePlannerMode').textContent = data.planner?.mode || '';
      renderReport(data);
      const projectRes = await fetch(apiUrl(`/api/projects/${aeProjectId}`));
      if (projectRes.ok) renderHistoryControls(await projectRes.json());
      pollExport(aeProjectId);
      toast('Auto edit project created', 'Review the analysis and preview, then apply it in Multi-Track Studio.');
    } catch (err) {
      btn.disabled = false;
      $('#aeStatusPill').textContent = 'ERROR';
      $('#aeErrorBox').textContent = err.message;
      $('#aeErrorBox').hidden = false;
      toast('Auto edit failed', err.message, true);
    }
  });
})();

