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
  let aeMusic = null;
  let aeProjectId = null;
  let aePollTimer = null;
  let optionsLoaded = false;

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
          v.src = apiUrl(exp.output.preview_url);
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
      } catch {}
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
  $('#aeVideoInput')?.addEventListener('change', (e) => {
    aeVideos.push(...(e.target.files || []));
    e.target.value = '';
    renderChips();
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

  $('#aeGenerateBtn')?.addEventListener('click', async () => {
    if (!aeVideos.length) return toast('Upload raw footage first', 'Add at least one video file.', true);
    const btn = $('#aeGenerateBtn');
    btn.disabled = true;
    $('#aeErrorBox').hidden = true;
    $('#aeDownloadBtn').classList.add('disabled');
    $('#aeOpenStudioBtn').disabled = true;
    $('#aeStatusPill').textContent = 'ANALYSING';
    $('#aeStageText').textContent = 'Analysing scenes, black frames, and silence…';
    $('#aeProgressPct').textContent = '10%';
    $('#aeProgressFill').style.width = '10%';

    const fd = new FormData();
    fd.append('instruction', $('#aeInstruction').value.trim() || 'Create an engaging highlight reel');
    fd.append('target_duration', $('#aeTargetDur').value || '8');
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
      pollExport(aeProjectId);
      toast('Auto edit project created', 'Exporting MP4 — you can open it in Multi-Track Studio when ready.');
    } catch (err) {
      btn.disabled = false;
      $('#aeStatusPill').textContent = 'ERROR';
      $('#aeErrorBox').textContent = err.message;
      $('#aeErrorBox').hidden = false;
      toast('Auto edit failed', err.message, true);
    }
  });
})();

