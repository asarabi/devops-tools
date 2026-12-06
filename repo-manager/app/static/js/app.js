document.addEventListener('DOMContentLoaded', () => {
  let currentDryRunResults = null;
  let lastVerifiedInput = '';
  let activeFilter = 'ALL';
  let searchTerm = '';

  const rawInput = document.getElementById('rawInput');
  const lineCountBadge = document.getElementById('lineCountBadge');
  const validLineBadge = document.getElementById('validLineBadge');
  const btnDryRun = document.getElementById('btnDryRun');
  const btnLoadSample = document.getElementById('btnLoadSample');
  const btnClear = document.getElementById('btnClear');
  const btnUploadFile = document.getElementById('btnUploadFile');
  const fileInput = document.getElementById('fileInput');

  const resultsTableBody = document.getElementById('resultsTableBody');
  const tableSearchInput = document.getElementById('tableSearchInput');
  const statTotal = document.getElementById('statTotal');
  const statReady = document.getElementById('statReady');
  const statWarning = document.getElementById('statWarning');
  const statError = document.getElementById('statError');

  const dockTargetSummary = document.getElementById('dockTargetSummary');
  const chkSkipErrors = document.getElementById('chkSkipErrors');
  const chkAllowOverwrite = document.getElementById('chkAllowOverwrite');
  const btnExecuteTrigger = document.getElementById('btnExecuteTrigger');

  const executeConfirmModal = new bootstrap.Modal(document.getElementById('executeConfirmModal'));
  const executionResultModal = new bootstrap.Modal(document.getElementById('executionResultModal'));
  const historyModal = new bootstrap.Modal(document.getElementById('historyModal'));
  const btnConfirmExecute = document.getElementById('btnConfirmExecute');
  const btnViewHistory = document.getElementById('btnViewHistory');
  const historyListContainer = document.getElementById('historyListContainer');

  const EMPTY_TABLE_HTML = `
    <tr><td colspan="7">
      <div class="empty-state">
        <i class="bi bi-arrow-repeat"></i>
        <p>상단에 대상 목록을 입력한 뒤 <strong>Dry-Run 검증</strong> 버튼을 눌러주세요.</p>
      </div>
    </td></tr>`;

  const SAMPLE_DATA = `# 형식: from-repo from-branch to-repo to-branch
backend/auth-service main backend/auth-service-v2 main
mobile/android-app release/2.4 mobile/android-app release/2.4
infra/k8s-manifests dev infra/k8s-manifests staging
# 아래는 주의/오류 시뮬레이션 데이터입니다
legacy/old-gateway main legacy/old-gateway overwrite-test
legacy/notfound-repo main infra/new-repo main
frontend/portal-web missing frontend/portal-web feature/new`;

  initBackendStatus();
  updateInputStats();

  // Prevent hash navigation jump on sidebar links
  document.querySelectorAll('.nav-item-link[href="#"]').forEach((link) => {
    link.addEventListener('click', (e) => e.preventDefault());
  });

  rawInput.addEventListener('input', () => {
    updateInputStats();
    if (currentDryRunResults && rawInput.value.trim() !== lastVerifiedInput) {
      invalidateDryRun();
    }
  });

  // Drag & Drop support for .txt / .csv / .tsv files on textarea
  ['dragenter', 'dragover'].forEach((evtName) => {
    rawInput.addEventListener(evtName, (e) => {
      e.preventDefault();
      e.stopPropagation();
      rawInput.classList.add('border-primary');
    });
  });

  ['dragleave', 'drop'].forEach((evtName) => {
    rawInput.addEventListener(evtName, (e) => {
      e.preventDefault();
      e.stopPropagation();
      rawInput.classList.remove('border-primary');
    });
  });

  rawInput.addEventListener('drop', (e) => {
    const file = e.dataTransfer?.files?.[0];
    if (file) loadUploadedFile(file);
  });

  btnLoadSample.addEventListener('click', () => {
    rawInput.value = SAMPLE_DATA;
    invalidateDryRun();
    updateInputStats();
  });

  btnClear.addEventListener('click', () => {
    rawInput.value = '';
    invalidateDryRun(true);
    updateInputStats();
  });

  btnUploadFile.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', (e) => {
    if (e.target.files && e.target.files.length > 0) {
      loadUploadedFile(e.target.files[0]);
      e.target.value = '';
    }
  });

  function loadUploadedFile(file) {
    const reader = new FileReader();
    reader.onload = (ev) => {
      rawInput.value = String(ev.target?.result || '');
      invalidateDryRun();
      updateInputStats();
    };
    reader.readAsText(file);
  }

  function invalidateDryRun(resetTable = false) {
    currentDryRunResults = null;
    lastVerifiedInput = '';
    dockTargetSummary.textContent = '0개 (재검증 필요)';
    btnExecuteTrigger.disabled = true;
    if (resetTable) {
      statTotal.textContent = '0';
      statReady.textContent = '0';
      statWarning.textContent = '0';
      statError.textContent = '0';
      dockTargetSummary.textContent = '0개';
      resultsTableBody.innerHTML = EMPTY_TABLE_HTML;
    }
  }

  function updateInputStats() {
    const text = rawInput.value.trim();
    if (!text) {
      lineCountBadge.textContent = '0 lines';
      validLineBadge.textContent = '0개 항목 인식됨';
      btnDryRun.disabled = true;
      return;
    }
    const lines = text.split('\n');
    let validCount = 0;
    let totalLines = 0;
    for (const line of lines) {
      const t = line.trim();
      if (!t || t.startsWith('#')) continue;
      totalLines++;
      if (t.split(/[\s,]+/).length === 4) validCount++;
    }
    lineCountBadge.textContent = `${lines.length} lines (${totalLines} active)`;
    validLineBadge.textContent = `${validCount}개 항목 인식됨`;
    // Allow Dry-Run whenever there is any non-comment input so format errors can be diagnosed
    btnDryRun.disabled = totalLines === 0;
  }

  async function extractErrorMessage(resp, fallback) {
    try {
      const data = await resp.json();
      return data.detail || data.message || fallback;
    } catch {
      return `${fallback} (HTTP ${resp.status})`;
    }
  }

  btnDryRun.addEventListener('click', async () => {
    const text = rawInput.value.trim();
    if (!text) return;
    btnDryRun.disabled = true;
    btnDryRun.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span> 검증 중...';
    try {
      const resp = await fetch('/api/dry-run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ raw_text: text }),
      });
      if (!resp.ok) throw new Error(await extractErrorMessage(resp, '검증 실패'));
      currentDryRunResults = await resp.json();
      lastVerifiedInput = text;
      renderDryRunResults(currentDryRunResults);
    } catch (err) {
      alert(`Dry-Run 오류: ${err.message}`);
    } finally {
      btnDryRun.disabled = false;
      btnDryRun.innerHTML = '<i class="bi bi-play-fill"></i> Dry-Run 검증';
    }
  });

  function renderDryRunResults(data) {
    statTotal.textContent = data.total;
    statReady.textContent = data.summary.ready;
    statWarning.textContent = data.summary.warning;
    statError.textContent = data.summary.error;

    document.querySelectorAll('.kpi-chip').forEach((c) => c.classList.remove('active'));
    document.querySelector('.kpi-chip[data-filter="ALL"]')?.classList.add('active');
    activeFilter = 'ALL';

    updateDockCount();
    renderTable();
  }

  function getExecutableCount() {
    if (!currentDryRunResults) return 0;
    const ready = currentDryRunResults.summary.ready || 0;
    const warn = chkAllowOverwrite.checked ? (currentDryRunResults.summary.warning || 0) : 0;
    return ready + warn;
  }

  function updateDockCount() {
    if (!currentDryRunResults) return;
    const count = getExecutableCount();
    dockTargetSummary.textContent = `${count}개`;
    btnExecuteTrigger.disabled = count === 0;
  }

  document.querySelectorAll('.kpi-chip').forEach((chip) => {
    chip.addEventListener('click', () => {
      document.querySelectorAll('.kpi-chip').forEach((c) => c.classList.remove('active'));
      chip.classList.add('active');
      activeFilter = chip.dataset.filter;
      renderTable();
    });
  });

  tableSearchInput.addEventListener('input', (e) => {
    searchTerm = e.target.value.toLowerCase();
    renderTable();
  });
  chkAllowOverwrite.addEventListener('change', updateDockCount);
  chkSkipErrors.addEventListener('change', updateDockCount);

  function renderTable() {
    if (!currentDryRunResults || !currentDryRunResults.results) return;
    const filtered = currentDryRunResults.results.filter((item) => {
      if (activeFilter !== 'ALL' && item.status !== activeFilter) return false;
      if (searchTerm) {
        return `${item.from_repo || ''} ${item.from_branch || ''} ${item.to_repo || ''} ${item.to_branch || ''} ${item.message || ''}`
          .toLowerCase()
          .includes(searchTerm);
      }
      return true;
    });

    resultsTableBody.innerHTML = '';
    if (filtered.length === 0) {
      resultsTableBody.innerHTML =
        '<tr><td colspan="7"><div class="empty-state"><i class="bi bi-inbox"></i><p>조건에 맞는 항목이 없습니다.</p></div></td></tr>';
      return;
    }

    filtered.forEach((item) => {
      const tr = document.createElement('tr');
      let badge = '';
      if (item.status === 'READY') {
        badge = '<span class="status-badge ready"><i class="bi bi-check-circle-fill"></i> Ready</span>';
      } else if (item.status === 'WARNING') {
        badge = '<span class="status-badge warn"><i class="bi bi-exclamation-triangle-fill"></i> Warning</span>';
      } else {
        badge = '<span class="status-badge err"><i class="bi bi-x-circle-fill"></i> Error</span>';
      }
      tr.innerHTML = `
        <td class="text-muted text-center">${esc(item.line_num ?? '-')}</td>
        <td>
          <span class="code-label">${esc(item.from_repo)}</span>
          <span class="code-label branch ms-1">${esc(item.from_branch)}</span>
        </td>
        <td class="text-center text-muted"><i class="bi bi-arrow-right"></i></td>
        <td>
          <span class="code-label">${esc(item.to_repo)}</span>
          <span class="code-label branch ms-1">${esc(item.to_branch)}</span>
        </td>
        <td><span class="action-label">${esc(item.action || 'SYNC')}</span></td>
        <td>${badge}</td>
        <td class="text-muted" style="font-size:12px;">${esc(item.message)}</td>
      `;
      resultsTableBody.appendChild(tr);
    });
  }

  btnExecuteTrigger.addEventListener('click', () => {
    if (!currentDryRunResults) return;
    const readyCount = currentDryRunResults.summary.ready || 0;
    const warnExecuted = chkAllowOverwrite.checked ? (currentDryRunResults.summary.warning || 0) : 0;
    document.getElementById('modalReadyCount').textContent = readyCount;
    document.getElementById('modalWarningCount').textContent = warnExecuted;
    document.getElementById('modalOverwriteWarning').style.display = warnExecuted > 0 ? 'block' : 'none';
    executeConfirmModal.show();
  });

  btnConfirmExecute.addEventListener('click', async () => {
    if (!currentDryRunResults) return;
    btnConfirmExecute.disabled = true;
    btnConfirmExecute.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span> 전송 중...';
    try {
      const resp = await fetch('/api/execute', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          raw_text: lastVerifiedInput || rawInput.value,
          items: currentDryRunResults.results,
          options: {
            skip_errors: chkSkipErrors.checked,
            allow_overwrite: chkAllowOverwrite.checked,
          },
        }),
      });
      if (!resp.ok) throw new Error(await extractErrorMessage(resp, '실행 실패'));
      const result = await resp.json();
      executeConfirmModal.hide();

      document.getElementById('execResultId').textContent = result.id || '-';
      document.getElementById('execResultTimestamp').textContent = result.timestamp || '-';
      document.getElementById('execResultExecutedCount').textContent = result.executed_items ?? 0;
      const statusBadge = document.getElementById('execResultStatus');
      statusBadge.textContent = result.status || '-';
      statusBadge.className = `badge ${
        result.status === 'QUEUED' ? 'bg-success' : (result.status === 'FAILED' ? 'bg-danger' : 'bg-info')
      }`;

      const link = document.getElementById('execResultJenkinsLink');
      if (isSafeHttpUrl(result.build_url)) {
        link.href = result.build_url;
        link.style.display = 'inline-flex';
      } else {
        link.style.display = 'none';
      }
      executionResultModal.show();
    } catch (err) {
      alert(`실행 오류: ${err.message}`);
    } finally {
      btnConfirmExecute.disabled = false;
      btnConfirmExecute.innerHTML = '<i class="bi bi-play-fill"></i> 실행 확인';
    }
  });

  btnViewHistory.addEventListener('click', (e) => {
    e.preventDefault();
    historyModal.show();
    refreshHistoryList();
  });

  // Event delegation for history actions (Rerun / Delete) — no inline onclick XSS risk
  historyListContainer.addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-action]');
    if (!btn) return;
    const action = btn.dataset.action;
    const execId = btn.dataset.id;
    if (!execId) return;

    if (action === 'rerun') {
      await loadPastExecution(execId);
    } else if (action === 'delete') {
      await deletePastExecution(execId, btn);
    }
  });

  async function refreshHistoryList() {
    historyListContainer.innerHTML =
      '<div class="text-center py-4 text-muted"><span class="spinner-border spinner-border-sm me-1"></span> 로딩 중...</div>';
    try {
      const resp = await fetch('/api/history');
      if (!resp.ok) throw new Error(await extractErrorMessage(resp, '이력 조회 실패'));
      const data = await resp.json();
      if (!data.history || data.history.length === 0) {
        historyListContainer.innerHTML = '<div class="text-center py-4 text-muted">아직 실행 이력이 없습니다.</div>';
        return;
      }
      historyListContainer.innerHTML = '';
      data.history.forEach((item) => {
        const d = document.createElement('div');
        d.className = 'p-3 mb-2 bg-light rounded border';
        d.style.fontSize = '13px';
        const statusClass =
          item.status === 'QUEUED' ? 'bg-success' : (item.status === 'FAILED' ? 'bg-danger' : 'bg-info');
        const safeUrl = isSafeHttpUrl(item.build_url) ? item.build_url : '';
        const linkHtml = safeUrl
          ? `<a href="${esc(safeUrl)}" target="_blank" rel="noopener noreferrer" class="btn-app sm primary"><i class="bi bi-box-arrow-up-right"></i> Jenkins</a>`
          : '';
        d.innerHTML = `
          <div class="d-flex justify-content-between align-items-center mb-1">
            <strong>${esc(item.job_name)} #${esc(item.build_number ?? '-')}</strong>
            <span class="badge ${statusClass}">${esc(item.status)}</span>
          </div>
          <div class="text-muted small mb-2">
            ${esc(item.timestamp)} · 실행: ${esc(item.executed_items ?? 0)}건 · 제외: ${esc(item.skipped_items ?? 0)}건
          </div>
          <div class="d-flex justify-content-between align-items-center gap-2">
            <span class="text-secondary small">${esc(item.note)}</span>
            <div class="d-flex gap-1">
              <button type="button" class="btn-app sm" data-action="rerun" data-id="${esc(item.id)}"><i class="bi bi-arrow-counterclockwise"></i> 재수행</button>
              ${linkHtml}
              <button type="button" class="btn-app sm text-danger" data-action="delete" data-id="${esc(item.id)}" title="이력 삭제"><i class="bi bi-trash"></i></button>
            </div>
          </div>
        `;
        historyListContainer.appendChild(d);
      });
    } catch (err) {
      historyListContainer.innerHTML = `<div class="text-danger p-3">${esc(err.message)}</div>`;
    }
  }

  async function loadPastExecution(executionId) {
    try {
      const resp = await fetch(`/api/history/${encodeURIComponent(executionId)}`);
      if (!resp.ok) throw new Error(await extractErrorMessage(resp, '이력 조회 실패'));
      const record = await resp.json();

      if (record.input_text) {
        rawInput.value = record.input_text;
        invalidateDryRun();
        updateInputStats();
        historyModal.hide();
      } else {
        alert('이 실행 기록에는 원본 입력 데이터가 저장되어 있지 않습니다.');
      }
    } catch (err) {
      alert(`이력 불러오기 실패: ${err.message}`);
    }
  }

  async function deletePastExecution(executionId, btn) {
    if (!confirm(`실행 이력(${executionId})을 삭제하시겠습니까?`)) return;
    btn.disabled = true;
    try {
      const resp = await fetch(`/api/history/${encodeURIComponent(executionId)}`, { method: 'DELETE' });
      if (!resp.ok) throw new Error(await extractErrorMessage(resp, '이력 삭제 실패'));
      await refreshHistoryList();
    } catch (err) {
      alert(`삭제 실패: ${err.message}`);
      btn.disabled = false;
    }
  }

  async function initBackendStatus() {
    try {
      const resp = await fetch('/api/jenkins/config');
      if (!resp.ok) return;
      const info = await resp.json();
      const jp = document.getElementById('jenkinsPill');
      const rp = document.getElementById('repoScopePill');
      if (jp && info.jenkins) {
        jp.innerHTML = `<span class="status-dot"></span><span>Jenkins: ${esc(info.jenkins.job_name)}</span>`;
      }
      if (rp && info.repo_scope) {
        if (info.repo_scope.configured) {
          rp.innerHTML = '<span class="status-dot"></span><span>Backend: repo-scope</span>';
        } else {
          rp.innerHTML = '<span class="status-dot offline"></span><span>Backend: Simulator</span>';
        }
      }
    } catch {
      // Ignore transient startup status check failures
    }
  }

  function isSafeHttpUrl(url) {
    if (!url || typeof url !== 'string') return false;
    try {
      const parsed = new URL(url, window.location.origin);
      return parsed.protocol === 'http:' || parsed.protocol === 'https:';
    } catch {
      return false;
    }
  }

  function esc(s) {
    if (s === null || s === undefined) return '';
    return String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }
});
