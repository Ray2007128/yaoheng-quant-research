/* ==========================================================
   曜衡 AI 投研台
   Dashboard 前端逻辑
   ========================================================== */

let cachedCandidates = []


/* ==========================================================
   基础工具
   ========================================================== */

function esc(value){
    const div =
        document.createElement(
            "div"
        )

    div.innerText =
        String(
            value ?? ""
        )

    return div.innerHTML
}


function showView(
    name,
    element
){
    document
        .querySelectorAll(
            ".view"
        )
        .forEach(
            item =>
                item.classList.remove(
                    "active"
                )
        )

    const targetView =
        document.getElementById(
            "view-" + name
        )

    if(
        targetView
    ){
        targetView.classList.add(
            "active"
        )
    }

    document
        .querySelectorAll(
            ".menu-item"
        )
        .forEach(
            item =>
                item.classList.remove(
                    "active"
                )
        )

    if(
        element
    ){
        element.classList.add(
            "active"
        )
    }

    if(
        name === "history"
    ){
        loadHistoryDashboard()
    }
}


function statusHtml(
    name,
    enabled,
    detail=""
){
    const state =
        enabled
            ? "running"
            : "stopped"

    const label =
        enabled
            ? "运行中"
            : "已暂停"

    return `
        <span class="dot ${state}">
        </span>

        <strong>
            ${esc(name)}
        </strong>

        <span>
            ${esc(label)}
        </span>

        <span>
            ${esc(detail)}
        </span>
    `
}


function formatUptime(
    seconds
){
    const total =
        Number(
            seconds || 0
        )

    const hours =
        Math.floor(
            total / 3600
        )

    const minutes =
        Math.floor(
            (
                total % 3600
            )
            / 60
        )

    const secs =
        total % 60

    return (
        `${hours}h `
        + `${minutes}m `
        + `${secs}s`
    )
}


/*
Railway 默认使用 UTC 时间。

后端目前存在两种常见时间格式：

1. 2026-06-06 10:51:44
2. 2026-06-06T10:51:44.123456Z

如果时间中没有明确时区，
这里会按照 UTC 解析，
再自动转换成当前浏览器所在设备的本地时间。

因此：
- 在中国打开网页：显示北京时间
- 在英国打开网页：显示英国当地时间
*/
function formatLocalTime(
    value,
    emptyText="--"
){
    if(
        !value
        ||
        value === "--"
    ){
        return emptyText
    }

    const originalValue =
        String(
            value
        ).trim()

    /*
    只有时分秒，没有日期。
    无法可靠换算时区，原样返回。
    */
    if(
        /^\d{2}:\d{2}:\d{2}$/.test(
            originalValue
        )
    ){
        return originalValue
    }

    let parseValue =
        originalValue

    /*
    Railway 中常见的无时区格式：
    2026-06-06 10:51:44
    默认按 UTC 处理。
    */
    if(
        /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(\.\d+)?$/.test(
            parseValue
        )
    ){
        parseValue =
            parseValue
                .replace(
                    " ",
                    "T"
                )
            +
            "Z"
    }

    /*
    ISO 格式但没有 Z 或 UTC 偏移量：
    2026-06-06T10:51:44
    同样默认按 UTC 处理。
    */
    else if(
        /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$/.test(
            parseValue
        )
    ){
        parseValue =
            parseValue
            +
            "Z"
    }

    const parsedDate =
        new Date(
            parseValue
        )

    if(
        Number.isNaN(
            parsedDate.getTime()
        )
    ){
        return originalValue
    }

    return parsedDate.toLocaleString(
        "zh-CN",

        {
            year:
                "numeric",

            month:
                "2-digit",

            day:
                "2-digit",

            hour:
                "2-digit",

            minute:
                "2-digit",

            second:
                "2-digit",

            hour12:
                false
        }
    )
}


function friendlyTime(
    value,
    emptyText
){
    return formatLocalTime(
        value,
        emptyText
    )
}


function friendlyError(
    firstError,
    secondError
){
    const firstOk =
        !firstError
        ||
        firstError === "--"

    const secondOk =
        !secondError
        ||
        secondError === "--"

    if(
        firstOk
        &&
        secondOk
    ){
        return "暂无异常"
    }

    const messages = []

    if(
        !firstOk
    ){
        messages.push(
            firstError
        )
    }

    if(
        !secondOk
    ){
        messages.push(
            secondError
        )
    }

    return messages.join(
        " | "
    )
}


function signalBadgeClass(
    value
){
    if(
        value === "偏强"
        ||
        value === "短线转强"
    ){
        return "green"
    }

    if(
        value === "偏弱"
        ||
        value === "短线转弱"
    ){
        return "red"
    }

    return "blue"
}


function riskBadgeClass(
    value
){
    if(
        value === "高波动"
    ){
        return "red"
    }

    if(
        value === "波动偏高"
    ){
        return "amber"
    }

    return "green"
}


function categoryClass(
    category
){
    if(
        category === "已提交 Alpha"
    ){
        return "green"
    }

    if(
        category === "可用 Alpha"
    ){
        return "blue"
    }

    if(
        category === "潜力 Alpha"
    ){
        return "amber"
    }

    return "red"
}


function normalizeRows(
    data
){
    if(
        Array.isArray(
            data
        )
    ){
        return data
    }

    if(
        data
        &&
        Array.isArray(
            data.rows
        )
    ){
        return data.rows
    }

    if(
        data
        &&
        Array.isArray(
            data.snapshots
        )
    ){
        return data.snapshots
    }

    if(
        data
        &&
        Array.isArray(
            data.history
        )
    ){
        return data.history
    }

    return []
}


/* ==========================================================
   通用请求
   ========================================================== */

