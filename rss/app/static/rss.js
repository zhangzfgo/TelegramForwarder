// 处理AI提取选项变化
function handleAIExtractChange() {
  const isAIExtract = document.getElementById("is_ai_extract").checked;
  document.getElementById("ai-prompt-options").open = isAIExtract;
  const normalExtractInputs = document.querySelectorAll(".normal-extract");

  // 如果启用AI提取，禁用其他选项
  normalExtractInputs.forEach((input) => {
    input.checked = false;
    input.disabled = isAIExtract;
  });

  // 同时禁用自定义正则表达式提取选项
  const customTitlePattern = document.getElementById(
    "enable_custom_title_pattern",
  );
  const customContentPattern = document.getElementById(
    "enable_custom_content_pattern",
  );

  customTitlePattern.checked = false;
  customContentPattern.checked = false;
  customTitlePattern.disabled = isAIExtract;
  customContentPattern.disabled = isAIExtract;
}

// 处理普通提取选项变化
function handleNormalExtractChange() {
  const normalExtractInputs = document.querySelectorAll(".normal-extract");
  const isAnyNormalChecked = Array.from(normalExtractInputs).some(
    (input) => input.checked,
  );

  // 如果有任何普通选项被选中，禁用AI提取
  const aiExtract = document.getElementById("is_ai_extract");
  if (isAnyNormalChecked) {
    aiExtract.checked = false;
  }
}

// 处理自定义正则提取选项变化
function handleCustomExtractChange() {
  const customTitlePattern = document.getElementById(
    "enable_custom_title_pattern",
  );
  const customContentPattern = document.getElementById(
    "enable_custom_content_pattern",
  );
  const isAnyCustomChecked =
    customTitlePattern.checked || customContentPattern.checked;

  // 如果有任何自定义正则选项被选中，禁用AI提取
  const aiExtract = document.getElementById("is_ai_extract");
  if (isAnyCustomChecked) {
    aiExtract.checked = false;
  }
}

// 配置数据 - 使用JSON直接传递数据
let configs;
try {
  // 解析配置数据
  configs = JSON.parse(document.getElementById("rss-data").textContent).configs;

  // 处理每个配置中的Base64编码字段
  configs.forEach((config) => {
    if (
      config.ai_extract_prompt &&
      config.ai_extract_prompt.startsWith("BASE64:")
    ) {
      try {
        // 解码Base64内容 - 使用支持UTF-8的解码方法
        const base64Content = config.ai_extract_prompt.substring(7); // 移除 'BASE64:' 前缀

        // 自定义Base64解码函数，支持UTF-8
        function base64DecodeUnicode(str) {
          // 转换base64为二进制字符串
          const binaryStr = atob(str);
          // 创建Uint8Array来存储每个字符的UTF-8编码
          const bytes = new Uint8Array(binaryStr.length);
          for (let i = 0; i < binaryStr.length; i++) {
            bytes[i] = binaryStr.charCodeAt(i);
          }
          // 解码为UTF-8字符串
          return new TextDecoder().decode(bytes);
        }

        const decodedContent = base64DecodeUnicode(base64Content);
        config.ai_extract_prompt = decodedContent;
      } catch (decodeError) {
        console.error("解码Base64内容失败:", decodeError);
        config.ai_extract_prompt = "（提示词内容无法正确显示）";
      }
    }
  });
} catch (error) {
  console.error("解析配置数据失败:", error);
  // 设置为空数组，防止页面出错
  configs = [];
  alert("加载配置数据时出错，请刷新页面或联系管理员");
}

let currentPatterns = []; // 当前编辑的配置的模式列表

