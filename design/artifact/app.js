(() => {
  const STATES = {
    green: { row3: "done" },
    attention: { row3: "attention" },
    waiting: { row3: "waiting" },
    error: { row3: "error" },
    offline: { row3: "waiting" },
  };
  const ROW3 = {
    waiting: { title: "Waiting for your approval", detail: "Bash  ·  git push origin main", action: "Review" },
    error: { title: "Tool failed · exit code 1", detail: "Bash  ·  npm run build", action: "Details" },
    attention: { title: "Finished · awaiting your review", detail: "Turn complete  ·  4 files changed", action: "Mark seen" },
    done: { title: "Finished · reviewed", detail: "Turn complete  ·  4 files changed", action: "" },
  };
  const SUMMARY = {
    3: {
      green: "2 running · 1 idle", attention: "2 running · 1 done", waiting: "2 running · 1 waiting",
      error: "2 running · 1 error", offline: "bridge offline",
    },
    10: {
      green: "7 running · 3 done", attention: "7 running · 2 done · 1 new", waiting: "7 running · 1 waiting · 2 done",
      error: "7 running · 1 error · 2 done", offline: "10 tracked · bridge offline",
    },
  };
  const NS = { compact: 0.86, regular: 1, large: 1.16 };
  const MIN_SCALE = 0.72, MAX_SCALE = 1.36;

  const LOGO_PATHS = {
    claude: "m4.7144 15.9555 4.7174-2.6471.079-.2307-.079-.1275h-.2307l-.7893-.0486-2.6956-.0729-2.3375-.0971-2.2646-.1214-.5707-.1215-.5343-.7042.0546-.3522.4797-.3218.686.0608 1.5179.1032 2.2767.1578 1.6514.0972 2.4468.255h.3886l.0546-.1579-.1336-.0971-.1032-.0972L6.973 9.8356l-2.55-1.6879-1.3356-.9714-.7225-.4918-.3643-.4614-.1578-1.0078.6557-.7225.8803.0607.2246.0607.8925.686 1.9064 1.4754 2.4893 1.8336.3643.3035.1457-.1032.0182-.0728-.164-.2733-1.3539-2.4467-1.445-2.4893-.6435-1.032-.17-.6194c-.0607-.255-.1032-.4674-.1032-.7285L6.287.1335 6.6997 0l.9957.1336.419.3642.6192 1.4147 1.0018 2.2282 1.5543 3.0296.4553.8985.2429.8318.091.255h.1579v-.1457l.1275-1.706.2368-2.0947.2307-2.6957.0789-.7589.3764-.9107.7468-.4918.5828.2793.4797.686-.0668.4433-.2853 1.8517-.5586 2.9021-.3643 1.9429h.2125l.2429-.2429.9835-1.3053 1.6514-2.0643.7286-.8196.85-.9046.5464-.4311h1.0321l.759 1.1293-.34 1.1657-1.0625 1.3478-.8804 1.1414-1.2628 1.7-.7893 1.36.0729.1093.1882-.0183 2.8535-.607 1.5421-.2794 1.8396-.3157.8318.3886.091.3946-.3278.8075-1.967.4857-2.3072.4614-3.4364.8136-.0425.0304.0486.0607 1.5482.1457.6618.0364h1.621l3.0175.2247.7892.522.4736.6376-.079.4857-1.2142.6193-1.6393-.3886-3.825-.9107-1.3113-.3279h-.1822v.1093l1.0929 1.0686 2.0035 1.8092 2.5075 2.3314.1275.5768-.3218.4554-.34-.0486-2.2039-1.6575-.85-.7468-1.9246-1.621h-.1275v.17l.4432.6496 2.3436 3.5214.1214 1.0807-.17.3521-.6071.2125-.6679-.1214-1.3721-1.9246L14.38 17.959l-1.1414-1.9428-.1397.079-.674 7.2552-.3156.3703-.7286.2793-.6071-.4614-.3218-.7468.3218-1.4753.3886-1.9246.3157-1.53.2853-1.9004.17-.6314-.0121-.0425-.1397.0182-1.4328 1.9672-2.1796 2.9446-1.7243 1.8456-.4128.164-.7164-.3704.0667-.6618.4008-.5889 2.386-3.0357 1.4389-1.882.929-1.0868-.0062-.1579h-.0546l-6.3385 4.1164-1.1293.1457-.4857-.4554.0608-.7467.2307-.2429 1.9064-1.3114Z",
    opencode: "M22 24H2V0h20zM17 4.8H7v14.4h10z",
  };
  const LOGOS = {
    claude: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${LOGO_PATHS.claude}"/></svg>`,
    opencode: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${LOGO_PATHS.opencode}"/></svg>`,
  };

  const EXTRA_SESSIONS = [
    { source: "claude", session: "docs-site", model: "deepseek-v4.1", prompt: "Rewrite the install guide for Termux", state: "green", word: "Thinking", detail: "Reading SETUP.md and the install steps…", sub: "2 subagents", elapsed: "2m 10s" },
    { source: "claude", session: "api-tests", model: "deepseek-v4.1", prompt: "Add retry tests for the bridge", state: "green", word: "Running tool", tool: "Bash", detail: "pytest tools/test_bridge.py", sub: "1 subagent", elapsed: "48s" },
    { source: "opencode", session: "keyring audit", model: "glm-5.3", prompt: "Check keyring entries for Monid", state: "done", word: "Finished", detail: "No missing entries · 4m ago", sub: "", elapsed: "" },
    { source: "claude", session: "render-check", model: "deepseek-v4.1", prompt: "Compare camera frames against reference", state: "green", word: "Thinking", detail: "Measuring edge drift on frame 42…", sub: "3 subagents", elapsed: "3m 04s" },
    { source: "claude", session: "subtitle-sync", model: "deepseek-v4.1", prompt: "Align captions to the voice track", state: "green", word: "Running tool", tool: "Read", detail: "docs/captions/ep01.srt", sub: "1 subagent", elapsed: "26s" },
    { source: "claude", session: "export-pack", model: "deepseek-v4.1", prompt: "Package the build for review", state: "green", word: "Thinking", detail: "Checking the export manifest…", sub: "", elapsed: "1m 18s" },
    { source: "opencode", session: "memory-index", model: "glm-5.3", prompt: "Refresh the project memory index", state: "done", word: "Finished", detail: "Turn complete · 12m ago", sub: "", elapsed: "" },
  ];

  // Stage units: 1200 × 857 CSS px inside the device frame.
  const U = 0.79734;
  const SW = 1200, SH = 857;
  const SNAP = 78;

  const device = document.getElementById("device");
  const stage = document.getElementById("stage");
  const surface = document.getElementById("surface");
  const surfaceHead = document.getElementById("surfaceHead");
  const panelBody = document.getElementById("panelBody");
  const rowsScroll = document.getElementById("rowsScroll");
  const rowsEl = document.getElementById("rows");
  const emptyEl = document.getElementById("emptyState");
  const row1 = document.getElementById("row1");
  const row2 = document.getElementById("row2");
  const row3 = document.getElementById("row3");
  const countEl = document.getElementById("count");
  const subEl = document.getElementById("sub");
  const signalEl = document.getElementById("signal");
  const stateTitle = document.getElementById("stateTitle");
  const stateDetail = document.getElementById("stateDetail");
  const actionBtn = document.getElementById("actionBtn");
  const toggleBtn = document.getElementById("toggleBtn");
  const replayBtn = document.getElementById("replayBtn");
  const sizeReadout = document.getElementById("sizeReadout");
  const chips = Array.from(document.querySelectorAll(".chip"));
  const sizeBtns = Array.from(document.querySelectorAll(".segmented button[data-size]"));
  const loadBtns = Array.from(document.querySelectorAll(".segmented button[data-load]"));

  let state = "waiting";
  let load = 3;
  let expanded = true;
  let edge = "top";
  let scaleVal = 1;
  let pos = { x: SW / 2, y: 0 };
  let drag = null;
  let pinch = null;
  let suppressTap = false;
  let animTimer = 0;
  let replayTimer = 0;
  const activePointers = new Map();

  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

  function applyLogos(root = document) {
    root.querySelectorAll(".src-logo[data-logo]").forEach((el) => {
      el.innerHTML = LOGOS[el.dataset.logo] || "";
    });
  }

  function setPos(x, y) {
    surface.style.left = `${x}px`;
    surface.style.top = `${y}px`;
  }

  function applyPosition() {
    const k = scaleVal;
    if (expanded) {
      if (edge === "top") setPos(SW / 2, 0);
      else if (edge === "bottom") setPos(SW / 2, SH);
      else if (edge === "left") setPos(0, SH / 2);
      else if (edge === "right") setPos(SW, SH / 2);
      else {
        const w = 900 * U * k, h = 640 * U * k;
        const cx = clamp(pos.x, w / 2 + 6, SW - w / 2 - 6);
        const cy = clamp(pos.y, h / 2 + 6, SH - h / 2 - 6);
        pos.x = cx; pos.y = cy;
        setPos(cx, cy);
      }
    } else if (edge === "top") setPos(pos.x, 0);
    else if (edge === "bottom") setPos(pos.x, SH);
    else if (edge === "left") setPos(0, pos.y);
    else if (edge === "right") setPos(SW, pos.y);
    else setPos(pos.x, pos.y);
  }

  function setEdge(next) {
    edge = next;
    surface.dataset.edge = next;
    applyPosition();
  }

  function renderSignal(next) {
    signalEl.className = "signal";
    signalEl.innerHTML = "";
    if (next === "green") {
      for (let i = 0; i < 4; i += 1) signalEl.appendChild(document.createElement("i"));
    } else if (next === "waiting") {
      signalEl.classList.add("paused");
      signalEl.appendChild(document.createElement("i"));
      signalEl.appendChild(document.createElement("i"));
    } else if (next === "attention" || next === "error") {
      const bang = document.createElement("span");
      bang.className = "bang";
      bang.textContent = "!";
      signalEl.appendChild(bang);
    } else {
      const dash = document.createElement("span");
      dash.className = "dash";
      signalEl.appendChild(dash);
    }
  }

  function renderRow3(mode) {
    row3.dataset.mode = mode;
    const copy = ROW3[mode] || ROW3.waiting;
    stateTitle.textContent = copy.title;
    stateDetail.textContent = copy.detail;
    actionBtn.textContent = copy.action;
    actionBtn.hidden = !copy.action;
  }

  function applyStateVisuals() {
    const effective = load === 0 ? "green" : state;
    countEl.textContent = String(load);
    subEl.textContent = load === 0 ? "no agents running" : SUMMARY[load][state];
    renderSignal(effective);
    renderRow3(load === 0 ? "done" : STATES[state].row3);
    surface.dataset.state = effective;
    stage.dataset.state = effective;
    surface.classList.toggle("many", load === 10);
    chips.forEach((chip) => {
      const active = chip.dataset.state === effective;
      chip.classList.toggle("is-active", active);
      chip.setAttribute("aria-pressed", String(active));
    });
    requestAnimationFrame(updateScrollFade);
  }

  function setState(next) {
    if (!STATES[next]) return;
    state = next;
    applyStateVisuals();
  }

  function updateLoadButtons() {
    loadBtns.forEach((btn) => {
      const active = Number(btn.dataset.load) === load;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
  }

  function compactRowHtml(s) {
    const logo = s.source === "claude" ? "claude" : "opencode";
    const title = s.source === "claude" ? "Claude Code" : "OpenCode";
    const running = s.state === "green";
    const status = running
      ? `<span class="pulse ok" aria-hidden="true"><i></i><i></i><i></i></span><b class="ok">${s.word}</b>${s.tool ? `<code class="tool">${s.tool}</code>` : ""}<span class="detail">${s.detail}</span>`
      : `<b class="ok">${s.word}</b><span class="detail">${s.detail}</span>`;
    const subline = s.sub
      ? `<div class="subline s1"><span class="tree">└─</span><span class="detail">${s.sub}</span><span class="elapsed">${s.elapsed}</span></div>`
      : "";
    return `<article class="row row-compact${s.sub ? "" : " no-sub"}" data-extra="1">
      <span class="node ${running ? "ok" : "done"}" aria-hidden="true"></span>
      <span class="src-logo ${logo}" data-logo="${logo}" aria-hidden="true"></span>
      <div class="row-head"><span class="title">${title}</span><span class="session">${s.session}</span><span class="model">${s.model}</span></div>
      <p class="prompt">${s.prompt}</p>
      <p class="status">${status}</p>
      ${subline}
    </article>`;
  }

  function renderSessions() {
    rowsEl.querySelectorAll("[data-extra]").forEach((el) => el.remove());
    rowsEl.classList.toggle("is-empty", load === 0);
    rowsEl.classList.toggle("is-dense", load === 10);
    emptyEl.hidden = load !== 0;
    if (load === 0) return;
    if (load === 3) {
      const order = [row1, row2, row3];
      order.forEach((row, i) => { row.style.setProperty("--i", String(i)); rowsEl.appendChild(row); });
    } else {
      const wrap = document.createElement("div");
      wrap.innerHTML = EXTRA_SESSIONS.map(compactRowHtml).join("");
      const extras = Array.from(wrap.children);
      const order = [row3, row1, row2, ...extras];
      order.forEach((row, i) => { row.style.setProperty("--i", String(Math.min(i, 5))); rowsEl.appendChild(row); });
    }
    applyLogos(rowsEl);
    rowsScroll.scrollTop = 0;
    requestAnimationFrame(updateScrollFade);
  }

  function setLoad(next) {
    load = next;
    updateLoadButtons();
    if (load === 0) state = "green";
    renderSessions();
    applyStateVisuals();
    applyPosition();
  }

  function setScale(value, live = false) {
    scaleVal = clamp(value, MIN_SCALE, MAX_SCALE);
    stage.style.setProperty("--ns", scaleVal.toFixed(3));
    const pct = Math.round(scaleVal * 100);
    sizeReadout.textContent = `${pct}%`;
    const match = Object.keys(NS).find((key) => Math.abs(NS[key] - scaleVal) < 0.012);
    sizeReadout.classList.toggle("is-custom", !match);
    sizeBtns.forEach((btn) => {
      const active = btn.dataset.size === match;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
    if (!live) applyPosition();
  }

  function updateScrollFade() {
    if (!rowsScroll) return;
    const max = rowsScroll.scrollHeight - rowsScroll.clientHeight;
    const top = rowsScroll.scrollTop;
    rowsScroll.style.setProperty("--fade-top", top > 2 ? "26px" : "0px");
    rowsScroll.style.setProperty("--fade-bottom", max - top > 2 ? "32px" : "0px");
  }

  function setExpanded(next) {
    if (expanded === next) { applyPosition(); return; }
    expanded = next;
    surface.classList.toggle("expanded", expanded);
    surfaceHead.setAttribute("aria-expanded", String(expanded));
    toggleBtn.textContent = expanded ? "Collapse" : "Expand";
    panelBody.setAttribute("aria-hidden", String(!expanded));
    clearTimeout(animTimer);
    surface.classList.remove("is-opening", "is-closing");
    void surface.offsetWidth;
    surface.classList.add(expanded ? "is-opening" : "is-closing");
    animTimer = window.setTimeout(() => surface.classList.remove("is-opening", "is-closing"), expanded ? 780 : 460);
    if (!expanded) rowsScroll.scrollTop = 0;
    applyPosition();
    requestAnimationFrame(updateScrollFade);
    window.setTimeout(updateScrollFade, 80);
    window.setTimeout(updateScrollFade, 380);
  }

  function acknowledge() {
    if (state === "waiting" || state === "attention" || state === "error") setState("green");
  }

  chips.forEach((chip) => chip.addEventListener("click", () => {
    const next = chip.dataset.state;
    if (load === 0 && next !== "green") {
      state = next;
      setLoad(3);
    } else {
      setState(next);
    }
  }));
  sizeBtns.forEach((btn) => btn.addEventListener("click", () => setScale(NS[btn.dataset.size])));
  loadBtns.forEach((btn) => btn.addEventListener("click", () => setLoad(Number(btn.dataset.load))));
  toggleBtn.addEventListener("click", () => setExpanded(!expanded));
  replayBtn.addEventListener("click", () => {
    clearTimeout(replayTimer);
    if (expanded) {
      setExpanded(false);
      replayTimer = window.setTimeout(() => setExpanded(true), 380);
    } else {
      setExpanded(true);
    }
  });
  actionBtn.addEventListener("click", acknowledge);
  rowsScroll.addEventListener("scroll", updateScrollFade, { passive: true });

  // ── Drag + pinch on the collapsed notch ─────────────────────────
  function stageScale() {
    return stage.getBoundingClientRect().width / SW;
  }

  function currentCenter() {
    const k = scaleVal;
    const vw = 74 * U * k, vh = 320 * U * k;
    if (edge === "top") return { cx: pos.x, cy: (74 * U * k) / 2 };
    if (edge === "bottom") return { cx: pos.x, cy: SH - (74 * U * k) / 2 };
    if (edge === "left") return { cx: vw / 2, cy: pos.y };
    if (edge === "right") return { cx: SW - vw / 2, cy: pos.y };
    return { cx: pos.x, cy: pos.y };
  }

  function nearestEdge(cx, cy) {
    const k = scaleVal;
    const w = 320 * U * k, h = 74 * U * k;
    const d = { top: cy - h / 2, bottom: SH - (cy + h / 2), left: cx - w / 2, right: SW - (cx + w / 2) };
    let best = null, bestD = Infinity;
    for (const name of ["top", "bottom", "left", "right"]) {
      if (d[name] <= SNAP && d[name] < bestD) { best = name; bestD = d[name]; }
    }
    return best;
  }

  function pointerDistance() {
    const pts = Array.from(activePointers.values());
    if (pts.length < 2) return 0;
    return Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
  }

  function startPinch() {
    drag = null;
    surface.classList.remove("dragging");
    stage.dataset.snap = "";
    const d0 = pointerDistance();
    if (d0 > 0) pinch = { d0, ns0: scaleVal };
  }

  function onPointerDown(ev) {
    if (ev.button !== undefined && ev.button !== 0) return;
    activePointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
    if (!expanded) {
      try { surfaceHead.setPointerCapture(ev.pointerId); } catch (_) { /* ignore */ }
    }
    if (!expanded && activePointers.size === 2) { startPinch(); return; }
    if (activePointers.size > 2) return;
    const c = expanded ? { cx: 0, cy: 0 } : currentCenter();
    drag = {
      id: ev.pointerId, sx: ev.clientX, sy: ev.clientY, scale: stageScale(),
      cx: c.cx, cy: c.cy, moved: false, wasExpanded: expanded,
    };
  }

  function onPointerMove(ev) {
    if (activePointers.has(ev.pointerId)) activePointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
    if (pinch) {
      const d = pointerDistance();
      if (d > 0) setScale(pinch.ns0 * (d / pinch.d0), true);
      return;
    }
    if (!drag || drag.id !== ev.pointerId || drag.wasExpanded) return;
    const dx = (ev.clientX - drag.sx) / drag.scale;
    const dy = (ev.clientY - drag.sy) / drag.scale;
    if (!drag.moved && Math.hypot(dx, dy) > 4) {
      drag.moved = true;
      surface.classList.add("dragging");
      edge = "floating";
      surface.dataset.edge = "floating";
    }
    if (!drag.moved) return;
    const k = scaleVal;
    const w = 320 * U * k, h = 74 * U * k;
    const cx = clamp(drag.cx + dx, w / 2, SW - w / 2);
    const cy = clamp(drag.cy + dy, h / 2, SH - h / 2);
    pos.x = cx; pos.y = cy;
    setPos(cx, cy);
    stage.dataset.snap = nearestEdge(cx, cy) || "";
  }

  function onPointerUp(ev) {
    const had = activePointers.delete(ev.pointerId);
    try { surfaceHead.releasePointerCapture(ev.pointerId); } catch (_) { /* ignore */ }
    if (pinch) {
      if (activePointers.size < 2) {
        pinch = null;
        suppressTap = true;
        window.setTimeout(() => { suppressTap = false; }, 280);
        applyPosition();
        requestAnimationFrame(updateScrollFade);
      }
      return;
    }
    if (!had || !drag || drag.id !== ev.pointerId) return;
    const d = drag;
    drag = null;
    stage.dataset.snap = "";
    if (suppressTap) return;
    if (d.wasExpanded) {
      if (!d.moved) setExpanded(false);
      return;
    }
    if (!d.moved) { setExpanded(true); return; }
    surface.classList.remove("dragging");
    const near = nearestEdge(pos.x, pos.y);
    if (near) {
      edge = near;
      if (near === "top" || near === "bottom") pos.x = clamp(pos.x, 90, SW - 90);
      else pos.y = clamp(pos.y, 90, SH - 90);
      surface.dataset.edge = edge;
      applyPosition();
    }
  }

  function onPointerCancel(ev) {
    activePointers.delete(ev.pointerId);
    if (pinch) {
      pinch = null;
      applyPosition();
      return;
    }
    if (!drag || drag.id !== ev.pointerId) return;
    drag = null;
    stage.dataset.snap = "";
    surface.classList.remove("dragging");
  }

  surfaceHead.addEventListener("pointerdown", onPointerDown);
  surfaceHead.addEventListener("pointermove", onPointerMove);
  window.addEventListener("pointerup", onPointerUp);
  window.addEventListener("pointercancel", onPointerCancel);
  // keyboard activation only; pointer activation is handled on pointerup
  surfaceHead.addEventListener("click", (ev) => { if (ev.detail === 0) setExpanded(!expanded); });
  // trackpad pinch / ctrl+wheel resize
  surfaceHead.addEventListener("wheel", (ev) => {
    if (!ev.ctrlKey || expanded) return;
    ev.preventDefault();
    setScale(scaleVal * Math.exp(-ev.deltaY * 0.002));
  }, { passive: false });

  // Clicking the screen outside the slab collapses it.
  stage.addEventListener("click", (ev) => {
    if (expanded && !surface.contains(ev.target)) setExpanded(false);
  });

  function fit() {
    stage.style.transform = `scale(${device.clientWidth / SW})`;
  }
  if ("ResizeObserver" in window) new ResizeObserver(fit).observe(device);
  window.addEventListener("resize", fit);
  fit();

  applyLogos();
  updateLoadButtons();
  renderSessions();
  applyStateVisuals();
  setScale(1);
  setEdge("top");
})();
