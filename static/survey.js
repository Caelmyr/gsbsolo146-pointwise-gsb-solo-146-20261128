"use strict";

const element = id => document.getElementById(id);
const state = { workspaces: [], captures: [], survey: null, current: null, spots: [], tools: {}, marks: {}, role: null, secondary: "", pixel: null, results: [], active: null, tab: "measure", batch: null };
const labels = {
  minimum_cover:"Required coverage", min_coverage:"Required scale support",
  minimum_support:"Required image support", loss_threshold:"Opening-cue threshold",
  half_width_mm:"Sample half-width (mm)", spacing_mm:"Station spacing (mm)",
  min_change:"Minimum crossing contrast", shift_x:"Horizontal shift (px)", shift_y:"Vertical shift (px)",
  second_shift_x:"Second photo horizontal shift (px)", second_shift_y:"Second photo vertical shift (px)",
  descriptor:"Image cue", radius:"Sampling radius (px)", gain_limit:"Maximum channel gain",
  max_conflict:"Maximum luminance difference", delta_light:"Luminance change limit",
  footprint_px:"Search footprint (px)", minimum_pixels:"Minimum pixels", reference_area_mm2:"Known area (mm²)",
  dye_green:"Dyed fibre colour cue", loss_tint:"Opening tint", threshold_margin:"Cue ambiguity",
  minimum_clearance_mm:"Minimum image margin (mm)", maximum_loss_cue:"Maximum opening cue",
  a_level_1:"Possible a offset 1", a_level_2:"Possible a offset 2",
  b_level_1:"Possible b offset 1", b_level_2:"Possible b offset 2",
  swatch_tolerance:"Allowed swatch residual (Δab)", swatch_preference:"Swatch to favour",
  calibrated_a_offset:"Adopted a offset", calibrated_b_offset:"Adopted b offset",
  minimum_toward_backing:"Least move towards backing (Δab)", allowed_sideways:"Allowed sideways move (Δab)",
  reading_radius:"Reading radius (px)",
  adopted_a_offset:"Adopted a offset", adopted_b_offset:"Adopted b offset",
  adopted_a_level:"Adopted a level", adopted_b_level:"Adopted b level",
  allowed_swatch_residual_ab:"Allowed swatch residual (Δab)", qualifying_offset_pairs:"Qualifying offset pairs",
  backing_residual_ab:"Backing residual (Δab)", dyed_residual_ab:"Dyed residual (Δab)",
  within_tolerance:"Within tolerance", residual_ab:"Residual (Δab)",
  required_toward_move:"Required move towards backing (Δab)", allowed_sideways_move:"Allowed sideways move (Δab)",
  mean_toward_move:"Mean move towards backing (Δab)", mean_sideways_move:"Mean sideways move (Δab)",
  toward_backing_pixels:"Towards backing pixels", opposite_direction_pixels:"Opposite-direction pixels",
  off_axis_pixels:"Off-axis pixels", unmeasured_first_pixels:"Unmeasured in first photo",
  unmeasured_second_pixels:"Unmeasured in second photo", paired_measured_pixels:"Paired measured pixels",
  paired_coverage:"Paired coverage", selected_pixels:"Selected pixels",
  swatch:"Swatch", before_a:"Before a", before_b:"Before b", after_a:"After a", after_b:"After b",
  corrected_a:"Corrected a", corrected_b:"Corrected b", measured_pixels:"Measured pixels",
  unit_a:"Direction a", unit_b:"Direction b", backing_minus_dye_a:"Backing minus dye a", backing_minus_dye_b:"Backing minus dye b",
};
const palettes = {
  linen:"linear-gradient(90deg,#2b2532,#684353,#a5716b,#d3ac92,#f6e3bd)",
  icefire:"linear-gradient(90deg,#0a2953,#61b4de,#f5f6f1,#bb3a45,#5b0a21)",
  gray:"linear-gradient(90deg,#161719,#f8f8f8)",
  moss:"linear-gradient(90deg,#0a181a,#167053,#abc069,#f9efa7)",
};
const tabs = ["measure", "results", "exchange"];

const fetchJSON = async (url, opts = {}) => {
  const response = await fetch(url, opts);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The request did not complete.");
  return data;
};
const json = (body, method = "POST") => ({ method, headers: {"Content-Type":"application/json"}, body: JSON.stringify(body) });
const capURL = (id, suffix) => "/api/captures/" + id + "/" + suffix;
const resURL = (id, suffix = "") => "/api/results/" + id + (suffix ? "/" + suffix : "");
const surveyURL = (suffix = "") => "/api/workspaces/" + state.survey.id + (suffix ? "/" + suffix : "");
const operation = () => element("operation").value;
const op = () => state.tools[operation()];
const make = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
};
const itemLabel = (key) => labels[key] || key.replaceAll("_", " ");
const valueLabel = value => value === null || value === undefined ? "—" : typeof value === "boolean" ? (value ? "Yes" : "No") : typeof value === "object" ? JSON.stringify(value) : String(value);
const err = error => notice(error.message, true);