// 编辑配置
function editConfig(id, ruleId) {
  // 将字符串参数转换为数字
  id = parseInt(id);
  ruleId = parseInt(ruleId);

  const config = configs.find((c) => c.id === id);

  if (config) {
    document.getElementById("configModalTitle").textContent = "编辑 RSS 配置";
    document.getElementById("config_id").value = config.id;
    document.getElementById("rule_id").value = config.rule_id;
    document.getElementById("rule_id").disabled = true;
    document.getElementById("rule_title").value = config.rule_title;
    document.getElementById("rule_description").value = config.rule_description;
    document.getElementById("language").value = config.language;
    document.getElementById("max_items").value = config.max_items;
    document.getElementById("is_auto_title").checked = config.is_auto_title;
    document.getElementById("is_auto_content").checked = config.is_auto_content;
    document.getElementById("is_auto_markdown_to_html").checked =
      config.is_auto_markdown_to_html;
    document.getElementById("is_ai_extract").checked = config.is_ai_extract;
    document.getElementById("ai-prompt-options").open = !!config.is_ai_extract;
    document.getElementById("rss-patterns").open = !!(
      config.enable_custom_title_pattern || config.enable_custom_content_pattern
    );

    // 设置AI提取提示词，已经在JSON解析阶段处理了Base64编码
    document.getElementById("ai_extract_prompt").value =
      config.ai_extract_prompt || "";

    document.getElementById("enable_custom_title_pattern").checked =
      config.enable_custom_title_pattern;
    document.getElementById("enable_custom_content_pattern").checked =
      config.enable_custom_content_pattern;

    // 显示模态框
    try {
      const modalElement = document.getElementById("configModal");

      const modal = new bootstrap.Modal(modalElement);

      modal.show();
    } catch (error) {
      console.error("显示模态框时出错:", error);
    }

    // 加载该配置的模式

    loadPatternsForConfig(id);
  } else {
    console.error("未找到相应的配置, id:", id);
  }
}

// 清空表单，用于创建新配置
function clearForm() {
  document.getElementById("configModalTitle").textContent = "创建 RSS 配置";
  document.getElementById("config_id").value = "";
  document.getElementById("rule_id").disabled = false;
  document.getElementById("rule_id").selectedIndex = 0;
  document.getElementById("rule_title").value = "";
  document.getElementById("rule_description").value = "";
  document.getElementById("language").value = "zh-CN";
  document.getElementById("max_items").value = 50;
  document.getElementById("is_auto_title").checked = false;
  document.getElementById("is_auto_content").checked = false;
  document.getElementById("is_auto_markdown_to_html").checked = false;
  document.getElementById("is_ai_extract").checked = false;
  document.getElementById("ai-prompt-options").open = false;
  document.getElementById("rss-patterns").open = false;
  document.getElementById("ai_extract_prompt").value =
    '请按照以下要求从消息文本中提取标题和正文内容：\n1. 若文本中已有明确标题，则直接提取；否则根据正文生成合适标题；\n2. 若原文为 Markdown 格式，请先转换为 HTML 格式后再提取；\n3. 最终输出必须为标准 JSON 格式，如下：\n{ "title": "提取或生成的标题", "content": "提取后的正文内容（HTML 格式），要去掉标题" }\n请仅返回上述 JSON 格式，不得包含其他任何内容或代码块。以下是消息内容：';
  document.getElementById("enable_custom_title_pattern").checked = false;
  document.getElementById("enable_custom_content_pattern").checked = false;

  // 清空模式列表
  currentPatterns = [];
  renderPatternsList();

  // 禁用已经有配置的规则ID选项
  disableConfiguredRules();
}

// 禁用已经有配置的规则ID选项
function disableConfiguredRules() {
  // 获取所有已配置的规则ID
  const configuredRuleIds = configs.map((config) => config.rule_id);

  // 获取规则选择下拉框中的所有选项
  const ruleOptions = document.getElementById("rule_id").options;

  // 保存原始选项文本，如果尚未保存
  if (!window.originalOptionTexts) {
    window.originalOptionTexts = {};
    for (let i = 0; i < ruleOptions.length; i++) {
      const option = ruleOptions[i];
      window.originalOptionTexts[option.value] = option.text;
    }
  }

  // 遍历所有选项，禁用已配置的规则ID
  for (let i = 0; i < ruleOptions.length; i++) {
    const option = ruleOptions[i];
    const ruleId = parseInt(option.value);
    const originalText = window.originalOptionTexts[option.value];

    // 先恢复原始文本
    if (originalText) {
      option.text = originalText;
    }

    // 如果是已配置的规则ID且不是空值，则禁用该选项
    if (ruleId && configuredRuleIds.includes(ruleId)) {
      option.disabled = true;
      option.text = option.text + " (已配置)";
    } else {
      option.disabled = false;
    }
  }
}

