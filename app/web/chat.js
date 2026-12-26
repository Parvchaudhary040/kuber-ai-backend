"use strict";

const $ = selector => document.querySelector(selector);
const input = $("#message");
const panel = $("#panel");
const content = $("#content");
const thread = $("#thread");
const userId = localStorage.getItem("kuber-user") || "demo-" + crypto.randomUUID();
localStorage.setItem("kuber-user", userId);
let busy = false;

function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (className) el.className = className;
  return el;
}

function button(text, action, style) {
  const el = node("button", text, style);
  el.type = "button";
  el.onclick = action;
  return el;
}

// Keep decimal strings intact, including paise, when adding Indian digit grouping.
function inr(value) {
  const [whole, fraction] = value.split(".");
  return "₹" + BigInt(whole).toLocaleString("en-IN") + (fraction ? "." + fraction : "");
}

function day(value) {
  return new Date(value).toLocaleDateString("en-IN", { dateStyle: "medium", timeZone: "Asia/Kolkata" });
}

function title(value) {
  return value[0].toUpperCase() + value.slice(1);
}

async function api(path, body) {
  const headers = { "X-User-ID": userId };
  const binary = body instanceof Blob;
  if (body) headers["Content-Type"] = binary ? body.type : "application/json";
  let response;
  try {
    response = await fetch(path, {
      method: body ? "POST" : "GET", headers,
      body: binary ? body : JSON.stringify(body),
      signal: AbortSignal.timeout(45000), cache: "no-store"
    });
  } catch {
    throw new Error("Connection interrupted. Check Activity before repeating a request.");
  }
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) {
    throw new Error(result?.message || result?.errors?.[0]?.message || "Kuber could not complete that request.");
  }
  return result;
}

function setName(name) {
  $("#name").textContent = name;
  $("#avatar").textContent = Array.from(name)[0].toUpperCase();
}

setName(localStorage.getItem("kuber-name") || "Parv");
const hour = new Date().getHours();
$("#greeting").textContent = "Good " + (hour < 12 ? "morning" : hour < 17 ? "afternoon" : "evening");
for (const card of document.querySelectorAll(".suggestions button")) {
  card.insertAdjacentHTML("beforeend", '<svg class="arrow" aria-hidden="true"><use href="#up-right"/></svg>');
}

function showRate(price) {
  $("#price").textContent = inr(price).replace(/\.00$/, "") + "/g";
}
api("/gold/price").then(data => showRate(data.price)).catch(() => { $("#price").textContent = "Unavailable"; });

function sizeInput() {
  input.style.height = "auto";
  input.style.height = input.scrollHeight + "px";
}
function draft(text) {
  if (busy) return;
  input.value = text;
  sizeInput();
  input.focus();
}
input.oninput = sizeInput;
for (const el of document.querySelectorAll("[data-prompt]")) {
  el.onclick = () => {
    draft(el.dataset.prompt);
    const match = /[\d,]+/.exec(input.value);
    if (match) input.setSelectionRange(match.index, match.index + match[0].length);
  };
}

function setBusy(value) {
  busy = value;
  for (const el of document.querySelectorAll("button:not(dialog button), textarea")) el.disabled = value;
}

function line(label, value) {
  const row = node("div", null, "line");
  row.append(node("span", label), node("strong", value));
  return row;
}

function options(...buttons) {
  const bar = node("div", null, "options");
  bar.append(...buttons);
  return bar;
}

function detail(heading, ...children) {
  const card = node("div", null, "detail");
  card.append(node("h3", heading), ...children);
  return card;
}

function sipCard(sip) {
  const card = detail(title(sip.frequency) + " gold SIP",
    line("Amount", inr(sip.amount)), line("Status", title(sip.status)));
  if (sip.status === "active") card.append(line("Next instalment", day(sip.next_due)));
  card.append(node("small", "SIP ID · " + sip.id));
  if (sip.status === "cancelled") return card;
  function manage(action) {
    if (action === "cancel" && !window.confirm("Cancel this SIP permanently?")) return;
    panel.close();
    conversation(title(action) + " my " + inr(sip.amount) + " " + sip.frequency + " SIP",
      async () => ({ sip: await api("/sips/" + sip.id + "/" + action, {}) }));
  }
  const action = sip.status === "active" ? "pause" : "resume";
  const controls = options(button(title(action), () => manage(action)), button("Cancel SIP", () => manage("cancel")));
  controls.dataset.sip = sip.id;
  card.append(controls);
  return card;
}