async function fetchJson(
    url,
    options={}
){
    try{
        const response =
            await fetch(
                url,
                options
            )

        const data =
            await response.json()

        return data

    }catch(error){
        return {
            ok:
                false,

            message:
                "前端请求失败",

            detail:
                String(
                    error
                )
        }
    }
}


async function postAndAlert(
    url
){
    const data =
        await fetchJson(
            url,

            {
                method:
                    "POST"
            }
        )

    alert(
        data.message
        ||
        "请求已完成"
    )

    await loadSystemStatus()

    return data
}


/* ==========================================================
   剪贴板
   ========================================================== */

async function copyText(
    text
){
    try{
        await navigator
            .clipboard
            .writeText(
                String(
                    text
                )
            )

        alert(
            "已复制到剪贴板"
        )

    }catch(error){
        alert(
            "复制失败，请手动复制"
        )
    }
}


function copyCandidateId(
    alphaId
){
    copyText(
        alphaId
    )
}


function copyAllCandidateIds(){
    const ids =
        cachedCandidates

            .map(
                item =>
                    item.id
            )

            .filter(
                item =>
                    item
                    &&
                    item !== "--"
            )

    if(
        ids.length === 0
    ){
        alert(
            "目前没有候选 ID"
        )

        return
    }

    copyText(
        ids.join(
            "\n"
        )
    )
}


/* ==========================================================
   按钮操作：Brain 与流水线
   ========================================================== */

async function loginBrain(){
    await postAndAlert(
        "/api/brain/login"
    )

    await loadBrainStatus()
}


async function startPipeline(){
    await postAndAlert(
        "/api/pipeline/start"
    )

    await loadBrainStatus()
}


async function stopPipeline(){
    await postAndAlert(
        "/api/pipeline/stop"
    )
}


/* ==========================================================
   按钮操作：Alpha 工厂
   ========================================================== */

async function startFactory(){
    await postAndAlert(
        "/api/alpha-factory/start"
    )
}


async function stopFactory(){
    await postAndAlert(
        "/api/alpha-factory/stop"
    )
}


async function generateAlpha(){
    await postAndAlert(
        "/api/alpha/generate"
    )
}


/* ==========================================================
   按钮操作：候选扫描器
   ========================================================== */

async function startScanner(){
    await postAndAlert(
        "/api/candidate-scanner/start"
    )
}


async function stopScanner(){
    await postAndAlert(
        "/api/candidate-scanner/stop"
    )
}


async function scanCandidatesNow(){
    await postAndAlert(
        "/api/candidate-scanner/scan-now"
    )

    await loadCandidates()
}


/* ==========================================================
   按钮操作：Alpha 变异器
   ========================================================== */

async function startMutator(){
    await postAndAlert(
        "/api/auto-mutator/start"
    )
}


async function stopMutator(){
    await postAndAlert(
        "/api/auto-mutator/stop"
    )
}


async function mutateAlpha(){
    const data =
        await postAndAlert(
            "/api/alpha/mutate"
        )

    if(
        data.ok
    ){
        await loadMutations()
    }
}


/* ==========================================================
   按钮操作：模拟引擎
   ========================================================== */

async function startEngine(){
    await postAndAlert(
        "/api/engine/start"
    )
}


async function stopEngine(){
    await postAndAlert(
        "/api/engine/stop"
    )
}


/* ==========================================================
   按钮操作：市场行情
   ========================================================== */

async function refreshMarketData(){
    const data =
        await fetchJson(
            "/api/market/refresh",

            {
                method:
                    "POST"
            }
        )

    alert(
        data.message
        ||
        "行情刷新请求已完成"
    )

    await loadMarketData()

    await loadSignals()

    await loadSystemStatus()

    await loadHistoryDashboard()
}


/* ==========================================================
   按钮操作：市场信号
   ========================================================== */

async function startSignalEngine(){
    await postAndAlert(
        "/api/signals/start"
    )

    await loadSignals()

    await loadHistoryDashboard()
}


async function stopSignalEngine(){
    await postAndAlert(
        "/api/signals/stop"
    )

    await loadSignals()
}


async function refreshSignals(){
    const data =
        await fetchJson(
            "/api/signals/refresh",

            {
                method:
                    "POST"
            }
        )

    alert(
        data.message
        ||
        "信号刷新请求已完成"
    )

    await loadSignals()

    await loadSystemStatus()

    await loadHistoryDashboard()
}


/* ==========================================================
   按钮操作：历史数据
   ========================================================== */

async function runHistoryBackfillNow(){
    const data =
        await fetchJson(
            "/api/history-backfill/run-now",

            {
                method:
                    "POST"
            }
        )

    alert(
        data.message
        ||
        "历史补漏任务已经提交"
    )

    await loadHistoryBackfillStatus()
}


async function saveSignalSnapshotNow(){
    const data =
        await fetchJson(
            "/api/signal-store/save-now",

            {
                method:
                    "POST"
            }
        )

    alert(
        data.message
        ||
        "信号快照保存请求已完成"
    )

    await loadSignalStoreStatus()

    await loadRecentSignalHistory()
}


/* ==========================================================
   加载 Brain 状态
   ========================================================== */

async function loadBrainStatus(){
    const data =
        await fetchJson(
            "/api/brain/status"
        )

    const element =
        document.getElementById(
            "brainStatus"
        )

    if(
        !element
    ){
        return
    }

    element.innerText =
        data.connected

            ? "已连接 Brain"

            : (
                `未连接：`
                + `${data.message || "--"}`
            )
}


/* ==========================================================
   加载模拟 Research Stream
   ========================================================== */