// 加载特定配置的所有模式
function loadPatternsForConfig(configId) {
  if (!configId) {
    currentPatterns = [];
    renderPatternsList();
    return;
  }

  fetch(`/rss/patterns/${configId}`)
    .then((response) => response.json())
    .then((data) => {
      if (data.success && data.patterns) {
        currentPatterns = data.patterns;
      } else {
        currentPatterns = [];
      }
      renderPatternsList();
    })
    .catch((error) => {
      console.error("加载模式失败:", error);
      currentPatterns = [];
      renderPatternsList();
    });
}

// 渲染模式列表
function renderPatternsList() {
  // 分离标题和内容模式
  const titlePatterns = currentPatterns.filter(
    (p) => p.pattern_type === "title",
  );
  const contentPatterns = currentPatterns.filter(
    (p) => p.pattern_type === "content",
  );

  // 更新标题模式列表
  const titleTbody = document.getElementById("title_patterns_list");
  const noTitlePatterns = document.getElementById("no_title_patterns_message");

  titleTbody.innerHTML = "";

  if (titlePatterns.length > 0) {
    noTitlePatterns.style.display = "none";

    titlePatterns.forEach((pattern, index) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
                        <td><code>${pattern.pattern}</code></td>
                        <td>${pattern.priority}</td>
                        <td>
                            <button class="btn btn-sm btn-danger" onclick="removePattern('${pattern.id}')">
                                <i class="bi bi-trash"></i>
                            </button>
                        </td>
                    `;
      titleTbody.appendChild(tr);
    });
  } else {
    noTitlePatterns.style.display = "block";
  }

  // 更新内容模式列表
  const contentTbody = document.getElementById("content_patterns_list");
  const noContentPatterns = document.getElementById(
    "no_content_patterns_message",
  );

  contentTbody.innerHTML = "";

  if (contentPatterns.length > 0) {
    noContentPatterns.style.display = "none";

    contentPatterns.forEach((pattern, index) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
                        <td><code>${pattern.pattern}</code></td>
                        <td>${pattern.priority}</td>
                        <td>
                            <button class="btn btn-sm btn-danger" onclick="removePattern('${pattern.id}')">
                                <i class="bi bi-trash"></i>
                            </button>
                        </td>
                    `;
      contentTbody.appendChild(tr);
    });
  } else {
    noContentPatterns.style.display = "block";
  }
}

// 添加新模式
function addPattern() {
  const pattern = document.getElementById("new_pattern").value.trim();
  const patternType = document.getElementById("new_pattern_type").value;
  const priority = parseInt(document.getElementById("new_priority").value);

  if (!pattern) {
    alert("请输入正则表达式");
    return;
  }

  // 检查是否已存在相同模式
  const existingPattern = currentPatterns.find(
    (p) => p.pattern === pattern && p.pattern_type === patternType,
  );

  if (existingPattern) {
    // 已存在相同模式，询问用户是否更新优先级
    if (
      confirm(
        `已存在相同的${patternType === "title" ? "标题" : "内容"}正则表达式`,
      )
    ) {
    }
    return;
  }

  // 添加到当前模式列表
  currentPatterns.push({
    pattern: pattern,
    pattern_type: patternType,
    priority: priority,
    // 临时ID，后端保存时会分配真正的ID
    id: "temp_" + Date.now(),
  });

  // 重新渲染列表
  renderPatternsList();

  // 清空输入
  document.getElementById("new_pattern").value = "";
  document.getElementById("new_priority").value = "0";
}

// 移除模式
function removePattern(patternId) {
  const index = currentPatterns.findIndex(
    (p) => p.id.toString() === patternId.toString(),
  );
  if (index >= 0) {
    currentPatterns.splice(index, 1);
    renderPatternsList();
  }
}

