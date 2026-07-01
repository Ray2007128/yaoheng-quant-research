/* ==========================================================
   曜衡 AI 投研台 - Dashboard 前端逻辑

   功能：
   1. 写操作统一携带 X-Admin-Token
   2. ADMIN_TOKEN 只保存于当前标签页 sessionStorage
   3. 401 后清除旧 Token，并允许重新输入一次
   4. 请求超时、HTTP 错误、非 JSON 错误处理
   5. 自动轮询防重入
   6. 写操作防重复提交，按钮显示“处理中…”
   7. 候选复制按钮使用索引安全绑定
   8. 缺失状态显示“状态未知”
   9. Dispatcher 区分未初始化、空闲、处理中、等待重试、失败
   10. Research Stream 随机内容明确标记为演示数据
   ========================================================== */

let cachedCandidates = [];
let cachedThemeStrength = null;
let cachedThemeCoverageAudit = null;
let cachedThemeEventScores = null;
let selectedMajorThemeId = null;
let selectedSubthemeId = null;

const ADMIN_TOKEN_STORAGE_KEY = "yaoheng_admin_token";
const DEFAULT_REQUEST_TIMEOUT_MS = 15000;
const requestLocks = new Map();
const actionLocks = new Set();

/* ==========================================================
   基础工具
   ========================================================== */

function esc(value) {
    const div = document.createElement("div");
    div.innerText = String(value ?? "");
    return div.innerHTML;
}

function safeText(value, fallback = "--") {
    if (value === null || value === undefined || value === "") {
        return fallback;
    }
    return String(value);
}

function asArray(value) {
    return Array.isArray(value) ? value : [];
}

function booleanStateLabel(value, trueText, falseText, unknownText = "状态未知") {
    if (value === true) return trueText;
    if (value === false) return falseText;
    return unknownText;
}

function setText(id, value) {
    const element = document.getElementById(id);
    if (element) element.innerText = value;
}

function showView(name, element) {
    document.querySelectorAll(".view").forEach(item => {
        item.classList.remove("active");
    });

    const targetView = document.getElementById("view-" + name);
    if (targetView) targetView.classList.add("active");

    document.querySelectorAll(".menu-item").forEach(item => {
        item.classList.remove("active");
    });

    if (element) element.classList.add("active");

    if (name === "market") loadThemeGrid();
    if (name === "history") loadHistoryDashboard();
    if (name === "storage") loadStorageStatus();
    if (name === "realtime-decision") loadRealtimeDecisions();
    if (name === "portfolio") loadSimulatedPortfolio();
    if (name === "research") loadHistoricalResearch();
    if (name === "decision" || name === "decision-center") loadDecisionCenter();
    if (name === "library") loadAlphas();
    if (name === "scanner") loadCandidates();
    if (name === "mutator") loadMutations();
}

function statusHtml(name, enabled, detail = "") {
    let state = "stopped";
    let label = "状态未知";

    if (enabled === true) {
        state = "running";
        label = "运行中";
    } else if (enabled === false) {
        label = "已暂停";
    }

    return `
        <span class="dot ${state}"></span>
        <strong>${esc(name)}</strong>
        <span>${esc(label)}</span>
        <span>${esc(detail)}</span>
    `;
}

function dispatcherStatusHtml(dispatcher = {}) {
    const known = dispatcher && typeof dispatcher === "object" && Object.keys(dispatcher).length > 0;

    if (!known) {
        return `
            <span class="dot stopped"></span>
            <strong>统一 simulation 队列</strong>
            <span>未初始化</span>
            <span>Dispatcher 状态未知</span>
        `;
    }

    const pending = Number(dispatcher.pending_count ?? 0);
    const retryWaiting = Number(dispatcher.retry_waiting_count ?? 0);
    const processing = dispatcher.running === true || dispatcher.processing === true || pending > 0;

    let dotClass = "stopped";
    let label = "空闲";
    let detail = `待处理 ${pending} ｜ 等待重试 ${retryWaiting}`;

    if (processing) {
        dotClass = "running";
        label = "处理中";
    } else if (retryWaiting > 0) {
        label = "等待重试";
    } else if (dispatcher.last_error) {
        label = "最近失败";
        detail = safeText(dispatcher.last_error);
    }

    return `
        <span class="dot ${dotClass}"></span>
        <strong>统一 simulation 队列</strong>
        <span>${esc(label)}</span>
        <span>${esc(detail)}</span>
    `;
}

function formatUptime(seconds) {
    const total = Number(seconds || 0);
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const secs = Math.floor(total % 60);
    return `${hours}h ${minutes}m ${secs}s`;
}

/*
Railway 默认通常使用 UTC 时间。
无明确时区的完整日期时间暂时按照 UTC 解析。
只有时分秒时，不主动换算时区。
*/
function formatLocalTime(value, emptyText = "--") {
    if (!value || value === "--") return emptyText;

    const originalValue = String(value).trim();

    if (/^\d{2}:\d{2}:\d{2}$/.test(originalValue)) {
        return originalValue;
    }

    let parseValue = originalValue;

    if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(\.\d+)?$/.test(parseValue)) {
        parseValue = parseValue.replace(" ", "T") + "Z";
    } else if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$/.test(parseValue)) {
        parseValue += "Z";
    }

    const parsedDate = new Date(parseValue);
    if (Number.isNaN(parsedDate.getTime())) return originalValue;

    return parsedDate.toLocaleString("zh-CN", {
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false
    });
}

function friendlyTime(value, emptyText = "--") {
    return formatLocalTime(value, emptyText);
}

function friendlyError(...errors) {
    const messages = errors
        .filter(item => item && item !== "--")
        .map(item => String(item));

    return messages.length > 0 ? messages.join(" | ") : "暂无异常";
}

function signalBadgeClass(value) {
    if (value === "偏强" || value === "短线转强") return "green";
    if (value === "偏弱" || value === "短线转弱") return "red";
    return "blue";
}

function riskBadgeClass(value) {
    if (value === "高波动") return "red";
    if (value === "波动偏高") return "amber";
    return "green";
}

function categoryClass(category) {
    if (category === "已提交 Alpha") return "green";
    if (category === "可提交候选") return "purple";
    if (category === "可用 Alpha") return "blue";
    if (category === "潜力 Alpha") return "amber";
    return "red";
}

function normalizeRows(data) {
    if (Array.isArray(data)) return data;
    if (data && Array.isArray(data.rows)) return data.rows;
    if (data && Array.isArray(data.snapshots)) return data.snapshots;
    if (data && Array.isArray(data.history)) return data.history;
    return [];
}

function realtimeControlLabel(realtimeControl) {
    const status = realtimeControl || {};

    if (status.cloud_lease_active) return "本地开发环境临时接管实时连接";
    if (status.is_cloud_runtime) return "Railway 云端持有实时连接";
    if (status.is_local_runtime) return "本地环境运行";
    return "实时连接状态未知";
}

function dispatcherBadge(item) {
    if (item.ok) return { className: "green", text: "成功" };

    const message = String(item.message || "");
    if (message.includes("永久失败")) return { className: "red", text: "永久失败" };
    if (message.includes("重试")) return { className: "amber", text: "等待重试" };
    return { className: "red", text: "失败" };
}

/* ==========================================================
   管理 Token
   ========================================================== */

function getStoredAdminToken() {
    try {
        return (sessionStorage.getItem(ADMIN_TOKEN_STORAGE_KEY) || "").trim();
    } catch (error) {
        return "";
    }
}

function storeAdminToken(token) {
    const cleanToken = String(token || "").trim();
    if (!cleanToken) return;

    try {
        sessionStorage.setItem(ADMIN_TOKEN_STORAGE_KEY, cleanToken);
    } catch (error) {
        console.warn("无法保存 ADMIN_TOKEN 到 sessionStorage：", error);
    }
}

function clearStoredAdminToken() {
    try {
        sessionStorage.removeItem(ADMIN_TOKEN_STORAGE_KEY);
    } catch (error) {
        console.warn("无法清除 ADMIN_TOKEN：", error);
    }
}

function promptForAdminToken(message = "请输入曜衡投研台 ADMIN_TOKEN。\n\nToken 仅保存在当前浏览器标签页中，关闭标签页后会自动清除。") {
    const value = window.prompt(message);
    if (value === null) return "";

    const token = String(value).trim();
    if (token) storeAdminToken(token);
    return token;
}

/* ==========================================================
   通用请求
   ========================================================== */

async function fetchJson(url, options = {}) {
    const timeoutMs = Number(options.timeoutMs || DEFAULT_REQUEST_TIMEOUT_MS);
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

    const requestOptions = {
        ...options,
        headers: {
            Accept: "application/json",
            ...(options.headers || {})
        },
        signal: controller.signal
    };

    delete requestOptions.timeoutMs;

    try {
        const response = await fetch(url, requestOptions);
        const rawText = await response.text();
        let data;

        try {
            data = rawText ? JSON.parse(rawText) : {};
        } catch (error) {
            data = { detail: rawText.slice(0, 1000) };
        }

        if (!response.ok) {
            return {
                ...(data && typeof data === "object" && !Array.isArray(data) ? data : {}),
                ok: false,
                status_code: response.status,
                message: data?.message || `请求失败，HTTP ${response.status}`,
                detail: data?.detail || rawText.slice(0, 1000)
            };
        }

        return data;
    } catch (error) {
        if (error && error.name === "AbortError") {
            return {
                ok: false,
                status_code: null,
                message: "请求超时",
                detail: `${url} 超过 ${timeoutMs} ms 未返回`
            };
        }

        return {
            ok: false,
            status_code: null,
            message: "前端请求失败",
            detail: String(error)
        };
    } finally {
        clearTimeout(timeoutId);
    }
}

async function runSingleFlight(key, task) {
    if (requestLocks.has(key)) return requestLocks.get(key);

    const promise = (async () => {
        try {
            return await task();
        } finally {
            requestLocks.delete(key);
        }
    })();

    requestLocks.set(key, promise);
    return promise;
}

async function fetchJsonSingleFlight(url, options = {}) {
    const method = String(options.method || "GET").toUpperCase();
    return runSingleFlight(`${method}:${url}`, () => fetchJson(url, options));
}

async function fetchAdminJson(url, options = {}, allowRetry = true) {
    let token = getStoredAdminToken();
    if (!token) token = promptForAdminToken();

    if (!token) {
        return {
            ok: false,
            cancelled: true,
            message: "操作已取消：未提供管理 Token"
        };
    }

    const data = await fetchJson(url, {
        ...options,
        headers: {
            ...(options.headers || {}),
            "X-Admin-Token": token
        }
    });

    if (data && data.status_code === 401 && allowRetry) {
        clearStoredAdminToken();
        alert("管理 Token 无效或已经更新，请重新输入。");

        const newToken = promptForAdminToken("请重新输入曜衡投研台 ADMIN_TOKEN。");
        if (!newToken) return data;

        return fetchAdminJson(url, options, false);
    }

    return data;
}

async function runAdminAction(actionKey, task) {
    if (actionLocks.has(actionKey)) {
        alert("该操作正在处理中，请不要重复点击。");
        return { ok: false, busy: true, message: "操作正在处理中" };
    }

    const activeElement = document.activeElement;
    const triggerButton = activeElement instanceof HTMLButtonElement ? activeElement : null;
    const originalButtonText = triggerButton ? triggerButton.innerText : "";
    const originalDisabledState = triggerButton ? triggerButton.disabled : false;

    actionLocks.add(actionKey);

    if (triggerButton) {
        triggerButton.disabled = true;
        triggerButton.innerText = "处理中…";
    }

    try {
        return await task();
    } finally {
        actionLocks.delete(actionKey);

        if (triggerButton) {
            triggerButton.disabled = originalDisabledState;
            triggerButton.innerText = originalButtonText;
        }
    }
}

async function postAndAlert(url) {
    return runAdminAction(url, async () => {
        const data = await fetchAdminJson(url, { method: "POST" });
        alert(data.message || "请求已完成");
        await loadSystemStatus();
        return data;
    });
}

/* ==========================================================
   剪贴板
   ========================================================== */

async function copyText(text) {
    try {
        await navigator.clipboard.writeText(String(text));
        alert("已复制到剪贴板");
    } catch (error) {
        alert("复制失败，请手动复制");
    }
}

function copyCandidateId(alphaId) {
    copyText(alphaId);
}

function copyAllCandidateIds() {
    const ids = cachedCandidates
        .map(item => item.id)
        .filter(item => item && item !== "--");

    if (ids.length === 0) {
        alert("目前没有候选 ID");
        return;
    }

    copyText(ids.join("\n"));
}

/* ==========================================================
   按钮操作：Brain 与流水线
   ========================================================== */

async function loginBrain() {
    await postAndAlert("/api/brain/login");
    await loadBrainStatus();
}

async function startPipeline() {
    await postAndAlert("/api/pipeline/start");
    await loadBrainStatus();
}

async function stopPipeline() {
    await postAndAlert("/api/pipeline/stop");
}

/* ==========================================================
   按钮操作：Alpha 工厂
   ========================================================== */

async function startFactory() {
    await postAndAlert("/api/alpha-factory/start");
}

async function stopFactory() {
    await postAndAlert("/api/alpha-factory/stop");
}

async function generateAlpha() {
    await postAndAlert("/api/alpha/generate");
}

/* ==========================================================
   按钮操作：候选扫描器
   ========================================================== */

async function startScanner() {
    await postAndAlert("/api/candidate-scanner/start");
}

async function stopScanner() {
    await postAndAlert("/api/candidate-scanner/stop");
}

async function scanCandidatesNow() {
    const data = await postAndAlert("/api/candidate-scanner/scan-now");
    if (data.ok) await loadCandidates();
}

/* ==========================================================
   按钮操作：Alpha 变异器
   ========================================================== */

async function startMutator() {
    await postAndAlert("/api/auto-mutator/start");
}

async function stopMutator() {
    await postAndAlert("/api/auto-mutator/stop");
}

async function mutateAlpha() {
    const data = await postAndAlert("/api/alpha/mutate");
    if (data.ok) await loadMutations();
}

/* ==========================================================
   按钮操作：模拟演示引擎
   ========================================================== */

async function startEngine() {
    await postAndAlert("/api/engine/start");
}

async function stopEngine() {
    await postAndAlert("/api/engine/stop");
}

/* ==========================================================
   按钮操作：市场行情
   ========================================================== */

async function refreshMarketData() {
    await runAdminAction("/api/market/refresh", async () => {
        const data = await fetchAdminJson("/api/market/refresh", {
            method: "POST",
            timeoutMs: 60000
        });

        alert(data.message || "行情刷新请求已完成");

        await Promise.all([
            loadMarketData(),
            loadThemeGrid(),
            loadSignals(),
            loadSystemStatus(),
            loadHistoryDashboard(),
            loadRealtimeDecisions()
        ]);

        return data;
    });
}

/* ==========================================================
   按钮操作：市场信号
   ========================================================== */

async function startSignalEngine() {
    const data = await postAndAlert("/api/signals/start");

    if (data.ok) {
        await Promise.all([
            loadSignals(),
            loadHistoryDashboard(),
            loadRealtimeDecisions()
        ]);
    }
}

async function stopSignalEngine() {
    const data = await postAndAlert("/api/signals/stop");
    if (data.ok) await loadSignals();
}

async function refreshSignals() {
    await runAdminAction("/api/signals/refresh", async () => {
        const data = await fetchAdminJson("/api/signals/refresh", {
            method: "POST",
            timeoutMs: 30000
        });

        alert(data.message || "信号刷新请求已完成");

        await Promise.all([
            loadSignals(),
            loadSystemStatus(),
            loadHistoryDashboard(),
            loadRealtimeDecisions()
        ]);

        return data;
    });
}

/* ==========================================================
   按钮操作：盘中实时决策叠加层
   ========================================================== */

async function startRealtimeDecisionOverlay() {
    const data = await postAndAlert("/api/realtime-decisions/start");

    if (data.ok) {
        await loadRealtimeDecisions();
    }
}

async function stopRealtimeDecisionOverlay() {
    const data = await postAndAlert("/api/realtime-decisions/stop");

    if (data.ok) {
        await loadRealtimeDecisions();
    }
}

async function refreshRealtimeDecisionsNow() {
    await runAdminAction("/api/realtime-decisions/refresh-now", async () => {
        const data = await fetchAdminJson(
            "/api/realtime-decisions/refresh-now",
            {
                method: "POST",
                timeoutMs: 30000
            }
        );

        alert(data.message || "盘中决策刷新请求已完成");

        await Promise.all([
            loadRealtimeDecisions(),
            loadSystemStatus()
        ]);

        return data;
    });
}

/* ==========================================================
   按钮操作：模拟持仓账本
   ========================================================== */

async function refreshSimulatedPortfolioNow() {
    await runAdminAction("/api/simulated-portfolio/refresh-now", async () => {
        const data = await fetchAdminJson(
            "/api/simulated-portfolio/refresh-now",
            {
                method: "POST",
                timeoutMs: 30000
            }
        );

        alert(data.message || "模拟持仓刷新请求已完成");

        await Promise.all([
            loadSimulatedPortfolio(),
            loadSystemStatus()
        ]);

        return data;
    });
}

async function startSimulatedPortfolio() {
    const data = await postAndAlert("/api/simulated-portfolio/start");

    if (data.ok) {
        await loadSimulatedPortfolio();
    }
}

async function stopSimulatedPortfolio() {
    const data = await postAndAlert("/api/simulated-portfolio/stop");

    if (data.ok) {
        await loadSimulatedPortfolio();
    }
}

async function resetSimulatedPortfolio() {
    const confirmed = window.confirm(
        "确认重置模拟持仓账本吗？\n\n"
        + "该操作会清空现有模拟持仓、累计收益和模拟成交记录，"
        + "不会执行任何真实交易。"
    );

    if (!confirmed) {
        return;
    }

    await runAdminAction("/api/simulated-portfolio/reset", async () => {
        const data = await fetchAdminJson(
            "/api/simulated-portfolio/reset",
            {
                method: "POST",
                timeoutMs: 30000
            }
        );

        alert(data.message || "模拟持仓账本重置请求已完成");

        await Promise.all([
            loadSimulatedPortfolio(),
            loadSystemStatus()
        ]);

        return data;
    });
}

function bindSimulatedPortfolioButtons() {
    const bindings = [
        ["simulatedPortfolioRefreshButton", refreshSimulatedPortfolioNow],
        ["simulatedPortfolioStartButton", startSimulatedPortfolio],
        ["simulatedPortfolioStopButton", stopSimulatedPortfolio],
        ["simulatedPortfolioResetButton", resetSimulatedPortfolio]
    ];

    bindings.forEach(([id, handler]) => {
        const button = document.getElementById(id);

        if (!button) {
            return;
        }

        button.disabled = false;

        if (button.dataset.simulatedPortfolioBound === "true") {
            return;
        }

        button.addEventListener("click", handler);
        button.dataset.simulatedPortfolioBound = "true";
    });
}

/* ==========================================================
   按钮操作：历史数据
   ========================================================== */

async function runHistoryBackfillNow() {
    await runAdminAction("/api/history-backfill/run-now", async () => {
        const data = await fetchAdminJson("/api/history-backfill/run-now", {
            method: "POST",
            timeoutMs: 30000
        });

        alert(data.message || "历史补漏任务已经提交");
        await loadHistoryBackfillStatus();
        return data;
    });
}

async function saveSignalSnapshotNow() {
    await runAdminAction("/api/signal-store/save-now", async () => {
        const data = await fetchAdminJson("/api/signal-store/save-now", {
            method: "POST"
        });

        alert(data.message || "信号快照保存请求已完成");
        await Promise.all([loadSignalStoreStatus(), loadRecentSignalHistory()]);
        return data;
    });
}

/* ==========================================================
   加载 Brain 状态
   ========================================================== */

async function loadBrainStatus() {
    const data = await fetchJsonSingleFlight("/api/brain/status");
    const element = document.getElementById("brainStatus");
    if (!element) return;

    if (data.ok === false) {
        element.innerText = `读取失败：${data.message || "--"}`;
        return;
    }

    element.innerText = data.connected
        ? "已连接 Brain"
        : `未连接：${data.message || "--"}`;
}

/* ==========================================================
   加载模拟 Research Stream
   ========================================================== */

async function loadRuntime() {
    const data = await fetchJsonSingleFlight("/api/runtime");
    const stream = document.getElementById("stream");
    if (!stream) return;

    stream.innerHTML = "";

    if (data.ok === false) {
        stream.innerHTML = `
            <div class="summary-item">
                读取 Research Stream 失败：${esc(data.message || "--")}
            </div>
        `;
        return;
    }

    if (data.demo_mode) {
        stream.innerHTML += `
            <div class="summary-item">
                ⚠ ${esc(data.demo_message || "当前为随机演示数据，不代表真实策略输出")}
            </div>
        `;
    }

    asArray(data.stream).forEach(item => {
        const pnlClass = Number(item.pnl) >= 0 ? "green-text" : "red-text";

        stream.innerHTML += `
            <div class="stream-item">
                <div class="stream-top">
                    <div class="stream-time">${esc(item.time)}</div>
                    <div class="stream-state">${esc(item.state)}</div>
                </div>
                <div>${esc(item.signal)}</div>
                <div>
                    ${esc(item.ticker)} · ${esc(item.action)} ·
                    <span class="${pnlClass}">${esc(item.pnl)}%</span>
                </div>
            </div>
        `;
    });
}

/* ==========================================================
   加载 Alpaca 市场观察
   ========================================================== */

async function loadMarketData() {
    const data = await fetchJsonSingleFlight("/api/market/snapshot");
    const status = data.status || {};
    const realtimeControl = status.realtime_control || {};

    if (data.ok === false) {
        setText("marketMessage", `状态：读取行情失败：${data.message || "--"}`);

        const table = document.getElementById("marketTable");
        if (table) {
            table.innerHTML = `
                <tr>
                    <td colspan="10">读取行情失败：${esc(data.message || "--")}</td>
                </tr>
            `;
        }
        return;
    }

    setText("marketConnected", booleanStateLabel(status.connected, "已连接", "未连接"));
    setText("marketAuthenticated", booleanStateLabel(status.authenticated, "已认证", "未认证"));
    setText("marketWatchlist", data.watchlist_count ?? 0);
    setText("marketReady", data.ready_count ?? 0);

    setText(
        "marketMessage",
        `状态：${status.last_message || "--"} ｜ 实时控制：${realtimeControlLabel(realtimeControl)}`
    );

    setText(
        "marketHistoryRefresh",
        `最近历史刷新：${friendlyTime(status.history_last_refresh, "等待首次刷新")}`
    );

    setText(
        "marketRealtimeUpdate",
        `最近实时推送：${friendlyTime(status.realtime_last_update, "等待实时分钟线")}`
    );

    setText(
        "marketError",
        `最近错误：${friendlyError(
            status.last_error,
            status.history_last_error,
            status.dynamic_snapshot_last_error
        )}`
    );

    const table = document.getElementById("marketTable");
    if (!table) return;

    table.innerHTML = "";
    const rows = asArray(data.rows);

    if (rows.length === 0) {
        table.innerHTML = `
            <tr>
                <td colspan="10">等待行情初始化</td>
            </tr>
        `;
        return;
    }

    rows.forEach(item => {
        const changeClass = Number(item.change_pct) >= 0 ? "green-text" : "red-text";

        table.innerHTML += `
            <tr>
                <td><strong>${esc(item.symbol)}</strong></td>
                <td>${esc(item.price)}</td>
                <td class="${changeClass}">${esc(item.change_pct)}%</td>
                <td>${esc(item.previous_close)}</td>
                <td>${esc(item.open)}</td>
                <td>${esc(item.high)}</td>
                <td>${esc(item.low)}</td>
                <td>${esc(item.volume)}</td>
                <td>${esc(friendlyTime(item.updated_at, "--"))}</td>
                <td>${esc(item.source)}</td>
            </tr>
        `;
    });
}

/* ==========================================================
   加载市场主线热力图

   对应后端：
   /api/themes/strength

   UI 结构：
   1. 上方大方向方格：今日分 / 7天分 / 变化
   2. 点击大方向：下方细分板块表
   3. 点击细分板块：显示股票详情
   ========================================================== */

function themePointsText(value) {
    if (value === null || value === undefined || value === "") {
        return "--";
    }

    const text = String(value);

    if (text.startsWith("+") || text.startsWith("-")) {
        return text;
    }

    const number = Number(value);

    if (!Number.isFinite(number)) {
        return text;
    }

    return number > 0 ? `+${number}` : String(number);
}

function themeScoreText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toFixed(1);
}

function themeHeatLevelClass(value) {
    const level = Number(value);

    if (Number.isFinite(level)) {
        return `theme-heat-level-${Math.max(0, Math.min(5, Math.round(level)))}`;
    }

    return "theme-heat-level-0";
}

function themeChangeClass(value) {
    const number = Number(value);

    if (number > 0) {
        return "theme-change-up";
    }

    if (number < 0) {
        return "theme-change-down";
    }

    return "theme-change-flat";
}

function themeChangeArrow(value) {
    const number = Number(value);

    if (number > 0) {
        return "↑";
    }

    if (number < 0) {
        return "↓";
    }

    return "→";
}

function themeCoveragePercent(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return `${(number * 100).toFixed(1)}%`;
}

function themeCoverageQualityText(value) {
    const text = String(value || "").toLowerCase();

    if (text === "high") {
        return "高";
    }

    if (text === "medium") {
        return "中";
    }

    if (text === "low") {
        return "低";
    }

    return "未知";
}

function themeCoverageQualityBadgeClass(value) {
    const text = String(value || "").toLowerCase();

    if (text === "high") {
        return "green";
    }

    if (text === "medium") {
        return "amber";
    }

    if (text === "low") {
        return "red";
    }

    return "blue";
}

function getThemeCoverageSummary() {
    return cachedThemeCoverageAudit?.summary || {};
}

function getThemeCoverageMajorRows() {
    return asArray(cachedThemeCoverageAudit?.major_coverage);
}

function findThemeCoverageMajor(majorThemeId) {
    return getThemeCoverageMajorRows().find(
        item => item.major_theme_id === majorThemeId
    ) || null;
}

function themeCoverageSummaryText() {
    const summary = getThemeCoverageSummary();

    if (!summary || Object.keys(summary).length === 0) {
        return "覆盖审计：等待加载";
    }

    return [
        `覆盖质量 ${themeCoverageQualityText(summary.overall_quality)}`,
        `行情归类率 ${themeCoveragePercent(summary.mapped_market_symbol_ratio)}`,
        `核心覆盖率 ${themeCoveragePercent(summary.core_coverage_ratio)}`,
        `重要未归类 ${summary.important_unmapped_symbol_count ?? 0}`,
        `代表股问题 ${summary.representative_finding_count ?? 0}`
    ].join(" ｜ ");
}

function renderThemeCoverageCards() {
    const summary = getThemeCoverageSummary();

    if (!summary || Object.keys(summary).length === 0) {
        setText("themeCoverageQuality", "--");
        setText("themeCoverageMappedRatio", "--");
        setText("themeCoverageCoreRatio", "--");
        setText("themeCoverageImportantUnmapped", "0");
        setText("themeCoverageRepresentativeFindings", "0");
        setText("themeCoverageQualityMessage", "等待覆盖审计数据");
        return;
    }

    const qualityElement = document.getElementById("themeCoverageQuality");

    if (qualityElement) {
        qualityElement.innerHTML = `
            <span class="badge ${themeCoverageQualityBadgeClass(summary.overall_quality)}">
                ${esc(themeCoverageQualityText(summary.overall_quality))}
            </span>
        `;
    }

    setText(
        "themeCoverageMappedRatio",
        themeCoveragePercent(summary.mapped_market_symbol_ratio)
    );

    setText(
        "themeCoverageCoreRatio",
        themeCoveragePercent(summary.core_coverage_ratio)
    );

    setText(
        "themeCoverageImportantUnmapped",
        summary.important_unmapped_symbol_count ?? 0
    );

    setText(
        "themeCoverageRepresentativeFindings",
        summary.representative_finding_count ?? 0
    );

    setText(
        "themeCoverageQualityMessage",
        summary.quality_message || "覆盖审计读取成功"
    );
}

function themeCoverageMajorText(majorThemeId) {
    const audit = findThemeCoverageMajor(majorThemeId);

    if (!audit) {
        return "覆盖审计：当前大方向暂无覆盖审计数据。";
    }

    return [
        `普通覆盖 ${audit.matched_symbol_count ?? 0} / ${audit.expected_symbol_count ?? 0}`,
        `核心覆盖 ${audit.core_matched_symbol_count ?? 0} / ${audit.core_expected_symbol_count ?? 0}`,
        `核心覆盖率 ${themeCoveragePercent(audit.core_coverage_ratio)}`,
        `低覆盖细分 ${audit.low_core_coverage_subtheme_count ?? audit.low_coverage_subtheme_count ?? 0}`
    ].join(" ｜ ");
}

/* ==========================================================
   事件评分状态

   对应后端：
   /api/events/scores

   设计目标：
   1. 不让热力图误以为资讯分已经完全接入。
   2. 明确显示当前事件分数量、有效窗口、最近事件时间。
   3. 如果事件接口暂时失败，不影响行情热力图和覆盖审计。
   ========================================================== */

function getThemeEventRows() {
    if (!cachedThemeEventScores) {
        return [];
    }

    return (
        asArray(cachedThemeEventScores.active_event_scores)
        .concat(asArray(cachedThemeEventScores.event_scores))
        .concat(asArray(cachedThemeEventScores.scores))
        .concat(asArray(cachedThemeEventScores.rows))
        .concat(asArray(cachedThemeEventScores.events))
    );
}

function getThemeEventSummary() {
    if (!cachedThemeEventScores || typeof cachedThemeEventScores !== "object") {
        return {};
    }

    return cachedThemeEventScores.summary || cachedThemeEventScores.status || {};
}

function themeEventNumber(value, fallback = 0) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return fallback;
    }

    return number;
}

function themeEventStatusText() {
    if (!cachedThemeEventScores) {
        return "事件评分：未接入或读取失败，当前热力图主要依赖行情分。";
    }

    if (cachedThemeEventScores.ok === false) {
        return `事件评分：读取失败｜${cachedThemeEventScores.message || "--"}`;
    }

    const rows = getThemeEventRows();
    const summary = getThemeEventSummary();

    const activeCount = (
        summary.active_event_count
        ?? summary.active_count
        ?? cachedThemeEventScores.active_event_count
        ?? cachedThemeEventScores.active_count
        ?? rows.length
    );

    const expiredCount = (
        summary.expired_event_count
        ?? summary.expired_count
        ?? cachedThemeEventScores.expired_event_count
        ?? cachedThemeEventScores.expired_count
        ?? 0
    );

    if (Number(activeCount || 0) <= 0) {
        return "事件评分：暂无有效事件分，当前热力图主要依赖行情分。";
    }

    return `事件评分：已接入｜有效事件 ${activeCount} 条｜过期事件 ${expiredCount} 条`;
}

function themeEventWindowText() {
    const summary = getThemeEventSummary();

    const halfLifeHours = (
        summary.default_half_life_hours
        ?? summary.half_life_hours
        ?? cachedThemeEventScores?.default_half_life_hours
        ?? cachedThemeEventScores?.half_life_hours
        ?? "--"
    );

    const maxAgeHours = (
        summary.default_max_age_hours
        ?? summary.max_age_hours
        ?? cachedThemeEventScores?.default_max_age_hours
        ?? cachedThemeEventScores?.max_age_hours
        ?? "--"
    );

    return `半衰期 ${halfLifeHours} 小时｜最长有效 ${maxAgeHours} 小时`;
}

function themeEventLatestTimeText() {
    const rows = getThemeEventRows();

    const candidates = rows
        .map(item => (
            item.event_time
            || item.published_at
            || item.created_at
            || item.updated_at
            || item.generated_at
            || item.time
            || item.timestamp
        ))
        .filter(Boolean);

    const summary = getThemeEventSummary();

    const latest = (
        summary.latest_event_time
        || summary.latest_event_at
        || cachedThemeEventScores?.latest_event_time
        || cachedThemeEventScores?.latest_event_at
        || candidates[0]
        || "--"
    );

    return friendlyTime(latest, "--");
}

function themeEventImpactModeText() {
    const summary = getThemeEventSummary();

    const source = (
        summary.source
        || summary.event_source
        || cachedThemeEventScores?.source
        || cachedThemeEventScores?.event_source
        || "--"
    );

    const scoringMode = (
        summary.scoring_mode
        || cachedThemeEventScores?.scoring_mode
        || cachedThemeEventScores?.method
        || "--"
    );

    return `来源 ${source}｜评分 ${scoringMode}`;
}

function ensureThemeEventStatusPanel() {
    if (document.getElementById("themeEventStatusPanel")) {
        return;
    }

    const grid = document.getElementById("majorThemeGrid");

    if (!grid || !grid.parentElement) {
        return;
    }

    grid.insertAdjacentHTML(
        "beforebegin",
        `
            <div
                id="themeEventStatusPanel"
                class="summary-box"
            >
                <div class="summary-item">
                    <strong>事件评分状态</strong>
                    <div id="themeEventStatusText">
                        事件评分：等待加载
                    </div>
                </div>

                <div class="summary-item">
                    <strong>有效窗口</strong>
                    <div id="themeEventWindowText">
                        --
                    </div>
                </div>

                <div class="summary-item">
                    <strong>最近事件</strong>
                    <div id="themeEventLatestTimeText">
                        --
                    </div>
                </div>

                <div class="summary-item">
                    <strong>事件来源</strong>
                    <div id="themeEventImpactModeText">
                        --
                    </div>
                </div>
            </div>
        `
    );
}

function renderThemeEventStatus() {
    ensureThemeEventStatusPanel();

    setText(
        "themeEventStatusText",
        themeEventStatusText()
    );

    setText(
        "themeEventWindowText",
        themeEventWindowText()
    );

    setText(
        "themeEventLatestTimeText",
        themeEventLatestTimeText()
    );

    setText(
        "themeEventImpactModeText",
        themeEventImpactModeText()
    );
}


function getThemeMajorRows() {
    return asArray(cachedThemeStrength?.major_themes);
}

function findMajorTheme(majorThemeId) {
    return getThemeMajorRows().find(item => item.major_theme_id === majorThemeId) || null;
}

function findSubtheme(majorThemeId, subthemeId) {
    const major = findMajorTheme(majorThemeId);

    if (!major) {
        return null;
    }

    return asArray(major.subthemes).find(item => item.subtheme_id === subthemeId) || null;
}

function renderMajorThemeGrid() {
    const grid = document.getElementById("majorThemeGrid");

    if (!grid) {
        return;
    }

    const rows = getThemeMajorRows();

    grid.innerHTML = "";

    if (!rows.length) {
        grid.innerHTML = `
            <div class="summary-item">
                暂无主题评分数据。等待行情和主题评分初始化。
            </div>
        `;
        return;
    }

    rows.forEach(item => {
        const isSelected = item.major_theme_id === selectedMajorThemeId;
        const heatClass = themeHeatLevelClass(item.heat_level);
        const changePoints = item.score_change_points ?? 0;
        const changeClass = themeChangeClass(changePoints);

        grid.innerHTML += `
            <button
                class="major-theme-card ${heatClass} ${isSelected ? "selected" : ""}"
                data-major-theme-id="${esc(item.major_theme_id)}"
                type="button"
            >
                <div class="major-theme-name">
                    ${esc(item.major_display_name || item.major_theme_name || item.name || "--")}
                </div>

                <div class="major-theme-score-row">
                    <span>今日</span>
                    <strong>${esc(themePointsText(item.today_points_text ?? item.today_points))}</strong>
                </div>

                <div class="major-theme-score-row">
                    <span>7天</span>
                    <strong>${esc(themePointsText(item.seven_day_points_text ?? item.seven_day_points))}</strong>
                </div>

                <div class="major-theme-change ${changeClass}">
                    ${esc(themeChangeArrow(changePoints))}
                    ${esc(item.score_change_label || "--")}
                </div>
            </button>
        `;
    });

    grid.querySelectorAll(".major-theme-card").forEach(button => {
        button.addEventListener("click", () => {
            selectMajorTheme(button.dataset.majorThemeId);
        });
    });
}

function renderSelectedMajorTheme() {
    const table = document.getElementById("subthemeScoreTable");
    const reasonBox = document.getElementById("selectedMajorThemeReason");

    if (!table) {
        return;
    }

    table.innerHTML = "";

    const major = findMajorTheme(selectedMajorThemeId);

    if (!major) {
        setText("selectedMajorThemeTitle", "细分板块");
        setText("selectedMajorThemeSummary", "点击上方大方向方格后，查看其下属细分行业 / 产业链环节。");

        if (reasonBox) {
            reasonBox.innerHTML = `
                <div class="summary-item">
                    暂无选中大方向。
                </div>
            `;
        }

        table.innerHTML = `
            <tr>
                <td colspan="6">
                    尚未选择大方向
                </td>
            </tr>
        `;

        renderSelectedSubtheme();
        return;
    }

    setText(
        "selectedMajorThemeTitle",
        `${major.major_display_name || major.major_theme_name || "--"}：细分板块`
    );

    setText(
        "selectedMajorThemeSummary",
        `今日 ${themePointsText(major.today_points_text ?? major.today_points)} ｜ 7天 ${themePointsText(major.seven_day_points_text ?? major.seven_day_points)} ｜ ${major.score_change_label || "--"}`
    );

    if (reasonBox) {
        const coverageAudit = findThemeCoverageMajor(major.major_theme_id);

        reasonBox.innerHTML = `
            <div class="summary-item">
                ${esc(major.main_reason || major.reason || "暂无原因说明")}
            </div>
            <div class="summary-item">
                覆盖标的：${esc(major.matched_symbol_count ?? 0)} / ${esc(major.total_symbol_count ?? 0)}
                ｜ 强细分：${esc(major.hot_subtheme_count ?? 0)}
                ｜ 细分数量：${esc(major.subtheme_count ?? 0)}
            </div>
            <div class="summary-item">
                覆盖审计：${esc(themeCoverageMajorText(major.major_theme_id))}
            </div>
            <div class="summary-item">
                可信度：<span class="badge ${themeCoverageQualityBadgeClass(coverageAudit?.core_coverage_level)}">${esc(themeCoverageQualityText(coverageAudit?.core_coverage_level))}</span>
                ｜ ${esc(coverageAudit?.core_coverage_message || "等待核心代表股覆盖审计")}
            </div>
        `;
    }

    const subthemes = asArray(major.subthemes);

    if (!subthemes.length) {
        table.innerHTML = `
            <tr>
                <td colspan="6">
                    当前大方向暂无细分板块数据
                </td>
            </tr>
        `;

        renderSelectedSubtheme();
        return;
    }

    subthemes
        .slice()
        .sort((left, right) => Number(right.today_score || 0) - Number(left.today_score || 0))
        .forEach(item => {
            const selectedClass = item.subtheme_id === selectedSubthemeId ? "selected-row" : "";
            const changePoints = item.score_change_points ?? 0;
            const changeClass = themeChangeClass(changePoints);

            table.innerHTML += `
                <tr
                    class="subtheme-score-row ${selectedClass}"
                    data-major-theme-id="${esc(major.major_theme_id)}"
                    data-subtheme-id="${esc(item.subtheme_id)}"
                >
                    <td>
                        <strong>${esc(item.subtheme_name || item.name || "--")}</strong>
                    </td>
                    <td>
                        <span class="theme-point-pill ${themeHeatLevelClass(item.heat_level)}">
                            ${esc(themePointsText(item.today_points_text ?? item.today_points))}
                        </span>
                    </td>
                    <td>
                        <span class="theme-point-pill soft">
                            ${esc(themePointsText(item.seven_day_points_text ?? item.seven_day_points))}
                        </span>
                    </td>
                    <td class="${changeClass}">
                        ${esc(themeChangeArrow(changePoints))}
                        ${esc(item.score_change_label || "--")}
                    </td>
                    <td>${esc(item.today_reason || item.reason || "--")}</td>
                    <td class="expr">${esc(item.symbols_text || asArray(item.symbols).join(" / ") || "--")}</td>
                </tr>
            `;
        });

    table.querySelectorAll(".subtheme-score-row").forEach(row => {
        row.addEventListener("click", () => {
            selectSubtheme(row.dataset.majorThemeId, row.dataset.subthemeId);
        });
    });

    renderSelectedSubtheme();
}

function renderSelectedSubtheme() {
    const table = document.getElementById("themeSymbolDetailTable");
    const summary = document.getElementById("selectedSubthemeSummary");

    if (!table) {
        return;
    }

    table.innerHTML = "";

    const subtheme = findSubtheme(selectedMajorThemeId, selectedSubthemeId);

    if (!subtheme) {
        setText(
            "selectedSubthemeMessage",
            "点击细分板块后，查看该板块内的股票评分、涨跌幅、量比、方向和风险。"
        );

        if (summary) {
            summary.innerHTML = `
                <div class="summary-item">
                    暂无选中细分板块。
                </div>
            `;
        }

        table.innerHTML = `
            <tr>
                <td colspan="7">
                    尚未选择细分板块
                </td>
            </tr>
        `;

        return;
    }

    setText(
        "selectedSubthemeMessage",
        `${subtheme.subtheme_name || subtheme.name || "--"} ｜ 今日 ${themePointsText(subtheme.today_points_text ?? subtheme.today_points)} ｜ 7天 ${themePointsText(subtheme.seven_day_points_text ?? subtheme.seven_day_points)} ｜ ${subtheme.score_change_label || "--"}`
    );

    if (summary) {
        summary.innerHTML = `
            <div class="summary-item">
                ${esc(subtheme.today_reason || subtheme.reason || "暂无原因说明")}
            </div>
            <div class="summary-item">
                股票池：${esc(subtheme.symbols_text || asArray(subtheme.symbols).join(" / ") || "--")}
            </div>
            <div class="summary-item">
                ETF：${esc(asArray(subtheme.etfs).join(" / ") || "--")}
            </div>
        `;
    }

    const scoredRows = asArray(subtheme.all_scored_symbols);

    if (!scoredRows.length) {
        const symbols = asArray(subtheme.symbols);

        if (!symbols.length) {
            table.innerHTML = `
                <tr>
                    <td colspan="7">
                        当前细分板块暂无股票池
                    </td>
                </tr>
            `;
            return;
        }

        symbols.forEach(symbol => {
            table.innerHTML += `
                <tr>
                    <td><strong>${esc(symbol)}</strong></td>
                    <td>--</td>
                    <td>--</td>
                    <td>--</td>
                    <td>等待行情</td>
                    <td>--</td>
                    <td>--</td>
                </tr>
            `;
        });

        return;
    }

    scoredRows
        .slice()
        .sort((left, right) => Number(right.composite_score || 0) - Number(left.composite_score || 0))
        .forEach(item => {
            const changeValue = Number(item.change_pct ?? 0);
            const changeClass = changeValue >= 0 ? "green-text" : "red-text";

            table.innerHTML += `
                <tr>
                    <td><strong>${esc(item.symbol || "--")}</strong></td>
                    <td><strong>${esc(themeScoreText(item.composite_score))}</strong></td>
                    <td class="${changeClass}">${esc(item.change_pct ?? "--")}%</td>
                    <td>${esc(item.volume_ratio ?? "--")}</td>
                    <td>${esc(item.direction || "--")}</td>
                    <td>
                        <span class="badge ${riskBadgeClass(item.risk)}">
                            ${esc(item.risk || "--")}
                        </span>
                    </td>
                    <td>${esc(item.price ?? "--")}</td>
                </tr>
            `;
        });
}

function selectMajorTheme(majorThemeId) {
    selectedMajorThemeId = majorThemeId || null;
    selectedSubthemeId = null;

    renderMajorThemeGrid();
    renderSelectedMajorTheme();
}

function selectSubtheme(majorThemeId, subthemeId) {
    selectedMajorThemeId = majorThemeId || selectedMajorThemeId;
    selectedSubthemeId = subthemeId || null;

    renderMajorThemeGrid();
    renderSelectedMajorTheme();
}

function clearThemeGridSelection() {
    selectedMajorThemeId = null;
    selectedSubthemeId = null;

    renderMajorThemeGrid();
    renderSelectedMajorTheme();
}

async function loadThemeGrid() {
    const [strengthData, coverageData, eventData] = await Promise.all([
        fetchJsonSingleFlight(
            "/api/themes/strength",
            {
                timeoutMs: 45000
            }
        ),

        fetchJsonSingleFlight(
            "/api/themes/coverage-audit",
            {
                timeoutMs: 45000
            }
        ),

        fetchJsonSingleFlight(
            "/api/events/scores",
            {
                timeoutMs: 45000
            }
        )
    ]);

    if (coverageData && coverageData.ok !== false) {
        cachedThemeCoverageAudit = coverageData;
    } else {
        cachedThemeCoverageAudit = null;
    }

    if (eventData && eventData.ok !== false) {
        cachedThemeEventScores = eventData;
    } else {
        cachedThemeEventScores = eventData || null;
    }

    renderThemeCoverageCards();
    renderThemeEventStatus();

    if (strengthData.ok === false) {
        setText(
            "themeGridMessage",
            `状态：读取主题热力图失败：${strengthData.message || "--"}`
        );

        setText(
            "themeGridGeneratedAt",
            "最近评分时间：--"
        );

        cachedThemeStrength = {
            major_themes: [],
            subthemes: []
        };

        renderThemeCoverageCards();
        renderThemeEventStatus();
        renderMajorThemeGrid();
        renderSelectedMajorTheme();

        return;
    }

    cachedThemeStrength = strengthData;

    const majorRows = getThemeMajorRows();
    const coverageSummary = getThemeCoverageSummary();
    const coverageFailed = coverageData && coverageData.ok === false;

    if (
        selectedMajorThemeId
        &&
        !findMajorTheme(selectedMajorThemeId)
    ) {
        selectedMajorThemeId = null;
        selectedSubthemeId = null;
    }

    if (
        selectedSubthemeId
        &&
        !findSubtheme(selectedMajorThemeId, selectedSubthemeId)
    ) {
        selectedSubthemeId = null;
    }

    const coverageMessage = coverageFailed
        ? `覆盖审计读取失败：${coverageData.message || "--"}`
        : themeCoverageSummaryText();

    const eventMessage = themeEventStatusText();

    setText(
        "themeGridMessage",
        `状态：${strengthData.message || "市场主线热力图读取成功"} ｜ 大方向 ${majorRows.length} 个 ｜ ${coverageMessage} ｜ ${eventMessage}`
    );

    setText(
        "themeGridGeneratedAt",
        `最近评分时间：${friendlyTime(strengthData.generated_at, "--")}`
        + ` ｜ 覆盖审计时间：${friendlyTime(cachedThemeCoverageAudit?.generated_at, "--")}`
        + ` ｜ 最近事件：${themeEventLatestTimeText()}`
        + (
            coverageSummary.quality_message
                ? ` ｜ ${coverageSummary.quality_message}`
                : ""
        )
    );

    renderThemeEventStatus();
    renderMajorThemeGrid();
    renderSelectedMajorTheme();
}



/* ==========================================================
   加载市场信号
   ========================================================== */

async function loadSignals() {
    const data = await fetchJsonSingleFlight("/api/signals/snapshot");
    const status = data.status || {};
    const summary = data.summary || {};
    const table = document.getElementById("signalTable");

    if (data.ok === false) {
        setText("signalMessage", `状态：读取信号失败：${data.message || "--"}`);

        if (table) {
            table.innerHTML = `
                <tr>
                    <td colspan="12">读取市场信号失败：${esc(data.message || "--")}</td>
                </tr>
            `;
        }
        return;
    }

    const valueMap = {
        signalTotal: summary.total_symbols ?? 0,
        signalStrong: summary.strong_count ?? 0,
        signalWeak: summary.weak_count ?? 0,
        signalVolatile: summary.volatile_count ?? 0,
        signalNearHigh: summary.near_high_count ?? 0,
        signalNearLow: summary.near_low_count ?? 0
    };

    Object.entries(valueMap).forEach(([id, value]) => setText(id, value));

    setText("signalLastRefresh", friendlyTime(status.last_refresh, "等待首次刷新"));
    setText("signalEngineState", booleanStateLabel(status.started, "运行中", "已暂停"));
    setText(
        "signalMessage",
        `状态：${data.waiting_for_market_data ? "等待行情初始化" : (status.last_message || "--")}`
    );
    setText("signalError", `最近错误：${friendlyError(status.last_error)}`);

    const highlights = document.getElementById("signalHighlights");
    if (highlights) {
        if (data.waiting_for_market_data) {
            highlights.innerHTML = `<div class="summary-item">等待行情缓存初始化完成</div>`;
        } else {
            highlights.innerHTML = `
                <div class="summary-item">强势：${esc(asArray(summary.top_strong).join(", ") || "--")}</div>
                <div class="summary-item">弱势：${esc(asArray(summary.top_weak).join(", ") || "--")}</div>
                <div class="summary-item">高波动：${esc(asArray(summary.top_volatile).join(", ") || "--")}</div>
            `;
        }
    }

    if (!table) return;

    table.innerHTML = "";
    const rows = asArray(data.rows);

    if (rows.length === 0) {
        table.innerHTML = `
            <tr>
                <td colspan="12">等待行情初始化或暂无有效市场信号</td>
            </tr>
        `;
        return;
    }

    rows.forEach(item => {
        const changeClass = Number(item.change_pct) >= 0 ? "green-text" : "red-text";

        table.innerHTML += `
            <tr>
                <td><strong>${esc(item.symbol)}</strong></td>
                <td>${esc(item.price)}</td>
                <td class="${changeClass}">${esc(item.change_pct)}%</td>
                <td><span class="badge ${signalBadgeClass(item.direction)}">${esc(item.direction)}</span></td>
                <td><span class="badge ${riskBadgeClass(item.risk)}">${esc(item.risk)}</span></td>
                <td>${esc(item.signal)}</td>
                <td>${esc(item.intraday_range_pct)}%</td>
                <td>${esc(item.short_momentum_pct)}%</td>
                <td>${esc(item.volume_ratio)}</td>
                <td>${esc(item.position_in_range)}</td>
                <td><strong>${esc(item.score)}</strong></td>
                <td>${esc(item.history_points)}</td>
            </tr>
        `;
    });
}

/* ==========================================================
   加载历史分钟线补漏状态
   ========================================================== */

async function loadHistoryBackfillStatus() {
    const data = await fetchJsonSingleFlight("/api/history-backfill/status");
    const status = data.status || {};
    const automation = data.automation || {};

    const automationEnabled = data.ok !== false && typeof automation.enabled === "boolean"
        ? automation.enabled
        : null;

    const initialDelaySeconds = automation.initial_delay_seconds ?? "--";
    const intervalSeconds = automation.interval_seconds ?? null;
    const intervalHours = automation.interval_hours ?? (intervalSeconds ? Number(intervalSeconds) / 3600 : "--");

    setText("historyBackfillRunning", booleanStateLabel(status.running, "执行中", "空闲"));
    setText("historyBackfillLastSuccess", friendlyTime(status.last_success, "尚未成功执行"));
    setText("historyBackfillFetchedRows", status.last_fetched_rows ?? 0);
    setText("historyBackfillSavedRows", status.last_saved_rows ?? 0);

    setText(
        "historyBackfillMessage",
        `状态：${data.ok === false ? `读取失败：${data.message || "--"}` : (status.last_message || "--")}`
    );

    setText("historyBackfillAttempt", `最近执行：${friendlyTime(status.last_attempt, "尚未执行")}`);
    setText(
        "historyBackfillWindow",
        `补漏区间：${friendlyTime(status.last_start, "--")} → ${friendlyTime(status.last_end, "--")}`
    );
    setText("historyBackfillSymbols", `扫描股票数：${status.last_symbol_count ?? 0}`);
    setText("historyBackfillFiles", `更新文件数：${status.last_files_updated ?? 0}`);
    setText(
        "historyBackfillError",
        `最近错误：${friendlyError(status.last_error, data.ok === false ? data.detail : null)}`
    );

    setText(
        "historyBackfillAutomation",
        `自动补漏：${booleanStateLabel(automationEnabled, "已启用", "已暂停")}`
    );
    setText("historyBackfillInitialDelay", `启动后首次补漏：延迟 ${initialDelaySeconds} 秒`);
    setText("historyBackfillFrequency", `自动补漏频率：每 ${intervalHours} 小时`);
    setText("historyBackfillNextRun", `下次预计补漏：${friendlyTime(automation.next_run_at, "状态未知")}`);
}

/* ==========================================================
   加载市场信号快照存储状态
   ========================================================== */

async function loadSignalStoreStatus() {
    const data = await fetchJsonSingleFlight("/api/signal-store/status");
    const status = data.status || {};

    setText("signalStoreState", booleanStateLabel(status.started, "运行中", "已暂停"));
    setText("signalStoreLastSaved", friendlyTime(status.last_saved_at, "尚未保存"));
    setText("signalStoreTotalSnapshots", status.total_snapshots ?? 0);
    setText("signalStoreTotalRows", status.total_rows ?? 0);

    setText(
        "signalStoreMessage",
        `状态：${data.ok === false ? `读取失败：${data.message || "--"}` : (status.last_message || "--")}`
    );

    setText("signalStoreInterval", `自动保存频率：${status.interval_seconds ?? "--"} 秒`);
    setText("signalStoreLatestRows", `最近保存标的数：${status.latest_row_count ?? 0}`);
    setText("signalStoreLatestFile", `最近历史文件：${status.latest_file || "--"}`);
    setText(
        "signalStoreError",
        `最近错误：${friendlyError(status.last_error, data.ok === false ? data.detail : null)}`
    );
}

/* ==========================================================
   加载最近信号历史快照
   ========================================================== */

async function loadRecentSignalHistory() {
    const data = await fetchJsonSingleFlight("/api/signal-store/recent?limit=30");
    const rows = normalizeRows(data);
    const table = document.getElementById("recentHistoryTable");
    if (!table) return;

    table.innerHTML = "";

    if (data && data.ok === false) {
        table.innerHTML = `
            <tr>
                <td colspan="7">读取历史快照失败：${esc(data.message || "--")}</td>
            </tr>
        `;
        return;
    }

    if (rows.length === 0) {
        table.innerHTML = `<tr><td colspan="7">暂无历史快照</td></tr>`;
        return;
    }

    rows.slice().reverse().forEach(item => {
        const summary = item.summary || {};

        table.innerHTML += `
            <tr>
                <td>${esc(friendlyTime(item.saved_at, "--"))}</td>
                <td>${esc(item.row_count ?? 0)}</td>
                <td>${esc(summary.strong_count ?? 0)}</td>
                <td>${esc(summary.weak_count ?? 0)}</td>
                <td>${esc(summary.volatile_count ?? 0)}</td>
                <td>${esc(summary.near_high_count ?? 0)}</td>
                <td>${esc(summary.near_low_count ?? 0)}</td>
            </tr>
        `;
    });
}

/* ==========================================================
   加载指定股票信号历史
   ========================================================== */

async function loadSymbolSignalHistory() {
    const input = document.getElementById("historySymbolInput");
    const summary = document.getElementById("symbolHistorySummary");
    const table = document.getElementById("symbolHistoryTable");

    if (!input || !table) return;

    const symbol = String(input.value || "").trim().toUpperCase();

    if (!symbol) {
        alert("请输入股票代码");
        return;
    }

    const data = await fetchJsonSingleFlight(`/api/signal-store/symbol/${encodeURIComponent(symbol)}?limit=200`);
    const rows = normalizeRows(data);
    table.innerHTML = "";

    if (data && data.ok === false) {
        if (summary) summary.innerText = `${symbol}：读取失败：${data.message || "--"}`;
        table.innerHTML = `<tr><td colspan="10">读取 ${esc(symbol)} 历史记录失败</td></tr>`;
        return;
    }

    if (summary) summary.innerText = `${symbol}：共读取 ${rows.length} 条历史记录`;

    if (rows.length === 0) {
        table.innerHTML = `<tr><td colspan="10">暂无 ${esc(symbol)} 的历史信号记录</td></tr>`;
        return;
    }

    rows.slice().reverse().forEach(item => {
        const changeClass = Number(item.change_pct) >= 0 ? "green-text" : "red-text";

        table.innerHTML += `
            <tr>
                <td>${esc(friendlyTime(item.saved_at, "--"))}</td>
                <td><strong>${esc(item.symbol || symbol)}</strong></td>
                <td>${esc(item.price ?? "--")}</td>
                <td class="${changeClass}">${esc(item.change_pct ?? "--")}%</td>
                <td><span class="badge ${signalBadgeClass(item.direction)}">${esc(item.direction || "--")}</span></td>
                <td><span class="badge ${riskBadgeClass(item.risk)}">${esc(item.risk || "--")}</span></td>
                <td>${esc(item.signal || "--")}</td>
                <td>${esc(item.short_momentum_pct ?? "--")}%</td>
                <td>${esc(item.volume_ratio ?? "--")}</td>
                <td><strong>${esc(item.score ?? "--")}</strong></td>
            </tr>
        `;
    });
}

/* ==========================================================
   加载完整历史数据页面
   ========================================================== */

async function loadHistoryDashboard() {
    await Promise.all([
        loadHistoryBackfillStatus(),
        loadSignalStoreStatus(),
        loadRecentSignalHistory()
    ]);
}

/* ==========================================================
   加载系统总览
   ========================================================== */

async function loadSystemStatus() {
    const [data, market, signal] = await Promise.all([
        fetchJsonSingleFlight("/api/system/status"),
        fetchJsonSingleFlight("/api/market/status"),
        fetchJsonSingleFlight("/api/signals/status")
    ]);

    const stats = data.stats || {};
    const dispatcher = data.dispatcher || {};
    const security = data.security || {};

    if (data.ok === false) {
        setText("pipelineStatus", `流水线状态读取失败：${data.message || "--"}`);
    } else {
        setText(
            "pipelineStatus",
            `${booleanStateLabel(data.pipeline_enabled, "流水线：运行中", "流水线：已暂停")} ｜ 写接口保护：${
                security.admin_token_configured === true ? "已启用" : "尚未配置 ADMIN_TOKEN"
            }`
        );
    }

    const valueMap = {
        uptime: formatUptime(data.uptime_seconds),
        factoryRounds: stats.factory_rounds ?? 0,
        mutatorRounds: stats.mutator_rounds ?? 0,
        scannerRounds: stats.scanner_rounds ?? 0,
        generatedTotal: (stats.factory_generated ?? 0) + (stats.mutator_generated ?? 0),
        enqueuedTotal: stats.dispatcher_enqueued ?? 0,
        successTotal: stats.dispatcher_success ?? 0,
        retryWaiting: dispatcher.retry_waiting_count ?? 0,
        queuePending: dispatcher.pending_count ?? 0,
        queueRetry: dispatcher.retry_waiting_count ?? 0,
        queueSuccess: stats.dispatcher_success ?? 0,
        queueFailed: stats.dispatcher_permanent_failed ?? 0
    };

    Object.entries(valueMap).forEach(([id, value]) => setText(id, value));

    const factoryStatus = document.getElementById("factoryStatus");
    if (factoryStatus) {
        factoryStatus.innerHTML = statusHtml("Alpha 工厂", data.alpha_factory_enabled, "每 180 秒一轮");
    }

    const scannerStatus = document.getElementById("scannerStatus");
    if (scannerStatus) {
        scannerStatus.innerHTML = statusHtml("候选扫描器", data.candidate_scanner_enabled, "每 300 秒一轮");
    }

    const mutatorStatus = document.getElementById("mutatorStatus");
    if (mutatorStatus) {
        mutatorStatus.innerHTML = statusHtml("自动变异器", data.auto_mutator_enabled, "每 180 秒一轮");
    }

    const dispatcherStatus = document.getElementById("dispatcherStatus");
    if (dispatcherStatus) {
        dispatcherStatus.innerHTML = dispatcherStatusHtml(dispatcher);
    }

    const marketStatus = market.status || {};
    const marketStatusTop = document.getElementById("marketStatusTop");
    if (marketStatusTop) {
        marketStatusTop.innerHTML = statusHtml(
            "Alpaca 行情",
            marketStatus.authenticated,
            realtimeControlLabel(marketStatus.realtime_control)
        );
    }

    const signalStatus = signal.status || {};
    const signalStatusTop = document.getElementById("signalStatusTop");
    if (signalStatusTop) {
        signalStatusTop.innerHTML = statusHtml("市场信号引擎", signalStatus.started, "每 15 秒刷新");
    }

    const moduleStatsTable = document.getElementById("moduleStatsTable");
    if (moduleStatsTable) {
        moduleStatsTable.innerHTML = `
            <tr>
                <td>Alpha 工厂</td>
                <td>${esc(stats.factory_rounds ?? 0)}</td>
                <td>${esc(stats.factory_generated ?? 0)}</td>
                <td>${esc(stats.factory_enqueued ?? 0)}</td>
                <td>${esc(friendlyTime(stats.last_factory_run, "--"))}</td>
            </tr>
            <tr>
                <td>自动变异器</td>
                <td>${esc(stats.mutator_rounds ?? 0)}</td>
                <td>${esc(stats.mutator_generated ?? 0)}</td>
                <td>${esc(stats.mutator_enqueued ?? 0)}</td>
                <td>${esc(friendlyTime(stats.last_mutator_run, "--"))}</td>
            </tr>
            <tr>
                <td>候选扫描器</td>
                <td>${esc(stats.scanner_rounds ?? 0)}</td>
                <td>--</td>
                <td>--</td>
                <td>${esc(friendlyTime(stats.last_scanner_run, "--"))}</td>
            </tr>
        `;
    }

    loadDispatchTable(asArray(dispatcher.results));
    await loadFactoryTable();
}

/* ==========================================================
   加载 simulation 队列
   ========================================================== */

function loadDispatchTable(results) {
    const table = document.getElementById("dispatchTable");
    if (!table) return;

    table.innerHTML = "";

    if (results.length === 0) {
        table.innerHTML = `<tr><td colspan="6">暂无记录</td></tr>`;
        return;
    }

    results.forEach(item => {
        const badge = dispatcherBadge(item);

        table.innerHTML += `
            <tr>
                <td>${esc(item.time || "--")}</td>
                <td>${esc(item.source || "--")}</td>
                <td><span class="badge ${badge.className}">${esc(badge.text)}</span></td>
                <td>${esc(item.attempt ?? 0)}</td>
                <td>${esc(item.message || "--")}</td>
                <td class="expr">${esc(item.expression || "--")}</td>
            </tr>
        `;
    });
}

/* ==========================================================
   加载 Alpha 工厂记录
   ========================================================== */

async function loadFactoryTable() {
    const data = await fetchJsonSingleFlight("/api/alpha-factory/status");
    const table = document.getElementById("factoryTable");
    if (!table) return;

    table.innerHTML = "";

    if (data.ok === false) {
        table.innerHTML = `
            <tr>
                <td colspan="3">读取 Alpha 工厂状态失败：${esc(data.message || "--")}</td>
            </tr>
        `;
        return;
    }

    const results = asArray(data.results);

    if (results.length === 0) {
        table.innerHTML = `<tr><td colspan="3">暂无记录</td></tr>`;
        return;
    }

    results.forEach(item => {
        table.innerHTML += `
            <tr>
                <td>${esc(item.time || "--")}</td>
                <td><span class="badge blue">${esc(item.message || "--")}</span></td>
                <td class="expr">${esc(item.expression || "--")}</td>
            </tr>
        `;
    });
}

/* ==========================================================
   加载候选 Alpha
   ========================================================== */

async function loadCandidates() {
    const data = await fetchJsonSingleFlight("/api/candidate-scanner/status");
    cachedCandidates = asArray(data.candidates);

    setText("candidateCount", `当前候选：${cachedCandidates.length}`);

    const table = document.getElementById("candidateTable");
    if (!table) return;

    table.innerHTML = "";

    if (data.ok === false) {
        table.innerHTML = `
            <tr>
                <td colspan="7">读取候选 Alpha 失败：${esc(data.message || "--")}</td>
            </tr>
        `;
        return;
    }

    if (cachedCandidates.length === 0) {
        table.innerHTML = `<tr><td colspan="7">暂无候选 Alpha</td></tr>`;
        return;
    }

    cachedCandidates.forEach((alpha, index) => {
        const id = alpha.id || "--";

        table.innerHTML += `
            <tr>
                <td><strong>${esc(id)}</strong></td>
                <td>
                    <button class="gray copy-candidate-button" data-candidate-index="${index}">
                        复制 ID
                    </button>
                </td>
                <td>${esc(alpha.sharpe ?? "--")}</td>
                <td>${esc(alpha.fitness ?? "--")}</td>
                <td>${esc(alpha.turnover ?? "--")}</td>
                <td>${esc(alpha.status || "--")}</td>
                <td class="expr">${esc(alpha.expression || "--")}</td>
            </tr>
        `;
    });

    table.querySelectorAll(".copy-candidate-button").forEach(button => {
        button.addEventListener("click", () => {
            const index = Number(button.dataset.candidateIndex);
            const alpha = cachedCandidates[index] || {};
            copyCandidateId(alpha.id || "");
        });
    });
}

/* ==========================================================
   加载 Alpha 变异结果
   ========================================================== */

async function loadMutations() {
    const data = await fetchJsonSingleFlight("/api/alpha/mutation-status");
    const table = document.getElementById("mutationTable");
    if (!table) return;

    table.innerHTML = "";

    if (data.ok === false) {
        table.innerHTML = `
            <tr>
                <td colspan="6">读取变异结果失败：${esc(data.message || "--")}</td>
            </tr>
        `;
        return;
    }

    const mutations = asArray(data.latest_mutations);

    if (mutations.length === 0) {
        table.innerHTML = `<tr><td colspan="6">暂无变异结果</td></tr>`;
        return;
    }

    mutations.forEach((item, index) => {
        const recommendation = item.recommendation || "--";
        let badgeClass = "red";

        if (recommendation === "建议模拟" || recommendation === "可提交") {
            badgeClass = "purple";
        } else if (recommendation === "观察") {
            badgeClass = "amber";
        }

        table.innerHTML += `
            <tr>
                <td>${index + 1}</td>
                <td>${esc(item.type || "--")}</td>
                <td>${esc(item.risk || "--")}</td>
                <td>${esc(item.score ?? "--")}</td>
                <td><span class="badge ${badgeClass}">${esc(recommendation)}</span></td>
                <td class="expr">${esc(item.expression || "--")}</td>
            </tr>
        `;
    });
}

/* ==========================================================
   加载 Alpha 分类列表
   ========================================================== */

async function loadAlphas() {
    const data = await fetchJsonSingleFlight("/api/brain/alphas", { timeoutMs: 30000 });
    const summary = document.getElementById("alphaSummary");
    const table = document.getElementById("alphaTable");

    if (!summary || !table) return;

    summary.innerHTML = "";
    table.innerHTML = "";

    if (!data.ok) {
        summary.innerHTML = `<div class="summary-item">读取失败：${esc(data.message || "--")}</div>`;
        table.innerHTML = `<tr><td colspan="7">暂无可展示 Alpha</td></tr>`;
        return;
    }

    Object.keys(data.summary || {}).forEach(key => {
        summary.innerHTML += `
            <div class="summary-item">${esc(key)}：${esc(data.summary[key])}</div>
        `;
    });

    const alphas = asArray(data.alphas);

    if (alphas.length === 0) {
        table.innerHTML = `<tr><td colspan="7">暂无 Alpha</td></tr>`;
        return;
    }

    alphas.forEach(alpha => {
        table.innerHTML += `
            <tr>
                <td>${esc(alpha.id || "--")}</td>
                <td><span class="badge ${categoryClass(alpha.category)}">${esc(alpha.category || "--")}</span></td>
                <td>${esc(alpha.sharpe ?? "--")}</td>
                <td>${esc(alpha.fitness ?? "--")}</td>
                <td>${esc(alpha.turnover ?? "--")}</td>
                <td>${esc(alpha.status || "--")}</td>
                <td>${esc(alpha.reason || "--")}</td>
            </tr>
        `;
    });
}

/* ==========================================================
   加载历史研究指标

   只读取 historical_research.py 提供的只读 API。
   不触发 Alpaca WebSocket，也不主动执行历史补漏。
   ========================================================== */

function historicalTrendBadgeClass(value) {
    if (value === "强势上行") return "green";
    if (value === "温和上行") return "blue";
    if (value === "弱势下行") return "red";
    if (value === "温和下行") return "amber";
    return "purple";
}

function getHistoricalResearchWindowDays() {
    const select = document.getElementById("historicalResearchWindow");
    const value = Number(select ? select.value : 90);
    return [30, 90, 180].includes(value) ? value : 90;
}

async function loadHistoricalResearch() {
    const windowDays = getHistoricalResearchWindowDays();
    const data = await fetchJsonSingleFlight(
        `/api/historical-research/snapshot?window_days=${windowDays}&limit=100`,
        { timeoutMs: 30000 }
    );

    const table = document.getElementById("historicalResearchTable");
    if (!table) return;

    table.innerHTML = "";

    if (data.ok === false) {
        setText("historicalResearchMessage", `状态：读取历史研究指标失败：${data.message || "--"}`);
        setText("historicalResearchCoverageHint", `最近错误：${data.detail || data.message || "--"}`);
        table.innerHTML = `
            <tr>
                <td colspan="10">读取历史研究指标失败：${esc(data.message || "--")}</td>
            </tr>
        `;
        return;
    }

    const summary = data.summary || {};
    const rows = asArray(data.rows);

    setText("historicalResearchMessage", `状态：${data.message || "历史研究指标读取成功"}`);
    setText("historicalResearchWindowDays", `${summary.window_days ?? windowDays} 天`);
    setText("historicalResearchSymbolCount", summary.symbol_count ?? 0);
    setText("historicalResearchCoverage", `${summary.average_coverage_pct ?? 0}%`);
    setText("historicalResearchMinuteRows", summary.total_minute_rows ?? 0);
    setText("historicalResearchPositive", summary.positive_count ?? 0);
    setText("historicalResearchNegative", summary.negative_count ?? 0);
    setText("historicalResearchHighVolatility", summary.high_volatility_count ?? 0);
    setText("historicalResearchLowCoverage", summary.low_coverage_count ?? 0);

    const lowCoverageCount = Number(summary.low_coverage_count ?? 0);
    setText(
        "historicalResearchCoverageHint",
        lowCoverageCount > 0
            ? `提示：当前有 ${lowCoverageCount} 只股票的历史覆盖率低于 70%。后续补齐历史分钟线后，指标会自动改善。`
            : "历史覆盖率正常。"
    );

    if (rows.length === 0) {
        table.innerHTML = `
            <tr>
                <td colspan="10">当前窗口暂无可展示的历史研究指标</td>
            </tr>
        `;
        return;
    }

    rows.forEach(item => {
        const returnClass = Number(item.period_return_pct) >= 0 ? "green-text" : "red-text";
        const coverageClass = Number(item.coverage_pct) >= 70 ? "green-text" : "red-text";

        table.innerHTML += `
            <tr>
                <td><strong>${esc(item.symbol || "--")}</strong></td>
                <td>
                    <span class="badge ${historicalTrendBadgeClass(item.trend)}">
                        ${esc(item.trend || "--")}
                    </span>
                </td>
                <td class="${returnClass}">${esc(item.period_return_pct ?? "--")}%</td>
                <td>${esc(item.max_drawdown_pct ?? "--")}%</td>
                <td>${esc(item.annualized_volatility_pct ?? "--")}%</td>
                <td class="${coverageClass}">${esc(item.coverage_pct ?? "--")}%</td>
                <td>${esc(item.trading_days ?? 0)}</td>
                <td>${esc(item.period_high ?? "--")}</td>
                <td>${esc(item.period_low ?? "--")}</td>
                <td>${esc(item.recent_volume_ratio ?? "--")}</td>
            </tr>
        `;
    });
}



/* ==========================================================
   加载决策中心

   统一主线版本：
   1. 优先读取 decision.mainline_decisions
   2. 将主题强度、事件分、行情确认、行业/ETF轮动、市场风险约束
      统一展示为“综合主线判断”
   3. 保留旧字段回退，避免后端尚未升级时页面空白
   4. 不再把新版主题、事件驱动、观察主线、旧版行业轮动拆成多套结论
   ========================================================== */

function decisionBadgeClass(value) {
    const text = String(value || "");

    if (text === "模拟买入候选") return "green";
    if (text === "提前铺垫") return "blue";
    if (text === "持有观察") return "purple";
    if (text === "减仓观察") return "amber";
    if (text === "暂时回避") return "red";

    if (text.includes("主线确认")) return "green";
    if (text.includes("事件") || text.includes("共振")) return "purple";
    if (text.includes("升温") || text.includes("铺垫")) return "blue";
    if (text.includes("观察") || text.includes("等待")) return "amber";
    if (text.includes("回避") || text.includes("降温") || text.includes("偏弱")) return "red";

    if (text === "重点铺垫") return "green";
    if (text === "继续观察") return "blue";

    return "purple";
}

function decisionConfidenceBadgeClass(value) {
    const text = String(value || "").toLowerCase();

    if (text === "high") return "green";
    if (text === "medium") return "amber";
    if (text === "low") return "red";

    return "blue";
}

function decisionConfidenceText(value) {
    const text = String(value || "").toLowerCase();

    if (text === "high") return "高";
    if (text === "medium") return "中";
    if (text === "low") return "低";

    return "未知";
}

function decisionStockScore(item) {
    return item.stock_score ?? item.composite_score ?? 0;
}

function decisionThemeName(item) {
    return (
        item.theme_name
        || item.major_display_name
        || item.sector_name
        || item.sector_symbol
        || "尚未映射"
    );
}

function decisionSubthemeName(item) {
    return (
        item.subtheme_name
        || item.subtheme_id
        || "--"
    );
}

function decisionActionReason(item) {
    return (
        item.add_condition
        || item.reduce_condition
        || item.exit_condition
        || item.reason
        || "--"
    );
}

function decisionPointText(value) {
    if (value === null || value === undefined || value === "") {
        return "--";
    }

    const number = Number(value);

    if (!Number.isFinite(number)) {
        return String(value);
    }

    return number > 0 ? `+${number}` : String(number);
}

function decisionEventScoreText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "0.0";
    }

    const prefix = number > 0 ? "+" : "";

    return `${prefix}${number.toFixed(1)}`;
}

function decisionScoreText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toFixed(1);
}

function decisionRiskWarnings(report) {
    return asArray(report.risk_warnings);
}

function decisionReviewPlanRows(report) {
    const plan = report.review_plan || {};

    return Object.entries(plan).map(([key, value]) => ({
        key,
        value
    }));
}

function decisionOldFocusThemeRows(report) {
    return asArray(
        report.focus_themes
        || report.themes?.focus_themes
    );
}

function decisionOldWatchThemeRows(report) {
    return asArray(
        report.theme_watchlist
        || report.themes?.watch_themes
    );
}

function decisionOldEventThemeRows(report) {
    return asArray(
        report.event_driven_themes
        || report.themes?.event_driven_themes
    );
}

function decisionMainlineRows(report) {
    const directRows = asArray(
        report.mainline_decisions
        || report.themes?.mainline_decisions
    );

    if (directRows.length) {
        return directRows;
    }

    const focusThemes = decisionOldFocusThemeRows(report);
    const eventThemes = decisionOldEventThemeRows(report);
    const watchThemes = decisionOldWatchThemeRows(report);
    const focusSectors = asArray(report.focus_sectors);

    const combined = [
        ...focusThemes.map(item => ({
            ...item,
            source: "theme_strength_fallback",
            final_score: item.priority_score ?? item.mainline_score ?? item.today_score ?? 0,
            stage: item.decision || "主线确认",
            action: item.decision || "观察",
            name: item.major_display_name || item.name || "--"
        })),

        ...eventThemes.map(item => ({
            ...item,
            source: "event_theme_fallback",
            final_score: item.priority_score ?? item.mainline_score ?? item.today_score ?? 0,
            stage: item.decision || "事件驱动升温",
            action: item.decision || "观察",
            name: item.major_display_name || item.name || "--"
        })),

        ...watchThemes.map(item => ({
            ...item,
            source: "watch_theme_fallback",
            final_score: item.priority_score ?? item.mainline_score ?? item.today_score ?? 0,
            stage: item.decision || "观察",
            action: item.decision || "继续观察",
            name: item.major_display_name || item.name || "--"
        })),

        ...focusSectors.map(item => ({
            ...item,
            source: "sector_rotation_fallback",
            final_score: item.composite_score ?? item.score ?? 0,
            stage: item.signal || "行业轮动观察",
            action: "作为行业确认参考",
            name: item.name || item.symbol || "--",
            sector_confirmation: {
                matched: true,
                name: item.name || "--",
                symbol: item.symbol || "--",
                confirmation_score: item.composite_score ?? item.score ?? 0,
                signal: item.signal || "--",
                return_pct: item.period_return_pct ?? item.return_pct ?? 0,
                volume_ratio: item.recent_volume_ratio ?? item.volume_ratio ?? 0
            }
        }))
    ];

    const seen = new Set();

    return combined.filter(item => {
        const key = item.major_theme_id || item.name || item.symbol;

        if (seen.has(key)) {
            return false;
        }

        seen.add(key);

        return true;
    }).sort((left, right) => {
        return Number(right.final_score || 0) - Number(left.final_score || 0);
    });
}

function decisionMainlineFocusRows(report) {
    return decisionMainlineRows(report)
        .filter(item => Number(item.final_score || 0) >= 72);
}

function decisionMainlineWatchRows(report) {
    return decisionMainlineRows(report)
        .filter(item => {
            const score = Number(item.final_score || 0);
            return score >= 55 && score < 72;
        });
}

function decisionSectorConfirmationText(item) {
    const sector = item.sector_confirmation || {};

    if (!sector || sector.matched !== true) {
        return "行业/ETF确认不足";
    }

    const symbol = sector.symbol && sector.symbol !== "--"
        ? `（${sector.symbol}）`
        : "";

    return `${sector.name || "--"}${symbol}｜确认分 ${decisionScoreText(sector.confirmation_score)}`;
}

function decisionMainlineReason(item) {
    return (
        item.reason
        || item.confidence_message
        || item.main_reason
        || "暂无原因说明"
    );
}

function decisionMainlineSourceText(item) {
    const source = String(item.source || "");

    if (source.includes("sector_rotation_only")) {
        return "行业轮动";
    }

    if (source.includes("fallback")) {
        return "兼容回退";
    }

    return "综合";
}

function renderDecisionMainlineRows(report) {
    const table = document.getElementById("decisionFocusThemeTable");

    if (!table) {
        renderDecisionMainlineFallbackToSectorTable(report);
        return;
    }

    const rows = decisionMainlineRows(report);

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="7">
                    当前暂无综合主线判断。等待主题评分、事件分、行业轮动和行情确认继续积累。
                </td>
            </tr>
        `;
        return;
    }

    rows.forEach(item => {
        const stage = item.stage || item.decision_label || item.decision || "--";
        const action = item.action || stage || "--";
        const finalScore = item.final_score ?? item.priority_score ?? item.mainline_score ?? 0;

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(item.name || item.major_display_name || "--")}</strong>
                    <div class="muted-text">
                        ${esc(decisionMainlineSourceText(item))}
                    </div>
                </td>

                <td>
                    <span class="badge ${decisionBadgeClass(stage)}">
                        ${esc(stage)}
                    </span>
                    <div class="muted-text">
                        ${esc(action)}
                    </div>
                </td>

                <td>
                    <strong>${esc(decisionPointText(item.today_points))}</strong>
                    <div class="muted-text">
                        综合 ${esc(decisionScoreText(finalScore))}
                    </div>
                </td>

                <td>
                    ${esc(decisionPointText(item.seven_day_points))}
                    <div class="muted-text">
                        主题 ${esc(decisionScoreText(item.theme_score))}
                    </div>
                </td>

                <td class="${themeEventScoreClass(item.event_score_total)}">
                    ${esc(decisionEventScoreText(item.event_score_total))}
                    ｜ ${esc(item.event_count ?? 0)} 条
                    <div class="muted-text">
                        事件确认 ${esc(decisionScoreText(item.event_confirmation_score))}
                    </div>
                </td>

                <td>
                    <span class="badge ${decisionConfidenceBadgeClass(item.confidence_level)}">
                        ${esc(decisionConfidenceText(item.confidence_level))}
                    </span>
                    <div class="muted-text">
                        行业确认 ${esc(decisionScoreText(item.sector_confirmation_score))}
                    </div>
                </td>

                <td>
                    <div>
                        ${esc(decisionMainlineReason(item))}
                    </div>
                    <div class="muted-text">
                        ${esc(decisionSectorConfirmationText(item))}
                        ｜ 风险调整 ${esc(decisionScoreText(item.risk_adjustment))}
                    </div>
                </td>
            </tr>
        `;
    });
}

function renderDecisionMainlineMergedNotice(tableId, title) {
    const table = document.getElementById(tableId);

    if (!table) {
        return;
    }

    table.innerHTML = `
        <tr>
            <td colspan="7">
                ${esc(title)} 已合并进上方“综合主线判断”。当前页面不再单独拆分新版主题、事件驱动、观察主线或旧版行业轮动。
            </td>
        </tr>
    `;
}

function renderDecisionMainlineFallbackToSectorTable(report) {
    const table = document.getElementById("decisionSectorTable");

    if (!table) {
        return;
    }

    const rows = decisionMainlineRows(report);

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="6">
                    当前暂无综合主线判断。
                </td>
            </tr>
        `;

        return;
    }

    rows.forEach(item => {
        const stage = item.stage || item.decision_label || item.decision || "--";

        table.innerHTML += `
            <tr>
                <td><strong>${esc(item.name || "--")}</strong></td>
                <td>${esc(decisionMainlineSourceText(item))}</td>
                <td>
                    <span class="badge ${decisionBadgeClass(stage)}">
                        ${esc(stage)}
                    </span>
                    ｜ ${esc(decisionScoreText(item.final_score))}
                </td>
                <td>
                    今日 ${esc(decisionPointText(item.today_points))}
                    ｜ 7天 ${esc(decisionPointText(item.seven_day_points))}
                </td>
                <td class="${themeEventScoreClass(item.event_score_total)}">
                    ${esc(decisionEventScoreText(item.event_score_total))}
                    ｜ 行业 ${esc(decisionScoreText(item.sector_confirmation_score))}
                </td>
                <td>${esc(decisionMainlineReason(item))}</td>
            </tr>
        `;
    });
}

function renderDecisionMergedAuxiliaryTables() {
    renderDecisionMainlineMergedNotice(
        "decisionEventThemeTable",
        "事件驱动方向"
    );

    renderDecisionMainlineMergedNotice(
        "decisionWatchThemeTable",
        "观察主线"
    );

    const sectorTable = document.getElementById("decisionSectorTable");

    if (sectorTable) {
        sectorTable.innerHTML = `
            <tr>
                <td colspan="6">
                    旧版行业轮动已经作为“行业/ETF确认分”并入综合主线判断，不再作为单独最终结论。
                </td>
            </tr>
        `;
    }
}

function renderDecisionStockRows(
    tableId,
    rows,
    emptyText,
    includeWeight
) {
    const table = document.getElementById(tableId);
    if (!table) return;

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="${includeWeight ? 8 : 7}">
                    ${esc(emptyText)}
                </td>
            </tr>
        `;
        return;
    }

    rows.forEach(item => {
        table.innerHTML += `
            <tr>
                <td><strong>${esc(item.symbol || "--")}</strong></td>
                <td>
                    <span class="badge ${decisionBadgeClass(item.action)}">
                        ${esc(item.action || "--")}
                    </span>
                </td>
                <td>${esc(decisionStockScore(item))}</td>
                <td>${esc(item.alpha_score ?? item.internal_alpha_score ?? "--")}</td>
                <td>${esc(decisionThemeName(item))}</td>
                <td>${esc(decisionSubthemeName(item))}</td>
                <td>${esc(decisionPointText(item.theme_today_points ?? 0))}</td>
                ${
                    includeWeight
                        ? `<td>${esc(item.suggested_simulated_weight_pct ?? 0)}%</td>`
                        : ""
                }
            </tr>
            <tr>
                <td colspan="${includeWeight ? 8 : 7}" class="expr">
                    ${esc(decisionActionReason(item))}
                </td>
            </tr>
        `;
    });
}

function renderDecisionReviewPlan(report) {
    const target = document.getElementById("decisionReviewPlan");

    if (!target) {
        return;
    }

    const rows = decisionReviewPlanRows(report);

    target.innerHTML = "";

    if (!rows.length) {
        target.innerHTML = `
            <li>
                暂无复盘计划。
            </li>
        `;
        return;
    }

    rows.forEach(item => {
        target.innerHTML += `
            <li>
                <strong>${esc(item.key)}</strong>：${esc(item.value)}
            </li>
        `;
    });
}

function renderDecisionWarnings(report) {
    const warningsList = document.getElementById("decisionRiskWarnings");

    if (!warningsList) {
        return;
    }

    const warnings = decisionRiskWarnings(report);

    warningsList.innerHTML = "";

    if (!warnings.length) {
        warningsList.innerHTML = `
            <li>
                当前暂无额外风险提示。
            </li>
        `;
        return;
    }

    warnings.forEach(item => {
        warningsList.innerHTML += `
            <li>
                ${esc(item)}
            </li>
        `;
    });
}

function decisionMainlineSummaryText(report) {
    const rows = decisionMainlineRows(report);
    const focus = decisionMainlineFocusRows(report);
    const watch = decisionMainlineWatchRows(report);

    if (!rows.length) {
        return "综合主线 0 个 ｜ 等待数据确认";
    }

    const topNames = rows
        .slice(0, 3)
        .map(item => `${item.name || "--"} ${decisionScoreText(item.final_score)}`)
        .join(" ｜ ");

    return `综合主线 ${focus.length} 个 ｜ 观察 ${watch.length} 个 ｜ Top：${topNames}`;
}

async function refreshDecisionCenterNow() {
    await runAdminAction("/api/decision/refresh", async () => {
        const data = await fetchAdminJson(
            "/api/decision/refresh",
            {
                method: "POST",
                timeoutMs: 90000
            }
        );

        alert(data.message || "每日研究模拟决策单刷新请求已完成");

        await Promise.all([
            loadDecisionCenter(),
            loadRealtimeDecisions(),
            loadSimulatedPortfolio(),
            loadSystemStatus()
        ]);

        return data;
    });
}

function bindDecisionCenterButtons() {
    const bindings = [
        ["decisionRefreshButton", refreshDecisionCenterNow],
        ["dailyDecisionRefreshButton", refreshDecisionCenterNow],
        ["decisionCenterRefreshButton", refreshDecisionCenterNow]
    ];

    bindings.forEach(([id, handler]) => {
        const button = document.getElementById(id);

        if (!button) {
            return;
        }

        if (button.dataset.decisionBound === "true") {
            return;
        }

        button.addEventListener("click", handler);
        button.dataset.decisionBound = "true";
    });
}

async function loadDecisionCenter() {
    const data = await fetchJsonSingleFlight(
        "/api/decision/daily?window_days=30&limit=100",
        {
            timeoutMs: 90000
        }
    );

    const mainlineTable = (
        document.getElementById("decisionFocusThemeTable")
        || document.getElementById("decisionSectorTable")
    );

    const warningsList = document.getElementById("decisionRiskWarnings");

    if (!mainlineTable || !warningsList) {
        return;
    }

    mainlineTable.innerHTML = "";
    warningsList.innerHTML = "";

    const report = data.decision || data;

    if (data.ok === false || !report || report.ok === false) {
        const message = data.message || report?.message || "--";

        setText(
            "decisionCenterMessage",
            `状态：读取决策中心失败：${message}`
        );

        setText(
            "decisionCenterSummary",
            `最近错误：${data.detail || report?.detail || message}`
        );

        mainlineTable.innerHTML = `
            <tr>
                <td colspan="7">
                    读取决策中心失败：${esc(message)}
                </td>
            </tr>
        `;

        warningsList.innerHTML = `
            <li>
                ${esc(message)}
            </li>
        `;

        return;
    }

    const market = report.market || {};
    const actions = report.actions || {};

    const buyCandidates = asArray(actions.buy_candidates);
    const prepareCandidates = asArray(actions.prepare_candidates);
    const reduceCandidates = asArray(actions.reduce_candidates);

    const positiveRows = [
        ...buyCandidates,
        ...prepareCandidates
    ];

    const mainlineRows = decisionMainlineRows(report);
    const focusMainlines = decisionMainlineFocusRows(report);

    setText(
        "decisionCenterMessage",
        `状态：${report.message || data.message || "每日研究模拟决策单已生成"}`
        + ` ｜ 来源：${data.from_cache ? "缓存" : "实时生成"}`
        + ` ｜ 版本：${report.module_version || "--"}`
    );

    setText(
        "decisionGeneratedAt",
        `最近生成时间：${friendlyTime(report.generated_at, "--")}`
    );

    setText(
        "decisionMarketRegime",
        market.regime || "--"
    );

    setText(
        "decisionRiskBudget",
        market.risk_budget || "--"
    );

    setText(
        "decisionExposurePct",
        `${market.suggested_equity_exposure_pct ?? "--"}%`
    );

    setText(
        "decisionFocusSectorCount",
        focusMainlines.length || mainlineRows.length
    );

    setText(
        "decisionCenterSummary",
        report.daily_brief
        || asArray(report.summary_lines).join(" ")
        || "暂无摘要。"
    );

    setText(
        "decisionThemeSummary",
        decisionMainlineSummaryText(report)
    );

    renderDecisionMainlineRows(report);
    renderDecisionMergedAuxiliaryTables();

    renderDecisionStockRows(
        "decisionPositiveTable",
        positiveRows,
        "当前暂无提前铺垫或模拟买入候选",
        true
    );

    renderDecisionStockRows(
        "decisionReduceTable",
        reduceCandidates,
        "当前暂无降低优先级标的",
        false
    );

    renderDecisionWarnings(report);
    renderDecisionReviewPlan(report);
}



/* ==========================================================
   加载盘中实时决策叠加层

   串联：
   日级研究模拟决策单 → 实时市场信号 → 动态模拟仓位调整
   ========================================================== */

function realtimeDecisionBadgeClass(value) {
    const text = String(value || "");

    if (text.includes("盘中增强")) return "green";
    if (text.includes("盘中降级")) return "red";
    if (text.includes("等待实时行情刷新")) return "amber";

    return "blue";
}

function realtimeDecisionWeightText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return `${(number * 100).toFixed(2)}%`;
}

function realtimeDecisionAdjustmentText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    const prefix = number > 0 ? "+" : "";

    return `${prefix}${(number * 100).toFixed(2)}%`;
}

function realtimeDecisionAgeText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return `${number.toFixed(1)} 秒`;
}

async function loadRealtimeDecisions() {
    const [latestData, statusData] = await Promise.all([
        fetchJsonSingleFlight(
            "/api/realtime-decisions/latest",
            {
                timeoutMs: 30000
            }
        ),

        fetchJsonSingleFlight(
            "/api/realtime-decisions/status",
            {
                timeoutMs: 30000
            }
        )
    ]);

    const table = document.getElementById("realtimeDecisionTable");

    if (!table) {
        return;
    }

    table.innerHTML = "";

    const status = statusData.status || {};
    const summary = latestData.summary || {};
    const rows = asArray(latestData.items);

    const latestFailed = latestData.ok === false;
    const statusFailed = statusData.ok === false;

    setText(
        "realtimeDecisionRunning",
        booleanStateLabel(
            status.running,
            "运行中",
            "已暂停"
        )
    );

    setText(
        "realtimeDecisionSymbolCount",
        summary.symbol_count ?? status.latest_symbol_count ?? 0
    );

    setText(
        "realtimeDecisionEnhancedCount",
        summary.enhanced_count ?? 0
    );

    setText(
        "realtimeDecisionDowngradedCount",
        summary.downgraded_count ?? 0
    );

    setText(
        "realtimeDecisionStaleCount",
        summary.stale_count ?? 0
    );

    setText(
        "realtimeDecisionWeightTotal",
        realtimeDecisionWeightText(
            summary.adjusted_simulated_weight_total ?? 0
        )
    );

    setText(
        "realtimeDecisionRunCount",
        status.run_count ?? 0
    );

    setText(
        "realtimeDecisionDuration",
        status.last_duration_ms === null
        || status.last_duration_ms === undefined
            ? "--"
            : `${status.last_duration_ms} ms`
    );

    setText(
        "realtimeDecisionGeneratedAt",
        `最近生成时间：${friendlyTime(
            latestData.generated_at,
            "尚未生成"
        )}`
    );

    setText(
        "realtimeDecisionMessage",
        `状态：${
            latestFailed
                ? `读取失败：${latestData.message || "--"}`
                : (
                    status.running === true
                        ? "盘中实时决策叠加层运行中"
                        : "盘中实时决策叠加层已暂停"
                )
        }`
    );

    setText(
        "realtimeDecisionStatusDetail",
        `状态：版本 ${latestData.module_version || status.module_version || "--"}`
        + ` ｜ 信号来源 ${latestData.sources?.market_signal?.mode || "--"}`
        + ` ｜ 最近成功 ${friendlyTime(status.last_success_at, "尚未成功执行")}`
    );

    setText(
        "realtimeDecisionError",
        `最近错误：${friendlyError(
            status.last_error,
            latestFailed ? latestData.detail || latestData.message : null,
            statusFailed ? statusData.detail || statusData.message : null
        )}`
    );

    if (latestFailed) {
        table.innerHTML = `
            <tr>
                <td colspan="13">
                    读取盘中决策失败：${esc(latestData.message || "--")}
                </td>
            </tr>
        `;

        return;
    }

    if (rows.length === 0) {
        table.innerHTML = `
            <tr>
                <td colspan="13">
                    暂无盘中决策。等待日级决策单和实时市场信号初始化。
                </td>
            </tr>
        `;

        return;
    }

    rows.forEach(item => {
        const changeValue = Number(item.change_pct ?? 0);
        const changeClass = changeValue >= 0
            ? "green-text"
            : "red-text";

        const adjustmentValue = Number(
            item.position_adjustment_pct ?? 0
        );

        const adjustmentClass = adjustmentValue > 0
            ? "green-text"
            : (
                adjustmentValue < 0
                    ? "red-text"
                    : ""
            );

        table.innerHTML += `
            <tr>
                <td>
                    <strong>
                        ${esc(item.symbol || "--")}
                    </strong>
                </td>

                <td>
                    <span class="badge ${decisionBadgeClass(item.daily_action)}">
                        ${esc(item.daily_action || "--")}
                    </span>
                </td>

                <td>
                    <span class="badge ${realtimeDecisionBadgeClass(item.realtime_action)}">
                        ${esc(item.realtime_action || "--")}
                    </span>
                </td>

                <td>${esc(item.daily_score ?? "--")}</td>

                <td>${esc(item.realtime_signal_score ?? "--")}</td>

                <td>
                    <strong>
                        ${esc(item.blended_score ?? "--")}
                    </strong>
                </td>

                <td>
                    ${esc(
                        realtimeDecisionWeightText(
                            item.base_simulated_weight
                        )
                    )}
                </td>

                <td class="${adjustmentClass}">
                    ${esc(
                        realtimeDecisionAdjustmentText(
                            item.position_adjustment_pct
                        )
                    )}
                </td>

                <td>
                    <strong>
                        ${esc(
                            realtimeDecisionWeightText(
                                item.adjusted_simulated_weight
                            )
                        )}
                    </strong>
                </td>

                <td>${esc(item.price ?? "--")}</td>

                <td class="${changeClass}">
                    ${esc(item.change_pct ?? "--")}%
                </td>

                <td>
                    <span class="badge ${riskBadgeClass(item.risk_label)}">
                        ${esc(item.risk_label || "--")}
                    </span>
                </td>

                <td>
                    ${esc(
                        realtimeDecisionAgeText(
                            item.data_age_seconds
                        )
                    )}
                </td>
            </tr>
        `;
    });
}


/* ==========================================================
   加载模拟持仓账本

   只展示研究模拟结果。
   后端明确禁止真实交易。
   ========================================================== */

function simulatedPortfolioMoneyText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toLocaleString("zh-CN", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2
    });
}

function simulatedPortfolioRatioText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return `${(number * 100).toFixed(2)}%`;
}

function simulatedPortfolioReportedPercentText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return `${number.toFixed(2)}%`;
}

function simulatedPortfolioAgeText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return `${number.toFixed(1)} 秒`;
}

function simulatedPortfolioPositionRows(portfolio) {
    const positions = portfolio?.positions;

    if (Array.isArray(positions)) {
        return positions;
    }

    if (
        positions
        &&
        typeof positions === "object"
    ) {
        return Object.entries(positions).map(([symbol, item]) => ({
            symbol,
            ...(item || {})
        }));
    }

    return [];
}

function simulatedPortfolioTradeRows(rebalance) {
    return asArray(rebalance?.trades);
}

function simulatedPortfolioSideText(value) {
    const side = String(value || "").toUpperCase();

    if (side === "BUY") {
        return "模拟买入";
    }

    if (side === "SELL") {
        return "模拟卖出";
    }

    return value || "--";
}

function simulatedPortfolioSideBadgeClass(value) {
    const side = String(value || "").toUpperCase();

    if (side === "BUY") {
        return "green";
    }

    if (side === "SELL") {
        return "red";
    }

    return "blue";
}

async function loadSimulatedPortfolio() {
    const [
        statusData,
        currentData,
        rebalanceData
    ] = await Promise.all([
        fetchJsonSingleFlight(
            "/api/simulated-portfolio/status",
            {
                timeoutMs: 30000
            }
        ),

        fetchJsonSingleFlight(
            "/api/simulated-portfolio/current",
            {
                timeoutMs: 30000
            }
        ),

        fetchJsonSingleFlight(
            "/api/simulated-portfolio/latest-rebalance",
            {
                timeoutMs: 30000
            }
        )
    ]);

    const positionTable = document.getElementById(
        "simulatedPortfolioPositionTable"
    );

    const tradeTable = document.getElementById(
        "simulatedPortfolioTradeTable"
    );

    if (
        !positionTable
        ||
        !tradeTable
    ) {
        return;
    }

    const status = statusData.status || {};
    const portfolio = currentData.portfolio || {};
    const rebalance = rebalanceData.rebalance || {};

    const statusFailed = statusData.ok === false;
    const currentFailed = currentData.ok === false;
    const rebalanceFailed = rebalanceData.ok === false;

    const frozen = (
        portfolio.frozen_due_to_stale_overlay === true
        ||
        status.frozen_due_to_stale_overlay === true
        ||
        rebalance.frozen_due_to_stale_overlay === true
    );

    const freezeReason = (
        portfolio.last_freeze_reason
        ||
        status.last_freeze_reason
        ||
        rebalance.freeze_reason
        ||
        "盘中决策文件已过期，模拟调仓已暂停"
    );

    setText(
        "simulatedPortfolioTotalEquity",
        simulatedPortfolioMoneyText(
            portfolio.total_equity
        )
    );

    setText(
        "simulatedPortfolioCash",
        simulatedPortfolioMoneyText(
            portfolio.cash
        )
    );

    setText(
        "simulatedPortfolioInvestedValue",
        simulatedPortfolioMoneyText(
            portfolio.invested_value
        )
    );

    setText(
        "simulatedPortfolioExposure",
        simulatedPortfolioRatioText(
            portfolio.gross_exposure_pct
        )
    );

    setText(
        "simulatedPortfolioReturn",
        simulatedPortfolioReportedPercentText(
            portfolio.cumulative_return_pct
        )
    );

    setText(
        "simulatedPortfolioDrawdown",
        simulatedPortfolioReportedPercentText(
            portfolio.max_drawdown_pct
        )
    );

    setText(
        "simulatedPortfolioPositionCount",
        portfolio.position_count ?? 0
    );

    setText(
        "simulatedPortfolioTradeCount",
        portfolio.trade_count ?? 0
    );

    setText(
        "simulatedPortfolioUpdatedAt",
        `最近刷新时间：${friendlyTime(
            portfolio.updated_at || status.last_success_at,
            "尚未刷新"
        )}`
    );

    setText(
        "simulatedPortfolioWorkerState",
        `后台状态：${booleanStateLabel(
            status.running,
            "运行中",
            "已暂停"
        )}`
    );

    setText(
        "simulatedPortfolioFrozenState",
        `冻结状态：${
            frozen
                ? `已冻结｜${freezeReason}`
                : "正常，可根据新鲜盘中决策执行模拟调仓"
        }`
    );

    setText(
        "simulatedPortfolioOverlayAge",
        `盘中决策年龄：${simulatedPortfolioAgeText(
            portfolio.overlay_age_seconds
            ??
            status.last_overlay_age_seconds
            ??
            rebalance.overlay?.age_seconds
        )}`
    );

    setText(
        "simulatedPortfolioMessage",
        `状态：${
            currentFailed
                ? `读取失败：${currentData.message || "--"}`
                : (
                    portfolio.last_message
                    ||
                    "模拟持仓账本等待首次刷新"
                )
        }`
    );

    setText(
        "simulatedPortfolioLastError",
        `最近错误：${friendlyError(
            status.last_error,
            statusFailed ? statusData.detail || statusData.message : null,
            currentFailed ? currentData.detail || currentData.message : null,
            rebalanceFailed ? rebalanceData.detail || rebalanceData.message : null
        )}`
    );

    positionTable.innerHTML = "";
    tradeTable.innerHTML = "";

    if (currentFailed) {
        positionTable.innerHTML = `
            <tr>
                <td colspan="9">
                    读取模拟持仓失败：${esc(currentData.message || "--")}
                </td>
            </tr>
        `;
    } else {
        const positions = simulatedPortfolioPositionRows(
            portfolio
        );

        if (positions.length === 0) {
            positionTable.innerHTML = `
                <tr>
                    <td colspan="9">
                        当前暂无模拟持仓
                    </td>
                </tr>
            `;
        }

        positions.forEach(item => {
            const pnlValue = Number(
                item.unrealized_pnl ?? 0
            );

            const pnlClass = pnlValue >= 0
                ? "green-text"
                : "red-text";

            positionTable.innerHTML += `
                <tr>
                    <td><strong>${esc(item.symbol || "--")}</strong></td>
                    <td>${esc(item.quantity ?? "--")}</td>
                    <td>${esc(simulatedPortfolioMoneyText(item.average_cost))}</td>
                    <td>${esc(simulatedPortfolioMoneyText(item.market_price))}</td>
                    <td>${esc(simulatedPortfolioMoneyText(item.market_value))}</td>
                    <td>${esc(simulatedPortfolioRatioText(item.actual_weight))}</td>
                    <td>${esc(simulatedPortfolioRatioText(item.target_weight))}</td>
                    <td class="${pnlClass}">${esc(simulatedPortfolioMoneyText(item.unrealized_pnl))}</td>
                    <td>${esc(item.last_action || "--")}</td>
                </tr>
            `;
        });
    }

    if (rebalanceFailed) {
        tradeTable.innerHTML = `
            <tr>
                <td colspan="7">
                    读取最近模拟调仓失败：${esc(rebalanceData.message || "--")}
                </td>
            </tr>
        `;

        return;
    }

    const trades = simulatedPortfolioTradeRows(
        rebalance
    );

    if (trades.length === 0) {
        tradeTable.innerHTML = `
            <tr>
                <td colspan="7">
                    ${
                        frozen
                            ? "本轮已冻结调仓，没有新增模拟成交"
                            : "本轮暂无模拟成交"
                    }
                </td>
            </tr>
        `;

        return;
    }

    trades.forEach(item => {
        tradeTable.innerHTML += `
            <tr>
                <td><strong>${esc(item.symbol || "--")}</strong></td>
                <td>
                    <span class="badge ${simulatedPortfolioSideBadgeClass(item.side)}">
                        ${esc(simulatedPortfolioSideText(item.side))}
                    </span>
                </td>
                <td>${esc(item.quantity ?? "--")}</td>
                <td>${esc(simulatedPortfolioMoneyText(item.price))}</td>
                <td>${esc(simulatedPortfolioMoneyText(item.notional))}</td>
                <td>${esc(simulatedPortfolioRatioText(item.target_weight))}</td>
                <td>${item.real_order_sent === true ? "是" : "否（研究模拟）"}</td>
            </tr>
        `;
    });
}



/* ==========================================================
   加载 Railway Volume / data 存储管理

   当前阶段：
   1. 只展示存储状态和清理计划
   2. 允许写入 storage_status.json
   3. 允许 dry-run 清理预演
   4. 不开放真实删除，避免误删关键研究数据
   ========================================================== */

function storageBytesText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    if (number >= 1024 * 1024 * 1024) {
        return `${(number / 1024 / 1024 / 1024).toFixed(2)} GB`;
    }

    if (number >= 1024 * 1024) {
        return `${(number / 1024 / 1024).toFixed(2)} MB`;
    }

    if (number >= 1024) {
        return `${(number / 1024).toFixed(2)} KB`;
    }

    return `${number} B`;
}

function storageWarningBadgeClass(value) {
    const level = String(value || "").toLowerCase();

    if (level === "critical") {
        return "red";
    }

    if (level === "warning") {
        return "amber";
    }

    if (level === "normal") {
        return "green";
    }

    return "blue";
}

function storageWarningText(value) {
    const level = String(value || "").toLowerCase();

    if (level === "critical") {
        return "严重";
    }

    if (level === "warning") {
        return "警告";
    }

    if (level === "normal") {
        return "正常";
    }

    return "未知";
}

function storageProtectedText(value) {
    return value === true ? "保护" : "可治理";
}

function storageProtectedBadgeClass(value) {
    return value === true ? "green" : "blue";
}

function storageCandidateTotalBytes(candidates) {
    return asArray(candidates).reduce((total, item) => {
        return total + Number(item.size_bytes || 0);
    }, 0);
}

function renderStorageDirectoryTable(rows) {
    const table = document.getElementById("storageDirectoryTable");

    if (!table) {
        return;
    }

    table.innerHTML = "";

    const cleanRows = asArray(rows);

    if (cleanRows.length === 0) {
        table.innerHTML = `
            <tr>
                <td colspan="5">
                    暂无目录占用数据
                </td>
            </tr>
        `;
        return;
    }

    cleanRows.forEach(item => {
        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(item.path || "--")}</strong>
                </td>
                <td>${esc(storageBytesText(item.size_bytes))}</td>
                <td>${esc(item.file_count ?? 0)}</td>
                <td>${esc(item.directory_count ?? 0)}</td>
                <td>
                    <span class="badge ${storageProtectedBadgeClass(item.protected)}">
                        ${esc(storageProtectedText(item.protected))}
                    </span>
                </td>
            </tr>
        `;
    });
}

function renderStorageCleanupTable(candidates) {
    const table = document.getElementById("storageCleanupTable");

    if (!table) {
        return;
    }

    table.innerHTML = "";

    const cleanCandidates = asArray(candidates);

    if (cleanCandidates.length === 0) {
        table.innerHTML = `
            <tr>
                <td colspan="5">
                    当前暂无清理候选。可能是 data 目录较干净，或文件尚未超过保留期限。
                </td>
            </tr>
        `;
        return;
    }

    cleanCandidates.forEach(item => {
        table.innerHTML += `
            <tr>
                <td class="expr">${esc(item.path || "--")}</td>
                <td>${esc(storageBytesText(item.size_bytes))}</td>
                <td>${esc(item.age_days ?? "--")} 天</td>
                <td>
                    <span class="badge blue">
                        ${esc(item.rule_name || "--")}
                    </span>
                </td>
                <td>${esc(item.reason || "--")}</td>
            </tr>
        `;
    });
}

async function loadStorageStatus() {
    const data = await fetchJsonSingleFlight(
        "/api/storage/status?max_candidates=120",
        {
            timeoutMs: 45000
        }
    );

    if (data.ok === false) {
        setText(
            "storageStatusMessage",
            `状态：读取存储状态失败：${data.message || "--"}`
        );

        setText(
            "storageGeneratedAt",
            `最近扫描时间：--`
        );

        renderStorageDirectoryTable([]);
        renderStorageCleanupTable([]);

        return;
    }

    const candidates = asArray(data.cleanup_candidates);
    const topDirectories = asArray(data.top_directories);
    const protectedPaths = asArray(data.protected_paths);
    const rules = asArray(data.retention_rules);

    const usedPct = data.filesystem_used_pct;

    setText(
        "storageStatusMessage",
        `状态：${data.warning_message || "存储状态读取成功"}`
    );

    setText(
        "storageGeneratedAt",
        `最近扫描时间：${friendlyTime(data.generated_at, "--")}`
    );

    setText(
        "storageDataSize",
        storageBytesText(data.total_size_bytes)
    );

    setText(
        "storageUsedPct",
        usedPct === null || usedPct === undefined
            ? "--"
            : `${usedPct}%`
    );

    setText(
        "storageFreeSize",
        storageBytesText(data.filesystem_free_bytes)
    );

    const warningElement = document.getElementById("storageWarningLevel");
    if (warningElement) {
        warningElement.innerHTML = `
            <span class="badge ${storageWarningBadgeClass(data.warning_level)}">
                ${esc(storageWarningText(data.warning_level))}
            </span>
        `;
    }

    setText(
        "storageCandidateCount",
        candidates.length
    );

    setText(
        "storageCandidateSize",
        storageBytesText(storageCandidateTotalBytes(candidates))
    );

    setText(
        "storageProtectedCount",
        protectedPaths.length
    );

    setText(
        "storageRuleCount",
        rules.length
    );

    renderStorageDirectoryTable(topDirectories);
    renderStorageCleanupTable(candidates);
}

async function writeStorageStatus() {
    await runAdminAction("/api/storage/write-status", async () => {
        const data = await fetchAdminJson(
            "/api/storage/write-status",
            {
                method: "POST",
                timeoutMs: 45000
            }
        );

        alert(data.message || "storage_status.json 写入请求已完成");

        await loadStorageStatus();

        return data;
    });
}

async function dryRunStorageCleanup() {
    await runAdminAction("/api/storage/cleanup-dry-run", async () => {
        const data = await fetchAdminJson(
            "/api/storage/cleanup-dry-run?limit=300",
            {
                method: "POST",
                timeoutMs: 45000
            }
        );

        if (data.ok === false) {
            alert(data.message || "存储清理 dry-run 失败");
            return data;
        }

        const deletedBytes = storageBytesText(data.deleted_bytes || 0);
        const candidateCount = asArray(data.candidates).length;

        alert(
            "清理预演完成，不会真实删除文件。\\n\\n"
            + `候选文件数：${candidateCount}\\n`
            + `预演删除文件数：${data.deleted_files || 0}\\n`
            + `预演可释放：${deletedBytes}`
        );

        renderStorageCleanupTable(asArray(data.candidates));

        setText(
            "storageCandidateCount",
            candidateCount
        );

        setText(
            "storageCandidateSize",
            storageBytesText(storageCandidateTotalBytes(data.candidates))
        );

        return data;
    });
}





/* ==========================================================
   最终事件分展示覆盖层

   目的：
   1. 把后端 theme_strength_engine.py 输出的事件分字段展示到热力图。
   2. 不改变后端接口。
   3. 不删除原有市场主线、覆盖审计、细分板块和股票明细功能。
   4. 若后续需要回退，删除本区块即可。
   ========================================================== */

function themeEventScoreText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "0.0";
    }

    const prefix = number > 0 ? "+" : "";
    return `${prefix}${number.toFixed(1)}`;
}

function themeEventScoreClass(value) {
    const number = Number(value);

    if (number > 0) {
        return "green-text";
    }

    if (number < 0) {
        return "red-text";
    }

    return "";
}

function themeEventCountText(value) {
    const number = Number(value);

    if (!Number.isFinite(number) || number <= 0) {
        return "0 条";
    }

    return `${number} 条`;
}

function themeTopEventTitle(item) {
    if (!item || typeof item !== "object") {
        return "--";
    }

    return (
        item.title
        || item.event_title
        || item.headline
        || item.reason
        || "--"
    );
}

function themeTopEventScore(item) {
    if (!item || typeof item !== "object") {
        return 0;
    }

    return (
        item.current_score
        ?? item.event_score
        ?? item.score
        ?? 0
    );
}

function renderThemeTopEventsHtml(events, limit = 3) {
    const rows = asArray(events).slice(0, limit);

    if (!rows.length) {
        return `<div class="summary-item">暂无事件明细。</div>`;
    }

    return rows.map(item => {
        const score = themeTopEventScore(item);
        const scoreClass = themeEventScoreClass(score);

        return `
            <div class="summary-item">
                <strong class="${scoreClass}">
                    ${esc(themeEventScoreText(score))}
                </strong>
                ｜ ${esc(themeTopEventTitle(item))}
                ｜ ${esc(item.source || "--")}
                ｜ ${esc(friendlyTime(item.published_at || item.created_at, "--"))}
            </div>
        `;
    }).join("");
}

function themeEventSummaryLine(item) {
    const count = Number(item?.event_count ?? 0);
    const score = Number(item?.event_score_total ?? item?.event_score_component ?? 0);
    const positive = Number(item?.positive_event_score ?? 0);
    const negative = Number(item?.negative_event_score ?? 0);

    if (!count || !Number.isFinite(count)) {
        return "事件分：0.0 ｜ 事件：0 条";
    }

    return [
        `事件分：${themeEventScoreText(score)}`,
        `事件：${themeEventCountText(count)}`,
        `利好：${themeEventScoreText(positive)}`,
        `利空：${themeEventScoreText(negative)}`
    ].join(" ｜ ");
}

function renderMajorThemeGrid() {
    const grid = document.getElementById("majorThemeGrid");

    if (!grid) {
        return;
    }

    const rows = getThemeMajorRows();

    grid.innerHTML = "";

    if (!rows.length) {
        grid.innerHTML = `
            <div class="summary-item">
                暂无主题评分数据。等待行情和主题评分初始化。
            </div>
        `;
        return;
    }

    rows.forEach(item => {
        const isSelected = item.major_theme_id === selectedMajorThemeId;
        const heatClass = themeHeatLevelClass(item.heat_level);
        const changePoints = item.score_change_points ?? 0;
        const changeClass = themeChangeClass(changePoints);
        const eventScore = item.event_score_total ?? item.event_score_component ?? 0;
        const eventCount = item.event_count ?? 0;
        const eventClass = themeEventScoreClass(eventScore);

        grid.innerHTML += `
            <button
                class="major-theme-card ${heatClass} ${isSelected ? "selected" : ""}"
                data-major-theme-id="${esc(item.major_theme_id)}"
                type="button"
            >
                <div class="major-theme-name">
                    ${esc(item.major_display_name || item.major_theme_name || item.name || "--")}
                </div>

                <div class="major-theme-score-row">
                    <span>今日</span>
                    <strong>${esc(themePointsText(item.today_points_text ?? item.today_points))}</strong>
                </div>

                <div class="major-theme-score-row">
                    <span>7天</span>
                    <strong>${esc(themePointsText(item.seven_day_points_text ?? item.seven_day_points))}</strong>
                </div>

                <div class="major-theme-score-row">
                    <span>事件</span>
                    <strong class="${eventClass}">
                        ${esc(themeEventScoreText(eventScore))}
                    </strong>
                </div>

                <div class="major-theme-change ${changeClass}">
                    ${esc(themeChangeArrow(changePoints))}
                    ${esc(item.score_change_label || "--")}
                    ｜ 事件 ${esc(themeEventCountText(eventCount))}
                </div>
            </button>
        `;
    });

    grid.querySelectorAll(".major-theme-card").forEach(button => {
        button.addEventListener("click", () => {
            selectMajorTheme(button.dataset.majorThemeId);
        });
    });
}

function renderSelectedMajorTheme() {
    const table = document.getElementById("subthemeScoreTable");
    const reasonBox = document.getElementById("selectedMajorThemeReason");

    if (!table) {
        return;
    }

    table.innerHTML = "";

    const major = findMajorTheme(selectedMajorThemeId);

    if (!major) {
        setText("selectedMajorThemeTitle", "细分板块");
        setText("selectedMajorThemeSummary", "点击上方大方向方格后，查看其下属细分行业 / 产业链环节。");

        if (reasonBox) {
            reasonBox.innerHTML = `
                <div class="summary-item">
                    暂无选中大方向。
                </div>
            `;
        }

        table.innerHTML = `
            <tr>
                <td colspan="6">
                    尚未选择大方向
                </td>
            </tr>
        `;

        renderSelectedSubtheme();
        return;
    }

    setText(
        "selectedMajorThemeTitle",
        `${major.major_display_name || major.major_theme_name || "--"}：细分板块`
    );

    setText(
        "selectedMajorThemeSummary",
        `今日 ${themePointsText(major.today_points_text ?? major.today_points)} ｜ 7天 ${themePointsText(major.seven_day_points_text ?? major.seven_day_points)} ｜ ${major.score_change_label || "--"} ｜ ${themeEventSummaryLine(major)}`
    );

    if (reasonBox) {
        const coverageAudit = findThemeCoverageMajor(major.major_theme_id);
        const eventScore = major.event_score_total ?? major.event_score_component ?? 0;

        reasonBox.innerHTML = `
            <div class="summary-item">
                ${esc(major.main_reason || major.reason || "暂无原因说明")}
            </div>
            <div class="summary-item">
                事件影响：
                <strong class="${themeEventScoreClass(eventScore)}">
                    ${esc(themeEventSummaryLine(major))}
                </strong>
            </div>
            <div class="summary-item">
                覆盖标的：${esc(major.matched_symbol_count ?? 0)} / ${esc(major.total_symbol_count ?? 0)}
                ｜ 强细分：${esc(major.hot_subtheme_count ?? 0)}
                ｜ 细分数量：${esc(major.subtheme_count ?? 0)}
            </div>
            <div class="summary-item">
                覆盖审计：${esc(themeCoverageMajorText(major.major_theme_id))}
            </div>
            <div class="summary-item">
                可信度：<span class="badge ${themeCoverageQualityBadgeClass(coverageAudit?.core_coverage_level)}">${esc(themeCoverageQualityText(coverageAudit?.core_coverage_level))}</span>
                ｜ ${esc(coverageAudit?.core_coverage_message || "等待核心代表股覆盖审计")}
            </div>
            ${renderThemeTopEventsHtml(major.top_events, 3)}
        `;
    }

    const subthemes = asArray(major.subthemes);

    if (!subthemes.length) {
        table.innerHTML = `
            <tr>
                <td colspan="6">
                    当前大方向暂无细分板块数据
                </td>
            </tr>
        `;

        renderSelectedSubtheme();
        return;
    }

    subthemes
        .slice()
        .sort((left, right) => Number(right.today_score || 0) - Number(left.today_score || 0))
        .forEach(item => {
            const selectedClass = item.subtheme_id === selectedSubthemeId ? "selected-row" : "";
            const changePoints = item.score_change_points ?? 0;
            const changeClass = themeChangeClass(changePoints);
            const eventScore = item.event_score_total ?? item.event_score_component ?? 0;
            const topEvent = asArray(item.top_events)[0];
            const eventLine = Number(item.event_count || 0) > 0
                ? `事件 ${themeEventScoreText(eventScore)}｜${themeEventCountText(item.event_count)}｜${themeTopEventTitle(topEvent)}`
                : "事件 0.0｜0 条";

            table.innerHTML += `
                <tr
                    class="subtheme-score-row ${selectedClass}"
                    data-major-theme-id="${esc(major.major_theme_id)}"
                    data-subtheme-id="${esc(item.subtheme_id)}"
                >
                    <td>
                        <strong>${esc(item.subtheme_name || item.name || "--")}</strong>
                    </td>
                    <td>
                        <span class="theme-point-pill ${themeHeatLevelClass(item.heat_level)}">
                            ${esc(themePointsText(item.today_points_text ?? item.today_points))}
                        </span>
                    </td>
                    <td>
                        <span class="theme-point-pill soft">
                            ${esc(themePointsText(item.seven_day_points_text ?? item.seven_day_points))}
                        </span>
                    </td>
                    <td class="${changeClass}">
                        ${esc(themeChangeArrow(changePoints))}
                        ${esc(item.score_change_label || "--")}
                    </td>
                    <td>
                        <div>${esc(item.today_reason || item.reason || "--")}</div>
                        <div class="${themeEventScoreClass(eventScore)}">
                            ${esc(eventLine)}
                        </div>
                    </td>
                    <td class="expr">${esc(item.symbols_text || asArray(item.symbols).join(" / ") || "--")}</td>
                </tr>
            `;
        });

    table.querySelectorAll(".subtheme-score-row").forEach(row => {
        row.addEventListener("click", () => {
            selectSubtheme(row.dataset.majorThemeId, row.dataset.subthemeId);
        });
    });

    renderSelectedSubtheme();
}

function renderSelectedSubtheme() {
    const table = document.getElementById("themeSymbolDetailTable");
    const summary = document.getElementById("selectedSubthemeSummary");

    if (!table) {
        return;
    }

    table.innerHTML = "";

    const subtheme = findSubtheme(selectedMajorThemeId, selectedSubthemeId);

    if (!subtheme) {
        setText(
            "selectedSubthemeMessage",
            "点击细分板块后，查看该板块内的股票评分、涨跌幅、量比、方向和风险。"
        );

        if (summary) {
            summary.innerHTML = `
                <div class="summary-item">
                    暂无选中细分板块。
                </div>
            `;
        }

        table.innerHTML = `
            <tr>
                <td colspan="7">
                    尚未选择细分板块
                </td>
            </tr>
        `;

        return;
    }

    setText(
        "selectedSubthemeMessage",
        `${subtheme.subtheme_name || subtheme.name || "--"} ｜ 今日 ${themePointsText(subtheme.today_points_text ?? subtheme.today_points)} ｜ 7天 ${themePointsText(subtheme.seven_day_points_text ?? subtheme.seven_day_points)} ｜ ${subtheme.score_change_label || "--"} ｜ ${themeEventSummaryLine(subtheme)}`
    );

    if (summary) {
        const eventScore = subtheme.event_score_total ?? subtheme.event_score_component ?? 0;

        summary.innerHTML = `
            <div class="summary-item">
                ${esc(subtheme.today_reason || subtheme.reason || "暂无原因说明")}
            </div>
            <div class="summary-item">
                事件影响：
                <strong class="${themeEventScoreClass(eventScore)}">
                    ${esc(themeEventSummaryLine(subtheme))}
                </strong>
            </div>
            ${renderThemeTopEventsHtml(subtheme.top_events, 5)}
            <div class="summary-item">
                股票池：${esc(subtheme.symbols_text || asArray(subtheme.symbols).join(" / ") || "--")}
            </div>
            <div class="summary-item">
                ETF：${esc(asArray(subtheme.etfs).join(" / ") || "--")}
            </div>
        `;
    }

    const scoredRows = asArray(subtheme.all_scored_symbols);

    if (!scoredRows.length) {
        const symbols = asArray(subtheme.symbols);

        if (!symbols.length) {
            table.innerHTML = `
                <tr>
                    <td colspan="7">
                        当前细分板块暂无股票池
                    </td>
                </tr>
            `;
            return;
        }

        symbols.forEach(symbol => {
            table.innerHTML += `
                <tr>
                    <td><strong>${esc(symbol)}</strong></td>
                    <td>--</td>
                    <td>--</td>
                    <td>--</td>
                    <td>等待行情</td>
                    <td>--</td>
                    <td>--</td>
                </tr>
            `;
        });

        return;
    }

    scoredRows
        .slice()
        .sort((left, right) => Number(right.composite_score || 0) - Number(left.composite_score || 0))
        .forEach(item => {
            const changeValue = Number(item.change_pct ?? 0);
            const changeClass = changeValue >= 0 ? "green-text" : "red-text";

            table.innerHTML += `
                <tr>
                    <td><strong>${esc(item.symbol || "--")}</strong></td>
                    <td><strong>${esc(themeScoreText(item.composite_score))}</strong></td>
                    <td class="${changeClass}">${esc(item.change_pct ?? "--")}%</td>
                    <td>${esc(item.volume_ratio ?? "--")}</td>
                    <td>${esc(item.direction || "--")}</td>
                    <td>
                        <span class="badge ${riskBadgeClass(item.risk)}">
                            ${esc(item.risk || "--")}
                        </span>
                    </td>
                    <td>${esc(item.price ?? "--")}</td>
                </tr>
            `;
        });
}




/* ==========================================================
   页面初始化与自动刷新
   ========================================================== */

async function initializeDashboard() {
    await Promise.all([
        loadBrainStatus(),
        loadRuntime(),
        loadSystemStatus(),
        loadCandidates(),
        loadMutations(),
        loadMarketData(),
        loadThemeGrid(),
        loadSignals(),
        loadHistoryDashboard(),
        loadStorageStatus(),
        loadDecisionCenter(),
        loadRealtimeDecisions(),
        loadSimulatedPortfolio()
    ]);
}

function scheduleSafeInterval(task, intervalMs) {
    setInterval(() => {
        Promise.resolve()
            .then(() => task())
            .catch(error => {
                console.error("Dashboard 自动刷新异常：", error);
            });
    }, intervalMs);
}

window.addEventListener("DOMContentLoaded", () => {
    bindSimulatedPortfolioButtons();
    bindDecisionCenterButtons();

    initializeDashboard().catch(error => {
        console.error("Dashboard 初始化异常：", error);
    });

    scheduleSafeInterval(loadRuntime, 3000);
    scheduleSafeInterval(loadSystemStatus, 5000);
    scheduleSafeInterval(loadMarketData, 5000);
    scheduleSafeInterval(loadThemeGrid, 60000);
    scheduleSafeInterval(loadSignals, 15000);
    scheduleSafeInterval(loadRealtimeDecisions, 15000);
    scheduleSafeInterval(loadSimulatedPortfolio, 15000);
    scheduleSafeInterval(loadCandidates, 15000);
    scheduleSafeInterval(loadMutations, 15000);
    scheduleSafeInterval(loadHistoryBackfillStatus, 15000);
    scheduleSafeInterval(loadSignalStoreStatus, 15000);
    scheduleSafeInterval(loadRecentSignalHistory, 60000);
    scheduleSafeInterval(loadStorageStatus, 120000);
    scheduleSafeInterval(loadDecisionCenter, 60000);
});

/* ==========================================================
   最终事件分展示覆盖层

   目的：
   1. 把后端 theme_strength_engine.py 输出的事件分字段展示到热力图。
   2. 不改变后端接口。
   3. 不删除原有市场主线、覆盖审计、细分板块和股票明细功能。
   4. 本区块必须位于文件末尾，确保覆盖同名渲染函数。
   ========================================================== */

function themeEventScoreText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "0.0";
    }

    const prefix = number > 0 ? "+" : "";
    return `${prefix}${number.toFixed(1)}`;
}

function themeEventScoreClass(value) {
    const number = Number(value);

    if (number > 0) {
        return "green-text";
    }

    if (number < 0) {
        return "red-text";
    }

    return "";
}

function themeEventCountText(value) {
    const number = Number(value);

    if (!Number.isFinite(number) || number <= 0) {
        return "0 条";
    }

    return `${number} 条`;
}

function themeTopEventTitle(item) {
    if (!item || typeof item !== "object") {
        return "--";
    }

    return (
        item.title
        || item.event_title
        || item.headline
        || item.reason
        || "--"
    );
}

function themeTopEventScore(item) {
    if (!item || typeof item !== "object") {
        return 0;
    }

    return (
        item.current_score
        ?? item.event_score
        ?? item.score
        ?? 0
    );
}

function renderThemeTopEventsHtml(events, limit = 3) {
    const rows = asArray(events).slice(0, limit);

    if (!rows.length) {
        return `<div class="summary-item">暂无事件明细。</div>`;
    }

    return rows.map(item => {
        const score = themeTopEventScore(item);
        const scoreClass = themeEventScoreClass(score);

        return `
            <div class="summary-item">
                <strong class="${scoreClass}">
                    ${esc(themeEventScoreText(score))}
                </strong>
                ｜ ${esc(themeTopEventTitle(item))}
                ｜ ${esc(item.source || "--")}
                ｜ ${esc(friendlyTime(item.published_at || item.created_at, "--"))}
            </div>
        `;
    }).join("");
}

function themeEventSummaryLine(item) {
    const count = Number(item?.event_count ?? 0);
    const score = Number(item?.event_score_total ?? item?.event_score_component ?? 0);
    const positive = Number(item?.positive_event_score ?? 0);
    const negative = Number(item?.negative_event_score ?? 0);

    if (!count || !Number.isFinite(count)) {
        return "事件分：0.0 ｜ 事件：0 条";
    }

    return [
        `事件分：${themeEventScoreText(score)}`,
        `事件：${themeEventCountText(count)}`,
        `利好：${themeEventScoreText(positive)}`,
        `利空：${themeEventScoreText(negative)}`
    ].join(" ｜ ");
}

function renderMajorThemeGrid() {
    const grid = document.getElementById("majorThemeGrid");

    if (!grid) {
        return;
    }

    const rows = getThemeMajorRows();

    grid.innerHTML = "";

    if (!rows.length) {
        grid.innerHTML = `
            <div class="summary-item">
                暂无主题评分数据。等待行情和主题评分初始化。
            </div>
        `;
        return;
    }

    rows.forEach(item => {
        const isSelected = item.major_theme_id === selectedMajorThemeId;
        const heatClass = themeHeatLevelClass(item.heat_level);
        const changePoints = item.score_change_points ?? 0;
        const changeClass = themeChangeClass(changePoints);
        const eventScore = item.event_score_total ?? item.event_score_component ?? 0;
        const eventCount = item.event_count ?? 0;
        const eventClass = themeEventScoreClass(eventScore);

        grid.innerHTML += `
            <button
                class="major-theme-card ${heatClass} ${isSelected ? "selected" : ""}"
                data-major-theme-id="${esc(item.major_theme_id)}"
                type="button"
            >
                <div class="major-theme-name">
                    ${esc(item.major_display_name || item.major_theme_name || item.name || "--")}
                </div>

                <div class="major-theme-score-row">
                    <span>今日</span>
                    <strong>${esc(themePointsText(item.today_points_text ?? item.today_points))}</strong>
                </div>

                <div class="major-theme-score-row">
                    <span>7天</span>
                    <strong>${esc(themePointsText(item.seven_day_points_text ?? item.seven_day_points))}</strong>
                </div>

                <div class="major-theme-score-row">
                    <span>事件</span>
                    <strong class="${eventClass}">
                        ${esc(themeEventScoreText(eventScore))}
                    </strong>
                </div>

                <div class="major-theme-change ${changeClass}">
                    ${esc(themeChangeArrow(changePoints))}
                    ${esc(item.score_change_label || "--")}
                    ｜ 事件 ${esc(themeEventCountText(eventCount))}
                </div>
            </button>
        `;
    });

    grid.querySelectorAll(".major-theme-card").forEach(button => {
        button.addEventListener("click", () => {
            selectMajorTheme(button.dataset.majorThemeId);
        });
    });
}

function renderSelectedMajorTheme() {
    const table = document.getElementById("subthemeScoreTable");
    const reasonBox = document.getElementById("selectedMajorThemeReason");

    if (!table) {
        return;
    }

    table.innerHTML = "";

    const major = findMajorTheme(selectedMajorThemeId);

    if (!major) {
        setText("selectedMajorThemeTitle", "细分板块");
        setText("selectedMajorThemeSummary", "点击上方大方向方格后，查看其下属细分行业 / 产业链环节。");

        if (reasonBox) {
            reasonBox.innerHTML = `
                <div class="summary-item">
                    暂无选中大方向。
                </div>
            `;
        }

        table.innerHTML = `
            <tr>
                <td colspan="6">
                    尚未选择大方向
                </td>
            </tr>
        `;

        renderSelectedSubtheme();
        return;
    }

    setText(
        "selectedMajorThemeTitle",
        `${major.major_display_name || major.major_theme_name || "--"}：细分板块`
    );

    setText(
        "selectedMajorThemeSummary",
        `今日 ${themePointsText(major.today_points_text ?? major.today_points)} ｜ 7天 ${themePointsText(major.seven_day_points_text ?? major.seven_day_points)} ｜ ${major.score_change_label || "--"} ｜ ${themeEventSummaryLine(major)}`
    );

    if (reasonBox) {
        const coverageAudit = findThemeCoverageMajor(major.major_theme_id);
        const eventScore = major.event_score_total ?? major.event_score_component ?? 0;

        reasonBox.innerHTML = `
            <div class="summary-item">
                ${esc(major.main_reason || major.reason || "暂无原因说明")}
            </div>
            <div class="summary-item">
                事件影响：
                <strong class="${themeEventScoreClass(eventScore)}">
                    ${esc(themeEventSummaryLine(major))}
                </strong>
            </div>
            <div class="summary-item">
                覆盖标的：${esc(major.matched_symbol_count ?? 0)} / ${esc(major.total_symbol_count ?? 0)}
                ｜ 强细分：${esc(major.hot_subtheme_count ?? 0)}
                ｜ 细分数量：${esc(major.subtheme_count ?? 0)}
            </div>
            <div class="summary-item">
                覆盖审计：${esc(themeCoverageMajorText(major.major_theme_id))}
            </div>
            <div class="summary-item">
                可信度：<span class="badge ${themeCoverageQualityBadgeClass(coverageAudit?.core_coverage_level)}">${esc(themeCoverageQualityText(coverageAudit?.core_coverage_level))}</span>
                ｜ ${esc(coverageAudit?.core_coverage_message || "等待核心代表股覆盖审计")}
            </div>
            ${renderThemeTopEventsHtml(major.top_events, 3)}
        `;
    }

    const subthemes = asArray(major.subthemes);

    if (!subthemes.length) {
        table.innerHTML = `
            <tr>
                <td colspan="6">
                    当前大方向暂无细分板块数据
                </td>
            </tr>
        `;

        renderSelectedSubtheme();
        return;
    }

    subthemes
        .slice()
        .sort((left, right) => Number(right.today_score || 0) - Number(left.today_score || 0))
        .forEach(item => {
            const selectedClass = item.subtheme_id === selectedSubthemeId ? "selected-row" : "";
            const changePoints = item.score_change_points ?? 0;
            const changeClass = themeChangeClass(changePoints);
            const eventScore = item.event_score_total ?? item.event_score_component ?? 0;
            const topEvent = asArray(item.top_events)[0];
            const eventLine = Number(item.event_count || 0) > 0
                ? `事件 ${themeEventScoreText(eventScore)}｜${themeEventCountText(item.event_count)}｜${themeTopEventTitle(topEvent)}`
                : "事件 0.0｜0 条";

            table.innerHTML += `
                <tr
                    class="subtheme-score-row ${selectedClass}"
                    data-major-theme-id="${esc(major.major_theme_id)}"
                    data-subtheme-id="${esc(item.subtheme_id)}"
                >
                    <td>
                        <strong>${esc(item.subtheme_name || item.name || "--")}</strong>
                    </td>
                    <td>
                        <span class="theme-point-pill ${themeHeatLevelClass(item.heat_level)}">
                            ${esc(themePointsText(item.today_points_text ?? item.today_points))}
                        </span>
                    </td>
                    <td>
                        <span class="theme-point-pill soft">
                            ${esc(themePointsText(item.seven_day_points_text ?? item.seven_day_points))}
                        </span>
                    </td>
                    <td class="${changeClass}">
                        ${esc(themeChangeArrow(changePoints))}
                        ${esc(item.score_change_label || "--")}
                    </td>
                    <td>
                        <div>${esc(item.today_reason || item.reason || "--")}</div>
                        <div class="${themeEventScoreClass(eventScore)}">
                            ${esc(eventLine)}
                        </div>
                    </td>
                    <td class="expr">${esc(item.symbols_text || asArray(item.symbols).join(" / ") || "--")}</td>
                </tr>
            `;
        });

    table.querySelectorAll(".subtheme-score-row").forEach(row => {
        row.addEventListener("click", () => {
            selectSubtheme(row.dataset.majorThemeId, row.dataset.subthemeId);
        });
    });

    renderSelectedSubtheme();
}

function renderSelectedSubtheme() {
    const table = document.getElementById("themeSymbolDetailTable");
    const summary = document.getElementById("selectedSubthemeSummary");

    if (!table) {
        return;
    }

    table.innerHTML = "";

    const subtheme = findSubtheme(selectedMajorThemeId, selectedSubthemeId);

    if (!subtheme) {
        setText(
            "selectedSubthemeMessage",
            "点击细分板块后，查看该板块内的股票评分、涨跌幅、量比、方向和风险。"
        );

        if (summary) {
            summary.innerHTML = `
                <div class="summary-item">
                    暂无选中细分板块。
                </div>
            `;
        }

        table.innerHTML = `
            <tr>
                <td colspan="7">
                    尚未选择细分板块
                </td>
            </tr>
        `;

        return;
    }

    setText(
        "selectedSubthemeMessage",
        `${subtheme.subtheme_name || subtheme.name || "--"} ｜ 今日 ${themePointsText(subtheme.today_points_text ?? subtheme.today_points)} ｜ 7天 ${themePointsText(subtheme.seven_day_points_text ?? subtheme.seven_day_points)} ｜ ${subtheme.score_change_label || "--"} ｜ ${themeEventSummaryLine(subtheme)}`
    );

    if (summary) {
        const eventScore = subtheme.event_score_total ?? subtheme.event_score_component ?? 0;

        summary.innerHTML = `
            <div class="summary-item">
                ${esc(subtheme.today_reason || subtheme.reason || "暂无原因说明")}
            </div>
            <div class="summary-item">
                事件影响：
                <strong class="${themeEventScoreClass(eventScore)}">
                    ${esc(themeEventSummaryLine(subtheme))}
                </strong>
            </div>
            ${renderThemeTopEventsHtml(subtheme.top_events, 5)}
            <div class="summary-item">
                股票池：${esc(subtheme.symbols_text || asArray(subtheme.symbols).join(" / ") || "--")}
            </div>
            <div class="summary-item">
                ETF：${esc(asArray(subtheme.etfs).join(" / ") || "--")}
            </div>
        `;
    }

    const scoredRows = asArray(subtheme.all_scored_symbols);

    if (!scoredRows.length) {
        const symbols = asArray(subtheme.symbols);

        if (!symbols.length) {
            table.innerHTML = `
                <tr>
                    <td colspan="7">
                        当前细分板块暂无股票池
                    </td>
                </tr>
            `;
            return;
        }

        symbols.forEach(symbol => {
            table.innerHTML += `
                <tr>
                    <td><strong>${esc(symbol)}</strong></td>
                    <td>--</td>
                    <td>--</td>
                    <td>--</td>
                    <td>等待行情</td>
                    <td>--</td>
                    <td>--</td>
                </tr>
            `;
        });

        return;
    }

    scoredRows
        .slice()
        .sort((left, right) => Number(right.composite_score || 0) - Number(left.composite_score || 0))
        .forEach(item => {
            const changeValue = Number(item.change_pct ?? 0);
            const changeClass = changeValue >= 0 ? "green-text" : "red-text";

            table.innerHTML += `
                <tr>
                    <td><strong>${esc(item.symbol || "--")}</strong></td>
                    <td><strong>${esc(themeScoreText(item.composite_score))}</strong></td>
                    <td class="${changeClass}">${esc(item.change_pct ?? "--")}%</td>
                    <td>${esc(item.volume_ratio ?? "--")}</td>
                    <td>${esc(item.direction || "--")}</td>
                    <td>
                        <span class="badge ${riskBadgeClass(item.risk)}">
                            ${esc(item.risk || "--")}
                        </span>
                    </td>
                    <td>${esc(item.price ?? "--")}</td>
                </tr>
            `;
        });
}

/* ==========================================================
   最终综合主线表格覆盖层

   目的：
   1. 强制把 /api/decision/daily 返回的 mainline_decisions
      渲染进 decisionFocusThemeTable。
   2. 修复“上方摘要已有综合主线，但下方综合主线判断表为空”的问题。
   3. 不删除原有决策中心、盘中决策、模拟持仓、热力图和事件分功能。
   4. 本区块必须位于文件末尾，确保覆盖前面同名函数。
   ========================================================== */

function decisionFinalArray(value) {
    return Array.isArray(value) ? value : [];
}

function decisionFinalNumberText(value, digits = 1) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toFixed(digits);
}

function decisionFinalPointText(value) {
    if (value === null || value === undefined || value === "") {
        return "--";
    }

    const text = String(value);

    if (text.startsWith("+") || text.startsWith("-")) {
        return text;
    }

    const number = Number(value);

    if (!Number.isFinite(number)) {
        return text;
    }

    return number > 0 ? `+${number}` : String(number);
}

function decisionFinalEventText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "0.0";
    }

    const prefix = number > 0 ? "+" : "";

    return `${prefix}${number.toFixed(1)}`;
}

function decisionFinalBadgeClass(value) {
    const text = String(value || "");

    if (
        text.includes("确认")
        ||
        text.includes("核心")
    ) {
        return "green";
    }

    if (
        text.includes("共振")
        ||
        text.includes("事件")
    ) {
        return "purple";
    }

    if (
        text.includes("升温")
        ||
        text.includes("铺垫")
        ||
        text.includes("等待")
    ) {
        return "blue";
    }

    if (
        text.includes("观察")
        ||
        text.includes("中性")
    ) {
        return "amber";
    }

    if (
        text.includes("回避")
        ||
        text.includes("降温")
        ||
        text.includes("偏弱")
    ) {
        return "red";
    }

    return "blue";
}

function decisionFinalEventClass(value) {
    const number = Number(value);

    if (number > 0) {
        return "green-text";
    }

    if (number < 0) {
        return "red-text";
    }

    return "";
}

function decisionFinalConfidenceText(value) {
    const text = String(value || "").toLowerCase();

    if (text === "high") {
        return "高";
    }

    if (text === "medium") {
        return "中";
    }

    if (text === "low") {
        return "低";
    }

    return "未知";
}

function decisionFinalConfidenceClass(value) {
    const text = String(value || "").toLowerCase();

    if (text === "high") {
        return "green";
    }

    if (text === "medium") {
        return "amber";
    }

    if (text === "low") {
        return "red";
    }

    return "blue";
}

function decisionFinalSectorText(item) {
    const sector = item?.sector_confirmation || {};

    if (sector && sector.matched === true) {
        const symbol = sector.symbol && sector.symbol !== "--"
            ? `（${sector.symbol}）`
            : "";

        return `${sector.name || "--"}${symbol}｜确认分 ${decisionFinalNumberText(sector.confirmation_score)}`;
    }

    const sectorName = (
        item.sector_name
        ||
        item.sector_symbol
        ||
        item.etf
        ||
        "--"
    );

    return `行业/ETF确认：${sectorName}`;
}

function decisionFinalReasonText(item) {
    return (
        item.reason
        ||
        item.main_reason
        ||
        item.confidence_message
        ||
        item.action
        ||
        "--"
    );
}

function decisionFinalName(item) {
    return (
        item.name
        ||
        item.major_display_name
        ||
        item.major_theme_name
        ||
        item.sector_name
        ||
        item.symbol
        ||
        "--"
    );
}

function decisionFinalSourceText(item) {
    const source = String(item.source || "");

    if (source.includes("sector")) {
        return "行业轮动确认";
    }

    if (source.includes("fallback")) {
        return "兼容回退";
    }

    if (source) {
        return source;
    }

    return "综合主线";
}

function decisionFinalExtractReport(data) {
    if (!data || typeof data !== "object") {
        return {};
    }

    if (
        data.decision
        &&
        typeof data.decision === "object"
    ) {
        return data.decision;
    }

    return data;
}

function decisionFinalExtractMainlineRows(report) {
    const directRows = decisionFinalArray(
        report.mainline_decisions
    );

    if (directRows.length) {
        return directRows;
    }

    const nestedRows = decisionFinalArray(
        report.themes?.mainline_decisions
    );

    if (nestedRows.length) {
        return nestedRows;
    }

    const focusThemes = decisionFinalArray(
        report.focus_themes
        ||
        report.themes?.focus_themes
    );

    const eventThemes = decisionFinalArray(
        report.event_driven_themes
        ||
        report.themes?.event_driven_themes
    );

    const watchThemes = decisionFinalArray(
        report.theme_watchlist
        ||
        report.themes?.watch_themes
    );

    const focusSectors = decisionFinalArray(
        report.focus_sectors
    );

    const combined = [
        ...focusThemes.map(item => ({
            ...item,
            name:
                item.major_display_name
                ||
                item.name
                ||
                "--",
            final_score:
                item.final_score
                ??
                item.priority_score
                ??
                item.mainline_score
                ??
                item.today_score
                ??
                0,
            stage:
                item.stage
                ||
                item.decision
                ||
                "主线确认",
            action:
                item.action
                ||
                item.decision
                ||
                "观察",
            source:
                "theme_fallback"
        })),

        ...eventThemes.map(item => ({
            ...item,
            name:
                item.major_display_name
                ||
                item.name
                ||
                "--",
            final_score:
                item.final_score
                ??
                item.priority_score
                ??
                item.mainline_score
                ??
                item.today_score
                ??
                0,
            stage:
                item.stage
                ||
                item.decision
                ||
                "事件驱动升温",
            action:
                item.action
                ||
                item.decision
                ||
                "观察",
            source:
                "event_fallback"
        })),

        ...watchThemes.map(item => ({
            ...item,
            name:
                item.major_display_name
                ||
                item.name
                ||
                "--",
            final_score:
                item.final_score
                ??
                item.priority_score
                ??
                item.mainline_score
                ??
                item.today_score
                ??
                0,
            stage:
                item.stage
                ||
                item.decision
                ||
                "观察",
            action:
                item.action
                ||
                item.decision
                ||
                "继续观察",
            source:
                "watch_fallback"
        })),

        ...focusSectors.map(item => ({
            ...item,
            name:
                item.name
                ||
                item.symbol
                ||
                "--",
            final_score:
                item.final_score
                ??
                item.composite_score
                ??
                item.score
                ??
                0,
            stage:
                item.stage
                ||
                item.signal
                ||
                "行业轮动观察",
            action:
                item.action
                ||
                "作为行业确认参考",
            source:
                "sector_fallback",
            sector_confirmation: {
                matched:
                    true,
                name:
                    item.name
                    ||
                    "--",
                symbol:
                    item.symbol
                    ||
                    "--",
                confirmation_score:
                    item.composite_score
                    ??
                    item.score
                    ??
                    0,
                signal:
                    item.signal
                    ||
                    "--"
            }
        }))
    ];

    const seen = new Set();

    return combined
        .filter(item => {
            const key = (
                item.major_theme_id
                ||
                item.name
                ||
                item.symbol
                ||
                JSON.stringify(item).slice(0, 80)
            );

            if (seen.has(key)) {
                return false;
            }

            seen.add(key);

            return true;
        })
        .sort((left, right) => {
            return Number(right.final_score || 0) - Number(left.final_score || 0);
        });
}

function decisionFinalRenderMainlineTable(report) {
    const table = document.getElementById("decisionFocusThemeTable");

    if (!table) {
        return false;
    }

    const rows = decisionFinalExtractMainlineRows(report);

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="7">
                    当前暂无综合主线判断。等待主题评分、事件分、行业轮动和行情确认继续积累。
                </td>
            </tr>
        `;

        return true;
    }

    rows.forEach(item => {
        const name = decisionFinalName(item);
        const stage = item.stage || item.decision_label || item.decision || "--";
        const action = item.action || stage || "--";
        const finalScore = (
            item.final_score
            ??
            item.mainline_strength_score
            ??
            item.priority_score
            ??
            item.mainline_score
            ??
            0
        );

        const todayPoints = (
            item.today_points_text
            ??
            item.today_points
            ??
            item.points
            ??
            "--"
        );

        const sevenDayPoints = (
            item.seven_day_points_text
            ??
            item.seven_day_points
            ??
            "--"
        );

        const eventScore = (
            item.event_score_total
            ??
            item.event_score_component
            ??
            0
        );

        const eventCount = (
            item.event_count
            ??
            item.active_event_count
            ??
            0
        );

        const themeScore = (
            item.theme_score
            ??
            item.today_score
            ??
            item.mainline_score
            ??
            "--"
        );

        const confidenceLevel = (
            item.confidence_level
            ||
            item.confidence
            ||
            "unknown"
        );

        const sectorScore = (
            item.sector_confirmation_score
            ??
            item.sector_score
            ??
            item.sector_confirmation?.confirmation_score
            ??
            "--"
        );

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(name)}</strong>
                    <div class="muted-text">
                        ${esc(decisionFinalSourceText(item))}
                    </div>
                </td>

                <td>
                    <span class="badge ${decisionFinalBadgeClass(stage)}">
                        ${esc(stage)}
                    </span>
                    <div class="muted-text">
                        ${esc(action)}
                    </div>
                </td>

                <td>
                    <strong>${esc(decisionFinalPointText(todayPoints))}</strong>
                    <div class="muted-text">
                        综合 ${esc(decisionFinalNumberText(finalScore))}
                    </div>
                </td>

                <td>
                    ${esc(decisionFinalPointText(sevenDayPoints))}
                    <div class="muted-text">
                        主题 ${esc(decisionFinalNumberText(themeScore))}
                    </div>
                </td>

                <td class="${decisionFinalEventClass(eventScore)}">
                    ${esc(decisionFinalEventText(eventScore))}
                    ｜ ${esc(eventCount)} 条
                    <div class="muted-text">
                        事件确认 ${esc(decisionFinalNumberText(item.event_confirmation_score))}
                    </div>
                </td>

                <td>
                    <span class="badge ${decisionFinalConfidenceClass(confidenceLevel)}">
                        ${esc(decisionFinalConfidenceText(confidenceLevel))}
                    </span>
                    <div class="muted-text">
                        行业确认 ${esc(decisionFinalNumberText(sectorScore))}
                    </div>
                </td>

                <td>
                    <div>
                        ${esc(decisionFinalReasonText(item))}
                    </div>
                    <div class="muted-text">
                        ${esc(decisionFinalSectorText(item))}
                        ｜ 风险调整 ${esc(decisionFinalNumberText(item.risk_adjustment))}
                    </div>
                </td>
            </tr>
        `;
    });

    return true;
}

function decisionFinalSummaryText(report) {
    const rows = decisionFinalExtractMainlineRows(report);

    if (!rows.length) {
        return "综合主线 0 个 ｜ 等待数据确认";
    }

    const strongRows = rows.filter(item => {
        return Number(item.final_score ?? item.mainline_strength_score ?? 0) >= 72;
    });

    const topNames = rows
        .slice(0, 4)
        .map(item => {
            const score = (
                item.final_score
                ??
                item.mainline_strength_score
                ??
                item.priority_score
                ??
                0
            );

            return `${decisionFinalName(item)} ${decisionFinalNumberText(score)}`;
        })
        .join(" ｜ ");

    return `综合主线 ${strongRows.length} 个 ｜ 全部 ${rows.length} 个 ｜ Top：${topNames}`;
}

function decisionFinalRenderHiddenCompatibilityTables() {
    const eventTable = document.getElementById("decisionEventThemeTable");
    const watchTable = document.getElementById("decisionWatchThemeTable");
    const sectorTable = document.getElementById("decisionSectorTable");

    if (eventTable) {
        eventTable.innerHTML = `
            <tr>
                <td colspan="7">
                    事件驱动方向已合并进“综合主线判断”。
                </td>
            </tr>
        `;
    }

    if (watchTable) {
        watchTable.innerHTML = `
            <tr>
                <td colspan="7">
                    观察主线已合并进“综合主线判断”。
                </td>
            </tr>
        `;
    }

    if (sectorTable) {
        sectorTable.innerHTML = `
            <tr>
                <td colspan="6">
                    旧版行业轮动已作为行业/ETF确认分并入“综合主线判断”。
                </td>
            </tr>
        `;
    }
}

function decisionFinalRenderStockRows(
    tableId,
    rows,
    emptyText,
    includeWeight
) {
    const table = document.getElementById(tableId);

    if (!table) {
        return;
    }

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="${includeWeight ? 8 : 7}">
                    ${esc(emptyText)}
                </td>
            </tr>
        `;
        return;
    }

    rows.forEach(item => {
        const themeName = (
            item.theme_name
            ||
            item.major_display_name
            ||
            item.sector_name
            ||
            "尚未映射"
        );

        const subthemeName = (
            item.subtheme_name
            ||
            item.subtheme_id
            ||
            "--"
        );

        const reason = (
            item.add_condition
            ||
            item.reduce_condition
            ||
            item.exit_condition
            ||
            item.reason
            ||
            "--"
        );

        table.innerHTML += `
            <tr>
                <td><strong>${esc(item.symbol || "--")}</strong></td>
                <td>
                    <span class="badge ${decisionFinalBadgeClass(item.action)}">
                        ${esc(item.action || "--")}
                    </span>
                </td>
                <td>${esc(item.stock_score ?? item.composite_score ?? "--")}</td>
                <td>${esc(item.alpha_score ?? item.internal_alpha_score ?? "--")}</td>
                <td>${esc(themeName)}</td>
                <td>${esc(subthemeName)}</td>
                <td>${esc(decisionFinalPointText(item.theme_today_points ?? 0))}</td>
                ${
                    includeWeight
                        ? `<td>${esc(item.suggested_simulated_weight_pct ?? 0)}%</td>`
                        : ""
                }
            </tr>
            <tr>
                <td colspan="${includeWeight ? 8 : 7}" class="expr">
                    ${esc(reason)}
                </td>
            </tr>
        `;
    });
}

function decisionFinalRenderWarnings(report) {
    const warningsList = document.getElementById("decisionRiskWarnings");

    if (!warningsList) {
        return;
    }

    const warnings = decisionFinalArray(report.risk_warnings);

    warningsList.innerHTML = "";

    if (!warnings.length) {
        warningsList.innerHTML = `
            <li>
                当前暂无额外风险提示。
            </li>
        `;
        return;
    }

    warnings.forEach(item => {
        warningsList.innerHTML += `
            <li>
                ${esc(item)}
            </li>
        `;
    });
}

function decisionFinalRenderReviewPlan(report) {
    const target = document.getElementById("decisionReviewPlan");

    if (!target) {
        return;
    }

    const plan = report.review_plan || {};
    const rows = Object.entries(plan);

    target.innerHTML = "";

    if (!rows.length) {
        target.innerHTML = `
            <li>
                暂无复盘计划。
            </li>
        `;
        return;
    }

    rows.forEach(([key, value]) => {
        target.innerHTML += `
            <li>
                <strong>${esc(key)}</strong>：${esc(value)}
            </li>
        `;
    });
}

async function loadDecisionCenter() {
    const data = await fetchJsonSingleFlight(
        "/api/decision/daily?window_days=30&limit=100",
        {
            timeoutMs: 90000
        }
    );

    const report = decisionFinalExtractReport(data);
    const mainlineTable = document.getElementById("decisionFocusThemeTable");
    const warningsList = document.getElementById("decisionRiskWarnings");

    if (!mainlineTable || !warningsList) {
        return;
    }

    mainlineTable.innerHTML = "";
    warningsList.innerHTML = "";

    if (
        data.ok === false
        ||
        !report
        ||
        report.ok === false
    ) {
        const message = data.message || report?.message || "--";

        setText(
            "decisionCenterMessage",
            `状态：读取决策中心失败：${message}`
        );

        setText(
            "decisionCenterSummary",
            `最近错误：${data.detail || report?.detail || message}`
        );

        mainlineTable.innerHTML = `
            <tr>
                <td colspan="7">
                    读取综合主线失败：${esc(message)}
                </td>
            </tr>
        `;

        warningsList.innerHTML = `
            <li>
                ${esc(message)}
            </li>
        `;

        return;
    }

    const market = report.market || {};
    const actions = report.actions || {};

    const buyCandidates = decisionFinalArray(actions.buy_candidates);
    const prepareCandidates = decisionFinalArray(actions.prepare_candidates);
    const reduceCandidates = decisionFinalArray(actions.reduce_candidates);

    const positiveRows = [
        ...buyCandidates,
        ...prepareCandidates
    ];

    const mainlineRows = decisionFinalExtractMainlineRows(report);
    const strongRows = mainlineRows.filter(item => {
        return Number(item.final_score ?? item.mainline_strength_score ?? 0) >= 72;
    });

    setText(
        "decisionCenterMessage",
        `状态：${report.message || data.message || "每日研究模拟决策单已生成"}`
        + ` ｜ 来源：${data.from_cache ? "缓存" : "实时生成"}`
        + ` ｜ 版本：${report.module_version || "--"}`
        + ` ｜ 综合主线表格已渲染 ${mainlineRows.length} 条`
    );

    setText(
        "decisionGeneratedAt",
        `最近生成时间：${friendlyTime(report.generated_at, "--")}`
    );

    setText(
        "decisionMarketRegime",
        market.regime || "--"
    );

    setText(
        "decisionRiskBudget",
        market.risk_budget || "--"
    );

    setText(
        "decisionExposurePct",
        `${market.suggested_equity_exposure_pct ?? "--"}%`
    );

    setText(
        "decisionFocusSectorCount",
        strongRows.length || mainlineRows.length
    );

    setText(
        "decisionCenterSummary",
        report.daily_brief
        || decisionFinalArray(report.summary_lines).join(" ")
        || "暂无摘要。"
    );

    setText(
        "decisionThemeSummary",
        decisionFinalSummaryText(report)
    );

    decisionFinalRenderMainlineTable(report);
    decisionFinalRenderHiddenCompatibilityTables();

    decisionFinalRenderStockRows(
        "decisionPositiveTable",
        positiveRows,
        "当前暂无提前铺垫或模拟买入候选",
        true
    );

    decisionFinalRenderStockRows(
        "decisionReduceTable",
        reduceCandidates,
        "当前暂无降低优先级标的",
        false
    );

    decisionFinalRenderWarnings(report);
    decisionFinalRenderReviewPlan(report);
}

/* ==========================================================
   最终综合主线文字解析兜底层

   目的：
   1. 当 mainline_decisions 数组没有进入前端时，
      从 daily_brief / summary_lines 里的“综合主线判断”文字解析主线。
   2. 修复“上方摘要有 AI / 科技，但下方综合主线判断表格为空”的问题。
   3. 不删除原有功能；只增强决策中心表格兜底渲染。
   ========================================================== */

function decisionUltimateCleanText(value) {
    return String(value || "")
        .replace(/\s+/g, " ")
        .trim();
}

function decisionUltimateSummaryText(report) {
    const lines = [];

    if (report.daily_brief) {
        lines.push(report.daily_brief);
    }

    if (Array.isArray(report.summary_lines)) {
        report.summary_lines.forEach(item => {
            if (item) {
                lines.push(item);
            }
        });
    }

    if (report.summary) {
        lines.push(JSON.stringify(report.summary));
    }

    return decisionUltimateCleanText(lines.join(" "));
}

function decisionUltimateParseMainlineFromText(report) {
    const text = decisionUltimateSummaryText(report);

    if (!text) {
        return [];
    }

    const markerList = [
        "综合主线判断：",
        "综合主线：",
        "当前重点主线为：",
        "当前重点主线：",
        "重点主线："
    ];

    let mainText = "";

    for (const marker of markerList) {
        const index = text.indexOf(marker);

        if (index >= 0) {
            mainText = text.slice(index + marker.length);
            break;
        }
    }

    if (!mainText) {
        return [];
    }

    const stopMarkers = [
        "。模拟买入",
        "；模拟买入",
        "。提前铺垫",
        "；提前铺垫",
        "。风险",
        "；风险",
        "。旧版",
        "；旧版"
    ];

    for (const marker of stopMarkers) {
        const index = mainText.indexOf(marker);

        if (index >= 0) {
            mainText = mainText.slice(0, index);
        }
    }

    mainText = mainText
        .replace(/。$/g, "")
        .replace(/；$/g, "")
        .trim();

    if (!mainText) {
        return [];
    }

    const parts = mainText
        .split(/[、;]/)
        .map(item => item.trim())
        .filter(Boolean);

    const rows = [];

    parts.forEach((part, index) => {
        const nameMatch = part.match(/^([^（(]+)/);
        const scoreMatch = part.match(/综合\s*([0-9]+(?:\.[0-9]+)?)/);
        const stageMatch = part.match(/，([^，）)]+?)(?:，|）|\))/);

        const name = nameMatch ? nameMatch[1].trim() : part;
        const score = scoreMatch ? Number(scoreMatch[1]) : 0;
        const stage = stageMatch ? stageMatch[1].trim() : "综合主线观察";

        if (!name) {
            return;
        }

        rows.push({
            name,
            final_score: score || Math.max(70 - index * 4, 50),
            stage,
            action: stage.includes("确认")
                ? "控制仓位观察"
                : "等待确认",
            source: "summary_text_fallback",
            today_points: "--",
            seven_day_points: "--",
            event_score_total: 0,
            event_count: "--",
            confidence_level: "medium",
            sector_confirmation_score: "--",
            reason: part,
            sector_confirmation: {
                matched: false,
                name: "--",
                symbol: "--",
                confirmation_score: "--"
            }
        });
    });

    return rows;
}

function decisionUltimateExistingRows(report) {
    if (typeof decisionFinalExtractMainlineRows === "function") {
        const rows = decisionFinalExtractMainlineRows(report);

        if (Array.isArray(rows) && rows.length) {
            return rows;
        }
    }

    if (Array.isArray(report.mainline_decisions) && report.mainline_decisions.length) {
        return report.mainline_decisions;
    }

    if (
        report.themes
        &&
        Array.isArray(report.themes.mainline_decisions)
        &&
        report.themes.mainline_decisions.length
    ) {
        return report.themes.mainline_decisions;
    }

    return decisionUltimateParseMainlineFromText(report);
}

function decisionUltimateRenderMainlineTable(report) {
    const table = document.getElementById("decisionFocusThemeTable");

    if (!table) {
        return 0;
    }

    const rows = decisionUltimateExistingRows(report);

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="7">
                    当前暂无综合主线判断。后端摘要也未解析出主线文字。
                </td>
            </tr>
        `;

        return 0;
    }

    rows.forEach(item => {
        const name = (
            item.name
            ||
            item.major_display_name
            ||
            item.major_theme_name
            ||
            item.sector_name
            ||
            item.symbol
            ||
            "--"
        );

        const stage = (
            item.stage
            ||
            item.decision_label
            ||
            item.decision
            ||
            "综合主线观察"
        );

        const action = (
            item.action
            ||
            stage
            ||
            "--"
        );

        const finalScore = (
            item.final_score
            ??
            item.mainline_strength_score
            ??
            item.priority_score
            ??
            item.mainline_score
            ??
            item.today_score
            ??
            "--"
        );

        const todayPoints = (
            item.today_points_text
            ??
            item.today_points
            ??
            "--"
        );

        const sevenDayPoints = (
            item.seven_day_points_text
            ??
            item.seven_day_points
            ??
            "--"
        );

        const eventScore = (
            item.event_score_total
            ??
            item.event_score_component
            ??
            0
        );

        const eventCount = (
            item.event_count
            ??
            item.active_event_count
            ??
            "--"
        );

        const confidenceLevel = (
            item.confidence_level
            ||
            item.confidence
            ||
            "medium"
        );

        const reason = (
            item.reason
            ||
            item.main_reason
            ||
            item.confidence_message
            ||
            "--"
        );

        const sector = item.sector_confirmation || {};

        const sectorText = sector.matched === true
            ? `${sector.name || "--"}${sector.symbol ? "（" + sector.symbol + "）" : ""}｜确认分 ${sector.confirmation_score ?? "--"}`
            : "行业/ETF确认不足或等待确认";

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(name)}</strong>
                    <div class="muted-text">
                        ${esc(item.source || "综合主线")}
                    </div>
                </td>

                <td>
                    <span class="badge ${decisionFinalBadgeClass(stage)}">
                        ${esc(stage)}
                    </span>
                    <div class="muted-text">
                        ${esc(action)}
                    </div>
                </td>

                <td>
                    <strong>${esc(decisionFinalPointText(todayPoints))}</strong>
                    <div class="muted-text">
                        综合 ${esc(decisionFinalNumberText(finalScore))}
                    </div>
                </td>

                <td>
                    ${esc(decisionFinalPointText(sevenDayPoints))}
                    <div class="muted-text">
                        主题 ${esc(decisionFinalNumberText(item.theme_score ?? item.today_score))}
                    </div>
                </td>

                <td class="${decisionFinalEventClass(eventScore)}">
                    ${esc(decisionFinalEventText(eventScore))}
                    ｜ ${esc(eventCount)} 条
                    <div class="muted-text">
                        事件确认 ${esc(decisionFinalNumberText(item.event_confirmation_score))}
                    </div>
                </td>

                <td>
                    <span class="badge ${decisionFinalConfidenceClass(confidenceLevel)}">
                        ${esc(decisionFinalConfidenceText(confidenceLevel))}
                    </span>
                    <div class="muted-text">
                        行业确认 ${esc(decisionFinalNumberText(item.sector_confirmation_score))}
                    </div>
                </td>

                <td>
                    <div>${esc(reason)}</div>
                    <div class="muted-text">
                        ${esc(sectorText)}
                        ｜ 风险调整 ${esc(decisionFinalNumberText(item.risk_adjustment))}
                    </div>
                </td>
            </tr>
        `;
    });

    return rows.length;
}

async function loadDecisionCenter() {
    const data = await fetchJsonSingleFlight(
        "/api/decision/daily?window_days=30&limit=100",
        {
            timeoutMs: 90000
        }
    );

    const report = (
        data
        &&
        data.decision
        &&
        typeof data.decision === "object"
    )
        ? data.decision
        : data;

    const table = document.getElementById("decisionFocusThemeTable");
    const warningsList = document.getElementById("decisionRiskWarnings");

    if (!table || !warningsList) {
        return;
    }

    if (
        data.ok === false
        ||
        !report
        ||
        report.ok === false
    ) {
        const message = data.message || report?.message || "--";

        setText(
            "decisionCenterMessage",
            `状态：读取决策中心失败：${message}`
        );

        setText(
            "decisionCenterSummary",
            `最近错误：${data.detail || report?.detail || message}`
        );

        table.innerHTML = `
            <tr>
                <td colspan="7">
                    读取综合主线失败：${esc(message)}
                </td>
            </tr>
        `;

        warningsList.innerHTML = `
            <li>${esc(message)}</li>
        `;

        return;
    }

    const market = report.market || {};
    const actions = report.actions || {};

    const buyCandidates = Array.isArray(actions.buy_candidates)
        ? actions.buy_candidates
        : [];

    const prepareCandidates = Array.isArray(actions.prepare_candidates)
        ? actions.prepare_candidates
        : [];

    const reduceCandidates = Array.isArray(actions.reduce_candidates)
        ? actions.reduce_candidates
        : [];

    const positiveRows = [
        ...buyCandidates,
        ...prepareCandidates
    ];

    const renderedCount = decisionUltimateRenderMainlineTable(report);

    setText(
        "decisionCenterMessage",
        `状态：${report.message || data.message || "每日研究模拟决策单已生成"}`
        + ` ｜ 来源：${data.from_cache ? "缓存" : "实时生成"}`
        + ` ｜ 版本：${report.module_version || "--"}`
        + ` ｜ 综合主线表格已写入 ${renderedCount} 条`
    );

    setText(
        "decisionGeneratedAt",
        `最近生成时间：${friendlyTime(report.generated_at, "--")}`
    );

    setText(
        "decisionMarketRegime",
        market.regime || "--"
    );

    setText(
        "decisionRiskBudget",
        market.risk_budget || "--"
    );

    setText(
        "decisionExposurePct",
        `${market.suggested_equity_exposure_pct ?? "--"}%`
    );

    setText(
        "decisionFocusSectorCount",
        renderedCount
    );

    setText(
        "decisionCenterSummary",
        report.daily_brief
        || (
            Array.isArray(report.summary_lines)
                ? report.summary_lines.join(" ")
                : ""
        )
        || "暂无摘要。"
    );

    setText(
        "decisionThemeSummary",
        renderedCount > 0
            ? `综合主线表格已写入 ${renderedCount} 条`
            : "综合主线表格仍为空：已尝试数组与摘要文字兜底"
    );

    if (typeof decisionFinalRenderHiddenCompatibilityTables === "function") {
        decisionFinalRenderHiddenCompatibilityTables();
    }

    if (typeof decisionFinalRenderStockRows === "function") {
        decisionFinalRenderStockRows(
            "decisionPositiveTable",
            positiveRows,
            "当前暂无提前铺垫或模拟买入候选",
            true
        );

        decisionFinalRenderStockRows(
            "decisionReduceTable",
            reduceCandidates,
            "当前暂无降低优先级标的",
            false
        );
    }

    if (typeof decisionFinalRenderWarnings === "function") {
        decisionFinalRenderWarnings(report);
    }

    if (typeof decisionFinalRenderReviewPlan === "function") {
        decisionFinalRenderReviewPlan(report);
    }
}

/* ==========================================================
   最终组合仓位建议展示层

   目的：
   1. 读取 decision_engine.py 输出的 portfolio_allocation。
   2. 渲染低回撤研究模拟组合仓位建议。
   3. 不删除、不替换原有综合主线、事件分、盘中决策和模拟持仓逻辑。
   4. 本区块位于文件末尾，用包装方式增强 loadDecisionCenter。
   ========================================================== */

function portfolioAllocationArray(value) {
    return Array.isArray(value) ? value : [];
}

function portfolioAllocationNumberText(value, digits = 2) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toFixed(digits);
}

function portfolioAllocationPctText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return `${number.toFixed(2)}%`;
}

function portfolioAllocationBadgeClass(value) {
    const text = String(value || "");

    if (
        text.includes("防御")
        ||
        text.includes("高波")
        ||
        text.includes("风险")
    ) {
        return "amber";
    }

    if (
        text.includes("谨慎")
        ||
        text.includes("中性")
    ) {
        return "blue";
    }

    if (
        text.includes("风险偏好")
        ||
        text.includes("较高")
    ) {
        return "green";
    }

    return "purple";
}

function portfolioAllocationDecisionBadgeClass(value) {
    if (typeof decisionFinalBadgeClass === "function") {
        return decisionFinalBadgeClass(value);
    }

    if (typeof decisionBadgeClass === "function") {
        return decisionBadgeClass(value);
    }

    return "blue";
}

function portfolioAllocationStockScoreText(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toFixed(1);
}

function portfolioAllocationGet(report) {
    const allocation = report?.portfolio_allocation || {};

    if (
        allocation
        &&
        typeof allocation === "object"
    ) {
        return allocation;
    }

    return {};
}

function renderPortfolioAllocationEmpty(message) {
    setText(
        "portfolioAllocationRiskLabel",
        "--"
    );

    setText(
        "portfolioAllocationEquityPct",
        "--"
    );

    setText(
        "portfolioAllocationCashPct",
        "--"
    );

    setText(
        "portfolioAllocationUnallocatedPct",
        "--"
    );

    const notes = document.getElementById("portfolioAllocationNotes");

    if (notes) {
        notes.innerHTML = `
            <div class="summary-item">
                ${esc(message || "等待组合仓位建议。")}
            </div>
        `;
    }

    const themeTable = document.getElementById("portfolioThemeAllocationTable");

    if (themeTable) {
        themeTable.innerHTML = `
            <tr>
                <td colspan="7">
                    ${esc(message || "暂无主题配置建议。")}
                </td>
            </tr>
        `;
    }

    const stockTable = document.getElementById("portfolioStockAllocationTable");

    if (stockTable) {
        stockTable.innerHTML = `
            <tr>
                <td colspan="8">
                    ${esc(message || "暂无个股模拟仓位建议。")}
                </td>
            </tr>
        `;
    }

    const riskList = document.getElementById("portfolioRiskControlList");

    if (riskList) {
        riskList.innerHTML = `
            <div class="summary-item">
                ${esc(message || "等待组合风控约束。")}
            </div>
        `;
    }
}

function renderPortfolioAllocationSummary(allocation) {
    const riskElement = document.getElementById("portfolioAllocationRiskLabel");

    if (riskElement) {
        riskElement.innerHTML = `
            <span class="badge ${portfolioAllocationBadgeClass(allocation.market_risk_label)}">
                ${esc(allocation.market_risk_label || "--")}
            </span>
        `;
    }

    setText(
        "portfolioAllocationEquityPct",
        portfolioAllocationPctText(allocation.total_equity_target_pct)
    );

    setText(
        "portfolioAllocationCashPct",
        portfolioAllocationPctText(allocation.cash_target_pct)
    );

    setText(
        "portfolioAllocationUnallocatedPct",
        portfolioAllocationPctText(allocation.unallocated_equity_pct)
    );

    const notes = document.getElementById("portfolioAllocationNotes");

    if (!notes) {
        return;
    }

    const rows = [
        ...portfolioAllocationArray(allocation.rebalance_notes),
        ...portfolioAllocationArray(allocation.notes)
    ];

    notes.innerHTML = "";

    if (!rows.length) {
        notes.innerHTML = `
            <div class="summary-item">
                组合仓位建议已生成，但暂无文字说明。
            </div>
        `;

        return;
    }

    rows.slice(0, 8).forEach(item => {
        notes.innerHTML += `
            <div class="summary-item">
                ${esc(item)}
            </div>
        `;
    });
}

function renderPortfolioThemeAllocations(allocation) {
    const table = document.getElementById("portfolioThemeAllocationTable");

    if (!table) {
        return;
    }

    const rows = portfolioAllocationArray(allocation.theme_allocations);

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="7">
                    当前暂无主题配置建议。可能是主线分不足、市场风险过高，或组合模块主动保留现金。
                </td>
            </tr>
        `;

        return;
    }

    rows.forEach(item => {
        const stage = item.stage || "--";
        const action = item.action || "--";

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(item.theme_name || "--")}</strong>
                </td>

                <td>
                    <span class="badge ${portfolioAllocationDecisionBadgeClass(stage)}">
                        ${esc(stage)}
                    </span>
                </td>

                <td>
                    ${esc(action)}
                </td>

                <td>
                    ${esc(portfolioAllocationNumberText(item.mainline_score, 1))}
                </td>

                <td>
                    ${esc(portfolioAllocationNumberText(item.risk_adjusted_score, 1))}
                </td>

                <td>
                    <strong>
                        ${esc(portfolioAllocationPctText(item.target_weight_pct))}
                    </strong>
                    <div class="muted-text">
                        上限 ${esc(portfolioAllocationPctText(item.max_weight_pct))}
                    </div>
                </td>

                <td>
                    ${esc(item.reason || "--")}
                </td>
            </tr>
        `;
    });
}

function renderPortfolioStockAllocations(allocation) {
    const table = document.getElementById("portfolioStockAllocationTable");

    if (!table) {
        return;
    }

    const rows = portfolioAllocationArray(allocation.stock_allocations);

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="8">
                    当前暂无个股模拟仓位建议。系统不会为了填满仓位而强行买入低质量标的。
                </td>
            </tr>
        `;

        return;
    }

    rows.forEach(item => {
        const action = item.action || "--";

        const reduceExitText = [
            item.reduce_condition,
            item.exit_condition
        ]
            .filter(Boolean)
            .join(" ｜ ");

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(item.symbol || "--")}</strong>
                </td>

                <td>
                    <span class="badge ${portfolioAllocationDecisionBadgeClass(action)}">
                        ${esc(action)}
                    </span>
                </td>

                <td>
                    ${esc(portfolioAllocationStockScoreText(item.stock_score))}
                </td>

                <td>
                    ${esc(item.theme_name || "--")}
                </td>

                <td>
                    ${esc(item.subtheme_name || "--")}
                </td>

                <td>
                    <strong>
                        ${esc(portfolioAllocationPctText(item.target_weight_pct))}
                    </strong>
                    <div class="muted-text">
                        单股上限 ${esc(portfolioAllocationPctText(item.max_weight_pct))}
                    </div>
                </td>

                <td>
                    ${esc(item.add_condition || item.reason || "--")}
                </td>

                <td>
                    ${esc(reduceExitText || "--")}
                </td>
            </tr>
        `;
    });
}

function renderPortfolioRiskControls(allocation) {
    const target = document.getElementById("portfolioRiskControlList");

    if (!target) {
        return;
    }

    const rows = portfolioAllocationArray(allocation.risk_controls);

    target.innerHTML = "";

    if (!rows.length) {
        target.innerHTML = `
            <div class="summary-item">
                暂无组合风控约束。
            </div>
        `;

        return;
    }

    rows.forEach(item => {
        target.innerHTML += `
            <div class="summary-item">
                <strong>${esc(item.name || "--")}</strong>
                ：${esc(item.value || "--")}
                <div class="muted-text">
                    ${esc(item.reason || "--")}
                </div>
            </div>
        `;
    });
}

function renderPortfolioAllocation(report) {
    const hasPortfolioPanel = document.getElementById("portfolioAllocationRiskLabel");

    if (!hasPortfolioPanel) {
        return;
    }

    const allocation = portfolioAllocationGet(report);

    if (
        !allocation
        ||
        Object.keys(allocation).length === 0
    ) {
        renderPortfolioAllocationEmpty(
            "当前决策单尚未包含 portfolio_allocation 字段。请确认 decision_engine.py 已接入 portfolio_allocator。"
        );

        return;
    }

    if (allocation.ok === false) {
        renderPortfolioAllocationEmpty(
            allocation.message || "组合仓位模块暂未生成有效结果。"
        );

        return;
    }

    renderPortfolioAllocationSummary(allocation);
    renderPortfolioThemeAllocations(allocation);
    renderPortfolioStockAllocations(allocation);
    renderPortfolioRiskControls(allocation);
}

const loadDecisionCenterBeforePortfolioAllocation = loadDecisionCenter;

loadDecisionCenter = async function() {
    await loadDecisionCenterBeforePortfolioAllocation();

    const data = await fetchJsonSingleFlight(
        "/api/decision/daily?window_days=30&limit=100",
        {
            timeoutMs: 90000
        }
    );

    const report = (
        data
        &&
        data.decision
        &&
        typeof data.decision === "object"
    )
        ? data.decision
        : data;

    if (
        !report
        ||
        data.ok === false
        ||
        report.ok === false
    ) {
        renderPortfolioAllocationEmpty(
            data.message || report?.message || "无法读取组合仓位建议。"
        );

        return;
    }

    renderPortfolioAllocation(report);

    const allocation = portfolioAllocationGet(report);

    if (allocation && allocation.ok !== false) {
        const currentMessageElement = document.getElementById("decisionCenterMessage");

        if (currentMessageElement) {
            currentMessageElement.innerText = (
                currentMessageElement.innerText
                +
                ` ｜ 组合仓位已渲染：主题 ${portfolioAllocationArray(allocation.theme_allocations).length} 条，个股 ${portfolioAllocationArray(allocation.stock_allocations).length} 条`
            );
        }
    }
};


/* ==========================================================
   最终内部 Alpha 库展示层

   目的：
   1. 读取 /api/internal-alpha-library/latest。
   2. 渲染“我的 Alpha 库”页面。
   3. 支持手动刷新 /api/internal-alpha-library/refresh。
   4. 不删除、不替换原有 Brain Alpha 列表、决策中心、组合仓位和市场主线逻辑。
   ========================================================== */

function internalAlphaArray(value) {
    return Array.isArray(value) ? value : [];
}

function internalAlphaObject(value) {
    return (
        value
        &&
        typeof value === "object"
        &&
        !Array.isArray(value)
    )
        ? value
        : {};
}

function internalAlphaNumberText(value, digits = 2) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toFixed(digits);
}

function internalAlphaBoolText(value) {
    return value === true ? "是" : "否";
}

function internalAlphaBoolBadgeClass(value) {
    return value === true ? "green" : "blue";
}

function internalAlphaSourceText(value) {
    const text = String(value || "");

    if (text === "yaoheng_internal") {
        return "曜衡内部";
    }

    if (
        text === "worldquant_brain"
        ||
        text === "worldquant_brain_submitted"
    ) {
        return "Brain Submitted";
    }

    if (text === "worldquant_forum") {
        return "WQ Forum";
    }

    if (text === "alpha_research_bridge") {
        return "桥接候选";
    }

    return text || "--";
}

function internalAlphaSourceBadgeClass(value) {
    const text = String(value || "");

    if (text.includes("yaoheng")) {
        return "green";
    }

    if (text.includes("worldquant_brain")) {
        return "purple";
    }

    if (text.includes("forum")) {
        return "amber";
    }

    return "blue";
}

function internalAlphaDirectionBadgeClass(value) {
    const text = String(value || "");

    if (
        text.includes("动量")
        ||
        text.includes("趋势")
    ) {
        return "green";
    }

    if (
        text.includes("量价")
        ||
        text.includes("流动性")
    ) {
        return "purple";
    }

    if (
        text.includes("估值")
        ||
        text.includes("股息")
        ||
        text.includes("质量")
    ) {
        return "blue";
    }

    if (
        text.includes("风险")
        ||
        text.includes("波动")
    ) {
        return "amber";
    }

    if (
        text.includes("未分类")
        ||
        text.includes("待")
    ) {
        return "red";
    }

    return "blue";
}

function internalAlphaNeedsMigration(item) {
    if (
        item.needs_migration === true
        ||
        item.requires_migration === true
    ) {
        return true;
    }

    const source = String(item.source || "");

    if (
        source.includes("worldquant")
        ||
        source.includes("forum")
    ) {
        return true;
    }

    return false;
}

function internalAlphaExtractLibrary(data) {
    if (
        data
        &&
        data.alpha_library
        &&
        typeof data.alpha_library === "object"
    ) {
        return data.alpha_library;
    }

    return data || {};
}

function internalAlphaDefinitionRows(library) {
    const candidates = [
        library.alpha_definitions,
        library.definitions,
        library.alphas,
        library.rows
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return [];
}

function internalAlphaSymbolScoreRows(library) {
    const candidates = [
        library.symbol_alpha_scores,
        library.symbol_scores,
        library.symbol_alpha_rows,
        library.alpha_scores,
        library.score_rows
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return internalAlphaDefinitionRows(library).filter(item => {
        return Boolean(item.symbol);
    });
}

function internalAlphaSummary(library) {
    return internalAlphaObject(library.summary);
}

function renderInternalAlphaLibraryEmpty(message) {
    setText(
        "internalAlphaLibraryMessage",
        `状态：${message || "等待 Alpha 库数据"}`
    );

    setText(
        "internalAlphaLibraryGeneratedAt",
        "最近生成时间：--"
    );

    [
        "internalAlphaDefinitionCount",
        "internalAlphaInternalCount",
        "internalAlphaBrainCount",
        "internalAlphaBridgeCount",
        "internalAlphaSymbolScoreCount",
        "internalAlphaDecisionSupportCount",
        "internalAlphaPortfolioSupportCount"
    ].forEach(id => {
        setText(id, 0);
    });

    setText(
        "internalAlphaResearchMode",
        "--"
    );

    const sourceBox = document.getElementById("internalAlphaSourceSummary");

    if (sourceBox) {
        sourceBox.innerHTML = `
            <div class="summary-item">
                ${esc(message || "等待 Alpha 库来源统计。")}
            </div>
        `;
    }

    const definitionTable = document.getElementById("internalAlphaDefinitionTable");

    if (definitionTable) {
        definitionTable.innerHTML = `
            <tr>
                <td colspan="9">
                    ${esc(message || "暂无 Alpha 定义。")}
                </td>
            </tr>
        `;
    }

    const profiles = document.getElementById("internalAlphaResearchProfiles");

    if (profiles) {
        profiles.innerHTML = `
            <div class="summary-item">
                ${esc(message || "等待 Alpha 研究解释。")}
            </div>
        `;
    }

    const scoreTable = document.getElementById("internalAlphaSymbolScoreTable");

    if (scoreTable) {
        scoreTable.innerHTML = `
            <tr>
                <td colspan="8">
                    ${esc(message || "暂无个股 Alpha 评分。")}
                </td>
            </tr>
        `;
    }
}

function renderInternalAlphaSummary(library, data) {
    const summary = internalAlphaSummary(library);

    setText(
        "internalAlphaLibraryMessage",
        `状态：${data.message || library.message || "内部 Alpha 库读取成功"}`
        + ` ｜ 来源：${data.from_cache ? "缓存" : "实时生成"}`
        + ` ｜ 版本：${library.module_version || "--"}`
    );

    setText(
        "internalAlphaLibraryGeneratedAt",
        `最近生成时间：${friendlyTime(library.generated_at, "--")}`
    );

    setText(
        "internalAlphaDefinitionCount",
        summary.alpha_definition_count ?? internalAlphaDefinitionRows(library).length
    );

    setText(
        "internalAlphaInternalCount",
        summary.internal_alpha_count ?? 0
    );

    setText(
        "internalAlphaBrainCount",
        summary.worldquant_brain_count ?? 0
    );

    setText(
        "internalAlphaBridgeCount",
        summary.bridge_candidate_count ?? 0
    );

    setText(
        "internalAlphaSymbolScoreCount",
        summary.symbol_alpha_score_count ?? internalAlphaSymbolScoreRows(library).length
    );

    setText(
        "internalAlphaDecisionSupportCount",
        summary.decision_support_count ?? 0
    );

    setText(
        "internalAlphaPortfolioSupportCount",
        summary.portfolio_support_count ?? 0
    );

    setText(
        "internalAlphaResearchMode",
        library.research_mode || "simulation_only"
    );
}

function renderInternalAlphaSourceSummary(library) {
    const target = document.getElementById("internalAlphaSourceSummary");

    if (!target) {
        return;
    }

    const summary = internalAlphaSummary(library);
    const sourceCounts = internalAlphaObject(summary.source_counts);
    const typeCounts = internalAlphaObject(summary.type_counts);

    target.innerHTML = "";

    const sourceEntries = Object.entries(sourceCounts);
    const typeEntries = Object.entries(typeCounts);

    if (!sourceEntries.length && !typeEntries.length) {
        target.innerHTML = `
            <div class="summary-item">
                Alpha 库已读取，但暂无来源结构统计。
            </div>
        `;

        return;
    }

    if (sourceEntries.length) {
        target.innerHTML += `
            <div class="summary-item">
                <strong>来源结构</strong>：
                ${sourceEntries.map(([key, value]) => {
                    return `${internalAlphaSourceText(key)} ${value}`;
                }).join(" ｜ ")}
            </div>
        `;
    }

    if (typeEntries.length) {
        target.innerHTML += `
            <div class="summary-item">
                <strong>方向结构</strong>：
                ${typeEntries.map(([key, value]) => {
                    return `${key} ${value}`;
                }).join(" ｜ ")}
            </div>
        `;
    }

    target.innerHTML += `
        <div class="summary-item">
            说明：Brain Alpha 目前是外部高质量研究样本，进入曜衡后仍需做表达式解释、数据字段迁移和自有数据回测，不能直接变成买入指令。
        </div>
    `;
}

function renderInternalAlphaDefinitionTable(library) {
    const table = document.getElementById("internalAlphaDefinitionTable");

    if (!table) {
        return;
    }

    const rows = internalAlphaDefinitionRows(library);

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="9">
                    暂无 Alpha 定义。请先刷新内部 Alpha 库。
                </td>
            </tr>
        `;

        return;
    }

    rows.forEach(item => {
        const source = item.source || "--";
        const alphaType = item.alpha_type || item.category || "--";
        const needsMigration = internalAlphaNeedsMigration(item);

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(item.alpha_id || item.id || "--")}</strong>
                </td>

                <td>
                    ${esc(item.name || item.research_name || "--")}
                </td>

                <td>
                    <span class="badge ${internalAlphaSourceBadgeClass(source)}">
                        ${esc(internalAlphaSourceText(source))}
                    </span>
                </td>

                <td>
                    <span class="badge ${internalAlphaDirectionBadgeClass(alphaType)}">
                        ${esc(alphaType)}
                    </span>
                </td>

                <td>
                    ${esc(item.status || "--")}
                </td>

                <td>
                    <span class="badge ${internalAlphaBoolBadgeClass(item.can_support_decision)}">
                        ${esc(internalAlphaBoolText(item.can_support_decision))}
                    </span>
                </td>

                <td>
                    <span class="badge ${internalAlphaBoolBadgeClass(item.can_support_portfolio)}">
                        ${esc(internalAlphaBoolText(item.can_support_portfolio))}
                    </span>
                </td>

                <td>
                    <span class="badge ${needsMigration ? "amber" : "green"}">
                        ${esc(needsMigration ? "需要迁移" : "已可计算")}
                    </span>
                </td>

                <td>
                    ${esc(item.where_it_works || item.market_fit || "--")}
                </td>
            </tr>
        `;
    });
}

function internalAlphaListText(value) {
    if (Array.isArray(value)) {
        return value.join("；");
    }

    return safeText(value, "--");
}

function renderInternalAlphaResearchProfiles(library) {
    const target = document.getElementById("internalAlphaResearchProfiles");

    if (!target) {
        return;
    }

    const rows = internalAlphaDefinitionRows(library)
        .filter(item => {
            return (
                item.factor_idea
                ||
                item.factor_logic
                ||
                item.where_it_works
                ||
                item.portfolio_use
                ||
                item.failure_modes
                ||
                item.migration_plan
                ||
                item.yaoheng_migration_plan
            );
        })
        .slice(0, 10);

    target.innerHTML = "";

    if (!rows.length) {
        target.innerHTML = `
            <div class="summary-item">
                暂无 Alpha 研究解释。后续需要从 Alpha 表达式中提取因子逻辑和适用环境。
            </div>
        `;

        return;
    }

    rows.forEach(item => {
        const migrationPlan = (
            item.yaoheng_migration_plan
            ||
            item.migration_plan
            ||
            "--"
        );

        target.innerHTML += `
            <div class="summary-item">
                <strong>${esc(item.name || item.research_name || item.alpha_id || "--")}</strong>
                <div class="muted-text">
                    ${esc(item.alpha_id || item.id || "--")}
                    ｜ ${esc(internalAlphaSourceText(item.source))}
                    ｜ ${esc(item.alpha_type || item.category || "--")}
                </div>

                <div>
                    <strong>因子逻辑：</strong>
                    ${esc(item.factor_idea || item.factor_logic || "--")}
                </div>

                <div>
                    <strong>适用位置：</strong>
                    ${esc(item.where_it_works || item.market_fit || "--")}
                </div>

                <div>
                    <strong>组合用途：</strong>
                    ${esc(item.portfolio_use || item.decision_role || "--")}
                </div>

                <div>
                    <strong>失效场景：</strong>
                    ${esc(internalAlphaListText(item.failure_modes || item.risk_notes))}
                </div>

                <div>
                    <strong>迁移计划：</strong>
                    ${esc(internalAlphaListText(migrationPlan))}
                </div>
            </div>
        `;
    });
}

function renderInternalAlphaSymbolScoreTable(library) {
    const table = document.getElementById("internalAlphaSymbolScoreTable");

    if (!table) {
        return;
    }

    const rows = internalAlphaSymbolScoreRows(library);

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="8">
                    暂无个股 Alpha 评分。可能是历史研究数据不足，或当前快照只包含 Alpha 定义。
                </td>
            </tr>
        `;

        return;
    }

    rows.slice(0, 80).forEach(item => {
        const returnValue = Number(item.period_return_pct ?? 0);
        const returnClass = returnValue >= 0 ? "green-text" : "red-text";

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(item.symbol || "--")}</strong>
                </td>

                <td>
                    <strong>${esc(internalAlphaNumberText(item.composite_score, 2))}</strong>
                </td>

                <td>
                    <span class="badge ${internalAlphaDirectionBadgeClass(item.grade)}">
                        ${esc(item.grade || "--")}
                    </span>
                </td>

                <td>
                    ${esc(item.trend || "--")}
                </td>

                <td class="${returnClass}">
                    ${esc(internalAlphaNumberText(item.period_return_pct, 2))}%
                </td>

                <td>
                    ${esc(internalAlphaNumberText(item.max_drawdown_pct, 2))}%
                </td>

                <td>
                    ${esc(internalAlphaNumberText(item.annualized_volatility_pct, 2))}%
                </td>

                <td>
                    ${esc(internalAlphaNumberText(item.recent_volume_ratio, 2))}
                </td>
            </tr>
        `;
    });
}

function renderInternalAlphaLibrary(data) {
    const panelExists = document.getElementById("internalAlphaLibraryMessage");

    if (!panelExists) {
        return;
    }

    if (!data || data.ok === false) {
        renderInternalAlphaLibraryEmpty(
            data?.message || "读取内部 Alpha 库失败。"
        );

        return;
    }

    const library = internalAlphaExtractLibrary(data);

    if (!library || Object.keys(library).length === 0) {
        renderInternalAlphaLibraryEmpty(
            "内部 Alpha 库返回为空。"
        );

        return;
    }

    renderInternalAlphaSummary(library, data);
    renderInternalAlphaSourceSummary(library);
    renderInternalAlphaDefinitionTable(library);
    renderInternalAlphaResearchProfiles(library);
    renderInternalAlphaSymbolScoreTable(library);
}

async function loadInternalAlphaLibrary() {
    const data = await fetchJsonSingleFlight(
        "/api/internal-alpha-library/latest",
        {
            timeoutMs: 90000
        }
    );

    renderInternalAlphaLibrary(data);
}

async function refreshInternalAlphaLibrary() {
    await runAdminAction("/api/internal-alpha-library/refresh", async () => {
        const data = await fetchAdminJson(
            "/api/internal-alpha-library/refresh?window_days=30&limit=100",
            {
                method: "POST",
                timeoutMs: 90000
            }
        );

        alert(data.message || "内部 Alpha 库刷新请求已完成");

        renderInternalAlphaLibrary(data);

        return data;
    });
}

const showViewBeforeInternalAlphaLibrary = showView;

showView = function(name, element) {
    showViewBeforeInternalAlphaLibrary(name, element);

    if (name === "internal-alpha-library") {
        loadInternalAlphaLibrary().catch(error => {
            console.error("内部 Alpha 库加载异常：", error);
        });
    }
};

window.addEventListener("DOMContentLoaded", () => {
    loadInternalAlphaLibrary().catch(error => {
        console.error("内部 Alpha 库初始化异常：", error);
    });

    scheduleSafeInterval(loadInternalAlphaLibrary, 120000);
});

/* === YAOHENG_RESEARCH_FOUNDATION_FRONTEND_START === */
/* ==========================================================
   最终研究基础设施展示层

   目的：
   1. 读取 /api/data-quality/latest 与 /api/data-quality/refresh。
   2. 读取 /api/alpha-idea-library/latest 与 /api/alpha-idea-library/refresh。
   3. 读取 /api/alpha-forward-tracker/latest、/api/alpha-forward-tracker/due
      与 /api/alpha-forward-tracker/refresh。
   4. 渲染“研究基础设施”页面。
   5. 不删除、不替换现有市场主线、决策中心、组合仓位、模拟持仓和内部 Alpha 库逻辑。
   ========================================================== */

function researchFoundationArray(value) {
    return Array.isArray(value) ? value : [];
}

function researchFoundationObject(value) {
    return (
        value
        &&
        typeof value === "object"
        &&
        !Array.isArray(value)
    )
        ? value
        : {};
}

function researchFoundationNumberText(value, digits = 2) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toFixed(digits);
}

function researchFoundationPercentText(value, digits = 1) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    if (number <= 1 && number >= 0) {
        return `${(number * 100).toFixed(digits)}%`;
    }

    return `${number.toFixed(digits)}%`;
}

function researchFoundationBoolText(value) {
    return value === true ? "是" : "否";
}

function researchFoundationBoolBadgeClass(value) {
    return value === true ? "green" : "blue";
}

function researchFoundationGradeBadgeClass(value) {
    const text = String(value || "").toUpperCase();

    if (text === "A") {
        return "green";
    }

    if (text === "B") {
        return "blue";
    }

    if (text === "C") {
        return "amber";
    }

    if (text === "D" || text === "F") {
        return "red";
    }

    return "purple";
}

function researchFoundationStatusBadgeClass(value) {
    const text = String(value || "");

    if (
        text.includes("ready")
        ||
        text.includes("可")
        ||
        text.includes("已")
        ||
        text.includes("pending")
    ) {
        return "green";
    }

    if (
        text.includes("needs")
        ||
        text.includes("等待")
        ||
        text.includes("观察")
    ) {
        return "amber";
    }

    if (
        text.includes("failed")
        ||
        text.includes("失败")
        ||
        text.includes("过期")
    ) {
        return "red";
    }

    return "blue";
}

function researchFoundationExtractDataQuality(data) {
    if (
        data
        &&
        data.data_quality
        &&
        typeof data.data_quality === "object"
    ) {
        return data.data_quality;
    }

    return data || {};
}

function researchFoundationExtractAlphaIdeas(data) {
    if (
        data
        &&
        data.alpha_idea_library
        &&
        typeof data.alpha_idea_library === "object"
    ) {
        return data.alpha_idea_library;
    }

    if (
        data
        &&
        data.idea_library
        &&
        typeof data.idea_library === "object"
    ) {
        return data.idea_library;
    }

    return data || {};
}

function researchFoundationExtractForwardTracker(data) {
    if (
        data
        &&
        data.alpha_forward_tracker
        &&
        typeof data.alpha_forward_tracker === "object"
    ) {
        return data.alpha_forward_tracker;
    }

    if (
        data
        &&
        data.forward_tracker
        &&
        typeof data.forward_tracker === "object"
    ) {
        return data.forward_tracker;
    }

    return data || {};
}

function researchFoundationRowsFromPayload(payload) {
    const candidates = [
        payload.rows,
        payload.top_rows,
        payload.items,
        payload.symbols,
        payload.alpha_ideas,
        payload.ideas,
        payload.tasks,
        payload.observations,
        payload.due_tasks,
        payload.due_observations
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return [];
}

function renderDataQualityEmpty(message) {
    setText(
        "dataQualityMessage",
        `状态：${message || "等待数据质量扫描结果"}`
    );

    setText(
        "dataQualityGeneratedAt",
        "最近扫描时间：--"
    );

    const table = document.getElementById("dataQualityTable");

    if (table) {
        table.innerHTML = `
            <tr>
                <td colspan="9">
                    ${esc(message || "暂无数据质量结果。")}
                </td>
            </tr>
        `;
    }
}

function renderDataQuality(data) {
    const payload = researchFoundationExtractDataQuality(data);

    if (!payload || payload.ok === false || Object.keys(payload).length === 0) {
        renderDataQualityEmpty(
            payload?.message || data?.message || "读取数据质量扫描结果失败。"
        );

        return;
    }

    const summary = researchFoundationObject(payload.summary);
    const rows = researchFoundationRowsFromPayload(payload);
    const table = document.getElementById("dataQualityTable");

    setText(
        "dataQualityMessage",
        `状态：${payload.message || data.message || "数据质量扫描结果读取成功"}`
    );

    setText(
        "dataQualityGeneratedAt",
        `最近扫描时间：${friendlyTime(payload.generated_at, "--")}`
    );

    setText(
        "dataQualitySymbolCount",
        summary.symbol_count ?? rows.length
    );

    setText(
        "dataQualityBacktestReadyCount",
        summary.backtest_ready_count ?? 0
    );

    setText(
        "dataQualityAlphaScoringReadyCount",
        summary.alpha_scoring_ready_count ?? 0
    );

    setText(
        "dataQualityAverageScore",
        researchFoundationNumberText(summary.average_quality_score, 2)
    );

    setText(
        "dataQualityAverageCoverage",
        researchFoundationPercentText(summary.average_coverage_ratio, 1)
    );

    if (!table) {
        return;
    }

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="9">
                    暂无股票级数据质量明细。
                </td>
            </tr>
        `;

        return;
    }

    rows.slice(0, 120).forEach(item => {
        const grade = item.quality_grade || item.grade || "--";

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(item.symbol || "--")}</strong>
                </td>

                <td>
                    <span class="badge ${researchFoundationGradeBadgeClass(grade)}">
                        ${esc(grade)}
                    </span>
                </td>

                <td>
                    <strong>${esc(researchFoundationNumberText(item.quality_score, 2))}</strong>
                </td>

                <td>
                    ${esc(item.row_count ?? item.rows ?? "--")}
                </td>

                <td>
                    ${esc(researchFoundationPercentText(item.coverage_ratio, 1))}
                </td>

                <td>
                    ${esc(item.unique_trading_days ?? item.trading_days ?? "--")}
                </td>

                <td>
                    ${esc(researchFoundationNumberText(item.data_age_days, 2))}
                </td>

                <td>
                    <span class="badge ${researchFoundationBoolBadgeClass(item.usable_for_alpha_scoring)}">
                        ${esc(researchFoundationBoolText(item.usable_for_alpha_scoring))}
                    </span>
                </td>

                <td>
                    <span class="badge ${researchFoundationBoolBadgeClass(item.usable_for_backtest)}">
                        ${esc(researchFoundationBoolText(item.usable_for_backtest))}
                    </span>
                    <div class="muted-text">
                        ${esc(researchFoundationArray(item.warnings).join("；") || item.warning || "--")}
                    </div>
                </td>
            </tr>
        `;
    });
}

function renderAlphaIdeaLibraryEmpty(message) {
    setText(
        "alphaIdeaLibraryMessage",
        `状态：${message || "等待 Alpha 候选思路库"}`
    );

    setText(
        "alphaIdeaLibraryGeneratedAt",
        "最近生成时间：--"
    );

    const table = document.getElementById("alphaIdeaLibraryTable");

    if (table) {
        table.innerHTML = `
            <tr>
                <td colspan="10">
                    ${esc(message || "暂无 Alpha 候选思路。")}
                </td>
            </tr>
        `;
    }
}

function renderAlphaIdeaLibrary(data) {
    const payload = researchFoundationExtractAlphaIdeas(data);

    if (!payload || payload.ok === false || Object.keys(payload).length === 0) {
        renderAlphaIdeaLibraryEmpty(
            payload?.message || data?.message || "读取 Alpha 候选思路库失败。"
        );

        return;
    }

    const summary = researchFoundationObject(payload.summary);
    const rows = researchFoundationRowsFromPayload(payload);
    const table = document.getElementById("alphaIdeaLibraryTable");

    setText(
        "alphaIdeaLibraryMessage",
        `状态：${payload.message || data.message || "Alpha 候选思路库读取成功"}`
    );

    setText(
        "alphaIdeaLibraryGeneratedAt",
        `最近生成时间：${friendlyTime(payload.generated_at, "--")}`
    );

    setText(
        "alphaIdeaCount",
        summary.alpha_idea_count ?? rows.length
    );

    setText(
        "alphaIdeaCanComputeCount",
        summary.can_compute_count ?? 0
    );

    setText(
        "alphaIdeaCanBacktestCount",
        summary.can_backtest_count ?? 0
    );

    setText(
        "alphaIdeaCanForwardTestCount",
        summary.can_forward_test_now_count ?? summary.can_forward_test_count ?? 0
    );

    setText(
        "alphaIdeaNeedsMoreHistoryCount",
        summary.needs_more_history ?? summary.needs_more_history_count ?? 0
    );

    if (!table) {
        return;
    }

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="10">
                    暂无 Alpha 候选思路。请先刷新 Alpha 候选思路库。
                </td>
            </tr>
        `;

        return;
    }

    rows.slice(0, 150).forEach(item => {
        const status = item.status || item.compute_status || "--";

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(item.alpha_id || item.id || "--")}</strong>
                </td>

                <td>
                    ${esc(item.name || item.alpha_name || "--")}
                </td>

                <td>
                    <span class="badge ${internalAlphaDirectionBadgeClass(item.category || item.alpha_type)}">
                        ${esc(item.category || item.alpha_type || "--")}
                    </span>
                </td>

                <td>
                    ${esc(item.strategy_module || item.module || "--")}
                </td>

                <td>
                    <span class="badge ${researchFoundationStatusBadgeClass(status)}">
                        ${esc(status)}
                    </span>
                </td>

                <td>
                    ${esc(item.priority ?? "--")}
                </td>

                <td>
                    <span class="badge ${researchFoundationBoolBadgeClass(item.can_compute_now)}">
                        ${esc(researchFoundationBoolText(item.can_compute_now))}
                    </span>
                </td>

                <td>
                    <span class="badge ${researchFoundationBoolBadgeClass(item.can_backtest_now)}">
                        ${esc(researchFoundationBoolText(item.can_backtest_now))}
                    </span>
                </td>

                <td>
                    <span class="badge ${researchFoundationBoolBadgeClass(item.can_forward_test_now)}">
                        ${esc(researchFoundationBoolText(item.can_forward_test_now))}
                    </span>
                </td>

                <td class="expr">
                    ${esc(
                        item.description
                        || item.factor_idea
                        || item.expected_edge
                        || item.formula_hint
                        || "--"
                    )}
                    <div class="muted-text">
                        标的：${esc(researchFoundationArray(item.symbols).join(" / ") || item.benchmark_symbol || item.symbol || "--")}
                    </div>
                </td>
            </tr>
        `;
    });
}

function renderAlphaForwardTrackerEmpty(message) {
    setText(
        "alphaForwardTrackerMessage",
        `状态：${message || "等待 Alpha forward test 观察任务"}`
    );

    setText(
        "alphaForwardTrackerGeneratedAt",
        "最近生成时间：--"
    );

    const table = document.getElementById("alphaForwardTrackerTable");

    if (table) {
        table.innerHTML = `
            <tr>
                <td colspan="10">
                    ${esc(message || "暂无 Alpha forward test 观察任务。")}
                </td>
            </tr>
        `;
    }
}

function alphaForwardRows(latestPayload, duePayload) {
    const latestRows = researchFoundationRowsFromPayload(latestPayload);
    const dueRows = researchFoundationRowsFromPayload(duePayload);

    if (dueRows.length) {
        return dueRows;
    }

    return latestRows;
}

function renderAlphaForwardTracker(latestData, dueData) {
    const payload = researchFoundationExtractForwardTracker(latestData);
    const duePayload = researchFoundationExtractForwardTracker(dueData);

    if (!payload || payload.ok === false || Object.keys(payload).length === 0) {
        renderAlphaForwardTrackerEmpty(
            payload?.message || latestData?.message || "读取 Alpha forward tracker 失败。"
        );

        return;
    }

    const summary = researchFoundationObject(payload.summary);
    const rows = alphaForwardRows(payload, duePayload);
    const table = document.getElementById("alphaForwardTrackerTable");

    setText(
        "alphaForwardTrackerMessage",
        `状态：${payload.message || latestData.message || "Alpha forward test 观察任务读取成功"}`
        + ` ｜ 到期待复盘：${researchFoundationRowsFromPayload(duePayload).length}`
    );

    setText(
        "alphaForwardTrackerGeneratedAt",
        `最近生成时间：${friendlyTime(payload.generated_at, "--")}`
    );

    setText(
        "alphaForwardTaskCount",
        summary.task_count ?? rows.length
    );

    setText(
        "alphaForwardObservationCount",
        summary.observation_count ?? 0
    );

    setText(
        "alphaForwardPendingCount",
        summary.pending_observation_count ?? summary.pending_count ?? 0
    );

    setText(
        "alphaForwardDueCount",
        researchFoundationRowsFromPayload(duePayload).length
    );

    if (!table) {
        return;
    }

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="10">
                    暂无可展示的 forward test 观察任务。
                </td>
            </tr>
        `;

        return;
    }

    rows.slice(0, 150).forEach(item => {
        const status = item.status || item.result_status || "--";

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(item.alpha_id || item.id || "--")}</strong>
                </td>

                <td>
                    ${esc(item.alpha_name || item.name || "--")}
                </td>

                <td>
                    <strong>${esc(item.symbol || item.benchmark_symbol || "--")}</strong>
                </td>

                <td>
                    ${esc(item.horizon_days ?? item.horizon ?? "--")} 天
                </td>

                <td>
                    ${esc(friendlyTime(item.observation_date || item.created_at, "--"))}
                </td>

                <td>
                    ${esc(friendlyTime(item.due_date || item.review_date, "--"))}
                </td>

                <td>
                    <span class="badge ${researchFoundationStatusBadgeClass(status)}">
                        ${esc(status)}
                    </span>
                </td>

                <td>
                    ${esc(researchFoundationNumberText(item.entry_price, 2))}
                </td>

                <td>
                    ${esc(researchFoundationNumberText(item.result_return_pct ?? item.actual_return_pct, 2))}%
                </td>

                <td class="expr">
                    ${esc(item.expected_edge || item.result_message || item.notes || "--")}
                </td>
            </tr>
        `;
    });
}

async function loadResearchFoundation() {
    const [
        dataQualityData,
        alphaIdeaData,
        alphaForwardData,
        alphaForwardDueData
    ] = await Promise.all([
        fetchJsonSingleFlight(
            "/api/data-quality/latest",
            {
                timeoutMs: 90000
            }
        ),

        fetchJsonSingleFlight(
            "/api/alpha-idea-library/latest",
            {
                timeoutMs: 90000
            }
        ),

        fetchJsonSingleFlight(
            "/api/alpha-forward-tracker/latest",
            {
                timeoutMs: 90000
            }
        ),

        fetchJsonSingleFlight(
            "/api/alpha-forward-tracker/due",
            {
                timeoutMs: 90000
            }
        )
    ]);

    renderDataQuality(dataQualityData);
    renderAlphaIdeaLibrary(alphaIdeaData);
    renderAlphaForwardTracker(alphaForwardData, alphaForwardDueData);
}

async function refreshDataQuality() {
    await runAdminAction("/api/data-quality/refresh", async () => {
        const data = await fetchAdminJson(
            "/api/data-quality/refresh",
            {
                method: "POST",
                timeoutMs: 120000
            }
        );

        alert(data.message || "数据质量扫描刷新请求已完成");

        renderDataQuality(data);

        return data;
    });
}

async function refreshAlphaIdeaLibrary() {
    await runAdminAction("/api/alpha-idea-library/refresh", async () => {
        const data = await fetchAdminJson(
            "/api/alpha-idea-library/refresh",
            {
                method: "POST",
                timeoutMs: 120000
            }
        );

        alert(data.message || "Alpha 候选思路库刷新请求已完成");

        renderAlphaIdeaLibrary(data);

        return data;
    });
}

async function refreshAlphaForwardTracker() {
    await runAdminAction("/api/alpha-forward-tracker/refresh", async () => {
        const data = await fetchAdminJson(
            "/api/alpha-forward-tracker/refresh",
            {
                method: "POST",
                timeoutMs: 120000
            }
        );

        alert(data.message || "Alpha forward test 观察任务刷新请求已完成");

        await loadResearchFoundation();

        return data;
    });
}

async function refreshResearchFoundation() {
    await runAdminAction("/api/research-foundation/refresh-all", async () => {
        const [
            dataQualityData,
            alphaIdeaData,
            alphaForwardData
        ] = await Promise.all([
            fetchAdminJson(
                "/api/data-quality/refresh",
                {
                    method: "POST",
                    timeoutMs: 120000
                }
            ),

            fetchAdminJson(
                "/api/alpha-idea-library/refresh",
                {
                    method: "POST",
                    timeoutMs: 120000
                }
            ),

            fetchAdminJson(
                "/api/alpha-forward-tracker/refresh",
                {
                    method: "POST",
                    timeoutMs: 120000
                }
            )
        ]);

        renderDataQuality(dataQualityData);
        renderAlphaIdeaLibrary(alphaIdeaData);

        await loadResearchFoundation();

        alert("研究基础设施刷新请求已完成");

        return {
            ok:
                dataQualityData.ok !== false
                &&
                alphaIdeaData.ok !== false
                &&
                alphaForwardData.ok !== false,

            message:
                "研究基础设施刷新请求已完成"
        };
    });
}

const showViewBeforeResearchFoundation = showView;

showView = function(name, element) {
    showViewBeforeResearchFoundation(name, element);

    if (name === "research-foundation") {
        loadResearchFoundation().catch(error => {
            console.error("研究基础设施加载异常：", error);
        });
    }
};

window.addEventListener("DOMContentLoaded", () => {
    loadResearchFoundation().catch(error => {
        console.error("研究基础设施初始化异常：", error);
    });

    scheduleSafeInterval(loadResearchFoundation, 120000);
});

/* === YAOHENG_RESEARCH_FOUNDATION_FRONTEND_END === */
/* ==========================================================
   最终内部 Alpha 回测验证展示层

   目的：
   1. 读取 /api/internal-alpha-backtest/latest。
   2. 在“我的 Alpha 库”页面展示内部 Alpha 回测结果。
   3. 支持手动刷新 /api/internal-alpha-backtest/refresh。
   4. 不删除、不替换原有内部 Alpha 库、决策中心、组合仓位和市场主线逻辑。
   ========================================================== */

function internalAlphaBacktestObject(value) {
    return (
        value
        &&
        typeof value === "object"
        &&
        !Array.isArray(value)
    )
        ? value
        : {};
}

function internalAlphaBacktestArray(value) {
    return Array.isArray(value) ? value : [];
}

function internalAlphaBacktestNumberText(value, digits = 4) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toFixed(digits);
}

function internalAlphaBacktestPctText(value, digits = 4) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return `${number.toFixed(digits)}%`;
}

function internalAlphaBacktestStatusText(value) {
    const text = String(value || "");

    if (text === "backtest_ready") {
        return "回测可用";
    }

    if (text === "needs_more_history") {
        return "需要更多历史";
    }

    if (text === "needs_alpha_improvement") {
        return "需要优化 Alpha";
    }

    if (text === "not_ready") {
        return "暂未可用";
    }

    return text || "--";
}

function internalAlphaBacktestStatusBadgeClass(value) {
    const text = String(value || "");

    if (text === "backtest_ready") {
        return "green";
    }

    if (text === "needs_more_history") {
        return "amber";
    }

    if (text === "needs_alpha_improvement") {
        return "red";
    }

    if (text === "not_ready") {
        return "amber";
    }

    return "blue";
}

function internalAlphaBacktestReadyHorizonsText(value) {
    const rows = internalAlphaBacktestArray(value);

    if (!rows.length) {
        return "--";
    }

    return rows
        .map(item => `${item}D`)
        .join(" / ");
}

function internalAlphaBacktestExtractReport(data) {
    if (
        data
        &&
        data.backtest
        &&
        typeof data.backtest === "object"
    ) {
        return data.backtest;
    }

    return data || {};
}

function internalAlphaBacktestRenderEmpty(message) {
    setText(
        "internalAlphaBacktestMessage",
        `状态：${message || "等待内部 Alpha 回测结果"}`
    );

    setText(
        "internalAlphaBacktestGeneratedAt",
        "最近回测时间：--"
    );

    setText(
        "internalAlphaBacktestOverallStatus",
        "--"
    );

    setText(
        "internalAlphaBacktestReadyHorizons",
        "--"
    );

    setText(
        "internalAlphaBacktestBestHorizon",
        "--"
    );

    setText(
        "internalAlphaBacktestProcessedDates",
        "0"
    );

    setText(
        "internalAlphaBacktestMinuteRows",
        "0"
    );

    setText(
        "internalAlphaBacktestSymbolCount",
        "0"
    );

    setText(
        "internalAlphaBacktestAvailableDates",
        "0"
    );

    setText(
        "internalAlphaBacktestVersion",
        "--"
    );

    const summaryBox = document.getElementById("internalAlphaBacktestSummary");

    if (summaryBox) {
        summaryBox.innerHTML = `
            <div class="summary-item">
                ${esc(message || "等待内部 Alpha 回测结果。")}
            </div>
        `;
    }

    const table = document.getElementById("internalAlphaBacktestHorizonTable");

    if (table) {
        table.innerHTML = `
            <tr>
                <td colspan="9">
                    ${esc(message || "暂无内部 Alpha 回测结果。")}
                </td>
            </tr>
        `;
    }

    const reasons = document.getElementById("internalAlphaBacktestReasons");

    if (reasons) {
        reasons.innerHTML = `
            <div class="summary-item">
                ${esc(message || "等待回测可用性判断。")}
            </div>
        `;
    }
}

function renderInternalAlphaBacktestSummary(report, data) {
    const summary = internalAlphaBacktestObject(report.summary);
    const dataSummary = internalAlphaBacktestObject(report.data_summary);

    setText(
        "internalAlphaBacktestMessage",
        `状态：${data.message || report.message || "内部 Alpha 回测报告读取成功"}`
        + ` ｜ 来源：${data.from_cache ? "缓存" : "实时生成"}`
        + ` ｜ 版本：${report.module_version || "--"}`
    );

    setText(
        "internalAlphaBacktestGeneratedAt",
        `最近回测时间：${friendlyTime(report.generated_at, "--")}`
    );

    const statusElement = document.getElementById("internalAlphaBacktestOverallStatus");

    if (statusElement) {
        statusElement.innerHTML = `
            <span class="badge ${internalAlphaBacktestStatusBadgeClass(summary.overall_status)}">
                ${esc(internalAlphaBacktestStatusText(summary.overall_status))}
            </span>
        `;
    }

    setText(
        "internalAlphaBacktestReadyHorizons",
        internalAlphaBacktestReadyHorizonsText(summary.ready_horizons)
    );

    setText(
        "internalAlphaBacktestBestHorizon",
        summary.best_horizon
            ? `${summary.best_horizon}D`
            : "--"
    );

    setText(
        "internalAlphaBacktestProcessedDates",
        dataSummary.processed_dates ?? 0
    );

    setText(
        "internalAlphaBacktestMinuteRows",
        dataSummary.minute_row_count ?? 0
    );

    setText(
        "internalAlphaBacktestSymbolCount",
        dataSummary.symbol_count ?? 0
    );

    setText(
        "internalAlphaBacktestAvailableDates",
        dataSummary.available_dates ?? 0
    );

    setText(
        "internalAlphaBacktestVersion",
        report.module_version || "--"
    );

    const summaryBox = document.getElementById("internalAlphaBacktestSummary");

    if (!summaryBox) {
        return;
    }

    summaryBox.innerHTML = `
        <div class="summary-item">
            <strong>总体状态</strong>：
            ${esc(internalAlphaBacktestStatusText(summary.overall_status))}
            ｜ 可用周期 ${esc(internalAlphaBacktestReadyHorizonsText(summary.ready_horizons))}
            ｜ 最优周期 ${esc(summary.best_horizon || "--")}D
        </div>

        <div class="summary-item">
            <strong>研究结论</strong>：
            ${esc(summary.research_note || "--")}
        </div>

        <div class="summary-item">
            <strong>数据基础</strong>：
            股票 ${esc(dataSummary.symbol_count ?? 0)} 只
            ｜ 分钟线 ${esc(dataSummary.minute_row_count ?? 0)} 条
            ｜ 可用历史日期 ${esc(dataSummary.available_dates ?? 0)}
            ｜ 实际计算日期 ${esc(dataSummary.processed_dates ?? 0)}
        </div>
    `;
}

function renderInternalAlphaBacktestHorizonTable(report) {
    const table = document.getElementById("internalAlphaBacktestHorizonTable");

    if (!table) {
        return;
    }

    const horizons = internalAlphaBacktestObject(report.horizons);
    const rows = Object.entries(horizons);

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="9">
                    当前回测报告没有分周期结果。
                </td>
            </tr>
        `;

        return;
    }

    rows.forEach(([horizon, item]) => {
        const bucket = internalAlphaBacktestObject(item.bucket_summary);
        const top = internalAlphaBacktestObject(bucket.top_score_group);
        const bottom = internalAlphaBacktestObject(bucket.bottom_score_group);
        const correlations = internalAlphaBacktestObject(item.alpha_correlations);
        const composite = internalAlphaBacktestObject(correlations.YAOHENG_COMPOSITE_SCORE);
        const dailyIc = internalAlphaBacktestObject(item.ic_by_date_summary);
        const readiness = internalAlphaBacktestObject(item.readiness);

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(horizon)}D</strong>
                </td>

                <td>
                    ${esc(bucket.sample_count ?? 0)}
                </td>

                <td>
                    ${esc(bucket.effective_date_count ?? 0)}
                </td>

                <td>
                    ${esc(internalAlphaBacktestPctText(top.average_excess_return_pct))}
                    <div class="muted-text">
                        胜率 ${esc(internalAlphaBacktestPctText(top.excess_positive_rate_pct, 2))}
                    </div>
                </td>

                <td>
                    ${esc(internalAlphaBacktestPctText(bottom.average_excess_return_pct))}
                    <div class="muted-text">
                        胜率 ${esc(internalAlphaBacktestPctText(bottom.excess_positive_rate_pct, 2))}
                    </div>
                </td>

                <td>
                    <strong>
                        ${esc(internalAlphaBacktestPctText(bucket.top_minus_bottom_excess_return_pct))}
                    </strong>
                </td>

                <td>
                    ${esc(internalAlphaBacktestNumberText(composite.spearman_rank_ic_excess_return, 4))}
                    <div class="muted-text">
                        Pearson ${esc(internalAlphaBacktestNumberText(composite.pearson_ic_excess_return, 4))}
                    </div>
                </td>

                <td>
                    ${esc(internalAlphaBacktestNumberText(dailyIc.average_daily_spearman_rank_ic_excess_return, 4))}
                    <div class="muted-text">
                        正差日期 ${esc(internalAlphaBacktestPctText(dailyIc.positive_spread_date_rate_pct, 2))}
                    </div>
                </td>

                <td>
                    <span class="badge ${internalAlphaBacktestStatusBadgeClass(readiness.status)}">
                        ${esc(internalAlphaBacktestStatusText(readiness.status))}
                    </span>
                    <div class="muted-text">
                        ${esc(readiness.suggested_action || "--")}
                    </div>
                </td>
            </tr>
        `;
    });
}

function renderInternalAlphaBacktestReasons(report) {
    const target = document.getElementById("internalAlphaBacktestReasons");

    if (!target) {
        return;
    }

    const horizons = internalAlphaBacktestObject(report.horizons);
    const rows = Object.entries(horizons);

    target.innerHTML = "";

    if (!rows.length) {
        target.innerHTML = `
            <div class="summary-item">
                暂无分周期可用性判断。
            </div>
        `;

        return;
    }

    let hasReason = false;

    rows.forEach(([horizon, item]) => {
        const readiness = internalAlphaBacktestObject(item.readiness);
        const reasons = internalAlphaBacktestArray(readiness.reasons);

        if (!reasons.length) {
            target.innerHTML += `
                <div class="summary-item">
                    <strong>${esc(horizon)}D</strong>：
                    ${esc(internalAlphaBacktestStatusText(readiness.status))}
                    ｜ ${esc(readiness.suggested_action || "暂无额外原因")}
                </div>
            `;
            return;
        }

        hasReason = true;

        target.innerHTML += `
            <div class="summary-item">
                <strong>${esc(horizon)}D 未通过原因</strong>：
                ${reasons.map(item => esc(item)).join("；")}
            </div>
        `;
    });

    if (!hasReason) {
        target.innerHTML += `
            <div class="summary-item">
                当前可用周期没有未通过原因。仍需继续通过 forward test 观察稳定性。
            </div>
        `;
    }
}

function renderInternalAlphaBacktest(data) {
    const panelExists = document.getElementById("internalAlphaBacktestMessage");

    if (!panelExists) {
        return;
    }

    if (!data || data.ok === false) {
        renderInternalAlphaBacktestEmpty(
            data?.message || "读取内部 Alpha 回测失败。"
        );

        return;
    }

    const report = internalAlphaBacktestExtractReport(data);

    if (!report || Object.keys(report).length === 0) {
        renderInternalAlphaBacktestEmpty(
            "内部 Alpha 回测报告为空。"
        );

        return;
    }

    renderInternalAlphaBacktestSummary(report, data);
    renderInternalAlphaBacktestHorizonTable(report);
    renderInternalAlphaBacktestReasons(report);
}

async function loadInternalAlphaBacktest() {
    const data = await fetchJsonSingleFlight(
        "/api/internal-alpha-backtest/latest",
        {
            timeoutMs: 90000
        }
    );

    renderInternalAlphaBacktest(data);
}

async function refreshInternalAlphaBacktest() {
    await runAdminAction("/api/internal-alpha-backtest/refresh", async () => {
        const data = await fetchAdminJson(
            "/api/internal-alpha-backtest/refresh",
            {
                method: "POST",
                timeoutMs: 180000
            }
        );

        alert(data.message || "内部 Alpha 回测刷新请求已完成");

        renderInternalAlphaBacktest(data);

        return data;
    });
}

const showViewBeforeInternalAlphaBacktest = showView;

showView = function(name, element) {
    showViewBeforeInternalAlphaBacktest(name, element);

    if (name === "internal-alpha-library") {
        loadInternalAlphaBacktest().catch(error => {
            console.error("内部 Alpha 回测加载异常：", error);
        });
    }
};

window.addEventListener("DOMContentLoaded", () => {
    loadInternalAlphaBacktest().catch(error => {
        console.error("内部 Alpha 回测初始化异常：", error);
    });

    scheduleSafeInterval(loadInternalAlphaBacktest, 180000);
});
/* ==========================================================
   全局中英文语言选择层

   目的：
   1. 页面首次打开时弹出语言选择窗口。
   2. 支持中文 / English 两种模式。
   3. 不改后端接口，不影响现有研究逻辑。
   4. English 模式用于对外展示、英国公司申请和项目演示。
   ========================================================== */

const YH_LANGUAGE_STORAGE_KEY = "yaoheng_dashboard_language";
let yhLanguageObserverStarted = false;
let yhLanguageApplying = false;

const YH_TRANSLATION_MAP = {
    "曜衡": "YaoHeng",
    "AI 投研台": "AI Research Terminal",
    "曜衡 AI 投研台": "YaoHeng AI Research Terminal",
    "面向美股研究的行情观察、市场信号、Alpha 筛选与模拟分析平台": "A US equity research simulation platform for market monitoring, signals, Alpha screening and portfolio research.",

    "研究模拟用途：实盘交易禁用": "Research simulation only: live trading disabled",
    "RESEARCH ONLY": "RESEARCH ONLY",

    "总览": "Overview",
    "市场研究": "Market Research",
    "市场观察": "Market Watch",
    "市场信号": "Market Signals",
    "历史数据": "Historical Data",
    "历史研究": "Historical Research",
    "投研决策": "Research Decision",
    "决策中心": "Decision Center",
    "盘中决策": "Intraday Decision",
    "Alpha 研究": "Alpha Research",
    "我的 Alpha 库": "My Alpha Library",
    "研究基础设施": "Research Infrastructure",
    "Alpha 生成器": "Alpha Generator",
    "候选扫描器": "Candidate Scanner",
    "Alpha 变异器": "Alpha Mutator",
    "Alpha 列表": "Alpha List",
    "simulation 队列": "Simulation Queue",
    "模拟系统": "Simulation System",
    "模拟持仓": "Simulated Portfolio",
    "模拟引擎": "Simulation Engine",
    "系统管理": "System Management",
    "存储管理": "Storage Management",

    "流水线总控制": "Pipeline Control",
    "启动完整流水线": "Start Full Pipeline",
    "暂停完整流水线": "Pause Full Pipeline",
    "流水线：已暂停": "Pipeline: Paused",
    "程序运行时长": "Uptime",
    "Alpha 工厂轮数": "Alpha Factory Rounds",
    "自动变异轮数": "Auto Mutation Rounds",
    "候选扫描轮数": "Candidate Scanner Rounds",
    "累计生成数": "Generated Total",
    "simulation 入队数": "Simulation Enqueued",
    "simulation 成功数": "Simulation Success",
    "等待重试数": "Waiting Retry",
    "Brain 连接状态": "Brain Connection",
    "未连接": "Disconnected",
    "连接 Brain": "Connect Brain",
    "模块运行状态": "Module Runtime Status",
    "本次启动统计": "Current Session Statistics",
    "模块": "Module",
    "轮数": "Rounds",
    "生成数": "Generated",
    "入队数": "Enqueued",
    "最近运行": "Latest Run",

    "Alpaca 行情状态": "Alpaca Market Data Status",
    "刷新行情": "Refresh Market Data",
    "市场主线热力图": "Market Theme Heatmap",
    "刷新主线热力图": "Refresh Theme Heatmap",
    "覆盖质量": "Coverage Quality",
    "行情归类率": "Market Mapping Ratio",
    "核心代表股覆盖率": "Core Representative Coverage",
    "重要未归类": "Important Unmapped",
    "代表股问题": "Representative Issues",
    "覆盖审计说明": "Coverage Audit Note",
    "细分板块": "Subsectors",
    "清除选择": "Clear Selection",
    "细分板块股票详情": "Subsector Stock Details",
    "市场观察池": "Market Watchlist",

    "已分析标的": "Analysed Symbols",
    "强势标的": "Strong Symbols",
    "弱势标的": "Weak Symbols",
    "高波动标的": "High-volatility Symbols",
    "接近日内高点": "Near Intraday High",
    "接近日内低点": "Near Intraday Low",
    "最近刷新": "Latest Refresh",
    "信号引擎": "Signal Engine",
    "市场信号引擎": "Market Signal Engine",
    "启动信号引擎": "Start Signal Engine",
    "暂停信号引擎": "Pause Signal Engine",
    "立即刷新信号": "Refresh Signals Now",
    "重点观察": "Key Watchlist",
    "市场信号列表": "Market Signal List",

    "历史分钟线自动补漏": "Automatic Historical Minute-bar Backfill",
    "市场信号快照存储": "Market Signal Snapshot Storage",
    "立即执行补漏": "Run Backfill Now",
    "刷新历史状态": "Refresh Historical Status",
    "立即保存快照": "Save Snapshot Now",
    "刷新最近快照": "Refresh Recent Snapshots",
    "最近信号快照": "Recent Signal Snapshots",
    "单只股票信号历史": "Single-symbol Signal History",
    "查询历史": "Query History",

    "每日研究模拟决策单": "Daily Research Simulation Decision Sheet",
    "手动刷新决策单": "Refresh Decision Sheet",
    "读取最新决策单": "Load Latest Decision Sheet",
    "综合主线判断": "Main Theme Decision",
    "组合仓位建议": "Portfolio Allocation Suggestion",
    "主题配置建议": "Theme Allocation Suggestion",
    "个股模拟仓位建议": "Stock-level Simulated Allocation",
    "组合风控约束": "Portfolio Risk Controls",
    "提前铺垫与模拟买入候选": "Early-positioning and Simulated Buy Candidates",
    "降低优先级与减仓观察": "Lower-priority and Reduce Watchlist",
    "风险提示": "Risk Warnings",
    "复盘计划": "Review Plan",

    "盘中实时决策叠加层": "Intraday Real-time Decision Overlay",
    "刷新盘中决策": "Refresh Intraday Decisions",
    "叠加层状态": "Overlay Status",
    "覆盖股票数": "Covered Symbols",
    "盘中增强": "Intraday Upgrade",
    "盘中降级": "Intraday Downgrade",
    "过期行情": "Stale Market Data",
    "模拟仓位总计": "Total Simulated Weight",
    "累计刷新次数": "Refresh Count",
    "最近刷新耗时": "Latest Refresh Time",
    "盘中决策控制": "Intraday Decision Controls",
    "启动盘中叠加层": "Start Intraday Overlay",
    "暂停盘中叠加层": "Pause Intraday Overlay",
    "立即刷新盘中决策": "Refresh Intraday Decision Now",
    "盘中决策列表": "Intraday Decision List",

    "内部 Alpha 回测验证": "Internal Alpha Backtest Validation",
    "刷新 Alpha 回测": "Refresh Alpha Backtest",
    "读取最新回测": "Load Latest Backtest",
    "最近回测时间：--": "Latest backtest time: --",
    "总体状态": "Overall Status",
    "可用周期": "Ready Horizons",
    "最优周期": "Best Horizon",
    "有效回测日期": "Effective Backtest Dates",
    "分钟线数量": "Minute-bar Rows",
    "覆盖股票数": "Covered Symbols",
    "可用历史日期": "Available Historical Dates",
    "回测版本": "Backtest Version",
    "回测结论": "Backtest Conclusion",
    "分周期回测表现": "Performance by Horizon",
    "回测未通过原因": "Backtest Rejection Reasons",
    "周期": "Horizon",
    "样本数": "Samples",
    "有效日期": "Effective Dates",
    "Top 平均超额": "Top Avg Excess",
    "Bottom 平均超额": "Bottom Avg Excess",
    "Top-Bottom 超额": "Top-Bottom Excess",
    "Rank IC": "Rank IC",
    "Daily Rank IC": "Daily Rank IC",
    "可用性": "Readiness",
    "回测可用": "Backtest Ready",
    "需要更多历史": "Needs More History",
    "需要优化 Alpha": "Needs Alpha Improvement",
    "暂未可用": "Not Ready",

    "Alpha 来源结构": "Alpha Source Structure",
    "Alpha 研究资产列表": "Alpha Research Asset List",
    "Alpha 研究解释": "Alpha Research Explanation",
    "当前个股 Alpha 评分": "Current Stock Alpha Scores",
    "Alpha 定义总数": "Total Alpha Definitions",
    "曜衡内部 Alpha": "YaoHeng Internal Alpha",
    "Brain Submitted Alpha": "Brain Submitted Alpha",
    "桥接候选": "Bridge Candidates",
    "个股 Alpha 评分": "Stock Alpha Scores",
    "可辅助决策": "Decision Support",
    "可辅助组合": "Portfolio Support",
    "研究模式": "Research Mode",

    "内部 Alpha 回测完成": "Internal Alpha backtest completed",
    "曜衡内部 Alpha 滚动回测完成": "YaoHeng internal Alpha rolling backtest completed",
    "来源：实时生成": "Source: live generated",
    "来源：缓存": "Source: cache",
    "版本：": "Version: ",
    "最近回测时间：": "Latest backtest time: ",
    "状态：": "Status: ",
    "总体状态：": "Overall status: ",
    "可用周期": "Ready horizons",
    "最优周期": "Best horizon",
    "研究结论": "Research conclusion",
    "数据基础": "Data foundation",
    "股票": "Stocks",
    "只": "",
    "条": "rows",
    "实际计算日期": "Processed dates",
    "至少一个周期通过初步回测，可进入 forward test 观察。": "At least one horizon has passed the preliminary backtest and can enter forward-test monitoring.",

    "读取最新数据": "Load Latest Data",
    "刷新三基础设施": "Refresh Research Foundation",
    "状态：等待加载": "Status: waiting to load",
    "最近更新时间：--": "Latest update: --",
    "数据覆盖票数": "Data-covered Symbols",
    "可做 Alpha 评分": "Alpha-scoring Ready",
    "可严格回测": "Strict-backtest Ready",
    "平均质量分": "Average Quality Score",
    "Alpha 候选总数": "Total Alpha Ideas",
    "当前可计算": "Currently Computable",
    "可前向观察": "Forward-test Ready",
    "仍需历史支撑": "Needs More History",
    "Forward 任务数": "Forward Tasks",
    "观察记录数": "Observation Records",
    "等待复盘": "Pending Review",
    "今日到期": "Due Today",

    "读取失败": "Load failed",
    "等待加载": "Waiting to load",
    "暂无记录": "No records",
    "暂无数据": "No data",
    "尚未生成": "Not generated yet",
    "读取成功": "Loaded successfully",
    "刷新请求已完成": "Refresh request completed",
    "处理中…": "Processing...",
    "操作已取消：未提供管理 Token": "Operation cancelled: no admin token provided",
    "管理 Token 无效或已经更新，请重新输入。": "The admin token is invalid or has been updated. Please enter it again.",
    "请输入曜衡投研台 ADMIN_TOKEN。": "Please enter the YaoHeng Research Terminal ADMIN_TOKEN.",
    "Token 仅保存在当前浏览器标签页中，关闭标签页后会自动清除。": "The token is stored only in the current browser tab and will be cleared when the tab is closed.",
    "请重新输入曜衡投研台 ADMIN_TOKEN。": "Please re-enter the YaoHeng Research Terminal ADMIN_TOKEN.",

    "是": "Yes",
    "否": "No",
    "运行中": "Running",
    "已暂停": "Paused",
    "空闲": "Idle",
    "未初始化": "Not initialized",
    "状态未知": "Unknown",
    "已连接": "Connected",
    "未认证": "Unauthenticated",
    "已认证": "Authenticated",
    "等待首次刷新": "Waiting for first refresh",
    "暂无异常": "No exception",
    "等待行情初始化": "Waiting for market data initialization",
    "模拟买入候选": "Simulated Buy Candidate",
    "提前铺垫": "Early Positioning",
    "持有观察": "Hold Watch",
    "减仓观察": "Reduce Watch",
    "暂时回避": "Avoid Temporarily",
    "偏强": "Bullish",
    "偏弱": "Bearish",
    "高波动": "High Volatility",
    "波动偏高": "Elevated Volatility",
    "短线转强": "Short-term Turning Strong",
    "短线转弱": "Short-term Turning Weak"
};

function yhGetLanguage() {
    try {
        return localStorage.getItem(YH_LANGUAGE_STORAGE_KEY) || "";
    } catch (error) {
        return "";
    }
}

function yhSetLanguage(language) {
    try {
        localStorage.setItem(YH_LANGUAGE_STORAGE_KEY, language);
    } catch (error) {
        console.warn("无法保存语言设置：", error);
    }
}

function yhTranslateExact(text) {
    if (!text) {
        return text;
    }

    const clean = String(text);

    if (YH_TRANSLATION_MAP[clean]) {
        return YH_TRANSLATION_MAP[clean];
    }

    let output = clean;

    Object.entries(YH_TRANSLATION_MAP)
        .sort((left, right) => right[0].length - left[0].length)
        .forEach(([zh, en]) => {
            if (zh && output.includes(zh)) {
                output = output.split(zh).join(en);
            }
        });

    return output;
}

function yhTranslateTextNode(node) {
    if (
        !node
        ||
        node.nodeType !== Node.TEXT_NODE
    ) {
        return;
    }

    const original = node.nodeValue;

    if (!original || !original.trim()) {
        return;
    }

    const leading = original.match(/^\s*/)?.[0] || "";
    const trailing = original.match(/\s*$/)?.[0] || "";
    const core = original.trim();

    const translated = yhTranslateExact(core);

    if (
        translated
        &&
        translated !== core
    ) {
        node.nodeValue = leading + translated + trailing;
    }
}

function yhTranslateAttributes(element) {
    if (
        !element
        ||
        element.nodeType !== Node.ELEMENT_NODE
    ) {
        return;
    }

    ["placeholder", "title", "aria-label", "value"].forEach(attribute => {
        if (!element.hasAttribute(attribute)) {
            return;
        }

        const value = element.getAttribute(attribute);
        const translated = yhTranslateExact(value);

        if (
            translated
            &&
            translated !== value
        ) {
            element.setAttribute(attribute, translated);
        }
    });
}

function yhTranslateElement(root) {
    const language = yhGetLanguage();

    if (language !== "en") {
        return;
    }

    if (!root) {
        return;
    }

    yhLanguageApplying = true;

    try {
        if (root.nodeType === Node.TEXT_NODE) {
            yhTranslateTextNode(root);
            return;
        }

        if (root.nodeType === Node.ELEMENT_NODE) {
            yhTranslateAttributes(root);
        }

        const walker = document.createTreeWalker(
            root,
            NodeFilter.SHOW_TEXT,
            {
                acceptNode(node) {
                    const parent = node.parentElement;

                    if (!parent) {
                        return NodeFilter.FILTER_REJECT;
                    }

                    const tagName = parent.tagName.toLowerCase();

                    if (
                        tagName === "script"
                        ||
                        tagName === "style"
                        ||
                        tagName === "textarea"
                    ) {
                        return NodeFilter.FILTER_REJECT;
                    }

                    return NodeFilter.FILTER_ACCEPT;
                }
            }
        );

        const nodes = [];

        while (walker.nextNode()) {
            nodes.push(walker.currentNode);
        }

        nodes.forEach(yhTranslateTextNode);

        if (root.querySelectorAll) {
            root.querySelectorAll("*").forEach(yhTranslateAttributes);
        }
    } finally {
        yhLanguageApplying = false;
    }
}

function yhApplyLanguage() {
    const language = yhGetLanguage();

    if (language === "en") {
        document.documentElement.lang = "en";
        yhTranslateElement(document.body);
    } else {
        document.documentElement.lang = "zh";
    }

    yhUpdateLanguageToggleButton();
}

function yhStartLanguageObserver() {
    if (yhLanguageObserverStarted) {
        return;
    }

    yhLanguageObserverStarted = true;

    const observer = new MutationObserver(mutations => {
        if (
            yhLanguageApplying
            ||
            yhGetLanguage() !== "en"
        ) {
            return;
        }

        mutations.forEach(mutation => {
            mutation.addedNodes.forEach(node => {
                yhTranslateElement(node);
            });

            if (
                mutation.type === "characterData"
                &&
                mutation.target
            ) {
                yhTranslateElement(mutation.target);
            }
        });
    });

    observer.observe(
        document.body,
        {
            childList: true,
            subtree: true,
            characterData: true
        }
    );
}

function yhCreateLanguageSelectorModal() {
    if (document.getElementById("yhLanguageSelectorModal")) {
        return;
    }

    const modal = document.createElement("div");
    modal.id = "yhLanguageSelectorModal";
    modal.style.position = "fixed";
    modal.style.inset = "0";
    modal.style.zIndex = "999999";
    modal.style.background = "rgba(15, 23, 42, 0.38)";
    modal.style.display = "flex";
    modal.style.alignItems = "center";
    modal.style.justifyContent = "center";
    modal.style.backdropFilter = "blur(6px)";

    modal.innerHTML = `
        <div style="
            width: min(460px, calc(100vw - 32px));
            background: white;
            border-radius: 20px;
            box-shadow: 0 24px 80px rgba(15, 23, 42, 0.28);
            padding: 28px;
            color: #111827;
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
        ">
            <div style="
                font-size: 24px;
                font-weight: 800;
                margin-bottom: 8px;
            ">
                选择界面语言 / Choose Language
            </div>

            <div style="
                font-size: 14px;
                line-height: 1.7;
                color: #4b5563;
                margin-bottom: 22px;
            ">
                请选择本次使用的界面语言。
            </div>

            <div style="
                display: grid;
                grid-template-columns: 1fr 1fr;
                gap: 12px;
            ">
                <button
                    id="yhLanguageZhButton"
                    type="button"
                    style="
                        border: 1px solid #d1d5db;
                        background: #f9fafb;
                        color: #111827;
                        border-radius: 14px;
                        padding: 16px;
                        font-size: 16px;
                        font-weight: 800;
                        cursor: pointer;
                    "
                >
                    中文
                </button>

                <button
                    id="yhLanguageEnButton"
                    type="button"
                    style="
                        border: 1px solid #4f46e5;
                        background: #4f46e5;
                        color: white;
                        border-radius: 14px;
                        padding: 16px;
                        font-size: 16px;
                        font-weight: 800;
                        cursor: pointer;
                    "
                >
                    English
                </button>
            </div>

            <div style="
                margin-top: 16px;
                font-size: 12px;
                color: #6b7280;
            ">
                之后可以通过页面右下角按钮切换语言。
            </div>
        </div>
    `;

    document.body.appendChild(modal);

    document.getElementById("yhLanguageZhButton")?.addEventListener("click", () => {
        yhSetLanguage("zh");
        modal.remove();
        window.location.reload();
    });

    document.getElementById("yhLanguageEnButton")?.addEventListener("click", () => {
        yhSetLanguage("en");
        modal.remove();
        yhApplyLanguage();
    });
}

function yhCreateLanguageToggleButton() {
    if (document.getElementById("yhLanguageToggleButton")) {
        return;
    }

    const button = document.createElement("button");
    button.id = "yhLanguageToggleButton";
    button.type = "button";
    button.style.position = "fixed";
    button.style.right = "18px";
    button.style.bottom = "18px";
    button.style.zIndex = "99999";
    button.style.border = "1px solid rgba(79, 70, 229, 0.32)";
    button.style.background = "rgba(255, 255, 255, 0.92)";
    button.style.color = "#312e81";
    button.style.borderRadius = "999px";
    button.style.padding = "10px 14px";
    button.style.fontSize = "13px";
    button.style.fontWeight = "800";
    button.style.boxShadow = "0 12px 30px rgba(15, 23, 42, 0.18)";
    button.style.cursor = "pointer";
    button.style.backdropFilter = "blur(8px)";

    button.addEventListener("click", () => {
        const current = yhGetLanguage() || "zh";
        const next = current === "en" ? "zh" : "en";

        yhSetLanguage(next);

        if (next === "zh") {
            window.location.reload();
            return;
        }

        yhApplyLanguage();
    });

    document.body.appendChild(button);
    yhUpdateLanguageToggleButton();
}

function yhUpdateLanguageToggleButton() {
    const button = document.getElementById("yhLanguageToggleButton");

    if (!button) {
        return;
    }

    const language = yhGetLanguage() || "zh";

    button.innerText = language === "en"
        ? "中文 / EN"
        : "中文 / EN";
}

window.addEventListener("DOMContentLoaded", () => {
    yhCreateLanguageToggleButton();
    yhStartLanguageObserver();

    const language = yhGetLanguage();

    if (!language) {
        yhCreateLanguageSelectorModal();
        return;
    }

    yhApplyLanguage();
});

/* === YAOHENG_ALPHA_FORWARD_TRACKER_UI_V2_START === */
/* ==========================================================
   Alpha Forward Tracker 前端展示增强层 v2

   目的：
   1. 兼容新版 alpha_forward_tracker.py 输出。
   2. 把 tasks 内嵌 observations 展平成观察记录表。
   3. 展示 pending / completed / due / price coverage。
   4. 不删除、不替换原有研究基础设施、内部 Alpha 库和回测页面逻辑。
   ========================================================== */

function alphaForwardV2Array(value) {
    return Array.isArray(value) ? value : [];
}

function alphaForwardV2Object(value) {
    return (
        value
        &&
        typeof value === "object"
        &&
        !Array.isArray(value)
    )
        ? value
        : {};
}

function alphaForwardV2NumberText(value, digits = 2) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toFixed(digits);
}

function alphaForwardV2PctText(value, digits = 2) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return `${number.toFixed(digits)}%`;
}

function alphaForwardV2ExtractPayload(data) {
    if (
        data
        &&
        data.alpha_forward_tracker
        &&
        typeof data.alpha_forward_tracker === "object"
    ) {
        return data.alpha_forward_tracker;
    }

    if (
        data
        &&
        data.forward_tracker
        &&
        typeof data.forward_tracker === "object"
    ) {
        return data.forward_tracker;
    }

    return data || {};
}

function alphaForwardV2ExtractDueRows(dueData) {
    const duePayload = alphaForwardV2ExtractPayload(dueData);

    const candidates = [
        duePayload.rows,
        duePayload.due_observations,
        duePayload.observations,
        duePayload.items
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return [];
}

function alphaForwardV2FlattenObservations(payload) {
    const directRows = [];

    [
        payload.observations,
        payload.rows,
        payload.items,
        payload.due_observations
    ].forEach(value => {
        alphaForwardV2Array(value).forEach(item => {
            if (
                item
                &&
                typeof item === "object"
                &&
                (
                    item.observation_id
                    ||
                    item.symbol
                    ||
                    item.horizon_days
                )
            ) {
                directRows.push(item);
            }
        });
    });

    if (directRows.length) {
        return directRows;
    }

    const output = [];

    alphaForwardV2Array(payload.tasks).forEach(task => {
        const taskMeta = {
            alpha_id:
                task.alpha_id
                ||
                task.id
                ||
                "--",

            alpha_name:
                task.alpha_name
                ||
                task.name
                ||
                "--",

            source:
                task.source
                ||
                "--",

            category:
                task.category
                ||
                "--",

            strategy_module:
                task.strategy_module
                ||
                task.module
                ||
                "--",

            status:
                task.status
                ||
                "--",

            expected_edge:
                task.expected_edge
                ||
                "--",

            where_it_works:
                task.where_it_works
                ||
                "--"
        };

        alphaForwardV2Array(task.observations).forEach(obs => {
            output.push({
                ...taskMeta,
                ...(obs || {})
            });
        });
    });

    return output;
}

function alphaForwardV2TaskRows(payload) {
    const rows = alphaForwardV2Array(payload.tasks);

    if (rows.length) {
        return rows;
    }

    return [];
}

function alphaForwardV2StatusText(value) {
    const text = String(value || "");

    if (text === "pending") {
        return "等待复盘";
    }

    if (text === "completed") {
        return "已完成";
    }

    if (text === "pending_due_review") {
        return "到期待复盘";
    }

    if (text === "waiting_for_due_review") {
        return "等待到期";
    }

    if (text === "missing_price_data") {
        return "缺少价格";
    }

    if (text === "not_due_yet") {
        return "未到期";
    }

    if (text === "ready") {
        return "可观察";
    }

    return text || "--";
}

function alphaForwardV2StatusBadgeClass(value, dueDate) {
    const text = String(value || "");

    if (
        text === "completed"
        ||
        text === "ready"
    ) {
        return "green";
    }

    if (
        text === "pending_due_review"
        ||
        text === "pending"
    ) {
        const due = new Date(dueDate || "");
        const now = new Date();

        if (
            !Number.isNaN(due.getTime())
            &&
            due <= now
        ) {
            return "amber";
        }

        return "blue";
    }

    if (
        text === "missing_price_data"
        ||
        text === "failed"
    ) {
        return "red";
    }

    if (
        text === "not_due_yet"
        ||
        text === "waiting_for_due_review"
    ) {
        return "blue";
    }

    return "purple";
}

function alphaForwardV2CompletionSummaryText(summary) {
    const counts = (
        summary.completion_status_counts
        ||
        summary.result_status_counts
        ||
        {}
    );

    const entries = Object.entries(counts);

    if (!entries.length) {
        return "完成状态：暂无统计";
    }

    return "完成状态：" + entries.map(([key, value]) => {
        return `${alphaForwardV2StatusText(key)} ${value}`;
    }).join(" ｜ ");
}

function alphaForwardV2PriceCoverageText(summary) {
    const priceRows = (
        summary.price_row_count
        ??
        summary.price_rows
        ??
        "--"
    );

    const priceSymbols = (
        summary.price_symbol_count
        ??
        summary.price_symbols
        ??
        "--"
    );

    const withEntry = (
        summary.with_entry_price_count
        ??
        "--"
    );

    const missingEntry = (
        summary.missing_entry_price_count
        ??
        "--"
    );

    return `价格覆盖：价格行 ${priceRows} ｜ 价格股票 ${priceSymbols} ｜ 有入场价 ${withEntry} ｜ 缺入场价 ${missingEntry}`;
}

function alphaForwardV2ResultText(item) {
    const resultReturn = (
        item.result_return_pct
        ??
        item.actual_return_pct
    );

    const benchmarkReturn = (
        item.benchmark_return_pct
        ??
        item.spy_return_pct
        ??
        item.qqq_return_pct
    );

    const excessReturn = (
        item.excess_return_pct
        ??
        item.alpha_excess_return_pct
    );

    const resultParts = [];

    if (
        resultReturn !== null
        &&
        resultReturn !== undefined
    ) {
        resultParts.push(`收益 ${alphaForwardV2PctText(resultReturn)}`);
    }

    if (
        benchmarkReturn !== null
        &&
        benchmarkReturn !== undefined
    ) {
        resultParts.push(`基准 ${alphaForwardV2PctText(benchmarkReturn)}`);
    }

    if (
        excessReturn !== null
        &&
        excessReturn !== undefined
    ) {
        resultParts.push(`超额 ${alphaForwardV2PctText(excessReturn)}`);
    }

    if (!resultParts.length) {
        return item.result_message || "等待到期复盘";
    }

    return resultParts.join(" ｜ ");
}

function alphaForwardV2RenderTaskPreview(payload) {
    const target = document.getElementById("alphaForwardTrackerTaskPreview");

    if (!target) {
        return;
    }

    const tasks = alphaForwardV2TaskRows(payload);

    target.innerHTML = "";

    if (!tasks.length) {
        target.innerHTML = `
            <div class="summary-item">
                暂无 Alpha forward task 预览。
            </div>
        `;

        return;
    }

    tasks.slice(0, 12).forEach(task => {
        const symbols = alphaForwardV2Array(task.candidate_symbols)
            .slice(0, 8)
            .join(" / ");

        const observationCount = alphaForwardV2Array(task.observations).length;

        target.innerHTML += `
            <div class="summary-item">
                <strong>${esc(task.alpha_id || "--")}</strong>
                ｜ ${esc(task.alpha_name || task.name || "--")}
                ｜ ${esc(task.strategy_module || "--")}
                ｜ obs ${esc(observationCount)}
                <div class="muted-text">
                    ${esc(symbols || "--")}
                </div>
            </div>
        `;
    });
}

function renderAlphaForwardTracker(latestData, dueData) {
    const payload = alphaForwardV2ExtractPayload(latestData);
    const duePayload = alphaForwardV2ExtractPayload(dueData);

    if (
        !payload
        ||
        payload.ok === false
        ||
        Object.keys(payload).length === 0
    ) {
        renderAlphaForwardTrackerEmpty(
            payload?.message
            ||
            latestData?.message
            ||
            "读取 Alpha forward tracker 失败。"
        );

        return;
    }

    const summary = alphaForwardV2Object(payload.summary);
    const allObservationRows = alphaForwardV2FlattenObservations(payload);
    const dueRows = alphaForwardV2ExtractDueRows(duePayload);

    const displayRows = dueRows.length
        ? dueRows
        : allObservationRows;

    const table = document.getElementById("alphaForwardTrackerTable");

    const taskCount = (
        summary.task_count
        ??
        alphaForwardV2TaskRows(payload).length
    );

    const observationCount = (
        summary.observation_count
        ??
        allObservationRows.length
    );

    const pendingCount = (
        summary.pending_observation_count
        ??
        summary.pending_count
        ??
        allObservationRows.filter(item => {
            return String(item.result_status || "") === "pending";
        }).length
    );

    const completedCount = (
        summary.completed_observation_count
        ??
        summary.completed_count
        ??
        allObservationRows.filter(item => {
            return String(item.result_status || "") === "completed";
        }).length
    );

    const dueCount = (
        duePayload.due_observation_count
        ??
        dueRows.length
    );

    setText(
        "alphaForwardTrackerMessage",
        `状态：${payload.message || latestData.message || "Alpha forward test 台账读取成功"}`
        + ` ｜ 任务 ${taskCount}`
        + ` ｜ 观察 ${observationCount}`
        + ` ｜ 等待 ${pendingCount}`
        + ` ｜ 已完成 ${completedCount}`
        + ` ｜ 到期 ${dueCount}`
    );

    setText(
        "alphaForwardTrackerGeneratedAt",
        `最近生成时间：${friendlyTime(payload.generated_at, "--")}`
        + ` ｜ ${alphaForwardV2CompletionSummaryText(summary)}`
        + ` ｜ ${alphaForwardV2PriceCoverageText(summary)}`
    );

    setText(
        "alphaForwardTaskCount",
        taskCount
    );

    setText(
        "alphaForwardObservationCount",
        observationCount
    );

    setText(
        "alphaForwardPendingCount",
        pendingCount
    );

    setText(
        "alphaForwardDueCount",
        dueCount
    );

    setText(
        "alphaForwardCompletedCount",
        completedCount
    );

    setText(
        "alphaForwardPriceRowCount",
        summary.price_row_count ?? summary.price_rows ?? "--"
    );

    setText(
        "alphaForwardPriceSymbolCount",
        summary.price_symbol_count ?? summary.price_symbols ?? "--"
    );

    const detailBox = document.getElementById("alphaForwardTrackerDetail");

    if (detailBox) {
        detailBox.innerHTML = `
            <div class="summary-item">
                ${esc(alphaForwardV2CompletionSummaryText(summary))}
            </div>
            <div class="summary-item">
                ${esc(alphaForwardV2PriceCoverageText(summary))}
            </div>
            <div class="summary-item">
                说明：Forward Test 只记录纸面观察和到期复盘，不执行真实交易。已完成观察会显示真实/基准/超额收益；未完成观察显示等待复盘。
            </div>
        `;
    }

    alphaForwardV2RenderTaskPreview(payload);

    if (!table) {
        return;
    }

    table.innerHTML = "";

    if (!displayRows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="10">
                    暂无可展示的 forward test 观察记录。
                </td>
            </tr>
        `;

        return;
    }

    displayRows
        .slice(0, 180)
        .forEach(item => {
            const resultStatus = (
                item.result_status
                ||
                item.completion_status
                ||
                item.status
                ||
                "--"
            );

            const statusClass = alphaForwardV2StatusBadgeClass(
                resultStatus,
                item.due_date
            );

            table.innerHTML += `
                <tr>
                    <td>
                        <strong>${esc(item.alpha_id || item.id || "--")}</strong>
                        <div class="muted-text">
                            ${esc(item.strategy_module || item.category || "--")}
                        </div>
                    </td>

                    <td>
                        ${esc(item.alpha_name || item.name || "--")}
                        <div class="muted-text">
                            ${esc(item.source || "--")}
                        </div>
                    </td>

                    <td>
                        <strong>${esc(item.symbol || item.benchmark_symbol || "--")}</strong>
                    </td>

                    <td>
                        ${esc(item.horizon_days ?? item.horizon ?? "--")}D
                    </td>

                    <td>
                        ${esc(friendlyTime(item.observation_date || item.created_at, "--"))}
                    </td>

                    <td>
                        ${esc(friendlyTime(item.due_date || item.review_date, "--"))}
                    </td>

                    <td>
                        <span class="badge ${statusClass}">
                            ${esc(alphaForwardV2StatusText(resultStatus))}
                        </span>
                    </td>

                    <td>
                        ${esc(alphaForwardV2NumberText(item.entry_price, 2))}
                    </td>

                    <td>
                        ${esc(alphaForwardV2ResultText(item))}
                    </td>

                    <td class="expr">
                        ${esc(
                            item.expected_edge
                            ||
                            item.where_it_works
                            ||
                            item.result_message
                            ||
                            item.notes
                            ||
                            "--"
                        )}
                    </td>
                </tr>
            `;
        });
}

async function loadResearchFoundation() {
    const [
        dataQualityData,
        alphaIdeaData,
        alphaForwardData,
        alphaForwardDueData
    ] = await Promise.all([
        fetchJsonSingleFlight(
            "/api/data-quality/latest",
            {
                timeoutMs: 90000
            }
        ),

        fetchJsonSingleFlight(
            "/api/alpha-idea-library/latest",
            {
                timeoutMs: 90000
            }
        ),

        fetchJsonSingleFlight(
            "/api/alpha-forward-tracker/latest",
            {
                timeoutMs: 90000
            }
        ),

        fetchJsonSingleFlight(
            "/api/alpha-forward-tracker/due",
            {
                timeoutMs: 90000
            }
        )
    ]);

    renderDataQuality(dataQualityData);
    renderAlphaIdeaLibrary(alphaIdeaData);
    renderAlphaForwardTracker(alphaForwardData, alphaForwardDueData);
}
/* === YAOHENG_ALPHA_FORWARD_TRACKER_UI_V2_END === */

/* === YAOHENG_ALPHA_SELECTION_FRONTEND_START === */
/* ==========================================================
   Alpha 候选筛选台前端展示层

   目的：
   1. 读取 /api/alpha-selection/latest。
   2. 刷新 /api/alpha-selection/refresh。
   3. 展示 top / watch / deferred 三类 Alpha 候选。
   4. 不删除、不替换现有 Alpha 库、研究基础设施、回测、决策中心和组合仓位逻辑。
   ========================================================== */

function alphaSelectionArray(value) {
    return Array.isArray(value) ? value : [];
}

function alphaSelectionObject(value) {
    return (
        value
        &&
        typeof value === "object"
        &&
        !Array.isArray(value)
    )
        ? value
        : {};
}

function alphaSelectionNumberText(value, digits = 2) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toFixed(digits);
}

function alphaSelectionPercentText(value, digits = 2) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return `${number.toFixed(digits)}%`;
}

function alphaSelectionBoolText(value) {
    return value === true ? "是" : "否";
}

function alphaSelectionBoolBadgeClass(value) {
    return value === true ? "green" : "blue";
}

function alphaSelectionBadgeClass(value) {
    const text = String(value || "");

    if (
        text.includes("selected")
        ||
        text.includes("top")
        ||
        text.includes("通过")
        ||
        text.includes("优先")
    ) {
        return "green";
    }

    if (
        text.includes("watch")
        ||
        text.includes("观察")
        ||
        text.includes("候选")
    ) {
        return "blue";
    }

    if (
        text.includes("defer")
        ||
        text.includes("推迟")
        ||
        text.includes("需要")
    ) {
        return "amber";
    }

    if (
        text.includes("reject")
        ||
        text.includes("失败")
        ||
        text.includes("回避")
    ) {
        return "red";
    }

    return "purple";
}

function alphaSelectionSourceText(value) {
    const text = String(value || "");

    if (text === "public_template") {
        return "公共模板";
    }

    if (text === "yaoheng_internal") {
        return "曜衡内部";
    }

    if (
        text === "worldquant_brain"
        ||
        text === "worldquant_brain_submitted"
    ) {
        return "Brain Submitted";
    }

    if (text === "alpha_idea_library") {
        return "Alpha 候选池";
    }

    return text || "--";
}

function alphaSelectionExtractPayload(data) {
    if (
        data
        &&
        data.selection
        &&
        typeof data.selection === "object"
    ) {
        return data.selection;
    }

    if (
        data
        &&
        data.alpha_selection
        &&
        typeof data.alpha_selection === "object"
    ) {
        return data.alpha_selection;
    }

    return data || {};
}

function alphaSelectionRowsFromPayload(payload) {
    const candidates = [
        payload.selected_alphas,
        payload.top_selected_alphas,
        payload.top_selected,
        payload.top_rows,
        payload.selected,
        payload.rows,
        payload.items,
        payload.alphas
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return [];
}

function alphaSelectionWatchRows(payload) {
    const candidates = [
        payload.watchlist_alphas,
        payload.watch_alphas,
        payload.watch_rows,
        payload.watchlist
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return [];
}

function alphaSelectionDeferredRows(payload) {
    const candidates = [
        payload.deferred_alphas,
        payload.deferred_rows,
        payload.rejected_alphas,
        payload.needs_more_history,
        payload.not_selected
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return [];
}

function alphaSelectionReasonText(item) {
    const reasons = alphaSelectionArray(item.reasons);

    if (reasons.length) {
        return reasons.join("；");
    }

    return (
        item.reason
        ||
        item.selection_reason
        ||
        item.message
        ||
        item.expected_edge
        ||
        "--"
    );
}

function alphaSelectionScore(item) {
    return (
        item.selection_score
        ??
        item.composite_score
        ??
        item.total_score
        ??
        item.score
        ??
        "--"
    );
}

function alphaSelectionStatus(item) {
    return (
        item.selection_status
        ||
        item.status
        ||
        item.bucket
        ||
        "--"
    );
}

function alphaSelectionAlphaId(item) {
    return (
        item.alpha_id
        ||
        item.id
        ||
        item.alpha_name
        ||
        "--"
    );
}

function alphaSelectionAlphaName(item) {
    return (
        item.name
        ||
        item.alpha_name
        ||
        item.research_name
        ||
        "--"
    );
}

function alphaSelectionStrategyModule(item) {
    return (
        item.strategy_module
        ||
        item.module
        ||
        item.category
        ||
        "--"
    );
}

function renderAlphaSelectionEmpty(message) {
    setText(
        "alphaSelectionMessage",
        `状态：${message || "等待 Alpha 筛选结果"}`
    );

    setText(
        "alphaSelectionGeneratedAt",
        "最近生成时间：--"
    );

    [
        "alphaSelectionSelectedCount",
        "alphaSelectionWatchCount",
        "alphaSelectionDeferredCount",
        "alphaSelectionCandidateCount",
        "alphaSelectionForwardReadyCount",
        "alphaSelectionBacktestReadyCount",
        "alphaSelectionAverageScore",
        "alphaSelectionVersion"
    ].forEach(id => {
        setText(id, id === "alphaSelectionVersion" ? "--" : 0);
    });

    [
        ["alphaSelectionTopTable", 10, "暂无优先 Alpha 候选。"],
        ["alphaSelectionWatchTable", 10, "暂无观察 Alpha 候选。"],
        ["alphaSelectionDeferredTable", 10, "暂无推迟 Alpha 候选。"]
    ].forEach(([id, colspan, emptyText]) => {
        const table = document.getElementById(id);

        if (table) {
            table.innerHTML = `
                <tr>
                    <td colspan="${colspan}">
                        ${esc(message || emptyText)}
                    </td>
                </tr>
            `;
        }
    });

    const summaryBox = document.getElementById("alphaSelectionSummaryBox");

    if (summaryBox) {
        summaryBox.innerHTML = `
            <div class="summary-item">
                ${esc(message || "等待 Alpha 筛选结果。")}
            </div>
        `;
    }
}

function renderAlphaSelectionSummary(payload, data) {
    const summary = alphaSelectionObject(payload.summary);
    const topRows = alphaSelectionRowsFromPayload(payload);
    const watchRows = alphaSelectionWatchRows(payload);
    const deferredRows = alphaSelectionDeferredRows(payload);

    const candidateCount = (
        summary.candidate_count
        ??
        summary.alpha_idea_count
        ??
        summary.total_candidate_count
        ??
        topRows.length + watchRows.length + deferredRows.length
    );

    const selectedCount = (
        summary.selected_count
        ??
        summary.top_selected_count
        ??
        topRows.length
    );

    const watchCount = (
        summary.watch_count
        ??
        summary.watchlist_count
        ??
        watchRows.length
    );

    const deferredCount = (
        summary.deferred_count
        ??
        summary.rejected_count
        ??
        deferredRows.length
    );

    setText(
        "alphaSelectionMessage",
        `状态：${payload.message || data.message || "Alpha 候选筛选结果读取成功"}`
        + ` ｜ 来源：${data.from_cache ? "缓存" : "实时生成"}`
        + ` ｜ 优先 ${selectedCount} ｜ 观察 ${watchCount} ｜ 推迟 ${deferredCount}`
    );

    setText(
        "alphaSelectionGeneratedAt",
        `最近生成时间：${friendlyTime(payload.generated_at, "--")}`
    );

    setText(
        "alphaSelectionSelectedCount",
        selectedCount
    );

    setText(
        "alphaSelectionWatchCount",
        watchCount
    );

    setText(
        "alphaSelectionDeferredCount",
        deferredCount
    );

    setText(
        "alphaSelectionCandidateCount",
        candidateCount
    );

    setText(
        "alphaSelectionForwardReadyCount",
        summary.forward_ready_count ?? summary.can_forward_test_count ?? 0
    );

    setText(
        "alphaSelectionBacktestReadyCount",
        summary.backtest_ready_count ?? summary.can_backtest_count ?? 0
    );

    setText(
        "alphaSelectionAverageScore",
        alphaSelectionNumberText(summary.average_selection_score ?? summary.average_score, 2)
    );

    setText(
        "alphaSelectionVersion",
        payload.module_version || data.module_version || "--"
    );

    const summaryBox = document.getElementById("alphaSelectionSummaryBox");

    if (summaryBox) {
        const statusCounts = alphaSelectionObject(summary.status_counts);
        const moduleCounts = alphaSelectionObject(summary.strategy_module_counts);

        summaryBox.innerHTML = `
            <div class="summary-item">
                <strong>筛选说明</strong>：
                Alpha 筛选台只决定哪些 Alpha 值得进入观察、forward test 或未来回测，不直接生成买卖指令。
            </div>

            <div class="summary-item">
                <strong>状态分布</strong>：
                ${
                    Object.keys(statusCounts).length
                        ? Object.entries(statusCounts).map(([key, value]) => `${key} ${value}`).join(" ｜ ")
                        : "暂无状态统计"
                }
            </div>

            <div class="summary-item">
                <strong>策略模块分布</strong>：
                ${
                    Object.keys(moduleCounts).length
                        ? Object.entries(moduleCounts).map(([key, value]) => `${key} ${value}`).join(" ｜ ")
                        : "暂无模块统计"
                }
            </div>
        `;
    }
}

function renderAlphaSelectionTable(tableId, rows, emptyText) {
    const table = document.getElementById(tableId);

    if (!table) {
        return;
    }

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="10">
                    ${esc(emptyText)}
                </td>
            </tr>
        `;

        return;
    }

    rows.slice(0, 120).forEach(item => {
        const status = alphaSelectionStatus(item);
        const canForward = (
            item.can_forward_test_now
            ??
            item.can_forward_test
            ??
            false
        );

        const canBacktest = (
            item.can_backtest_now
            ??
            item.can_backtest
            ??
            false
        );

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(alphaSelectionAlphaId(item))}</strong>
                </td>

                <td>
                    ${esc(alphaSelectionAlphaName(item))}
                    <div class="muted-text">
                        ${esc(alphaSelectionSourceText(item.source))}
                    </div>
                </td>

                <td>
                    <span class="badge ${alphaSelectionBadgeClass(status)}">
                        ${esc(status)}
                    </span>
                </td>

                <td>
                    ${esc(alphaSelectionStrategyModule(item))}
                </td>

                <td>
                    <strong>${esc(alphaSelectionNumberText(alphaSelectionScore(item), 2))}</strong>
                </td>

                <td>
                    ${esc(alphaSelectionNumberText(item.priority_score ?? item.priority, 2))}
                </td>

                <td>
                    <span class="badge ${alphaSelectionBoolBadgeClass(canForward)}">
                        ${esc(alphaSelectionBoolText(canForward))}
                    </span>
                </td>

                <td>
                    <span class="badge ${alphaSelectionBoolBadgeClass(canBacktest)}">
                        ${esc(alphaSelectionBoolText(canBacktest))}
                    </span>
                </td>

                <td>
                    ${esc(
                        alphaSelectionArray(item.symbols).join(" / ")
                        ||
                        item.symbol
                        ||
                        item.benchmark_symbol
                        ||
                        "--"
                    )}
                </td>

                <td class="expr">
                    ${esc(alphaSelectionReasonText(item))}
                </td>
            </tr>
        `;
    });
}

function renderAlphaSelection(data) {
    const panelExists = document.getElementById("alphaSelectionMessage");

    if (!panelExists) {
        return;
    }

    if (!data || data.ok === false) {
        renderAlphaSelectionEmpty(
            data?.message || "读取 Alpha 候选筛选结果失败。"
        );

        return;
    }

    const payload = alphaSelectionExtractPayload(data);

    if (!payload || Object.keys(payload).length === 0 || payload.ok === false) {
        renderAlphaSelectionEmpty(
            payload?.message || data.message || "Alpha 候选筛选结果为空。"
        );

        return;
    }

    const topRows = alphaSelectionRowsFromPayload(payload);
    const watchRows = alphaSelectionWatchRows(payload);
    const deferredRows = alphaSelectionDeferredRows(payload);

    renderAlphaSelectionSummary(payload, data);

    renderAlphaSelectionTable(
        "alphaSelectionTopTable",
        topRows,
        "暂无优先 Alpha 候选。"
    );

    renderAlphaSelectionTable(
        "alphaSelectionWatchTable",
        watchRows,
        "暂无观察 Alpha 候选。"
    );

    renderAlphaSelectionTable(
        "alphaSelectionDeferredTable",
        deferredRows,
        "暂无推迟 Alpha 候选。"
    );
}

async function loadAlphaSelection() {
    const data = await fetchJsonSingleFlight(
        "/api/alpha-selection/latest",
        {
            timeoutMs: 90000
        }
    );

    renderAlphaSelection(data);
}

async function refreshAlphaSelection() {
    await runAdminAction("/api/alpha-selection/refresh", async () => {
        const data = await fetchAdminJson(
            "/api/alpha-selection/refresh",
            {
                method: "POST",
                timeoutMs: 180000
            }
        );

        alert(data.message || "Alpha 候选筛选刷新请求已完成");

        renderAlphaSelection(data);

        return data;
    });
}

function bindAlphaSelectionButtons() {
    const readButton = document.getElementById("alphaSelectionReadButton");

    if (
        readButton
        &&
        readButton.dataset.alphaSelectionBound !== "true"
    ) {
        readButton.addEventListener("click", () => {
            loadAlphaSelection().catch(error => {
                console.error("Alpha 筛选台读取异常：", error);
            });
        });

        readButton.dataset.alphaSelectionBound = "true";
    }

    const refreshButton = document.getElementById("alphaSelectionRefreshButton");

    if (
        refreshButton
        &&
        refreshButton.dataset.alphaSelectionBound !== "true"
    ) {
        refreshButton.addEventListener("click", () => {
            refreshAlphaSelection().catch(error => {
                console.error("Alpha 筛选台刷新异常：", error);
            });
        });

        refreshButton.dataset.alphaSelectionBound = "true";
    }
}

const showViewBeforeAlphaSelection = showView;

showView = function(name, element) {
    showViewBeforeAlphaSelection(name, element);

    if (name === "alpha-selection") {
        bindAlphaSelectionButtons();

        loadAlphaSelection().catch(error => {
            console.error("Alpha 筛选台加载异常：", error);
        });
    }
};

window.addEventListener("DOMContentLoaded", () => {
    bindAlphaSelectionButtons();

    loadAlphaSelection().catch(error => {
        console.error("Alpha 筛选台初始化异常：", error);
    });

    scheduleSafeInterval(loadAlphaSelection, 180000);
});
/* === YAOHENG_ALPHA_SELECTION_FRONTEND_END === */

/* === YAOHENG_STRATEGY_MODULES_UI_START === */
/* ==========================================================
   策略模块注册表展示层

   目的：
   1. 读取 /api/strategy-modules/latest。
   2. 读取 /api/strategy-modules/portfolio-ready。
   3. 支持 /api/strategy-modules/refresh 手动刷新。
   4. 渲染“策略模块注册表”页面。
   5. 不删除、不替换现有 Alpha、决策中心、组合仓位、模拟持仓和研究基础设施逻辑。
   ========================================================== */

function strategyModuleArray(value) {
    return Array.isArray(value) ? value : [];
}

function strategyModuleObject(value) {
    return (
        value
        &&
        typeof value === "object"
        &&
        !Array.isArray(value)
    )
        ? value
        : {};
}

function strategyModuleNumberText(value, digits = 2) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toFixed(digits);
}

function strategyModulePctText(value, digits = 2) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    if (number >= 0 && number <= 1) {
        return `${(number * 100).toFixed(digits)}%`;
    }

    return `${number.toFixed(digits)}%`;
}

function strategyModuleBoolText(value) {
    return value === true ? "是" : "否";
}

function strategyModuleBoolBadgeClass(value) {
    return value === true ? "green" : "blue";
}

function strategyModuleStatusBadgeClass(value) {
    const text = String(value || "").toLowerCase();

    if (
        text.includes("ready")
        ||
        text.includes("active")
        ||
        text.includes("enabled")
        ||
        text.includes("可")
    ) {
        return "green";
    }

    if (
        text.includes("watch")
        ||
        text.includes("pending")
        ||
        text.includes("needs")
        ||
        text.includes("观察")
        ||
        text.includes("等待")
    ) {
        return "amber";
    }

    if (
        text.includes("disabled")
        ||
        text.includes("failed")
        ||
        text.includes("reject")
        ||
        text.includes("失败")
        ||
        text.includes("停用")
    ) {
        return "red";
    }

    return "blue";
}

function strategyModuleTypeBadgeClass(value) {
    const text = String(value || "");

    if (
        text.includes("alpha")
        ||
        text.includes("Alpha")
        ||
        text.includes("动量")
        ||
        text.includes("趋势")
    ) {
        return "green";
    }

    if (
        text.includes("risk")
        ||
        text.includes("风险")
        ||
        text.includes("防御")
    ) {
        return "amber";
    }

    if (
        text.includes("portfolio")
        ||
        text.includes("组合")
        ||
        text.includes("allocation")
    ) {
        return "purple";
    }

    if (
        text.includes("event")
        ||
        text.includes("theme")
        ||
        text.includes("主题")
        ||
        text.includes("事件")
    ) {
        return "blue";
    }

    return "blue";
}

function strategyModuleExtractPayload(data) {
    if (
        data
        &&
        data.strategy_module_registry
        &&
        typeof data.strategy_module_registry === "object"
    ) {
        return data.strategy_module_registry;
    }

    if (
        data
        &&
        data.registry
        &&
        typeof data.registry === "object"
    ) {
        return data.registry;
    }

    if (
        data
        &&
        data.strategy_modules
        &&
        typeof data.strategy_modules === "object"
        &&
        !Array.isArray(data.strategy_modules)
    ) {
        return data.strategy_modules;
    }

    return data || {};
}

function strategyModuleRowsFromPayload(payload) {
    const candidates = [
        payload.strategy_modules,
        payload.modules,
        payload.rows,
        payload.items,
        payload.registry,
        payload.module_registry
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    if (
        payload.registry
        &&
        typeof payload.registry === "object"
        &&
        !Array.isArray(payload.registry)
    ) {
        return Object.entries(payload.registry).map(([moduleId, item]) => ({
            module_id:
                moduleId,
            ...(item || {})
        }));
    }

    return [];
}

function strategyModulePortfolioReadyRows(data) {
    const payload = strategyModuleExtractPayload(data);

    const candidates = [
        payload.portfolio_ready_modules,
        payload.ready_modules,
        payload.modules,
        payload.rows,
        payload.items,
        data?.portfolio_ready_modules,
        data?.ready_modules,
        data?.rows
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return [];
}

function strategyModuleId(item) {
    return (
        item.module_id
        ||
        item.strategy_module_id
        ||
        item.id
        ||
        item.name
        ||
        "--"
    );
}

function strategyModuleName(item) {
    return (
        item.display_name
        ||
        item.module_name
        ||
        item.name
        ||
        strategyModuleId(item)
    );
}

function strategyModuleStatusText(value) {
    const text = String(value || "");

    if (text === "portfolio_ready") {
        return "可进入组合";
    }

    if (text === "research_ready") {
        return "研究可用";
    }

    if (text === "watch_only") {
        return "仅观察";
    }

    if (text === "needs_more_history") {
        return "需要更多历史";
    }

    if (text === "disabled") {
        return "已停用";
    }

    return text || "--";
}

function strategyModuleRenderEmpty(message) {
    setText(
        "strategyModuleRegistryMessage",
        `状态：${message || "等待策略模块注册表"}`
    );

    setText(
        "strategyModuleGeneratedAt",
        "最近生成时间：--"
    );

    [
        "strategyModuleCount",
        "strategyModuleActiveCount",
        "strategyModulePortfolioReadyCount",
        "strategyModuleWatchCount"
    ].forEach(id => {
        setText(id, 0);
    });

    const table = document.getElementById("strategyModuleTable");

    if (table) {
        table.innerHTML = `
            <tr>
                <td colspan="9">
                    ${esc(message || "暂无策略模块注册表。")}
                </td>
            </tr>
        `;
    }

    const readyTable = document.getElementById("strategyModulePortfolioReadyTable");

    if (readyTable) {
        readyTable.innerHTML = `
            <tr>
                <td colspan="8">
                    ${esc(message || "暂无可进入组合的策略模块。")}
                </td>
            </tr>
        `;
    }

    const detailBox = document.getElementById("strategyModuleDetailBox");

    if (detailBox) {
        detailBox.innerHTML = `
            <div class="summary-item">
                ${esc(message || "点击策略模块后查看详情。")}
            </div>
        `;
    }
}

function strategyModuleRenderSummary(payload, data, portfolioReadyRows) {
    const summary = strategyModuleObject(payload.summary);
    const rows = strategyModuleRowsFromPayload(payload);

    const activeCount = (
        summary.active_count
        ??
        summary.enabled_count
        ??
        rows.filter(item => item.enabled === true || item.active === true).length
    );

    const portfolioReadyCount = (
        summary.portfolio_ready_count
        ??
        portfolioReadyRows.length
    );

    const watchCount = (
        summary.watch_count
        ??
        summary.watch_only_count
        ??
        rows.filter(item => String(item.status || "").includes("watch")).length
    );

    setText(
        "strategyModuleRegistryMessage",
        `状态：${payload.message || data.message || "策略模块注册表读取成功"}`
        + ` ｜ 模块 ${summary.module_count ?? rows.length}`
        + ` ｜ 可进入组合 ${portfolioReadyCount}`
    );

    setText(
        "strategyModuleGeneratedAt",
        `最近生成时间：${friendlyTime(payload.generated_at || data.generated_at, "--")}`
    );

    setText(
        "strategyModuleCount",
        summary.module_count ?? rows.length
    );

    setText(
        "strategyModuleActiveCount",
        activeCount
    );

    setText(
        "strategyModulePortfolioReadyCount",
        portfolioReadyCount
    );

    setText(
        "strategyModuleWatchCount",
        watchCount
    );
}

function strategyModuleRenderTable(payload) {
    const table = document.getElementById("strategyModuleTable");

    if (!table) {
        return;
    }

    const rows = strategyModuleRowsFromPayload(payload);

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="9">
                    暂无策略模块。请先刷新策略模块注册表。
                </td>
            </tr>
        `;

        return;
    }

    rows.forEach(item => {
        const moduleId = strategyModuleId(item);
        const status = (
            item.status
            ||
            item.readiness
            ||
            item.lifecycle_status
            ||
            "--"
        );

        const moduleType = (
            item.module_type
            ||
            item.strategy_type
            ||
            item.category
            ||
            "--"
        );

        const enabled = (
            item.enabled
            ??
            item.active
            ??
            item.is_enabled
        );

        const portfolioReady = (
            item.portfolio_ready
            ??
            item.can_enter_portfolio
            ??
            item.can_support_portfolio
        );

        table.innerHTML += `
            <tr
                class="strategy-module-row"
                data-strategy-module-id="${esc(moduleId)}"
            >
                <td>
                    <strong>${esc(moduleId)}</strong>
                </td>

                <td>
                    ${esc(strategyModuleName(item))}
                </td>

                <td>
                    <span class="badge ${strategyModuleTypeBadgeClass(moduleType)}">
                        ${esc(moduleType)}
                    </span>
                </td>

                <td>
                    <span class="badge ${strategyModuleStatusBadgeClass(status)}">
                        ${esc(strategyModuleStatusText(status))}
                    </span>
                </td>

                <td>
                    <span class="badge ${strategyModuleBoolBadgeClass(enabled)}">
                        ${esc(strategyModuleBoolText(enabled))}
                    </span>
                </td>

                <td>
                    <span class="badge ${strategyModuleBoolBadgeClass(portfolioReady)}">
                        ${esc(strategyModuleBoolText(portfolioReady))}
                    </span>
                </td>

                <td>
                    ${esc(strategyModulePctText(item.target_weight_pct ?? item.default_weight_pct ?? item.suggested_weight_pct))}
                </td>

                <td>
                    ${esc(strategyModuleNumberText(item.quality_score ?? item.module_score ?? item.score, 2))}
                </td>

                <td class="expr">
                    ${esc(item.description || item.purpose || item.research_use || "--")}
                </td>
            </tr>
        `;
    });

    table.querySelectorAll(".strategy-module-row").forEach(row => {
        row.addEventListener("click", () => {
            loadStrategyModuleDetail(row.dataset.strategyModuleId).catch(error => {
                console.error("策略模块详情加载异常：", error);
            });
        });
    });
}

function strategyModuleRenderPortfolioReadyTable(portfolioReadyRows) {
    const table = document.getElementById("strategyModulePortfolioReadyTable");

    if (!table) {
        return;
    }

    table.innerHTML = "";

    if (!portfolioReadyRows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="8">
                    当前暂无可进入组合分配的策略模块。可能是数据质量、回测、forward test 或风险约束尚未通过。
                </td>
            </tr>
        `;

        return;
    }

    portfolioReadyRows.forEach(item => {
        const moduleId = strategyModuleId(item);
        const status = item.status || item.readiness || "portfolio_ready";

        table.innerHTML += `
            <tr
                class="strategy-module-ready-row"
                data-strategy-module-id="${esc(moduleId)}"
            >
                <td>
                    <strong>${esc(moduleId)}</strong>
                </td>

                <td>
                    ${esc(strategyModuleName(item))}
                </td>

                <td>
                    <span class="badge ${strategyModuleStatusBadgeClass(status)}">
                        ${esc(strategyModuleStatusText(status))}
                    </span>
                </td>

                <td>
                    ${esc(strategyModulePctText(item.target_weight_pct ?? item.suggested_weight_pct ?? item.default_weight_pct))}
                </td>

                <td>
                    ${esc(strategyModuleNumberText(item.expected_return_score ?? item.return_score ?? item.score, 2))}
                </td>

                <td>
                    ${esc(strategyModuleNumberText(item.risk_score ?? item.drawdown_score, 2))}
                </td>

                <td>
                    ${esc(strategyModuleNumberText(item.correlation_score ?? item.diversification_score, 2))}
                </td>

                <td class="expr">
                    ${esc(item.portfolio_role || item.reason || item.description || "--")}
                </td>
            </tr>
        `;
    });

    table.querySelectorAll(".strategy-module-ready-row").forEach(row => {
        row.addEventListener("click", () => {
            loadStrategyModuleDetail(row.dataset.strategyModuleId).catch(error => {
                console.error("策略模块详情加载异常：", error);
            });
        });
    });
}

function strategyModuleRenderDetail(data) {
    const target = document.getElementById("strategyModuleDetailBox");

    if (!target) {
        return;
    }

    if (!data || data.ok === false) {
        target.innerHTML = `
            <div class="summary-item">
                读取策略模块详情失败：${esc(data?.message || "--")}
            </div>
        `;

        return;
    }

    const payload = strategyModuleExtractPayload(data);
    const detail = (
        payload.detail
        ||
        payload.module
        ||
        payload.strategy_module
        ||
        payload
    );

    const moduleId = strategyModuleId(detail);
    const status = detail.status || detail.readiness || "--";

    target.innerHTML = `
        <div class="summary-item">
            <strong>${esc(strategyModuleName(detail))}</strong>
            ｜ ${esc(moduleId)}
            ｜ <span class="badge ${strategyModuleStatusBadgeClass(status)}">${esc(strategyModuleStatusText(status))}</span>
        </div>

        <div class="summary-item">
            <strong>模块用途：</strong>
            ${esc(detail.description || detail.purpose || detail.research_use || "--")}
        </div>

        <div class="summary-item">
            <strong>组合角色：</strong>
            ${esc(detail.portfolio_role || detail.allocation_role || "--")}
        </div>

        <div class="summary-item">
            <strong>适用环境：</strong>
            ${esc(detail.market_regime_fit || detail.where_it_works || detail.regime_fit || "--")}
        </div>

        <div class="summary-item">
            <strong>风险 / 失效场景：</strong>
            ${esc(strategyModuleArray(detail.failure_modes || detail.risk_notes).join("；") || detail.risk_note || "--")}
        </div>

        <div class="summary-item">
            <strong>后续动作：</strong>
            ${esc(detail.next_action || detail.suggested_action || detail.review_plan || "--")}
        </div>
    `;
}

async function loadStrategyModuleDetail(moduleId) {
    if (!moduleId || moduleId === "--") {
        return;
    }

    const encodedId = encodeURIComponent(moduleId);

    const data = await fetchJsonSingleFlight(
        `/api/strategy-modules/${encodedId}`,
        {
            timeoutMs: 45000
        }
    );

    strategyModuleRenderDetail(data);
}

async function loadStrategyModules() {
    const [
        latestData,
        portfolioReadyData
    ] = await Promise.all([
        fetchJsonSingleFlight(
            "/api/strategy-modules/latest",
            {
                timeoutMs: 90000
            }
        ),

        fetchJsonSingleFlight(
            "/api/strategy-modules/portfolio-ready",
            {
                timeoutMs: 90000
            }
        )
    ]);

    if (
        latestData.ok === false
        &&
        String(latestData.message || "").includes("Not Found")
    ) {
        strategyModuleRenderEmpty(
            "策略模块 API 尚未接入 main.py：缺少 /api/strategy-modules/latest。"
        );

        return;
    }

    const payload = strategyModuleExtractPayload(latestData);

    if (
        !payload
        ||
        payload.ok === false
        ||
        Object.keys(payload).length === 0
    ) {
        strategyModuleRenderEmpty(
            payload?.message
            ||
            latestData?.message
            ||
            "读取策略模块注册表失败。"
        );

        return;
    }

    const portfolioReadyRows = strategyModulePortfolioReadyRows(portfolioReadyData);

    strategyModuleRenderSummary(
        payload,
        latestData,
        portfolioReadyRows
    );

    strategyModuleRenderTable(payload);
    strategyModuleRenderPortfolioReadyTable(portfolioReadyRows);
}

async function refreshStrategyModules() {
    await runAdminAction("/api/strategy-modules/refresh", async () => {
        const data = await fetchAdminJson(
            "/api/strategy-modules/refresh",
            {
                method: "POST",
                timeoutMs: 120000
            }
        );

        alert(data.message || "策略模块注册表刷新请求已完成");

        await loadStrategyModules();

        return data;
    });
}

function bindStrategyModuleButtons() {
    const readButton = document.getElementById("strategyModuleRegistryReadButton");

    if (
        readButton
        &&
        readButton.dataset.strategyModuleBound !== "true"
    ) {
        readButton.addEventListener("click", () => {
            loadStrategyModules().catch(error => {
                console.error("策略模块读取异常：", error);
            });
        });

        readButton.dataset.strategyModuleBound = "true";
    }

    const refreshButton = document.getElementById("strategyModuleRegistryRefreshButton");

    if (
        refreshButton
        &&
        refreshButton.dataset.strategyModuleBound !== "true"
    ) {
        refreshButton.addEventListener("click", () => {
            refreshStrategyModules().catch(error => {
                console.error("策略模块刷新异常：", error);
            });
        });

        refreshButton.dataset.strategyModuleBound = "true";
    }
}

const showViewBeforeStrategyModules = showView;

showView = function(name, element) {
    showViewBeforeStrategyModules(name, element);

    if (name === "strategy-modules") {
        bindStrategyModuleButtons();

        loadStrategyModules().catch(error => {
            console.error("策略模块注册表加载异常：", error);
        });
    }
};

window.addEventListener("DOMContentLoaded", () => {
    bindStrategyModuleButtons();

    loadStrategyModules().catch(error => {
        console.error("策略模块注册表初始化异常：", error);
    });

    scheduleSafeInterval(loadStrategyModules, 180000);
});
/* === YAOHENG_STRATEGY_MODULES_UI_END === */

/* === YAOHENG_MODULE_CORRELATION_UI_START === */
/* ==========================================================
   策略模块相关性展示层

   目的：
   1. 读取 /api/module-correlation/status。
   2. 读取 /api/module-correlation/latest。
   3. 读取 /api/module-correlation/pairs。
   4. 读取 /api/module-correlation/portfolio-ready。
   5. 读取 /api/module-correlation/weight-caps。
   6. 支持 /api/module-correlation/refresh 手动刷新。
   7. 不删除、不替换现有 Alpha、策略模块、决策中心、组合仓位和模拟持仓逻辑。

   前端只展示结果，不计算相关性。
   相关性计算逻辑在 module_correlation.py：
   - 有共同 forward/backtest 收益样本时，显示 empirical_correlation。
   - 样本不足时，显示 structural_similarity。
   - 不伪造收益相关性。
   ========================================================== */

function moduleCorrelationArray(value) {
    return Array.isArray(value) ? value : [];
}

function moduleCorrelationObject(value) {
    return (
        value
        &&
        typeof value === "object"
        &&
        !Array.isArray(value)
    )
        ? value
        : {};
}

function moduleCorrelationNumberText(value, digits = 2) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toFixed(digits);
}

function moduleCorrelationPctText(value, digits = 2) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    if (number >= -1 && number <= 1) {
        return `${(number * 100).toFixed(digits)}%`;
    }

    return `${number.toFixed(digits)}%`;
}

function moduleCorrelationBoolText(value) {
    return value === true ? "是" : "否";
}

function moduleCorrelationBoolBadgeClass(value) {
    return value === true ? "green" : "blue";
}

function moduleCorrelationBadgeClass(value) {
    const text = String(value || "").toLowerCase();

    if (
        text.includes("low")
        ||
        text.includes("diversifier")
        ||
        text.includes("portfolio_ready")
        ||
        text.includes("可")
    ) {
        return "green";
    }

    if (
        text.includes("medium")
        ||
        text.includes("watch")
        ||
        text.includes("observe")
        ||
        text.includes("观察")
    ) {
        return "blue";
    }

    if (
        text.includes("high")
        ||
        text.includes("overlap")
        ||
        text.includes("concentrated")
        ||
        text.includes("cap")
        ||
        text.includes("重叠")
    ) {
        return "amber";
    }

    if (
        text.includes("critical")
        ||
        text.includes("blocked")
        ||
        text.includes("reject")
        ||
        text.includes("风险")
    ) {
        return "red";
    }

    return "purple";
}

function moduleCorrelationRiskText(value) {
    const text = String(value || "").toLowerCase();

    if (text === "low") {
        return "低";
    }

    if (text === "medium") {
        return "中";
    }

    if (text === "high") {
        return "高";
    }

    if (text === "critical") {
        return "严重";
    }

    return value || "--";
}

function moduleCorrelationStatusText(value) {
    const text = String(value || "");

    if (text === "empirical") {
        return "经验相关性";
    }

    if (text === "structural_only") {
        return "仅结构相似";
    }

    if (text === "insufficient_samples") {
        return "样本不足";
    }

    if (text === "low_correlation_candidate") {
        return "低相关候选";
    }

    if (text === "high_overlap_risk") {
        return "高重叠风险";
    }

    if (text === "portfolio_ready") {
        return "可进组合";
    }

    return text || "--";
}

function moduleCorrelationExtractPayload(data) {
    if (
        data
        &&
        data.module_correlation
        &&
        typeof data.module_correlation === "object"
    ) {
        return data.module_correlation;
    }

    if (
        data
        &&
        data.correlation
        &&
        typeof data.correlation === "object"
    ) {
        return data.correlation;
    }

    if (
        data
        &&
        data.snapshot
        &&
        typeof data.snapshot === "object"
    ) {
        return data.snapshot;
    }

    return data || {};
}

function moduleCorrelationPairRows(data) {
    const payload = moduleCorrelationExtractPayload(data);

    const candidates = [
        payload.correlation_pairs,
        payload.module_correlation_pairs,
        payload.pairs,
        payload.rows,
        payload.items,
        data?.correlation_pairs,
        data?.pairs,
        data?.rows
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return [];
}

function moduleCorrelationPortfolioReadyRows(data) {
    const payload = moduleCorrelationExtractPayload(data);

    const candidates = [
        payload.portfolio_ready_modules,
        payload.low_correlation_modules,
        payload.diversifier_modules,
        payload.modules,
        payload.rows,
        payload.items,
        data?.portfolio_ready_modules,
        data?.low_correlation_modules,
        data?.modules,
        data?.rows
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return [];
}

function moduleCorrelationWeightCapRows(data) {
    const payload = moduleCorrelationExtractPayload(data);

    const candidates = [
        payload.pair_weight_caps,
        payload.weight_caps,
        payload.caps,
        payload.rows,
        payload.items,
        data?.pair_weight_caps,
        data?.weight_caps,
        data?.rows
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return [];
}

function moduleCorrelationModuleId(item) {
    return (
        item.module_id
        ||
        item.strategy_module_id
        ||
        item.id
        ||
        item.name
        ||
        "--"
    );
}

function moduleCorrelationModuleName(item) {
    return (
        item.module_name
        ||
        item.display_name
        ||
        item.name
        ||
        item.strategy_name
        ||
        moduleCorrelationModuleId(item)
    );
}

function moduleCorrelationLeftName(item) {
    return (
        item.left_module_name
        ||
        item.module_a_name
        ||
        item.module_1_name
        ||
        item.left_name
        ||
        item.module_a
        ||
        item.left_module_id
        ||
        "--"
    );
}

function moduleCorrelationRightName(item) {
    return (
        item.right_module_name
        ||
        item.module_b_name
        ||
        item.module_2_name
        ||
        item.right_name
        ||
        item.module_b
        ||
        item.right_module_id
        ||
        "--"
    );
}

function moduleCorrelationEmpiricalValue(item) {
    return (
        item.empirical_correlation
        ??
        item.return_correlation
        ??
        item.correlation
        ??
        item.pearson_correlation
        ??
        null
    );
}

function moduleCorrelationStructuralValue(item) {
    return (
        item.structural_similarity
        ??
        item.structure_similarity
        ??
        item.overlap_score
        ??
        item.similarity_score
        ??
        null
    );
}

function moduleCorrelationReasonText(item) {
    const reasons = moduleCorrelationArray(item.reasons);

    if (reasons.length) {
        return reasons.join("；");
    }

    return (
        item.reason
        ||
        item.message
        ||
        item.note
        ||
        item.description
        ||
        "--"
    );
}

function moduleCorrelationRenderEmpty(message) {
    setText(
        "moduleCorrelationMessage",
        `状态：${message || "等待策略模块相关性结果"}`
    );

    setText(
        "moduleCorrelationGeneratedAt",
        "最近生成时间：--"
    );

    [
        "moduleCorrelationModuleCount",
        "moduleCorrelationPortfolioReadyCount",
        "moduleCorrelationPairCount",
        "moduleCorrelationEmpiricalPairCount",
        "moduleCorrelationStructuralOnlyCount",
        "moduleCorrelationHighRiskCount",
        "moduleCorrelationDiversifierCount",
        "moduleCorrelationForwardObservationCount"
    ].forEach(id => {
        setText(id, 0);
    });

    const summaryBox = document.getElementById("moduleCorrelationSummaryBox");

    if (summaryBox) {
        summaryBox.innerHTML = `
            <div class="summary-item">
                ${esc(message || "等待策略模块相关性结果。")}
            </div>
        `;
    }

    const portfolioTable = document.getElementById("moduleCorrelationPortfolioReadyTable");

    if (portfolioTable) {
        portfolioTable.innerHTML = `
            <tr>
                <td colspan="9">
                    ${esc(message || "暂无可进入组合的低相关模块。")}
                </td>
            </tr>
        `;
    }

    const pairTable = document.getElementById("moduleCorrelationPairTable");

    if (pairTable) {
        pairTable.innerHTML = `
            <tr>
                <td colspan="10">
                    ${esc(message || "暂无模块相关性配对。")}
                </td>
            </tr>
        `;
    }

    const capTable = document.getElementById("moduleCorrelationWeightCapTable");

    if (capTable) {
        capTable.innerHTML = `
            <tr>
                <td colspan="6">
                    ${esc(message || "暂无高重叠权重上限。")}
                </td>
            </tr>
        `;
    }

    const recommendationBox = document.getElementById("moduleCorrelationRecommendationBox");

    if (recommendationBox) {
        recommendationBox.innerHTML = `
            <div class="summary-item">
                ${esc(message || "等待相关性建议。")}
            </div>
        `;
    }
}

function moduleCorrelationRenderSummary(latestData, statusData, pairRows, portfolioRows, weightCapRows) {
    const payload = moduleCorrelationExtractPayload(latestData);
    const statusPayload = moduleCorrelationExtractPayload(statusData);
    const summary = moduleCorrelationObject(payload.summary);
    const statusSummary = moduleCorrelationObject(statusPayload.summary);

    const moduleCount = (
        summary.module_count
        ??
        statusSummary.module_count
        ??
        payload.module_count
        ??
        0
    );

    const portfolioReadyCount = (
        summary.portfolio_ready_module_count
        ??
        summary.portfolio_ready_count
        ??
        portfolioRows.length
    );

    const pairCount = (
        summary.pair_count
        ??
        pairRows.length
    );

    const empiricalPairCount = (
        summary.empirical_pair_count
        ??
        summary.empirical_correlation_pair_count
        ??
        pairRows.filter(item => moduleCorrelationEmpiricalValue(item) !== null).length
    );

    const structuralOnlyCount = (
        summary.structural_only_pair_count
        ??
        summary.structural_only_count
        ??
        pairRows.filter(item => moduleCorrelationEmpiricalValue(item) === null).length
    );

    const highRiskCount = (
        summary.high_overlap_pair_count
        ??
        summary.high_risk_pair_count
        ??
        weightCapRows.length
    );

    const diversifierCount = (
        summary.diversifier_count
        ??
        summary.low_correlation_candidate_count
        ??
        portfolioRows.length
    );

    const forwardObservationCount = (
        summary.forward_observation_count
        ??
        summary.observation_count
        ??
        statusSummary.forward_observation_count
        ??
        0
    );

    setText(
        "moduleCorrelationMessage",
        `状态：${payload.message || latestData.message || "策略模块相关性读取成功"}`
        + ` ｜ 模块 ${moduleCount}`
        + ` ｜ 配对 ${pairCount}`
        + ` ｜ 经验相关 ${empiricalPairCount}`
        + ` ｜ 结构兜底 ${structuralOnlyCount}`
    );

    setText(
        "moduleCorrelationGeneratedAt",
        `最近生成时间：${friendlyTime(payload.generated_at || latestData.generated_at, "--")}`
    );

    setText(
        "moduleCorrelationModuleCount",
        moduleCount
    );

    setText(
        "moduleCorrelationPortfolioReadyCount",
        portfolioReadyCount
    );

    setText(
        "moduleCorrelationPairCount",
        pairCount
    );

    setText(
        "moduleCorrelationEmpiricalPairCount",
        empiricalPairCount
    );

    setText(
        "moduleCorrelationStructuralOnlyCount",
        structuralOnlyCount
    );

    setText(
        "moduleCorrelationHighRiskCount",
        highRiskCount
    );

    setText(
        "moduleCorrelationDiversifierCount",
        diversifierCount
    );

    setText(
        "moduleCorrelationForwardObservationCount",
        forwardObservationCount
    );

    const summaryBox = document.getElementById("moduleCorrelationSummaryBox");

    if (summaryBox) {
        const statusCounts = moduleCorrelationObject(summary.status_counts);
        const riskCounts = moduleCorrelationObject(summary.risk_level_counts);

        summaryBox.innerHTML = `
            <div class="summary-item">
                <strong>相关性口径</strong>：
                有共同收益样本时使用 empirical_correlation；样本不足时只展示结构相似度，不伪造收益相关性。
            </div>

            <div class="summary-item">
                <strong>当前样本</strong>：
                模块 ${esc(moduleCount)} 个
                ｜ 配对 ${esc(pairCount)} 组
                ｜ 经验相关 ${esc(empiricalPairCount)} 组
                ｜ 结构兜底 ${esc(structuralOnlyCount)} 组
                ｜ Forward 观察 ${esc(forwardObservationCount)} 条
            </div>

            <div class="summary-item">
                <strong>配对状态</strong>：
                ${
                    Object.keys(statusCounts).length
                        ? Object.entries(statusCounts).map(([key, value]) => `${moduleCorrelationStatusText(key)} ${value}`).join(" ｜ ")
                        : "暂无状态统计"
                }
            </div>

            <div class="summary-item">
                <strong>风险分布</strong>：
                ${
                    Object.keys(riskCounts).length
                        ? Object.entries(riskCounts).map(([key, value]) => `${moduleCorrelationRiskText(key)} ${value}`).join(" ｜ ")
                        : "暂无风险统计"
                }
            </div>
        `;
    }
}

function moduleCorrelationRenderPortfolioReadyTable(rows) {
    const table = document.getElementById("moduleCorrelationPortfolioReadyTable");

    if (!table) {
        return;
    }

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="9">
                    当前暂无可进入组合的低相关模块。可能是 forward test 样本不足、模块质量未达标，或相关性约束尚未通过。
                </td>
            </tr>
        `;

        return;
    }

    rows.slice(0, 80).forEach(item => {
        const moduleId = moduleCorrelationModuleId(item);
        const moduleFamily = (
            item.module_family
            ||
            item.family
            ||
            item.category
            ||
            "--"
        );

        const portfolioReady = (
            item.portfolio_ready
            ??
            item.can_enter_portfolio
            ??
            item.eligible_for_portfolio
            ??
            true
        );

        const needsBacktest = (
            item.needs_backtest
            ??
            item.requires_backtest
            ??
            false
        );

        const needsForwardTest = (
            item.needs_forward_test
            ??
            item.requires_forward_test
            ??
            false
        );

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(moduleId)}</strong>
                </td>

                <td>
                    ${esc(moduleCorrelationModuleName(item))}
                </td>

                <td>
                    <span class="badge ${moduleCorrelationBadgeClass(moduleFamily)}">
                        ${esc(moduleFamily)}
                    </span>
                </td>

                <td>
                    <span class="badge ${moduleCorrelationBoolBadgeClass(portfolioReady)}">
                        ${esc(moduleCorrelationBoolText(portfolioReady))}
                    </span>
                </td>

                <td>
                    ${esc(moduleCorrelationNumberText(item.quality_score ?? item.module_score ?? item.score, 2))}
                </td>

                <td>
                    ${esc(moduleCorrelationPctText(item.suggested_weight_cap ?? item.max_weight_pct ?? item.max_weight ?? "--"))}
                </td>

                <td>
                    <span class="badge ${needsBacktest ? "amber" : "green"}">
                        ${esc(needsBacktest ? "需要" : "不需要")}
                    </span>
                </td>

                <td>
                    <span class="badge ${needsForwardTest ? "amber" : "green"}">
                        ${esc(needsForwardTest ? "需要" : "不需要")}
                    </span>
                </td>

                <td class="expr">
                    ${esc(item.correlation_note || item.reason || item.portfolio_role || "--")}
                </td>
            </tr>
        `;
    });
}

function moduleCorrelationRenderPairTable(rows) {
    const table = document.getElementById("moduleCorrelationPairTable");

    if (!table) {
        return;
    }

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="10">
                    当前暂无策略模块两两相关性配对。
                </td>
            </tr>
        `;

        return;
    }

    rows.slice(0, 160).forEach(item => {
        const empirical = moduleCorrelationEmpiricalValue(item);
        const structural = moduleCorrelationStructuralValue(item);

        const sampleCount = (
            item.common_sample_count
            ??
            item.shared_sample_count
            ??
            item.sample_count
            ??
            item.overlap_observation_count
            ??
            "--"
        );

        const alphaOverlap = (
            item.alpha_overlap_count
            ??
            item.shared_alpha_count
            ??
            item.common_alpha_count
            ??
            "--"
        );

        const symbolOverlap = (
            item.symbol_overlap_count
            ??
            item.shared_symbol_count
            ??
            item.common_symbol_count
            ??
            "--"
        );

        const status = (
            item.status
            ||
            item.pair_status
            ||
            (
                empirical === null
                    ? "structural_only"
                    : "empirical"
            )
        );

        const portfolioUse = (
            item.portfolio_use
            ||
            item.portfolio_action
            ||
            item.suggested_action
            ||
            "--"
        );

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(moduleCorrelationLeftName(item))}</strong>
                    <div class="muted-text">
                        ${esc(item.left_module_id || item.module_a_id || item.module_a || "--")}
                    </div>
                </td>

                <td>
                    <strong>${esc(moduleCorrelationRightName(item))}</strong>
                    <div class="muted-text">
                        ${esc(item.right_module_id || item.module_b_id || item.module_b || "--")}
                    </div>
                </td>

                <td>
                    <strong>
                        ${esc(empirical === null ? "--" : moduleCorrelationNumberText(empirical, 4))}
                    </strong>
                </td>

                <td>
                    ${esc(sampleCount)}
                </td>

                <td>
                    ${esc(structural === null ? "--" : moduleCorrelationNumberText(structural, 4))}
                </td>

                <td>
                    ${esc(alphaOverlap)}
                </td>

                <td>
                    ${esc(symbolOverlap)}
                </td>

                <td>
                    <span class="badge ${moduleCorrelationBadgeClass(status)}">
                        ${esc(moduleCorrelationStatusText(status))}
                    </span>
                </td>

                <td>
                    ${esc(portfolioUse)}
                </td>

                <td class="expr">
                    ${esc(moduleCorrelationReasonText(item))}
                </td>
            </tr>
        `;
    });
}

function moduleCorrelationRenderWeightCapTable(rows) {
    const table = document.getElementById("moduleCorrelationWeightCapTable");

    if (!table) {
        return;
    }

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="6">
                    当前暂无高重叠权重上限。若样本不足，系统不会默认把模块当作低相关。
                </td>
            </tr>
        `;

        return;
    }

    rows.slice(0, 100).forEach(item => {
        const riskLevel = (
            item.risk_level
            ||
            item.overlap_risk_level
            ||
            item.weight_cap_level
            ||
            "--"
        );

        const status = (
            item.status
            ||
            item.pair_status
            ||
            "--"
        );

        const combinedCap = (
            item.combined_weight_cap
            ??
            item.combined_weight_cap_pct
            ??
            item.max_combined_weight_pct
            ??
            item.weight_cap
            ??
            "--"
        );

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(moduleCorrelationLeftName(item))}</strong>
                </td>

                <td>
                    <strong>${esc(moduleCorrelationRightName(item))}</strong>
                </td>

                <td>
                    <span class="badge ${moduleCorrelationBadgeClass(riskLevel)}">
                        ${esc(moduleCorrelationRiskText(riskLevel))}
                    </span>
                </td>

                <td>
                    <span class="badge ${moduleCorrelationBadgeClass(status)}">
                        ${esc(moduleCorrelationStatusText(status))}
                    </span>
                </td>

                <td>
                    <strong>${esc(moduleCorrelationPctText(combinedCap))}</strong>
                </td>

                <td class="expr">
                    ${esc(moduleCorrelationReasonText(item))}
                </td>
            </tr>
        `;
    });
}

function moduleCorrelationRenderRecommendationBox(latestData, pairRows, portfolioRows, weightCapRows) {
    const target = document.getElementById("moduleCorrelationRecommendationBox");

    if (!target) {
        return;
    }

    const payload = moduleCorrelationExtractPayload(latestData);
    const recommendations = moduleCorrelationArray(
        payload.recommendations
        ||
        payload.portfolio_recommendations
        ||
        payload.next_actions
    );

    const dataGaps = moduleCorrelationArray(
        payload.data_gaps
        ||
        payload.missing_data_notes
        ||
        payload.gaps
    );

    target.innerHTML = "";

    if (recommendations.length) {
        recommendations.slice(0, 10).forEach(item => {
            target.innerHTML += `
                <div class="summary-item">
                    ${esc(typeof item === "string" ? item : (item.message || item.reason || JSON.stringify(item)))}
                </div>
            `;
        });
    } else {
        target.innerHTML += `
            <div class="summary-item">
                当前可进入组合的低相关模块 ${esc(portfolioRows.length)} 个，高重叠权重上限 ${esc(weightCapRows.length)} 条，模块配对 ${esc(pairRows.length)} 组。
            </div>
        `;
    }

    if (dataGaps.length) {
        target.innerHTML += `
            <div class="summary-item">
                <strong>数据缺口</strong>：
                ${dataGaps.map(item => esc(typeof item === "string" ? item : (item.message || item.reason || JSON.stringify(item)))).join("；")}
            </div>
        `;
    } else {
        target.innerHTML += `
            <div class="summary-item">
                <strong>下一步</strong>：
                等 forward test / backtest 样本继续积累后，把 empirical_correlation 权重提高；当前样本不足的模块只按结构重叠约束，不当作真实低相关。
            </div>
        `;
    }
}

async function loadModuleCorrelation() {
    const [
        statusData,
        latestData,
        pairData,
        portfolioReadyData,
        weightCapData
    ] = await Promise.all([
        fetchJsonSingleFlight(
            "/api/module-correlation/status",
            {
                timeoutMs: 90000
            }
        ),

        fetchJsonSingleFlight(
            "/api/module-correlation/latest",
            {
                timeoutMs: 90000
            }
        ),

        fetchJsonSingleFlight(
            "/api/module-correlation/pairs",
            {
                timeoutMs: 90000
            }
        ),

        fetchJsonSingleFlight(
            "/api/module-correlation/portfolio-ready",
            {
                timeoutMs: 90000
            }
        ),

        fetchJsonSingleFlight(
            "/api/module-correlation/weight-caps",
            {
                timeoutMs: 90000
            }
        )
    ]);

    if (
        latestData.ok === false
        &&
        String(latestData.message || latestData.detail || "").includes("Not Found")
    ) {
        moduleCorrelationRenderEmpty(
            "模块相关性 API 尚未接入 main.py：缺少 /api/module-correlation/latest。"
        );

        return;
    }

    const latestPayload = moduleCorrelationExtractPayload(latestData);

    if (
        !latestPayload
        ||
        latestPayload.ok === false
        ||
        Object.keys(latestPayload).length === 0
    ) {
        moduleCorrelationRenderEmpty(
            latestPayload?.message
            ||
            latestData?.message
            ||
            "读取策略模块相关性失败。"
        );

        return;
    }

    const pairRows = moduleCorrelationPairRows(pairData).length
        ? moduleCorrelationPairRows(pairData)
        : moduleCorrelationPairRows(latestData);

    const portfolioRows = moduleCorrelationPortfolioReadyRows(portfolioReadyData).length
        ? moduleCorrelationPortfolioReadyRows(portfolioReadyData)
        : moduleCorrelationPortfolioReadyRows(latestData);

    const weightCapRows = moduleCorrelationWeightCapRows(weightCapData).length
        ? moduleCorrelationWeightCapRows(weightCapData)
        : moduleCorrelationWeightCapRows(latestData);

    moduleCorrelationRenderSummary(
        latestData,
        statusData,
        pairRows,
        portfolioRows,
        weightCapRows
    );

    moduleCorrelationRenderPortfolioReadyTable(portfolioRows);
    moduleCorrelationRenderPairTable(pairRows);
    moduleCorrelationRenderWeightCapTable(weightCapRows);
    moduleCorrelationRenderRecommendationBox(
        latestData,
        pairRows,
        portfolioRows,
        weightCapRows
    );
}

async function refreshModuleCorrelation() {
    await runAdminAction("/api/module-correlation/refresh", async () => {
        const data = await fetchAdminJson(
            "/api/module-correlation/refresh",
            {
                method: "POST",
                timeoutMs: 180000
            }
        );

        alert(data.message || "策略模块相关性刷新请求已完成");

        await loadModuleCorrelation();

        return data;
    });
}

function bindModuleCorrelationButtons() {
    const readButton = document.getElementById("moduleCorrelationReadButton");

    if (
        readButton
        &&
        readButton.dataset.moduleCorrelationBound !== "true"
    ) {
        readButton.addEventListener("click", () => {
            loadModuleCorrelation().catch(error => {
                console.error("模块相关性读取异常：", error);
            });
        });

        readButton.dataset.moduleCorrelationBound = "true";
    }

    const refreshButton = document.getElementById("moduleCorrelationRefreshButton");

    if (
        refreshButton
        &&
        refreshButton.dataset.moduleCorrelationBound !== "true"
    ) {
        refreshButton.addEventListener("click", () => {
            refreshModuleCorrelation().catch(error => {
                console.error("模块相关性刷新异常：", error);
            });
        });

        refreshButton.dataset.moduleCorrelationBound = "true";
    }
}

const showViewBeforeModuleCorrelation = showView;

showView = function(name, element) {
    showViewBeforeModuleCorrelation(name, element);

    if (name === "module-correlation") {
        bindModuleCorrelationButtons();

        loadModuleCorrelation().catch(error => {
            console.error("模块相关性加载异常：", error);
        });
    }
};

window.addEventListener("DOMContentLoaded", () => {
    bindModuleCorrelationButtons();

    loadModuleCorrelation().catch(error => {
        console.error("模块相关性初始化异常：", error);
    });

    scheduleSafeInterval(loadModuleCorrelation, 180000);
});
/* === YAOHENG_MODULE_CORRELATION_UI_END === */

/* === YAOHENG_DECISION_FUSION_UI_START === */
/* ==========================================================
   融合决策层前端展示层

   目的：
   1. 读取 /api/decision-fusion/latest。
   2. 刷新 /api/decision-fusion/refresh。
   3. 渲染“融合决策层”页面。
   4. 展示候选融合、策略权重、风险约束和最终动作。
   5. 不删除、不替换现有 Alpha、策略模块、相关性、决策中心和模拟持仓逻辑。
   ========================================================== */

function decisionFusionArray(value) {
    return Array.isArray(value) ? value : [];
}

function decisionFusionObject(value) {
    return (
        value
        &&
        typeof value === "object"
        &&
        !Array.isArray(value)
    )
        ? value
        : {};
}

function decisionFusionNumberText(value, digits = 2) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    return number.toFixed(digits);
}

function decisionFusionPctText(value, digits = 2) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return "--";
    }

    if (number >= -1 && number <= 1) {
        return `${(number * 100).toFixed(digits)}%`;
    }

    return `${number.toFixed(digits)}%`;
}

function decisionFusionBoolText(value) {
    return value === true ? "是" : "否";
}

function decisionFusionBoolBadgeClass(value) {
    return value === true ? "green" : "blue";
}

function decisionFusionBadgeClass(value) {
    const text = String(value || "");

    if (
        text.includes("买入")
        ||
        text.includes("增强")
        ||
        text.includes("提高")
        ||
        text.includes("通过")
        ||
        text.includes("确认")
        ||
        text.includes("buy")
        ||
        text.includes("long")
    ) {
        return "green";
    }

    if (
        text.includes("铺垫")
        ||
        text.includes("观察")
        ||
        text.includes("等待")
        ||
        text.includes("watch")
        ||
        text.includes("pending")
    ) {
        return "blue";
    }

    if (
        text.includes("减仓")
        ||
        text.includes("降权")
        ||
        text.includes("降低")
        ||
        text.includes("谨慎")
        ||
        text.includes("风险")
        ||
        text.includes("cap")
    ) {
        return "amber";
    }

    if (
        text.includes("回避")
        ||
        text.includes("剔除")
        ||
        text.includes("失败")
        ||
        text.includes("reject")
        ||
        text.includes("avoid")
    ) {
        return "red";
    }

    return "purple";
}

function decisionFusionExtractPayload(data) {
    if (
        data
        &&
        data.decision_fusion
        &&
        typeof data.decision_fusion === "object"
    ) {
        return data.decision_fusion;
    }

    if (
        data
        &&
        data.fusion
        &&
        typeof data.fusion === "object"
    ) {
        return data.fusion;
    }

    if (
        data
        &&
        data.snapshot
        &&
        typeof data.snapshot === "object"
    ) {
        return data.snapshot;
    }

    return data || {};
}

function decisionFusionCandidateRows(payload) {
    const candidates = [
        payload.fused_candidates,
        payload.candidates,
        payload.candidate_rows,
        payload.final_candidates,
        payload.items,
        payload.rows,
        payload.symbol_decisions,
        payload.decisions
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return [];
}

function decisionFusionWeightRows(payload) {
    const candidates = [
        payload.strategy_weights,
        payload.module_weights,
        payload.weight_allocations,
        payload.weights,
        payload.allocation_rows,
        payload.strategy_allocations,
        payload.module_allocations
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return [];
}

function decisionFusionRiskRows(payload) {
    const candidates = [
        payload.risk_controls,
        payload.risk_constraints,
        payload.constraints,
        payload.risk_notes,
        payload.warnings
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    return [];
}

function decisionFusionRecommendationRows(payload) {
    const candidates = [
        payload.recommendations,
        payload.next_actions,
        payload.review_plan,
        payload.notes
    ];

    for (const value of candidates) {
        if (Array.isArray(value) && value.length) {
            return value;
        }
    }

    if (
        payload.review_plan
        &&
        typeof payload.review_plan === "object"
        &&
        !Array.isArray(payload.review_plan)
    ) {
        return Object.entries(payload.review_plan).map(([key, value]) => ({
            name: key,
            value
        }));
    }

    return [];
}

function decisionFusionSymbol(item) {
    return (
        item.symbol
        ||
        item.ticker
        ||
        item.asset
        ||
        "--"
    );
}

function decisionFusionAction(item) {
    return (
        item.final_action
        ||
        item.fused_action
        ||
        item.action
        ||
        item.decision
        ||
        item.recommendation
        ||
        "--"
    );
}

function decisionFusionScore(item) {
    return (
        item.fusion_score
        ??
        item.final_score
        ??
        item.composite_score
        ??
        item.total_score
        ??
        item.score
        ??
        "--"
    );
}

function decisionFusionWeight(item) {
    return (
        item.target_weight_pct
        ??
        item.suggested_weight_pct
        ??
        item.final_weight_pct
        ??
        item.weight_pct
        ??
        item.target_weight
        ??
        item.weight
        ??
        "--"
    );
}

function decisionFusionReason(item) {
    const reasons = decisionFusionArray(item.reasons);

    if (reasons.length) {
        return reasons.join("；");
    }

    return (
        item.reason
        ||
        item.fusion_reason
        ||
        item.explanation
        ||
        item.message
        ||
        item.note
        ||
        "--"
    );
}

function decisionFusionRenderEmpty(message) {
    setText(
        "decisionFusionMessage",
        `状态：${message || "等待融合决策层数据"}`
    );

    setText(
        "decisionFusionGeneratedAt",
        "最近生成时间：--"
    );

    [
        "decisionFusionCandidateCount",
        "decisionFusionBuyCount",
        "decisionFusionWatchCount",
        "decisionFusionReduceCount",
        "decisionFusionWeightCount",
        "decisionFusionRiskCount",
        "decisionFusionVersion"
    ].forEach(id => {
        setText(id, id === "decisionFusionVersion" ? "--" : 0);
    });

    const summaryBox = document.getElementById("decisionFusionSummaryBox");

    if (summaryBox) {
        summaryBox.innerHTML = `
            <div class="summary-item">
                ${esc(message || "等待融合决策层数据。")}
            </div>
        `;
    }

    const candidateTable = document.getElementById("decisionFusionCandidateTable");

    if (candidateTable) {
        candidateTable.innerHTML = `
            <tr>
                <td colspan="10">
                    ${esc(message || "暂无融合候选。")}
                </td>
            </tr>
        `;
    }

    const weightTable = document.getElementById("decisionFusionWeightTable");

    if (weightTable) {
        weightTable.innerHTML = `
            <tr>
                <td colspan="8">
                    ${esc(message || "暂无策略权重。")}
                </td>
            </tr>
        `;
    }

    const riskBox = document.getElementById("decisionFusionRiskBox");

    if (riskBox) {
        riskBox.innerHTML = `
            <div class="summary-item">
                ${esc(message || "暂无融合风控约束。")}
            </div>
        `;
    }

    const recommendationBox = document.getElementById("decisionFusionRecommendationBox");

    if (recommendationBox) {
        recommendationBox.innerHTML = `
            <div class="summary-item">
                ${esc(message || "暂无融合层后续动作。")}
            </div>
        `;
    }
}

function decisionFusionRenderSummary(payload, data) {
    const summary = decisionFusionObject(payload.summary);
    const candidateRows = decisionFusionCandidateRows(payload);
    const weightRows = decisionFusionWeightRows(payload);
    const riskRows = decisionFusionRiskRows(payload);

    const buyCount = (
        summary.buy_count
        ??
        summary.positive_count
        ??
        candidateRows.filter(item => {
            return String(decisionFusionAction(item)).includes("买入");
        }).length
    );

    const watchCount = (
        summary.watch_count
        ??
        summary.prepare_count
        ??
        candidateRows.filter(item => {
            const action = String(decisionFusionAction(item));
            return action.includes("观察") || action.includes("铺垫") || action.includes("等待");
        }).length
    );

    const reduceCount = (
        summary.reduce_count
        ??
        summary.downgrade_count
        ??
        candidateRows.filter(item => {
            const action = String(decisionFusionAction(item));
            return action.includes("减仓") || action.includes("降权") || action.includes("回避");
        }).length
    );

    setText(
        "decisionFusionMessage",
        `状态：${payload.message || data.message || "融合决策层读取成功"}`
        + ` ｜ 来源：${data.from_cache ? "缓存" : "实时生成"}`
        + ` ｜ 候选 ${summary.candidate_count ?? candidateRows.length}`
        + ` ｜ 权重 ${summary.weight_count ?? weightRows.length}`
        + ` ｜ 风控 ${summary.risk_count ?? riskRows.length}`
    );

    setText(
        "decisionFusionGeneratedAt",
        `最近生成时间：${friendlyTime(payload.generated_at || data.generated_at, "--")}`
    );

    setText(
        "decisionFusionCandidateCount",
        summary.candidate_count ?? candidateRows.length
    );

    setText(
        "decisionFusionBuyCount",
        buyCount
    );

    setText(
        "decisionFusionWatchCount",
        watchCount
    );

    setText(
        "decisionFusionReduceCount",
        reduceCount
    );

    setText(
        "decisionFusionWeightCount",
        summary.weight_count ?? weightRows.length
    );

    setText(
        "decisionFusionRiskCount",
        summary.risk_count ?? riskRows.length
    );

    setText(
        "decisionFusionVersion",
        payload.module_version || data.module_version || "--"
    );

    const summaryBox = document.getElementById("decisionFusionSummaryBox");

    if (summaryBox) {
        const lines = decisionFusionArray(
            payload.summary_lines
            ||
            summary.summary_lines
            ||
            payload.brief_lines
        );

        summaryBox.innerHTML = "";

        if (payload.daily_brief || payload.brief) {
            summaryBox.innerHTML += `
                <div class="summary-item">
                    ${esc(payload.daily_brief || payload.brief)}
                </div>
            `;
        }

        if (lines.length) {
            lines.slice(0, 8).forEach(item => {
                summaryBox.innerHTML += `
                    <div class="summary-item">
                        ${esc(item)}
                    </div>
                `;
            });
        }

        if (!summaryBox.innerHTML.trim()) {
            summaryBox.innerHTML = `
                <div class="summary-item">
                    融合层用于把 Alpha、策略模块、相关性、组合权重和风控约束合并成最终研究模拟动作，不执行真实交易。
                </div>
            `;
        }
    }
}

function decisionFusionRenderCandidateTable(payload) {
    const table = document.getElementById("decisionFusionCandidateTable");

    if (!table) {
        return;
    }

    const rows = decisionFusionCandidateRows(payload);

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="10">
                    当前暂无融合候选。等待 Alpha 筛选、策略模块、相关性和组合约束继续积累。
                </td>
            </tr>
        `;

        return;
    }

    rows.slice(0, 120).forEach(item => {
        const action = decisionFusionAction(item);
        const score = decisionFusionScore(item);
        const weight = decisionFusionWeight(item);

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(decisionFusionSymbol(item))}</strong>
                </td>

                <td>
                    <span class="badge ${decisionFusionBadgeClass(action)}">
                        ${esc(action)}
                    </span>
                </td>

                <td>
                    <strong>${esc(decisionFusionNumberText(score, 2))}</strong>
                </td>

                <td>
                    ${esc(item.theme_name || item.major_theme_name || item.sector_name || "--")}
                </td>

                <td>
                    ${esc(item.strategy_module || item.module_id || item.module_name || "--")}
                </td>

                <td>
                    ${esc(decisionFusionNumberText(item.alpha_score ?? item.internal_alpha_score, 2))}
                </td>

                <td>
                    ${esc(decisionFusionNumberText(item.correlation_adjustment ?? item.correlation_score, 2))}
                </td>

                <td>
                    ${esc(decisionFusionNumberText(item.risk_adjustment ?? item.risk_score, 2))}
                </td>

                <td>
                    <strong>${esc(decisionFusionPctText(weight))}</strong>
                </td>

                <td class="expr">
                    ${esc(decisionFusionReason(item))}
                </td>
            </tr>
        `;
    });
}

function decisionFusionModuleName(item) {
    return (
        item.module_name
        ||
        item.strategy_module
        ||
        item.module_id
        ||
        item.name
        ||
        "--"
    );
}

function decisionFusionRenderWeightTable(payload) {
    const table = document.getElementById("decisionFusionWeightTable");

    if (!table) {
        return;
    }

    const rows = decisionFusionWeightRows(payload);

    table.innerHTML = "";

    if (!rows.length) {
        table.innerHTML = `
            <tr>
                <td colspan="8">
                    当前暂无策略权重。可能是策略模块尚未通过相关性 / forward test / 风险约束。
                </td>
            </tr>
        `;

        return;
    }

    rows.slice(0, 100).forEach(item => {
        const status = item.status || item.weight_status || item.decision || "--";

        table.innerHTML += `
            <tr>
                <td>
                    <strong>${esc(decisionFusionModuleName(item))}</strong>
                    <div class="muted-text">
                        ${esc(item.module_id || item.id || "--")}
                    </div>
                </td>

                <td>
                    <span class="badge ${decisionFusionBadgeClass(status)}">
                        ${esc(status)}
                    </span>
                </td>

                <td>
                    ${esc(decisionFusionPctText(item.raw_weight_pct ?? item.raw_weight))}
                </td>

                <td>
                    ${esc(decisionFusionPctText(item.correlation_adjusted_weight_pct ?? item.adjusted_weight_pct))}
                </td>

                <td>
                    <strong>${esc(decisionFusionPctText(item.final_weight_pct ?? item.target_weight_pct ?? item.weight_pct ?? item.weight))}</strong>
                </td>

                <td>
                    ${esc(decisionFusionPctText(item.max_weight_pct ?? item.weight_cap_pct ?? item.cap))}
                </td>

                <td>
                    ${esc(decisionFusionNumberText(item.quality_score ?? item.score, 2))}
                </td>

                <td class="expr">
                    ${esc(item.reason || item.weight_reason || item.portfolio_role || "--")}
                </td>
            </tr>
        `;
    });
}

function decisionFusionRenderRiskBox(payload) {
    const target = document.getElementById("decisionFusionRiskBox");

    if (!target) {
        return;
    }

    const rows = decisionFusionRiskRows(payload);

    target.innerHTML = "";

    if (!rows.length) {
        target.innerHTML = `
            <div class="summary-item">
                当前暂无额外融合层风控约束。仍需以组合仓位、单股上限、主题集中度和相关性约束为准。
            </div>
        `;

        return;
    }

    rows.slice(0, 12).forEach(item => {
        if (typeof item === "string") {
            target.innerHTML += `
                <div class="summary-item">
                    ${esc(item)}
                </div>
            `;
            return;
        }

        target.innerHTML += `
            <div class="summary-item">
                <strong>${esc(item.name || item.type || item.constraint || "--")}</strong>
                ：${esc(item.value || item.message || item.reason || "--")}
                <div class="muted-text">
                    ${esc(item.action || item.effect || item.note || "")}
                </div>
            </div>
        `;
    });
}

function decisionFusionRenderRecommendationBox(payload) {
    const target = document.getElementById("decisionFusionRecommendationBox");

    if (!target) {
        return;
    }

    const rows = decisionFusionRecommendationRows(payload);

    target.innerHTML = "";

    if (!rows.length) {
        target.innerHTML = `
            <div class="summary-item">
                下一步：继续积累 Alpha forward test、策略模块相关性样本和组合回撤记录，再让融合层从“结构约束”逐步升级到“收益验证约束”。
            </div>
        `;

        return;
    }

    rows.slice(0, 12).forEach(item => {
        if (typeof item === "string") {
            target.innerHTML += `
                <div class="summary-item">
                    ${esc(item)}
                </div>
            `;
            return;
        }

        target.innerHTML += `
            <div class="summary-item">
                <strong>${esc(item.name || item.key || item.title || "--")}</strong>
                ：${esc(item.value || item.message || item.reason || item.action || "--")}
            </div>
        `;
    });
}

function renderDecisionFusion(data) {
    const panelExists = document.getElementById("decisionFusionMessage");

    if (!panelExists) {
        return;
    }

    if (!data || data.ok === false) {
        decisionFusionRenderEmpty(
            data?.message || "读取融合决策层失败。"
        );

        return;
    }

    const payload = decisionFusionExtractPayload(data);

    if (
        !payload
        ||
        payload.ok === false
        ||
        Object.keys(payload).length === 0
    ) {
        decisionFusionRenderEmpty(
            payload?.message || data.message || "融合决策层返回为空。"
        );

        return;
    }

    decisionFusionRenderSummary(payload, data);
    decisionFusionRenderCandidateTable(payload);
    decisionFusionRenderWeightTable(payload);
    decisionFusionRenderRiskBox(payload);
    decisionFusionRenderRecommendationBox(payload);
}

async function loadDecisionFusion() {
    const data = await fetchJsonSingleFlight(
        "/api/decision-fusion/latest",
        {
            timeoutMs: 90000
        }
    );

    renderDecisionFusion(data);
}

async function refreshDecisionFusion() {
    await runAdminAction("/api/decision-fusion/refresh", async () => {
        const data = await fetchAdminJson(
            "/api/decision-fusion/refresh",
            {
                method: "POST",
                timeoutMs: 180000
            }
        );

        alert(data.message || "融合决策层刷新请求已完成");

        renderDecisionFusion(data);

        return data;
    });
}

function bindDecisionFusionButtons() {
    const readButton = document.getElementById("decisionFusionReadButton");

    if (
        readButton
        &&
        readButton.dataset.decisionFusionBound !== "true"
    ) {
        readButton.addEventListener("click", () => {
            loadDecisionFusion().catch(error => {
                console.error("融合决策层读取异常：", error);
            });
        });

        readButton.dataset.decisionFusionBound = "true";
    }

    const refreshButton = document.getElementById("decisionFusionRefreshButton");

    if (
        refreshButton
        &&
        refreshButton.dataset.decisionFusionBound !== "true"
    ) {
        refreshButton.addEventListener("click", () => {
            refreshDecisionFusion().catch(error => {
                console.error("融合决策层刷新异常：", error);
            });
        });

        refreshButton.dataset.decisionFusionBound = "true";
    }
}

const showViewBeforeDecisionFusion = showView;

showView = function(name, element) {
    showViewBeforeDecisionFusion(name, element);

    if (name === "decision-fusion") {
        bindDecisionFusionButtons();

        loadDecisionFusion().catch(error => {
            console.error("融合决策层加载异常：", error);
        });
    }
};

window.addEventListener("DOMContentLoaded", () => {
    bindDecisionFusionButtons();

    loadDecisionFusion().catch(error => {
        console.error("融合决策层初始化异常：", error);
    });

    scheduleSafeInterval(loadDecisionFusion, 180000);
});
/* === YAOHENG_DECISION_FUSION_UI_END === */
