// Service Viewer Frontend Logic (systemd & Docker 통합 대시보드)

// Global State
let currentTab = "systemd";

// systemd State
let allServices = [];
let currentFilter = "all";
let currentSearch = "";
let activeEditService = null;

// Docker State
let allContainers = [];
let currentDockerFilter = "all";
let currentDockerSearch = "";
let dockerAutoPollTimer = null;

// Shared Log Viewer State
let activeLogTarget = null; // { type: 'systemd'|'docker', id: string, name: string }
let logRefreshTimer = null;

// Initialize on DOM ready
document.addEventListener("DOMContentLoaded", () => {
  initEventListeners();
  loadServices();
  loadDockerContainers(true);

  // Background refresh for systemd every 10 seconds
  setInterval(() => {
    if (currentTab === "systemd" && !document.querySelector(".modal-overlay.show")) {
      loadServices(true);
    }
  }, 10000);

  // Background refresh for Docker every 5 seconds (if toggle is active)
  initDockerAutoPolling();
});

function initEventListeners() {
  // Navigation Tabs Switching (systemd vs docker)
  document.querySelectorAll(".nav-tab").forEach(tab => {
    tab.addEventListener("click", () => {
      const targetView = tab.dataset.tab;
      switchTab(targetView);
    });
  });

  // Global Refresh Button
  document.getElementById("btn-refresh").addEventListener("click", () => {
    if (currentTab === "systemd") {
      loadServices();
    } else {
      loadDockerContainers();
    }
  });

  // --- systemd Listeners ---
  document.getElementById("service-search").addEventListener("input", (e) => {
    currentSearch = e.target.value.toLowerCase().trim();
    renderServices();
  });

  document.querySelectorAll("#section-systemd .pill").forEach(pill => {
    pill.addEventListener("click", () => {
      document.querySelectorAll("#section-systemd .pill").forEach(p => p.classList.remove("active"));
      pill.classList.add("active");
      currentFilter = pill.dataset.filter;
      renderServices();
    });
  });

  document.querySelectorAll("#section-systemd .kpi-card").forEach(card => {
    card.addEventListener("click", () => {
      const filter = card.dataset.filter;
      const targetPill = document.querySelector(`#section-systemd .pill[data-filter="${filter}"]`);
      if (targetPill) targetPill.click();
    });
  });

  // --- Docker Listeners ---
  document.getElementById("docker-search").addEventListener("input", (e) => {
    currentDockerSearch = e.target.value.toLowerCase().trim();
    renderDockerContainers();
  });

  document.querySelectorAll("#docker-filter-pills .pill").forEach(pill => {
    pill.addEventListener("click", () => {
      document.querySelectorAll("#docker-filter-pills .pill").forEach(p => p.classList.remove("active"));
      pill.classList.add("active");
      currentDockerFilter = pill.dataset.dockerFilter;
      renderDockerContainers();
    });
  });

  document.querySelectorAll("#section-docker .kpi-card[data-docker-filter]").forEach(card => {
    card.addEventListener("click", () => {
      const filter = card.dataset.dockerFilter;
      const targetPill = document.querySelector(`#docker-filter-pills .pill[data-docker-filter="${filter}"]`);
      if (targetPill) targetPill.click();
    });
  });

  document.getElementById("docker-auto-poll").addEventListener("change", (e) => {
    if (e.target.checked) {
      initDockerAutoPolling();
    } else {
      stopDockerAutoPolling();
    }
  });

  // --- Modal Shared Listeners ---
  document.querySelectorAll("[data-close]").forEach(btn => {
    btn.addEventListener("click", () => {
      const modalId = btn.dataset.close;
      closeModal(modalId);
    });
  });

  document.querySelectorAll(".modal-overlay").forEach(overlay => {
    overlay.addEventListener("click", (e) => {
      if (e.target === overlay) closeModal(overlay.id);
    });
  });

  // Log Modal Controls
  document.getElementById("log-lines").addEventListener("change", () => {
    if (activeLogTarget) loadTargetLogs(activeLogTarget);
  });

  document.getElementById("btn-refresh-logs").addEventListener("click", () => {
    if (activeLogTarget) loadTargetLogs(activeLogTarget);
  });

  document.getElementById("btn-copy-logs").addEventListener("click", () => {
    const logText = document.getElementById("log-terminal").innerText;
    navigator.clipboard.writeText(logText).then(() => {
      showToast("로그가 클립보드에 복사되었습니다.", "success");
    });
  });

  document.getElementById("log-auto-refresh").addEventListener("change", (e) => {
    if (e.target.checked) {
      logRefreshTimer = setInterval(() => {
        if (activeLogTarget) loadTargetLogs(activeLogTarget, true);
      }, 3000);
    } else {
      clearInterval(logRefreshTimer);
      logRefreshTimer = null;
    }
  });

  // Save Unit File (systemd)
  document.getElementById("btn-save-unit").addEventListener("click", handleSaveUnit);
}