async function loadRuntime(){
    const data =
        await fetchJson(
            "/api/runtime"
        )

    const stream =
        document.getElementById(
            "stream"
        )

    if(
        !stream
    ){
        return
    }

    stream.innerHTML = ""

    ;(
        data.stream
        ||
        []
    ).forEach(
        item => {
            const pnlClass =
                Number(
                    item.pnl
                ) >= 0

                    ? "green-text"

                    : "red-text"

            stream.innerHTML += `
                <div class="stream-item">

                    <div class="stream-top">

                        <div class="stream-time">
                            ${esc(item.time)}
                        </div>

                        <div class="stream-state">
                            ${esc(item.state)}
                        </div>

                    </div>

                    <div>
                        ${esc(item.signal)}
                    </div>

                    <div>
                        ${esc(item.ticker)}
                        ·
                        ${esc(item.action)}
                        ·

                        <span class="${pnlClass}">
                            ${esc(item.pnl)}%
                        </span>
                    </div>

                </div>
            `
        }
    )
}


/* ==========================================================
   加载 Alpaca 市场观察
   ========================================================== */

async function loadMarketData(){
    const data =
        await fetchJson(
            "/api/market/snapshot"
        )

    const status =
        data.status
        ||
        {}

    const marketConnected =
        document.getElementById(
            "marketConnected"
        )

    const marketAuthenticated =
        document.getElementById(
            "marketAuthenticated"
        )

    const marketWatchlist =
        document.getElementById(
            "marketWatchlist"
        )

    const marketReady =
        document.getElementById(
            "marketReady"
        )

    const marketMessage =
        document.getElementById(
            "marketMessage"
        )

    const marketHistoryRefresh =
        document.getElementById(
            "marketHistoryRefresh"
        )

    const marketRealtimeUpdate =
        document.getElementById(
            "marketRealtimeUpdate"
        )

    const marketError =
        document.getElementById(
            "marketError"
        )

    if(
        marketConnected
    ){
        marketConnected.innerText =
            status.connected

                ? "已连接"

                : "未连接"
    }

    if(
        marketAuthenticated
    ){
        marketAuthenticated.innerText =
            status.authenticated

                ? "已认证"

                : "未认证"
    }

    if(
        marketWatchlist
    ){
        marketWatchlist.innerText =
            data.watchlist_count
            ||
            0
    }

    if(
        marketReady
    ){
        marketReady.innerText =
            data.ready_count
            ||
            0
    }

    if(
        marketMessage
    ){
        marketMessage.innerText =
            (
                "状态："
                +
                (
                    status.last_message
                    ||
                    "--"
                )
            )
    }

    if(
        marketHistoryRefresh
    ){
        marketHistoryRefresh.innerText =
            (
                "最近历史刷新："
                +
                friendlyTime(
                    status.history_last_refresh,

                    "等待首次刷新"
                )
            )
    }

    if(
        marketRealtimeUpdate
    ){
        marketRealtimeUpdate.innerText =
            (
                "最近实时推送："
                +
                friendlyTime(
                    status.realtime_last_update,

                    "等待实时分钟线"
                )
            )
    }

    if(
        marketError
    ){
        marketError.innerText =
            (
                "最近错误："
                +
                friendlyError(
                    status.last_error,

                    status.history_last_error
                )
            )
    }

    const table =
        document.getElementById(
            "marketTable"
        )

    if(
        !table
    ){
        return
    }

    table.innerHTML = ""

    const rows =
        data.rows
        ||
        []

    if(
        rows.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="10">
                    等待行情初始化
                </td>
            </tr>
        `

        return
    }

    rows.forEach(
        item => {
            const changeClass =
                Number(
                    item.change_pct
                ) >= 0

                    ? "green-text"

                    : "red-text"

            table.innerHTML += `
                <tr>

                    <td>
                        <strong>
                            ${esc(item.symbol)}
                        </strong>
                    </td>

                    <td>
                        ${esc(item.price)}
                    </td>

                    <td class="${changeClass}">
                        ${esc(item.change_pct)}%
                    </td>

                    <td>
                        ${esc(item.previous_close)}
                    </td>

                    <td>
                        ${esc(item.open)}
                    </td>

                    <td>
                        ${esc(item.high)}
                    </td>

                    <td>
                        ${esc(item.low)}
                    </td>

                    <td>
                        ${esc(item.volume)}
                    </td>

                    <td>
                        ${esc(
                            friendlyTime(
                                item.updated_at,
                                "--"
                            )
                        )}
                    </td>

                    <td>
                        ${esc(item.source)}
                    </td>

                </tr>
            `
        }
    )
}


/* ==========================================================
   加载市场信号
   ========================================================== */

async function loadSignals(){
    const data =
        await fetchJson(
            "/api/signals/snapshot"
        )

    const status =
        data.status
        ||
        {}

    const summary =
        data.summary
        ||
        {}

    const valueMap = {
        signalTotal:
            summary.total_symbols
            ||
            0,

        signalStrong:
            summary.strong_count
            ||
            0,

        signalWeak:
            summary.weak_count
            ||
            0,

        signalVolatile:
            summary.volatile_count
            ||
            0,

        signalNearHigh:
            summary.near_high_count
            ||
            0,

        signalNearLow:
            summary.near_low_count
            ||
            0
    }

    Object
        .entries(
            valueMap
        )
        .forEach(
            (
                [
                    id,
                    value
                ]
            ) => {
                const element =
                    document.getElementById(
                        id
                    )

                if(
                    element
                ){
                    element.innerText =
                        value
                }
            }
        )

    const signalLastRefresh =
        document.getElementById(
            "signalLastRefresh"
        )

    if(
        signalLastRefresh
    ){
        signalLastRefresh.innerText =
            friendlyTime(
                status.last_refresh,

                "等待首次刷新"
            )
    }

    const signalEngineState =
        document.getElementById(
            "signalEngineState"
        )

    if(
        signalEngineState
    ){
        signalEngineState.innerText =
            status.started

                ? "运行中"

                : "已暂停"
    }

    const signalMessage =
        document.getElementById(
            "signalMessage"
        )

    if(
        signalMessage
    ){
        signalMessage.innerText =
            (
                "状态："
                +
                (
                    data.waiting_for_market_data

                        ? "等待行情初始化"

                        : (
                            status.last_message
                            ||
                            "--"
                        )
                )
            )
    }

    const signalError =
        document.getElementById(
            "signalError"
        )

    if(
        signalError
    ){
        signalError.innerText =
            (
                "最近错误："
                +
                (
                    !status.last_error
                    ||
                    status.last_error === "--"

                        ? "暂无异常"

                        : status.last_error
                )
            )
    }

    const highlights =
        document.getElementById(
            "signalHighlights"
        )

    if(
        highlights
    ){
        highlights.innerHTML = ""

        if(
            data.waiting_for_market_data
        ){
            highlights.innerHTML = `
                <div class="summary-item">
                    等待行情缓存初始化完成
                </div>
            `
        }

        else{
            highlights.innerHTML = `
                <div class="summary-item">
                    强势：
                    ${esc(
                        (
                            summary.top_strong
                            ||
                            []
                        ).join(", ")
                        ||
                        "--"
                    )}
                </div>

                <div class="summary-item">
                    弱势：
                    ${esc(
                        (
                            summary.top_weak
                            ||
                            []
                        ).join(", ")
                        ||
                        "--"
                    )}
                </div>

                <div class="summary-item">
                    高波动：
                    ${esc(
                        (
                            summary.top_volatile
                            ||
                            []
                        ).join(", ")
                        ||
                        "--"
                    )}
                </div>
            `
        }
    }

    const table =
        document.getElementById(
            "signalTable"
        )

    if(
        !table
    ){
        return
    }

    table.innerHTML = ""

    const rows =
        data.rows
        ||
        []

    if(
        rows.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="12">
                    等待行情初始化或暂无有效市场信号
                </td>
            </tr>
        `

        return
    }

    rows.forEach(
        item => {
            const changeClass =
                Number(
                    item.change_pct
                ) >= 0

                    ? "green-text"

                    : "red-text"

            table.innerHTML += `
                <tr>

                    <td>
                        <strong>
                            ${esc(item.symbol)}
                        </strong>
                    </td>

                    <td>
                        ${esc(item.price)}
                    </td>

                    <td class="${changeClass}">
                        ${esc(item.change_pct)}%
                    </td>

                    <td>
                        <span
                            class="badge ${signalBadgeClass(item.direction)}"
                        >
                            ${esc(item.direction)}
                        </span>
                    </td>

                    <td>
                        <span
                            class="badge ${riskBadgeClass(item.risk)}"
                        >
                            ${esc(item.risk)}
                        </span>
                    </td>

                    <td>
                        ${esc(item.signal)}
                    </td>

                    <td>
                        ${esc(item.intraday_range_pct)}%
                    </td>

                    <td>
                        ${esc(item.short_momentum_pct)}%
                    </td>

                    <td>
                        ${esc(item.volume_ratio)}
                    </td>

                    <td>
                        ${esc(item.position_in_range)}
                    </td>

                    <td>
                        <strong>
                            ${esc(item.score)}
                        </strong>
                    </td>

                    <td>
                        ${esc(item.history_points)}
                    </td>

                </tr>
            `
        }
    )
}


