// Service Viewer Frontend Logic (systemd & Docker 통합 대시보드)

const DOCKER_ONLY = Boolean(window.DOCKER_ONLY);

// Global State
let currentTab = DOCKER_ONLY ? "docker" : "systemd";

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

document.addEventListener("DOMContentLoaded", () => {
  initEventListeners();

  if (DOCKER_ONLY) {
    loadDockerContainers();
  } else {
    loadServices();
    loadDockerContainers(true);

    // Background refresh for systemd every 10 seconds
    setInterval(() => {
      if (currentTab === "systemd" && !document.querySelector(".modal-overlay.show")) {
        loadServices(true);
      }
    }, 10000);
  }

  initDockerAutoPolling();
});

function initEventListeners() {
  // Navigation Tabs Switching
  document.querySelectorAll(".nav-tab").forEach(tab => {
    tab.addEventListener("click", () => switchTab(tab.dataset.tab));
  });

  // Global Refresh Button
  const btnRefresh = document.getElementById("btn-refresh");
  if (btnRefresh) {
    btnRefresh.addEventListener("click", () => {
      if (currentTab === "systemd" && !DOCKER_ONLY) {
        loadServices();
      } else {
        loadDockerContainers();
      }
    });
  }

  // --- systemd Listeners (only when systemd section exists) ---
  if (!DOCKER_ONLY) {
    const svcSearch = document.getElementById("service-search");
    if (svcSearch) {
      svcSearch.addEventListener("input", (e) => {
        currentSearch = e.target.value.toLowerCase().trim();
        renderServices();
      });
    }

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
        const targetPill = document.querySelector(`#section-systemd .pill[data-filter="${card.dataset.filter}"]`);
        if (targetPill) targetPill.click();
      });
    });

    // Event delegation for systemd card buttons
    const servicesGrid = document.getElementById("services-grid");
    if (servicesGrid) {
      servicesGrid.addEventListener("click", async (e) => {
        const btn = e.target.closest("button");
        if (!btn || btn.disabled) return;
        const name = btn.dataset.name;
        if (!name) return;

        if (btn.classList.contains("btn-action")) {
          await controlService(name, btn.dataset.action, btn);
        } else if (btn.classList.contains("btn-toggle-enable")) {
          const action = btn.dataset.enabled === "true" ? "disable" : "enable";
          await controlService(name, action, btn);
        } else if (btn.classList.contains("btn-view-logs")) {
          openLogModal({ type: "systemd", id: name, name });
        } else if (btn.classList.contains("btn-edit-unit")) {
          openEditModal(name);
        }
      });
    }

    const btnSaveUnit = document.getElementById("btn-save-unit");
    if (btnSaveUnit) {
      btnSaveUnit.addEventListener("click", handleSaveUnit);
    }
  }

  // --- Docker Listeners ---
  const dockerSearch = document.getElementById("docker-search");
  if (dockerSearch) {
    dockerSearch.addEventListener("input", (e) => {
      currentDockerSearch = e.target.value.toLowerCase().trim();
      renderDockerContainers();
    });
  }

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
      const targetPill = document.querySelector(
        `#docker-filter-pills .pill[data-docker-filter="${card.dataset.dockerFilter}"]`
      );
      if (targetPill) targetPill.click();
    });
  });

  const dockerAutoPoll = document.getElementById("docker-auto-poll");
  if (dockerAutoPoll) {
    dockerAutoPoll.addEventListener("change", (e) => {
      if (e.target.checked) {
        initDockerAutoPolling();
      } else {
        stopDockerAutoPolling();
      }
    });
  }

  // Event delegation for Docker card buttons
  const dockerGrid = document.getElementById("docker-grid");
  if (dockerGrid) {
    dockerGrid.addEventListener("click", async (e) => {
      const btn = e.target.closest("button");
      if (!btn || btn.disabled) return;
      const id = btn.dataset.id;
      if (!id) return;

      if (btn.classList.contains("btn-docker-action")) {
        await controlDockerContainer(id, btn.dataset.action, btn);
      } else if (btn.classList.contains("btn-docker-logs")) {
        openLogModal({ type: "docker", id, name: btn.dataset.name || id });
      } else if (btn.classList.contains("btn-docker-inspect")) {
        openDockerInspectModal(id, btn.dataset.name || id);
      }
    });
  }

  // --- Modal Shared Listeners ---
  document.querySelectorAll("[data-close]").forEach(btn => {
    btn.addEventListener("click", () => closeModal(btn.dataset.close));
  });

  document.querySelectorAll(".modal-overlay").forEach(overlay => {
    overlay.addEventListener("click", (e) => {
      if (e.target === overlay) closeModal(overlay.id);
    });
  });

  document.getElementById("log-lines")?.addEventListener("change", () => {
    if (activeLogTarget) loadTargetLogs(activeLogTarget);
  });

  document.getElementById("btn-refresh-logs")?.addEventListener("click", () => {
    if (activeLogTarget) loadTargetLogs(activeLogTarget);
  });

  document.getElementById("btn-copy-logs")?.addEventListener("click", () => {
    const logText = document.getElementById("log-terminal")?.innerText || "";
    if (!navigator.clipboard) {
      showToast("이 브라우저 환경에서는 클립보드 API를 사용할 수 없습니다.", "error");
      return;
    }
    navigator.clipboard.writeText(logText)
      .then(() => showToast("로그가 클립보드에 복사되었습니다.", "success"))
      .catch(() => showToast("클립보드 복사에 실패했습니다.", "error"));
  });

  document.getElementById("log-auto-refresh")?.addEventListener("change", (e) => {
    clearLogRefreshTimer();
    if (e.target.checked) {
      logRefreshTimer = setInterval(() => {
        if (activeLogTarget) loadTargetLogs(activeLogTarget, true);
      }, 3000);
    }
  });
}

