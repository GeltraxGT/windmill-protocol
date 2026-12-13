"use strict";
/* Windmill Protocol demo — in-browser simulation in miniature.
   Mirrors CONTRACT.md rules; bench numbers are authoritative. */
(function () {
  var CUT_IN = 3.0, RATED_WIND = 11.0, RATED_RATE = 3.0, STORM_WIND = 16.0;
  var STORE_CAP = 240, DEMAND = 2.2, FIXED = 0.05, GRID_PRICE = 1.0;
  var POLICIES = ["windmill", "hybrid", "grid"];

  // Deterministic RNG (mulberry32) so scenarios repeat per reset.
  function rng(seed) {
    var a = seed >>> 0;
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function windAt(scenario, tick, rand) {
    var w;
    if (scenario === "steady") w = 9 + (rand() - 0.5) * 1.2;
    else if (scenario === "variable") w = 9 + 4 * Math.sin(tick / 28) + (rand() - 0.5) * 3;
    else if (scenario === "calm") w = (Math.floor(tick / 60) % 2 === 0) ? 10 + (rand() - 0.5) * 2 : 1.2 + rand() * 1.5;
    else if (scenario === "stormy") { w = 12 + (rand() - 0.5) * 3; if (rand() < 0.16) w = 17 + rand() * 5; }
    else /* seasonal */ w = 8 + 6.5 * Math.sin(tick / 140) + (rand() - 0.5) * 1.6;
    return Math.max(0, w);
  }

  function windPower(w) {
    if (w < CUT_IN) return 0;
    if (w > STORM_WIND) return 0.5 * RATED_RATE; // reefed cap
    if (w >= RATED_WIND) return RATED_RATE;
    var f = (w - CUT_IN) / (RATED_WIND - CUT_IN);
    return RATED_RATE * f * f;
  }

  function makeSim(policy) {
    return { policy: policy, queue: [], progress: 0, store: 0, completed: 0,
      flour: 0, stockouts: 0, shortfall: 0, reefed: 0, gridUnits: 0,
      cost: 0, idle: 0, wasted: 0, rate: 0, reefing: false };
  }

  var state;
  function reset(scenario) {
    state = { scenario: scenario, tick: 0, wind: 0, angle: 0, paused: false,
      speed: 1, active: state ? state.active : "windmill",
      rand: rng(42), jobRand: rng(1234), nextId: 1, sims: {} };
    POLICIES.forEach(function (p) { state.sims[p] = makeSim(p); });
  }

  function step() {
    var wind = windAt(state.scenario, state.tick, state.rand);
    state.wind = wind;
    // Job arrivals: mean ~0.35/tick, sizes 4..12 (shared by all policies).
    var arrivals = [];
    if (state.jobRand() < 0.35) arrivals.push(4 + state.jobRand() * 8);

    POLICIES.forEach(function (p) {
      var s = state.sims[p];
      arrivals.forEach(function (size) { s.queue.push({ id: state.nextId, size: size }); });
      var reefing = wind > STORM_WIND && p !== "grid";
      s.reefing = reefing;
      if (reefing) s.reefed += 1;
      var rate = 0, gridRate = 0;
      if (p === "grid") { rate = RATED_RATE; gridRate = rate; }
      else {
        rate = windPower(wind);
        if (p === "hybrid" && s.queue.length) {
          gridRate = Math.max(0, RATED_RATE - rate);
          rate += gridRate;
        }
      }
      if (p !== "grid") s.cost += FIXED;
      // Grind one sack at a time; pause while store is full.
      var used = 0;
      if (s.queue.length && s.store < STORE_CAP && rate > 0) {
        used = Math.min(rate, STORE_CAP - s.store);
        var remaining = used;
        while (remaining > 0 && s.queue.length) {
          var job = s.queue[0];
          var need = job.size - s.progress;
          var take = Math.min(need, remaining);
          s.progress += take; remaining -= take;
          if (s.progress >= job.size - 1e-9) {
            s.queue.shift(); s.progress = 0; s.completed += 1;
            s.store = Math.min(STORE_CAP, s.store + job.size);
          }
        }
        // Fractional progress toward a sack is not yet flour; only
        // completed sacks enter the store (as in the contract model).
      } else if (s.queue.length && rate === 0) {
        s.idle += 1;
      }
      if (rate > used) s.wasted += rate - used;
      if (gridRate > 0 && used > 0) {
        var gridUsed = gridRate * (used / rate);
        s.gridUnits += gridUsed; s.cost += gridUsed * GRID_PRICE;
      }
      s.rate = used;
      // Demand draws from the store; partial draw + stockout accounting.
      var draw = Math.min(DEMAND, s.store);
      s.store -= draw; s.flour += draw;
      if (draw < DEMAND - 1e-9) { s.stockouts += 1; s.shortfall += DEMAND - draw; }
    });
    if (arrivals.length) state.nextId += 1;
    state.tick += 1;
  }

  // ---- Rendering ----
  var $ = function (id) { return document.getElementById(id); };
  var canvas, ctx, reducedMotion = false;

  function statusText() {
    var s = state.sims[state.active], w = state.wind;
    if (state.active === "grid") return ["Grid-powered", "Wind ignored; millstones run at rated rate " + RATED_RATE.toFixed(1) + " units/tick."];
    if (w > STORM_WIND) return ["Storm — reefed", "Wind " + w.toFixed(1) + " above storm threshold " + STORM_WIND + "; sails reefed, grinding capped at " + (0.5 * RATED_RATE).toFixed(1) + " units/tick and still turning."];
    if (w < CUT_IN) return ["Calm — idle", "Wind " + w.toFixed(1) + " below cut-in " + CUT_IN + "; sails still, no grinding" + (state.active === "hybrid" ? " (grid top-up carries the queue)." : ".")];
    if (s.store >= STORE_CAP) return ["Store full — grinding paused", "Flour store at capacity; extra wind is spilled and counted as wasted."];
    if (!s.queue.length) return ["Wind blowing, queue empty", "Wind " + w.toFixed(1) + "; no grain waiting, so harvested capacity is wasted."];
    return ["Grinding", "Wind " + w.toFixed(1) + "; grinding at " + s.rate.toFixed(2) + " units/tick under the " + state.active + " policy."];
  }

  function draw() {
    var s = state.sims[state.active];
    var W = canvas.width, H = canvas.height;
    ctx.clearRect(0, 0, W, H);
    var dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    var ink = dark ? "#f2e8d5" : "#2b2118", accent = dark ? "#e0a458" : "#8a5a2b";
    // Ground + tower
    ctx.strokeStyle = ink; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(20, H - 30); ctx.lineTo(W - 20, H - 30); ctx.stroke();
    var cx = W / 2, hubY = 150;
    ctx.beginPath();
    ctx.moveTo(cx - 42, H - 30); ctx.lineTo(cx - 20, hubY + 30);
    ctx.lineTo(cx + 20, hubY + 30); ctx.lineTo(cx + 42, H - 30); ctx.closePath();
    ctx.stroke();
    ctx.beginPath(); ctx.moveTo(cx - 14, H - 30); ctx.lineTo(cx - 14, H - 78);
    ctx.lineTo(cx + 14, H - 78); ctx.lineTo(cx + 14, H - 30); ctx.stroke();
    // Sails: length shrinks when reefed; rotation speed follows wind.
    var reefed = s.reefing && state.active !== "grid";
    var sailLen = reefed ? 62 : 108, sailW = reefed ? 14 : 26;
    ctx.save(); ctx.translate(cx, hubY); ctx.rotate(state.angle);
    for (var i = 0; i < 4; i++) {
      ctx.save(); ctx.rotate(i * Math.PI / 2);
      ctx.strokeStyle = ink; ctx.lineWidth = 3;
      ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(0, -sailLen - 14); ctx.stroke();
      ctx.fillStyle = accent; ctx.globalAlpha = reefed ? 0.45 : 0.85;
      ctx.fillRect(3, -sailLen - 12, sailW, sailLen);
      ctx.globalAlpha = 1; ctx.restore();
    }
    ctx.restore();
    ctx.fillStyle = ink; ctx.beginPath(); ctx.arc(cx, hubY, 7, 0, Math.PI * 2); ctx.fill();
    // Grain sacks waiting (up to 12 drawn; count in words beside it)
    var n = Math.min(s.queue.length, 12);
    ctx.font = "14px system-ui, sans-serif"; ctx.fillStyle = ink;
    for (var j = 0; j < n; j++) {
      var x = 28 + (j % 6) * 26, y = H - 52 - Math.floor(j / 6) * 26;
      ctx.strokeStyle = accent; ctx.strokeRect(x, y, 20, 22);
      ctx.beginPath(); ctx.moveTo(x, y + 6); ctx.lineTo(x + 20, y + 6); ctx.stroke();
    }
    ctx.fillText("grain queue: " + s.queue.length, 28, H - 108);
    ctx.fillText("wind: " + state.wind.toFixed(1) + (reefed ? " (reefed)" : ""), W - 150, 28);
  }

  function render() {
    var s = state.sims[state.active];
    draw();
    var st = statusText();
    $("status").textContent = "Status: " + st[0] + " · tick " + state.tick;
    $("detail").textContent = st[1];
    var pct = Math.round(100 * s.store / STORE_CAP);
    $("storefill").style.width = pct + "%";
    $("storebar").setAttribute("aria-valuenow", String(Math.round(s.store)));
    $("storelabel").textContent = s.store.toFixed(1) + " / " + STORE_CAP + " units (" + pct + "% full)" +
      (s.store >= STORE_CAP ? " — full, grinding paused" : "");
    $("queue").textContent = s.queue.length + (s.queue.length === 1 ? " sack" : " sacks") +
      " waiting" + (s.queue.length ? "; current sack " + Math.round(100 * s.progress / s.queue[0].size) + "% ground" : "");
    var html = "";
    POLICIES.forEach(function (p) {
      var x = state.sims[p];
      html += "<tr" + (p === state.active ? ' class="active"' : "") + "><td>" + p +
        (p === state.active ? " (shown)" : "") + "</td><td>" + x.completed +
        "</td><td>" + x.flour.toFixed(1) + "</td><td>" + x.stockouts +
        "</td><td>" + x.reefed + "</td><td>" + x.gridUnits.toFixed(1) +
        "</td><td>" + x.cost.toFixed(2) + "</td></tr>";
    });
    $("counters").innerHTML = html;
  }

  function setPolicy(p) {
    state.active = p;
    document.querySelectorAll("[data-policy]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.policy === p));
    });
    render();
  }
  function setPaused(v) {
    state.paused = v;
    $("pause").textContent = v ? "Resume" : "Pause";
    $("pause").setAttribute("aria-pressed", String(v));
  }

  function init() {
    canvas = $("mill"); ctx = canvas.getContext("2d");
    var mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    reducedMotion = mq.matches;
    $("reduced").checked = reducedMotion;
    if (mq.addEventListener) mq.addEventListener("change", function (e) {
      reducedMotion = e.matches; $("reduced").checked = reducedMotion;
    });
    reset($("scenario").value);
    $("scenario").addEventListener("change", function () { reset(this.value); render(); });
    document.querySelectorAll("[data-policy]").forEach(function (b) {
      b.addEventListener("click", function () { setPolicy(b.dataset.policy); });
    });
    $("pause").addEventListener("click", function () { setPaused(!state.paused); });
    $("reset").addEventListener("click", function () { reset(state.scenario); render(); });
    $("reduced").addEventListener("change", function () { reducedMotion = this.checked; });
    document.addEventListener("keydown", function (e) {
      if (e.target && (e.target.tagName === "SELECT" || e.target.tagName === "INPUT")) return;
      if (e.code === "Space") { e.preventDefault(); setPaused(!state.paused); }
      else if (e.key === "1") setPolicy("windmill");
      else if (e.key === "2") setPolicy("hybrid");
      else if (e.key === "3") setPolicy("grid");
      else if (e.key === "r" || e.key === "R") { reset(state.scenario); render(); }
      else if (e.key === "+" || e.key === "=") state.speed = Math.min(8, state.speed * 2);
      else if (e.key === "-") state.speed = Math.max(0.25, state.speed / 2);
    });
    $("loading").hidden = true;
    $("app").hidden = false;
    render();
    var last = 0, acc = 0;
    function frame(ts) {
      var dt = Math.min(100, ts - last); last = ts;
      if (!state.paused) {
        acc += dt * state.speed;
        while (acc >= 250) { step(); acc -= 250; }
        // Sail rotation follows wind; calm = still, storm-reefed = slower.
        if (!reducedMotion) {
          var s = state.sims[state.active];
          var spin = state.active === "grid" ? 0.9 : Math.min(state.wind, 14) / 14;
          if (s.reefing) spin *= 0.45;
          state.angle += spin * dt * 0.0022;
        }
        render();
      }
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