/* ==========================================================
   加载历史分钟线补漏状态
   ========================================================== */

async function loadHistoryBackfillStatus(){
    const data =
        await fetchJson(
            "/api/history-backfill/status"
        )

    const status =
        data.status
        ||
        {}

    /*
    当前 main.py 已经确定采用以下配置：
    - 启动后延迟 12 秒首次补漏
    - 每隔 6 小时自动补漏一次

    如果后端后续返回 automation 字段，
    页面优先读取后端实时数据。
    */
    const automation =
        data.automation
        ||
        {}

    const automationEnabled =
        automation.enabled
        ??
        true

    const initialDelaySeconds =
        automation.initial_delay_seconds
        ??
        12

    const intervalSeconds =
        automation.interval_seconds
        ??
        (
            6
            *
            60
            *
            60
        )

    const intervalHours =
        Number(
            automation.interval_hours
            ??
            (
                intervalSeconds
                /
                3600
            )
        )

    const historyBackfillRunning =
        document.getElementById(
            "historyBackfillRunning"
        )

    const historyBackfillLastSuccess =
        document.getElementById(
            "historyBackfillLastSuccess"
        )

    const historyBackfillFetchedRows =
        document.getElementById(
            "historyBackfillFetchedRows"
        )

    const historyBackfillSavedRows =
        document.getElementById(
            "historyBackfillSavedRows"
        )

    const historyBackfillMessage =
        document.getElementById(
            "historyBackfillMessage"
        )

    const historyBackfillAttempt =
        document.getElementById(
            "historyBackfillAttempt"
        )

    const historyBackfillWindow =
        document.getElementById(
            "historyBackfillWindow"
        )

    const historyBackfillSymbols =
        document.getElementById(
            "historyBackfillSymbols"
        )

    const historyBackfillFiles =
        document.getElementById(
            "historyBackfillFiles"
        )

    const historyBackfillError =
        document.getElementById(
            "historyBackfillError"
        )

    const historyBackfillAutomation =
        document.getElementById(
            "historyBackfillAutomation"
        )

    const historyBackfillInitialDelay =
        document.getElementById(
            "historyBackfillInitialDelay"
        )

    const historyBackfillFrequency =
        document.getElementById(
            "historyBackfillFrequency"
        )

    const historyBackfillNextRun =
        document.getElementById(
            "historyBackfillNextRun"
        )

    if(
        historyBackfillRunning
    ){
        historyBackfillRunning.innerText =
            status.running

                ? "执行中"

                : "空闲"
    }

    if(
        historyBackfillLastSuccess
    ){
        historyBackfillLastSuccess.innerText =
            friendlyTime(
                status.last_success,

                "尚未成功执行"
            )
    }

    if(
        historyBackfillFetchedRows
    ){
        historyBackfillFetchedRows.innerText =
            status.last_fetched_rows
            ||
            0
    }

    if(
        historyBackfillSavedRows
    ){
        historyBackfillSavedRows.innerText =
            status.last_saved_rows
            ||
            0
    }

    if(
        historyBackfillMessage
    ){
        historyBackfillMessage.innerText =
            (
                "状态："
                +
                (
                    status.last_message
                    ||
                    "--"
                )
            )
    }

    if(
        historyBackfillAttempt
    ){
        historyBackfillAttempt.innerText =
            (
                "最近执行："
                +
                friendlyTime(
                    status.last_attempt,

                    "尚未执行"
                )
            )
    }

    if(
        historyBackfillWindow
    ){
        historyBackfillWindow.innerText =
            (
                "补漏区间："
                +
                friendlyTime(
                    status.last_start,

                    "--"
                )
                +
                " → "
                +
                friendlyTime(
                    status.last_end,

                    "--"
                )
            )
    }

    if(
        historyBackfillSymbols
    ){
        historyBackfillSymbols.innerText =
            (
                "扫描股票数："
                +
                String(
                    status.last_symbol_count
                    ||
                    0
                )
            )
    }

    if(
        historyBackfillFiles
    ){
        historyBackfillFiles.innerText =
            (
                "更新文件数："
                +
                String(
                    status.last_files_updated
                    ||
                    0
                )
            )
    }

    if(
        historyBackfillError
    ){
        historyBackfillError.innerText =
            (
                "最近错误："
                +
                (
                    !status.last_error
                    ||
                    status.last_error === "--"

                        ? "暂无异常"

                        : status.last_error
                )
            )
    }

    if(
        historyBackfillAutomation
    ){
        historyBackfillAutomation.innerText =
            (
                "自动补漏："
                +
                (
                    automationEnabled

                        ? "已启用"

                        : "已暂停"
                )
            )
    }

    if(
        historyBackfillInitialDelay
    ){
        historyBackfillInitialDelay.innerText =
            (
                "启动后首次补漏：延迟 "
                +
                String(
                    initialDelaySeconds
                )
                +
                " 秒"
            )
    }

    if(
        historyBackfillFrequency
    ){
        historyBackfillFrequency.innerText =
            (
                "自动补漏频率：每 "
                +
                String(
                    intervalHours
                )
                +
                " 小时"
            )
    }

    if(
        historyBackfillNextRun
    ){
        historyBackfillNextRun.innerText =
            (
                "下次预计补漏："
                +
                friendlyTime(
                    automation.next_run_at,

                    "等待后端返回下次运行时间"
                )
            )
    }
}


