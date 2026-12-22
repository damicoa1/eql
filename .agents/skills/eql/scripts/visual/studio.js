const $ = (id) => document.getElementById(id);
const glyphs = {
  save: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  exit: "M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5",
  eye: "M2 12Q12 -4 22 12Q12 28 2 12ZM15 12a3 3 0 1 0-6 0 3 3 0 1 0 6 0",
  play: "M6 4v16l13-8Z",
  pause: "M7 5h3v14H7zM14 5h3v14h-3z",
  back: "M5 5v14M19 5 9 12l10 7Z",
  next: "M19 5v14M5 5l10 7-10 7Z",
  replay: "M4 4v6h6M4 10a8 8 0 1 1 1 7",
  close: "M6 6l12 12M6 18 18 6",
  pass: "M5 12l5 5L20 7",
  fail: "M6 6l12 12M6 18 18 6",
};
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [key, value] of Object.entries({
    viewBox: "0 0 24 24",
    fill: ["play", "pause"].includes(name) ? "currentColor" : "none",
    stroke: "currentColor",
    "stroke-width": "1.75",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": true,
  }))
    svg.setAttribute(key, value);
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", glyphs[name]);
  svg.append(path);
  const i = document.createElement("i");
  i.append(svg);
  return i;
}
document.querySelectorAll("[data-icon]").forEach((i) => i.replaceWith(icon(i.dataset.icon)));
function control(id, name, label, key = "") {
  const button = $(id);
  button.replaceChildren(icon(name));
  button.title = label + key;
  button.setAttribute("aria-label", label);
}
function node(tag, text, klass = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = klass;
  return el;
}
const math = (s) =>
  s
    .replaceAll("^2", "²")
    .replaceAll("^3", "³")
    .replaceAll("-", "−")
    .replace(/abs\((\w+)\)/g, "|$1|")
    .replaceAll("*", "·");
function fmt(n, digits = 7) {
  if (Array.isArray(n)) return n.map((value) => fmt(value, digits)).join(", ");
  if (n == null) return "undefined";
  return String(+n.toPrecision(digits)).replace("-", "−");
}
function input(row) {
  return row.input.map((n, i) => (data.controls[i] || "t") + " = " + fmt(n)).join("   ");
}

let data = SNAPSHOT,
  cursor = 0,
  selected = 0,
  tab = "experiments",
  trajectory = 0,
  view = "phase",
  tableView = "fit";
let busy = false,
  playing = false,
  timer,
  closed = !!SNAPSHOT;
let moving = !matchMedia("(prefers-reduced-motion: reduce)").matches;
const end = () => cursor === data.revision;
const complete = () => end() && data.state === "complete";
const canAdvance = () => !end() || (!closed && data.canStep);
const physics = () => data.instrument === "physics";
const trained = () => Math.min(cursor, data.training.length);
const checked = () => cursor - trained();
const frozen = () => data.model && trained() === data.training.length;

function transport() {
  const replay = !playing && !canAdvance();
  control(
    "play",
    playing ? "pause" : replay ? "replay" : "play",
    playing ? "Pause" : replay ? "Replay" : "Play",
    " (Space)",
  );
  $("back").disabled = busy || cursor <= 1;
  $("next").disabled = busy || !canAdvance();
  $("play").disabled = !playing && (busy || (!cursor && !canAdvance()));
  $("save").disabled = busy || closed || !data.revision;
  $("save").title = data.reveal
    ? "Save all readings and the revealed law"
    : "Save all readings so far";
  $("reveal").hidden = !physics() || (closed && !data.reveal);
  $("reveal").disabled = busy || !complete();
  $("reveal").title = complete() ? "Compare with the hidden law" : "Available after completion";
  $("exit").disabled = busy;
  $("session").textContent = closed
    ? SNAPSHOT
      ? "Offline replay"
      : "Session ended"
    : "Local session";
  $("session").classList.toggle("offline", closed);
  $("save").hidden = $("exit").hidden = closed;
  $("position").textContent = cursor + " / " + data.revision;
  $("subtitle").textContent = [
    complete()
      ? { matched: "All checks passed", falsified: "Prediction failed", unresolved: "Unresolved" }[
          data.outcome
        ]
      : !canAdvance()
        ? SNAPSHOT
          ? "Partial replay"
          : closed
            ? "Session ended"
            : "Step limit reached"
        : busy
          ? "Measuring…"
          : !playing
            ? "Paused"
            : frozen()
              ? "Checking predictions"
              : "Exploring",
    trained() + (trained() === 1 ? " experiment" : " experiments"),
    checked() + (checked() === 1 ? " check" : " checks"),
  ].join("  ·  ");
}

