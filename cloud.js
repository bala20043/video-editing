(() => {
  'use strict';

  const TOKEN_KEY = 'framelab_cloud_access_token';
  const $ = (sel) => document.querySelector(sel);

  let publicConfig = { mode: 'local', supabase_enabled: false };
  let authMode = 'login';
  let currentUser = null;
  let projects = [];
  let selectedProjectId = null;
  let currentManifest = null;

  const getToken = () => sessionStorage.getItem(TOKEN_KEY) || '';
  const setToken = (tok) => {
    if (tok) sessionStorage.setItem(TOKEN_KEY, tok);
    else sessionStorage.removeItem(TOKEN_KEY);
  };

  function authHeaders(extra = {}) {
    const h = { ...extra };
    const tok = getToken();
    if (publicConfig.mode === 'cloud' && tok) {
      h.Authorization = `Bearer ${tok}`;
    }
    return h;
  }

  function showGlobalAlert(msg, isError = false) {
    const el = $('#cwGlobalAlert');
    if (!el) return;
    if (!msg) {
      el.hidden = true;
      el.textContent = '';
      return;
    }
    el.textContent = msg;
    el.className = isError ? 'cw-alert error' : 'cw-alert';
    el.hidden = false;
  }

  function setAuthError(msg) {
    const el = $('#cwAuthError');
    if (!el) return;
    if (!msg) {
      el.hidden = true;
      el.textContent = '';
      return;
    }
    el.textContent = msg;
    el.hidden = false;
  }

  function setAuthTab(mode) {
    authMode = mode;
    const isSignup = mode === 'signup';
    $('#cwTabLogin')?.classList.toggle('active', !isSignup);
    $('#cwTabSignup')?.classList.toggle('active', isSignup);
    $('#cwTabLogin')?.setAttribute('aria-selected', String(!isSignup));
    $('#cwTabSignup')?.setAttribute('aria-selected', String(isSignup));
    const dn = $('#cwDisplayNameWrap');
    if (dn) dn.hidden = !isSignup;
    const btn = $('#cwAuthSubmitBtn');
    if (btn) btn.textContent = isSignup ? 'Create account' : 'Log in';
    setAuthError('');
  }

  function updateModeUI() {
    const badge = $('#cwModeBadge');
    const txt = $('#cwModeText');
    const logoutBtn = $('#cwLogoutBtn');
    const isCloud = publicConfig.mode === 'cloud';

    if (txt) txt.textContent = isCloud ? 'Cloud Mode (Supabase)' : 'Local Mode (Offline Desktop)';
    if (badge) badge.classList.toggle('offline', !isCloud);

    if (isCloud && !currentUser) {
      $('#cwAuthPanel').hidden = false;
      $('#cwDashboard').hidden = true;
      if (logoutBtn) logoutBtn.hidden = true;
    } else {
      $('#cwAuthPanel').hidden = true;
      $('#cwDashboard').hidden = false;
      if (logoutBtn) logoutBtn.hidden = !isCloud;
      if (isCloud && currentUser) {
        $('#cwUserLabel').textContent = currentUser.email || 'Signed-in user';
        $('#cwUserSub').textContent = 'Authenticated via Supabase Auth · Cloud projects';
      } else {
        $('#cwUserLabel').textContent = 'Local desktop workspace';
        $('#cwUserSub').textContent = 'Supabase is not configured — editable projects are stored locally';
      }
    }
  }

  async function apiJson(url, opts = {}) {
    const res = await fetch(url, {
      ...opts,
      headers: authHeaders(opts.headers || {}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || data.message || `Request failed (${res.status})`);
    }
    return data;
  }

  async function bootstrapCloudView() {
    showGlobalAlert('');
    try {
      publicConfig = await apiJson('/api/config/public');
    } catch (err) {
      publicConfig = { mode: 'local', supabase_enabled: false };
      showGlobalAlert(`Could not load backend configuration: ${err.message}`, true);
    }

    if (publicConfig.mode === 'cloud') {
      const tok = getToken();
      if (tok) {
        try {
          const me = await apiJson('/api/auth/me');
          currentUser = me.authenticated ? me.user : null;
          if (!currentUser) setToken('');
        } catch {
          currentUser = null;
          setToken('');
        }
      } else {
        currentUser = null;
      }
    } else {
      currentUser = null;
    }

    updateModeUI();
    if (publicConfig.mode !== 'cloud' || currentUser) {
      await loadProjects();
    }
  }

  function renderProjectList() {
    const list = $('#cwProjectList');
    const q = ($('#cwSearchInput')?.value || '').trim().toLowerCase();
    const filtered = q
      ? projects.filter((p) => (p.title || '').toLowerCase().includes(q) || (p.description || '').toLowerCase().includes(q))
      : projects;
    $('#cwProjectCount').textContent = String(filtered.length);

    if (!filtered.length) {
      list.innerHTML = `<div class="media-empty">${q ? 'No projects match your search.' : 'No editable projects yet. Click New Project to create one.'}</div>`;
      return;
    }

    list.innerHTML = '';
    filtered.forEach((p) => {
      const card = document.createElement('button');
      card.type = 'button';
      card.className = `cw-project-card${p.id === selectedProjectId ? ' selected' : ''}`;
      const status = (p.status || 'draft').toLowerCase();
      const updated = p.updated_at ? new Date(p.updated_at).toLocaleString() : '';
      const head = document.createElement('div');
      head.className = 'cw-project-card-head';
      const title = document.createElement('strong');
      title.textContent = p.title || 'Untitled';
      const pill = document.createElement('span');
      pill.className = `cw-status-pill ${status}`;
      pill.textContent = status;
      head.append(title, pill);

      const meta = document.createElement('small');
      meta.textContent = `${p.project_type || 'ai_video'} · ${updated || 'Saved'}`;
      card.append(head, meta);
      card.addEventListener('click', () => openProject(p.id));
      list.append(card);
    });
  }

  async function loadProjects() {
    try {
      const data = await apiJson('/api/editable-projects');
      projects = data.projects || [];
      renderProjectList();
    } catch (err) {
      showGlobalAlert(`Failed to load projects: ${err.message}`, true);
    }
  }

  function populateForm(project, manifest) {
    selectedProjectId = project.id;
    currentManifest = manifest;
    $('#cwDetailTitle').textContent = manifest.title || project.title || 'Project';
    $('#cwDetailStatus').textContent = (project.status || 'draft').toUpperCase();
    $('#cwDetailEmpty').hidden = true;
    $('#cwProjectForm').hidden = false;

    $('#cwProjTitle').value = manifest.title || '';
    $('#cwProjDesc').value = manifest.description || '';
    const lang = manifest.narration?.language || 'en';
    $('#cwProjLang').value = lang;
    $('#cwProjVoice').value = manifest.narration?.voice || (lang === 'ta' ? 'ta-IN-PallaviNeural' : 'en-US-AriaNeural');
    $('#cwProjTemplate').value = manifest.template?.template_id || 'glass';
    $('#cwProjAspect').value = manifest.template?.aspect_ratio || '16:9';
    $('#cwProjScript').value = manifest.narration?.script || '';

    const assetsBox = $('#cwAssetsBox');
    const assetsList = $('#cwAssetsList');
    const mediaIds = manifest.media_asset_ids || [];
    const refIds = manifest.reference_asset_ids || [];
    assetsList.innerHTML = '';
    if (mediaIds.length || refIds.length) {
      mediaIds.forEach((id) => {
        const chip = document.createElement('span');
        chip.className = 'vc-chip';
        chip.textContent = `Media: ${id}`;
        assetsList.append(chip);
      });
      refIds.forEach((id) => {
        const chip = document.createElement('span');
        chip.className = 'vc-chip';
        chip.textContent = `Ref: ${id}`;
        assetsList.append(chip);
      });
    } else {
      assetsList.innerHTML = '<span class="vc-muted-hint">No media or reference IDs linked to this version.</span>';
    }
    assetsBox.hidden = false;
    renderProjectList();
  }

  async function openProject(projectId) {
    showGlobalAlert('');
    try {
      const data = await apiJson(`/api/editable-projects/${encodeURIComponent(projectId)}`);
      populateForm(data.project, data.manifest);
      await loadVersions(projectId);
    } catch (err) {
      showGlobalAlert(`Could not open project: ${err.message}`, true);
    }
  }

  async function loadVersions(projectId) {
    const box = $('#cwVersionsBox');
    const list = $('#cwVersionList');
    try {
      const data = await apiJson(`/api/editable-projects/${encodeURIComponent(projectId)}/versions`);
      const versions = data.versions || [];
      list.innerHTML = '';
      if (!versions.length) {
        list.innerHTML = '<div class="media-empty">No versions saved yet.</div>';
      } else {
        versions.forEach((v) => {
          const row = document.createElement('div');
          row.className = 'cw-version-row';
          const info = document.createElement('div');
          const strong = document.createElement('strong');
          strong.textContent = `v${v.version_number} — ${v.description || 'Snapshot'}`;
          const small = document.createElement('small');
          small.textContent = v.created_at ? new Date(v.created_at).toLocaleString() : '';
          info.append(strong, small);

          const restoreBtn = document.createElement('button');
          restoreBtn.type = 'button';
          restoreBtn.className = 'button button-quiet';
          restoreBtn.textContent = 'Restore';
          restoreBtn.addEventListener('click', () => restoreVersion(projectId, v.version_number));
          row.append(info, restoreBtn);
          list.append(row);
        });
      }
      box.hidden = false;
    } catch (err) {
      showGlobalAlert(`Could not load version history: ${err.message}`, true);
    }
  }

  async function restoreVersion(projectId, versionNumber) {
    showGlobalAlert('');
    try {
      const res = await apiJson(
        `/api/editable-projects/${encodeURIComponent(projectId)}/versions/${versionNumber}/restore`,
        { method: 'POST' }
      );
      populateForm(res.project, res.manifest);
      await loadVersions(projectId);
      await loadProjects();
      showGlobalAlert(`Restored v${versionNumber} as new version v${res.version.version_number}. Newer versions were preserved.`);
    } catch (err) {
      showGlobalAlert(`Restore failed: ${err.message}`, true);
    }
  }

  function buildPayloadFromForm() {
    const lang = $('#cwProjLang').value;
    let voice = $('#cwProjVoice').value;
    if (lang === 'ta' && !voice.startsWith('ta-')) voice = 'ta-IN-PallaviNeural';
    if (lang === 'en' && !voice.startsWith('en-')) voice = 'en-US-AriaNeural';
    return {
      title: $('#cwProjTitle').value.trim(),
      description: $('#cwProjDesc').value.trim(),
      project_type: currentManifest?.project_type || 'ai_video',
      storyboard: currentManifest?.storyboard || { duration: 30, acts: [], shots: [] },
      narration: {
        language: lang,
        voice,
        script: $('#cwProjScript').value.trim(),
      },
      template: {
        template_id: $('#cwProjTemplate').value,
        aspect_ratio: $('#cwProjAspect').value,
        include_text_overlays: currentManifest?.template?.include_text_overlays ?? true,
      },
      media_asset_ids: currentManifest?.media_asset_ids || [],
      reference_asset_ids: currentManifest?.reference_asset_ids || [],
      audio: currentManifest?.audio || { include_music: true },
      captions: currentManifest?.captions || { enabled: true, language: lang },
      render_settings: currentManifest?.render_settings || { target_duration_sec: 30, fps: 30 },
    };
  }

  function startNewProjectDraft() {
    selectedProjectId = null;
    currentManifest = null;
    $('#cwDetailTitle').textContent = 'New editable project';
    $('#cwDetailStatus').textContent = 'NEW';
    $('#cwDetailEmpty').hidden = true;
    $('#cwProjectForm').hidden = false;
    $('#cwAssetsBox').hidden = true;
    $('#cwVersionsBox').hidden = true;
    $('#cwProjTitle').value = '';
    $('#cwProjDesc').value = '';
    $('#cwProjLang').value = 'en';
    $('#cwProjVoice').value = 'en-US-AriaNeural';
    $('#cwProjTemplate').value = 'glass';
    $('#cwProjAspect').value = '16:9';
    $('#cwProjScript').value = '';
    $('#cwProjTitle').focus();
    renderProjectList();
  }

  // Event wiring
  $('#cwTabLogin')?.addEventListener('click', () => setAuthTab('login'));
  $('#cwTabSignup')?.addEventListener('click', () => setAuthTab('signup'));

  $('#cwAuthForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    setAuthError('');
    const btn = $('#cwAuthSubmitBtn');
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Please wait…';
    try {
      const email = $('#cwEmail').value.trim();
      const password = $('#cwPassword').value;
      const payload = authMode === 'signup'
        ? { email, password, display_name: $('#cwDisplayName').value.trim() }
        : { email, password };
      const data = await apiJson(`/api/auth/${authMode}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (data.email_confirmation_required) {
        showGlobalAlert('Account created! Please confirm your email address, then log in.');
        setAuthTab('login');
      } else if (data.session?.access_token) {
        setToken(data.session.access_token);
        currentUser = data.user;
        updateModeUI();
        await loadProjects();
      }
    } catch (err) {
      setAuthError(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  });

  $('#cwLogoutBtn')?.addEventListener('click', async () => {
    try {
      if (getToken()) await apiJson('/api/auth/logout', { method: 'POST' });
    } catch {
      // Clear local session regardless of server expiry
    }
    setToken('');
    currentUser = null;
    projects = [];
    selectedProjectId = null;
    currentManifest = null;
    updateModeUI();
    showGlobalAlert('Signed out cleanly.');
  });

  $('#cwNewProjectBtn')?.addEventListener('click', startNewProjectDraft);
  $('#cwRefreshBtn')?.addEventListener('click', loadProjects);
  $('#cwSearchInput')?.addEventListener('input', renderProjectList);

  $('#cwProjectForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    showGlobalAlert('');
    try {
      const payload = buildPayloadFromForm();
      if (!selectedProjectId) {
        const res = await apiJson('/api/editable-projects', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        populateForm(res.project, res.manifest);
        await loadVersions(res.project.id);
        await loadProjects();
        showGlobalAlert(`Created project "${res.manifest.title}" (v1).`);
      } else {
        const res = await apiJson(`/api/editable-projects/${encodeURIComponent(selectedProjectId)}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        populateForm(res.project, res.manifest);
        await loadVersions(selectedProjectId);
        await loadProjects();
        showGlobalAlert(`Saved new version v${res.version.version_number}.`);
      }
    } catch (err) {
      showGlobalAlert(`Save failed: ${err.message}`, true);
    }
  });

  $('#cwDuplicateBtn')?.addEventListener('click', async () => {
    if (!selectedProjectId) return;
    showGlobalAlert('');
    try {
      const res = await apiJson(`/api/editable-projects/${encodeURIComponent(selectedProjectId)}/duplicate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      });
      populateForm(res.project, res.manifest);
      await loadVersions(res.project.id);
      await loadProjects();
      showGlobalAlert(`Duplicated as "${res.manifest.title}".`);
    } catch (err) {
      showGlobalAlert(`Duplicate failed: ${err.message}`, true);
    }
  });

  $('#cwRerenderBtn')?.addEventListener('click', async () => {
    if (!selectedProjectId) return;
    showGlobalAlert('');
    if (publicConfig.mode === 'cloud') {
      showGlobalAlert('Dedicated cloud rendering worker is not yet deployed. Re-rendering from Cloud Mode is planned for a future phase.', true);
      return;
    }
    try {
      const res = await apiJson(`/api/editable-projects/${encodeURIComponent(selectedProjectId)}/rerender`, {
        method: 'POST',
      });
      showGlobalAlert(`Queued local re-render job ${res.job.job_id} (v${res.version_number}). Track progress in AI Video Creation.`);
    } catch (err) {
      showGlobalAlert(`Re-render failed: ${err.message}`, true);
    }
  });

  // Sidebar navigation integration (self-contained, leaves existing views untouched)
  document.querySelectorAll('.nav-item[data-nav]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const view = $('#cloudView');
      if (!view) return;
      if (btn.dataset.nav === 'Cloud Projects') {
        ['#editorView', '#aiCreationView', '#styleProfilesView', '#multitrackView', '#autoEditView'].forEach((id) => {
          const el = $(id);
          if (el) el.hidden = true;
        });
        const notice = $('#navNotice');
        if (notice) notice.hidden = true;
        view.hidden = false;
        bootstrapCloudView();
      } else {
        view.hidden = true;
      }
    });
  });
})();