/* ==========================================================
   加载市场信号快照存储状态
   ========================================================== */

async function loadSignalStoreStatus(){
    const data =
        await fetchJson(
            "/api/signal-store/status"
        )

    const status =
        data.status
        ||
        {}

    const signalStoreState =
        document.getElementById(
            "signalStoreState"
        )

    const signalStoreLastSaved =
        document.getElementById(
            "signalStoreLastSaved"
        )

    const signalStoreTotalSnapshots =
        document.getElementById(
            "signalStoreTotalSnapshots"
        )

    const signalStoreTotalRows =
        document.getElementById(
            "signalStoreTotalRows"
        )

    const signalStoreMessage =
        document.getElementById(
            "signalStoreMessage"
        )

    const signalStoreInterval =
        document.getElementById(
            "signalStoreInterval"
        )

    const signalStoreLatestRows =
        document.getElementById(
            "signalStoreLatestRows"
        )

    const signalStoreLatestFile =
        document.getElementById(
            "signalStoreLatestFile"
        )

    const signalStoreError =
        document.getElementById(
            "signalStoreError"
        )

    if(
        signalStoreState
    ){
        signalStoreState.innerText =
            status.started

                ? "运行中"

                : "已暂停"
    }

    if(
        signalStoreLastSaved
    ){
        signalStoreLastSaved.innerText =
            friendlyTime(
                status.last_saved_at,

                "尚未保存"
            )
    }

    if(
        signalStoreTotalSnapshots
    ){
        signalStoreTotalSnapshots.innerText =
            status.total_snapshots
            ||
            0
    }

    if(
        signalStoreTotalRows
    ){
        signalStoreTotalRows.innerText =
            status.total_rows
            ||
            0
    }

    if(
        signalStoreMessage
    ){
        signalStoreMessage.innerText =
            (
                "状态："
                +
                (
                    status.last_message
                    ||
                    "--"
                )
            )
    }

    if(
        signalStoreInterval
    ){
        signalStoreInterval.innerText =
            (
                "自动保存频率："
                +
                String(
                    status.interval_seconds
                    ||
                    "--"
                )
                +
                " 秒"
            )
    }

    if(
        signalStoreLatestRows
    ){
        signalStoreLatestRows.innerText =
            (
                "最近保存标的数："
                +
                String(
                    status.latest_row_count
                    ||
                    0
                )
            )
    }

    if(
        signalStoreLatestFile
    ){
        signalStoreLatestFile.innerText =
            (
                "最近历史文件："
                +
                (
                    status.latest_file
                    ||
                    "--"
                )
            )
    }

    if(
        signalStoreError
    ){
        signalStoreError.innerText =
            (
                "最近错误："
                +
                (
                    !status.last_error
                    ||
                    status.last_error === "--"

                        ? "暂无异常"

                        : status.last_error
                )
            )
    }
}


/* ==========================================================
   加载最近信号历史快照
   ========================================================== */

