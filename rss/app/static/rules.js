"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  let routes = [],
    current = null,
    replacements = [],
    keywords = [],
    dirty = false,
    busy = false;
  let generation = 0,
    toastTimer;

  function node(tag, text, className) {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = text;
    if (className) item.className = className;
    return item;
  }
  function notify(message, failure = false) {
    clearTimeout(toastTimer);
    $("toast").textContent = message;
    $("toast").className = failure ? "failure" : "";
    $("toast").hidden = false;
    toastTimer = setTimeout(
      () => {
        $("toast").hidden = true;
      },
      failure ? 12000 : 6000,
    );
  }
  async function api(path, method = "GET", body) {
    const response = await fetch(path, {
      method,
      credentials: "same-origin",
      cache: "no-store",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok) {
      const detail = Array.isArray(data.detail)
        ? data.detail
            .map((item) => `${item.loc.slice(1).join(" → ")}：${item.msg}`)
            .join("\n")
        : data.detail;
      throw new Error(detail || "请求失败，请重试");
    }
    return data;
  }
  function setBusy(value) {
    busy = value;
    $("draft-fields").disabled = value;
    for (const id of ["save-rule", "reload-rule", "refresh", "new-rule"])
      $(id).disabled = value;
    document.querySelectorAll(".rule-item").forEach((item) => {
      item.disabled = value;
    });
  }
  function changed() {
    dirty = true;
    generation++;
    $("save-state").textContent = "未保存";
    $("save-state").className = "pill dirty";
    $("save-caption").textContent =
      `保存只修改规则 #${current.id}，后续新消息生效。`;
    if (!$("preview-result").hidden)
      $("preview-scope").textContent = "配置已修改，请重新预览。";
    updateWarnings();
  }
  function draft() {
    return {
      enable_rule: $("enable-rule").checked,
      use_bot: $("use-bot").value === "true",
      forward_mode: $("forward-mode").value,
      is_replace: $("is-replace").checked,
      enable_reverse_blacklist: $("reverse-blacklist").checked,
      enable_reverse_whitelist: $("reverse-whitelist").checked,
      replacements: replacements.map((item) => ({ ...item })),
      keywords: keywords.map((item) => ({ ...item })),
    };
  }
  function updateWarnings() {
    const mode = $("forward-mode").value;
    const whitelist = keywords.filter(
      (item) => !item.is_blacklist && item.keyword.trim(),
    );
    const reverse = $("reverse-whitelist").checked;
    const needsWhite =
      mode === "whitelist" ||
      mode === "whitelist_then_blacklist" ||
      (mode === "blacklist_then_whitelist" && !reverse);
    const needsReverseBlack =
      (mode === "whitelist" || mode === "whitelist_then_blacklist") &&
      $("reverse-blacklist").checked;
    const missingWhite = needsWhite && whitelist.length === 0;
    const missingBlack =
      needsReverseBlack &&
      !keywords.some((item) => item.is_blacklist && item.keyword.trim());
    $("keyword-warning").hidden = !(missingWhite || missingBlack);
    $("keyword-warning").textContent = missingWhite
      ? "当前模式要求匹配白名单，但白名单为空：所有消息都会被拦截。"
      : "黑名单已反转为第二重白名单，但列表为空：所有消息都会被拦截。";
    $("mode-note").textContent =
      $("use-bot").value === "true"
        ? "机器人需在目标聊天中具备发送权限。当前页面不修改来源、目标或话题。"
        : "用户原生转发不会执行文字替换或追加官网，需切换为机器人发送才能清理广告。";
  }
  function renderRoutes() {
    const query = $("search").value.toLowerCase().trim();
    const visible = routes.filter((item) =>
      `${item.id} ${item.source} ${item.target}`.toLowerCase().includes(query),
    );
    $("rule-count").textContent = routes.length;
    $("rule-list").replaceChildren();
    for (const item of visible) {
      const button = node(
        "button",
        undefined,
        `rule-item${current?.id === item.id ? " active" : ""}`,
      );
      button.type = "button";
      button.disabled = busy;
      button.setAttribute("aria-pressed", String(current?.id === item.id));
      const meta = node("span", undefined, "route-meta");
      meta.append(
        node("span", "", `dot${item.enabled ? "" : " off"}`),
        node("span", `#${item.id} · ${item.enabled ? "已启用" : "已停用"}`),
      );
      button.append(
        meta,
        node("span", item.source, "route-source"),
        node("span", `→ ${item.target}`, "route-target"),
      );
      button.addEventListener("click", () => loadRule(item.id));
      $("rule-list").append(button);
    }
    if (!visible.length)
      $("rule-list").append(
        node(
          "p",
          routes.length
            ? "没有匹配的规则"
            : "还没有转发规则，点击“新增规则”绑定来源与目标。",
          "hint",
        ),
      );
  }
  function action(label, title, handler, danger = false) {
    const button = node("button", label, danger ? "danger" : "");
    button.type = "button";
    button.title = title;
    button.setAttribute("aria-label", title);
    button.addEventListener("click", handler);
    return button;
  }
  function renderReplacements() {
    $("replacements").replaceChildren();
    replacements.forEach((item, index) => {
      const row = node("div", undefined, "replacement-row");
      const heading = node("div", undefined, "row-heading");
      const actions = node("div", undefined, "row-actions");
      const up = action("↑", `上移替换 ${index + 1}`, () =>
        moveReplacement(index, -1),
      );
      up.disabled = index === 0;
      const down = action("↓", `下移替换 ${index + 1}`, () =>
        moveReplacement(index, 1),
      );
      down.disabled = index === replacements.length - 1;
      actions.append(
        up,
        down,
        action(
          "删除",
          `删除替换 ${index + 1}`,
          () => {
            replacements.splice(index, 1);
            renderReplacements();
            changed();
          },
          true,
        ),
      );
      heading.append(
        node("span", `替换 ${String(index + 1).padStart(2, "0")}`, "row-label"),
        actions,
      );
      row.append(heading);
      for (const [field, label] of [
        ["pattern", "匹配表达式"],
        ["content", "替换为（留空即删除）"],
      ]) {
        const input = node("textarea");
        input.rows = 2;
        input.value = item[field];
        input.id = `replacement-${index}-${field}`;
        input.spellcheck = false;
        const caption = node("label", label);
        caption.htmlFor = input.id;
        input.addEventListener("input", () => {
          item[field] = input.value;
          changed();
        });
        row.append(caption, input);
      }
      if (item.pattern === ".*")
        row.append(
          node(
            "p",
            "全文替换会跳过后续替换规则，包括排在后面的官网替换。",
            "notice warning",
          ),
        );
      $("replacements").append(row);
    });
    if (!replacements.length)
      $("replacements").append(
        node("p", "还没有文字替换规则，可以在上方添加广告清理规则。", "hint"),
      );
  }
  function moveReplacement(index, direction) {
    const next = index + direction;
    [replacements[index], replacements[next]] = [
      replacements[next],
      replacements[index],
    ];
    renderReplacements();
    changed();
  }
  function renderKeywords() {
    $("keywords").replaceChildren();
    keywords.forEach((item, index) => {
      const row = node("div", undefined, "keyword-row");
      const type = node("select");
      type.append(new Option("黑名单", "true"), new Option("白名单", "false"));
      type.value = String(item.is_blacklist);
      type.setAttribute("aria-label", `关键词 ${index + 1} 的名单类型`);
      type.addEventListener("change", () => {
        item.is_blacklist = type.value === "true";
        changed();
      });
      const input = node("input");
      input.type = "text";
      input.value = item.keyword;
      input.placeholder = "填写关键词";
      input.setAttribute("aria-label", `关键词 ${index + 1}`);
      input.addEventListener("input", () => {
        item.keyword = input.value;
        changed();
      });
      const regexLabel = node("label", undefined, "checkbox-label");
      const regex = node("input");
      regex.type = "checkbox";
      regex.checked = item.is_regex;
      regex.addEventListener("change", () => {
        item.is_regex = regex.checked;
        changed();
      });
      regexLabel.append(regex, document.createTextNode("正则"));
      row.append(
        type,
        input,
        regexLabel,
        action(
          "×",
          `删除关键词 ${index + 1}`,
          () => {
            keywords.splice(index, 1);
            renderKeywords();
            changed();
          },
          true,
        ),
      );
      $("keywords").append(row);
    });
    if (!keywords.length)
      $("keywords").append(
        node("p", "暂无关键词。仅黑名单模式下，空列表会放行消息。", "hint"),
      );
  }
  function fillEditor(data) {
    current = data;
    replacements = structuredClone(data.draft.replacements);
    keywords = structuredClone(data.draft.keywords);
    const d = data.draft;
    for (const [id, key] of [
      ["enable-rule", "enable_rule"],
      ["is-replace", "is_replace"],
      ["reverse-blacklist", "enable_reverse_blacklist"],
      ["reverse-whitelist", "enable_reverse_whitelist"],
    ])
      $(id).checked = d[key];
    $("use-bot").value = String(d.use_bot);
    $("forward-mode").value = d.forward_mode;
    const websiteRules = replacements.filter(isWebsiteRule);
    $("footer-url").value =
      websiteRules.length === 1 ? websiteUrl(websiteRules[0]) : "";
    $("rule-label").textContent = `正在编辑规则 #${data.id}`;
    $("source-title").textContent = data.source;
    $("target-title").textContent = `转发至 ${data.target}`;
    $("notices").replaceChildren(
      ...data.notices.map((text) => node("div", text, "notice")),
    );
    $("empty").hidden = true;
    $("editor").hidden = false;
    dirty = false;
    generation++;
    $("save-state").textContent = "已保存";
    $("save-state").className = "pill";
    $("save-caption").textContent =
      `保存只修改规则 #${data.id}，后续新消息生效。`;
    $("preview-result").hidden = true;
    renderReplacements();
    renderKeywords();
    updateWarnings();
    renderRoutes();
  }
  async function loadRule(id) {
    if (
      busy ||
      (dirty && !confirm("当前规则有未保存的修改，是否放弃并加载规则？"))
    )
      return;
    setBusy(true);
    try {
      const previousId = current?.id;
      fillEditor(await api(`/api/rules/${id}`));
      if (previousId !== id) {
        $("preview-input").value = "";
        $("sender-text").value = "";
        $("ad-terms").value = "";
      }
    } catch (error) {
      notify(error.message, true);
    } finally {
      setBusy(false);
    }
  }
  async function loadRoutes() {
    if (busy) return;
    setBusy(true);
    try {
      routes = await api("/api/rules");
      renderRoutes();
    } catch (error) {
      $("rule-list").replaceChildren(node("p", error.message, "notice error"));
      notify(error.message, true);
    } finally {
      setBusy(false);
    }
  }
  $("search").addEventListener("input", renderRoutes);
  $("refresh").addEventListener("click", loadRoutes);
  let chats = [], creating = false, loadingChats = false;
  function renderChats() {
    const query = $("chat-search").value.toLowerCase().trim();
    for (const id of ["source-chat", "target-chat"]) {
      const select = $(id), selected = select.value;
      select.replaceChildren(new Option("请选择聊天", ""));
      for (const chat of chats) {
        // Keep an already selected endpoint visible while filtering the other.
        if (chat.id !== selected && !`${chat.name} ${chat.id}`.toLowerCase().includes(query)) continue;
        select.append(new Option(`${chat.name}${chat.is_forum ? " · 话题群" : ""} (${chat.id})`, chat.id));
      }
      select.value = selected;
    }
  }
  function syncTopicInput(endpoint) {
    const chat = chats.find((item) => item.id === $(`${endpoint}-chat`).value);
    const input = $(`${endpoint}-topic`);
    input.disabled = !chat?.is_forum;
    if (input.disabled) input.value = "0";
  }
  async function loadChats() {
    if (loadingChats || creating) return;
    loadingChats = true;
    $("create-fields").disabled = true;
    $("submit-create").disabled = true;
    $("chats-status").textContent = "正在读取聊天…";
    $("create-error").hidden = true;
    try {
      chats = await api("/api/rule-chats");
      renderChats();
      $("chats-status").textContent = `已加载 ${chats.length} 个聊天`;
      syncTopicInput("source");
      syncTopicInput("target");
    } catch (error) {
      $("create-error").textContent = error.message;
      $("create-error").hidden = false;
      $("chats-status").textContent = "加载失败，可点击刷新重试";
    } finally {
      loadingChats = false;
      $("create-fields").disabled = false;
      $("submit-create").disabled = !chats.length;
    }
  }
  $("new-rule").addEventListener("click", () => {
    if (busy || (dirty && !confirm("当前规则有未保存的修改，创建成功后将切换到新规则，是否继续？"))) return;
    $("create-error").hidden = true;
    $("create-dialog").showModal();
    if (!chats.length) loadChats();
  });
  $("refresh-chats").addEventListener("click", loadChats);
  $("chat-search").addEventListener("input", renderChats);
  for (const endpoint of ["source", "target"])
    $(`${endpoint}-chat`).addEventListener("change", () => syncTopicInput(endpoint));
  $("cancel-create").addEventListener("click", () => {
    if (!creating) $("create-dialog").close();
  });
  $("create-dialog").addEventListener("cancel", (event) => {
    if (creating) event.preventDefault();
  });
  $("create-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (creating || loadingChats || busy) return;
    creating = true;
    setBusy(true);
    $("create-fields").disabled = true;
    $("submit-create").disabled = true;
    $("cancel-create").disabled = true;
    $("submit-create").textContent = "正在创建…";
    $("create-error").hidden = true;
    try {
      const result = await api("/api/rules", "POST", {
        source_chat: $("source-chat").value,
        target_chat: $("target-chat").value,
        source_topic_id: Number($("source-topic").value),
        target_topic_id: Number($("target-topic").value),
        enable_rule: $("create-enabled").checked,
        use_bot: $("create-use-bot").value === "true",
      });
      routes.push({ id: result.id, source: result.source, target: result.target,
        enabled: result.draft.enable_rule, use_bot: result.draft.use_bot });
      $("search").value = "";
      fillEditor(result);
      for (const id of ["preview-input", "sender-text", "ad-terms"]) $(id).value = "";
      $("create-dialog").close();
      $("create-form").reset();
      renderChats();
      syncTopicInput("source");
      syncTopicInput("target");
      notify(`规则 #${result.id} 已创建，可继续配置文字替换和黑白名单。`);
    } catch (error) {
      $("create-error").textContent = error.message;
      $("create-error").hidden = false;
    } finally {
      creating = false;
      setBusy(false);
      $("create-fields").disabled = false;
      $("submit-create").disabled = false;
      $("cancel-create").disabled = false;
      $("submit-create").textContent = "创建规则";
    }
  });
  $("reload-rule").addEventListener("click", () => loadRule(current.id));
  for (const id of [
    "enable-rule",
    "use-bot",
    "forward-mode",
    "is-replace",
    "reverse-blacklist",
    "reverse-whitelist",
  ])
    $(id).addEventListener("input", changed);
  function websiteUrl(item) {
    if (!["\\s{0}\\Z", "\\Z"].includes(item.pattern)) return null;
    const match = item.content
      .replace(/\\n/g, "\n")
      .match(/^\n\n官网：(https?:\/\/\S+)$/);
    return match ? match[1] : null;
  }
  function isWebsiteRule(item) {
    return websiteUrl(item) !== null;
  }
  $("apply-footer").addEventListener("click", () => {
    const value = $("footer-url").value.trim();
    try {
      const url = new URL(value);
      if (
        !["http:", "https:"].includes(url.protocol) ||
        url.username ||
        url.password ||
        /\s/.test(value)
      )
        throw new Error();
    } catch {
      return notify("请填写完整的 http:// 或 https:// 官网地址。", true);
    }
    const existing = replacements.filter(isWebsiteRule);
    if (existing.length > 1)
      return notify(
        "存在多条官网替换，请在替换列表中直接编辑，确认保留哪一条。",
        true,
      );
    const item = existing[0] || { id: null, pattern: "\\s{0}\\Z", content: "" };
    item.content = `\\n\\n官网：${value}`;
    if (existing.length) replacements.splice(replacements.indexOf(item), 1);
    replacements.push(item);
    $("is-replace").checked = true;
    renderReplacements();
    changed();
    notify("官网替换已放到列表末尾，请预览后保存。全文替换会跳过后续规则。");
  });
  $("add-replacement").addEventListener("click", () => {
    replacements.push({ id: null, pattern: "", content: "" });
    $("is-replace").checked = true;
    renderReplacements();
    changed();
  });
  for (const [id, isBlack] of [
    ["add-blacklist", true],
    ["add-whitelist", false],
  ])
    $(id).addEventListener("click", () => {
      keywords.push({
        id: null,
        keyword: "",
        is_regex: false,
        is_blacklist: isBlack,
      });
      renderKeywords();
      changed();
    });
  $("add-ad").addEventListener("click", () => {
    const terms = [
      ...new Set(
        $("ad-terms")
          .value.split(/\r?\n/)
          .map((v) => v.trim())
          .filter(Boolean),
      ),
    ];
    if (!terms.length) return notify("请先填写要清理的文字或链接。", true);
    const escaped = terms
      .map((term) => term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
      .join("|");
    const pattern =
      $("ad-action").value === "line"
        ? `(?m)^[^\\r\\n]*(?:${escaped})[^\\r\\n]*(?:\\r?\\n|$)`
        : `(?:${escaped})`;
    if (replacements.some((item) => item.pattern === pattern && !item.content))
      return notify("这条清理规则已在列表中。");
    replacements.push({ id: null, pattern, content: "" });
    $("is-replace").checked = true;
    $("ad-terms").value = "";
    renderReplacements();
    changed();
    notify("已加入清理规则，请预览并保存。");
  });
  $("save-rule").addEventListener("click", async () => {
    if (!current || busy) return;
    setBusy(true);
    try {
      const result = await api(`/api/rules/${current.id}`, "PUT", {
        ...draft(),
        revision: current.revision,
      });
      const route = routes.find((item) => item.id === result.id);
      if (route) {
        route.enabled = result.draft.enable_rule;
        route.use_bot = result.draft.use_bot;
      }
      fillEditor(result);
      notify(`规则 #${result.id} 已保存，后续新消息生效。`);
    } catch (error) {
      notify(error.message, true);
    } finally {
      setBusy(false);
    }
  });
  $("run-preview").addEventListener("click", async () => {
    if (!current || busy) return;
    if (!$("preview-input").value)
      return notify("请先粘贴一条原始消息。", true);
    const version = generation,
      id = current.id;
    $("run-preview").disabled = true;
    $("run-preview").textContent = "正在预览…";
    try {
      const result = await api(`/api/rules/${id}/preview`, "POST", {
        ...draft(),
        message: $("preview-input").value,
        sender_text: $("sender-text").value,
      });
      if (current?.id !== id || generation !== version)
        return notify("配置已变化，请重新预览。");
      $("preview-result").hidden = false;
      $("preview-status").textContent = result.allowed
        ? `✓ ${result.reason}`
        : `⏸ ${result.reason}`;
      $("preview-scope").textContent = dirty
        ? "以下是未保存配置的文本处理结果。"
        : "以下是当前配置的文本处理结果。";
      $("preview-output").textContent = result.allowed
        ? result.text || "（处理后文字为空）"
        : "这条消息不会进入文字替换阶段。";
      $("preview-steps").replaceChildren(
        ...result.steps.map((step) =>
          node(
            "li",
            `${step.name}：匹配 ${step.matches} 次${step.changed ? "，内容已更新" : "，内容未变化"}`,
          ),
        ),
      );
      $("preview-notices").replaceChildren(
        ...result.notices.map((text) => node("p", text, "hint")),
        ...result.errors.map((text) => node("p", text, "notice error")),
      );
    } catch (error) {
      notify(error.message, true);
    } finally {
      $("run-preview").disabled = false;
      $("run-preview").textContent = "预览处理结果";
    }
  });
  for (const id of ["preview-input", "sender-text"])
    $(id).addEventListener("input", () => {
      generation++;
      if (!$("preview-result").hidden)
        $("preview-scope").textContent = "原始消息已修改，请重新预览。";
    });
  window.addEventListener("beforeunload", (event) => {
    if (dirty) {
      event.preventDefault();
      event.returnValue = "";
    }
  });
  loadRoutes();
})();
