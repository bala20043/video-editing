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

  let pendingOps = [];
  let pendingProjectId = null;

  function addMessage(text, role = 'assistant') {
    const host = $('#astMessages');
    if (!host) return;
    const div = document.createElement('div');
    div.className = `ast-msg ${role}`;
    div.textContent = text;
    host.append(div);
    host.scrollTop = host.scrollHeight;
  }

  function clearPreview() {
    pendingOps = [];
    pendingProjectId = null;
    const box = $('#astPreview');
    if (box) box.hidden = true;
  }

  async function loadOptions() {
    try {
      const res = await fetch(apiUrl('/api/assistant/options'));
      if (!res.ok) return;
      const d = await res.json();
      const badge = $('#astModeBadge');
      if (badge) badge.textContent = d.ai_configured ? `AI: ${d.ai_provider}` : 'Local fallback';
    } catch (err) {
      const badge = $('#astModeBadge');
      if (badge) badge.textContent = 'Backend offline';
      console.warn('Could not load Editing Assistant options:', err.message);
    }
  }

  async function sendInstruction() {
    const input = $('#astInput');
    const instruction = input?.value.trim() || '';
    if (!instruction) return;
    const st = window.FrameLabGetMultiTrackState?.() || {};
    if (!st.project_id) {
      addMessage('Create or open a Multi-Track Studio project first.', 'error');
      return;
    }

    addMessage(instruction, 'user');
    input.value = '';
    clearPreview();
    const btn = $('#astSendBtn');
    if (btn) btn.disabled = true;

    try {
      // Sync any unsaved local timeline edits to backend before planning
      await window.FrameLabSaveMultiTrack?.();
      const res = await fetch(apiUrl('/api/assistant/plan'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: st.project_id,
          instruction,
          selected_clip_id: st.selected_clip_id,
          playhead: st.playhead || 0,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);

      if (data.cannot_complete || !data.operations?.length) {
        addMessage(data.explanation || 'Could not plan that edit.', 'error');
        return;
      }

      addMessage(`${data.explanation} Review the proposed change below and click Apply.`, 'assistant');
      pendingOps = data.operations;
      pendingProjectId = data.project_id;
      const list = $('#astPreviewList');
      list.replaceChildren();
      data.operations.forEach(op => {
        const li = document.createElement('li');
        li.textContent = op.summary || JSON.stringify(op);
        list.append(li);
      });
      $('#astPreviewTitle').textContent = `Proposed changes (${data.mode})`;
      $('#astPreview').hidden = false;
    } catch (err) {
      addMessage(err.message, 'error');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function applyPending() {
    if (!pendingOps.length || !pendingProjectId) return;
    const applyBtn = $('#astApplyBtn');
    if (applyBtn) applyBtn.disabled = true;
    try {
      const res = await fetch(apiUrl('/api/assistant/apply'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: pendingProjectId,
          operations: pendingOps,
        }),
      });
      const updated = await res.json();
      if (!res.ok) throw new Error(updated.detail || `Apply failed (${res.status})`);
      window.FrameLabApplyMultiTrackProject?.(updated);
      addMessage(`Applied ${pendingOps.length} edit(s) to the timeline. Use Undo anytime to revert.`, 'assistant');
      clearPreview();
    } catch (err) {
      addMessage(err.message, 'error');
    } finally {
      if (applyBtn) applyBtn.disabled = false;
    }
  }

  $('#astSendBtn')?.addEventListener('click', sendInstruction);
  $('#astInput')?.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); sendInstruction(); }
  });
  $('#astApplyBtn')?.addEventListener('click', applyPending);
  $('#astCancelBtn')?.addEventListener('click', () => {
    clearPreview();
    addMessage('Cancelled proposed change — timeline unchanged.', 'assistant');
  });
  $$('[data-ast-prompt]').forEach(b => {
    b.addEventListener('click', () => {
      const inp = $('#astInput');
      if (inp) { inp.value = b.dataset.astPrompt; inp.focus(); }
    });
  });

  $$('.nav-item[data-nav="Multi-Track Studio"]').forEach(b => {
    b.addEventListener('click', loadOptions);
  });
})();