function render() {
  $("experiments").disabled = false;
  $("title").textContent = physics() ? "Blind physics run" : "Recorded data run";
  transport();
  const info = data.rounds[trained() - 1];
  const count = info?.count || 0;
  const result = complete() ? data.outcome : "pending";
  $("status").className = { matched: "pass dot", falsified: "fail" }[result] || "";
  $("status").textContent = complete()
    ? result[0].toUpperCase() + result.slice(1)
    : frozen()
      ? "Frozen"
      : count + (count === 1 ? " fit" : " fits");
  $("lawLabel").textContent = frozen() ? "Inferred law" : "Candidate laws";
  $("law").replaceChildren();
  if (frozen()) {
    $("law").textContent = math(data.equation);
  } else if (info) {
    info.active.slice(0, 3).forEach((m) => $("law").append(node("div", math(m.equation))));
    if (!count) $("law").textContent = "No fit";
  } else $("law").textContent = "…";
  if (info && info.rejectCount && !checked()) {
    for (const m of info.rejected.slice(0, 2)) {
      const line = node("div", "");
      line.append(node("del", math(m.equation)), node("small", "→ " + fmt(m.prediction)));
      $("law").append(line);
    }
  }
  const eliminated = info?.rejectCount ? info.rejectCount + " ruled out by this reading. " : "";
  $("note").textContent = complete()
    ? data.reason
    : eliminated +
      (frozen()
        ? data.predictions.length + " predictions frozen before testing."
        : !info
          ? "Waiting for the first reading."
          : count > 3
            ? "Showing 3 of " + count + " fits."
            : "The next experiment tests these fits.");
  $("metrics").hidden = !(data.tolerance && frozen());
  if (data.tolerance) {
    if (!frozen() && !complete()) {
      $("note").textContent =
        "Seeking the fewest terms that predict each omitted training row within ±" +
        fmt(data.tolerance) +
        ".";
      if (!count) $("law").textContent = "Collecting readings…";
    }
    if (frozen()) {
      $("metrics").replaceChildren();
      for (const [label, value] of [
        ["Training RMSE", data.fit.rmse],
        ["Leave-one-out RMSE", data.fit.loo_rmse],
        ["Max. leave-one-out error", data.fit.loo_max_error],
        ["Withheld RMSE", complete() ? data.test_rmse : "Pending"],
      ]) {
        const row = node("div", "", "row");
        row.append(
          node("span", label),
          node("span", value === "Pending" ? value : fmt(value, 5), "readout"),
        );
        $("metrics").append(row);
      }
    }
  }
  $("experiments").querySelector("b").textContent = trained();
  $("checks").querySelector("b").textContent = frozen() ? data.predictions.length : 0;
  $("checks").disabled = !frozen();
  $("budget").textContent = cursor + " of " + data.budget + " measurements used";
  const caption = availablePaths()
    ? "Reconstructed paths · endpoints verified."
    : physics()
      ? "Model previews use the current fits."
      : "Recorded measurements only.";
  $("caption").textContent =
    (frozen() ? "Frozen predictions  ·  " + data.freeze_hash.slice(0, 12) + "  ·  " : "") + caption;
  const length = frozen() ? data.training.length + data.predictions.length : data.revision;
  const timeline = $("timeline");
  timeline.classList.toggle("dense", length > 20);
  while (timeline.children.length < length) {
    const n = timeline.children.length + 1;
    const button = node("button", "");
    button.title = "Measurement " + n;
    button.setAttribute("aria-label", button.title);
    button.onclick = () => jump(n);
    timeline.append(button);
  }
  [...timeline.children].forEach((button, i) => {
    button.disabled = i >= data.revision;
    button.className = i < cursor ? "past" : "";
    if (i + 1 === cursor) button.setAttribute("aria-current", "step");
    else button.removeAttribute("aria-current");
  });
  evidence();
  graph();
}