// Switch between systemd and Docker tabs
function switchTab(tabName) {
  currentTab = tabName;

  document.querySelectorAll(".nav-tab").forEach(tab => {
    tab.classList.toggle("active", tab.dataset.tab === tabName);
  });

  document.getElementById("section-systemd").style.display = tabName === "systemd" ? "block" : "none";
  document.getElementById("section-docker").style.display = tabName === "docker" ? "block" : "none";

  if (tabName === "systemd") {
    loadServices();
  } else {
    loadDockerContainers();
  }
}

// Docker polling timer management
function initDockerAutoPolling() {
  stopDockerAutoPolling();
  dockerAutoPollTimer = setInterval(() => {
    if (currentTab === "docker" && !document.querySelector(".modal-overlay.show")) {
      loadDockerContainers(true);
    }
  }, 5000);
}

function stopDockerAutoPolling() {
  if (dockerAutoPollTimer) {
    clearInterval(dockerAutoPollTimer);
    dockerAutoPollTimer = null;
  }
}


/* =========================================================================
   1. systemd Services Logic
   ========================================================================= */

async function loadServices(silent = false) {
  const btnRefresh = document.getElementById("btn-refresh");
  if (!silent && currentTab === "systemd") btnRefresh.classList.add("btn-loading");

  try {
    const res = await fetch("/api/services");
    if (!res.ok) throw new Error("서비스 목록을 불러오지 못했습니다.");
    const data = await res.json();

    allServices = data.services || [];
    updateSystemdKPIs(data.stats || {});
    document.getElementById("badge-systemd-count").innerText = allServices.length;
    renderServices();
  } catch (err) {
    if (!silent && currentTab === "systemd") showToast(err.message, "error");
  } finally {
    btnRefresh.classList.remove("btn-loading");
  }
}

function updateSystemdKPIs(stats) {
  document.getElementById("kpi-total").innerText = stats.total || 0;
  document.getElementById("kpi-running").innerText = stats.running || 0;
  document.getElementById("kpi-stopped").innerText = stats.stopped || 0;
  document.getElementById("kpi-failed").innerText = stats.failed || 0;
  document.getElementById("kpi-enabled").innerText = stats.enabled || 0;
}

function renderServices() {
  const grid = document.getElementById("services-grid");
  const emptyState = document.getElementById("empty-state");

  let filtered = allServices.filter(svc => {
    if (currentSearch) {
      const matchName = svc.name.toLowerCase().includes(currentSearch);
      const matchDesc = (svc.description || "").toLowerCase().includes(currentSearch);
      const matchCat = (svc.category || "").toLowerCase().includes(currentSearch);
      if (!matchName && !matchDesc && !matchCat) return false;
    }

    if (currentFilter === "running") return svc.is_running;
    if (currentFilter === "stopped") return !svc.is_running && !svc.is_failed;
    if (currentFilter === "failed") return svc.is_failed;
    if (currentFilter === "enabled") return svc.is_enabled;
    return true;
  });

  if (filtered.length === 0) {
    grid.innerHTML = "";
    emptyState.style.display = "block";
    return;
  }

  emptyState.style.display = "none";
  grid.innerHTML = filtered.map(svc => createServiceCardHTML(svc)).join("");
  attachServiceCardEvents();
}

