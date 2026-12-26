const state = {
  token: localStorage.getItem("nd_token") || "",
  user: JSON.parse(localStorage.getItem("nd_user") || "null"),
  selectedTag: "",
  selectedWorkId: null,
  selectedDoulistId: null,
  doulistFilter: "all",
  followModalMode: "following",
  myDoulists: [],
  starDraft: 5,
};

function showToast(msg, isError = false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = isError ? "toast error" : "toast";
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => {
    el.className = "toast hidden";
  }, 3000);
}

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (state.token) {
    headers["Authorization"] = `Bearer ${state.token}`;
  }
  const resp = await fetch(path, { ...options, headers });
  let data = null;
  try {
    data = await resp.json();
  } catch {
    data = null;
  }
  if (!resp.ok) {
    if (resp.status === 401 && state.token) {
      clearAuth();
    }
    const detail = data?.detail;
    const msg = Array.isArray(detail)
      ? detail.map((d) => d.msg).join("; ")
      : detail || `请求失败 (${resp.status})`;
    throw new Error(msg);
  }
  return data;
}

function setAuth(token, user) {
  state.token = token;
  state.user = user;
  localStorage.setItem("nd_token", token);
  localStorage.setItem("nd_user", JSON.stringify(user));
  renderAuthHeader();
}

function clearAuth() {
  state.token = "";
  state.user = null;
  state.myDoulists = [];
  localStorage.removeItem("nd_token");
  localStorage.removeItem("nd_user");
  renderAuthHeader();
}

function renderAuthHeader() {
  const box = document.getElementById("authStatus");
  if (state.user) {
    box.innerHTML = `
      <span>欢迎，<strong>${esc(state.user.nickname)}</strong> (@${esc(state.user.username)})</span>
      <button class="btn small ghost" onclick="handleLogout()">退出</button>
    `;
  } else {
    box.innerHTML = `
      <span class="muted">游客模式</span>
      <button class="btn small primary" onclick="switchTab('profile')">登录 / 注册</button>
    `;
  }
}