async function loadRecentSignalHistory(){
    const data =
        await fetchJson(
            "/api/signal-store/recent?limit=30"
        )

    const rows =
        normalizeRows(
            data
        )

    const table =
        document.getElementById(
            "recentHistoryTable"
        )

    if(
        !table
    ){
        return
    }

    table.innerHTML = ""

    if(
        rows.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="7">
                    暂无历史快照
                </td>
            </tr>
        `

        return
    }

    rows
        .slice()
        .reverse()
        .forEach(
            item => {
                const summary =
                    item.summary
                    ||
                    {}

                table.innerHTML += `
                    <tr>

                        <td>
                            ${esc(
                                friendlyTime(
                                    item.saved_at,
                                    "--"
                                )
                            )}
                        </td>

                        <td>
                            ${esc(item.row_count ?? 0)}
                        </td>

                        <td>
                            ${esc(summary.strong_count ?? 0)}
                        </td>

                        <td>
                            ${esc(summary.weak_count ?? 0)}
                        </td>

                        <td>
                            ${esc(summary.volatile_count ?? 0)}
                        </td>

                        <td>
                            ${esc(summary.near_high_count ?? 0)}
                        </td>

                        <td>
                            ${esc(summary.near_low_count ?? 0)}
                        </td>

                    </tr>
                `
            }
        )
}


/* ==========================================================
   加载指定股票信号历史
   ========================================================== */

async function loadSymbolSignalHistory(){
    const input =
        document.getElementById(
            "historySymbolInput"
        )

    const summary =
        document.getElementById(
            "symbolHistorySummary"
        )

    const table =
        document.getElementById(
            "symbolHistoryTable"
        )

    if(
        !input
        ||
        !table
    ){
        return
    }

    const symbol =
        String(
            input.value
            ||
            ""
        )
            .trim()
            .toUpperCase()

    if(
        !symbol
    ){
        alert(
            "请输入股票代码"
        )

        return
    }

    const data =
        await fetchJson(
            "/api/signal-store/symbol/"
            +
            encodeURIComponent(
                symbol
            )
            +
            "?limit=200"
        )

    const rows =
        normalizeRows(
            data
        )

    table.innerHTML = ""

    if(
        summary
    ){
        summary.innerText =
            (
                `${symbol}：`
                +
                `共读取 ${rows.length} 条历史记录`
            )
    }

    if(
        rows.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="10">
                    暂无 ${esc(symbol)} 的历史信号记录
                </td>
            </tr>
        `

        return
    }

    rows
        .slice()
        .reverse()
        .forEach(
            item => {
                const changeClass =
                    Number(
                        item.change_pct
                    ) >= 0

                        ? "green-text"

                        : "red-text"

                table.innerHTML += `
                    <tr>

                        <td>
                            ${esc(
                                friendlyTime(
                                    item.saved_at,
                                    "--"
                                )
                            )}
                        </td>

                        <td>
                            <strong>
                                ${esc(item.symbol || symbol)}
                            </strong>
                        </td>

                        <td>
                            ${esc(item.price ?? "--")}
                        </td>

                        <td class="${changeClass}">
                            ${esc(item.change_pct ?? "--")}%
                        </td>

                        <td>
                            <span
                                class="badge ${signalBadgeClass(item.direction)}"
                            >
                                ${esc(item.direction || "--")}
                            </span>
                        </td>

                        <td>
                            <span
                                class="badge ${riskBadgeClass(item.risk)}"
                            >
                                ${esc(item.risk || "--")}
                            </span>
                        </td>

                        <td>
                            ${esc(item.signal || "--")}
                        </td>

                        <td>
                            ${esc(item.short_momentum_pct ?? "--")}%
                        </td>

                        <td>
                            ${esc(item.volume_ratio ?? "--")}
                        </td>

                        <td>
                            <strong>
                                ${esc(item.score ?? "--")}
                            </strong>
                        </td>

                    </tr>
                `
            }
        )
}


/* ==========================================================
   加载完整历史数据页面
   ========================================================== */

async function loadHistoryDashboard(){
    await loadHistoryBackfillStatus()

    await loadSignalStoreStatus()

    await loadRecentSignalHistory()
}


/* ==========================================================
   加载系统总览
   ========================================================== */

