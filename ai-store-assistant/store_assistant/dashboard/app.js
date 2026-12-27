/* AI Store Assistant dashboard (vanilla JS, no build step). */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const state = {
    zones: [],
    draft: [],
    editingZoneId: null,
    summary: null,
    evidenceUrls: [],
    readiness: null,
  };

  function statusClass(value) {
    return String(value || "unknown")
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_");
  }

  function runMode(source) {
    const text = String(source || "").trim().toLowerCase();
    if (!text) return "UNKNOWN";
    if (text.includes("synthetic") || text.includes("benchmark") || text.includes("demo")) return "SIMULATION";
    if (/^(rtsp|rtsps|rtmp|http|https|udp|tcp|rtp):\/\//.test(text) || /^\d+$/.test(text)) return "LIVE";
    return "RECORDED";
  }

  function setModeBadge(mode, extraClass) {
    const el = $("modeBadge");
    if (!el) return;
    el.textContent = mode;
    el.className = "badge mode-badge " + statusClass(mode) + (extraClass ? " " + extraClass : "");
  }

  function apiKey() {
    return sessionStorage.getItem("asa_api_key") || "";
  }

  function authHeaders(extra) {
    const headers = Object.assign({}, extra || {});
    const key = apiKey();
    if (key) headers["X-API-Key"] = key;
    return headers;
  }

  async function api(path, options) {
    const opts = Object.assign({}, options || {});
    opts.headers = authHeaders(opts.headers || {});
    if (opts.body && !(opts.body instanceof FormData) && typeof opts.body !== "string") {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    const res = await fetch(path, opts);
    const text = await res.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (_err) {
        data = text;
      }
    }
    if (!res.ok) {
      let detail = data && data.detail ? data.detail : "HTTP " + res.status;
      if (typeof detail !== "string") detail = JSON.stringify(detail);
      throw new Error(detail);
    }
    return data;
  }

  function esc(value) {
    return String(value === undefined || value === null ? "" : value).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[c]));
  }

  function shortId(id) {
    return id ? String(id).slice(0, 12) : "-";
  }

  function fmtTime(value) {
    if (!value) return "-";
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return String(value);
    return d.toLocaleString();
  }

  function fmtMs(ms) {
    const value = Number(ms || 0);
    if (value < 1000) return Math.round(value) + " ms";
    const seconds = value / 1000;
    if (seconds < 60) return seconds.toFixed(1) + " s";
    return (seconds / 60).toFixed(1) + " min";
  }

  function toast(message, kind) {
    const el = $("toast");
    el.textContent = message;
    el.className = "toast " + (kind || "ok");
    clearTimeout(toast._timer);
    toast._timer = setTimeout(() => {
      el.className = "toast hidden";
    }, 4500);
  }

  function storeId() {
    return $("storeId").value.trim() || "store-1";
  }

  function cameraId() {
    return $("cameraId").value.trim() || "cam-1";
  }

  function qs(params) {
    const p = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== "") p.set(key, value);
    });
    return p.toString();
  }

  // ------------------------------------------------------------------ health
  async function loadHealth() {
    try {
      const h = await api("/health");
      let yolo = "YOLO n/a";
      if (h.yolo) {
        yolo = h.yolo.installed
          ? h.yolo.weights_present
            ? "YOLO " + h.yolo.version + " ready"
            : "YOLO weights missing"
          : "YOLO not installed";
      }
      if (h.environment === "demo") setModeBadge("DEMO");
      else if (h.environment === "production") setModeBadge(h.config_valid ? "LIVE" : "ERROR");
      else setModeBadge("DEVELOPMENT");
      $("healthText").textContent =
        "v" +
        h.version +
        " · " +
        (h.environment || "unknown") +
        " · DB " +
        (h.db ? "OK" : "DOWN") +
        " · " +
        yolo +
        " · " +
        fmtTime(h.time);
    } catch (err) {
      setModeBadge("ERROR");
      $("healthText").textContent = "Health error: " + err.message;
    }
  }

  // ---------------------------------------------------------------- readiness
  async function loadReadiness() {
    const grid = $("readinessGrid");
    try {
      const report = await api("/api/readiness");
      state.readiness = report;
      setModeBadge(report.mode || (report.environment || "").toUpperCase());
      const components = report.components || {};
      const names = Object.keys(components);
      const bad = names.filter((n) => components[n].status === "ERROR").length;
      const unverified = names.filter((n) => components[n].status === "NOT_VERIFIABLE").length;
      $("readinessSummary").textContent =
        (report.valid ? "configuration valid" : "configuration has errors") +
        " · " +
        names.length +
        " components · " +
        bad +
        " error(s) · " +
        unverified +
        " not verifiable";
      grid.innerHTML = names
        .map((name) => {
          const c = components[name] || {};
          const status = c.status || "ERROR";
          return (
            '<article class="readiness-card"><div class="row"><span class="readiness-name">' +
            esc(name) +
            '</span><span class="badge ' +
            statusClass(status) +
            '">' +
            esc(status) +
            "</span></div><div class=\"meta\">" +
            esc(c.detail || "") +
            "</div></article>"
          );
        })
        .join("");
    } catch (err) {
      setModeBadge("ERROR");
      $("readinessSummary").textContent = "readiness error: " + err.message;
      grid.innerHTML =
        '<div class="hint">Readiness unavailable: ' + esc(err.message) + "</div>";
    }
  }

  // ----------------------------------------------------------------- summary
  async function loadSummary() {
    const s = await api("/api/summary?" + qs({ store_id: storeId(), camera_id: cameraId() }));
    state.summary = s;
    $("kpiVisitors").textContent = s.unique_visitors;
    $("kpiAvgVisit").textContent = "avg visit " + Number(s.avg_visit_seconds).toFixed(1) + "s";
    $("kpiOccupancy").textContent = s.peak_occupancy;
    $("kpiAvgOccupancy").textContent = "avg " + Number(s.avg_occupancy).toFixed(2);
    const conv = s.checkout || {};
    $("kpiConversion").textContent =
      conv.configured && conv.conversion_rate !== null
        ? Number(conv.conversion_rate * 100).toFixed(1) + "%"
        : "n/a";
    $("kpiCheckout").textContent = conv.configured
      ? conv.checkout_visitors + " checkout visitors · " + conv.matched_transactions + " matched tx"
      : "no checkout zone";
    const pos = s.pos || {};
    $("kpiRevenue").textContent =
      Number(pos.revenue || 0).toLocaleString() + (pos.currency ? " " + pos.currency : "");
    $("kpiTickets").textContent = (pos.completed || 0) + " completed / " + (pos.transactions || 0) + " total";
    const sev = (s.audit && s.audit.by_severity) || {};
    $("kpiFindings").textContent = (s.audit && s.audit.findings) || 0;
    $("kpiFindingSeverity").textContent = "high " + (sev.high || 0) + " / critical " + (sev.critical || 0);
    $("kpiAlerts").textContent = (s.alerts && s.alerts.open) || 0;
    $("kpiEvents").textContent = (s.event_count || 0) + " events";

    const zones = s.zones || [];
    $("zoneStatsBody").innerHTML = zones.length
      ? zones
          .map(
            (z) =>
              "<tr><td>" +
              esc(z.name) +
              "</td><td>" +
              esc(z.zone_type) +
              "</td><td>" +
              z.entries +
              "</td><td>" +
              z.exits +
              "</td><td>" +
              z.unique_visitors +
              "</td><td>" +
              fmtMs(z.avg_dwell_ms) +
              "</td></tr>"
          )
          .join("")
      : '<tr><td colspan="6" class="empty">No zone events yet. Draw zones or run the synthetic demo.</td></tr>';

    $("peakHour").textContent = s.peak_hour
      ? "peak hour: " + s.peak_hour.hour + " (" + s.peak_hour.visits + ")"
      : "peak hour: n/a";
    const entries = Object.entries(s.visits_per_hour || {});
    const max = Math.max(1, ...entries.map(([, v]) => v));
    $("hourBars").innerHTML = entries.length
      ? entries
          .map(
            ([hour, v]) =>
              '<div class="bar-row"><span>' +
              esc(hour) +
              '</span><div class="bar-track"><div class="bar-fill" style="width:' +
              ((v / max) * 100).toFixed(1) +
              '%"></div></div><span>' +
              v +
              "</span></div>"
          )
          .join("")
      : '<div class="hint">No visits yet.</div>';
  }

  // ------------------------------------------------------------------- zones
  async function loadZones() {
    const data = await api("/api/zones?" + qs({ store_id: storeId(), camera_id: cameraId() }));
    state.zones = data.zones || [];
    if (state.editingZoneId && !state.zones.some((z) => z.zone_id === state.editingZoneId)) {
      state.editingZoneId = null;
    }
    renderZoneList();
    drawCanvas();
  }

  function renderZoneList() {
    const container = $("zoneList");
    if (!state.zones.length) {
      container.innerHTML = '<span class="hint">No zones for this store/camera yet.</span>';
      return;
    }
    container.innerHTML = state.zones
      .map((z) => {
        const selected = z.zone_id === state.editingZoneId ? " selected" : "";
        return (
          '<button type="button" class="chip' +
          selected +
          '" data-zone-id="' +
          esc(z.zone_id) +
          '"><span class="dot" style="background:' +
          esc(z.color || "#2563eb") +
          '"></span>' +
          esc(z.name) +
          " · " +
          esc(z.zone_type) +
          "</button>"
        );
      })
      .join("");
  }

  function loadZone(zoneId) {
    const zone = state.zones.find((z) => z.zone_id === zoneId);
    if (!zone) return;
    state.editingZoneId = zone.zone_id;
    state.draft = zone.polygon.map((p) => [Number(p[0]), Number(p[1])]);
    $("zoneName").value = zone.name;
    $("zoneType").value = zone.zone_type;
    if (/^#[0-9a-fA-F]{6}$/.test(zone.color || "")) $("zoneColor").value = zone.color;
    $("zoneStatus").textContent = "Editing " + zone.name + " (" + zone.zone_id + ")";
    $("zoneStatus").className = "status";
    renderZoneList();
    drawCanvas();
  }

  function clearDraft() {
    state.editingZoneId = null;
    state.draft = [];
    $("zoneName").value = "";
    $("zoneStatus").textContent = "";
    $("zoneStatus").className = "status";
    renderZoneList();
    drawCanvas();
  }

  function hexToRgba(hex, alpha) {
    let value = String(hex || "#2563eb").replace("#", "");
    if (value.length === 3) value = value.split("").map((c) => c + c).join("");
    const num = parseInt(value, 16);
    if (Number.isNaN(num) || value.length !== 6) return "rgba(56,189,248," + alpha + ")";
    const r = (num >> 16) & 255;
    const g = (num >> 8) & 255;
    const b = num & 255;
    return "rgba(" + r + "," + g + "," + b + "," + alpha + ")";
  }

  function drawPolygon(ctx, polygon, color, label, selected, draft) {
    if (!polygon || !polygon.length) return;
    const W = ctx.canvas.width;
    const H = ctx.canvas.height;
    ctx.beginPath();
    polygon.forEach((p, i) => {
      const x = p[0] * W;
      const y = p[1] * H;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    if (polygon.length >= 3) ctx.closePath();
    ctx.fillStyle = hexToRgba(color, selected ? 0.32 : 0.18);
    if (polygon.length >= 3) ctx.fill();
    ctx.strokeStyle = color;
    ctx.lineWidth = selected ? 3 : 2;
    if (draft) ctx.setLineDash([6, 4]);
    ctx.stroke();
    ctx.setLineDash([]);
    if (polygon.length) {
      let cx = 0;
      let cy = 0;
      polygon.forEach((p) => {
        cx += p[0];
        cy += p[1];
      });
      cx = (cx / polygon.length) * W;
      cy = (cy / polygon.length) * H;
      ctx.font = "12px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      const text = String(label || "");
      const width = ctx.measureText(text).width + 10;
      ctx.fillStyle = "rgba(9,15,28,0.72)";
      ctx.fillRect(cx - width / 2, cy - 9, width, 18);
      ctx.fillStyle = "#e7eefc";
      ctx.fillText(text, cx, cy);
    }
  }

  function drawCanvas() {
    const canvas = $("zoneCanvas");
    const ctx = canvas.getContext("2d");
    const W = canvas.width;
    const H = canvas.height;
    const grad = ctx.createLinearGradient(0, 0, W, H);
    grad.addColorStop(0, "#0b1426");
    grad.addColorStop(1, "#101c33");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, H);

    ctx.strokeStyle = "rgba(147,164,196,0.12)";
    ctx.lineWidth = 1;
    for (let i = 1; i < 16; i += 1) {
      const x = (W * i) / 16;
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, H);
      ctx.stroke();
    }
    for (let j = 1; j < 9; j += 1) {
      const y = (H * j) / 9;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(W, y);
      ctx.stroke();
    }

    state.zones.forEach((zone) => {
      drawPolygon(
        ctx,
        zone.polygon,
        zone.color || "#2563eb",
        zone.name,
        zone.zone_id === state.editingZoneId,
        false
      );
    });

    if (state.draft.length) {
      const color = $("zoneColor").value || "#22c55e";
      drawPolygon(ctx, state.draft, color, $("zoneName").value || "New zone", false, true);
      state.draft.forEach((p, i) => {
        ctx.beginPath();
        ctx.arc(p[0] * W, p[1] * H, i === 0 ? 6 : 4, 0, Math.PI * 2);
        ctx.fillStyle = i === 0 ? "#fbbf24" : "#38bdf8";
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = "#0b1120";
        ctx.stroke();
      });
    }
  }

  async function saveZone() {
    const name = $("zoneName").value.trim();
    if (!name) {
      toast("Zone name is required", "error");
      return;
    }
    if (state.draft.length < 3) {
      toast("Click the canvas to add at least 3 polygon points", "error");
      return;
    }
    const payload = {
      store_id: storeId(),
      camera_id: cameraId(),
      name: name,
      zone_type: $("zoneType").value,
      polygon: state.draft,
      color: $("zoneColor").value,
    };
    try {
      if (state.editingZoneId) {
        await api("/api/zones/" + encodeURIComponent(state.editingZoneId), {
          method: "PUT",
          body: {
            name: payload.name,
            zone_type: payload.zone_type,
            polygon: payload.polygon,
            color: payload.color,
          },
        });
        toast("Zone updated: " + name);
      } else {
        const created = await api("/api/zones", { method: "POST", body: payload });
        state.editingZoneId = created.zone.zone_id;
        toast("Zone created: " + name);
      }
      $("zoneStatus").textContent = "Saved " + name;
      $("zoneStatus").className = "status ok";
      await loadZones();
      await loadSummary();
    } catch (err) {
      $("zoneStatus").textContent = "Save failed: " + err.message;
      $("zoneStatus").className = "status error";
      toast("Save failed: " + err.message, "error");
    }
  }

  async function deleteSelectedZone() {
    if (!state.editingZoneId) {
      toast("Select a zone chip first", "error");
      return;
    }
    if (!window.confirm("Delete selected zone?")) return;
    try {
      await api("/api/zones/" + encodeURIComponent(state.editingZoneId), { method: "DELETE" });
      toast("Zone deleted");
      clearDraft();
      await loadZones();
      await loadSummary();
    } catch (err) {
      toast("Delete failed: " + err.message, "error");
    }
  }

  // ------------------------------------------------------------------ findings
  async function loadFindings() {
    const data = await api(
      "/api/findings?" + qs({ store_id: storeId(), camera_id: cameraId(), limit: 100 })
    );
    const rows = data.findings || [];
    $("findingsBody").innerHTML = rows.length
      ? rows
          .map(
            (f) =>
              "<tr><td>" +
              esc(fmtTime(f.detected_at)) +
              '</td><td><span class="badge ' +
              esc(f.severity) +
              '">' +
              esc(f.severity) +
              "</span></td><td>" +
              esc(f.rule) +
              "</td><td>" +
              esc(f.transaction_id || "-") +
              "</td><td>" +
              esc(f.track_id !== undefined && f.track_id !== null ? f.track_id : "-") +
              "</td><td>" +
              esc(f.message) +
              "</td><td>" +
              (f.evidence_id
                ? '<a href="#" data-open-evidence="' +
                  esc(f.evidence_id) +
                  '">' +
                  esc(shortId(f.evidence_id)) +
                  "</a>"
                : "-") +
              "</td></tr>"
          )
          .join("")
      : '<tr><td colspan="7" class="empty">No audit findings.</td></tr>';
  }

  // -------------------------------------------------------------------- alerts
  async function loadAlerts() {
    const data = await api("/api/alerts?" + qs({ store_id: storeId(), limit: 50 }));
    const alerts = data.alerts || [];
    const container = $("alertsList");
    if (!alerts.length) {
      container.innerHTML = '<div class="hint">No alerts yet.</div>';
      return;
    }
    container.innerHTML = alerts
      .map((a) => {
        const open = a.status === "open";
        return (
          '<article class="card"><div class="row"><div><span class="badge ' +
          esc(a.severity) +
          '">' +
          esc(a.severity) +
          "</span> <strong>" +
          esc(a.rule) +
          "</strong></div><span class=\"hint\">" +
          esc(a.status) +
          "</span></div><div>" +
          esc(a.message) +
          '</div><div class="meta">' +
          esc(a.alert_id) +
          " · " +
          esc(fmtTime(a.created_at)) +
          " · camera " +
          esc(a.camera_id || "-") +
          '</div><div class="actions">' +
          (open
            ? '<button type="button" class="ghost" data-ack-alert="' + esc(a.alert_id) + '">Acknowledge</button>'
            : '<span class="hint">acknowledged</span>') +
          "</div></article>"
        );
      })
      .join("");
  }

  async function ackAlert(alertId) {
    try {
      const result = await api("/api/alerts/" + encodeURIComponent(alertId) + "/ack", { method: "POST" });
      toast(result.acknowledged ? "Alert acknowledged" : "Alert was already acknowledged");
      await Promise.all([loadAlerts(), loadSummary()]);
    } catch (err) {
      toast("Ack failed: " + err.message, "error");
    }
  }

  // -------------------------------------------------------------------- events
  async function loadEvents() {
    const data = await api(
      "/api/events?" + qs({ store_id: storeId(), camera_id: cameraId(), limit: 100 })
    );
    const events = data.events || [];
    $("eventsBody").innerHTML = events.length
      ? events
          .map((e) => {
            const meta = e.metadata || {};
            const parts = [];
            if (meta.zone_name) parts.push("zone: " + meta.zone_name);
            if (meta.zone_type) parts.push("type: " + meta.zone_type);
            if (meta.dwell_ms !== undefined) parts.push("dwell: " + fmtMs(meta.dwell_ms));
            if (meta.duration_seconds !== undefined) parts.push("visit: " + Number(meta.duration_seconds).toFixed(1) + "s");
            return (
              "<tr><td>" +
              esc(fmtTime(e.timestamp)) +
              "</td><td>" +
              esc(e.event_type) +
              "</td><td>" +
              esc(e.track_id !== null && e.track_id !== undefined ? e.track_id : "-") +
              "</td><td>" +
              esc(e.zone_id || "-") +
              "</td><td>" +
              esc(parts.join(" · ")) +
              "</td><td>" +
              (meta.evidence_id
                ? '<a href="#" data-open-evidence="' + esc(meta.evidence_id) + '">view</a>'
                : "-") +
              "</td></tr>"
            );
          })
          .join("")
      : '<tr><td colspan="6" class="empty">No events yet.</td></tr>';
  }

  // -------------------------------------------------------------------- tracks
  async function loadTracks() {
    const data = await api(
      "/api/tracks?" + qs({ store_id: storeId(), camera_id: cameraId(), limit: 100 })
    );
    const tracks = data.tracks || [];
    $("tracksBody").innerHTML = tracks.length
      ? tracks
          .map((t) => {
            const start = new Date(t.started_at);
            const end = new Date(t.ended_at || t.started_at);
            let duration = "-";
            if (!Number.isNaN(start.getTime()) && !Number.isNaN(end.getTime())) {
              duration = Math.max(0, (end - start) / 1000).toFixed(1) + "s";
            }
            return (
              "<tr><td>" +
              esc(t.track_id) +
              "</td><td>" +
              esc(shortId(t.run_id)) +
              "</td><td>" +
              esc(fmtTime(t.started_at)) +
              "</td><td>" +
              esc(duration) +
              "</td><td>" +
              esc((t.zones_visited || []).join(", ") || "-") +
              "</td><td>" +
              esc(t.hits) +
              "</td></tr>"
            );
          })
          .join("")
      : '<tr><td colspan="6" class="empty">No tracks yet.</td></tr>';
  }

  // --------------------------------------------------------------------- runs
  async function loadRuns() {
    const data = await api("/api/runs?" + qs({ store_id: storeId(), limit: 20 }));
    const runs = data.runs || [];
    $("runsBody").innerHTML = runs.length
      ? runs
          .map((r) => {
            const mode = runMode(r.source);
            return (
              '<tr><td title="' +
              esc(r.run_id) +
              '">' +
              esc(shortId(r.run_id)) +
              '</td><td><span class="badge ' +
              esc(r.status) +
              '">' +
              esc(r.status) +
              '</span></td><td><span class="badge ' +
              statusClass(mode) +
              '">' +
              esc(mode) +
              "</span></td><td>" +
              esc(String(r.source).split(/[\\/]/).pop()) +
              "</td><td>" +
              esc(r.frames_processed) +
              "</td><td>" +
              esc(r.tracks) +
              "</td><td>" +
              esc(r.evidence_count) +
              "</td><td>" +
              esc(fmtTime(r.started_at)) +
              "</td></tr>"
            );
          })
          .join("")
      : '<tr><td colspan="8" class="empty">No pipeline runs yet.</td></tr>';
  }

  // ----------------------------------------------------------------- evidence
  function revokeEvidenceUrls() {
    state.evidenceUrls.forEach((url) => URL.revokeObjectURL(url));
    state.evidenceUrls = [];
  }

  async function loadEvidenceImage(evidenceId, img) {
    try {
      const res = await fetch("/api/evidence/" + encodeURIComponent(evidenceId) + "/image", {
        headers: authHeaders(),
      });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      state.evidenceUrls.push(url);
      img.src = url;
    } catch (err) {
      img.alt = "Image unavailable";
    }
  }

  async function loadEvidence() {
    const data = await api(
      "/api/evidence?" + qs({ store_id: storeId(), camera_id: cameraId(), limit: 18 })
    );
    const records = data.evidence || [];
    revokeEvidenceUrls();
    const grid = $("evidenceGrid");
    if (!records.length) {
      grid.innerHTML = '<div class="hint">No evidence snapshots yet. Run the synthetic demo or a video.</div>';
      return;
    }
    grid.innerHTML = records
      .map((r) => {
        const dataMode = (r.metadata && r.metadata.data_mode) || "RECORDED";
        return (
          '<article class="evidence-card"><img alt="Evidence snapshot" data-evidence-img="' +
          esc(r.evidence_id) +
          '"><div class="meta"><div><strong>' +
          esc(r.event_type) +
          '</strong> <span class="badge ' +
          statusClass(dataMode) +
          '">' +
          esc(dataMode) +
          "</span></div><span>track " +
          esc(r.track_id !== null && r.track_id !== undefined ? r.track_id : "-") +
          " · frame " +
          esc(r.frame_index) +
          "</span><span>" +
          esc(fmtTime(r.timestamp)) +
          "</span><span>sha256 " +
          esc(String(r.sha256 || "").slice(0, 12)) +
          "…</span></div></article>"
        );
      })
      .join("");
    grid.querySelectorAll("img[data-evidence-img]").forEach((img) => {
      loadEvidenceImage(img.getAttribute("data-evidence-img"), img);
    });
  }

  // ------------------------------------------------------------------ refresh
  async function refreshAll() {
    const tasks = [
      loadHealth(),
      loadReadiness(),
      loadSummary(),
      loadZones(),
      loadFindings(),
      loadAlerts(),
      loadEvents(),
      loadTracks(),
      loadRuns(),
      loadEvidence(),
    ];
    const results = await Promise.allSettled(tasks);
    const errors = results.filter((r) => r.status === "rejected");
    if (errors.length) {
      const first = errors[0].reason;
      toast("Some panels failed: " + (first && first.message ? first.message : String(first)), "error");
    }
  }

  // -------------------------------------------------------------------- events
  function bindEvents() {
    $("refreshBtn").addEventListener("click", () => refreshAll());
    $("storeId").addEventListener("change", () => refreshAll());
    $("cameraId").addEventListener("change", () => refreshAll());
    $("apiKey").addEventListener("change", () => {
      const value = $("apiKey").value.trim();
      if (value) sessionStorage.setItem("asa_api_key", value);
      else sessionStorage.removeItem("asa_api_key");
      refreshAll();
    });

    $("saveZoneBtn").addEventListener("click", saveZone);
    $("clearZoneBtn").addEventListener("click", clearDraft);
    $("deleteZoneBtn").addEventListener("click", deleteSelectedZone);
    $("zoneColor").addEventListener("input", drawCanvas);
    $("zoneName").addEventListener("input", drawCanvas);

    $("zoneList").addEventListener("click", (event) => {
      const chip = event.target.closest("[data-zone-id]");
      if (chip) loadZone(chip.getAttribute("data-zone-id"));
    });

    $("zoneCanvas").addEventListener("click", (event) => {
      const canvas = event.currentTarget;
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const x = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
      const y = Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height));
      state.draft.push([Number(x.toFixed(4)), Number(y.toFixed(4))]);
      $("zoneStatus").textContent = state.draft.length + " point(s) in draft";
      $("zoneStatus").className = "status";
      drawCanvas();
    });

    $("zoneCanvas").addEventListener("contextmenu", (event) => {
      event.preventDefault();
      if (state.draft.length) {
        state.draft.pop();
        drawCanvas();
      }
    });

    $("alertsList").addEventListener("click", (event) => {
      const button = event.target.closest("[data-ack-alert]");
      if (button) ackAlert(button.getAttribute("data-ack-alert"));
    });

    $("posForm").addEventListener("submit", async (event) => {
      event.preventDefault();
      const fileInput = $("posFile");
      const file = fileInput.files && fileInput.files[0];
      if (!file) {
        toast("Choose a POS CSV file first", "error");
        return;
      }
      const form = new FormData();
      form.append("store_id", storeId());
      form.append("file", file);
      try {
        $("posStatus").textContent = "Importing POS CSV...";
        $("posStatus").className = "status";
        const result = await api("/api/pos/import", { method: "POST", body: form });
        $("posStatus").textContent =
          "Imported " +
          result.transactions_imported +
          " transactions from " +
          result.row_count +
          " rows · duplicates " +
          result.duplicates.length +
          " · row errors " +
          result.errors.length +
          " · findings " +
          result.findings_created;
        $("posStatus").className = "status ok";
        fileInput.value = "";
        toast("POS import complete");
        await Promise.all([loadFindings(), loadAlerts(), loadSummary()]);
      } catch (err) {
        $("posStatus").textContent = "Import failed: " + err.message;
        $("posStatus").className = "status error";
        toast("POS import failed: " + err.message, "error");
      }
    });

    $("auditPosBtn").addEventListener("click", async () => {
      try {
        $("posStatus").textContent = "Running POS audit...";
        $("posStatus").className = "status";
        const result = await api("/api/pos/audit", {
          method: "POST",
          body: { store_id: storeId(), camera_id: cameraId(), dispatch_alerts: true },
        });
        $("posStatus").textContent = "POS audit complete: " + result.count + " finding(s)";
        $("posStatus").className = "status ok";
        toast("POS audit complete: " + result.count + " finding(s)");
        await Promise.all([loadFindings(), loadAlerts(), loadSummary()]);
      } catch (err) {
        $("posStatus").textContent = "Audit failed: " + err.message;
        $("posStatus").className = "status error";
        toast("POS audit failed: " + err.message, "error");
      }
    });

    $("findingsBody").addEventListener("click", (event) => {
      const link = event.target.closest("[data-open-evidence]");
      if (link) {
        event.preventDefault();
        const id = link.getAttribute("data-open-evidence");
        const card = document.querySelector('[data-evidence-img="' + CSS.escape(id) + '"]');
        if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    });

    $("eventsBody").addEventListener("click", (event) => {
      const link = event.target.closest("[data-open-evidence]");
      if (link) {
        event.preventDefault();
        const id = link.getAttribute("data-open-evidence");
        const card = document.querySelector('[data-evidence-img="' + CSS.escape(id) + '"]');
        if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    });

    $("demoBtn").addEventListener("click", async () => {
      const button = $("demoBtn");
      button.disabled = true;
      button.textContent = "Running demo...";
      try {
        const result = await api("/api/demo/run", {
          method: "POST",
          body: {
            store_id: storeId(),
            camera_id: cameraId(),
            frames: 40,
            fps: 10,
            create_pos: true,
          },
        });
        toast(
          "SIMULATION demo " +
            result.run.status +
            ": " +
            result.run.frames_processed +
            " frames · " +
            result.summary.unique_visitors +
            " visitor(s) · " +
            result.findings.length +
            " finding(s)"
        );
        await refreshAll();
      } catch (err) {
        toast("Demo failed: " + err.message, "error");
      } finally {
        button.disabled = false;
        button.textContent = "Run synthetic demo";
      }
    });
  }

  function init() {
    const savedKey = sessionStorage.getItem("asa_api_key") || "";
    if (savedKey) $("apiKey").value = savedKey;
    bindEvents();
    drawCanvas();
    refreshAll();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