function evidence() {
  const tests = tab === "checks";
  for (const id of ["checks", "experiments"]) $(id).setAttribute("aria-pressed", id === tab);
  const rows = tests ? data.predictions : data.training.slice(0, trained());
  const list = $("list"),
    detail = $("detail");
  list.replaceChildren();
  detail.replaceChildren();
  let paths = 0;
  rows.forEach((row, i) => {
    const isPath = row.kind === "trajectory";
    const pathIndex = paths;
    if (isPath) paths++;
    const check = tests && i < checked() ? data.validation[i] : null;
    const button = node("button", "");
    button.setAttribute("aria-pressed", i === selected);
    button.append(
      node("span", String(i + 1).padStart(2, "0"), "index"),
      node("span", isPath ? "Trajectory " + paths : input(row)),
      node(
        "small",
        tests ? (check ? fmt(check.value) : "Pending") : data.output + " = " + fmt(row.value),
      ),
    );
    if (check) {
      const status = node("span", "", check.passed ? "pass" : "fail");
      status.setAttribute("aria-label", check.passed ? "Passed" : "Failed");
      status.append(icon(status.className));
      button.append(status);
    }
    button.onclick = () => {
      pause();
      selected = i;
      if (check && isPath) trajectory = pathIndex;
      evidence();
      graph();
      list.children[i].focus({ preventScroll: true });
    };
    list.append(button);
  });
  const row = rows[selected];
  if (!row) {
    detail.append(node("p", "Waiting for measurements…"));
    return;
  }
  const active = list.children[selected];
  list.scrollTop =
    active.offsetTop - list.firstChild.offsetTop - list.clientHeight / 2 + active.clientHeight / 2;
  function pair(label, value) {
    const line = node("div", "", "row");
    line.append(node("span", label), node("span", value, "readout"));
    detail.append(line);
  }
  if (tests) {
    const check = selected < checked() ? data.validation[selected] : null;
    if (row.kind === "trajectory") pair("Inputs", input(row));
    pair("Predicted", fmt(row.prediction, 11));
    pair("Observed", check ? fmt(check.value, 11) : "Pending");
    pair(
      row.kind === "trajectory" ? "Max. absolute error" : "Absolute error",
      check ? fmt(check.error) : "—",
    );
  } else {
    const info = data.rounds[selected];
    pair("Fits after reading", info.count);
    if (data.tolerance) {
      if (info.bestError != null) pair("Top fit · max. leave-one-out error", fmt(info.bestError));
      if (frozen()) pair("Residual", fmt(row.value - data.fitted[selected]));
    } else pair("Previous fits ruled out", info.rejectCount);
    detail.append(node("p", row.reason));
  }
}

function focusLatest() {
  tab = frozen() ? "checks" : "experiments";
  selected = frozen() ? Math.max(0, checked() - 1) : Math.max(0, trained() - 1);
  trajectory = Math.max(0, availablePaths() - 1);
  render();
}
function pause() {
  playing = false;
  clearTimeout(timer);
  if (data) transport();
}
function jump(n) {
  if (busy || !data || n < 1 || n > data.revision) return;
  pause();
  cursor = n;
  focusLatest();
}
function schedule() {
  clearTimeout(timer);
  if (!data) return;
  if (!canAdvance()) pause();
  if (playing) timer = setTimeout(advance, 2450 / parseFloat($("speed").value));
}
async function advance() {
  if (busy) return;
  if (!end()) cursor++;
  else if (canAdvance()) {
    if (!(await request("step"))) return;
    cursor = data.revision;
  }
  focusLatest();
  schedule();
}
function toggle() {
  if (!data) return;
  if (playing) return pause();
  if (busy) return;
  playing = true;
  if (!canAdvance()) cursor = 0;
  advance();
}
async function request(action) {
  if (busy || closed) return false;
  busy = true;
  $("warning").hidden = true;
  if (data) transport();
  try {
    const response = await fetch(action, {
      method: "POST",
      headers: { "X-Eql": "lab", "X-Revision": String(data?.revision || 0) },
    });
    if (!response.ok) throw new Error("Check the terminal for details.");
    if (action === "snapshot") {
      const url = URL.createObjectURL(await response.blob());
      const link = node("a", "");
      link.href = url;
      link.download = "eql-replay.html";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } else if (action === "close") closed = true;
    else data = await response.json();
    return true;
  } catch (error) {
    pause();
    $("warning").firstElementChild.textContent =
      "Could not reach the lab. Check the terminal and retry.";
    $("warning").hidden = false;
    return false;
  } finally {
    busy = false;
    if (data) transport();
  }
}
async function openLab(auto) {
  if (!closed && !(await request("state"))) return;
  cursor = data.revision;
  focusLatest();
  if (auto && canAdvance()) toggle();
}
$("retry").onclick = () => openLab(false);
$("play").onclick = toggle;
$("back").onclick = () => jump(cursor - 1);
$("next").onclick = () => {
  pause();
  advance();
};
$("speed").onchange = schedule;
$("save").onclick = () => {
  pause();
  request("snapshot");
};
$("exit").onclick = async () => {
  pause();
  if (await request("close")) {
    if (data) render();
    else $("title").textContent = "Session ended";
  }
};
$("reveal").onclick = async () => {
  if (!data.reveal && !(await request("reveal"))) return;
  const { family, equation, same } = data.reveal;
  $("family").textContent = "Simulator  /  " + family;
  $("compareTitle").textContent = !data.model
    ? "No unique fit"
    : same
      ? "Exact coefficient match"
      : "The equations differ";
  $("learned").textContent = data.model ? math(data.equation) : "Unresolved";
  $("hiddenLaw").textContent = math(equation);
  $("verdict").textContent = data.reason;
  $("comparison").showModal();
};
$("dismiss").onclick = () => $("comparison").close();
for (const id of ["experiments", "checks"])
  $(id).onclick = () => {
    pause();
    tab = id;
    selected = Math.max(0, (tab === "checks" ? checked() : trained()) - 1);
    evidence();
    graph();
  };
