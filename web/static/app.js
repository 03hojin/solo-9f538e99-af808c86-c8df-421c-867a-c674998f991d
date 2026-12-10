// Front-end logic for the oxygen interlock page. Talks only to the local
// JSON API; all numbers originate from the native C++ solver.
"use strict";

const form = document.getElementById("candidate-form");
const verdictBox = document.getElementById("verdict");
const compareBox = document.getElementById("compare");
const compareBody = document.getElementById("compare-body");
const registerBtn = document.getElementById("register-btn");
const bookEl = document.getElementById("book");
const bookCount = document.getElementById("book-count");
const toast = document.getElementById("toast");

let lastVerdict = null;

function showToast(message) {
  toast.textContent = message;
  toast.classList.remove("hidden");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => toast.classList.add("hidden"), 4000);
}

function readForm() {
  const f = new FormData(form);
  const num = (k) => Number(f.get(k));
  return {
    beta: num("beta"),
    kappa: num("kappa"),
    threshold: num("threshold"),
    region: [num("x0"), num("x1"), num("y0"), num("y1")],
    windows: {
      left: form.querySelector('[name="left"]').checked,
      right: form.querySelector('[name="right"]').checked,
      bottom: form.querySelector('[name="bottom"]').checked,
      top: form.querySelector('[name="top"]').checked,
    },
  };
}

function fmt(v, digits = 6) {
  return Number(v).toFixed(digits);
}

function renderVerdict(verdict) {
  lastVerdict = verdict;
  const r64 = verdict.runs["64"];
  const r128 = verdict.runs["128"];
  verdictBox.className = "verdict " + (verdict.released ? "pass" : "interlock");
  verdictBox.innerHTML = verdict.released
    ? `✅ 细格（128）最低格心浓度 <b>${fmt(verdict.fine_cmin)}</b> ≥ 阈值，<b>放行</b>，可入册。`
    : `⛔ 细格（128）最低格心浓度 <b>${fmt(verdict.fine_cmin)}</b> 低于阈值，<b>缺氧联锁</b>，不可入册。`;

  const rows = [
    ["区内最低格心浓度", fmt(r64.cmin), fmt(r128.cmin)],
    ["总进氧", fmt(r64.influx), fmt(r128.influx)],
    ["总耗氧", fmt(r64.consumption), fmt(r128.consumption)],
    ["|进氧−耗氧|", r64.balance_abs.toExponential(2), r128.balance_abs.toExponential(2)],
    ["CG 迭代次数", r64.iterations, r128.iterations],
  ];
  compareBody.innerHTML = rows
    .map(([label, a, b]) => `<tr><td>${label}</td><td>${a}</td><td>${b}</td></tr>`)
    .join("");
  compareBox.classList.remove("hidden");
  registerBtn.disabled = !verdict.released;
}

function showError(message) {
  verdictBox.className = "verdict error";
  verdictBox.textContent = "⚠️ " + message;
  verdictBox.classList.remove("hidden");
  compareBox.classList.add("hidden");
  registerBtn.disabled = true;
}

async function postJSON(url, payload) {
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await resp.json();
  if (!resp.ok) throw new Error(data.error || "请求失败");
  return data;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const verdict = await postJSON("/api/evaluate", readForm());
    renderVerdict(verdict);
  } catch (err) {
    showError(err.message);
  }
});

registerBtn.addEventListener("click", async () => {
  if (!lastVerdict || !lastVerdict.released) return;
  try {
    await postJSON("/api/recipes", readForm());
    showToast("已入册并放行。");
    await loadBook();
  } catch (err) {
    showError(err.message);
  }
});

function renderBook(recipes, capacity) {
  bookCount.textContent = `${recipes.length} / ${capacity}`;
  const tpl = document.getElementById("recipe-template");
  bookEl.innerHTML = "";
  if (recipes.length === 0) {
    bookEl.innerHTML = '<p class="note">暂无在册配方。</p>';
    return;
  }
  for (const r of recipes) {
    const node = tpl.content.cloneNode(true);
    node.querySelector(".rname").textContent = r.name;
    const status = node.querySelector(".status");
    status.textContent = r.status === "pass" ? "放行" : "缺氧联锁";
    status.className = "status " + r.status;
    node.querySelector(".recipe-meta").textContent =
      `β=${r.beta} ｜ κ=${r.kappa} ｜ 阈值=${r.threshold} ｜ 细胞区 [${r.region.join(", ")}]`;
    const r64 = r.runs["64"], r128 = r.runs["128"];
    node.querySelector(".recipe-runs").textContent =
      `细格最低 ${fmt(r128.cmin)}（粗格 ${fmt(r64.cmin)}）｜ 细格总进氧 ${fmt(r128.influx)} ` +
      `｜ 平衡差 ${r128.balance_abs.toExponential(2)}`;
    for (const key of ["left", "right", "bottom", "top"]) {
      node.querySelector(`[data-w="${key}"]`).checked = !!r.windows[key];
    }
    node.querySelector(".del").addEventListener("click", async () => {
      const resp = await fetch(`/api/recipes/${r.id}`, { method: "DELETE" });
      if (resp.ok) { showToast("已删除。"); await loadBook(); }
      else showToast("删除失败。");
    });
    node.querySelector(".recalc").addEventListener("click", async () => {
      const windows = {};
      for (const key of ["left", "right", "bottom", "top"]) {
        windows[key] = node.querySelector(`[data-w="${key}"]`).checked;
      }
      try {
        const updated = await postJSON(`/api/recipes/${r.id}/windows`, { windows });
        showToast(updated.status === "pass" ? "重算完成：放行。" : "重算完成：触发缺氧联锁。");
        await loadBook();
      } catch (err) {
        showError(err.message);
        await loadBook();
      }
    });
    bookEl.appendChild(node);
  }
}

async function loadBook() {
  const resp = await fetch("/api/recipes");
  const data = await resp.json();
  renderBook(data.recipes, data.capacity);
}

loadBook().catch((err) => showError(err.message));