function createServiceCardHTML(svc) {
  const isRunning = svc.is_running;
  const isFailed = svc.is_failed;
  const cardClass = isRunning ? "running" : (isFailed ? "failed" : "stopped");

  let statusBadge = "";
  if (isRunning) {
    statusBadge = `<span class="status-badge active"><span class="status-pulse"></span> Running</span>`;
  } else if (isFailed) {
    statusBadge = `<span class="status-badge failed">Failed</span>`;
  } else {
    statusBadge = `<span class="status-badge inactive">Stopped</span>`;
  }

  const activeSince = svc.active_since ? formatDate(svc.active_since) : "-";
  const pidDisplay = svc.pid > 0 ? svc.pid : "-";
  const execUser = svc.execution_user || "root";
  const enableBtnLabel = svc.is_enabled ? "⚡ 자동실행 켬" : "⚪ 수동실행";
  const enableBtnClass = svc.is_enabled ? "btn-secondary" : "btn-ghost";

  const isSelf = svc.is_self || svc.name === "service-viewer.service";
  const selfBadge = isSelf ? `<span class="self-tag" title="현재 실행 중인 대시보드 본체">🛡️ 본체</span>` : "";

  return `
    <div class="service-card ${cardClass}" data-name="${svc.name}">
      <div class="card-header">
        <div class="service-title-area">
          <div class="service-name">
            <span>${escapeHTML(svc.name)}</span>
            ${selfBadge}
            <span class="user-tag" title="실행 계정 (User)">👤 ${escapeHTML(execUser)}</span>
            <span class="category-tag">${escapeHTML(svc.category || "Custom")}</span>
          </div>
          <div class="service-desc">${escapeHTML(svc.description || "등록된 설명이 없습니다.")}</div>
        </div>
        ${statusBadge}
      </div>

      <div class="card-metrics">
        <div class="metric-item">
          <span class="metric-label">실행 계정</span>
          <span class="metric-val font-mono">👤 ${escapeHTML(execUser)}</span>
        </div>
        <div class="metric-item">
          <span class="metric-label">PID</span>
          <span class="metric-val font-mono">${pidDisplay}</span>
        </div>
        <div class="metric-item">
          <span class="metric-label">메모리</span>
          <span class="metric-val font-mono">${svc.memory_formatted}</span>
        </div>
        <div class="metric-item">
          <span class="metric-label">시작 시각</span>
          <span class="metric-val">${activeSince}</span>
        </div>
      </div>

      <div class="card-actions">
        <div class="action-group-left">
          ${isSelf ? `
            <button class="btn btn-sm btn-secondary btn-action" data-action="restart" data-name="${svc.name}" title="대시보드 서비스 재시작">
              🔄 재시작
            </button>
            <button class="btn btn-sm btn-ghost" disabled title="자체 보호: 대시보드 자기 자신은 웹 화면에서 중지할 수 없습니다">
              🔒 중지 불가
            </button>
          ` : (isRunning ? `
            <button class="btn btn-sm btn-secondary btn-action" data-action="restart" data-name="${svc.name}" title="서비스 재시작">
              🔄 재시작
            </button>
            <button class="btn btn-sm btn-secondary btn-action" data-action="stop" data-name="${svc.name}" title="서비스 중지">
              ⏹️ 중지
            </button>
            <button class="btn btn-sm ${enableBtnClass} btn-toggle-enable" data-enabled="${svc.is_enabled}" data-name="${svc.name}" title="부팅 시 자동실행 설정 토글">
              ${enableBtnLabel}
            </button>
          ` : `
            <button class="btn btn-sm btn-primary btn-action" data-action="start" data-name="${svc.name}" title="서비스 시작">
              ▶️ 시작
            </button>
            <button class="btn btn-sm ${enableBtnClass} btn-toggle-enable" data-enabled="${svc.is_enabled}" data-name="${svc.name}" title="부팅 시 자동실행 설정 토글">
              ${enableBtnLabel}
            </button>
          `)}
        </div>
        <div class="action-group-right">
          <button class="btn btn-sm btn-secondary btn-view-logs" data-name="${svc.name}" title="실시간 journalctl 로그 보기">
            📜 로그
          </button>
          <button class="btn btn-sm btn-secondary btn-edit-unit" data-name="${svc.name}" title="Unit 파일 직접 편집">
            ✏️ 편집
          </button>
        </div>
      </div>
    </div>
  `;
}