async function loadSystemStatus(){
    const data =
        await fetchJson(
            "/api/system/status"
        )

    const stats =
        data.stats
        ||
        {}

    const dispatcher =
        data.dispatcher
        ||
        {}

    const pipelineStatus =
        document.getElementById(
            "pipelineStatus"
        )

    if(
        pipelineStatus
    ){
        pipelineStatus.innerText =
            data.pipeline_enabled

                ? "流水线：运行中"

                : "流水线：已暂停"
    }

    const valueMap = {
        uptime:
            formatUptime(
                data.uptime_seconds
            ),

        factoryRounds:
            stats.factory_rounds
            ||
            0,

        mutatorRounds:
            stats.mutator_rounds
            ||
            0,

        scannerRounds:
            stats.scanner_rounds
            ||
            0,

        generatedTotal:
            (
                stats.factory_generated
                ||
                0
            )
            +
            (
                stats.mutator_generated
                ||
                0
            ),

        enqueuedTotal:
            stats.dispatcher_enqueued
            ||
            0,

        successTotal:
            stats.dispatcher_success
            ||
            0,

        retryWaiting:
            dispatcher.retry_waiting_count
            ||
            0,

        queuePending:
            dispatcher.pending_count
            ||
            0,

        queueRetry:
            dispatcher.retry_waiting_count
            ||
            0,

        queueSuccess:
            stats.dispatcher_success
            ||
            0,

        queueFailed:
            stats.dispatcher_permanent_failed
            ||
            0
    }

    Object
        .entries(
            valueMap
        )
        .forEach(
            (
                [
                    id,
                    value
                ]
            ) => {
                const element =
                    document.getElementById(
                        id
                    )

                if(
                    element
                ){
                    element.innerText =
                        value
                }
            }
        )

    const factoryStatus =
        document.getElementById(
            "factoryStatus"
        )

    if(
        factoryStatus
    ){
        factoryStatus.innerHTML =
            statusHtml(
                "Alpha 工厂",

                data.alpha_factory_enabled,

                "每 180 秒一轮"
            )
    }

    const scannerStatus =
        document.getElementById(
            "scannerStatus"
        )

    if(
        scannerStatus
    ){
        scannerStatus.innerHTML =
            statusHtml(
                "候选扫描器",

                data.candidate_scanner_enabled,

                "每 300 秒一轮"
            )
    }

    const mutatorStatus =
        document.getElementById(
            "mutatorStatus"
        )

    if(
        mutatorStatus
    ){
        mutatorStatus.innerHTML =
            statusHtml(
                "自动变异器",

                data.auto_mutator_enabled,

                "每 180 秒一轮"
            )
    }

    const dispatcherStatus =
        document.getElementById(
            "dispatcherStatus"
        )

    if(
        dispatcherStatus
    ){
        dispatcherStatus.innerHTML =
            statusHtml(
                "统一 simulation 队列",

                true,

                "最多每 90 秒送入一个"
            )
    }

    const market =
        await fetchJson(
            "/api/market/status"
        )

    const marketStatus =
        market.status
        ||
        {}

    const marketStatusTop =
        document.getElementById(
            "marketStatusTop"
        )

    if(
        marketStatusTop
    ){
        marketStatusTop.innerHTML =
            statusHtml(
                "Alpaca 行情",

                Boolean(
                    marketStatus.authenticated
                ),

                "IEX 实时分钟线"
            )
    }

    const signal =
        await fetchJson(
            "/api/signals/status"
        )

    const signalStatus =
        signal.status
        ||
        {}

    const signalStatusTop =
        document.getElementById(
            "signalStatusTop"
        )

    if(
        signalStatusTop
    ){
        signalStatusTop.innerHTML =
            statusHtml(
                "市场信号引擎",

                Boolean(
                    signalStatus.started
                ),

                "每 15 秒刷新"
            )
    }

    const moduleStatsTable =
        document.getElementById(
            "moduleStatsTable"
        )

    if(
        moduleStatsTable
    ){
        moduleStatsTable.innerHTML = `
            <tr>

                <td>
                    Alpha 工厂
                </td>

                <td>
                    ${esc(stats.factory_rounds || 0)}
                </td>

                <td>
                    ${esc(stats.factory_generated || 0)}
                </td>

                <td>
                    ${esc(stats.factory_enqueued || 0)}
                </td>

                <td>
                    ${esc(
                        friendlyTime(
                            stats.last_factory_run,
                            "--"
                        )
                    )}
                </td>

            </tr>

            <tr>

                <td>
                    自动变异器
                </td>

                <td>
                    ${esc(stats.mutator_rounds || 0)}
                </td>

                <td>
                    ${esc(stats.mutator_generated || 0)}
                </td>

                <td>
                    ${esc(stats.mutator_enqueued || 0)}
                </td>

                <td>
                    ${esc(
                        friendlyTime(
                            stats.last_mutator_run,
                            "--"
                        )
                    )}
                </td>

            </tr>

            <tr>

                <td>
                    候选扫描器
                </td>

                <td>
                    ${esc(stats.scanner_rounds || 0)}
                </td>

                <td>
                    --
                </td>

                <td>
                    --
                </td>

                <td>
                    ${esc(
                        friendlyTime(
                            stats.last_scanner_run,
                            "--"
                        )
                    )}
                </td>

            </tr>
        `
    }

    loadDispatchTable(
        dispatcher.results
        ||
        []
    )

    await loadFactoryTable()
}


/* ==========================================================
   加载 simulation 队列
   ========================================================== */

function loadDispatchTable(
    results
){
    const table =
        document.getElementById(
            "dispatchTable"
        )

    if(
        !table
    ){
        return
    }

    table.innerHTML = ""

    if(
        results.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="6">
                    暂无记录
                </td>
            </tr>
        `

        return
    }

    results.forEach(
        item => {
            const badgeClass =
                item.ok

                    ? "green"

                    : "amber"

            const badgeText =
                item.ok

                    ? "成功"

                    : "等待或失败"

            table.innerHTML += `
                <tr>

                    <td>
                        ${esc(item.time || "--")}
                    </td>

                    <td>
                        ${esc(item.source || "--")}
                    </td>

                    <td>
                        <span class="badge ${badgeClass}">
                            ${badgeText}
                        </span>
                    </td>

                    <td>
                        ${esc(item.attempt || 0)}
                    </td>

                    <td>
                        ${esc(item.message || "--")}
                    </td>

                    <td class="expr">
                        ${esc(item.expression || "--")}
                    </td>

                </tr>
            `
        }
    )
}


/* ==========================================================
   加载 Alpha 工厂记录
   ========================================================== */

async function loadFactoryTable(){
    const data =
        await fetchJson(
            "/api/alpha-factory/status"
        )

    const table =
        document.getElementById(
            "factoryTable"
        )

    if(
        !table
    ){
        return
    }

    table.innerHTML = ""

    const results =
        data.results
        ||
        []

    if(
        results.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="3">
                    暂无记录
                </td>
            </tr>
        `

        return
    }

    results.forEach(
        item => {
            table.innerHTML += `
                <tr>

                    <td>
                        ${esc(item.time || "--")}
                    </td>

                    <td>
                        <span class="badge blue">
                            ${esc(item.message || "--")}
                        </span>
                    </td>

                    <td class="expr">
                        ${esc(item.expression || "--")}
                    </td>

                </tr>
            `
        }
    )
}


/* ==========================================================
   加载候选 Alpha
   ========================================================== */