function clearLogRefreshTimer() {
  if (logRefreshTimer) {
    clearInterval(logRefreshTimer);
    logRefreshTimer = null;
  }
}

function switchTab(tabName) {
  if (DOCKER_ONLY && tabName === "systemd") return;
  currentTab = tabName;

  document.querySelectorAll(".nav-tab").forEach(tab => {
    tab.classList.toggle("active", tab.dataset.tab === tabName);
  });

  const sysSection = document.getElementById("section-systemd");
  const docSection = document.getElementById("section-docker");
  if (sysSection) sysSection.style.display = tabName === "systemd" ? "block" : "none";
  if (docSection) docSection.style.display = tabName === "docker" ? "block" : "none";

  if (tabName === "systemd") {
    loadServices();
  } else {
    loadDockerContainers();
  }
}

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

async function safeParseJson(res) {
  try {
    return await res.json();
  } catch {
    return {};
  }
}

/* =========================================================================
   1. systemd Services Logic
   ========================================================================= */

async function loadServices(silent = false) {
  if (DOCKER_ONLY) return;
  const btnRefresh = document.getElementById("btn-refresh");
  const shouldToggleLoading = !silent && currentTab === "systemd";
  if (shouldToggleLoading && btnRefresh) btnRefresh.classList.add("btn-loading");

  try {
    const res = await fetch("/api/services");
    if (!res.ok) throw new Error("서비스 목록을 불러오지 못했습니다.");
    const data = await res.json();

    allServices = data.services || [];
    updateSystemdKPIs(data.stats || {});
    const badge = document.getElementById("badge-systemd-count");
    if (badge) badge.innerText = allServices.length;
    renderServices();
  } catch (err) {
    if (shouldToggleLoading) showToast(err.message, "error");
  } finally {
    if (shouldToggleLoading && btnRefresh) btnRefresh.classList.remove("btn-loading");
  }
}

function updateSystemdKPIs(stats) {
  const set = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.innerText = val;
  };
  set("kpi-total", stats.total || 0);
  set("kpi-running", stats.running || 0);
  set("kpi-stopped", stats.stopped || 0);
  set("kpi-failed", stats.failed || 0);
  set("kpi-enabled", stats.enabled || 0);
}