window.addEventListener("keydown", (event) => {
  if (
    !data ||
    $("comparison").open ||
    event.target.matches("select") ||
    event.altKey ||
    event.metaKey ||
    event.ctrlKey
  )
    return;
  if (event.code === "Space" && !event.target.matches("button")) toggle();
  else if (event.key === "ArrowLeft") $("back").click();
  else if (event.key === "ArrowRight") $("next").click();
  else return;
  event.preventDefault();
});

// Plot only the visible prefix. The gray field and previews are illustrative
// integrations of fitted laws. Verified paths come exclusively from the notebook API.
function availablePaths() {
  return data.validation.slice(0, checked()).filter((row) => row.kind === "trajectory").length;
}
function acceleration(model) {
  const terms = Object.entries(model);
  const inverse = (x) => (Math.abs(x) < 1e-4 ? NaN : Math.sign(x) / (x * x));
  return (x, v) => {
    const features = {
      1: 1,
      x,
      v,
      "x*v": x * v,
      "x^2": x * x,
      "v^2": v * v,
      "x^3": x * x * x,
      "v^3": v * v * v,
      "abs(x)": Math.abs(x),
      "abs(v)": Math.abs(v),
      "x*abs(x)": x * Math.abs(x),
      "v*abs(v)": v * Math.abs(v),
      "sign(x)/x^2": inverse(x),
      "sign(v)/v^2": inverse(v),
    };
    let a = 0;
    for (const [key, c] of terms) a += features[key] * c;
    return a;
  };
}
function preview(model, [x, v]) {
  const a = acceleration(model),
    points = [[x, v]],
    dt = 1 / 128;
  for (let i = 0; i < 128; i++) {
    const u = v + (dt * a(x, v)) / 2;
    v += dt * a(x + (dt * v) / 2, u);
    x += dt * u;
    if (!(Math.max(Math.abs(x), Math.abs(v)) < 14)) break;
    points.push([x, v]);
  }
  return points;
}
const canvas = $("chart"),
  ctx = canvas.getContext("2d");