function attachServiceCardEvents() {
  document.querySelectorAll("#section-systemd .btn-action").forEach(btn => {
    btn.addEventListener("click", async () => {
      const name = btn.dataset.name;
      const action = btn.dataset.action;
      await controlService(name, action, btn);
    });
  });

  document.querySelectorAll("#section-systemd .btn-toggle-enable").forEach(btn => {
    btn.addEventListener("click", async () => {
      const name = btn.dataset.name;
      const isCurrentlyEnabled = btn.dataset.enabled === "true";
      const action = isCurrentlyEnabled ? "disable" : "enable";
      await controlService(name, action, btn);
    });
  });

  document.querySelectorAll("#section-systemd .btn-view-logs").forEach(btn => {
    btn.addEventListener("click", () => {
      const name = btn.dataset.name;
      openLogModal({ type: "systemd", id: name, name: name });
    });
  });

  document.querySelectorAll("#section-systemd .btn-edit-unit").forEach(btn => {
    btn.addEventListener("click", () => {
      const name = btn.dataset.name;
      openEditModal(name);
    });
  });
}

async function controlService(name, action, btnEl) {
  if (btnEl) btnEl.disabled = true;
  showToast(`${name} ${action} 요청 중...`, "info");

  try {
    const res = await fetch(`/api/services/${name}/${action}`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "작업에 실패했습니다.");

    showToast(`${name} ${action} 성공`, "success");
    await loadServices(true);
  } catch (err) {
    showToast(`오류: ${err.message}`, "error");
  } finally {
    if (btnEl) btnEl.disabled = false;
  }
}