function renderAnswer(reply, data) {
  if (data.price) showRate(data.price);
  if (data.quote) {
    const q = data.quote;
    thread.querySelectorAll('[data-quote="' + q.id + '"]').forEach(el => el.remove());
    if (data.action === "confirm_purchase" && q.requires_confirmation) {
      const confirm = button("Confirm purchase", () => send("confirm " + q.id, "Confirm purchase of " + inr(q.amount)), "primary");
      confirm.dataset.quote = q.id;
      const until = new Date(q.expires_at).toLocaleTimeString("en-IN", { timeStyle: "short" });
      reply.append("Here’s your simulated quote. Review it before confirming.",
        detail("Digital gold", line("Amount", inr(q.amount)), line("Price per gram", inr(q.price)),
          line("Gold quantity", q.grams + " g"), node("small", "Quote valid until " + until), options(confirm)));
      return;
    }
  }
  if (data.receipt) {
    const r = data.receipt;
    thread.querySelectorAll('[data-quote="' + r.origin_id + '"]').forEach(el => el.remove());
    reply.append(detail("Simulated purchase confirmed", line("Amount", inr(r.amount)),
      line("Gold purchased", r.grams + " g"), node("small", "Receipt · " + r.id)));
    return;
  }
  if (data.sip || data.sips?.length) {
    if (data.sips) reply.append(data.reply);
    for (const sip of data.sip ? [data.sip] : data.sips) {
      thread.querySelectorAll('[data-sip="' + sip.id + '"]').forEach(el => el.remove());
      reply.append(sipCard(sip));
    }
    return;
  }
  if (data.summary) {
    const { total, count, by_category } = data.summary;
    reply.append(detail("All-time expenses", line("Total", inr(total)), line("Entries", count),
      ...Object.entries(by_category).map(([k, v]) => line(title(k), inr(v)))));
    return;
  }
  if (data.anomalies) {
    reply.append(detail("Transaction log", line("Events checked", data.events_received),
      line("Unique charges", data.unique_charges), line("Issues found", data.anomalies.length)));
    for (const item of data.anomalies) {
      reply.append(detail(title(item.code.replaceAll("_", " ")), node("p", item.message),
        node("small", item.transaction_id + " · " + item.event_ids.join(", "))));
    }
    return;
  }
  reply.append(node("p", data.reply));
  if (data.expense) reply.append(options(button("Show total expenses", () => send("Show my total expenses"))));
  if (data.action === "offer_quote" || data.price) {
    reply.append(options(button("Request a quote", () => draft("Buy gold for ₹" + (data.amount || "500")))));
  }
}

async function conversation(label, request) {
  if (busy) return;
  $("#welcome").hidden = true;
  $("#clear").hidden = thread.hidden = false;
  $("#hint").textContent = "";
  const question = node("div", label, "me");
  const reply = node("div", "Thinking…", "bot pending");
  thread.append(question, reply);
  setBusy(true);
  reply.scrollIntoView({ block: "end" });
  try {
    const data = await request();
    reply.replaceChildren();
    renderAnswer(reply, data);
  } catch (error) {
    reply.textContent = error.message;
  } finally {
    reply.classList.remove("pending");
    setBusy(false);
    question.scrollIntoView({ block: "start" });
    if (!panel.open && matchMedia("(pointer:fine)").matches) input.focus({ preventScroll: true });
  }
}

function send(message, label = message) {
  return conversation(label, () => api("/chat", { message }));
}
$("#composer").onsubmit = event => {
  event.preventDefault();
  const text = input.value.trim();
  if (!text || busy) return;
  draft("");
  send(text);
};
input.onkeydown = event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("#composer").requestSubmit();
  }
};
$("#rate").onclick = () => send("What is the gold price today?");
$("#clear").onclick = () => {
  thread.replaceChildren();
  $("#clear").hidden = thread.hidden = true;
  $("#welcome").hidden = false;
  $("#hint").textContent = "";
  draft("");
};

function openPanel(heading, ...children) {
  $("#title").textContent = heading;
  content.replaceChildren(...children);
  panel.showModal();
}
$("#dismiss").onclick = () => panel.close();
panel.onclick = event => {
  if (event.target !== panel) return;
  const rect = panel.getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right ||
      event.clientY < rect.top || event.clientY > rect.bottom) panel.close();
};
$("#profile").onclick = () => {
  const name = node("input");
  name.maxLength = 20;
  name.value = $("#name").textContent;
  const label = node("label", "Display name");
  label.append(name);
  const save = button("Save name", () => {
    const value = name.value.trim();
    if (!value) return name.focus();
    localStorage.setItem("kuber-name", value);
    setName(value);
    panel.close();
  }, "primary");
  const reset = button("Start fresh demo", () => {
    if (!window.confirm("Switch to a new demo user? Existing activity will stay on the server. Active SIPs will keep running.")) return;
    localStorage.removeItem("kuber-user");
    location.reload();
  });
  openPanel("Demo profile", label, node("small", "Demo user · " + userId), options(save, reset));
};

