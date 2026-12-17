/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* LostItemBoard 画面の小さな動き（ライブラリ非依存） */
(function () {
  "use strict";

  // サイドメニュー（スマホ）
  var side = document.querySelector(".lib-side");
  document.querySelectorAll("[data-toggle-side]").forEach(function (btn) {
    btn.addEventListener("click", function (e) {
      e.stopPropagation();
      side.classList.toggle("open");
    });
  });
  document.addEventListener("click", function (e) {
    if (side && side.classList.contains("open") && !side.contains(e.target)) side.classList.remove("open");
  });

  // 確認ダイアログ
  document.querySelectorAll("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      var submitter = e.submitter;
      var msg = (submitter && submitter.dataset.confirm) || f.dataset.confirm;
      if (msg && !window.confirm(msg)) e.preventDefault();
    });
  });
  document.querySelectorAll("button[data-confirm]").forEach(function (b) {
    if (b.form && b.form.hasAttribute("data-confirm")) return;
    b.addEventListener("click", function (e) {
      if (!window.confirm(b.dataset.confirm)) e.preventDefault();
    });
  });

  // 一覧の一括選択
  var bulk = document.querySelector(".bulk-bar");
  if (bulk) {
    var boxes = Array.prototype.slice.call(document.querySelectorAll("input[name=ids]"));
    var all = document.querySelector("#check-all");
    var counter = bulk.querySelector("[data-count]");
    var refresh = function () {
      var n = boxes.filter(function (b) { return b.checked; }).length;
      counter.textContent = n;
      bulk.classList.toggle("show", n > 0);
      if (all) all.checked = n > 0 && n === boxes.length;
    };
    boxes.forEach(function (b) { b.addEventListener("change", refresh); });
    if (all) all.addEventListener("change", function () {
      boxes.forEach(function (b) { b.checked = all.checked; });
      refresh();
    });
    var actionSel = bulk.querySelector("select[name=action]");
    var moveSel = bulk.querySelector("[data-move]");
    if (actionSel && moveSel) {
      var syncMove = function () { moveSel.classList.toggle("d-none", actionSel.value !== "move"); };
      actionSel.addEventListener("change", syncMove);
      syncMove();
    }
    refresh();
  }

  // 写真選択時のプレビュー
  document.querySelectorAll("input[type=file][data-preview]").forEach(function (input) {
    var box = document.querySelector(input.dataset.preview);
    input.addEventListener("change", function () {
      box.innerHTML = "";
      Array.prototype.slice.call(input.files || []).slice(0, 12).forEach(function (file) {
        if (!/^image\//.test(file.type)) return;
        var img = document.createElement("img");
        img.className = "thumb";
        img.alt = file.name;
        img.src = URL.createObjectURL(file);
        box.appendChild(img);
      });
    });
  });

  // デモアカウントのワンクリック入力
  document.querySelectorAll("[data-demo-login]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var f = btn.closest("form") || document.querySelector("form.login-form");
      f.querySelector("[name=username]").value = btn.dataset.user;
      f.querySelector("[name=password]").value = btn.dataset.pass;
      f.submit();
    });
  });

  // カテゴリ選択で貴重品チェックを補助
  var cat = document.querySelector("select[name=category][data-valuable-map]");
  var val = document.querySelector("input[name=is_valuable]");
  if (cat && val) {
    var map = JSON.parse(cat.dataset.valuableMap || "{}");
    cat.addEventListener("change", function () { if (map[cat.value]) val.checked = true; });
  }

  // 印刷ボタン（CSP でインラインの onclick を使わないため）
  document.querySelectorAll("[data-print]").forEach(function (btn) {
    btn.addEventListener("click", function () { window.print(); });
  });

  // 戻る: 履歴があれば戻り、新しいタブで開いた場合はリンク先（ホーム）へ
  document.querySelectorAll("[data-back]").forEach(function (a) {
    a.addEventListener("click", function (e) {
      if (window.history.length > 1) {
        e.preventDefault();
        window.history.back();
      }
    });
  });

  // 選択に応じてページを切り替える（ラベルの用紙・開始位置など）
  document.querySelectorAll("select[data-nav]").forEach(function (sel) {
    sel.addEventListener("change", function () {
      var base = sel.dataset.nav;
      location.href = base + (base.indexOf("?") < 0 ? "?" : "&") +
        encodeURIComponent(sel.dataset.navParam) + "=" + encodeURIComponent(sel.value);
    });
  });

  // 印刷ページ: ?autoprint=1 で自動印刷
  if (/[?&]autoprint=1/.test(location.search)) window.addEventListener("load", function () { window.print(); });
})();
