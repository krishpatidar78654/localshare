(() => {
  "use strict";

  const state = {
    currentPath: "",
    query: "",
    sort: "name",
    info: null,
    selectedPaths: new Set(),
    socket: null,
  };

  // --- Theme ---
  function initTheme() {
    const saved =
      localStorage.getItem("ps_theme") ||
      (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    applyTheme(saved);

    document.getElementById("themeToggle").addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-bs-theme");
      applyTheme(current === "dark" ? "light" : "dark");
    });
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-bs-theme", theme);
    localStorage.setItem("ps_theme", theme);
    document.getElementById("themeIcon").textContent = theme === "dark" ? "☀️" : "🌙";
  }

  // --- API Helpers ---
  async function apiFetch(url, options = {}) {
    const res = await fetch(url, options);
    if (res.status === 401) {
      window.location.href = "/login";
      throw new Error("Authentication required");
    }
    return res;
  }

  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str ?? "";
    return div.innerHTML;
  }

  function formatBytes(bytes) {
    let val = Number(bytes) || 0;
    const units = ["B", "KB", "MB", "GB", "TB"];
    for (const unit of units) {
      if (val < 1024 || unit === "TB") {
        return unit === "B" ? `${Math.round(val)} B` : `${val.toFixed(1)} ${unit}`;
      }
      val /= 1024;
    }
    return "0 B";
  }

  // --- Info & Network ---
  async function loadInfo() {
    const res = await apiFetch("/api/info");
    const data = await res.json();
    state.info = data;
    renderInfo(data);
  }

  function renderInfo(data) {
    if (!data) return;
    document.getElementById("shareUrlText").textContent = data.share_url;
    document.getElementById("modalShareUrl").textContent = data.share_url;
    document.getElementById("storageSummary").textContent =
      `${data.storage.root} • ${data.storage.free_label} free`;
    document.getElementById("thisDeviceLabel").textContent =
      `You: ${data.this_device.device_name} (${data.this_device.browser})`;

    const pinBadge = document.getElementById("pinStatusBadge");
    const logoutBtn = document.getElementById("logoutBtn");
    if (data.settings.pin_enabled) {
      pinBadge.textContent = `PIN Protected (${data.settings.session_timeout_minutes}m timeout)`;
      pinBadge.className = "badge text-bg-warning";
      logoutBtn.classList.remove("d-none");
    } else {
      pinBadge.textContent = "Open LAN Access";
      pinBadge.className = "badge text-bg-success";
      logoutBtn.classList.add("d-none");
    }

    const maxText =
      data.settings.max_upload_mb === 0 ? "Unlimited" : `${data.settings.max_upload_mb} MB max`;
    document.getElementById("uploadPolicyText").innerHTML =
      `Saved to <strong>${escapeHtml(data.settings.uploads_subdir)}</strong> • ${escapeHtml(maxText)}`;

    // QR refresh
    const qrSrc = `/api/qr?ip=${encodeURIComponent(data.active_ip)}&t=${Date.now()}`;
    document.getElementById("miniQrImg").src = qrSrc;
    document.getElementById("modalQrImg").src = qrSrc;

    // Interface dropdown
    const ipSelect = document.getElementById("ipSelect");
    ipSelect.innerHTML = "";
    for (const iface of data.interfaces || []) {
      const opt = document.createElement("option");
      opt.value = iface.ip;
      opt.textContent = `${iface.ip} — ${iface.interface}`;
      if (iface.ip === data.active_ip) opt.selected = true;
      ipSelect.appendChild(opt);
    }

    // Host-only controls
    const settingsBtn = document.getElementById("settingsBtn");
    const clearHistBtn = document.getElementById("clearHistoryBtn");
    if (data.is_host) {
      settingsBtn.classList.remove("d-none");
      settingsBtn.classList.add("d-flex");
      clearHistBtn.classList.remove("d-none");
      ipSelect.disabled = false;
      populateSettingsForm(data.settings);
    } else {
      settingsBtn.classList.add("d-none");
      clearHistBtn.classList.add("d-none");
      ipSelect.disabled = true;
    }
  }

  function populateSettingsForm(s) {
    document.getElementById("settingSharedDir").value = s.shared_dir || "";
    const pinEnabledEl = document.getElementById("settingPinEnabled");
    const pinInputEl = document.getElementById("settingPin");
    pinEnabledEl.checked = Boolean(s.pin_enabled);
    pinInputEl.value = "";
    pinInputEl.disabled = !s.pin_enabled;
    pinInputEl.placeholder = s.pin_enabled ? "Leave blank to keep current PIN" : "e.g. 1234";
    document.getElementById("settingTimeout").value = s.session_timeout_minutes || 15;
    document.getElementById("settingMaxUpload").value = String(s.max_upload_mb ?? 500);
    document.getElementById("settingFilterMode").value = s.filter_mode || "blocklist";
    document.getElementById("settingAllowedExts").value = (s.allowed_extensions || []).join(", ");
    document.getElementById("settingBlockedExts").value = (s.blocked_extensions || []).join(", ");
  }

  // --- Files & Search ---
  async function loadFiles(path = state.currentPath, query = state.query) {
    state.currentPath = path;
    state.query = query;
    state.selectedPaths.clear();
    updateSelectionToolbar();

    const params = new URLSearchParams();
    if (query) {
      params.set("q", query);
    } else {
      params.set("path", path);
      params.set("sort", state.sort);
    }

    const res = await apiFetch(`/api/files?${params.toString()}`);
    const data = await res.json();
    renderBreadcrumbs(data.breadcrumbs || [], query);
    renderFiles(data.items || [], query);
  }

  function renderBreadcrumbs(crumbs, query) {
    const ol = document.getElementById("breadcrumbs");
    ol.innerHTML = "";
    if (query) {
      const li = document.createElement("li");
      li.className = "breadcrumb-item active";
      li.textContent = `Search results for "${query}"`;
      ol.appendChild(li);
      return;
    }

    crumbs.forEach((c, idx) => {
      const li = document.createElement("li");
      const isLast = idx === crumbs.length - 1;
      li.className = `breadcrumb-item ${isLast ? "active fw-semibold" : ""}`;
      if (isLast) {
        li.textContent = c.name;
      } else {
        const a = document.createElement("a");
        a.href = "#";
        a.textContent = c.name;
        a.addEventListener("click", (e) => {
          e.preventDefault();
          loadFiles(c.path, "");
        });
        li.appendChild(a);
      }
      ol.appendChild(li);
    });
  }

  function categoryBadge(item) {
    if (item.is_dir) return { cls: "ps-cat-folder", label: "DIR" };
    const ext = (item.ext || "").toUpperCase().slice(0, 4);
    const map = {
      image: "ps-cat-image",
      pdf: "ps-cat-pdf",
      video: "ps-cat-video",
      audio: "ps-cat-audio",
      archive: "ps-cat-archive",
      document: "ps-cat-document",
      text: "ps-cat-text",
    };
    return { cls: map[item.category] || "ps-cat-other", label: ext || "FILE" };
  }

  function renderFiles(items, query) {
    const container = document.getElementById("fileListContainer");
    const empty = document.getElementById("emptyState");
    container.innerHTML = "";

    if (!items.length) {
      empty.classList.remove("d-none");
      return;
    }
    empty.classList.add("d-none");

    for (const item of items) {
      const row = document.createElement("div");
      row.className =
        "list-group-item ps-file-item d-flex align-items-center justify-content-between gap-2 py-2 px-3";

      const badge = categoryBadge(item);
      const subText = query
        ? `${item.rel_path} • ${item.size_label} • ${item.modified_label}`
        : `${item.size_label} • ${item.modified_label}`;

      row.innerHTML = `
        <div class="d-flex align-items-center gap-2 gap-md-3 min-w-0 flex-grow-1">
          <input class="form-check-input flex-shrink-0 ps-item-check" type="checkbox" value="${escapeHtml(item.rel_path)}">
          <div class="ps-file-icon ${badge.cls}">${escapeHtml(badge.label)}</div>
          <div class="min-w-0 flex-grow-1">
            <a href="#" class="ps-item-link text-decoration-none fw-medium d-block text-truncate">${escapeHtml(item.name)}</a>
            <div class="small text-body-secondary text-truncate">${escapeHtml(subText)}</div>
          </div>
        </div>
        <div class="d-flex align-items-center gap-1 flex-shrink-0 ps-item-actions"></div>
      `;

      const checkbox = row.querySelector(".ps-item-check");
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) state.selectedPaths.add(item.rel_path);
        else state.selectedPaths.delete(item.rel_path);
        updateSelectionToolbar();
      });

      const link = row.querySelector(".ps-item-link");
      link.addEventListener("click", (e) => {
        e.preventDefault();
        if (item.is_dir) {
          document.getElementById("searchInput").value = "";
          document.getElementById("clearSearchBtn").classList.add("d-none");
          loadFiles(item.rel_path, "");
        } else if (item.previewable) {
          openPreview(item);
        } else {
          triggerDownload(item.rel_path);
        }
      });

      const actions = row.querySelector(".ps-item-actions");
      if (!item.is_dir) {
        if (item.previewable) {
          const prevBtn = document.createElement("button");
          prevBtn.className = "btn btn-sm btn-outline-secondary";
          prevBtn.textContent = "View";
          prevBtn.addEventListener("click", () => openPreview(item));
          actions.appendChild(prevBtn);
        }
        const dlBtn = document.createElement("a");
        dlBtn.className = "btn btn-sm btn-outline-primary";
        dlBtn.href = `/api/download/${encodeURIPath(item.rel_path)}`;
        dlBtn.textContent = "Download";
        actions.appendChild(dlBtn);
      } else {
        const openBtn = document.createElement("button");
        openBtn.className = "btn btn-sm btn-outline-secondary";
        openBtn.textContent = "Open";
        openBtn.addEventListener("click", () => loadFiles(item.rel_path, ""));
        actions.appendChild(openBtn);
      }

      container.appendChild(row);
    }
  }

  function encodeURIPath(relPath) {
    return relPath
      .split("/")
      .map((part) => encodeURIComponent(part))
      .join("/");
  }

  function triggerDownload(relPath) {
    window.location.href = `/api/download/${encodeURIPath(relPath)}`;
  }

  function updateSelectionToolbar() {
    const count = state.selectedPaths.size;
    const btn = document.getElementById("downloadZipBtn");
    document.getElementById("selectedCount").textContent = String(count);
    btn.classList.toggle("d-none", count === 0);
  }

  // --- Preview Modal ---
  async function openPreview(item) {
    const previewUrl = `/api/preview/${encodeURIPath(item.rel_path)}`;
    const downloadUrl = `/api/download/${encodeURIPath(item.rel_path)}`;
    document.getElementById("previewTitle").textContent = item.name;
    document.getElementById("previewDownloadLink").href = downloadUrl;
    const body = document.getElementById("previewBody");
    body.innerHTML = `<div class="py-5 text-body-secondary">Loading preview...</div>`;

    const modalEl = document.getElementById("previewModal");
    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    modal.show();

    if (item.category === "image") {
      body.innerHTML = `<img src="${previewUrl}" alt="${escapeHtml(item.name)}">`;
    } else if (item.category === "pdf") {
      body.innerHTML = `<iframe src="${previewUrl}" title="${escapeHtml(item.name)}"></iframe>`;
    } else if (item.category === "video") {
      body.innerHTML = `<video src="${previewUrl}" controls autoplay playsinline></video>`;
    } else if (item.category === "audio") {
      body.innerHTML = `<div class="py-4"><audio src="${previewUrl}" controls autoplay class="w-100"></audio></div>`;
    } else if (item.category === "text") {
      try {
        const res = await apiFetch(previewUrl);
        const text = await res.text();
        const pre = document.createElement("pre");
        pre.className = "ps-preview-pre mb-0";
        pre.textContent = text.slice(0, 200000);
        body.innerHTML = "";
        body.appendChild(pre);
      } catch {
        body.innerHTML = `<p class="text-danger py-4">Unable to load text preview.</p>`;
      }
    } else {
      body.innerHTML = `<p class="py-4 text-body-secondary">Preview not supported for this file type. Click Download above.</p>`;
    }
  }

  // Stop media playback when modal closes
  document.getElementById("previewModal").addEventListener("hidden.bs.modal", () => {
    document.getElementById("previewBody").innerHTML = "";
  });

  // --- Uploads (Drag & Drop + Click + Progress) ---
  function initUploads() {
    const dropZone = document.getElementById("dropZone");
    const fileInput = document.getElementById("fileInput");
    const browseBtn = document.getElementById("browseUploadBtn");

    browseBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      fileInput.click();
    });

    dropZone.addEventListener("click", (e) => {
      if (e.target.closest("input, label, button")) return;
      fileInput.click();
    });

    fileInput.addEventListener("change", () => {
      if (fileInput.files.length) {
        uploadFiles(fileInput.files);
        fileInput.value = "";
      }
    });

    ["dragenter", "dragover"].forEach((evt) => {
      dropZone.addEventListener(evt, (e) => {
        e.preventDefault();
        e.stopPropagation();
        dropZone.classList.add("drag-over");
      });
    });

    ["dragleave", "drop"].forEach((evt) => {
      dropZone.addEventListener(evt, (e) => {
        e.preventDefault();
        e.stopPropagation();
        dropZone.classList.remove("drag-over");
      });
    });

    dropZone.addEventListener("drop", (e) => {
      const files = e.dataTransfer?.files;
      if (files && files.length) {
        uploadFiles(files);
      }
    });
  }

  function uploadFiles(fileList) {
    const wrap = document.getElementById("uploadProgressWrap");
    const label = document.getElementById("uploadProgressLabel");
    const pctEl = document.getElementById("uploadProgressPct");
    const bar = document.getElementById("uploadProgressBar");
    const alertEl = document.getElementById("uploadAlert");

    alertEl.classList.add("d-none");
    wrap.classList.remove("d-none");
    bar.style.width = "0%";
    pctEl.textContent = "0%";
    label.textContent = `Uploading ${fileList.length} file${fileList.length > 1 ? "s" : ""}...`;

    const formData = new FormData();
    const useCurrent = document.getElementById("uploadToCurrentToggle").checked;
    if (useCurrent && state.currentPath) {
      formData.append("target_dir", state.currentPath);
    }
    for (const file of fileList) {
      formData.append("files", file);
    }

    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/upload", true);

    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) {
        const pct = Math.round((e.loaded / e.total) * 100);
        bar.style.width = `${pct}%`;
        pctEl.textContent = `${pct}%`;
        label.textContent = `Uploading ${formatBytes(e.loaded)} / ${formatBytes(e.total)}`;
      }
    };

    xhr.onload = () => {
      wrap.classList.add("d-none");
      if (xhr.status === 401) {
        window.location.href = "/login";
        return;
      }
      let data = {};
      try {
        data = JSON.parse(xhr.responseText);
      } catch {}

      const savedCount = (data.saved || []).length;
      const rejected = data.rejected || [];
      alertEl.classList.remove("d-none", "alert", "alert-success", "alert-warning", "alert-danger");
      alertEl.classList.add("alert");

      if (savedCount > 0 && rejected.length === 0) {
        alertEl.classList.add("alert-success");
        alertEl.textContent = `Uploaded ${savedCount} file${savedCount > 1 ? "s" : ""} successfully.`;
      } else if (savedCount > 0 && rejected.length > 0) {
        alertEl.classList.add("alert-warning");
        alertEl.textContent = `Uploaded ${savedCount} file(s). Rejected: ${rejected.map((r) => `${r.filename} (${r.reason})`).join("; ")}`;
      } else {
        alertEl.classList.add("alert-danger");
        alertEl.textContent = data.error || rejected.map((r) => `${r.filename}: ${r.reason}`).join("; ") || "Upload failed.";
      }

      loadFiles(state.currentPath, state.query);
      loadInfo();
    };

    xhr.onerror = () => {
      wrap.classList.add("d-none");
      alertEl.className = "mt-3 alert alert-danger small";
      alertEl.textContent = "Network error during upload.";
    };

    xhr.send(formData);
  }

  // --- Devices & Transfer History ---
  async function loadDevices() {
    const res = await apiFetch("/api/devices");
    const data = await res.json();
    renderDevices(data.devices || []);
  }

  function renderDevices(devices) {
    document.getElementById("desktopDeviceCount").textContent = String(devices.length);
    document.getElementById("mobileDeviceCount").textContent = String(devices.length);

    const html = devices.length
      ? devices
          .map(
            (d) => `
        <div class="list-group-item d-flex align-items-center justify-content-between py-2 px-3">
          <div class="min-w-0">
            <div class="fw-medium text-truncate">${escapeHtml(d.device_name)}</div>
            <div class="text-body-secondary text-truncate" style="font-size: 0.78rem;">
              ${escapeHtml(d.browser)} • ${escapeHtml(d.ip)}
            </div>
          </div>
          <span class="badge rounded-pill ${d.online ? "text-bg-success" : "text-bg-secondary"}">
            ${d.online ? "Online" : d.last_seen_label}
          </span>
        </div>`
          )
          .join("")
      : `<div class="p-3 text-body-secondary text-center">No active devices</div>`;

    document.getElementById("desktopDevicesList").innerHTML = html;
    document.getElementById("mobileDevicesList").innerHTML = html;
  }

  async function loadHistory() {
    const res = await apiFetch("/api/history");
    const data = await res.json();
    renderHistory(data.history || []);
  }

  function renderHistory(items) {
    const html = items.length
      ? items
          .map((item) => {
            const verb = item.action === "upload" ? "uploaded" : "downloaded";
            const badgeCls = item.action === "upload" ? "text-bg-primary" : "text-bg-success";
            return `
          <div class="list-group-item py-2 px-3">
            <div class="d-flex justify-content-between align-items-center gap-2">
              <span class="fw-medium text-truncate">${escapeHtml(item.filename)}</span>
              <span class="badge ${badgeCls}">${verb}</span>
            </div>
            <div class="text-body-secondary d-flex justify-content-between" style="font-size: 0.76rem;">
              <span>${escapeHtml(item.time_label)} • ${escapeHtml(item.device_name)}</span>
              <span>${escapeHtml(formatBytes(item.size_bytes))}</span>
            </div>
          </div>`;
          })
          .join("")
      : `<div class="p-3 text-body-secondary text-center">No transfers yet</div>`;

    document.getElementById("desktopHistoryList").innerHTML = html;
    document.getElementById("mobileHistoryList").innerHTML = html;
  }

  // --- Socket.IO Real-Time Updates ---
  function initSocket() {
    if (typeof io === "undefined") return;
    const socket = io();
    state.socket = socket;

    socket.on("devices_updated", (payload) => {
      renderDevices(payload.devices || []);
    });

    socket.on("transfer_event", () => {
      loadHistory();
    });

    socket.on("history_cleared", () => {
      renderHistory([]);
    });

    socket.on("files_updated", () => {
      loadFiles(state.currentPath, state.query);
      loadInfo();
    });

    socket.on("network_updated", () => {
      loadInfo();
    });

    socket.on("settings_updated", () => {
      loadInfo();
      loadFiles(state.currentPath, state.query);
    });
  }

  // --- Controls & Events ---
  function initControls() {
    // Search with debounce
    let searchTimer = null;
    const searchInput = document.getElementById("searchInput");
    const clearSearchBtn = document.getElementById("clearSearchBtn");

    searchInput.addEventListener("input", () => {
      const val = searchInput.value.trim();
      clearSearchBtn.classList.toggle("d-none", !val);
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        loadFiles(val ? "" : state.currentPath, val);
      }, 220);
    });

    clearSearchBtn.addEventListener("click", () => {
      searchInput.value = "";
      clearSearchBtn.classList.add("d-none");
      loadFiles(state.currentPath, "");
    });

    document.getElementById("sortSelect").addEventListener("change", (e) => {
      state.sort = e.target.value;
      loadFiles(state.currentPath, state.query);
    });

    document.getElementById("refreshFilesBtn").addEventListener("click", () => {
      loadFiles(state.currentPath, state.query);
    });

    // Copy URL buttons
    const copyAction = async (btn) => {
      const url = document.getElementById("shareUrlText").textContent;
      try {
        await navigator.clipboard.writeText(url);
        const orig = btn.textContent;
        btn.textContent = "Copied!";
        setTimeout(() => (btn.textContent = orig), 1500);
      } catch {}
    };
    document.getElementById("copyUrlBtn").addEventListener("click", (e) => copyAction(e.target));
    document.getElementById("modalCopyBtn").addEventListener("click", (e) => copyAction(e.target));

    // New folder
    document.getElementById("newFolderBtn").addEventListener("click", async () => {
      const name = prompt("New folder name:");
      if (!name || !name.trim()) return;
      const res = await apiFetch("/api/mkdir", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ parent_path: state.currentPath, name: name.trim() }),
      });
      if (!res.ok) {
        const err = await res.json();
        alert(err.error || "Could not create folder.");
        return;
      }
      loadFiles(state.currentPath, "");
    });

    // Multi-select ZIP download
    document.getElementById("downloadZipBtn").addEventListener("click", async () => {
      const paths = Array.from(state.selectedPaths);
      if (!paths.length) return;
      const res = await apiFetch("/api/download-zip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paths }),
      });
      if (!res.ok) {
        alert("Failed to create ZIP archive.");
        return;
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "PublicShare_Files.zip";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    });

    // Refresh network IP
    document.getElementById("refreshNetBtn").addEventListener("click", async () => {
      await apiFetch("/api/network/refresh", { method: "POST" });
      await loadInfo();
    });

    // Switch active interface IP (host only)
    document.getElementById("ipSelect").addEventListener("change", async (e) => {
      if (!state.info?.is_host) return;
      await apiFetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ preferred_ip: e.target.value }),
      });
      await loadInfo();
    });

    // Logout
    document.getElementById("logoutBtn").addEventListener("click", async () => {
      await fetch("/api/logout", { method: "POST" });
      window.location.href = "/login";
    });

    // Clear History (host only)
    document.getElementById("clearHistoryBtn").addEventListener("click", async () => {
      await apiFetch("/api/history/clear", { method: "POST" });
      loadHistory();
    });

    document.getElementById("settingPinEnabled").addEventListener("change", (e) => {
      const pinInput = document.getElementById("settingPin");
      pinInput.disabled = !e.target.checked;
      if (e.target.checked) pinInput.focus();
    });

    // Host Settings Form
    document.getElementById("settingsForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const alertEl = document.getElementById("settingsAlert");
      alertEl.classList.add("d-none");

      const parseExts = (val) =>
        val
          .split(",")
          .map((x) => x.trim().replace(/^\./, "").toLowerCase())
          .filter(Boolean);

      const payload = {
        shared_dir: document.getElementById("settingSharedDir").value.trim(),
        session_timeout_minutes: Number(document.getElementById("settingTimeout").value || 15),
        max_upload_mb: Number(document.getElementById("settingMaxUpload").value),
        filter_mode: document.getElementById("settingFilterMode").value,
        allowed_extensions: parseExts(document.getElementById("settingAllowedExts").value),
        blocked_extensions: parseExts(document.getElementById("settingBlockedExts").value),
      };

      const pinEnabled = document.getElementById("settingPinEnabled").checked;
      const pinVal = document.getElementById("settingPin").value.trim();
      if (!pinEnabled) {
        payload.pin = "";
      } else if (pinVal) {
        payload.pin = pinVal;
      } else if (!state.info?.settings?.pin_enabled) {
        alertEl.className = "alert alert-danger small py-2";
        alertEl.textContent = "Please enter an Access PIN or uncheck Require.";
        return;
      }

      const res = await apiFetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      alertEl.classList.remove("d-none", "alert-success", "alert-danger");
      if (res.ok) {
        alertEl.classList.add("alert-success");
        alertEl.textContent = "Settings saved.";
        await loadInfo();
        await loadFiles("", "");
      } else {
        alertEl.classList.add("alert-danger");
        alertEl.textContent = data.error || "Unable to save settings.";
      }
    });
  }

  // --- Boot ---
  document.addEventListener("DOMContentLoaded", async () => {
    initTheme();
    initUploads();
    initControls();
    initSocket();
    await Promise.all([loadInfo(), loadFiles("", ""), loadDevices(), loadHistory()]);
  });
})();