function notice(value, error = false) {
  element("notice").textContent = value;
  element("notice").classList.toggle("error", error);
}
function longDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? String(value) : date.toLocaleString([], {hour12:false});
}
function option(value, title) {
  const item = make("option", title);
  item.value = value;
  return item;
}
function settings(values) {
  return new URLSearchParams(values).toString();
}
function setTools(tools) {
  state.tools = tools;
  const groups = new Map();
  const options = [];
  for (const [id, tool] of Object.entries(tools)) {
    if (!groups.has(tool.group)) {
      const group = make("optgroup");
      group.label = tool.group;
      groups.set(tool.group, group);
      options.push(group);
    }
    groups.get(tool.group).append(option(id, tool.title));
  }
  const selector = element("operation");
  selector.replaceChildren(...options);
  if (tools.transect) selector.value = "transect";
}
async function listSurveys() {
  const data = await fetchJSON("/api/workspaces");
  state.workspaces = data.workspaces;
  const picker = element("survey-select");
  picker.replaceChildren(option("", "Choose a survey"), ...data.workspaces.map(item => option(item.id, item.title)));
  if (state.survey) picker.value = state.survey.id;
}
async function loadSurvey(id, selected) {
  const data = await fetchJSON("/api/workspaces/" + id);
  state.survey = data.workspace;
  state.captures = data.captures;
  state.current = null;
  state.active = null;
  state.spots = [];
  element("survey-select").value = id;
  element("survey-title").textContent = data.workspace.title;
  element("survey-location").textContent = data.workspace.location || "Local survey";
  element("upload-capture").disabled = false;
  element("saved-detail").hidden = true;
  resetMarks();
  paintCaptures();
  if (state.captures.length) {
    await selectCapture(state.captures.find(item => item.id === selected) || state.captures[0]);
  } else {
    element("figure").hidden = true;
    element("empty-view").hidden = false;
    element("capture-name").textContent = "Inspection image viewer";
    element("capture-info").textContent = "Upload the first inspection image for this survey.";
    updateFields();
  }
  await listFindings();
  remember();
}
function remember() {
  if (state.survey) localStorage.setItem("selvedge-last", JSON.stringify({survey:state.survey.id,capture:state.current?.id}));
}
function paintCaptures() {
  const current = state.current?.id;
  const list = state.captures.map(item => {
    const button = make("button", undefined, "capture-button");
    button.type = "button";
    button.setAttribute("aria-pressed", String(item.id === current));
    const preview = make("img");
    preview.alt = "";
    preview.loading = "lazy";
    preview.src = capURL(item.id, "view.png") + "?view=original";
    const desc = make("span");
    const name = make("strong", item.measurement.name);
    const timestamp = make("small", item.measurement.captured_at.substring(11,16) + " UTC · " + item.width + "×" + item.height);
    desc.append(name, timestamp);
    button.append(preview, desc);
    button.addEventListener("click", () => selectCapture(item).catch(err));
    return button;
  });
  element("capture-list").replaceChildren(...list);
}
async function selectCapture(item) {
  state.current = item;
  resetMarks();
  paintCaptures();
  element("capture-name").textContent = item.measurement.name;
  element("capture-info").textContent = longDate(item.measurement.captured_at) + " · " + item.measurement.mm_per_pixel + " mm/px · " + Math.round(item.valid_fraction * 100) + "% valid" + (item.measurement.synthetic ? " · Synthetic exercise" : "");

  element("empty-view").hidden = true;
  element("figure").hidden = false;
  updateFields();
  showTab("measure");
  await Promise.all([paintView(), listSpots()]);
  remember();
}
async function paintView() {
  const item = state.current;
  if (!item) return;
  const view = element("view-style").value;
  const palette = element("palette").value;
  const response = await fetch(capURL(item.id,"view.png") + "?" + settings({view,palette}));
  if (!response.ok) throw new Error("The selected frame could not be displayed.");
  const blob = await response.blob();
  if (state.current?.id !== item.id || view !== element("view-style").value || palette !== element("palette").value) return;
  const image = element("capture-image");
  const fresh = URL.createObjectURL(blob);
  if (image.dataset.blob) URL.revokeObjectURL(image.dataset.blob);
  image.dataset.blob = fresh;
  image.src = fresh;
  const lower = response.headers.get("X-Display-Lower"), upper = response.headers.get("X-Display-Upper");
  element("scale-left").textContent = lower === null ? (view === "support" ? "Detector support" : "Original image") : lower + " luminance";
  element("scale-right").textContent = upper === null ? "" : upper;
  element("gradient").hidden = lower === null;
  element("gradient").style.background = palettes[palette];
  drawOverlay();
}
function rolePlan() {
  const tool = op();
  if (!tool) return [];
  if (operation() === "lab-pair") return [
    {key:"points", label:"Inspection area", colour:"#ecf4c2", drawing:"polygon"},
    {key:"backing", label:"Backing swatch", colour:"#9be0d6", drawing:"polygon"},
    {key:"dye", label:"Dyed swatch", colour:"#f2b7a0", drawing:"polygon"},
  ];
  if (operation() === "dye-match") {
    if (state.secondary) return [
      {key:"points", label:"Inspection area", colour:"#ecf4c2", drawing:"polygon"},
      {key:"dye_reference", label:"Original dyed colour", colour:"#f2b7a0", drawing:"point"},
      {key:"undyed_backing", label:"Undyed backing", colour:"#9be0d6", drawing:"point"},
    ];
    return [{key:"points", label:"Comparison area", colour:"#ecf4c2", drawing:"polygon"}];
  }
  return [{key:"points", label:"", colour:"#ecf4c2", drawing:tool.drawing}];
}
function activeRole() {
  const plan = rolePlan();
  return plan.find(role => role.key === state.role) || plan[0];
}
function markTotal() {
  return Object.values(state.marks).reduce((sum, list) => sum + list.length, 0);
}
function resetMarks() {
  state.marks = {};
  state.role = null;
  state.pixel = null;
  element("clear-marks").disabled = true;
  element("save-spot").disabled = true;
  element("point-reading").textContent = "";
  element("marks-status").textContent = "";
  paintRoleFields();
  drawOverlay();
}
function paintRoleFields() {
  const plan = rolePlan();
  const host = element("role-fields");
  if (plan.length < 2) {
    host.replaceChildren();
    return;
  }
  const current = activeRole()?.key;
  const head = make("p", "Marks by role");
  const listing = make("div", undefined, "role-list");
  for (const role of plan) {
    const button = make("button", role.label + " · " + (state.marks[role.key]?.length || 0),
      "role-button" + (role.key === current ? " active" : ""));
    button.type = "button";
    button.style.borderLeft = "4px solid " + role.colour;
    button.addEventListener("click", () => { state.role = role.key; paintRoleFields(); drawOverlay(); });
    listing.append(button);
  }
  host.replaceChildren(head, listing);
}
function drawOverlay() {
  const canvas = element("overlay");
  const active = state.current;
  if (!active) return;
  canvas.width = active.width;
  canvas.height = active.height;
  const context = canvas.getContext("2d");
  context.clearRect(0, 0, canvas.width, canvas.height);
  const plan = rolePlan();
  if (!plan.length) return;
  const radius = Math.max(2, canvas.width / 200);
  for (const role of plan) {
    const coords = state.marks[role.key] || [];
    if (!coords.length) continue;
    context.strokeStyle = role.colour;
    context.fillStyle = role.colour + "44";
    context.lineWidth = Math.max(1, canvas.width / 450);
    if (role.drawing === "point") {
      const [x,y] = coords[0];
      context.beginPath();
      context.arc(x, y, radius * 2.4, 0, 2 * Math.PI);
      context.stroke();
      context.beginPath();
      context.moveTo(x - radius * 3, y); context.lineTo(x + radius * 3, y);
      context.moveTo(x, y - radius * 3); context.lineTo(x, y + radius * 3);
      context.stroke();
      continue;
    }
    context.beginPath();
    context.moveTo(coords[0][0], coords[0][1]);
    for (const [x,y] of coords.slice(1)) context.lineTo(x,y);
    if (role.drawing === "polygon" && coords.length >= 3) {
      context.closePath();
      context.fill();
    }
    context.stroke();
    for (const [x,y] of coords) {
      context.fillStyle = role.colour;
      context.beginPath();
      context.arc(x,y,radius,0,2*Math.PI);
      context.fill();
    }
  }
}
function pointer(event) {
  const bounds = element("overlay").getBoundingClientRect();
  const item = state.current;
  if (!item || !bounds.width || !bounds.height) return null;
  const x = Math.max(0, Math.min(item.width - 1, Math.floor((event.clientX - bounds.left) * item.width / bounds.width)));
  const y = Math.max(0, Math.min(item.height - 1, Math.floor((event.clientY - bounds.top) * item.height / bounds.height)));
  return [x,y];
}
async function pick(event) {
  const item = state.current;
  const mark = pointer(event);
  if (!mark || !item) return;
  state.pixel = mark;
  const plan = rolePlan();
  const role = activeRole();
  if (op().drawing !== "none" && role) {
    const list = state.marks[role.key] || [];
    if (role.drawing === "point") {
      state.marks[role.key] = [mark];
      // Move to the next unfilled point role, so both direction marks can be placed without a menu detour.
      const next = plan.find(entry => entry.drawing === "point" && !(state.marks[entry.key]?.length));
      if (next) state.role = next.key;
    } else if (role.drawing === "pair" && list.length >= 2) {
      state.marks[role.key] = [mark];
    } else if (list.length < 24) {
      state.marks[role.key] = [...list, mark];
    }
    element("clear-marks").disabled = !markTotal();
    element("marks-status").textContent = plan.length < 2
      ? markTotal() + (markTotal() === 1 ? " mark" : " marks")
      : plan.filter(entry => entry.label)
          .map(entry => entry.label + ": " + (state.marks[entry.key]?.length || 0)).join(" · ");
    paintRoleFields();
    drawOverlay();
  }
  const observed = await fetchJSON(capURL(item.id,"read") + "?" + settings({x:mark[0],y:mark[1]}));
  if (state.current?.id !== item.id || state.pixel !== mark) return;
  element("point-reading").textContent = "Pixel " + mark.join(", ") + " · " + (observed.centre_rgb === null ? "Unmeasured" : "RGB " + observed.centre_rgb.join(" / "));
  element("save-spot").disabled = !observed.valid;
}
async function listSpots() {
  const item = state.current;
  if (!item) {
    element("spots").replaceChildren();
    return;
  }
  const data = await fetchJSON(capURL(item.id,"spots"));
  if (state.current?.id !== item.id) return;
  state.spots = data.spots;
  const sheet = element("spot-contact");
  sheet.hidden = !state.spots.length;
  sheet.href = capURL(item.id,"spot-sheet.png");
  element("spots").replaceChildren(...data.spots.map(spot => {
    const marker = make("div", spot.title, "spot-item");
    marker.append(make("small", spot.x + ", " + spot.y + " · " + "RGB " + valueLabel(spot.observed.median_rgb)));
    return marker;
  }));
}
function configureField(key, initial) {
  const label = make("label", itemLabel(key), "field");
  const options = {descriptor:["loss","dye","shade"], model:["translation","rigid","affine"], palette:Object.keys(palettes),
    swatch_preference:["backing","dye"]};
  const entry = options[key] ? make("select") : make("input");
  if (options[key]) entry.append(...options[key].map(value => option(value,value)));
  if (typeof initial === "number") {
    entry.type = "number";
    entry.step = "any";
  }
  entry.value = initial;
  entry.dataset.parameter = key;
  label.append(entry);
  return label;
}
function updateFields() {
  const tool = op();
  if (!tool) return;
  const plan = rolePlan();
  const guidance = {
    polygon:"Click three or more vertices to draw a measurement area. No marks selects the full frame.",
    line:"Click along the trace to add vertices. No marks uses the suggested line.",
    pair:"Click the two required locations on the image.",
    point:"Choose the measured source pixel.",
    none:"Click a pixel for a RGB reading.",
  };
  if (operation() === "lab-pair") {
    element("drawing-instructions").textContent = "Draw the inspection area, the backing swatch and the dyed swatch. Both swatches must cover measured pixels in both photos.";
  } else if (operation() === "dye-match" && plan.length > 1) {
    element("drawing-instructions").textContent = "Choose the second capture, mark the original dyed colour and the undyed backing for direction, then the area to inspect.";
  } else {
    element("drawing-instructions").textContent = guidance[tool.drawing];
  }
  const pairedDye = operation() === "dye-match" && Boolean(state.secondary);
  const fields = pairedDye
    ? {minimum_toward_backing:2, allowed_sideways:1, minimum_cover:.55, reading_radius:2, model:"translation", shift_x:0, shift_y:0}
    : tool.defaults;
  element("parameter-fields").replaceChildren(...Object.entries(fields).map(([field, value]) => configureField(field,value)));
  element("advanced").value = "";
  const examples = {
    overlap: {tiles:[{x:0,y:0},{x:25,y:3}]},
    classify:{training:[{land:"loss",points:[[78,185],[108,185],[108,208],[78,208]]},{land:"weave",points:[[145,38],[168,38],[168,59],[145,59]]}]},
    scale:{references:[{points:[[30,30],[60,30]],length_mm:6.6}]},
    "dye-match":{reference:[[78,60],[98,60],[98,79],[78,79]]},
    "lab-pair":{backing:[[40,10],[70,10],[70,26],[40,26]],dye:[[78,60],[98,60],[98,79],[78,79]]},
    "fragile-yarn":{stitches:[[[226,121],[246,126]],[[226,143],[246,149]]]},
  };
  element("advanced").placeholder = JSON.stringify(examples[operation()] || {});
  const others = state.captures.filter(item => item.id !== state.current?.id);
  if (state.secondary && !others.some(item => item.id === state.secondary)) state.secondary = "";
  const extra = element("other-captures");
  if (tool.maximum === 2) {
    const choice = make("select");
    choice.id = "secondary";
    choice.append(option("","Choose a capture"), ...others.map(x => option(x.id,x.measurement.name)));
    choice.value = state.secondary || "";
    choice.addEventListener("change", () => { state.secondary = choice.value; resetMarks(); updateFields(); });
    const label = make("label","Second capture");
    label.append(choice);
    extra.replaceChildren(label);
  } else if (tool.maximum > 2) {
    const listing = make("div", undefined, "check-list");
    for (const item of others) {
      const label = make("label", item.measurement.name, "check");
      const check = make("input");
      check.value = item.id;
      check.type = "checkbox";
      check.className = "timed-choice";
      label.prepend(check);
      listing.append(label);
    }
    extra.replaceChildren(make("p","Additional captures"), listing);
  } else {
    extra.replaceChildren();
  }
  element("preview").disabled = !state.current;
  element("save").disabled = !state.current;
  paintRoleFields();
  drawOverlay();
  paintCalibrationChoices();
  element("analysis-result").hidden = true;
}
function paintCalibrationChoices() {
  const host = element("calibration-choice");
  if (!host) return;
  if (operation() !== "dye-match" || !state.secondary) {
    host.replaceChildren();
    host.hidden = true;
    return;
  }
  host.hidden = false;
  const matches = state.results.filter(item =>
    item.operation === "lab-pair" && item.report.calibration &&
    state.current && item.captures.includes(state.current.id) && item.captures.includes(state.secondary));
  const select = make("select");
  select.id = "calibration-result";
  select.append(option("", "Newest swatch calibration on these two photos"),
    ...matches.map(item => option(item.id, item.title + " · a " + item.report.calibration.a_offset + " / b " + item.report.calibration.b_offset)));
  host.replaceChildren();
  const label = make("label", "Swatch calibration to adopt", "field");
  label.append(select);
  host.append(label);
  if (!matches.length) host.append(make("p", "Save a Matched photo colour change with both swatches on these captures first.", "hint"));
}
function inputForMeasurement(save) {
  const selected = state.current;
  const tool = op();
  if (!selected) throw new Error("Choose a capture first.");
  const captures = [selected.id];
  if (tool.maximum === 2 && state.secondary) captures.push(state.secondary);
  if (tool.maximum > 2) captures.push(...Array.from(document.querySelectorAll(".timed-choice:checked")).map(item => item.value));
  if (captures.length < tool.minimum) throw new Error("Select at least " + tool.minimum + " captures.");
  const params = {};
  for (const input of document.querySelectorAll("[data-parameter]")) {
    if (!input.value) continue;
    params[input.dataset.parameter] = input.type === "number" ? Number(input.value) : input.value;
  }
  const custom = element("advanced").value.trim();
  if (custom || ["overlap","classify","scale","dye-match","lab-pair"].includes(operation())) {
    const advanced = JSON.parse(custom || element("advanced").placeholder);
    if (!advanced || typeof advanced !== "object" || Array.isArray(advanced)) throw new Error("Advanced parameters must be a JSON object.");
    Object.assign(params, advanced);
  }
  const calibration = element("calibration-result");
  if (calibration?.value) params.calibration_result = calibration.value;
  const plan = rolePlan();
  for (const role of plan) {
    const coords = state.marks[role.key] || [];
    if (!coords.length) continue;
    if (role.drawing === "polygon" && coords.length < 3) throw new Error("Mark at least three vertices for the " + role.label.toLowerCase() + ".");
    if (role.drawing === "pair" && coords.length !== 2) throw new Error("Mark two locations for the " + role.label.toLowerCase() + ".");
    if (role.drawing === "line" && coords.length < 2) throw new Error("Mark at least two profile points.");
    if (role.key === "points") {
      if (tool.drawing === "pair") params.markers = coords;
      else if (tool.drawing === "point") [params.x,params.y] = coords[0];
      else if (tool.drawing !== "none") params.points = coords;
    } else if (role.drawing === "point") {
      params[role.key] = coords[0];
    } else {
      params[role.key] = coords;
    }
  }
  return { operation:operation(), captures, params, save };
}
function metrics(target, statistics) {
  const stats = make("div",undefined,"metrics");
  for (const [name,value] of Object.entries(statistics || {})) {
    const metric = make("div", undefined, "metric");
    metric.append(make("strong",valueLabel(value)), make("small",itemLabel(name)));
    stats.append(metric);
  }
  target.replaceChildren(stats);
}
function profileChart(item) {
  const values = item.loss_cue || item.reference_loss_cue || item.luminance;
  if (!Array.isArray(values)) return null;
  const finite = values.filter(x => x !== null);
  if (!finite.length) return null;
  const canvas = make("canvas",undefined,"profile-chart");
  canvas.width = 360;
  canvas.height = 120;
  const draw = canvas.getContext("2d");
  const min = Math.min(...finite), max = Math.max(...finite);
  draw.strokeStyle = "#a9e5ae";
  draw.lineWidth = 1.7;
  draw.beginPath();
  let pen = false;
  for (const [index,value] of values.entries()) {
    if (value === null) {pen = false; continue;}
    const x = 8 + index / Math.max(1, values.length - 1) * 344;
    const y = 109 - (value - min) / Math.max(0.01,max - min) * 98;
    if (!pen) draw.moveTo(x,y);
    else draw.lineTo(x,y);
    pen = true;
  }
  draw.stroke();
  return canvas;
}
function reportData(target, report) {
  const result = [];
  if (report.legend) result.push(make("p",report.legend));
  if (report.decision?.reason) result.push(make("p",report.decision.reason));
  if (report.profile) {
    const profile = profileChart(report.profile);
    if (profile) result.push(profile);
  }
  for (const [key, rows] of Object.entries(report)) {
    if (key === "captures" || !Array.isArray(rows) || !rows.length || Array.isArray(rows[0]) || typeof rows[0] !== "object") continue;
    const detail = make("details",undefined,"data-block");
    const summary = make("summary",itemLabel(key) + " · " + rows.length);
    const content = make("div",undefined,"table-scroll");
    const table = make("table");
    const header = make("tr");
    const cols = Object.keys(rows[0]);
    header.append(...cols.map(name => make("th",itemLabel(name))));
    table.append(header);
    for (const row of rows.slice(0, 120)) {
      const tr = make("tr");
      tr.append(...cols.map(name => make("td",valueLabel(row[name]))));
      table.append(tr);
    }
    content.append(table);
    detail.append(summary,content);
    result.push(detail);
  }
  target.replaceChildren(...result);
}
async function measure(save) {
  const body = inputForMeasurement(save);
  notice(save ? "Saving finding…" : "Measuring…");
  element("save").disabled = element("preview").disabled = true;
  try {
    const response = await fetchJSON(surveyURL("measure"), json(body));
    const report = response.report;
    element("analysis-result").hidden = false;
    element("analysis-title").textContent = report.title;
    metrics(element("analysis-stats"), report.statistics);
    reportData(element("analysis-details"), report);
    const settled = report.decision?.reason ? " " + report.decision.reason : "";
    notice((save ? "Finding saved." : "Measurement complete.") + settled, Boolean(report.decision && !report.decision.usable));
    if (save) {
      await listFindings();
      await showFinding(response.id);
      showTab("results");
    }
  } finally {
    element("save").disabled = element("preview").disabled = !state.current;
  }
}
function showTab(key) {
  state.tab = key;
  for (const tab of tabs) {
    element(tab + "-panel").hidden = tab !== key;
    if (tab === key) element(tab + "-tab").setAttribute("aria-current", "page");
    else element(tab + "-tab").removeAttribute("aria-current");
  }
}
async function listFindings() {
  if (!state.survey) return;
  const data = await fetchJSON(surveyURL("results"));
  state.results = data.results;
  element("result-count").textContent = data.results.length || "";
  paintFindings();
}
function paintFindings() {
  const choices = state.results.map(item => {
    const button = make("button",item.title + (item.review ? " · " + item.review.status : ""));
    button.setAttribute("aria-pressed", String(item.id === state.active?.id));
    button.addEventListener("click", () => showFinding(item.id).catch(err));
    return button;
  });
  element("saved-list").replaceChildren(...choices.length ? choices : [make("p","No findings have been saved.")]);
  element("exchange-items").replaceChildren(...state.results.map(item => {
    const label = make("label",item.title,"check");
    const checkbox = make("input");
    checkbox.type = "checkbox";
    checkbox.value = item.id;
    label.prepend(checkbox);
    return label;
  }));
}
async function showFinding(id) {
  const [data, layers] = await Promise.all([fetchJSON(resURL(id)),fetchJSON(resURL(id,"layers"))]);
  state.active = data;
  element("saved-detail").hidden = false;
  element("saved-title").textContent = data.report.title;
  element("saved-info").textContent = longDate(data.created_at) + " · " + data.report.unit + " · " + data.report.captures.map(cap => cap.name).join(", ");
  element("result-layer").replaceChildren(option("none","Measurements only"), ...layers.layers.map(layer => option(layer,itemLabel(layer))));
  if (layers.layers.includes(data.report.default_layer)) element("result-layer").value = data.report.default_layer;
  element("table-choice").replaceChildren(...data.tables.map(table => option(table,itemLabel(table))));
  element("eligible").textContent = data.review.eligibility.reason;
  element("verify-result").disabled = !data.review.eligibility.eligible;
  element("status-history").replaceChildren(...data.review.history.map(row => make("p",row.status + " · " + row.reviewer + " · " + longDate(row.recorded_at) + (row.note ? " · " + row.note : ""))));
  metrics(element("saved-stats"), data.report.statistics);
  reportData(element("saved-data"), data.report);
  updateEvidenceLinks();
  paintFindings();
}
function updateEvidenceLinks() {
  const id = state.active?.id;
  if (!id) return;
  const layer = element("result-layer").value;
  const selected = {layer};
  element("saved-image").src = resURL(id,"view.png") + "?" + settings(selected);
  element("download-plate").href = resURL(id,"plate.png") + "?" + settings(selected);
  element("download-grid").href = resURL(id,"grid.csv");
  element("download-table").href = resURL(id,"table.csv") + "?" + settings({name:element("table-choice").value});
}
async function review(status) {
  const data = state.active;
  if (!data) return;
  const payload = {
    status, revision:data.review.decision?.revision || 0, reviewer:element("reviewer").value,
    note:element("review-note").value,
  };
  await fetchJSON(resURL(data.id,"review"),json(payload));
  await listFindings();
  await showFinding(data.id);
  notice("Inspection decision saved.");
}
async function saveBundle() {
  if (!state.survey) return;
  const ids = Array.from(element("exchange-items").querySelectorAll(":checked")).map(input => input.value);
  if (!ids.length) throw new Error("Mark the findings to include first.");
  const response = await fetch(surveyURL("exchange"), json({results:ids,include_captures:element("with-original").checked}));
  if (!response.ok) throw new Error((await response.json()).error);
  await saveDownload(response,"selvedge-evidence.zip");
}
async function saveDownload(response, name) {
  const anchor = make("a");
  const href = URL.createObjectURL(await response.blob());
  anchor.href = href;
  anchor.download = name;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(href),3000);
}
const on = (id,event,handler) => element(id).addEventListener(event,handler);
const click = (id,action) => on(id,"click",() => Promise.resolve().then(action).catch(err));
const submit = (id,action) => on(id,"submit",ev => {ev.preventDefault(); Promise.resolve().then(action).catch(err);});
on("overlay","pointermove",ev => {
  const point = pointer(ev);
  if (point) element("cursor-position").textContent = "x " + point[0] + " · y " + point[1];
});
on("overlay","click",ev => pick(ev).catch(err));
on("capture-image","load",drawOverlay);
on("operation","change",() => {resetMarks(); updateFields();});
on("survey-select","change",ev => {if (ev.target.value) loadSurvey(ev.target.value).catch(err);});
on("view-style","change",() => paintView().catch(err));
on("palette","change",() => paintView().catch(err));
on("result-layer","change",updateEvidenceLinks);
on("table-choice","change",updateEvidenceLinks);
click("clear-marks",resetMarks);
click("open-demo",async () => {
  notice("Opening demo strip…");
  const survey = await fetchJSON("/api/workspaces/demo",json({}));
  await listSurveys();
  await loadSurvey(survey.id);
  notice("Demo strip ready.");
});
click("new-survey",() => element("survey-dialog").showModal());
click("upload-capture",() => element("upload-dialog").showModal());
click("save-spot",() => element("spot-dialog").showModal());
for (const key of tabs) click(key + "-tab",() => showTab(key));
for (const button of document.querySelectorAll("[data-close]")) button.addEventListener("click",() => element(button.dataset.close).close());
click("preview",() => measure(false));
click("save",() => measure(true));
click("retake-result",() => review("retake"));
click("reproduce-result",async () => {
  if (!state.active) return;
  const data = await fetchJSON(resURL(state.active.id,"reproduce"),json({}));
  notice(data.match ? "The rerun matches the saved report and all measurement planes." : "One or more saved measurements differ from a rerun.", !data.match);
});
click("export-exchange",saveBundle);
click("export-field-sheet",async () => {
  if (!state.survey) return;
  const ids = Array.from(element("exchange-items").querySelectorAll(":checked")).map(input => input.value);
  if (!ids.length) throw new Error("Mark the findings to include first.");
  const response = await fetch(surveyURL("field-sheet.pdf"),json({results:ids}));
  if (!response.ok) throw new Error((await response.json()).error);
  await saveDownload(response,"selvedge-field-sheet.pdf");
});
submit("batch-form",async () => {
  if (!state.survey) throw new Error("Open the target survey first.");
  const form = element("batch-form");
  const data = await fetchJSON(surveyURL("intake/preview"),{method:"POST",body:new FormData(form)});
  state.batch = {survey:state.survey.id, file:form.elements.bundle.files[0], checksum:data.checksum};
  element("batch-verification").replaceChildren(
    make("p",data.title + " · " + data.count + " capture(s)"),
    ...data.captures.map(item => make("p",item.name + " · " + item.measured_pixels + " measured pixels"))
  );
  element("batch-commit").disabled = false;
});
click("batch-commit",async () => {
  const form = element("batch-form");
  const batch = state.batch;
  if (!state.survey || !batch || batch.survey !== state.survey.id || batch.file !== form.elements.bundle.files[0]) {
    throw new Error("Preview the selected capture archive in this survey first.");
  }
  const body = new FormData(form);
  body.set("checksum",batch.checksum);
  const data = await fetchJSON(surveyURL("intake/commit"),{method:"POST",body});
  await loadSurvey(state.survey.id);
  element("batch-commit").disabled = true;
  notice(data.previously_imported ? "This capture archive was previously imported." : "Capture archive imported.");
});
submit("survey-form",async () => {
  const form = element("survey-form");
  const survey = await fetchJSON("/api/workspaces",json(Object.fromEntries(new FormData(form))));
  element("survey-dialog").close();
  form.reset();
  await listSurveys();
  await loadSurvey(survey.id);
});
submit("upload-form",async () => {
  if (!state.survey) return;
  const form = element("upload-form");
  const item = await fetchJSON(surveyURL("captures"),{method:"POST",body:new FormData(form)});
  element("upload-dialog").close();
  form.reset();
  await listSurveys();
  await loadSurvey(state.survey.id,item.id);
  notice("Capture saved.");
});
submit("spot-form",async () => {
  if (!state.current || !state.pixel) return;
  const form = element("spot-form");
  const body = Object.fromEntries(new FormData(form));
  [body.x,body.y] = state.pixel;
  await fetchJSON(capURL(state.current.id,"spots"),json(body));
  element("spot-dialog").close();
  form.reset();
  await listSpots();
});
submit("review-form",() => review("verified"));
submit("check-exchange",async () => {
  const form = element("check-exchange");
  const response = await fetchJSON("/api/exchange/verify",{method:"POST",body:new FormData(form)});
  element("restore-exchange").hidden = !response.originals.every(item => item.original_included);
  element("exchange-verification").replaceChildren(
    make("p",response.survey + " · " + response.results.length + " findings · all declared checksums verified."),
    ...response.originals.map(item => make("p",item.name + " · " + (item.original_included ? "Original plane checked" : "Reference only")))
  );
});
click("restore-exchange",async () => {
  const form = element("check-exchange");
  const data = await fetchJSON("/api/exchange/restore",{method:"POST",body:new FormData(form)});
  await listSurveys();
  await loadSurvey(data.survey.id);
  notice("Restored " + data.results + " findings for independent review.");
});
async function boot() {
  const toolData = await fetchJSON("/api/tools");
  setTools(toolData.tools);
  updateFields();
  await listSurveys();
  let recent = null;
  try { recent = JSON.parse(localStorage.getItem("selvedge-last")); } catch {}
  if (recent?.survey && state.workspaces.some(item => item.id === recent.survey)) await loadSurvey(recent.survey,recent.capture);
}
boot().catch(err);
