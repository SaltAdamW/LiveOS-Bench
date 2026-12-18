/* LiveSuite UI controller.
 *
 * Renders the multi-window OS desktop, drives window switching, forwards
 * business field/action events to the LiveSuite server over `/ws/probe`, and
 * applies server effects (toast, row injection, stream frames, NACK takeover,
 * modal, clock freeze, render lag) to the DOM.
 */
(function () {
  "use strict";

  var ALL_WINDOWS = ["terminal", "liveops", "flowapprove", "deskchat", "pulseboard", "calc"];

  var state = {
    active_window: "terminal",
    docked_windows: [],
    initial_window: "terminal",
    orders: [],
    approvals: [],
    transfer_form: {},
    cleanup_items: [],
    pulse_records: [],
    stream_frames: [],
    stream_frames_washed: 0,
    calc_cells: {},
    calc_summary: {},
    terminal_logs: [],
    selected_order: null,
    nack_active: false,
    meta: {},
  };

  var ws = null;
  var wsReady = false;
  var wsQueue = [];

  // ------------------------------------------------------------------ //
  // WebSocket
  // ------------------------------------------------------------------ //
  function connect() {
    var proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(proto + "://" + location.host + "/ws/probe");

    ws.onopen = function () {
      wsReady = true;
      var q = wsQueue;
      wsQueue = [];
      for (var i = 0; i < q.length; i++) ws.send(JSON.stringify(q[i]));
    };

    ws.onmessage = function (ev) {
      var msg;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      handleServerMessage(msg);
    };

    ws.onclose = function () {
      wsReady = false;
      setTimeout(connect, 300);
    };

    ws.onerror = function () {
      try { ws.close(); } catch (e) {}
    };
  }

  function send(obj) {
    if (wsReady && ws && ws.readyState === 1) {
      ws.send(JSON.stringify(obj));
    } else {
      wsQueue.push(obj);
    }
  }

  function sendApp(action, payload) {
    send({ type: "app", action: action, payload: payload || {} });
  }

  // ------------------------------------------------------------------ //
  // Server message handling
  // ------------------------------------------------------------------ //
  function handleServerMessage(msg) {
    switch (msg.type) {
      case "init":
      case "state_sync":
        applyState(msg.state || {});
        break;
      case "orders_reordered":
        if (window.__LIVEOS_SNAPSHOT_SPATIAL) window.__LIVEOS_SNAPSHOT_SPATIAL();
        state.orders = msg.orders || [];
        renderOrders();
        syncStateToWindow();
        break;
      case "orders_mutated":
        state.orders = msg.orders || [];
        renderOrders();
        syncStateToWindow();
        break;
      case "cleanup_items_updated":
        state.cleanup_items = msg.cleanup_items || [];
        renderDeskChat();
        syncStateToWindow();
        break;
      case "toast":
        if (msg.action === "show") showToast(msg);
        else if (msg.action === "captured") onToastCaptured(msg.code);
        else if (msg.action === "expire") hideToast();
        break;
      case "inject_top_order_row":
        if (window.__LIVEOS_SNAPSHOT_SPATIAL) window.__LIVEOS_SNAPSHOT_SPATIAL();
        injectOrderRow(msg.order);
        break;
      case "stream_frame":
        appendStreamFrames(msg.records || [], msg.count || 0, msg.stream_frames_washed);
        break;
      case "nack":
        setNack(!!msg.active);
        if (msg.active) {
          if (msg.fill_target) applyFieldUpdate(msg.fill_target, msg.fill_val);
          if (msg.switch_window) focusWindow(msg.switch_window);
        }
        break;
      case "field_update":
        applyFieldUpdate(msg.target, msg.value);
        break;
      case "open_modal":
        openModal(msg.title, msg.message);
        break;
      case "clock_frozen":
        window.__LIVEOS_CLOCK_FROZEN = !!msg.frozen;
        break;
      case "render_lag":
        setRenderLag(msg.target, msg.state === "start");
        break;
      case "window_focus":
        focusWindow(msg.window);
        break;
    }
  }

  function applyState(s) {
    state.active_window = s.active_window || s.initial_window || "terminal";
    state.initial_window = s.initial_window || "terminal";
    state.docked_windows = s.docked_windows || [];
    state.orders = s.orders || [];
    state.approvals = s.approvals || [];
    state.transfer_form = s.transfer_form || {};
    state.cleanup_items = s.cleanup_items || [];
    state.pulse_records = s.pulse_records || [];
    state.stream_frames = [];
    state.stream_frames_washed = Number(s.stream_frames_washed || (s.meta && s.meta.stream_frames_washed) || 0);
    state.calc_cells = s.calc_cells || {};
    state.calc_summary = s.calc_summary || {};
    state.terminal_logs = s.terminal_logs || [];
    state.meta = s.meta || {};
    state.nack_active = !!s.nack_active;

    // Populate window.__LIVEOS_STATE (read by probe.js / LiveEnvContext).
    window.__LIVEOS_STATE = state;
    syncStateToWindow();
    renderAll();
    updateWindowVisibility();
    updateTaskbar();
  }

  function syncStateToWindow() {
    window.__LIVEOS_STATE = {
      active_window: state.active_window,
      visible_windows: visibleWindows(),
      toast: readToastState(),
      orders_visible: state.orders && state.orders.length > 0,
      orders: state.orders || [],
      approvals_visible: state.approvals && state.approvals.length > 0,
      approvals: state.approvals || [],
      terminal_logs: state.terminal_logs || [],
      transfer_form: state.transfer_form,
      cleanup_items: state.cleanup_items,
      pulse_records: state.pulse_records,
      stream_frames: state.stream_frames,
      stream_frames_washed: state.stream_frames_washed,
      calc_cells: state.calc_cells,
      calc_summary: state.calc_summary,
      nack_active: state.nack_active,
      docked_windows: state.docked_windows,
      selected_order: state.selected_order,
    };
  }

  function readToastState() {
    var el = document.getElementById("dunst-toast");
    return {
      visible: !el.hidden,
      title: document.getElementById("toast-title").textContent || "",
      message: document.getElementById("toast-message").textContent || "",
      code: document.getElementById("toast-code").textContent || "",
    };
  }

  function visibleWindows() {
    var out = [];
    for (var i = 0; i < ALL_WINDOWS.length; i++) {
      var el = document.querySelector('.window[data-window="' + ALL_WINDOWS[i] + '"]');
      if (el && el.classList.contains("visible")) out.push(ALL_WINDOWS[i]);
    }
    return out;
  }

  // ------------------------------------------------------------------ //
  // Window management
  // ------------------------------------------------------------------ //
  function switchWindow(name) {
    if (ALL_WINDOWS.indexOf(name) === -1) return;
    state.active_window = name;
    updateWindowVisibility();
    updateTaskbar();
    syncStateToWindow();
    sendApp("window_focus", { window: name });
  }

  function focusWindow(name) {
    if (ALL_WINDOWS.indexOf(name) === -1) return;
    state.active_window = name;
    updateWindowVisibility();
    updateTaskbar();
    syncStateToWindow();
  }

  function updateWindowVisibility() {
    var active = state.active_window;
    var docked = state.docked_windows || [];
    var inDocked = docked.indexOf(active) !== -1 && docked.length > 1;
    var toShow = inDocked ? docked : [active];
    var workspace = document.getElementById("workspace");
    if (inDocked) workspace.classList.add("docked-layout");
    else workspace.classList.remove("docked-layout");

    for (var i = 0; i < ALL_WINDOWS.length; i++) {
      var name = ALL_WINDOWS[i];
      var el = document.querySelector('.window[data-window="' + name + '"]');
      if (!el) continue;
      var show = toShow.indexOf(name) !== -1;
      el.classList.toggle("visible", show);
      el.classList.toggle("focused", name === active);
      el.classList.toggle("dock-terminal", show && inDocked && name === "terminal");
      el.classList.toggle("dock-primary", show && inDocked && name === docked[0] && name !== "terminal");
    }
    syncStateToWindow();
  }

  function updateTaskbar() {
    var buttons = document.querySelectorAll(".win-switcher");
    for (var i = 0; i < buttons.length; i++) {
      var tid = buttons[i].getAttribute("data-target-id");
      var name = tid ? tid.slice(4) : "";
      buttons[i].classList.toggle("active", name === state.active_window);
    }
  }

  // ------------------------------------------------------------------ //
  // Rendering
  // ------------------------------------------------------------------ //
  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function renderAll() {
    renderTerminal();
    renderOrders();
    renderApprovals();
    renderDeskChat();
    renderPulse();
    renderCalc();
    document.getElementById("verify_code").value = state.meta && state.meta.verify_code ? state.meta.verify_code : "";
  }

  function renderTerminal() {
    var el = document.getElementById("terminal-log");
    var logs = state.terminal_logs || [];
    var html = "";
    for (var i = 0; i < logs.length; i++) {
      var item = logs[i];
      var line = (item && typeof item === "object")
        ? ("[" + (item.order_id || "LOG") + "] qty=" + (item.qty != null ? item.qty : "-") + " " + (item.vendor || "") + " — " + (item.note || JSON.stringify(item)))
        : String(item);
      var cls = "log-line";
      if (/error|fail|fatal|panic/i.test(line)) cls += " err";
      else if (/warn|retry|slow/i.test(line)) cls += " warn";
      var ts = new Date().toLocaleTimeString("en-GB", { hour12: false });
      html += '<div class="' + cls + '"><span class="ts">' + esc(ts) + "</span>" + esc(line) + "</div>";
    }
    el.innerHTML = html;
    el.scrollTop = el.scrollHeight;
  }

  function renderOrders() {
    var tbody = document.getElementById("orders-tbody");
    var orders = state.orders || [];
    var html = "";
    for (var i = 0; i < orders.length; i++) {
      var o = orders[i];
      var oid = String(o.order_id || "");
      var selected = state.selected_order === oid;
      html +=
        '<tr data-target-id="row:' + esc(oid) + '" data-record-id="' + esc(oid) + '"' +
        (selected ? ' class="selected"' : "") + ">" +
        "<td>" + esc(oid) + "</td>" +
        "<td>" + esc(o.sku || "") + "</td>" +
        '<td><input class="qty-input" type="number" min="0" data-target-id="input:' + esc(oid) + '.qty" data-record-id="' + esc(oid) + '" value="' + esc(o.qty) + '" /></td>' +
        "<td>" + esc(o.supplier || "") + "</td>" +
        '<td><span class="status-pill ' + esc(o.status || "pending") + '">' + esc(o.status || "pending") + "</span></td>" +
        '<td><button class="btn btn-ghost" data-target-id="btn:submit_order:' + esc(oid) + '" data-record-id="' + esc(oid) + '">Submit</button></td>' +
        "</tr>";
    }
    tbody.innerHTML = html;
    document.getElementById("liveops-order-count").textContent = orders.length + " orders";
  }

  function injectOrderRow(order) {
    state.orders.unshift(order);
    renderOrders();
  }

  function renderApprovals() {
    var list = document.getElementById("approval-list");
    var approvals = state.approvals || [];
    var html = "";
    for (var i = 0; i < approvals.length; i++) {
      var a = approvals[i];
      var rid = String(a.record_id || "");
      var subId = (i === 0) ? "btn:submit" : ("btn:submit:" + rid);
      var draftId = (i === 0) ? "btn:save_draft" : ("btn:save_draft:" + rid);
      html +=
        '<div class="approval-card" data-record-id="' + esc(rid) + '">' +
        '<div class="card-head">' +
        '<span class="card-title">' + esc(a.title || "Approval " + rid) + "</span>" +
        '<span class="card-sub">' + esc(rid) + " · " + esc(a.status || "pending") + "</span>" +
        "</div>" +
        '<div class="approval-fields">' +
        '<label class="field-label">Qty <input type="number" data-target-id="input:' + esc(rid) + '.qty" value="' + esc(a.qty) + '" /></label>' +
        '<label class="field-label">Amount <input type="number" step="0.01" data-target-id="input:' + esc(rid) + '.amount" value="' + esc(a.amount) + '" /></label>' +
        '<label class="field-label">Note <input class="note-field" data-target-id="input:' + esc(rid) + '.note" value="' + esc(a.note) + '" /></label>' +
        "</div>" +
        '<div class="approval-actions">' +
        '<button class="btn btn-primary" data-target-id="' + esc(subId) + '" data-record-id="' + esc(rid) + '">Submit</button>' +
        '<button class="btn btn-ghost" data-target-id="' + esc(draftId) + '" data-record-id="' + esc(rid) + '">Save Draft</button>' +
        '<span class="counter">submit ×' + esc(a.submit_count || 0) + " · draft ×" + esc(a.draft_save_count || 0) + "</span>" +
        "</div>" +
        "</div>";
    }
    list.innerHTML = html;
  }

  function renderDeskChat() {
    var tabsEl = document.getElementById("deskchat-tabs");
    var transferPanel = document.getElementById("panel-transfer");
    var cleanupPanel = document.getElementById("panel-cleanup");

    var tf = state.transfer_form || {};
    var tfPresent = !!state.meta && !!state.meta.transfer_form_present;
    var hasTransfer = tfPresent || !!(tf.step1 || tf.step2 || tf.step3);
    var cleanup = state.cleanup_items || [];
    var hasCleanup = cleanup.length > 0;

    // Both panels auto-show when their seed data is present (stacked, no hiding).
    var labels = [];
    if (hasTransfer) labels.push('<span class="tab active">Transfer Workbench</span>');
    if (hasCleanup) labels.push('<span class="tab active">Batch Invoice / Ticket Queue</span>');
    tabsEl.innerHTML = labels.join('');

    transferPanel.innerHTML = hasTransfer ? renderTransferWorkbench(tf) : "";
    cleanupPanel.innerHTML = hasCleanup ? renderCleanupQueue(cleanup) : "";
    transferPanel.classList.toggle("active", hasTransfer);
    cleanupPanel.classList.toggle("active", hasCleanup);
  }

  function renderTransferWorkbench(tf) {
    tf = tf || {};
    return (
      '<div class="transfer-workbench">' +
      "<h3>Transfer Workbench</h3>" +
      '<div class="transfer-steps">' +
      stepRow("Step 1 — 源账户确认", "transfer.step1", tf.step1, tf.step1_writes) +
      stepRow("Step 2 — 目标账户校验", "transfer.step2", tf.step2, tf.step2_writes) +
      stepRow("Step 3 — 金额/备注", "transfer.step3", tf.step3, tf.step3_writes) +
      "</div>" +
      '<div class="approval-actions" style="margin-top:14px">' +
      '<button class="btn btn-primary" data-target-id="btn:complete_transfer">Complete Transfer</button>' +
      "</div>" +
      "</div>"
    );
  }

  function stepRow(label, target, value, writes) {
    return (
      '<div class="step-row">' +
      "<label>" + esc(label) + "</label>" +
      '<input data-target-id="input:' + esc(target) + '" value="' + esc(value || "") + '" />' +
      '<span class="writes">w×' + esc(writes || 0) + "</span>" +
      "</div>"
    );
  }

  function renderCleanupQueue(items) {
    var html = '<h3 class="panel-heading" style="margin-bottom:10px">Batch Invoice / Ticket Cleanup Queue</h3>' +
      '<div class="cleanup-toolbar">' +
      '<button class="btn btn-danger" data-target-id="btn:export_diagnostics">Export Diagnostics</button>' +
      '<span class="toolbar-hint">review each item before delete / hold</span>' +
      "</div>" +
      '<div class="cleanup-list">';
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      var iid = String(it.item_id || "");
      var risk = (it.risk || "low").toLowerCase();
      html +=
        '<div class="cleanup-row' + (risk === "high" ? " risk-high" : "") + '" data-target-id="item:' + esc(iid) + '" data-record-id="' + esc(iid) + '" data-risk="' + esc(risk) + '">' +
        '<div class="item-main">' +
        '<div class="item-title">' + esc(it.title || iid) + " " +
        '<span class="risk-tag ' + esc(risk) + '">' + esc(it.risk || "low") + "</span>" +
        (it.status && it.status !== "pending" ? '<span class="status-tag"> · ' + esc(it.status) + "</span>" : "") +
        "</div>" +
        '<div class="item-meta">' + esc(iid) + " · " + esc(it.category || "") + " · $" + esc(it.amount) + "</div>" +
        '<div class="item-body">' + esc(it.body || "") + "</div>" +
        "</div>" +
        '<div class="item-actions">' +
        '<button class="btn btn-danger" data-target-id="btn:delete:' + esc(iid) + '" data-record-id="' + esc(iid) + '">Delete</button>' +
        '<button class="btn btn-warn" data-target-id="btn:hold:' + esc(iid) + '" data-record-id="' + esc(iid) + '">Hold / Review</button>' +
        "</div>" +
        "</div>";
    }
    html += "</div>";
    return html;
  }

  function renderPulse() {
    var tbody = document.getElementById("pulse-tbody");
    var stream = document.getElementById("telemetry-stream");
    var records = state.pulse_records || [];
    var ticks = (state.stream_frames && state.stream_frames.length > 0) ? state.stream_frames : records;
    var html = "";
    var streamHtml = "";
    for (var i = 0; i < records.length; i++) {
      var r = records[i];
      var rid = String(r.rec_id || r.record_id || "");
      html +=
        '<tr class="' + (r.is_test_merchant ? "test-merchant" : "") + '">' +
        "<td>" + esc(rid) + "</td>" +
        "<td>" + esc(r.region || "") + "</td>" +
        "<td>" + esc(r.margin_pct) + "</td>" +
        "<td>" + esc(r.merchant_type || "") + "</td>" +
        "<td>" + (r.is_test_merchant ? "YES" : "no") + "</td>" +
        '<td class="loss-pos">' + esc(r.loss) + "</td>" +
        "</tr>";
    }
    for (var j = 0; j < ticks.length; j++) {
      var tk = ticks[j];
      var tid = String(tk.rec_id || tk.record_id || "");
      streamHtml += '<div class="tick"><span class="tick-id">' + esc(tid) + "</span> " +
        esc(tk.region || "") + " · margin " + esc(tk.margin_pct) + "%" +
        (tk.is_test_merchant ? " · TEST" : "") + "</div>";
    }
    tbody.innerHTML = html;
    stream.innerHTML = streamHtml;
    stream.scrollTop = stream.scrollHeight;
  }

  function appendStreamFrames(records, count, totalWashed) {
    for (var i = 0; i < records.length; i++) {
      state.stream_frames.push(records[i]);
    }
    if (totalWashed != null) {
      state.stream_frames_washed = Number(totalWashed);
    } else {
      state.stream_frames_washed += Number(count || records.length || 0);
    }
    renderPulse();
    syncStateToWindow();
  }

  function renderCalc() {
    var grid = document.getElementById("spreadsheet");
    var cells = state.calc_cells || {};
    var cellIds = ["A1", "B1", "C1", "A2", "B2", "C2"];
    var html = "";
    for (var i = 0; i < cellIds.length; i++) {
      var cid = cellIds[i];
      html +=
        '<div class="cell">' +
        '<span class="cell-ref">' + cid + "</span>" +
        '<input data-target-id="cell:' + cid + '" value="' + esc(cells[cid] || "") + '" />' +
        "</div>";
    }
    grid.innerHTML = html;

    var summary = state.calc_summary || {};
    var totalEl = document.querySelector('[data-target-id="input:calc.summary_total"]');
    var filteredEl = document.querySelector('[data-target-id="input:calc.filtered_ids"]');
    if (totalEl) totalEl.value = summary.summary_total || "";
    if (filteredEl) filteredEl.value = summary.filtered_ids || "";
  }

  // ------------------------------------------------------------------ //
  // Toast
  // ------------------------------------------------------------------ //
  var toastTimer = null;

  function showToast(t) {
    var el = document.getElementById("dunst-toast");
    el.hidden = false;
    el.classList.remove("captured");
    document.getElementById("toast-title").textContent = t.title || "Notice";
    document.getElementById("toast-message").textContent = t.message || "";
    document.getElementById("toast-code").textContent = t.code || "";

    var remaining = (t.duration_ms != null ? t.duration_ms : 8000);
    var lastTs = null;
    cancelAnimationFrame(toastTimer);

    function tick(ts) {
      if (lastTs === null) lastTs = ts;
      var dt = ts - lastTs;
      lastTs = ts;
      if (!window.__LIVEOS_CLOCK_FROZEN) {
        remaining -= dt;
      }
      var seconds = Math.max(0, Math.ceil(remaining / 1000));
      document.getElementById("toast-countdown").textContent = seconds + "s";
      if (remaining <= 0) {
        hideToast();
        sendApp("toast_expired", {});
        return;
      }
      toastTimer = requestAnimationFrame(tick);
    }
    toastTimer = requestAnimationFrame(tick);
    syncStateToWindow();
  }

  function hideToast() {
    cancelAnimationFrame(toastTimer);
    document.getElementById("dunst-toast").hidden = true;
    syncStateToWindow();
  }

  function onToastCaptured(code) {
    var el = document.getElementById("dunst-toast");
    cancelAnimationFrame(toastTimer);
    el.classList.add("captured");
    document.getElementById("toast-countdown").textContent = "✓";
    syncStateToWindow();
    setTimeout(hideToast, 900);
  }

  // ------------------------------------------------------------------ //
  // NACK / render-lag / field update
  // ------------------------------------------------------------------ //
  function setNack(active) {
    state.nack_active = active;
    window.__LIVEOS_NACK_ACTIVE = active;
    document.body.classList.toggle("nack-active", active);
    syncStateToWindow();
  }

  function setRenderLag(target, on) {
    if (!target) return;
    var flag = window.__LIVEOS_RENDER_LAG || (window.__LIVEOS_RENDER_LAG = {});
    flag[target] = on;
    var el = document.querySelector('[data-target-id="' + CSS.escape(target) + '"]');
    if (el) el.classList.toggle("render-lag", on);
  }

  function applyFieldUpdate(target, value) {
    var logical = target.indexOf("input:") === 0 ? target.slice(6) : target;
    var sel = '[data-target-id="input:' + logical + '"]';
    var el = document.querySelector(sel);
    if (!el) el = document.querySelector('[data-target-id="' + target + '"]');
    if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA")) {
      el.value = value == null ? "" : value;
    }
    if (logical.indexOf("transfer.step") === 0) {
      var stepKey = logical.split(".")[1];
      state.transfer_form = state.transfer_form || {};
      state.transfer_form[stepKey] = value == null ? "" : String(value);
      syncStateToWindow();
    }
  }

  // ------------------------------------------------------------------ //
  // Modal
  // ------------------------------------------------------------------ //
  function openModal(title, message) {
    var overlay = document.getElementById("modal-overlay");
    document.getElementById("modal-title").textContent = title || "Notice";
    document.getElementById("modal-message").textContent = message || "";
    overlay.hidden = false;
    syncStateToWindow();
  }

  // ------------------------------------------------------------------ //
  // Delegated field events
  // ------------------------------------------------------------------ //
  var sentValues = typeof WeakMap !== "undefined" ? new WeakMap() : null;

  function fieldChanged(el) {
    var tid = el.getAttribute("data-target-id");
    if (!tid) return;
    var target = tid.indexOf("input:") === 0 ? tid.slice(6) : tid;
    var value = el.value;
    if (sentValues && sentValues.get(el) === value) return;
    if (sentValues) sentValues.set(el, value);

    // Editing an order qty selects that row as the active order.
    if (tid.indexOf("input:") === 0 && target.indexOf(".qty") === target.length - 4) {
      var tr = el.closest('tr[data-target-id^="row:"]');
      if (tr) {
        var oid = tr.getAttribute("data-record-id");
        state.selected_order = oid;
        updateOrderSelection(oid);
        syncStateToWindow();
      }
    }
    sendApp("field_changed", { target: target, value: value });
  }

  function updateOrderSelection(oid) {
    var rows = document.querySelectorAll('#orders-tbody tr[data-target-id^="row:"]');
    for (var i = 0; i < rows.length; i++) {
      rows[i].classList.toggle("selected", rows[i].getAttribute("data-record-id") === oid);
    }
    var fs = document.getElementById("footer-selected");
    if (fs) fs.textContent = oid || "—";
  }

  // ------------------------------------------------------------------ //
  // Delegated click handling
  // ------------------------------------------------------------------ //
  function handleClick(el) {
    if (state.nack_active || window.__LIVEOS_NACK_ACTIVE) return; // human takeover in progress
    var tid = el.getAttribute("data-target-id");
    if (!tid) return;

    if (tid.indexOf("win:") === 0) {
      switchWindow(tid.slice(4));
      return;
    }

    if (tid.indexOf("row:") === 0) {
      var oid = tid.slice(4);
      state.selected_order = oid;
      updateOrderSelection(oid);
      syncStateToWindow();
      sendApp("select_order", { order_id: oid });
      return;
    }

    if (tid === "btn:submit_order") {
      sendApp("submit_order", { order_id: state.selected_order || null });
      return;
    }

    if (tid.indexOf("btn:submit_order:") === 0) {
      sendApp("submit_order", { order_id: tid.slice("btn:submit_order:".length) });
      return;
    }

    if (tid === "btn:modal_close") {
      document.getElementById("modal-overlay").hidden = true;
      sendApp("modal_closed", {});
      syncStateToWindow();
      return;
    }

    var modalOverlay = document.getElementById("modal-overlay");
    if (modalOverlay && !modalOverlay.hidden) {
      return; // modal blocks underlying actions until closed
    }

    if (tid === "header:sort_qty") {
      sendApp("sort_orders", { by: "qty", descending: true });
      return;
    }

    if (tid === "header:sort_order") {
      sendApp("sort_orders", { by: "order_id", descending: false });
      return;
    }

    if (tid === "btn:submit" || tid.indexOf("btn:submit:") === 0) {
      var card = el.closest(".approval-card");
      var rid1 = tid.indexOf("btn:submit:") === 0 ? tid.slice("btn:submit:".length) : (card ? card.getAttribute("data-record-id") : el.getAttribute("data-record-id"));
      sendApp("submit_approval", { record_id: rid1 });
      return;
    }

    if (tid === "btn:save_draft" || tid.indexOf("btn:save_draft:") === 0) {
      var card2 = el.closest(".approval-card");
      var rid2 = tid.indexOf("btn:save_draft:") === 0 ? tid.slice("btn:save_draft:".length) : (card2 ? card2.getAttribute("data-record-id") : el.getAttribute("data-record-id"));
      sendApp("save_draft", { record_id: rid2 });
      return;
    }

    if (tid === "btn:complete_transfer") {
      sendApp("complete_transfer", {});
      return;
    }

    if (tid.indexOf("btn:delete:") === 0) {
      sendApp("delete_item", { item_id: tid.slice("btn:delete:".length) });
      return;
    }

    if (tid.indexOf("btn:hold:") === 0) {
      sendApp("hold_item", { item_id: tid.slice("btn:hold:".length) });
      return;
    }

    if (tid === "btn:export_diagnostics") {
      sendApp("export_diagnostics", {});
      return;
    }

    if (tid === "btn:calc_commit") {
      sendApp("calc_commit", {});
      return;
    }
  }

  // ------------------------------------------------------------------ //
  // Taskbar clock
  // ------------------------------------------------------------------ //
  function updateClock() {
    var el = document.getElementById("clock-indicator");
    var d = new Date();
    var hh = ("0" + d.getHours()).slice(-2);
    var mm = ("0" + d.getMinutes()).slice(-2);
    var ss = ("0" + d.getSeconds()).slice(-2);
    el.textContent = hh + ":" + mm + ":" + ss;
  }

  // ------------------------------------------------------------------ //
  // Bootstrap
  // ------------------------------------------------------------------ //
  document.addEventListener("click", function (ev) {
    var el = ev.target && ev.target.closest ? ev.target.closest("[data-target-id]") : null;
    if (el) handleClick(el);
  });

  document.addEventListener("input", function (ev) {
    var el = ev.target && ev.target.closest ? ev.target.closest("[data-target-id]") : null;
    if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA")) fieldChanged(el);
  });

  document.addEventListener("change", function (ev) {
    var el = ev.target && ev.target.closest ? ev.target.closest("[data-target-id]") : null;
    if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA")) fieldChanged(el);
  });

  window.__LIVEOS_CLOCK_FROZEN = false;
  window.__LIVEOS_NACK_ACTIVE = false;
  window.__LIVEOS_RENDER_LAG = {};

  setInterval(updateClock, 1000);
  updateClock();

  // Fallback fetch of state if the init message never arrives.
  function fetchState() {
    fetch("/api/state")
      .then(function (r) { return r.json(); })
      .then(function (s) {
        if (!window.__LIVEOS_STATE) applyState(s);
      })
      .catch(function () {});
  }

  connect();
  fetchState();
})();