function renderServices() {
  const grid = document.getElementById("services-grid");
  const emptyState = document.getElementById("empty-state");
  if (!grid || !emptyState) return;

  const filtered = allServices.filter(svc => {
    if (currentSearch) {
      const matchName = (svc.name || "").toLowerCase().includes(currentSearch);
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
  grid.innerHTML = filtered.map(createServiceCardHTML).join("");
}

function createServiceCardHTML(svc) {
  const isRunning = Boolean(svc.is_running);
  const isFailed = Boolean(svc.is_failed);
  const cardClass = isRunning ? "running" : (isFailed ? "failed" : "stopped");

  let statusBadge = `<span class="status-badge inactive">Stopped</span>`;
  if (isRunning) {
    statusBadge = `<span class="status-badge active"><span class="status-pulse"></span> Running</span>`;
  } else if (isFailed) {
    statusBadge = `<span class="status-badge failed">Failed</span>`;
  }

  const safeName = escapeHTML(svc.name);
  const activeSince = escapeHTML(svc.active_since ? formatDate(svc.active_since) : "-");
  const pidDisplay = escapeHTML(svc.pid > 0 ? String(svc.pid) : "-");
  const memDisplay = escapeHTML(svc.memory_formatted || "-");
  const execUser = escapeHTML(svc.execution_user || "root");
  const scopeLabel = svc.scope === "user" ? "User" : "System";
  const enableBtnLabel = svc.is_enabled ? "⚡ 자동실행 켬" : "⚪ 수동실행";
  const enableBtnClass = svc.is_enabled ? "btn-secondary" : "btn-ghost";

  const isSelf = Boolean(svc.is_self) || svc.name === "service-viewer.service";
  const selfBadge = isSelf ? `<span class="self-tag" title="현재 실행 중인 대시보드 본체">🛡️ 본체</span>` : "";

  return `
    <div class="service-card ${cardClass}" data-name="${safeName}">
      <div class="card-header">
        <div class="service-title-area">
          <div class="service-name">
            <span>${safeName}</span>
            ${selfBadge}
            <span class="category-tag">${escapeHTML(svc.category || scopeLabel)}</span>
          </div>
          <div class="service-desc">${escapeHTML(svc.description || "등록된 설명이 없습니다.")}</div>
        </div>
        ${statusBadge}
      </div>

      <div class="card-metrics">
        <div class="metric-item">
          <span class="metric-label">실행 계정</span>
          <span class="metric-val font-mono">👤 ${execUser}</span>
        </div>
        <div class="metric-item">
          <span class="metric-label">PID</span>
          <span class="metric-val font-mono">${pidDisplay}</span>
        </div>
        <div class="metric-item">
          <span class="metric-label">메모리</span>
          <span class="metric-val font-mono">${memDisplay}</span>
        </div>
        <div class="metric-item">
          <span class="metric-label">시작 시각</span>
          <span class="metric-val">${activeSince}</span>
        </div>
      </div>

      <div class="card-actions">
        <div class="action-group-left">
          ${isSelf ? `
            <button class="btn btn-sm btn-secondary btn-action" data-action="restart" data-name="${safeName}" title="대시보드 서비스 재시작">
              🔄 재시작
            </button>
            <button class="btn btn-sm btn-ghost" disabled title="자체 보호: 대시보드 자기 자신은 웹 화면에서 중지할 수 없습니다">
              🔒 중지 불가
            </button>
          ` : (isRunning ? `
            <button class="btn btn-sm btn-secondary btn-action" data-action="restart" data-name="${safeName}" title="서비스 재시작">
              🔄 재시작
            </button>
            <button class="btn btn-sm btn-secondary btn-action" data-action="stop" data-name="${safeName}" title="서비스 중지">
              ⏹️ 중지
            </button>
            <button class="btn btn-sm ${enableBtnClass} btn-toggle-enable" data-enabled="${Boolean(svc.is_enabled)}" data-name="${safeName}" title="부팅 시 자동실행 설정 토글">
              ${enableBtnLabel}
            </button>
          ` : `
            <button class="btn btn-sm btn-primary btn-action" data-action="start" data-name="${safeName}" title="서비스 시작">
              ▶️ 시작
            </button>
            <button class="btn btn-sm ${enableBtnClass} btn-toggle-enable" data-enabled="${Boolean(svc.is_enabled)}" data-name="${safeName}" title="부팅 시 자동실행 설정 토글">
              ${enableBtnLabel}
            </button>
          `)}
        </div>
        <div class="action-group-right">
          <button class="btn btn-sm btn-secondary btn-view-logs" data-name="${safeName}" title="journalctl 로그 보기">
            📜 로그
          </button>
          ${isSelf ? "" : `
          <button class="btn btn-sm btn-secondary btn-edit-unit" data-name="${safeName}" title="Unit 파일 직접 편집">
            ✏️ 편집
          </button>
          `}
        </div>
      </div>
    </div>
  `;
}

async function controlService(name, action, btnEl) {
  if (btnEl) btnEl.disabled = true;
  showToast(`${name} ${action} 요청 중...`, "info");

  try {
    const res = await fetch(`/api/services/${encodeURIComponent(name)}/${encodeURIComponent(action)}`, {
      method: "POST",
    });
    const data = await safeParseJson(res);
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
    const res = await fetch(`/api/services/${encodeURIComponent(name)}`);
    const data = await safeParseJson(res);
    if (!res.ok) throw new Error(data.detail || "Unit 파일을 불러오지 못했습니다.");
    if (data.details?.unit_path) {
      document.getElementById("edit-unit-path").innerText = data.details.unit_path;
    }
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
    const res = await fetch(`/api/services/${encodeURIComponent(activeEditService)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content, restart_after_save: restartAfter }),
    });
    const data = await safeParseJson(res);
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
  const shouldToggleLoading = !silent && currentTab === "docker";
  if (shouldToggleLoading && btnRefresh) btnRefresh.classList.add("btn-loading");

  try {
    const res = await fetch("/api/docker/containers");
    if (!res.ok) throw new Error("도커 컨테이너 목록을 불러오지 못했습니다.");
    const data = await res.json();

    allContainers = data.containers || [];
    updateDockerBanner(data.is_live, data.message);
    updateDockerKPIs(data.stats || {});
    const badge = document.getElementById("badge-docker-count");
    if (badge) badge.innerText = allContainers.length;
    renderDockerContainers();
  } catch (err) {
    if (shouldToggleLoading) showToast(err.message, "error");
  } finally {
    if (shouldToggleLoading && btnRefresh) btnRefresh.classList.remove("btn-loading");
  }
}

function updateDockerBanner(isLive, message) {
  const banner = document.getElementById("docker-status-banner");
  const icon = document.getElementById("docker-status-icon");
  const body = document.getElementById("docker-status-body");
  if (!banner || !icon || !body) return;

  banner.className = "alert-banner";
  if (isLive) {
    banner.classList.add("banner-live");
    icon.innerText = "🟢";
    body.innerHTML = `<strong>Docker 엔진 실시간 연결됨:</strong> 컨테이너 실시간 메트릭(CPU, RAM, Net, IO) 수집 및 제어 활성 &bull; <code>/metrics</code> Prometheus 스크랩 대기 중`;
  } else {
    banner.classList.add("banner-simulated");
    icon.innerText = "ℹ️";
    body.innerHTML = `<strong>안내 (시뮬레이션 모드):</strong> ${escapeHTML(message)} <br><span style="font-size:0.75rem; color:#475569;">실제 도커 데몬 구동 시 자동으로 실시간 메트릭으로 전환됩니다.</span>`;
  }
}

function updateDockerKPIs(stats) {
  const set = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.innerText = val;
  };
  set("docker-kpi-total", stats.total || 0);
  set("docker-kpi-running", stats.running || 0);
  set("docker-kpi-stopped", stats.stopped || 0);
  set("docker-kpi-paused", stats.paused || 0);
  set("docker-kpi-cpu", `${stats.total_cpu || 0.0}%`);
  set("docker-kpi-mem", stats.total_mem_str || "0 B");
}

function renderDockerContainers() {
  const grid = document.getElementById("docker-grid");
  const emptyState = document.getElementById("docker-empty-state");
  if (!grid || !emptyState) return;

  const filtered = allContainers.filter(c => {
    if (currentDockerSearch) {
      const matchName = (c.name || "").toLowerCase().includes(currentDockerSearch);
      const matchImg = (c.image || "").toLowerCase().includes(currentDockerSearch);
      const matchPorts = (c.ports || []).some(p => (p.display || "").toLowerCase().includes(currentDockerSearch));
      if (!matchName && !matchImg && !matchPorts) return false;
    }

    if (currentDockerFilter === "running") return c.state === "running";
    if (currentDockerFilter === "paused") return c.state === "paused";
    if (currentDockerFilter === "stopped") return c.state !== "running" && c.state !== "paused";
    return true;
  });

  if (filtered.length === 0) {
    grid.innerHTML = "";
    emptyState.style.display = "block";
    return;
  }

  emptyState.style.display = "none";
  grid.innerHTML = filtered.map(createDockerCardHTML).join("");
}

function createDockerCardHTML(c) {
  const isRunning = c.state === "running";
  const isPaused = c.state === "paused";
  const isSelf = Boolean(c.is_self);
  const cardClass = isRunning ? "running" : "stopped";

  let statusBadge = `<span class="status-badge inactive">⚪ ${escapeHTML(c.state || "exited")}</span>`;
  if (isRunning) {
    statusBadge = `<span class="status-badge active"><span class="status-pulse"></span> Running</span>`;
  } else if (isPaused) {
    statusBadge = `<span class="status-badge paused">⏸️ Paused</span>`;
  }

  const m = c.metrics || {};
  const cpuPct = Number(m.cpu_percent || 0.0);
  const cpuBarColor = cpuPct > 80 ? "danger" : (cpuPct > 50 ? "warning" : "success");

  const memPct = Number(m.memory_percent || 0.0);
  const memBarColor = memPct > 85 ? "danger" : (memPct > 60 ? "warning" : "primary");

  const safeId = escapeHTML(c.id);
  const safeShortId = escapeHTML(c.short_id);
  const safeName = escapeHTML(c.name);
  const safeImage = escapeHTML(c.image);
  const selfBadge = isSelf ? `<span class="self-tag" title="현재 실행 중인 대시보드 본체 컨테이너">🛡️ 본체</span>` : "";

  const portChips = (c.ports || [])
    .map(p => `<span class="port-chip">${escapeHTML(p.display)}</span>`)
    .join("");

  let leftActions = "";
  if (isSelf && isRunning) {
    leftActions = `
      <button class="btn btn-sm btn-secondary btn-docker-action" data-action="restart" data-id="${safeId}" title="컨테이너 재시작">
        🔄 재시작
      </button>
      <button class="btn btn-sm btn-ghost" disabled title="자체 보호: 대시보드 자기 자신 컨테이너는 중지할 수 없습니다">
        🔒 중지 불가
      </button>
    `;
  } else if (isRunning) {
    leftActions = `
      <button class="btn btn-sm btn-secondary btn-docker-action" data-action="restart" data-id="${safeId}" title="컨테이너 재시작">
        🔄 재시작
      </button>
      <button class="btn btn-sm btn-secondary btn-docker-action" data-action="stop" data-id="${safeId}" title="컨테이너 중지">
        ⏹️ 중지
      </button>
      <button class="btn btn-sm btn-ghost btn-docker-action" data-action="pause" data-id="${safeId}" title="컨테이너 일시중지">
        ⏸️ 일시중지
      </button>
    `;
  } else if (isPaused) {
    leftActions = `
      <button class="btn btn-sm btn-primary btn-docker-action" data-action="unpause" data-id="${safeId}" title="컨테이너 재개">
        ▶️ 재개
      </button>
      <button class="btn btn-sm btn-secondary btn-docker-action" data-action="stop" data-id="${safeId}" title="컨테이너 중지">
        ⏹️ 중지
      </button>
    `;
  } else {
    leftActions = `
      <button class="btn btn-sm btn-primary btn-docker-action" data-action="start" data-id="${safeId}" title="컨테이너 시작">
        ▶️ 시작
      </button>
    `;
  }

  return `
    <div class="service-card ${cardClass}" data-container-id="${safeId}">
      <div class="card-header">
        <div class="service-title-area">
          <div class="service-name">
            <span>🐳 ${safeName}</span>
            ${selfBadge}
            <span class="container-short-id">${safeShortId}</span>
            <span class="image-tag" title="${safeImage}">📦 ${safeImage}</span>
          </div>
          <div class="service-desc font-mono" style="font-size:0.75rem;">${escapeHTML(c.command || "")}</div>
        </div>
        ${statusBadge}
      </div>

      <div class="card-metrics" style="grid-template-columns: repeat(2, 1fr);">
        <div class="metric-gauge">
          <div class="gauge-row">
            <span class="gauge-label">⚡ CPU 사용률</span>
            <span class="gauge-val">${cpuPct.toFixed(1)}%</span>
          </div>
          <div class="gauge-bar-track">
            <div class="gauge-bar-fill ${cpuBarColor}" style="width: ${Math.min(cpuPct, 100)}%;"></div>
          </div>
        </div>

        <div class="metric-gauge">
          <div class="gauge-row">
            <span class="gauge-label">🧠 메모리 (${memPct.toFixed(1)}%)</span>
            <span class="gauge-val">${escapeHTML(m.memory_used_str || "0 B")} / ${escapeHTML(m.memory_limit_str || "0 B")}</span>
          </div>
          <div class="gauge-bar-track">
            <div class="gauge-bar-fill ${memBarColor}" style="width: ${Math.min(memPct, 100)}%;"></div>
          </div>
        </div>

        <div class="metric-item">
          <span class="metric-label">🌐 네트워크 I/O</span>
          <span class="metric-val font-mono" style="font-size:0.75rem;">↓ ${escapeHTML(m.network_rx_str || "0 B")} &bull; ↑ ${escapeHTML(m.network_tx_str || "0 B")}</span>
        </div>

        <div class="metric-item">
          <span class="metric-label">💾 디스크 I/O</span>
          <span class="metric-val font-mono" style="font-size:0.75rem;">R ${escapeHTML(m.block_read_str || "0 B")} &bull; W ${escapeHTML(m.block_write_str || "0 B")}</span>
        </div>

        <div class="metric-item">
          <span class="metric-label">상태 / 가동시간</span>
          <span class="metric-val" style="font-size:0.75rem;">${escapeHTML(c.status || "-")}</span>
        </div>

        <div class="metric-item">
          <span class="metric-label">포트 매핑</span>
          <div class="ports-wrap">${portChips || '<span style="color:var(--text-muted);font-size:0.72rem;">없음</span>'}</div>
        </div>
      </div>

      <div class="card-actions">
        <div class="action-group-left">${leftActions}</div>
        <div class="action-group-right">
          <button class="btn btn-sm btn-secondary btn-docker-logs" data-id="${safeId}" data-name="${safeName}" title="Docker 로그 보기">
            📜 로그
          </button>
          <button class="btn btn-sm btn-secondary btn-docker-inspect" data-id="${safeId}" data-name="${safeName}" title="컨테이너 세부정보 (Inspect)">
            🔍 상세
          </button>
        </div>
      </div>
    </div>
  `;
}

async function controlDockerContainer(id, action, btnEl) {
  if (btnEl) btnEl.disabled = true;
  showToast(`컨테이너 ${action} 요청 중...`, "info");

  try {
    const res = await fetch(
      `/api/docker/containers/${encodeURIComponent(id)}/${encodeURIComponent(action)}`,
      { method: "POST" }
    );
    const data = await safeParseJson(res);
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
    const res = await fetch(`/api/docker/containers/${encodeURIComponent(id)}`);
    const data = await safeParseJson(res);
    if (!res.ok) throw new Error(data.detail || "컨테이너 정보를 불러오지 못했습니다.");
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
          <tr><th>컨테이너 ID</th><td class="font-mono">${escapeHTML(info.Id || id)}</td></tr>
          <tr><th>컨테이너 이름</th><td>${escapeHTML(info.Name || name)}</td></tr>
          <tr><th>생성 시각</th><td>${escapeHTML(info.Created || "-")}</td></tr>
          <tr><th>이미지</th><td class="font-mono">${escapeHTML(config.Image || "-")}</td></tr>
          <tr><th>실행 상태</th><td><strong>${escapeHTML(state.Status || "-")}</strong> (PID: ${escapeHTML(String(state.Pid || "-"))})</td></tr>
          <tr><th>실행 커맨드</th><td class="font-mono">${escapeHTML((config.Cmd || []).join(" ") || "-")}</td></tr>
          <tr><th>작업 디렉토리</th><td class="font-mono">${escapeHTML(config.WorkingDir || "/")}</td></tr>
        </table>
      </div>

      <div class="inspect-section">
        <div class="inspect-section-title">네트워크 설정 (Network)</div>
        <table class="inspect-table">
          <tr><th>IP 주소</th><td class="font-mono">${escapeHTML(net.IPAddress || "Host / None")}</td></tr>
          <tr><th>게이트웨이</th><td class="font-mono">${escapeHTML(net.Gateway || "-")}</td></tr>
          <tr><th>네트워크 모드</th><td>${escapeHTML(info.HostConfig?.NetworkMode || "bridge")}</td></tr>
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
                  <td>${escapeHTML(m.Type || "-")}</td>
                  <td class="font-mono">${escapeHTML(m.Source || "-")}</td>
                  <td class="font-mono">${escapeHTML(m.Destination || "-")}</td>
                  <td>${escapeHTML(m.Mode || (m.RW ? "rw" : "ro"))}</td>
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
  const title = isDocker ? `Docker 로그: ${target.name}` : `systemd 로그: ${target.name}`;
  const hint = isDocker
    ? `docker logs --tail <lines> ${target.id.slice(0, 12)}`
    : `journalctl -u ${target.name} --no-pager`;

  document.getElementById("log-modal-title").innerText = title;
  document.getElementById("log-modal-hint").innerText = hint;
  document.getElementById("log-terminal").innerText = "로그를 불러오는 중입니다...";
  openModal("modal-logs");
  loadTargetLogs(target);
}

async function loadTargetLogs(target, silent = false) {
  const lines = document.getElementById("log-lines").value;
  const isDocker = target.type === "docker";
  const url = isDocker
    ? `/api/docker/containers/${encodeURIComponent(target.id)}/logs?lines=${encodeURIComponent(lines)}`
    : `/api/services/${encodeURIComponent(target.name)}/logs?lines=${encodeURIComponent(lines)}`;

  try {
    const res = await fetch(url);
    const data = await safeParseJson(res);
    if (!res.ok) throw new Error(data.detail || "로그를 가져올 수 없습니다.");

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
  if (id === "modal-logs") {
    clearLogRefreshTimer();
    const chk = document.getElementById("log-auto-refresh");
    if (chk) chk.checked = false;
  }
}

function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  if (!container) return;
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
  if (!dateStr) return "-";
  try {
    // Strip non-IANA trailing timezone abbreviations (e.g. "KST") from systemctl timestamps
    const normalized = dateStr.replace(/\s+[A-Z]{2,5}$/, "");
    const d = new Date(normalized);
    if (!isNaN(d.getTime())) {
      return d.toLocaleString("ko-KR", {
        month: "numeric",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
    }
    return dateStr;
  } catch {
    return dateStr;
  }
}

function escapeHTML(str) {
  if (str === null || str === undefined) return "";
  return String(str).replace(/[&<>'"]/g, tag => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "'": "&#39;",
    '"': "&quot;",
  }[tag] || tag));
}
