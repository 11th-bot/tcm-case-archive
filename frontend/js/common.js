/* =========================================================
   公共脚本：请求封装、登录态、导航、提示、分页
   所有页面都先引 stylesheet，再引本文件
   ========================================================= */
const TCM = {
  /* ---------- 登录态 ---------- */
  user() {
    try { return JSON.parse(localStorage.getItem("tcm_user") || "null"); } catch (e) { return null; }
  },
  setUser(u) { localStorage.setItem("tcm_user", JSON.stringify(u)); },
  logout() { localStorage.removeItem("tcm_user"); location.href = "/login.html"; },

  /* ---------- 请求封装 ----------
     统一带 X-User-Id，统一解 {code,message,data}，
     code 非 0 直接抛错，页面只写 try/catch。 */
  async api(path, opts) {
    opts = opts || {};
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    const u = TCM.user();
    if (u && u.id) headers["X-User-Id"] = String(u.id);

    const res = await fetch(path, Object.assign({}, opts, { headers }));
    let body = null;
    try { body = await res.json(); } catch (e) { /* 空响应 */ }

    if (!res.ok || !body || body.code !== 0) {
      const msg = (body && body.message) || ("请求失败 HTTP " + res.status);
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    return body.data;
  },

  /* ---------- 转义：用户数据拼进 innerHTML 前必须过一遍 ---------- */
  esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  },

  /* ---------- 提示条 ---------- */
  showMsg(el, text, type) {
    if (typeof el === "string") el = document.getElementById(el);
    if (!el) return;
    el.textContent = text;
    el.className = "msg show " + (type === "ok" ? "ok" : "error");
    clearTimeout(el._t);
    el._t = setTimeout(() => { el.className = "msg"; }, 4000);
  },

  /* ---------- 顶栏 ----------
     挂在 #nav 上，输出「印章 + 馆名 + 方块导航」的整块顶栏。
     页面只需保留 <div id="nav"></div>，不必各自复制一份头部结构，
     改导航只改这一处。 */
  nav(active) {
    const host = document.getElementById("nav");
    if (!host) return;
    const u = TCM.user();
    const link = (href, label, key) =>
      '<a href="' + href + '"' + (key === active ? ' class="active"' : "") + ">" + label + "</a>";

    host.className = "siteheader";
    // 登录后回到当前页：带上 ?next=；在登录页本身就不再套一层 next（否则登录完又回登录页）
    const onLogin = location.pathname.indexOf("/login") === 0;
    const loginHref = onLogin
      ? "/login.html"
      : "/login.html?next=" + encodeURIComponent(location.pathname + location.search);
    host.innerHTML =
      '<header class="topbar"><div class="topbar-inner">' +
        '<a class="seal" href="/index.html" title="返回馆藏首页">医案<br>馆藏</a>' +
        '<a class="brandbox" href="/index.html">' +
          '<div class="brand-name">中医医案文献检索馆</div>' +
          '<div class="brand-sub">数据库开发技术实训 · 教学 2 班 · 第 3 组</div>' +
        "</a>" +
        '<nav class="topnav">' +
          link("/index.html", "馆藏首页", "home") +
          link("/cases.html", "医案台账", "cases") +
          link("/search.html", "知识检索", "search") +
          link("/stats.html", "数据看板", "stats") +
          (u ? link("/favorites.html", "我的收藏", "favorites") : "") +
          (u
            ? '<span class="who">' + TCM.esc(u.username) +
              '<button type="button" onclick="TCM.logout()">退出</button></span>'
            : link(loginHref, "登录 / 注册", "login")) +
        "</nav>" +
      "</div></header>";
  },

  /* ---------- 页脚 ----------
     各页结构一致，直接追加到 body 末尾；已存在就不重复插。 */
  footer() {
    if (document.querySelector(".footer")) return;
    const el = document.createElement("footer");
    el.className = "footer";
    el.innerHTML =
      '<div class="footer-inner">' +
        "<div><b>中医医案文献检索馆</b> · 数据库开发技术实训 · 2026</div>" +
        "<div>Flask · MySQL · Elasticsearch 7.17 + IK 分词 · 教学演示项目，数据仅供学习使用</div>" +
      "</div>";
    document.body.appendChild(el);
  },

  /* ---------- 通用分页 ----------
     生成「上一页 1 2 3 … N 下一页」，当前页高亮，首尾页时对应按钮置灰。
     页码区每次重绘都重新绑定，所以不存在"翻页后按钮失效"。 */
  pager(hostId, infoId, total, size, page, onGo) {
    const host = document.getElementById(hostId);
    const info = document.getElementById(infoId);
    const pages = Math.max(1, Math.ceil(total / size));

    if (info) info.textContent = "第 " + page + " 页 / 共 " + pages + " 页 · 共 " + total + " 条";
    if (!host) return;
    if (total === 0) { host.innerHTML = ""; return; }

    const nums = [];
    if (pages <= 7) {
      for (let i = 1; i <= pages; i++) nums.push(i);
    } else if (page <= 4) {
      for (let i = 1; i <= 5; i++) nums.push(i);
      nums.push("...", pages);
    } else if (page >= pages - 3) {
      nums.push(1, "...");
      for (let i = pages - 4; i <= pages; i++) nums.push(i);
    } else {
      nums.push(1, "...", page - 1, page, page + 1, "...", pages);
    }

    let html = '<button class="btn btn-ghost" data-page="' + (page - 1) + '"' +
               (page <= 1 ? " disabled" : "") + ">上一页</button><div class=\"pager-nums\">";
    nums.forEach(n => {
      if (n === "...") {
        html += '<span class="page-num dots">…</span>';
      } else {
        html += '<button class="page-num' + (n === page ? " active" : "") +
                '" data-page="' + n + '">' + n + "</button>";
      }
    });
    html += '</div><button class="btn btn-ghost" data-page="' + (page + 1) + '"' +
            (page >= pages ? " disabled" : "") + ">下一页</button>";
    host.innerHTML = html;

    host.querySelectorAll("button[data-page]").forEach(btn => {
      btn.onclick = () => {
        const p = parseInt(btn.dataset.page, 10);
        if (p >= 1 && p <= pages) onGo(p);
      };
    });
  },

  /* ---------- 小工具 ---------- */
  qs(name) { return new URLSearchParams(location.search).get(name) || ""; },

  date(s) { return s ? String(s).replace("T", " ").slice(0, 16) : ""; },
};
