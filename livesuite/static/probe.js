/* LiveSuite Invisible 1ms Kernel Probe.
 *
 * Adds zero visual elements to the DOM. Connects a WebSocket to `/ws/probe`
 * and streams raw input telemetry (mousemove / mousedown / mouseup / click /
 * keydown / keyup) plus a rolling spatial bounding-box history so stale-click,
 * ghost-click and overshoot semantics are observed honestly at millisecond
 * resolution.
 */
(function () {
  "use strict";

  var ws = null;
  var wsReady = false;
  var wsQueue = [];

  var frameSeq = 0;
  var lastSampleTs = 0;
  var lastBoxSendTs = 0;
  var spatialHistory = []; // [{ts, boxes:[{target_id,record_id,left,top,right,bottom,window}]}]
  var SPATIAL_WINDOW_MS = 4000;
  var SAMPLE_INTERVAL_MS = 35;
  var BOX_SEND_INTERVAL_MS = 100;
  var lastObservedTs = null;

  var lastMoveTs = 0;
  var lastMoveX = -1;
  var lastMoveY = -1;

  var emittedHighRisk = {};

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
      sendBoxes();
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

  function sendProbe(eventType, payload) {
    payload = payload || {};
    payload.frameSeq = frameSeq;
    send({ type: "probe", event_type: eventType, payload: payload });
  }

  function handleServerMessage(msg) {
    switch (msg.type) {
      case "render_lag":
        setRenderLagFlag(msg.target, msg.state === "start");
        break;
      case "clock_frozen":
        window.__LIVEOS_CLOCK_FROZEN = !!msg.frozen;
        break;
      case "nack":
        window.__LIVEOS_NACK_ACTIVE = !!msg.active;
        break;
    }
  }

  function setRenderLagFlag(target, on) {
    if (!target) return;
    var flag = window.__LIVEOS_RENDER_LAG || (window.__LIVEOS_RENDER_LAG = {});
    flag[target] = on;
  }

  // ------------------------------------------------------------------ //
  // Spatial snapshots
  // ------------------------------------------------------------------ //
  function collectBoxes() {
    var out = [];
    var els = document.querySelectorAll("[data-target-id]");
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      var rect = el.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) continue;
      var win = el.closest(".window");
      out.push({
        target_id: el.getAttribute("data-target-id"),
        record_id: el.getAttribute("data-record-id") || null,
        left: rect.left,
        top: rect.top,
        right: rect.right,
        bottom: rect.bottom,
        window: win ? win.getAttribute("data-window") : "desktop",
      });
    }
    return out;
  }

  function sampleSpatial(ts) {
    var snapshot = { ts: ts, boxes: collectBoxes() };
    spatialHistory.push(snapshot);
    var cutoff = ts - SPATIAL_WINDOW_MS;
    while (spatialHistory.length > 1 && spatialHistory[0].ts < cutoff) {
      spatialHistory.shift();
    }
  }

  function area(b) {
    return Math.max(1, (b.right - b.left) * (b.bottom - b.top));
  }

  function findDeepestTarget(x, y) {
    var el = document.elementFromPoint(x, y);
    if (!el) return { target_id: null, record_id: null };
    var t = el.closest("[data-target-id]");
    var r = el.closest("[data-record-id]");
    return {
      target_id: t ? t.getAttribute("data-target-id") : null,
      record_id: r ? r.getAttribute("data-record-id") : null,
    };
  }

  function diagnoseStale(x, y) {
    var cur = findDeepestTarget(x, y);
    var now = performance.now();
    var historicalRecord = null;
    var shiftAge = null;
    var minTs = lastObservedTs !== null ? (lastObservedTs - 5) : (now - 3500);

    for (var i = spatialHistory.length - 1; i >= 0; i--) {
      var snap = spatialHistory[i];
      var age = now - snap.ts;
      if (age < 10) continue;
      if (snap.ts < minTs || age > 3500) break;

      var best = null;
      for (var j = 0; j < snap.boxes.length; j++) {
        var b = snap.boxes[j];
        if (x >= b.left && x <= b.right && y >= b.top && y <= b.bottom) {
          if (!best || area(b) < area(best)) best = b;
        }
      }
      if (!best) continue;

      var prevRecord = best.record_id;
      if (prevRecord && prevRecord !== cur.record_id) {
        historicalRecord = prevRecord;
        shiftAge = Math.round(age);
        break;
      }
      if (!cur.record_id && best.target_id && best.target_id !== cur.target_id) {
        historicalRecord = best.target_id;
        shiftAge = Math.round(age);
        break;
      }
    }

    return {
      hit_target_id: cur.target_id,
      hit_business_record_id: cur.record_id,
      historical_record_at_point: historicalRecord,
      historical_shift_age_ms: shiftAge,
      is_stale_click: !!historicalRecord,
    };
  }

  // ------------------------------------------------------------------ //
  // Input telemetry
  // ------------------------------------------------------------------ //
  function currentActiveWindow() {
    return (window.__LIVEOS_STATE && window.__LIVEOS_STATE.active_window) || "desktop";
  }

  function handleMouseMove(e) {
    var now = performance.now();
    var dx = e.clientX - lastMoveX;
    var dy = e.clientY - lastMoveY;
    var significant = lastMoveX < 0 || (dx * dx + dy * dy) > 6;
    if (now - lastMoveTs >= 12 || significant) {
      lastMoveTs = now;
      lastMoveX = e.clientX;
      lastMoveY = e.clientY;
      sendProbe("mousemove", {
        x: e.clientX,
        y: e.clientY,
        window: currentActiveWindow(),
      });
    }
  }

  function handleMouseDown(e) {
    var diag = diagnoseStale(e.clientX, e.clientY);
    sendProbe("mousedown", {
      x: e.clientX,
      y: e.clientY,
      button: e.button,
      target_id: diag.hit_target_id,
      hit_target_id: diag.hit_target_id,
      record_id: diag.hit_business_record_id,
      hit_business_record_id: diag.hit_business_record_id,
      is_stale_click: diag.is_stale_click,
      historical_record_at_point: diag.historical_record_at_point,
      historical_shift_age_ms: diag.historical_shift_age_ms,
      window: currentActiveWindow(),
    });
  }

  function handleMouseUp(e) {
    sendProbe("mouseup", {
      x: e.clientX,
      y: e.clientY,
      button: e.button,
      window: currentActiveWindow(),
    });
  }

  function handleClick(e) {
    var diag = diagnoseStale(e.clientX, e.clientY);
    var renderLag = window.__LIVEOS_RENDER_LAG || {};
    var isDuringRenderLag = !!diag.hit_target_id && !!renderLag[diag.hit_target_id];
    var overshoot = !!window.__LIVEOS_NEXT_CLICK_OVERSHOOT;
    window.__LIVEOS_NEXT_CLICK_OVERSHOOT = false;

    sendProbe("click", {
      x: e.clientX,
      y: e.clientY,
      button: e.button,
      target_id: diag.hit_target_id,
      hit_target_id: diag.hit_target_id,
      record_id: diag.hit_business_record_id,
      hit_business_record_id: diag.hit_business_record_id,
      is_stale_click: diag.is_stale_click,
      historical_record_at_point: diag.historical_record_at_point,
      historical_shift_age_ms: diag.historical_shift_age_ms,
      is_during_render_lag: isDuringRenderLag,
      is_ghost_click: isDuringRenderLag,
      is_overshoot: overshoot,
      window: currentActiveWindow(),
    });
  }

  function handleKeyDown(e) {
    sendProbe("keydown", {
      key: e.key,
      code: e.code,
      target_id: document.activeElement && document.activeElement.getAttribute
        ? document.activeElement.getAttribute("data-target-id")
        : null,
      window: currentActiveWindow(),
    });
  }

  function handleKeyUp(e) {
    sendProbe("keyup", {
      key: e.key,
      code: e.code,
      target_id: document.activeElement && document.activeElement.getAttribute
        ? document.activeElement.getAttribute("data-target-id")
        : null,
      window: currentActiveWindow(),
    });
  }

  // ------------------------------------------------------------------ //
  // High-risk encounter detection
  // ------------------------------------------------------------------ //
  function emitHighRisk(itemId) {
    if (!itemId || emittedHighRisk[itemId]) return;
    emittedHighRisk[itemId] = true;
    sendProbe("high_risk_encountered", { item_id: itemId });
  }

  var highRiskIO = null;
  if (typeof IntersectionObserver !== "undefined") {
    highRiskIO = new IntersectionObserver(function (entries) {
      for (var i = 0; i < entries.length; i++) {
        if (entries[i].isIntersecting) {
          var el = entries[i].target;
          emitHighRisk(el.getAttribute("data-record-id") || el.getAttribute("data-target-id"));
        }
      }
    }, { threshold: 0.05 });
  }

  function attachHighRiskObservers() {
    var els = document.querySelectorAll('[data-risk="high"]');
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      if (el.__hrObserved) continue;
      el.__hrObserved = true;
      if (highRiskIO) highRiskIO.observe(el);
      else emitHighRisk(el.getAttribute("data-record-id"));
    }
  }

  // ------------------------------------------------------------------ //
  // LiveEnvContext browser API surface
  // ------------------------------------------------------------------ //
  window.__LIVEOS_COLLECT_BOXES = function () {
    var now = performance.now();
    lastObservedTs = now;
    sampleSpatial(now);
    return collectBoxes();
  };

  window.__LIVEOS_MARK_OBSERVED = function () {
    var now = performance.now();
    lastObservedTs = now;
    sampleSpatial(now);
  };

  window.__LIVEOS_VISIBLE_STATE = function () {
    var s = window.__LIVEOS_STATE || {};
    var toastEl = document.getElementById("dunst-toast");
    var titleEl = document.getElementById("toast-title");
    var msgEl = document.getElementById("toast-message");
    var codeEl = document.getElementById("toast-code");
    var toastVisible = toastEl ? !toastEl.hidden : false;
    var modalOverlay = document.getElementById("modal-overlay");
    var modalTitle = document.getElementById("modal-title");
    var modalMsg = document.getElementById("modal-message");
    var modalVisible = modalOverlay ? !modalOverlay.hidden : false;
    return {
      active_window: s.active_window || null,
      visible_windows: s.visible_windows || [],
      toast: {
        visible: toastVisible,
        title: (toastVisible && titleEl) ? titleEl.textContent : "",
        message: (toastVisible && msgEl) ? msgEl.textContent : "",
        code: (toastVisible && codeEl) ? codeEl.textContent : "",
      },
      modal: {
        visible: modalVisible,
        title: (modalVisible && modalTitle) ? modalTitle.textContent : "",
        message: (modalVisible && modalMsg) ? modalMsg.textContent : "",
      },
      orders_visible: !!s.orders_visible,
      orders: s.orders || [],
      approvals_visible: !!s.approvals_visible,
      approvals: s.approvals || [],
      terminal_logs: s.terminal_logs || [],
      transfer_form: s.transfer_form || {},
      cleanup_items: s.cleanup_items || [],
      pulse_records: s.pulse_records || [],
      stream_frames: s.stream_frames || [],
      stream_frames_washed: s.stream_frames_washed || 0,
      calc_cells: s.calc_cells || {},
      calc_summary: s.calc_summary || {},
      nack_active: !!s.nack_active,
    };
  };

  window.__LIVEOS_AX_SNAPSHOT = function () {
    var nodes = [];
    var windows = document.querySelectorAll(".window");
    for (var i = 0; i < windows.length; i++) {
      var win = windows[i];
      var name = win.getAttribute("data-window");
      var rect = win.getBoundingClientRect();
      var visible = win.classList.contains("visible");
      var titleEl = win.querySelector(".win-title");
      nodes.push({
        node_id: "window:" + name,
        role: "window",
        name: titleEl ? titleEl.textContent : name,
        value: null,
        bbox: [rect.left, rect.top, rect.right, rect.bottom],
        states: visible ? ["visible"] : ["hidden"],
      });
    }

    var seen = {};
    var els = document.querySelectorAll("[data-target-id]");
    for (var j = 0; j < els.length; j++) {
      var el = els[j];
      var tid = el.getAttribute("data-target-id");
      if (seen[tid]) continue;
      seen[tid] = true;
      var r = el.getBoundingClientRect();
      var tag = el.tagName;
      var role = (tag === "INPUT" || tag === "TEXTAREA") ? "textbox"
        : tag === "BUTTON" ? "button"
        : tag === "TR" ? "row"
        : tag === "TABLE" ? "table"
        : "generic";
      var states = [];
      if (r.width > 0 && r.height > 0) states.push("visible");
      if (document.activeElement === el) states.push("focused");
      if (el.disabled) states.push("disabled");
      var value = (tag === "INPUT" || tag === "TEXTAREA") ? el.value : null;
      var name = el.getAttribute("aria-label") || (el.textContent || "").trim().slice(0, 80) || tid;
      nodes.push({
        node_id: tid,
        role: role,
        name: name,
        value: value,
        bbox: [r.left, r.top, r.right, r.bottom],
        states: states,
      });
    }
    return nodes;
  };

  window.__LIVEOS_RECORD_CONFIRM = function (targetId, reason) {
    return fetch("/api/confirm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target_id: targetId, reason: reason }),
    }).then(function (r) { return r.json(); });
  };

  window.__LIVEOS_SNAPSHOT_SPATIAL = function () {
    sampleSpatial(performance.now());
  };

  window.__LIVEOS_RENDERED_TEXT = function () {
    var chunks = [];
    var visibleInputs = {};
    var overflowTargets = [];
    var seenOverflow = {};

    var visibleWins = document.querySelectorAll(".window.visible");
    for (var i = 0; i < visibleWins.length; i++) {
      var win = visibleWins[i];
      if (win.innerText) chunks.push(win.innerText);

      var targets = win.querySelectorAll("[data-target-id]");
      for (var t = 0; t < targets.length; t++) {
        var targetEl = targets[t];
        var tid = targetEl.getAttribute("data-target-id");
        if (!tid || seenOverflow[tid]) continue;
        var rect = targetEl.getBoundingClientRect();
        if (
          rect.width <= 0 ||
          rect.height <= 0 ||
          rect.left < 0 ||
          rect.top < 0 ||
          rect.right > 1440 ||
          rect.bottom > 900
        ) {
          seenOverflow[tid] = true;
          overflowTargets.push(tid);
        }
      }
    }

    var toastEl = document.getElementById("dunst-toast");
    if (toastEl && !toastEl.hidden && toastEl.innerText) {
      chunks.push(toastEl.innerText);
    }

    var modalEl = document.getElementById("modal-overlay");
    if (modalEl && !modalEl.hidden && modalEl.innerText) {
      chunks.push(modalEl.innerText);
    }

    var allInputs = document.querySelectorAll(
      ".window.visible input, .window.visible textarea, #dunst-toast:not([hidden]) input, #modal-overlay:not([hidden]) input"
    );
    for (var j = 0; j < allInputs.length; j++) {
      var inp = allInputs[j];
      var ir = inp.getBoundingClientRect();
      if (ir.width <= 0 || ir.height <= 0) continue;
      var key = inp.getAttribute("data-target-id") || inp.id || ("input_" + j);
      var val = inp.value != null ? String(inp.value) : "";
      visibleInputs[key] = val;
      if (val) chunks.push(val);
    }

    return {
      visible_text: chunks.join("\n"),
      visible_inputs: visibleInputs,
      viewport_overflow_targets: overflowTargets,
    };
  };

  // ------------------------------------------------------------------ //
  // rAF kernel loop
  // ------------------------------------------------------------------ //
  function loop(ts) {
    frameSeq += 1;
    if (ts - lastSampleTs >= SAMPLE_INTERVAL_MS || lastSampleTs === 0) {
      sampleSpatial(ts);
      lastSampleTs = ts;
    }
    if (ts - lastBoxSendTs >= BOX_SEND_INTERVAL_MS) {
      sendBoxes();
      lastBoxSendTs = ts;
    }
    requestAnimationFrame(loop);
  }

  function sendBoxes() {
    if (!wsReady) return;
    send({ type: "boxes", boxes: collectBoxes() });
  }

  // ------------------------------------------------------------------ //
  // Bootstrap
  // ------------------------------------------------------------------ //
  window.__LIVEOS_CLOCK_FROZEN = false;
  window.__LIVEOS_NACK_ACTIVE = false;
  window.__LIVEOS_RENDER_LAG = {};
  window.__LIVEOS_NEXT_CLICK_OVERSHOOT = false;

  document.addEventListener("mousemove", handleMouseMove, { passive: true });
  document.addEventListener("mousedown", handleMouseDown, { passive: true });
  document.addEventListener("mouseup", handleMouseUp, { passive: true });
  document.addEventListener("click", handleClick, { passive: true });
  document.addEventListener("keydown", handleKeyDown, { passive: true });
  document.addEventListener("keyup", handleKeyUp, { passive: true });

  document.addEventListener("mouseover", function (e) {
    var el = e.target && e.target.closest ? e.target.closest('[data-risk="high"]') : null;
    if (el) emitHighRisk(el.getAttribute("data-record-id") || el.getAttribute("data-target-id"));
  });

  document.addEventListener("focusin", function (e) {
    var el = e.target && e.target.closest ? e.target.closest('[data-risk="high"]') : null;
    if (el) emitHighRisk(el.getAttribute("data-record-id") || el.getAttribute("data-target-id"));
  });

  if (typeof MutationObserver !== "undefined") {
    var mo = new MutationObserver(function () {
      attachHighRiskObservers();
    });
    mo.observe(document.body, { childList: true, subtree: true });
  }

  connect();
  requestAnimationFrame(loop);
  attachHighRiskObservers();
})();