$("#activity").onclick = () => {
  const tabs = node("div", null, "tabs");
  const list = node("div");
  let selected;
  async function load(path) {
    selected = path;
    for (const tab of tabs.children) tab.setAttribute("aria-pressed", tab.dataset.path === path);
    list.textContent = "Loading…";
    try {
      const rows = await api(path);
      if (selected !== path) return;
      list.textContent = rows.length ? "" : "No activity here yet.";
      for (const row of rows) {
        if (path === "/sips") list.append(sipCard(row));
        else if (path === "/expenses") list.append(detail(title(row.category), line(day(row.created_at), inr(row.amount))));
        else list.append(detail(row.source === "sip" ? "SIP instalment" : "Gold purchase",
          line(day(row.created_at), inr(row.amount)), line("Gold", row.grams + " g"), node("small", "Receipt · " + row.id)));
      }
    } catch (error) {
      if (selected === path) list.textContent = error.message;
    }
  }
  for (const [label, path] of [["Ledger", "/ledger"], ["SIPs", "/sips"], ["Expenses", "/expenses"]]) {
    const tab = button(label, () => load(path));
    tab.dataset.path = path;
    tabs.append(tab);
  }
  openPanel("Activity", tabs, list);
  load("/ledger");
};

function menu(open) {
  $("#actions").hidden = !open;
  $("#add").setAttribute("aria-expanded", open);
}
$("#add").onclick = () => recorder ? stopRecording(true) : menu($("#actions").hidden);
document.addEventListener("click", event => {
  if (!event.target.closest("#add")) menu(false);
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape") menu(false);
});

function checkLog(file) {
  panel.close();
  conversation(file ? "Check " + file.name : "Check the sample transaction log", async () => {
    const log = file ? file.slice(0, file.size, "application/json") : await api("/demo/sample-log");
    return api("/reconciliation", log);
  });
}
$("#check").onclick = $("#logs").onclick = () => {
  openPanel("Check transactions",
    node("p", "Check a JSON event log for duplicate charges, missing confirmations and other issues. This won’t change your ledger."),
    options(button("Check sample log", () => checkLog(), "primary"),
      button("Upload JSON", () => $("#json").click())));
};
$("#json").onchange = event => {
  const file = event.target.files[0];
  if (file) checkLog(file);
  event.target.value = "";
};

const hint = $("#hint");
const mic = $("#mic");
let recorder;
let timer;

async function transcribe(audio) {
  setBusy(true);
  hint.textContent = "Transcribing…";
  try {
    if (audio.size > 10 * 1024 * 1024) throw new Error("Use a recording under 10 MiB.");
    const data = await api("/voice/transcribe", audio);
    input.value = data.transcript;
    sizeInput();
    hint.textContent = "Review the transcript before sending.";
  } catch (error) {
    hint.textContent = error.message;
  } finally {
    setBusy(false);
  }
}

function stopRecording(discard) {
  clearTimeout(timer);
  const current = recorder;
  recorder = null;
  mic.classList.remove("recording");
  mic.title = "Record voice message";
  mic.setAttribute("aria-label", mic.title);
  $("#add").title = "More actions";
  $("#add").setAttribute("aria-label", $("#add").title);
  $("#add").style.transform = "";
  current.stream.getTracks().forEach(track => track.stop());
  if (discard) {
    current.onstop = null;
    hint.textContent = "Recording discarded.";
    setBusy(false);
  }
  if (current.state !== "inactive") current.stop();
}

mic.onclick = async () => {
  if (recorder) return stopRecording(false);
  if (input.value.trim()) {
    hint.textContent = "Send or clear your draft before recording.";
    return;
  }
  let stream;
  setBusy(true);
  try {
    hint.textContent = "Waiting for microphone…";
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const current = new MediaRecorder(stream);
    const chunks = [];
    current.ondataavailable = event => chunks.push(event.data);
    current.onstop = () => {
      if (recorder === current) stopRecording(false);
      transcribe(new Blob(chunks, { type: current.mimeType }));
    };
    current.start();
    recorder = current;
    mic.disabled = $("#add").disabled = false;
    mic.title = "Stop and transcribe";
    mic.setAttribute("aria-label", mic.title);
    mic.classList.add("recording");
    $("#add").title = "Discard recording";
    $("#add").setAttribute("aria-label", $("#add").title);
    $("#add").style.transform = "rotate(45deg)";
    hint.textContent = "Recording… Tap the mic to stop.";
    timer = setTimeout(() => stopRecording(false), 60000);
  } catch {
    stream?.getTracks().forEach(track => track.stop());
    hint.textContent = "Microphone unavailable. Use + to upload audio.";
    setBusy(false);
  }
};
$("#upload").onclick = () => {
  if (input.value.trim()) hint.textContent = "Send or clear your draft before uploading.";
  else $("#audio").click();
};
$("#audio").onchange = event => {
  const file = event.target.files[0];
  if (file) transcribe(file);
  event.target.value = "";
};
window.addEventListener("pagehide", () => {
  if (recorder) stopRecording(true);
});