const orange = "#ffa05e";
function line(points, color, width = 1) {
  ctx.beginPath();
  for (const [x, y] of points) ctx.lineTo(x, y);
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.stroke();
}
function dot([x, y], r, color) {
  ctx.beginPath();
  ctx.arc(x, y, r, 0, Math.PI * 2);
  ctx.fillStyle = color;
  ctx.fill();
}
function scale(values, pixels) {
  const lo = Math.min(...values),
    hi = Math.max(...values);
  const range = hi - lo || Math.max(1, Math.abs(hi) * 0.3);
  const ideal = range / Math.max(3, Math.floor(pixels / 76));
  const power = 10 ** Math.floor(Math.log10(ideal));
  const step = ([1, 2, 2.5, 5, 10].find((v) => v * power >= ideal) || 10) * power;
  const start = (hi + lo) / 2 - range * 0.63,
    end = start + range * 1.26;
  const ticks = [];
  for (let i = 0; i < 50; i++) {
    const n = (Math.ceil(start / step) + i) * step;
    if (n > end) break;
    ticks.push(n);
  }
  return { ticks, start, span: end - start };
}
function field(model, w, h, xScale, yScale) {
  const a = acceleration(model);
  const dx = xScale.span / w,
    dy = yScale.span / h;
  // Short equal-length streamlines show the direction of (v,a) in screen coordinates.
  for (let j = 0; j < h + 24; j += 23) {
    for (let i = 0; i < w + 20; i += 25) {
      let px = i + (j % 2) * 12,
        py = j;
      const points = [[px, py]];
      for (let k = 0; k < 6; k++) {
        const x = xScale.start + px * dx,
          v = yScale.start + (h - py) * dy;
        const sx = v / dx,
          sy = -a(x, v) / dy,
          mag = Math.hypot(sx, sy);
        if (!Number.isFinite(mag) || mag === 0) break;
        px += (sx / mag) * 2.9;
        py += (sy / mag) * 2.9;
        points.push([px, py]);
      }
      line(points, "#ffffff21", 1);
      dot([px, py], 0.9, "#ffffff48");
    }
  }
}

let animation,
  startTime,
  elapsed = 0,
  frame;