async function loadCandidates(){
    const data =
        await fetchJson(
            "/api/candidate-scanner/status"
        )

    cachedCandidates =
        data.candidates
        ||
        []

    const candidateCount =
        document.getElementById(
            "candidateCount"
        )

    if(
        candidateCount
    ){
        candidateCount.innerText =
            (
                `当前候选：`
                +
                `${cachedCandidates.length}`
            )
    }

    const table =
        document.getElementById(
            "candidateTable"
        )

    if(
        !table
    ){
        return
    }

    table.innerHTML = ""

    if(
        cachedCandidates.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="7">
                    暂无候选 Alpha
                </td>
            </tr>
        `

        return
    }

    cachedCandidates.forEach(
        alpha => {
            const id =
                alpha.id
                ||
                "--"

            table.innerHTML += `
                <tr>

                    <td>
                        <strong>
                            ${esc(id)}
                        </strong>
                    </td>

                    <td>
                        <button
                            class="gray"
                            onclick="copyCandidateId('${esc(id)}')"
                        >
                            复制 ID
                        </button>
                    </td>

                    <td>
                        ${esc(alpha.sharpe ?? "--")}
                    </td>

                    <td>
                        ${esc(alpha.fitness ?? "--")}
                    </td>

                    <td>
                        ${esc(alpha.turnover ?? "--")}
                    </td>

                    <td>
                        ${esc(alpha.status || "--")}
                    </td>

                    <td class="expr">
                        ${esc(alpha.expression || "--")}
                    </td>

                </tr>
            `
        }
    )
}


/* ==========================================================
   加载 Alpha 变异结果
   ========================================================== */

async function loadMutations(){
    const data =
        await fetchJson(
            "/api/alpha/mutation-status"
        )

    const table =
        document.getElementById(
            "mutationTable"
        )

    if(
        !table
    ){
        return
    }

    table.innerHTML = ""

    const mutations =
        data.latest_mutations
        ||
        []

    if(
        mutations.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="6">
                    暂无变异结果
                </td>
            </tr>
        `

        return
    }

    mutations.forEach(
        (
            item,
            index
        ) => {
            const recommendation =
                item.recommendation
                ||
                "--"

            let badgeClass =
                "red"

            if(
                recommendation === "建议模拟"
                ||
                recommendation === "可提交"
            ){
                badgeClass =
                    "purple"
            }

            else if(
                recommendation === "观察"
            ){
                badgeClass =
                    "amber"
            }

            table.innerHTML += `
                <tr>

                    <td>
                        ${index + 1}
                    </td>

                    <td>
                        ${esc(item.type || "--")}
                    </td>

                    <td>
                        ${esc(item.risk || "--")}
                    </td>

                    <td>
                        ${esc(item.score ?? "--")}
                    </td>

                    <td>
                        <span class="badge ${badgeClass}">
                            ${esc(recommendation)}
                        </span>
                    </td>

                    <td class="expr">
                        ${esc(item.expression || "--")}
                    </td>

                </tr>
            `
        }
    )
}


/* ==========================================================
   加载 Alpha 分类列表
   ========================================================== */

async function loadAlphas(){
    const data =
        await fetchJson(
            "/api/brain/alphas"
        )

    const summary =
        document.getElementById(
            "alphaSummary"
        )

    const table =
        document.getElementById(
            "alphaTable"
        )

    if(
        !summary
        ||
        !table
    ){
        return
    }

    summary.innerHTML = ""

    table.innerHTML = ""

    if(
        !data.ok
    ){
        summary.innerHTML = `
            <div class="summary-item">
                读取失败：
                ${esc(data.message || "--")}
            </div>
        `

        return
    }

    Object
        .keys(
            data.summary
            ||
            {}
        )
        .forEach(
            key => {
                summary.innerHTML += `
                    <div class="summary-item">
                        ${esc(key)}：
                        ${esc(data.summary[key])}
                    </div>
                `
            }
        )

    const alphas =
        data.alphas
        ||
        []

    if(
        alphas.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="7">
                    暂无 Alpha
                </td>
            </tr>
        `

        return
    }

    alphas.forEach(
        alpha => {
            table.innerHTML += `
                <tr>

                    <td>
                        ${esc(alpha.id || "--")}
                    </td>

                    <td>
                        <span
                            class="badge ${categoryClass(alpha.category)}"
                        >
                            ${esc(alpha.category || "--")}
                        </span>
                    </td>

                    <td>
                        ${esc(alpha.sharpe ?? "--")}
                    </td>

                    <td>
                        ${esc(alpha.fitness ?? "--")}
                    </td>

                    <td>
                        ${esc(alpha.turnover ?? "--")}
                    </td>

                    <td>
                        ${esc(alpha.status || "--")}
                    </td>

                    <td>
                        ${esc(alpha.reason || "--")}
                    </td>

                </tr>
            `
        }
    )
}


/* ==========================================================
   页面初始化与自动刷新
   ========================================================== */

async function initializeDashboard(){
    await loadBrainStatus()

    await loadRuntime()

    await loadSystemStatus()

    await loadCandidates()

    await loadMutations()

    await loadMarketData()

    await loadSignals()

    await loadHistoryDashboard()
}


window.addEventListener(
    "DOMContentLoaded",

    () => {
        initializeDashboard()

        setInterval(
            loadRuntime,
            3000
        )

        setInterval(
            loadSystemStatus,
            5000
        )

        setInterval(
            loadMarketData,
            5000
        )

        setInterval(
            loadSignals,
            15000
        )

        setInterval(
            loadCandidates,
            15000
        )

        setInterval(
            loadMutations,
            15000
        )

        setInterval(
            loadHistoryBackfillStatus,
            15000
        )

        setInterval(
            loadSignalStoreStatus,
            15000
        )

        setInterval(
            loadRecentSignalHistory,
            60000
        )
    }
)