// 保存配置
function saveConfig() {
  // 先保存主配置
  const form = document.getElementById("configForm");
  const formData = new FormData(form);
  const configId = document.getElementById("config_id").value;
  const ruleId = document.getElementById("rule_id").value;

  // 确保 rule_id 被添加到表单数据中
  if (!formData.has("rule_id") && ruleId) {
    formData.append("rule_id", ruleId);
  }

  // 记录要提交的AI提取提示词内容，帮助调试
  const aiPrompt = document.getElementById("ai_extract_prompt").value;

  // 检查表单数据

  for (let [key, value] of formData.entries()) {
    if (key === "ai_extract_prompt") {
    } else {
    }
  }

  fetch("/rss/config", {
    method: "POST",
    body: formData,
  })
    .then((response) => response.json())
    .then((data) => {
      if (data.success) {
        // 配置保存成功，现在保存模式
        const savedConfigId = data.config_id;

        // 如果没有模式，直接刷新页面
        if (currentPatterns.length === 0) {
          window.location.href = "/rss/dashboard?success=配置保存成功";
          return;
        }

        // 先清除所有现有模式，然后重新创建

        fetch(`/rss/patterns/${savedConfigId}`, {
          method: "DELETE",
        })
          .then((response) => response.json())
          .then((clearResult) => {
            // 保存所有模式
            const savePromises = currentPatterns.map((pattern) => {
              const patternData = new FormData();
              patternData.append("rss_config_id", savedConfigId);
              patternData.append("pattern", pattern.pattern);
              patternData.append("pattern_type", pattern.pattern_type);
              patternData.append("priority", pattern.priority);

              // 不再需要传递pattern_id，因为所有模式都是新创建的

              console.log("保存模式:", {
                rss_config_id: savedConfigId,
                pattern: pattern.pattern,
                pattern_type: pattern.pattern_type,
                priority: pattern.priority,
              });

              return fetch("/rss/pattern", {
                method: "POST",
                body: patternData,
              })
                .then((res) => res.json())
                .then((data) => {
                  if (!data.success) {
                    throw new Error(data.message || "保存模式失败");
                  }
                  return data;
                });
            });

            // 等待所有模式保存完成
            Promise.all(savePromises)
              .then(() => {
                window.location.href =
                  "/rss/dashboard?success=配置和模式保存成功";
              })
              .catch((error) => {
                console.error("保存模式失败:", error);
                alert("保存模式失败: " + error.message);
                window.location.href =
                  "/rss/dashboard?success=配置已保存，但部分模式保存失败";
              });
          })
          .catch((error) => {
            console.error("清除现有模式失败:", error);
            alert("清除现有模式失败，将尝试直接保存新模式");

            // 保存所有模式
            const savePromises = currentPatterns.map((pattern) => {
              const patternData = new FormData();
              patternData.append("rss_config_id", savedConfigId);
              patternData.append("pattern", pattern.pattern);
              patternData.append("pattern_type", pattern.pattern_type);
              patternData.append("priority", pattern.priority);

              // 如果是已存在的模式，添加pattern_id
              if (pattern.id && !pattern.id.toString().startsWith("temp_")) {
                patternData.append("pattern_id", pattern.id);
              }

              console.log("保存模式:", {
                rss_config_id: savedConfigId,
                pattern: pattern.pattern,
                pattern_type: pattern.pattern_type,
                priority: pattern.priority,
                pattern_id: pattern.id,
              });

              return fetch("/rss/pattern", {
                method: "POST",
                body: patternData,
              })
                .then((res) => res.json())
                .then((data) => {
                  if (!data.success) {
                    throw new Error(data.message || "保存模式失败");
                  }
                  return data;
                });
            });

            // 等待所有模式保存完成
            Promise.all(savePromises)
              .then(() => {
                window.location.href =
                  "/rss/dashboard?success=配置和模式保存成功";
              })
              .catch((error) => {
                console.error("保存模式失败:", error);
                alert("保存模式失败: " + error.message);
                window.location.href =
                  "/rss/dashboard?success=配置已保存，但部分模式保存失败";
              });
          });
      } else {
        alert(data.message || "保存配置失败");
      }
    })
    .catch((error) => {
      console.error("保存配置失败:", error);
      alert("保存配置失败，请重试");
    });
}

// 复制配置设置到当前表单
function copyConfigSettings() {
  const copyConfigId = parseInt(document.getElementById("copy_config").value);
  if (!copyConfigId) {
    alert("请选择一个配置进行复制");
    return;
  }

  const sourceConfig = configs.find((c) => c.id === copyConfigId);
  if (sourceConfig) {
    // 填充表单字段，但不修改规则ID
    document.getElementById("rule_title").value = sourceConfig.rule_title;
    document.getElementById("rule_description").value =
      sourceConfig.rule_description;
    document.getElementById("language").value = sourceConfig.language;
    document.getElementById("max_items").value = sourceConfig.max_items;
    document.getElementById("is_auto_title").checked =
      sourceConfig.is_auto_title;
    document.getElementById("is_auto_content").checked =
      sourceConfig.is_auto_content;
    document.getElementById("is_auto_markdown_to_html").checked =
      sourceConfig.is_auto_markdown_to_html;
    document.getElementById("is_ai_extract").checked =
      sourceConfig.is_ai_extract;

    // 设置AI提取提示词
    if (sourceConfig.ai_extract_prompt) {
      document.getElementById("ai_extract_prompt").value =
        sourceConfig.ai_extract_prompt;
    } else {
      document.getElementById("ai_extract_prompt").value = "";
    }

    document.getElementById("enable_custom_title_pattern").checked =
      sourceConfig.enable_custom_title_pattern;
    document.getElementById("enable_custom_content_pattern").checked =
      sourceConfig.enable_custom_content_pattern;

    // 加载该配置的模式并显示成功提示
    loadPatternsForConfig(copyConfigId);
  }
}