function animate(now) {
  if (!animation) return;
  const { points, states, extent } = animation;
  if (moving) {
    elapsed += Math.max(0, now - startTime) * parseFloat($("speed").value);
    startTime = now;
  }
  const t = !moving && elapsed === 0 ? 1 : Math.min((elapsed % 4400) / 3600, 1);
  const f = t * (points.length - 1),
    i = Math.floor(f);
  const interp = (p) => p[i].map((z, k) => z + ((p[i + 1] || p[i])[k] - z) * (f - i));
  const [x, y] = interp(points);
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.drawImage(animation.base, 0, 0);
  ctx.restore();
  ctx.save();
  ctx.shadowColor = "#ff8634";
  ctx.shadowBlur = 20;
  dot([x, y], 7, orange);
  dot([x, y], 4, "white");
  ctx.restore();
  const q = interp(states)[0];
  $("location").textContent = "x " + q.toFixed(3);
  $("particle").style.left = 50 + (45 * q) / extent + "%";
  if (moving) frame = requestAnimationFrame(animate);
}
function graph() {
  cancelAnimationFrame(frame);
  animation = null;
  if (!data) return;
  const count = availablePaths();
  const path = tab === "checks" && count ? data.paths[trajectory] : null;
  const isTable = !physics();
  const sample = data.training[tab === "experiments" ? selected : trained() - 1];
  const info = data.rounds[tab === "experiments" ? selected : trained() - 1];
  const models =
    tab === "checks" ? [data.model] : (info?.active || []).slice(0, 3).map((m) => m.terms);
  $("views").hidden = !path;
  const regression = !!(data.tolerance && frozen());
  const residuals = regression && tableView === "errors";
  $("tableViews").hidden = !regression;
  $("plotTitle").hidden = !!path || regression;
  $("plotTitle").textContent = isTable ? "Recorded measurements" : "Phase space";
  $("badge").hidden = !!path;
  $("badge").textContent = data.tolerance
    ? "Limit ±" + fmt(data.tolerance)
    : isTable
      ? data.output
      : models.length
        ? tab === "checks"
          ? "Model preview"
          : "Fit after #" + (selected + 1)
        : "Measurements";
  $("path").hidden = !path;
  $("path").replaceChildren();
  for (let i = 0; i < count; i++) $("path").add(new Option("Trajectory " + (i + 1), i));
  $("path").value = trajectory;
  $("track").hidden = true;
  const W = canvas.clientWidth,
    H = canvas.clientHeight,
    dpr = Math.min(devicePixelRatio || 1, 2);
  if (!W || !H) return;
  canvas.width = W * dpr;
  canvas.height = H * dpr;
  ctx.scale(dpr, dpr);
  ctx.fillStyle = "#101010";
  ctx.fillRect(0, 0, W, H);
  const left = W < 500 ? 49 : 68,
    w = W - left - 25,
    h = H - 51;
  ctx.translate(left, 12);
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  const series = [],
    samples = [],
    legend = $("legend");
  legend.replaceChildren();
  function key(label, klass = "") {
    legend.append(node("span", label, klass));
  }
  let xLabel = "Position · x",
    yLabel = "Velocity · v",
    states;
  if (isTable) {
    const one = data.controls.length === 1;
    xLabel = one ? data.controls[0] : "Measurement";
    yLabel = residuals ? "Observed − predicted" : data.output;
    const holdouts = data.validation.slice(0, checked());
    [...data.training.slice(0, trained()), ...holdouts].forEach((row, i) => {
      const x = one ? row.input[0] : i + 1;
      const prediction = i < trained() ? (regression ? data.fitted[i] : null) : row.prediction;
      if (residuals && prediction == null) return;
      samples.push([x, residuals ? row.value - prediction : row.value, i]);
      if (!residuals && prediction != null && (!regression || !data.curve.length))
        series.push({ points: [[x, prediction]], color: orange });
    });
    if (regression && !residuals && data.curve.length)
      series.push({ points: data.curve, color: orange });
    if (series.length) key("Prediction");
    key(regression ? "Training" : "Observed", regression ? "training" : "observed");
    if (regression && holdouts.some((row) => row.passed)) key("Withheld · passed", "holdout");
    if (regression && holdouts.some((row) => !row.passed && (!residuals || row.prediction != null)))
      key("Withheld · failed", "miss");
    if (residuals && holdouts.some((row) => row.prediction == null))
      key("Undefined predictions omitted", "field");
    if (residuals) key("Error limit", "limit");
  } else if (path) {
    const duration = data.validation.filter((row) => row.kind === "trajectory")[trajectory]
      .input[2];
    function project(points) {
      return points.map((p, i) =>
        view === "phase" ? p : [(i * duration) / (points.length - 1), p[view === "x" ? 0 : 1]],
      );
    }
    if (view !== "phase") {
      xLabel = "Time · t";
      yLabel = view === "x" ? "Position · x" : "Velocity · v";
    }
    if (path.predicted.every(Boolean)) {
      series.push({ points: project(path.predicted), color: orange });
      key("Predicted");
    }
    states = path.observed;
    series.push({ points: project(states), observed: true });
    key("Observed", "observed");
    if (view === "phase") key("Inferred field", "field");
  } else {
    data.training
      .slice(0, tab === "experiments" ? selected + 1 : trained())
      .forEach((r) => samples.push(r.input));
    const initial =
      tab === "checks"
        ? data.predictions.find((row) => row.kind === "trajectory")?.input
        : sample?.input;
    if (initial)
      models.forEach((m, i) => {
        const points = preview(m, initial);
        series.push({ points, color: i ? "#a3a3a3" : orange });
        if (i === 0) states = points;
      });
    if (states) key(tab === "checks" ? "Frozen model" : "First fit");
    if (series.length > 1) key("Other fits", "field");
    key("Sampled inputs", "observed");
  }
  canvas.setAttribute(
    "aria-label",
    yLabel +
      " against " +
      xLabel +
      ". " +
      [...legend.children].map((n) => n.textContent).join(", "),
  );
  const all = [...samples, ...series.flatMap((s) => s.points)];
  if (!all.length) return;
  if (residuals) {
    const span = Math.max(data.tolerance, ...samples.map((p) => Math.abs(p[1])));
    all.push([samples[0][0], -span], [samples[0][0], span]);
  }
  const xs = scale(
      all.map((p) => p[0]),
      w,
    ),
    ys = scale(
      all.map((p) => p[1]),
      h,
    );
  const screen = ([x, y]) => [((x - xs.start) * w) / xs.span, h - ((y - ys.start) * h) / ys.span];
  ctx.font = "11px ui-monospace,monospace";
  ctx.fillStyle = "#9a9a9a";
  ctx.textAlign = "center";
  for (const n of xs.ticks) {
    const x = screen([n, 0])[0];
    line(
      [
        [x, 0],
        [x, h],
      ],
      n === 0 ? "#494949" : "#252525",
    );
    ctx.fillText(fmt(n), x, h + 17, 55);
  }
  ctx.textAlign = "right";
  for (const n of ys.ticks) {
    const y = screen([0, n])[1];
    line(
      [
        [0, y],
        [w, y],
      ],
      n === 0 ? "#494949" : "#252525",
    );
    ctx.fillText(fmt(n), -10, y + 4, left - 24);
  }
  ctx.textAlign = "center";
  ctx.fillText(xLabel, w / 2, h + 36);
  ctx.save();
  ctx.rotate(-Math.PI / 2);
  ctx.fillText(yLabel, -h / 2, 14 - left);
  ctx.restore();
  if (residuals) {
    const top = screen([0, data.tolerance])[1],
      bottom = screen([0, -data.tolerance])[1];
    ctx.fillStyle = "#ffa05e0b";
    ctx.fillRect(0, top, w, bottom - top);
    ctx.setLineDash([5, 5]);
    for (const y of [top, bottom])
      line(
        [
          [0, y],
          [w, y],
        ],
        orange,
        1.2,
      );
    ctx.setLineDash([]);
  }
  if (!isTable && models.length && (!path || view === "phase")) {
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, 0, w, h);
    ctx.clip();
    field(models[0], w, h, xs, ys);
    ctx.restore();
  }
  for (const s of series) {
    const points = s.points.map(screen);
    if (s.observed) {
      for (const p of points) dot(p, 2.1, "white");
    } else if (isTable && points.length === 1) dot(points[0], 7, orange);
    else {
      ctx.save();
      if (s.color === orange) {
        ctx.shadowColor = "#ff782da8";
        ctx.shadowBlur = 14;
      }
      line(points, s.color, s.color === orange ? 3.5 : 1.5);
      ctx.restore();
      dot(points[0], 5, s.color);
      dot(points[0], 3, "#181818");
    }
  }
  samples.forEach((p, i) => {
    const selectedIndex = tab === "checks" ? trained() + selected : selected;
    const index = isTable ? p[2] : i;
    const color =
      regression && index >= trained()
        ? data.validation[index - trained()].passed
          ? "#8ad7ac"
          : "#ff998d"
        : "#fafafa";
    if (residuals) line([screen([p[0], 0]), screen(p)], color + "80", 2);
    if (index === selectedIndex) dot(screen(p), 11, color + "40");
    if (regression && index >= trained()) {
      const [x, y] = screen(p);
      ctx.save();
      ctx.translate(x, y);
      ctx.rotate(Math.PI / 4);
      ctx.fillStyle = color;
      ctx.fillRect(-5, -5, 10, 10);
      ctx.restore();
    } else dot(screen(p), regression ? 5 : 4, color);
  });
  if (!states?.length) return;
  $("track").hidden = false;
  const base = document.createElement("canvas");
  base.width = canvas.width;
  base.height = canvas.height;
  base.getContext("2d").drawImage(canvas, 0, 0);
  const extent = Math.max(0.001, ...states.map((p) => Math.abs(p[0])));
  $("interval").style.left = 50 + (45 * Math.min(...states.map((p) => p[0]))) / extent + "%";
  $("interval").style.width =
    (45 * (Math.max(...states.map((p) => p[0])) - Math.min(...states.map((p) => p[0])))) / extent +
    "%";
  animation = {
    states,
    extent,
    base,
    points: (path ? series.at(-1) : series[0]).points.map(screen),
  };
  elapsed = 0;
  startTime = performance.now();
  motionControl();
  animate(startTime);
}
function motionControl() {
  control("motion", moving ? "pause" : "play", moving ? "Pause motion" : "Play motion");
}
$("motion").onclick = () => {
  moving = !moving;
  motionControl();
  if (moving) {
    startTime = performance.now();
    animate(startTime);
  } else cancelAnimationFrame(frame);
};
$("tableViews").onclick = (event) => {
  if (!event.target.dataset.view) return;
  tableView = event.target.dataset.view;
  for (const b of $("tableViews").children)
    b.setAttribute("aria-pressed", b.dataset.view === tableView);
  graph();
};
$("views").onclick = (event) => {
  if (!event.target.dataset.view) return;
  view = event.target.dataset.view;
  for (const b of $("views").children) b.setAttribute("aria-pressed", b.dataset.view === view);
  graph();
};
$("path").onchange = () => {
  pause();
  trajectory = Number($("path").value);
  selected = data.predictions.findIndex((q) => q.kind === "trajectory") + trajectory;
  evidence();
  graph();
};
new ResizeObserver(graph).observe(canvas);
openLab(true);