async function openEditModal(name) {
  activeEditService = name;
  document.getElementById("edit-modal-title").innerText = `Unit 파일 편집: ${name}`;
  document.getElementById("edit-unit-path").innerText = `/etc/systemd/system/${name}`;
  const editor = document.getElementById("edit-unit-content");
  editor.value = "내용을 불러오는 중...";
  openModal("modal-edit-unit");

  try {
    const res = await fetch(`/api/services/${name}`);
    if (!res.ok) throw new Error("Unit 파일을 불러오지 못했습니다.");
    const data = await res.json();
    editor.value = data.unit_content || "";
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function handleSaveUnit() {
  if (!activeEditService) return;
  const content = document.getElementById("edit-unit-content").value;
  const restartAfter = document.getElementById("edit-restart-after").checked;
  const btn = document.getElementById("btn-save-unit");

  btn.disabled = true;
  try {
    const res = await fetch(`/api/services/${activeEditService}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content, restart_after_save: restartAfter })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "저장에 실패했습니다.");

    showToast(`${activeEditService} 저장 및 적용 완료`, "success");
    closeModal("modal-edit-unit");
    loadServices(true);
  } catch (err) {
    showToast(`저장 오류: ${err.message}`, "error");
  } finally {
    btn.disabled = false;
  }
}


/* =========================================================================
   2. Docker Containers Logic (Prometheus-Style Metrics & Control)
   ========================================================================= */

async function loadDockerContainers(silent = false) {
  const btnRefresh = document.getElementById("btn-refresh");
  if (!silent && currentTab === "docker") btnRefresh.classList.add("btn-loading");

  try {
    const res = await fetch("/api/docker/containers");
    if (!res.ok) throw new Error("도커 컨테이너 목록을 불러오지 못했습니다.");
    const data = await res.json();

    allContainers = data.containers || [];
    updateDockerBanner(data.is_live, data.message);
    updateDockerKPIs(data.stats || {});
    document.getElementById("badge-docker-count").innerText = allContainers.length;
    renderDockerContainers();
  } catch (err) {
    if (!silent && currentTab === "docker") showToast(err.message, "error");
  } finally {
    btnRefresh.classList.remove("btn-loading");
  }
}

function updateDockerBanner(isLive, message) {
  const banner = document.getElementById("docker-status-banner");
  const icon = document.getElementById("docker-status-icon");
  const body = document.getElementById("docker-status-body");

  banner.className = "alert-banner";
  if (isLive) {
    banner.classList.add("banner-live");
    icon.innerText = "🟢";
    body.innerHTML = `<strong>Docker 엔진 실시간 연결됨:</strong> 컨테이너 실시간 메트릭(CPU, RAM, Net, IO) 수집 및 제어 활성 &bull; <code>/metrics</code> Prometheus 스크랩 대기 중`;
  } else {
    banner.classList.add("banner-simulated");
    icon.innerText = "ℹ️";
    body.innerHTML = `<strong>안내 (시뮬레이션 모드):</strong> ${escapeHTML(message)} <br><span style="font-size:0.75rem; color:#475569;">실제 도커 데몬 구동 시 자동으로 실시간 메트릭으로 전환됩니다. 아래에서 시작/중지/로그/상세조회 기능을 테스트해 보실 수 있습니다.</span>`;
  }
}

function updateDockerKPIs(stats) {
  document.getElementById("docker-kpi-total").innerText = stats.total || 0;
  document.getElementById("docker-kpi-running").innerText = stats.running || 0;
  document.getElementById("docker-kpi-stopped").innerText = stats.stopped || 0;
  document.getElementById("docker-kpi-paused").innerText = stats.paused || 0;
  document.getElementById("docker-kpi-cpu").innerText = `${stats.total_cpu || 0.0}%`;
  document.getElementById("docker-kpi-mem").innerText = stats.total_mem_str || "0 B";
}

function renderDockerContainers() {
  const grid = document.getElementById("docker-grid");
  const emptyState = document.getElementById("docker-empty-state");

  let filtered = allContainers.filter(c => {
    if (currentDockerSearch) {
      const matchName = c.name.toLowerCase().includes(currentDockerSearch);
      const matchImg = c.image.toLowerCase().includes(currentDockerSearch);
      const matchPorts = (c.ports || []).some(p => p.display.toLowerCase().includes(currentDockerSearch));
      if (!matchName && !matchImg && !matchPorts) return false;
    }

    if (currentDockerFilter === "running") return c.state === "running";
    if (currentDockerFilter === "stopped") return c.state === "exited" || c.state === "stopped";
    if (currentDockerFilter === "paused") return c.state === "paused";
    return true;
  });

  if (filtered.length === 0) {
    grid.innerHTML = "";
    emptyState.style.display = "block";
    return;
  }

  emptyState.style.display = "none";
  grid.innerHTML = filtered.map(c => createDockerCardHTML(c)).join("");
  attachDockerCardEvents();
}

function createDockerCardHTML(c) {
  const isRunning = c.state === "running";
  const isPaused = c.state === "paused";
  const cardClass = isRunning ? "running" : (isPaused ? "stopped" : "stopped");

  let statusBadge = "";
  if (isRunning) {
    statusBadge = `<span class="status-badge active"><span class="status-pulse"></span> Running</span>`;
  } else if (isPaused) {
    statusBadge = `<span class="status-badge paused">⏸️ Paused</span>`;
  } else {
    statusBadge = `<span class="status-badge inactive">⚪ Exited</span>`;
  }

  const m = c.metrics || {};
  const cpuPct = m.cpu_percent || 0.0;
  const cpuBarColor = cpuPct > 80 ? "danger" : (cpuPct > 50 ? "warning" : "success");

  const memPct = m.memory_percent || 0.0;
  const memBarColor = memPct > 85 ? "danger" : (memPct > 60 ? "warning" : "primary");
  const memUsedStr = m.memory_used_str || "0 B";
  const memLimitStr = m.memory_limit_str || "0 B";

  const netRxStr = m.network_rx_str || "0 B";
  const netTxStr = m.network_tx_str || "0 B";

  const blkReadStr = m.block_read_str || "0 B";
  const blkWriteStr = m.block_write_str || "0 B";

  const portChips = (c.ports || []).map(p => `<span class="port-chip">${escapeHTML(p.display)}</span>`).join("");

  return `
    <div class="service-card ${cardClass}" data-container-id="${c.id}">
      <div class="card-header">
        <div class="service-title-area">
          <div class="service-name">
            <span>🐳 ${escapeHTML(c.name)}</span>
            <span class="container-short-id">${c.short_id}</span>
            <span class="image-tag" title="${escapeHTML(c.image)}">📦 ${escapeHTML(c.image)}</span>
          </div>
          <div class="service-desc font-mono" style="font-size:0.75rem;">${escapeHTML(c.command || "")}</div>
        </div>
        ${statusBadge}
      </div>

      <!-- Prometheus-Style Real-Time Metric Gauges -->
      <div class="card-metrics" style="grid-template-columns: repeat(2, 1fr);">
        <!-- CPU Gauge -->
        <div class="metric-gauge">
          <div class="gauge-row">
            <span class="gauge-label">⚡ CPU 사용률</span>
            <span class="gauge-val">${cpuPct.toFixed(1)}%</span>
          </div>
          <div class="gauge-bar-track">
            <div class="gauge-bar-fill ${cpuBarColor}" style="width: ${Math.min(cpuPct, 100)}%;"></div>
          </div>
        </div>

        <!-- Memory Gauge -->
        <div class="metric-gauge">
          <div class="gauge-row">
            <span class="gauge-label">🧠 메모리 (${memPct.toFixed(1)}%)</span>
            <span class="gauge-val">${memUsedStr} / ${memLimitStr}</span>
          </div>
          <div class="gauge-bar-track">
            <div class="gauge-bar-fill ${memBarColor}" style="width: ${Math.min(memPct, 100)}%;"></div>
          </div>
        </div>

        <!-- Network I/O -->
        <div class="metric-item">
          <span class="metric-label">🌐 네트워크 I/O</span>
          <span class="metric-val font-mono" style="font-size:0.75rem;">↓ ${netRxStr} &bull; ↑ ${netTxStr}</span>
        </div>

        <!-- Block I/O -->
        <div class="metric-item">
          <span class="metric-label">💾 디스크 I/O</span>
          <span class="metric-val font-mono" style="font-size:0.75rem;">R ${blkReadStr} &bull; W ${blkWriteStr}</span>
        </div>

        <!-- Status & Uptime -->
        <div class="metric-item">
          <span class="metric-label">상태 / 가동시간</span>
          <span class="metric-val" style="font-size:0.75rem;">${escapeHTML(c.status || "-")}</span>
        </div>

        <!-- Port Bindings -->
        <div class="metric-item">
          <span class="metric-label">포트 매핑</span>
          <div class="ports-wrap">${portChips || '<span style="color:var(--text-muted);font-size:0.72rem;">없음</span>'}</div>
        </div>
      </div>

      <div class="card-actions">
        <div class="action-group-left">
          ${isRunning ? `
            <button class="btn btn-sm btn-secondary btn-docker-action" data-action="restart" data-id="${c.id}" title="컨테이너 재시작">
              🔄 재시작
            </button>
            <button class="btn btn-sm btn-secondary btn-docker-action" data-action="stop" data-id="${c.id}" title="컨테이너 중지">
              ⏹️ 중지
            </button>
            <button class="btn btn-sm btn-ghost btn-docker-action" data-action="pause" data-id="${c.id}" title="컨테이너 일시중지">
              ⏸️ 일시중지
            </button>
          ` : (isPaused ? `
            <button class="btn btn-sm btn-primary btn-docker-action" data-action="unpause" data-id="${c.id}" title="컨테이너 재개">
              ▶️ 재개
            </button>
            <button class="btn btn-sm btn-secondary btn-docker-action" data-action="stop" data-id="${c.id}" title="컨테이너 중지">
              ⏹️ 중지
            </button>
          ` : `
            <button class="btn btn-sm btn-primary btn-docker-action" data-action="start" data-id="${c.id}" title="컨테이너 시작">
              ▶️ 시작
            </button>
          `)}
        </div>
        <div class="action-group-right">
          <button class="btn btn-sm btn-secondary btn-docker-logs" data-id="${c.id}" data-name="${c.name}" title="실시간 Docker 로그 보기">
            📜 로그
          </button>
          <button class="btn btn-sm btn-secondary btn-docker-inspect" data-id="${c.id}" data-name="${c.name}" title="컨테이너 세부정보 (Inspect)">
            🔍 상세
          </button>
        </div>
      </div>
    </div>
  `;
}

function attachDockerCardEvents() {
  document.querySelectorAll("#section-docker .btn-docker-action").forEach(btn => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.id;
      const action = btn.dataset.action;
      await controlDockerContainer(id, action, btn);
    });
  });

  document.querySelectorAll("#section-docker .btn-docker-logs").forEach(btn => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.id;
      const name = btn.dataset.name;
      openLogModal({ type: "docker", id: id, name: name });
    });
  });

  document.querySelectorAll("#section-docker .btn-docker-inspect").forEach(btn => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.id;
      const name = btn.dataset.name;
      openDockerInspectModal(id, name);
    });
  });
}

async function controlDockerContainer(id, action, btnEl) {
  if (btnEl) btnEl.disabled = true;
  showToast(`컨테이너 ${action} 요청 중...`, "info");

  try {
    const res = await fetch(`/api/docker/containers/${id}/${action}`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "작업에 실패했습니다.");

    showToast(data.message || `컨테이너 ${action} 완료`, "success");
    await loadDockerContainers(true);
  } catch (err) {
    showToast(`오류: ${err.message}`, "error");
  } finally {
    if (btnEl) btnEl.disabled = false;
  }
}

async function openDockerInspectModal(id, name) {
  document.getElementById("inspect-modal-title").innerText = `컨테이너 상세 정보: ${name} (${id.slice(0, 12)})`;
  const body = document.getElementById("inspect-modal-body");
  body.innerHTML = "<p>정보를 불러오는 중입니다...</p>";
  openModal("modal-docker-inspect");

  try {
    const res = await fetch(`/api/docker/containers/${id}`);
    if (!res.ok) throw new Error("컨테이너 정보를 불러오지 못했습니다.");
    const data = await res.json();
    const info = data.inspect || {};

    const state = info.State || {};
    const config = info.Config || {};
    const net = info.NetworkSettings || {};
    const mounts = info.Mounts || [];
    const envs = config.Env || [];

    body.innerHTML = `
      <div class="inspect-section">
        <div class="inspect-section-title">기본 정보 (General)</div>
        <table class="inspect-table">
          <tr><th>컨테이너 ID</th><td class="font-mono">${info.Id || id}</td></tr>
          <tr><th>컨테이너 이름</th><td>${info.Name || name}</td></tr>
          <tr><th>생성 시각</th><td>${info.Created || "-"}</td></tr>
          <tr><th>이미지</th><td class="font-mono">${config.Image || "-"}</td></tr>
          <tr><th>실행 상태</th><td><strong>${state.Status || "-"}</strong> (PID: ${state.Pid || "-"})</td></tr>
          <tr><th>실행 커맨드</th><td class="font-mono">${(config.Cmd || []).join(" ") || "-"}</td></tr>
          <tr><th>작업 디렉토리</th><td class="font-mono">${config.WorkingDir || "/"}</td></tr>
        </table>
      </div>

      <div class="inspect-section">
        <div class="inspect-section-title">네트워크 설정 (Network)</div>
        <table class="inspect-table">
          <tr><th>IP 주소</th><td class="font-mono">${net.IPAddress || "Host / None"}</td></tr>
          <tr><th>게이트웨이</th><td class="font-mono">${net.Gateway || "-"}</td></tr>
          <tr><th>네트워크 모드</th><td>${info.HostConfig?.NetworkMode || "bridge"}</td></tr>
        </table>
      </div>

      <div class="inspect-section">
        <div class="inspect-section-title">볼륨 및 마운트 (Mounts: ${mounts.length}개)</div>
        ${mounts.length > 0 ? `
          <table class="inspect-table">
            <thead>
              <tr><th>유형</th><th>호스트 소스</th><th>컨테이너 경로</th><th>모드</th></tr>
            </thead>
            <tbody>
              ${mounts.map(m => `
                <tr>
                  <td>${m.Type}</td>
                  <td class="font-mono">${m.Source}</td>
                  <td class="font-mono">${m.Destination}</td>
                  <td>${m.Mode || (m.RW ? "rw" : "ro")}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        ` : `<p style="font-size:0.8rem; color:var(--text-muted);">연결된 볼륨 또는 바인드 마운트가 없습니다.</p>`}
      </div>

      <div class="inspect-section">
        <div class="inspect-section-title">환경 변수 (Environment Variables: ${envs.length}개)</div>
        <div class="env-container">
          ${envs.length > 0 ? envs.map(e => {
            const eqIdx = e.indexOf("=");
            if (eqIdx !== -1) {
              const k = e.slice(0, eqIdx);
              const v = e.slice(eqIdx + 1);
              return `<div class="env-line"><span class="env-key">${escapeHTML(k)}</span>=${escapeHTML(v)}</div>`;
            }
            return `<div class="env-line">${escapeHTML(e)}</div>`;
          }).join("") : `<div class="env-line">설정된 환경변수가 없습니다.</div>`}
        </div>
      </div>
    `;
  } catch (err) {
    body.innerHTML = `<p style="color:var(--danger);">오류: ${escapeHTML(err.message)}</p>`;
  }
}


/* =========================================================================
   3. Unified Log Viewer (systemd & Docker)
   ========================================================================= */

function openLogModal(target) {
  activeLogTarget = target;
  const isDocker = target.type === "docker";
  const title = isDocker ? `Docker 실시간 로그: ${target.name}` : `systemd 실시간 로그: ${target.name}`;
  const hint = isDocker ? `docker logs --tail <lines> ${target.id.slice(0, 12)}` : `journalctl -u ${target.name} --no-pager`;

  document.getElementById("log-modal-title").innerText = title;
  document.getElementById("log-modal-hint").innerText = hint;
  document.getElementById("log-terminal").innerText = "로그를 불러오는 중입니다...";
  openModal("modal-logs");
  loadTargetLogs(target);
}

async function loadTargetLogs(target, silent = false) {
  const lines = document.getElementById("log-lines").value;
  const isDocker = target.type === "docker";
  const url = isDocker ? `/api/docker/containers/${target.id}/logs?lines=${lines}` : `/api/services/${target.name}/logs?lines=${lines}`;

  try {
    const res = await fetch(url);
    if (!res.ok) throw new Error("로그를 가져올 수 없습니다.");
    const data = await res.json();

    const terminal = document.getElementById("log-terminal");
    terminal.innerText = data.logs || "(출력된 로그가 없습니다)";
    terminal.scrollTop = terminal.scrollHeight;
  } catch (err) {
    if (!silent) showToast(err.message, "error");
  }
}


/* =========================================================================
   4. Modal & Toast Utilities
   ========================================================================= */

function openModal(id) {
  const modal = document.getElementById(id);
  if (modal) modal.classList.add("show");
}

function closeModal(id) {
  const modal = document.getElementById(id);
  if (modal) modal.classList.remove("show");
  if (id === "modal-logs" && logRefreshTimer) {
    clearInterval(logRefreshTimer);
    logRefreshTimer = null;
    document.getElementById("log-auto-refresh").checked = false;
  }
}

function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  const toast = document.createElement("div");
  toast.className = `toast ${type}`;

  const icon = type === "success" ? "✅" : (type === "error" ? "❌" : "ℹ️");
  toast.innerHTML = `<span>${icon}</span> <span>${escapeHTML(message)}</span>`;

  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transform = "translateY(10px)";
    setTimeout(() => toast.remove(), 200);
  }, 4000);
}

function formatDate(dateStr) {
  try {
    const d = new Date(dateStr);
    if (isNaN(d.getTime())) return dateStr.split(" ")[1] || dateStr;
    return d.toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
  } catch {
    return dateStr;
  }
}

function escapeHTML(str) {
  if (!str) return "";
  return str.replace(/[&<>'"]/g, tag => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    "'": '&#39;',
    '"': '&quot;'
  }[tag] || tag));
}