// 测试
function testRegex() {
  const testPattern = document
    .getElementById("regex_test_pattern")
    .value.trim();
  const testText = document.getElementById("regex_test_text").value.trim();
  const patternType = document.getElementById("regex_test_type").value;
  const resultElement = document.getElementById("regex_test_result");
  const applyButton = document.getElementById("apply_regex_btn");

  // 验证输入
  if (!testPattern) {
    resultElement.className = "alert alert-warning";
    resultElement.style.display = "block";
    resultElement.textContent = "请输入正则表达式";
    applyButton.style.display = "none";
    return;
  }

  if (!testText) {
    resultElement.className = "alert alert-warning";
    resultElement.style.display = "block";
    resultElement.textContent = "请输入测试文本";
    applyButton.style.display = "none";
    return;
  }

  // 显示加载状态
  resultElement.className = "alert alert-info";
  resultElement.style.display = "block";
  resultElement.innerHTML = '<i class="bi bi-hourglass-split"></i> 正在测试...';
  applyButton.style.display = "none";

  // 准备表单数据
  const formData = new FormData();
  formData.append("pattern", testPattern);
  formData.append("test_text", testText);
  formData.append("pattern_type", patternType);

  // 发送请求
  fetch("/rss/test-regex", {
    method: "POST",
    body: formData,
  })
    .then((response) => response.json())
    .then((data) => {
      if (data.success) {
        if (!data.matched) {
          // 未找到匹配
          resultElement.className = "alert alert-warning";
          resultElement.innerHTML =
            '<i class="bi bi-x-circle"></i> ' + data.message;
          applyButton.style.display = "none";
        } else if (!data.has_groups) {
          // 匹配但没有捕获组
          resultElement.className = "alert alert-warning";
          resultElement.innerHTML =
            '<i class="bi bi-exclamation-triangle"></i> ' + data.message;
          applyButton.style.display = "none";
        } else {
          // 成功匹配并有捕获组
          resultElement.className = "alert alert-success";
          resultElement.innerHTML =
            '<i class="bi bi-check-circle"></i> 匹配成功！<br>' +
            '<strong>提取的内容:</strong> <span class="text-primary">' +
            data.extracted +
            "</span>";

          // 显示应用按钮
          applyButton.style.display = "block";
          // 保存测试成功的正则表达式和类型到全局变量
          window.lastSuccessfulRegex = {
            pattern: testPattern,
            type: patternType,
          };
        }
      } else {
        // 测试失败
        resultElement.className = "alert alert-danger";
        resultElement.innerHTML =
          '<i class="bi bi-exclamation-octagon"></i> ' + data.message;
        applyButton.style.display = "none";
      }
    })
    .catch((error) => {
      console.error("测试失败:", error);
      resultElement.className = "alert alert-danger";
      resultElement.innerHTML =
        '<i class="bi bi-exclamation-octagon"></i> 测试失败，请查看控制台错误';
      applyButton.style.display = "none";
    });
}

// 应用测试成功的正则表达式到输入框
function applyTestedRegex() {
  if (!window.lastSuccessfulRegex) {
    return;
  }

  // 将测试成功的正则表达式填充到主表单
  document.getElementById("new_pattern").value =
    window.lastSuccessfulRegex.pattern;
  document.getElementById("new_pattern_type").value =
    window.lastSuccessfulRegex.type;

  // 关闭测试区域
  const bsCollapse = bootstrap.Collapse.getInstance(
    document.getElementById("regexTestArea"),
  );
  if (bsCollapse) {
    bsCollapse.hide();
  }
}