function switchTab(tabName) {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tabName}`);
  });
  if (tabName === "works") {
    loadWorks();
  } else if (tabName === "leaderboard") {
    loadLeaderboard("");
  } else if (tabName === "doulists") {
    loadDoulists();
  } else if (tabName === "community") {
    loadFeed();
    loadUsers();
  } else if (tabName === "profile") {
    renderProfileTab();
  }
}

document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

function coverHtml(work) {
  const icon = work.work_type === "book" ? "📖" : "🎬";
  if (!work.cover_url) {
    return `<div class="cover-box">${icon}<br/>${esc(work.title.slice(0, 6))}</div>`;
  }
  return `
    <div class="cover-box">
      <img src="${esc(work.cover_url)}" referrerpolicy="no-referrer"
           onerror="this.parentElement.innerHTML='${icon}'" alt="${esc(work.title)}" />
    </div>
  `;
}

function typeBadge(workType) {
  return workType === "book"
    ? `<span class="badge book">图书</span>`
    : `<span class="badge">电影</span>`;
}

async function loadTags() {
  try {
    const data = await api("/api/tags");
    const bar = document.getElementById("tagBar");
    const chips = [
      `<button class="tag-chip ${state.selectedTag === "" ? "active" : ""}" onclick="selectTag('')">全部标签</button>`,
      ...data.items.slice(0, 24).map(
        (t) => `<button class="tag-chip ${state.selectedTag === t.name ? "active" : ""}"
          onclick="selectTag('${esc(t.name)}')">${esc(t.name)} (${t.work_count})</button>`
      ),
    ];
    bar.innerHTML = chips.join("");
  } catch (e) {
    showToast(e.message, true);
  }
}

function selectTag(tagName) {
  state.selectedTag = tagName;
  loadTags();
  loadWorks();
}

function resetFilters() {
  document.getElementById("searchInput").value = "";
  document.getElementById("typeFilter").value = "";
  document.getElementById("sortSelect").value = "rating";
  state.selectedTag = "";
  loadTags();
  loadWorks();
}

async function loadWorks() {
  const q = document.getElementById("searchInput").value.trim();
  const workType = document.getElementById("typeFilter").value;
  const sort = document.getElementById("sortSelect").value;
  const params = new URLSearchParams({ sort, limit: "60" });
  if (q) params.set("q", q);
  if (workType) params.set("work_type", workType);
  if (state.selectedTag) params.set("tag", state.selectedTag);

  try {
    const data = await api(`/api/works?${params.toString()}`);
    document.getElementById("worksCountText").textContent = `共检索到 ${data.total} 部作品`;
    const grid = document.getElementById("worksGrid");
    if (!data.items.length) {
      grid.innerHTML = `<div class="card muted">未找到符合条件的作品</div>`;
      return;
    }
    grid.innerHTML = data.items
      .map(
        (w) => `
      <div class="work-card" onclick="openWorkModal(${w.id})">
        ${coverHtml(w)}
        <div class="work-body">
          <div class="work-title">${typeBadge(w.work_type)}${esc(w.title)}</div>
          <div class="work-sub">${esc(w.creator)} · ${w.release_year || "年份未知"}</div>
          <div class="rating-line">
            ★ ${Number(w.avg_rating).toFixed(2)}
            <span>(${w.rating_count}人评分${w.douban_rating ? ` · 豆瓣参考 ${w.douban_rating}` : ""})</span>
          </div>
          <div class="mini-tags">
            ${(w.tags || []).slice(0, 4).map((t) => `<span class="mini-tag">${esc(t)}</span>`).join("")}
          </div>
        </div>
      </div>`
      )
      .join("");
  } catch (e) {
    showToast(e.message, true);
  }
}

document.getElementById("searchInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter") loadWorks();
});
document.getElementById("typeFilter").addEventListener("change", loadWorks);
document.getElementById("sortSelect").addEventListener("change", loadWorks);

function renderDistBars(d) {
  const total = Math.max(d.total_ratings || d.rating_count || 0, 1);
  return [5, 4, 3, 2, 1]
    .map((star) => {
      const cnt = d[`star_${star}`] || 0;
      const pct = Math.round((cnt / total) * 100);
      return `
      <div class="dist-line">
        <span style="width:26px">${star}星</span>
        <div class="dist-track"><div class="dist-fill" style="width:${pct}%"></div></div>
        <span style="width:26px;text-align:right">${cnt}</span>
      </div>`;
    })
    .join("");
}

async function loadLeaderboard(workType, btnEl) {
  if (btnEl) {
    document.querySelectorAll("#tab-leaderboard .pill").forEach((b) => b.classList.remove("active"));
    btnEl.classList.add("active");
  }
  const params = new URLSearchParams({ limit: "30" });
  if (workType) params.set("work_type", workType);
  try {
    const data = await api(`/api/works/leaderboard?${params.toString()}`);
    const list = document.getElementById("leaderboardList");
    list.innerHTML = data.items
      .map((item, idx) => {
        const rank = workType ? item.category_rank : item.overall_rank;
        return `
        <div class="card lb-row" onclick="openWorkModal(${item.id})">
          <div class="lb-left">
            <div class="lb-rank ${rank <= 3 ? "top3" : ""}">${rank}</div>
            <div>
              <div class="work-title">${typeBadge(item.work_type)}${esc(item.title)}</div>
              <div class="work-sub">${esc(item.creator)} · ${item.release_year || ""}</div>
              <div class="rating-line">★ ${Number(item.avg_rating).toFixed(2)} <span>(${item.rating_count}人)</span></div>
            </div>
          </div>
          <div class="dist-bars">${renderDistBars(item)}</div>
        </div>`;
      })
      .join("");
  } catch (e) {
    showToast(e.message, true);
  }
}

async function ensureMyDoulists() {
  if (!state.user) {
    state.myDoulists = [];
    return;
  }
  try {
    const res = await api(`/api/doulists?user_id=${state.user.id}`);
    state.myDoulists = res.items || [];
  } catch {
    state.myDoulists = [];
  }
}

async function openWorkModal(workId) {
  state.selectedWorkId = workId;
  await ensureMyDoulists();
  try {
    const data = await api(`/api/works/${workId}`);
    const w = data.work;
    const dist = data.distribution || { total_ratings: 0, star_5: 0, star_4: 0, star_3: 0, star_2: 0, star_1: 0 };
    const myStatus = data.my_status;
    const myReview = data.my_review;
    state.starDraft = myReview ? myReview.rating : 5;

    const statusBtns = state.user
      ? ["wish", "doing", "done"]
          .map((st) => {
            const labels = { wish: "想看 / 想读", doing: "在看 / 在读", done: "看过 / 读过" };
            return `<button class="btn small ${myStatus === st ? "active-status" : "ghost"}"
              onclick="setStatus(${w.id}, '${st}')">${labels[st]}</button>`;
          })
          .join(" ")
      : `<span class="muted">登录后可标记状态、打分与评论</span>`;

    const doulistAdder =
      state.user && state.myDoulists.length
        ? `
        <div class="row-between mt-16" style="gap:8px;flex-wrap:wrap">
          <select id="addDoulistSelect">
            ${state.myDoulists.map((d) => `<option value="${d.id}">${esc(d.title)}</option>`).join("")}
          </select>
          <input type="text" id="addDoulistRec" placeholder="写一句推荐语（可选）" style="flex:1;min-width:160px" />
          <button class="btn small primary" onclick="addWorkToSelectedDoulist(${w.id})">加入片单</button>
        </div>`
        : state.user
        ? `<div class="muted mt-16">去「片单/书单」页创建列表后，可将作品加入列表</div>`
        : "";

    const reviewFormHtml = state.user
      ? `
      <div class="card mt-16" style="background:#f9fbf9">
        <div class="row-between">
          <strong>${myReview ? "修改我的评分与短评" : "写短评"}</strong>
          <div>
            ${[1, 2, 3, 4, 5]
              .map(
                (s) =>
                  `<button type="button" class="star-btn ${state.starDraft === s ? "selected" : ""}" onclick="pickStar(${s}, this)">${s} 星</button>`
              )
              .join(" ")}
          </div>
        </div>
        <textarea id="reviewContentInput" rows="3" style="width:100%;margin-top:8px" placeholder="写下你的评价...">${esc(
          myReview?.content || ""
        )}</textarea>
        <div class="row-between mt-16" style="margin-top:8px">
          <button class="btn primary" onclick="submitReview(${w.id}, ${myReview ? myReview.id : "null"})">
            ${myReview ? "保存修改" : "发表短评"}
          </button>
          ${
            myReview
              ? `<button class="btn danger" onclick="deleteReview(${myReview.id}, ${w.id})">删除我的短评</button>`
              : ""
          }
        </div>
      </div>`
      : "";

    const reviewsHtml = data.reviews.length
      ? data.reviews
          .map(
            (r) => `
        <div class="review-card">
          <div class="row-between">
            <div>
              <a class="user-link" href="javascript:void(0)" onclick="openUserModal(${r.user_id})">${esc(r.nickname)}</a>
              ${r.is_seed ? `<span class="badge neutral">豆瓣示例</span>` : `<span class="badge">社区用户</span>`}
              <span style="color:var(--amber);font-weight:700"> ${"★".repeat(r.rating)}${"☆".repeat(5 - r.rating)}</span>
            </div>
            <div>
              ${
                state.user && state.user.id !== r.user_id
                  ? `<button class="btn small ${r.is_liked ? "active-status" : "ghost"}"
                      onclick="toggleLike(${r.id}, ${r.is_liked}, ${w.id})">
                      👍 有用 (${r.like_count})
                    </button>`
                  : `<span class="muted">👍 有用 (${r.like_count})</span>`
              }
            </div>
          </div>
          <p style="margin:8px 0 4px">${esc(r.content || "（仅评分）")}</p>
          <div class="muted">${new Date(r.created_at).toLocaleString()}</div>
        </div>`
          )
          .join("")
      : `<p class="muted">暂无短评，快来抢沙发！</p>`;

    document.getElementById("workModalBody").innerHTML = `
      <div class="modal-header">
        ${coverHtml(w)}
        <div style="flex:1">
          <h2 style="margin:0 0 4px">${typeBadge(w.work_type)}${esc(w.title)}</h2>
          <div class="muted">${esc(w.original_title)}</div>
          <div class="muted" style="margin:4px 0">导演/作者：${esc(w.creator)} · 年份：${w.release_year || "未知"}</div>
          <div class="mini-tags" style="margin:6px 0">${data.tags.map((t) => `<span class="mini-tag">${esc(t)}</span>`).join("")}</div>
          <div class="rating-line">本站评分 ★ ${Number(w.avg_rating).toFixed(2)} <span>(${w.rating_count}人评分${
      w.douban_rating ? ` · 豆瓣参考 ${w.douban_rating}` : ""
    })</span></div>
        </div>
      </div>
      <div class="dist-bars" style="width:100%;max-width:360px;margin-bottom:12px">${renderDistBars(dist)}</div>
      <p style="font-size:14px">${esc(w.summary || "暂无简介")}</p>
      <div style="margin:12px 0"><strong>状态标记：</strong>${statusBtns}</div>
      ${doulistAdder}
      ${reviewFormHtml}
      <h3 style="margin-top:20px">短评列表 (${data.reviews.length})</h3>
      ${reviewsHtml}
    `;
    document.getElementById("workModal").classList.remove("hidden");
  } catch (e) {
    showToast(e.message, true);
  }
}

function closeWorkModal() {
  document.getElementById("workModal").classList.add("hidden");
}

function closeUserModal() {
  document.getElementById("userModal").classList.add("hidden");
}

function closeFollowModal() {
  document.getElementById("followModal").classList.add("hidden");
}

function closeModalOnBackdrop(e) {
  if (e.target.id === "workModal") closeWorkModal();
  if (e.target.id === "userModal") closeUserModal();
  if (e.target.id === "followModal") closeFollowModal();
}

function pickStar(val, btnEl) {
  state.starDraft = val;
  btnEl.parentElement.querySelectorAll(".star-btn").forEach((b, idx) => {
    b.classList.toggle("selected", idx + 1 === val);
  });
}

async function setStatus(workId, st) {
  try {
    await api(`/api/works/${workId}/status`, {
      method: "PUT",
      body: JSON.stringify({ status: st }),
    });
    showToast("状态标记已更新");
    openWorkModal(workId);
  } catch (e) {
    showToast(e.message, true);
  }
}

async function submitReview(workId, reviewId) {
  const content = document.getElementById("reviewContentInput").value.trim();
  try {
    if (reviewId) {
      await api(`/api/reviews/${reviewId}`, {
        method: "PUT",
        body: JSON.stringify({ rating: state.starDraft, content }),
      });
      showToast("短评已修改，统计已实时更新");
    } else {
      await api(`/api/works/${workId}/reviews`, {
        method: "POST",
        body: JSON.stringify({ rating: state.starDraft, content }),
      });
      showToast("短评发表成功，统计已实时更新");
    }
    openWorkModal(workId);
    loadWorks();
  } catch (e) {
    showToast(e.message, true);
  }
}

async function deleteReview(reviewId, workId) {
  try {
    await api(`/api/reviews/${reviewId}`, { method: "DELETE" });
    showToast("短评已删除，统计已实时更新");
    openWorkModal(workId);
    loadWorks();
  } catch (e) {
    showToast(e.message, true);
  }
}

async function toggleLike(reviewId, isLiked, workId) {
  try {
    await api(`/api/reviews/${reviewId}/like`, {
      method: isLiked ? "DELETE" : "POST",
    });
    openWorkModal(workId);
  } catch (e) {
    showToast(e.message, true);
  }
}

async function addWorkToSelectedDoulist(workId) {
  const doulistId = document.getElementById("addDoulistSelect").value;
  const recommendation = document.getElementById("addDoulistRec").value.trim();
  try {
    await api(`/api/doulists/${doulistId}/items`, {
      method: "POST",
      body: JSON.stringify({ work_id: workId, recommendation }),
    });
    showToast("已加入片单/书单");
  } catch (e) {
    showToast(e.message, true);
  }
}

// 片单 / 书单
document.getElementById("createDoulistForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!state.user) {
    showToast("请先登录后再创建片单/书单", true);
    switchTab("profile");
    return;
  }
  const title = document.getElementById("doulistTitle").value.trim();
  const description = document.getElementById("doulistDesc").value.trim();
  try {
    const res = await api("/api/doulists", {
      method: "POST",
      body: JSON.stringify({ title, description }),
    });
    document.getElementById("doulistTitle").value = "";
    document.getElementById("doulistDesc").value = "";
    showToast("片单创建成功");
    await loadDoulists();
    viewDoulist(res.doulist.id);
  } catch (err) {
    showToast(err.message, true);
  }
});

function setDoulistFilter(mode, btnEl) {
  state.doulistFilter = mode;
  document.querySelectorAll("#doulistFilterPills .pill").forEach((b) => {
    b.classList.toggle("active", b.dataset.filter === mode);
  });
  if (btnEl) btnEl.classList.add("active");
  loadDoulists();
}

function openDoulistFromOutside(doulistId) {
  closeUserModal();
  closeWorkModal();
  state.doulistFilter = "all";
  state.selectedDoulistId = doulistId;
  document.querySelectorAll("#doulistFilterPills .pill").forEach((b) => {
    b.classList.toggle("active", b.dataset.filter === "all");
  });
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === "doulists");
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === "tab-doulists");
  });
  loadDoulists(doulistId);
}

async function loadDoulists(preferredId = null) {
  try {
    const data = await api("/api/doulists");
    let items = data.items || [];
    if (state.doulistFilter === "mine") {
      if (!state.user) {
        document.getElementById("doulistsList").innerHTML = `<p class="muted">登录后查看我创建的片单/书单</p>`;
        document.getElementById("doulistDetailPanel").innerHTML = `<p class="muted">请先登录或切换至「全部 / 其他用户」浏览</p>`;
        return;
      }
      items = items.filter((d) => d.user_id === state.user.id);
    } else if (state.doulistFilter === "others" && state.user) {
      items = items.filter((d) => d.user_id !== state.user.id);
    }

    const box = document.getElementById("doulistsList");
    if (!items.length) {
      box.innerHTML = `<p class="muted">当前分类下暂无片单/书单</p>`;
      document.getElementById("doulistDetailPanel").innerHTML = `<p class="muted">暂无可展示的列表内容</p>`;
      return;
    }

    const targetId =
      preferredId && items.some((d) => d.id === preferredId)
        ? preferredId
        : state.selectedDoulistId && items.some((d) => d.id === state.selectedDoulistId)
        ? state.selectedDoulistId
        : items[0].id;
    state.selectedDoulistId = targetId;

    box.innerHTML = items
      .map((d) => {
        const isMine = state.user && state.user.id === d.user_id;
        return `
      <div class="list-item clickable-item ${d.id === targetId ? "selected" : ""}" onclick="viewDoulist(${d.id})">
        <div class="row-between">
          <strong>${esc(d.title)}</strong>
          <span class="badge neutral">${d.item_count} 部作品</span>
        </div>
        <div class="muted">
          ${isMine ? `<span class="badge">我自己</span>` : `<span class="badge neutral">其他用户</span>`}
          创建者：<a class="user-link" href="javascript:void(0)" onclick="event.stopPropagation();openUserModal(${d.user_id})">${esc(d.nickname)}</a>
          · ${esc(d.description || "暂无简介")}
        </div>
      </div>`;
      })
      .join("");

    await viewDoulist(targetId, false);
  } catch (e) {
    showToast(e.message, true);
  }
}

async function viewDoulist(doulistId, highlightList = true) {
  state.selectedDoulistId = doulistId;
  if (highlightList) {
    document.querySelectorAll("#doulistsList .list-item").forEach((el) => {
      const oc = el.getAttribute("onclick") || "";
      el.classList.toggle("selected", oc.includes(`viewDoulist(${doulistId})`));
    });
  }
  try {
    const data = await api(`/api/doulists/${doulistId}`);
    const d = data.doulist;
    const isOwner = state.user && state.user.id === d.user_id;
    const panel = document.getElementById("doulistDetailPanel");
    panel.innerHTML = `
      <div class="row-between">
        <div>
          <h3 style="margin:0">${esc(d.title)}</h3>
          <div class="muted">
            创建者：<a class="user-link" href="javascript:void(0)" onclick="openUserModal(${d.user_id})">${esc(d.nickname)}</a>
            · ${new Date(d.created_at).toLocaleDateString()}
            ${isOwner ? ` · <span class="badge">我的列表</span>` : ` · <span class="badge neutral">其他用户（只读）</span>`}
          </div>
        </div>
        ${isOwner ? `<button class="btn small danger" onclick="deleteDoulist(${d.id})">删除片单</button>` : ""}
      </div>
      <p>${esc(d.description || "暂无简介")}</p>
      <hr style="border:none;border-top:1px solid var(--border)" />
      <h4 style="margin:10px 0 6px">收录作品 (${data.items.length})</h4>
      ${
        data.items.length
          ? data.items
              .map(
                (it) => `
        <div class="list-item">
          <div class="row-between">
            <div style="cursor:pointer" onclick="openWorkModal(${it.work_id})">
              <strong>${typeBadge(it.work_type)}${esc(it.title)}</strong>
              <span class="muted"> (${it.release_year || ""}) ★ ${Number(it.avg_rating).toFixed(2)}</span>
            </div>
            ${
              isOwner
                ? `<button class="btn small danger" onclick="removeDoulistItem(${d.id}, ${it.work_id})">移除</button>`
                : ""
            }
          </div>
          <div class="muted" style="margin-top:4px">推荐语：${esc(it.recommendation || "（未填推荐语）")}</div>
        </div>`
              )
              .join("")
          : `<p class="muted">该列表暂未收录作品，可在「作品库」点击任意作品详情页加入此列表。</p>`
      }
    `;
  } catch (e) {
    showToast(e.message, true);
  }
}

async function deleteDoulist(doulistId) {
  try {
    await api(`/api/doulists/${doulistId}`, { method: "DELETE" });
    showToast("片单已删除");
    document.getElementById("doulistDetailPanel").innerHTML = `<p class="muted">请选择或创建片单</p>`;
    loadDoulists();
  } catch (e) {
    showToast(e.message, true);
  }
}

async function removeDoulistItem(doulistId, workId) {
  try {
    await api(`/api/doulists/${doulistId}/items/${workId}`, { method: "DELETE" });
    showToast("已移出片单");
    viewDoulist(doulistId);
    loadDoulists();
  } catch (e) {
    showToast(e.message, true);
  }
}

// 关注与动态
async function loadFeed() {
  const box = document.getElementById("feedList");
  if (!state.user) {
    box.innerHTML = `<p class="muted">登录后即可查看你所关注用户的最新评分与短评动态</p>`;
    return;
  }
  try {
    const data = await api("/api/feed");
    if (!data.items.length) {
      box.innerHTML = `<p class="muted">暂无关注动态，请在右侧关注感兴趣的用户！</p>`;
      return;
    }
    box.innerHTML = data.items
      .map(
        (f) => `
      <div class="list-item">
        <div>
          <a class="user-link" href="javascript:void(0)" onclick="openUserModal(${f.user_id})">${esc(f.nickname)}</a> 评价了
          <a href="javascript:void(0)" onclick="openWorkModal(${f.work_id})">${esc(f.work_title)}</a>
          <span style="color:var(--amber)"> ${"★".repeat(f.rating)}</span>
        </div>
        <div style="margin:4px 0">${esc(f.content || "（仅评分）")}</div>
        <div class="muted">${new Date(f.created_at).toLocaleString()}</div>
      </div>`
      )
      .join("");
  } catch (e) {
    showToast(e.message, true);
  }
}

async function loadUsers() {
  const q = document.getElementById("userSearchInput").value.trim();
  const params = new URLSearchParams({ limit: "30" });
  if (q) params.set("q", q);
  try {
    const data = await api(`/api/users?${params.toString()}`);
    const box = document.getElementById("usersList");
    box.innerHTML = data.items
      .map((u) => {
        const isSelf = state.user && state.user.id === u.id;
        const actionBtn = !state.user
          ? ""
          : isSelf
          ? `<span class="badge neutral">我自己</span>`
          : `<button class="btn small ${u.is_following ? "active-status" : "primary"}"
              onclick="toggleFollow(${u.id}, ${u.is_following})">
              ${u.is_following ? "已关注（取关）" : "+ 关注"}
            </button>`;
        return `
        <div class="list-item row-between">
          <div>
            <a class="user-link" href="javascript:void(0)" onclick="openUserModal(${u.id})">${esc(u.nickname)}</a>
            <span class="muted">@${esc(u.username)}</span>
            ${u.is_seed ? `<span class="badge neutral">示例用户</span>` : ""}
            <div class="muted">片单 ${u.doulist_count || 0} · 短评 ${u.review_count} · 粉丝 ${u.follower_count}</div>
          </div>
          <div>${actionBtn}</div>
        </div>`;
      })
      .join("");
  } catch (e) {
    showToast(e.message, true);
  }
}

async function toggleFollow(userId, isFollowing, refreshModal = null) {
  try {
    await api(`/api/users/${userId}/follow`, {
      method: isFollowing ? "DELETE" : "POST",
    });
    showToast(isFollowing ? "已取消关注" : "关注成功");
    loadUsers();
    loadFeed();
    if (refreshModal === "user") {
      openUserModal(userId);
    } else if (refreshModal === "follow") {
      openFollowModal(state.followModalMode);
      renderProfileTab();
    }
  } catch (e) {
    showToast(e.message, true);
  }
}

async function openUserModal(userId) {
  try {
    const data = await api(`/api/users/${userId}`);
    const u = data.user;
    const isSelf = state.user && state.user.id === u.id;
    const followBtn = !state.user
      ? ""
      : isSelf
      ? `<span class="badge neutral">我自己</span>`
      : `<button class="btn small ${u.is_following ? "active-status" : "primary"}"
          onclick="toggleFollow(${u.id}, ${u.is_following}, 'user')">
          ${u.is_following ? "已关注（取关）" : "+ 关注"}
        </button>`;

    document.getElementById("userModalBody").innerHTML = `
      <div class="row-between" style="padding-right:34px;flex-wrap:wrap;gap:10px">
        <div>
          <h2 style="margin:0">${esc(u.nickname)} <span class="muted" style="font-size:14px">@${esc(u.username)}</span></h2>
          <p class="muted" style="margin:4px 0">${esc(u.bio || "暂无签名")}</p>
          <div class="muted">关注 <strong>${u.following_count}</strong> · 粉丝 <strong>${u.follower_count}</strong> · 片单 <strong>${data.doulists.length}</strong> · 短评 <strong>${data.reviews.length}</strong></div>
        </div>
        <div>${followBtn}</div>
      </div>

      <h3 style="margin-top:18px">Ta 创建的片单 / 书单 (${data.doulists.length})</h3>
      ${
        data.doulists.length
          ? data.doulists
              .map(
                (d) => `
          <div class="list-item clickable-item" onclick="openDoulistFromOutside(${d.id})">
            <div class="row-between">
              <strong>${esc(d.title)}</strong>
              <span class="badge neutral">${d.item_count} 部作品 → 查看详情</span>
            </div>
            <div class="muted">${esc(d.description || "暂无简介")}</div>
          </div>`
              )
              .join("")
          : `<p class="muted">该用户暂未创建片单/书单</p>`
      }

      <h3 style="margin-top:18px">Ta 的评分与短评 (${data.reviews.length})</h3>
      <div class="scroll-list-compact">
        ${
          data.reviews.length
            ? data.reviews
                .map(
                  (r) => `
            <div class="list-item">
              <div class="row-between">
                <strong style="cursor:pointer" onclick="closeUserModal();openWorkModal(${r.work_id})">${typeBadge(r.work_type)}${esc(r.work_title)}</strong>
                <span style="color:var(--amber)">${"★".repeat(r.rating)}</span>
              </div>
              <div style="margin:4px 0">${esc(r.content || "（仅评分）")}</div>
              <div class="muted">👍 ${r.like_count} · ${new Date(r.created_at).toLocaleString()}</div>
            </div>`
                )
                .join("")
            : `<p class="muted">暂无短评</p>`
        }
      </div>
    `;
    document.getElementById("userModal").classList.remove("hidden");
  } catch (e) {
    showToast(e.message, true);
  }
}

async function openFollowModal(mode = "following") {
  if (!state.user) return;
  state.followModalMode = mode;
  try {
    const [followingRes, followersRes] = await Promise.all([
      api(`/api/users/${state.user.id}/following`),
      api(`/api/users/${state.user.id}/followers`),
    ]);
    const list = mode === "following" ? followingRes.items : followersRes.items;

    document.getElementById("followModalBody").innerHTML = `
      <div class="follow-tabs">
        <button class="pill ${mode === "following" ? "active" : ""}" onclick="openFollowModal('following')">
          关注 (${followingRes.items.length})
        </button>
        <button class="pill ${mode === "followers" ? "active" : ""}" onclick="openFollowModal('followers')">
          粉丝 (${followersRes.items.length})
        </button>
      </div>
      <div class="scroll-list">
        ${
          list.length
            ? list
                .map(
                  (u) => `
            <div class="list-item row-between">
              <div>
                <a class="user-link" href="javascript:void(0)" onclick="closeFollowModal();openUserModal(${u.id})">${esc(u.nickname)}</a>
                <span class="muted">@${esc(u.username)}</span>
                ${u.is_seed ? `<span class="badge neutral">示例用户</span>` : ""}
                <div class="muted">${esc(u.bio || "暂无签名")} · ${new Date(u.followed_at).toLocaleDateString()}</div>
              </div>
              <div>
                <button class="btn small ${u.is_following ? "active-status" : "primary"}"
                  onclick="toggleFollow(${u.id}, ${u.is_following}, 'follow')">
                  ${u.is_following ? "已关注（取关）" : mode === "followers" ? "回关" : "+ 关注"}
                </button>
              </div>
            </div>`
                )
                .join("")
            : `<p class="muted" style="padding:16px 0">${mode === "following" ? "你还没有关注任何用户，去「社区与动态」逛逛吧！" : "暂时还没有粉丝"}</p>`
        }
      </div>
    `;
    document.getElementById("followModal").classList.remove("hidden");
  } catch (e) {
    showToast(e.message, true);
  }
}

// 登录、注册与个人主页
document.getElementById("loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const res = await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        username: document.getElementById("loginUsername").value,
        password: document.getElementById("loginPassword").value,
      }),
    });
    setAuth(res.token, res.user);
    showToast("登录成功");
    renderProfileTab();
  } catch (err) {
    showToast(err.message, true);
  }
});

document.getElementById("registerForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const res = await api("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({
        username: document.getElementById("regUsername").value,
        nickname: document.getElementById("regNickname").value,
        password: document.getElementById("regPassword").value,
        bio: document.getElementById("regBio").value,
      }),
    });
    setAuth(res.token, res.user);
    showToast("注册成功并已自动登录");
    renderProfileTab();
  } catch (err) {
    showToast(err.message, true);
  }
});

async function handleLogout() {
  try {
    await api("/api/auth/logout", { method: "POST" });
  } catch {
    // 忽略过期令牌错误
  }
  clearAuth();
  showToast("已退出登录");
  renderProfileTab();
}

async function renderProfileTab() {
  const guestBox = document.getElementById("guestAuthBox");
  const profileBox = document.getElementById("loggedProfileBox");
  if (!state.user) {
    guestBox.classList.remove("hidden");
    profileBox.classList.add("hidden");
    return;
  }
  guestBox.classList.add("hidden");
  profileBox.classList.remove("hidden");

  try {
    const profile = await api("/api/users/me/profile");
    const u = profile.user;
    const st = profile.stats;
    const statusLabels = { wish: "想看/想读", doing: "在看/在读", done: "看过/读过" };

    profileBox.innerHTML = `
      <div class="card">
        <div class="row-between">
          <div>
            <h2 style="margin:0">${esc(u.nickname)} <span class="muted">@${esc(u.username)}</span></h2>
            <p class="muted" style="margin:4px 0">${esc(u.bio || "暂无签名")} · 注册于 ${new Date(u.created_at).toLocaleDateString()}</p>
          </div>
          <button class="btn danger" onclick="handleLogout()">退出登录</button>
        </div>
        <div style="display:flex;gap:12px;flex-wrap:wrap;margin-top:10px;align-items:center">
          <button type="button" class="stat-trigger" onclick="openFollowModal('following')">关注 <strong>${st.following_count}</strong></button>
          <button type="button" class="stat-trigger" onclick="openFollowModal('followers')">粉丝 <strong>${st.follower_count}</strong></button>
          <span class="muted">短评 <strong>${st.review_count}</strong></span>
          <span class="muted">标记 <strong>${st.status_count}</strong></span>
          <span class="muted">片单 <strong>${st.doulist_count}</strong></span>
        </div>
      </div>

      <div class="grid-two-col mt-16">
        <div class="card">
          <h3>我标记的作品 (${profile.statuses.length})</h3>
          ${
            profile.statuses.length
              ? profile.statuses
                  .map(
                    (s) => `
              <div class="list-item row-between" style="cursor:pointer" onclick="openWorkModal(${s.work_id})">
                <span>${typeBadge(s.work_type)}<strong>${esc(s.title)}</strong></span>
                <span class="badge neutral">${statusLabels[s.status] || s.status}</span>
              </div>`
                  )
                  .join("")
              : `<p class="muted">暂无标记记录</p>`
          }
          <h3 class="mt-16">我创建的片单/书单 (${profile.doulists.length})</h3>
          ${
            profile.doulists.length
              ? profile.doulists
                  .map(
                    (d) => `
              <div class="list-item row-between" style="cursor:pointer" onclick="openDoulistFromOutside(${d.id})">
                <strong>${esc(d.title)}</strong>
                <span class="badge neutral">${d.item_count} 部</span>
              </div>`
                  )
                  .join("")
              : `<p class="muted">暂无片单</p>`
          }
        </div>

        <div class="card">
          <h3>我的评分与短评 (${profile.reviews.length})</h3>
          ${
            profile.reviews.length
              ? profile.reviews
                  .map(
                    (r) => `
              <div class="list-item">
                <div class="row-between">
                  <strong style="cursor:pointer" onclick="openWorkModal(${r.work_id})">${esc(r.work_title)}</strong>
                  <span style="color:var(--amber)">${"★".repeat(r.rating)}</span>
                </div>
                <div style="margin:4px 0">${esc(r.content || "（仅评分）")}</div>
                <div class="muted">👍 ${r.like_count} · ${new Date(r.updated_at).toLocaleString()}</div>
              </div>`
                  )
                  .join("")
              : `<p class="muted">暂未发表短评</p>`
          }
        </div>
      </div>
    `;
  } catch (e) {
    showToast(e.message, true);
  }
}

// 初始化
renderAuthHeader();
loadTags();
loadWorks();