// 设置删除确认模态框
document
  .getElementById("deleteModal")
  .addEventListener("show.bs.modal", function (event) {
    const button = event.relatedTarget;
    const ruleId = button.getAttribute("data-rule-id");
    document.getElementById("deleteConfirm").href = "/rss/delete/" + ruleId;
  });

function copyFullRssLink(ruleId) {
  // 获取完整的链接
  const rssLink = getFullRssLink(ruleId);

  navigator.clipboard
    .writeText(rssLink)
    .then(() => {
      const copySuccess = document.getElementById("copySuccess");
      copySuccess.textContent = "已复制链接";
      copySuccess.classList.add("show");

      setTimeout(() => {
        copySuccess.classList.remove("show");
      }, 2000);
    })
    .catch((err) => {
      console.error("复制失败:", err);
      alert("复制失败，请手动复制");
    });
}

// 生成完整的链接（使用服务器配置或当前域名）
function getFullRssLink(ruleId) {
  // 使用服务器端提供的配置（如果存在）或当前域名
  const baseUrl =
    JSON.parse(document.getElementById("rss-data").textContent).baseUrl ||
    window.location.origin;
  return `${baseUrl}/rss/feed/${ruleId}`;
}

// 页面加载后更新所有链接显示完整URL
document.addEventListener("DOMContentLoaded", function () {
  document.querySelectorAll('[id^="rss-link-"]').forEach((element) => {
    const ruleId = element.id.replace("rss-link-", "");
    const fullLink = getFullRssLink(ruleId);
    element.textContent = fullLink;
  });

  // 初始化时禁用已配置的规则ID
  disableConfiguredRules();
});

function autoFillTitle() {
  const ruleSelect = document.getElementById("rule_id");
  // 检查是否有选中的选项
  if (ruleSelect.selectedIndex > 0) {
    // 获取选中选项的文本，格式为 "ID - 源名称 → 目标名称"
    const selectedText = ruleSelect.options[ruleSelect.selectedIndex].text;

    // 使用正则表达式提取源聊天名称（箭头前面的部分）
    const match = selectedText.match(/\d+\s*-\s*([^→]+)→/);
    if (match && match[1]) {
      // 设置RSS标题为"来自 源聊天名称"
      const sourceName = match[1].trim();
      document.getElementById("rule_title").value = `来自 ${sourceName}`;
    }
  } else {
    alert("请先选择一个规则");
  }
}

// 修改密码
function changePassword() {
  const currentPassword = document.getElementById("current_password").value;
  const newPassword = document.getElementById("new_password").value;
  const confirmPassword = document.getElementById("confirm_password").value;
  const errorElement = document.getElementById("password_error");

  // 清除之前的错误信息
  errorElement.style.display = "none";

  // 基本验证
  if (!currentPassword) {
    errorElement.textContent = "请输入当前密码";
    errorElement.style.display = "block";
    return;
  }

  if (!newPassword) {
    errorElement.textContent = "请输入新密码";
    errorElement.style.display = "block";
    return;
  }

  if (newPassword.length < 8) {
    errorElement.textContent = "新密码长度必须至少为8个字符";
    errorElement.style.display = "block";
    return;
  }

  if (newPassword !== confirmPassword) {
    errorElement.textContent = "新密码和确认密码不一致";
    errorElement.style.display = "block";
    return;
  }

  // 提交表单数据
  const formData = new FormData();
  formData.append("current_password", currentPassword);
  formData.append("new_password", newPassword);
  formData.append("confirm_password", confirmPassword);

  fetch("/rss/change_password", {
    method: "POST",
    body: formData,
  })
    .then((response) => response.json())
    .then((data) => {
      if (data.success) {
        // 显示成功消息并关闭模态框
        const modal = bootstrap.Modal.getInstance(
          document.getElementById("changePasswordModal"),
        );
        modal.hide();

        // 清空表单
        document.getElementById("changePasswordForm").reset();

        // 显示全局成功消息（重用复制成功的提示框）
        const successElement = document.getElementById("copySuccess");
        successElement.textContent = "密码修改成功";
        successElement.classList.add("show");

        setTimeout(() => {
          successElement.classList.remove("show");
        }, 2000);
      } else {
        // 显示错误消息
        errorElement.textContent = data.message || "修改密码失败";
        errorElement.style.display = "block";
      }
    })
    .catch((error) => {
      console.error("修改密码失败:", error);
      errorElement.textContent = "修改密码请求失败，请重试";
      errorElement.style.display = "block";
    });
}
