/* ==========================================================
   曜衡 AI 投研台
   Dashboard 前端逻辑

   本轮新增：
   1. 所有写操作携带 X-Admin-Token
   2. ADMIN_TOKEN 仅保存于当前标签页 sessionStorage
   3. 401 后自动清除旧 Token 并允许重新输入
   4. 请求超时、HTTP 状态码与非 JSON 错误处理
   5. 轮询防重入
   6. 写操作防重复提交
   7. 候选复制按钮安全绑定
   8. 历史补漏状态未知展示
   9. Dispatcher 状态区分
   10. 随机演示数据提示
   ========================================================== */


let cachedCandidates = [];


/* ==========================================================
   常量与运行状态
   ========================================================== */

const ADMIN_TOKEN_STORAGE_KEY =
    "yaoheng_admin_token";

const DEFAULT_REQUEST_TIMEOUT_MS =
    15000;

const requestLocks =
    new Map();

const actionLocks =
    new Set();


/* ==========================================================
   基础工具
   ========================================================== */

function esc(value){
    const div =
        document.createElement(
            "div"
        );

    div.innerText =
        String(
            value ?? ""
        );

    return div.innerHTML;
}


function safeText(
    value,
    fallback="--"
){
    if(
        value === null
        ||
        value === undefined
        ||
        value === ""
    ){
        return fallback;
    }

    return String(
        value
    );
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
            item => {
                item
                    .classList
                    .remove(
                        "active"
                    );
            }
        );

    const targetView =
        document.getElementById(
            "view-" + name
        );

    if(
        targetView
    ){
        targetView
            .classList
            .add(
                "active"
            );
    }

    document
        .querySelectorAll(
            ".menu-item"
        )
        .forEach(
            item => {
                item
                    .classList
                    .remove(
                        "active"
                    );
            }
        );

    if(
        element
    ){
        element
            .classList
            .add(
                "active"
            );
    }

    if(
        name === "history"
    ){
        loadHistoryDashboard();
    }

    if(
        name === "library"
    ){
        loadAlphas();
    }

    if(
        name === "scanner"
    ){
        loadCandidates();
    }

    if(
        name === "mutator"
    ){
        loadMutations();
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
            : "stopped";

    const label =
        enabled
            ? "运行中"
            : "已暂停";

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
    `;
}


function formatUptime(
    seconds
){
    const total =
        Number(
            seconds || 0
        );

    const hours =
        Math.floor(
            total / 3600
        );

    const minutes =
        Math.floor(
            (
                total % 3600
            )
            /
            60
        );

    const secs =
        Math.floor(
            total % 60
        );

    return (
        `${hours}h `
        +
        `${minutes}m `
        +
        `${secs}s`
    );
}


/*
Railway 默认通常使用 UTC 时间。

后端当前存在两种常见时间格式：

1. 2026-06-06 10:51:44
2. 2026-06-06T10:51:44.123456Z

无明确时区的 datetime 暂时按照 UTC 解析。
后续会继续统一后端时间格式。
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
        return emptyText;
    }

    const originalValue =
        String(
            value
        ).trim();

    /*
    只有时分秒，没有日期时无法可靠换算时区。
    */
    if(
        /^\d{2}:\d{2}:\d{2}$/.test(
            originalValue
        )
    ){
        return originalValue;
    }

    let parseValue =
        originalValue;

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
            "Z";
    }

    else if(
        /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$/.test(
            parseValue
        )
    ){
        parseValue =
            parseValue
            +
            "Z";
    }

    const parsedDate =
        new Date(
            parseValue
        );

    if(
        Number.isNaN(
            parsedDate.getTime()
        )
    ){
        return originalValue;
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
    );
}


function friendlyTime(
    value,
    emptyText="--"
){
    return formatLocalTime(
        value,
        emptyText
    );
}


function friendlyError(
    ...errors
){
    const messages =
        errors
            .filter(
                item => {
                    return (
                        item
                        &&
                        item !== "--"
                    );
                }
            )
            .map(
                item =>
                    String(
                        item
                    )
            );

    if(
        messages.length === 0
    ){
        return "暂无异常";
    }

    return messages.join(
        " | "
    );
}


function signalBadgeClass(
    value
){
    if(
        value === "偏强"
        ||
        value === "短线转强"
    ){
        return "green";
    }

    if(
        value === "偏弱"
        ||
        value === "短线转弱"
    ){
        return "red";
    }

    return "blue";
}


function riskBadgeClass(
    value
){
    if(
        value === "高波动"
    ){
        return "red";
    }

    if(
        value === "波动偏高"
    ){
        return "amber";
    }

    return "green";
}


function categoryClass(
    category
){
    if(
        category === "已提交 Alpha"
    ){
        return "green";
    }

    if(
        category === "可提交候选"
    ){
        return "purple";
    }

    if(
        category === "可用 Alpha"
    ){
        return "blue";
    }

    if(
        category === "潜力 Alpha"
    ){
        return "amber";
    }

    return "red";
}


function normalizeRows(
    data
){
    if(
        Array.isArray(
            data
        )
    ){
        return data;
    }

    if(
        data
        &&
        Array.isArray(
            data.rows
        )
    ){
        return data.rows;
    }

    if(
        data
        &&
        Array.isArray(
            data.snapshots
        )
    ){
        return data.snapshots;
    }

    if(
        data
        &&
        Array.isArray(
            data.history
        )
    ){
        return data.history;
    }

    return [];
}


function realtimeControlLabel(
    realtimeControl
){
    const status =
        realtimeControl
        ||
        {};

    if(
        status.cloud_lease_active
    ){
        return "本地开发环境临时接管实时连接";
    }

    if(
        status.is_cloud_runtime
    ){
        return "Railway 云端持有实时连接";
    }

    if(
        status.is_local_runtime
    ){
        return "本地环境运行";
    }

    return "实时连接状态未知";
}


function dispatcherBadge(
    item
){
    if(
        item.ok
    ){
        return {
            className:
                "green",

            text:
                "成功"
        };
    }

    const message =
        String(
            item.message
            ||
            ""
        );

    if(
        message.includes(
            "永久失败"
        )
    ){
        return {
            className:
                "red",

            text:
                "永久失败"
        };
    }

    if(
        message.includes(
            "重试"
        )
    ){
        return {
            className:
                "amber",

            text:
                "等待重试"
        };
    }

    return {
        className:
            "red",

        text:
            "失败"
    };
}


/* ==========================================================
   管理 Token
   ========================================================== */

function getStoredAdminToken(){
    try{
        return (
            sessionStorage
                .getItem(
                    ADMIN_TOKEN_STORAGE_KEY
                )
            ||
            ""
        ).trim();

    }catch(error){
        return "";
    }
}


function storeAdminToken(
    token
){
    const cleanToken =
        String(
            token
            ||
            ""
        ).trim();

    if(
        !cleanToken
    ){
        return;
    }

    try{
        sessionStorage
            .setItem(
                ADMIN_TOKEN_STORAGE_KEY,
                cleanToken
            );

    }catch(error){
        console.warn(
            "无法保存 ADMIN_TOKEN 到 sessionStorage：",
            error
        );
    }
}


function clearStoredAdminToken(){
    try{
        sessionStorage
            .removeItem(
                ADMIN_TOKEN_STORAGE_KEY
            );

    }catch(error){
        console.warn(
            "无法清除 ADMIN_TOKEN：",
            error
        );
    }
}


function promptForAdminToken(
    message=(
        "请输入曜衡投研台 ADMIN_TOKEN。\n\n"
        +
        "Token 仅保存在当前浏览器标签页中，"
        +
        "关闭标签页后会自动清除。"
    )
){
    const value =
        window.prompt(
            message
        );

    if(
        value === null
    ){
        return "";
    }

    const token =
        String(
            value
        ).trim();

    if(
        token
    ){
        storeAdminToken(
            token
        );
    }

    return token;
}


/* ==========================================================
   通用请求
   ========================================================== */

async function fetchJson(
    url,
    options={}
){
    const timeoutMs =
        Number(
            options.timeoutMs
            ||
            DEFAULT_REQUEST_TIMEOUT_MS
        );

    const controller =
        new AbortController();

    const timeoutId =
        setTimeout(
            () => {
                controller.abort();
            },

            timeoutMs
        );

    const requestOptions = {
        ...options,

        headers: {
            "Accept":
                "application/json",

            ...(
                options.headers
                ||
                {}
            )
        },

        signal:
            controller.signal
    };

    delete requestOptions.timeoutMs;

    try{
        const response =
            await fetch(
                url,
                requestOptions
            );

        const rawText =
            await response.text();

        let data;

        try{
            data =
                rawText

                    ? JSON.parse(
                        rawText
                    )

                    : {};

        }catch(error){
            data = {
                detail:
                    rawText
                        .slice(
                            0,
                            1000
                        )
            };
        }

        if(
            !response.ok
        ){
            if(
                data
                &&
                typeof data === "object"
                &&
                !Array.isArray(
                    data
                )
            ){
                return {
                    ...data,

                    ok:
                        false,

                    status_code:
                        response.status,

                    message:
                        data.message
                        ||
                        (
                            "请求失败，HTTP "
                            +
                            response.status
                        )
                };
            }

            return {
                ok:
                    false,

                status_code:
                    response.status,

                message:
                    (
                        "请求失败，HTTP "
                        +
                        response.status
                    ),

                detail:
                    rawText
                        .slice(
                            0,
                            1000
                        )
            };
        }

        return data;

    }catch(error){
        if(
            error
            &&
            error.name === "AbortError"
        ){
            return {
                ok:
                    false,

                status_code:
                    null,

                message:
                    "请求超时",

                detail:
                    (
                        `${url} 超过 `
                        +
                        `${timeoutMs} ms 未返回`
                    )
            };
        }

        return {
            ok:
                false,

            status_code:
                null,

            message:
                "前端请求失败",

            detail:
                String(
                    error
                )
        };

    }finally{
        clearTimeout(
            timeoutId
        );
    }
}


async function runSingleFlight(
    key,
    task
){
    if(
        requestLocks.has(
            key
        )
    ){
        return requestLocks.get(
            key
        );
    }

    const promise =
        (
            async () => {
                try{
                    return await task();

                }finally{
                    requestLocks.delete(
                        key
                    );
                }
            }
        )();

    requestLocks.set(
        key,
        promise
    );

    return promise;
}


async function fetchJsonSingleFlight(
    url,
    options={}
){
    const method =
        String(
            options.method
            ||
            "GET"
        ).toUpperCase();

    const key =
        `${method}:${url}`;

    return runSingleFlight(
        key,

        () => {
            return fetchJson(
                url,
                options
            );
        }
    );
}


async function fetchAdminJson(
    url,
    options={},
    allowRetry=true
){
    let token =
        getStoredAdminToken();

    if(
        !token
    ){
        token =
            promptForAdminToken();
    }

    if(
        !token
    ){
        return {
            ok:
                false,

            cancelled:
                true,

            message:
                "操作已取消：未提供管理 Token"
        };
    }

    const data =
        await fetchJson(
            url,

            {
                ...options,

                headers: {
                    ...(
                        options.headers
                        ||
                        {}
                    ),

                    "X-Admin-Token":
                        token
                }
            }
        );

    if(
        data
        &&
        data.status_code === 401
        &&
        allowRetry
    ){
        clearStoredAdminToken();

        alert(
            "管理 Token 无效或已经更新，请重新输入。"
        );

        const newToken =
            promptForAdminToken(
                "请重新输入曜衡投研台 ADMIN_TOKEN。"
            );

        if(
            !newToken
        ){
            return data;
        }

        return fetchAdminJson(
            url,
            options,
            false
        );
    }

    return data;
}


async function runAdminAction(
    actionKey,
    task
){
    if(
        actionLocks.has(
            actionKey
        )
    ){
        alert(
            "该操作正在处理中，请不要重复点击。"
        );

        return {
            ok:
                false,

            busy:
                true,

            message:
                "操作正在处理中"
        };
    }

    actionLocks.add(
        actionKey
    );

    try{
        return await task();

    }finally{
        actionLocks.delete(
            actionKey
        );
    }
}


async function postAndAlert(
    url
){
    return runAdminAction(
        url,

        async () => {
            const data =
                await fetchAdminJson(
                    url,

                    {
                        method:
                            "POST"
                    }
                );

            alert(
                data.message
                ||
                "请求已完成"
            );

            await loadSystemStatus();

            return data;
        }
    );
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
            );

        alert(
            "已复制到剪贴板"
        );

    }catch(error){
        alert(
            "复制失败，请手动复制"
        );
    }
}


function copyCandidateId(
    alphaId
){
    copyText(
        alphaId
    );
}


function copyAllCandidateIds(){
    const ids =
        cachedCandidates

            .map(
                item =>
                    item.id
            )

            .filter(
                item => {
                    return (
                        item
                        &&
                        item !== "--"
                    );
                }
            );

    if(
        ids.length === 0
    ){
        alert(
            "目前没有候选 ID"
        );

        return;
    }

    copyText(
        ids.join(
            "\n"
        )
    );
}


/* ==========================================================
   按钮操作：Brain 与流水线
   ========================================================== */

async function loginBrain(){
    await postAndAlert(
        "/api/brain/login"
    );

    await loadBrainStatus();
}


async function startPipeline(){
    await postAndAlert(
        "/api/pipeline/start"
    );

    await loadBrainStatus();
}


async function stopPipeline(){
    await postAndAlert(
        "/api/pipeline/stop"
    );
}


/* ==========================================================
   按钮操作：Alpha 工厂
   ========================================================== */

async function startFactory(){
    await postAndAlert(
        "/api/alpha-factory/start"
    );
}


async function stopFactory(){
    await postAndAlert(
        "/api/alpha-factory/stop"
    );
}


async function generateAlpha(){
    await postAndAlert(
        "/api/alpha/generate"
    );
}


/* ==========================================================
   按钮操作：候选扫描器
   ========================================================== */

async function startScanner(){
    await postAndAlert(
        "/api/candidate-scanner/start"
    );
}


async function stopScanner(){
    await postAndAlert(
        "/api/candidate-scanner/stop"
    );
}


async function scanCandidatesNow(){
    const data =
        await postAndAlert(
            "/api/candidate-scanner/scan-now"
        );

    if(
        data.ok
    ){
        await loadCandidates();
    }
}


/* ==========================================================
   按钮操作：Alpha 变异器
   ========================================================== */

async function startMutator(){
    await postAndAlert(
        "/api/auto-mutator/start"
    );
}


async function stopMutator(){
    await postAndAlert(
        "/api/auto-mutator/stop"
    );
}


async function mutateAlpha(){
    const data =
        await postAndAlert(
            "/api/alpha/mutate"
        );

    if(
        data.ok
    ){
        await loadMutations();
    }
}


/* ==========================================================
   按钮操作：模拟演示引擎
   ========================================================== */

async function startEngine(){
    await postAndAlert(
        "/api/engine/start"
    );
}


async function stopEngine(){
    await postAndAlert(
        "/api/engine/stop"
    );
}


/* ==========================================================
   按钮操作：市场行情
   ========================================================== */

async function refreshMarketData(){
    await runAdminAction(
        "/api/market/refresh",

        async () => {
            const data =
                await fetchAdminJson(
                    "/api/market/refresh",

                    {
                        method:
                            "POST",

                        timeoutMs:
                            60000
                    }
                );

            alert(
                data.message
                ||
                "行情刷新请求已完成"
            );

            await Promise.all([
                loadMarketData(),
                loadSignals(),
                loadSystemStatus(),
                loadHistoryDashboard()
            ]);

            return data;
        }
    );
}


/* ==========================================================
   按钮操作：市场信号
   ========================================================== */

async function startSignalEngine(){
    const data =
        await postAndAlert(
            "/api/signals/start"
        );

    if(
        data.ok
    ){
        await Promise.all([
            loadSignals(),
            loadHistoryDashboard()
        ]);
    }
}


async function stopSignalEngine(){
    const data =
        await postAndAlert(
            "/api/signals/stop"
        );

    if(
        data.ok
    ){
        await loadSignals();
    }
}


async function refreshSignals(){
    await runAdminAction(
        "/api/signals/refresh",

        async () => {
            const data =
                await fetchAdminJson(
                    "/api/signals/refresh",

                    {
                        method:
                            "POST",

                        timeoutMs:
                            30000
                    }
                );

            alert(
                data.message
                ||
                "信号刷新请求已完成"
            );

            await Promise.all([
                loadSignals(),
                loadSystemStatus(),
                loadHistoryDashboard()
            ]);

            return data;
        }
    );
}


/* ==========================================================
   按钮操作：历史数据
   ========================================================== */

async function runHistoryBackfillNow(){
    await runAdminAction(
        "/api/history-backfill/run-now",

        async () => {
            const data =
                await fetchAdminJson(
                    "/api/history-backfill/run-now",

                    {
                        method:
                            "POST",

                        timeoutMs:
                            30000
                    }
                );

            alert(
                data.message
                ||
                "历史补漏任务已经提交"
            );

            await loadHistoryBackfillStatus();

            return data;
        }
    );
}


async function saveSignalSnapshotNow(){
    await runAdminAction(
        "/api/signal-store/save-now",

        async () => {
            const data =
                await fetchAdminJson(
                    "/api/signal-store/save-now",

                    {
                        method:
                            "POST"
                    }
                );

            alert(
                data.message
                ||
                "信号快照保存请求已完成"
            );

            await Promise.all([
                loadSignalStoreStatus(),
                loadRecentSignalHistory()
            ]);

            return data;
        }
    );
}


/* ==========================================================
   加载 Brain 状态
   ========================================================== */

async function loadBrainStatus(){
    const data =
        await fetchJsonSingleFlight(
            "/api/brain/status"
        );

    const element =
        document.getElementById(
            "brainStatus"
        );

    if(
        !element
    ){
        return;
    }

    if(
        data.ok === false
    ){
        element.innerText =
            (
                "读取失败："
                +
                (
                    data.message
                    ||
                    "--"
                )
            );

        return;
    }

    element.innerText =
        data.connected

            ? "已连接 Brain"

            : (
                "未连接："
                +
                (
                    data.message
                    ||
                    "--"
                )
            );
}


/* ==========================================================
   加载模拟 Research Stream
   ========================================================== */

async function loadRuntime(){
    const data =
        await fetchJsonSingleFlight(
            "/api/runtime"
        );

    const stream =
        document.getElementById(
            "stream"
        );

    if(
        !stream
    ){
        return;
    }

    stream.innerHTML = "";

    if(
        data.ok === false
    ){
        stream.innerHTML = `
            <div class="summary-item">
                读取 Research Stream 失败：
                ${esc(data.message || "--")}
            </div>
        `;

        return;
    }

    if(
        data.demo_mode
    ){
        stream.innerHTML += `
            <div class="summary-item">
                ⚠
                ${esc(
                    data.demo_message
                    ||
                    "当前为随机演示数据，不代表真实策略输出"
                )}
            </div>
        `;
    }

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

                    : "red-text";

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
            `;
        }
    );
}


/* ==========================================================
   加载 Alpaca 市场观察
   ========================================================== */

async function loadMarketData(){
    const data =
        await fetchJsonSingleFlight(
            "/api/market/snapshot"
        );

    const status =
        data.status
        ||
        {};

    const realtimeControl =
        status.realtime_control
        ||
        {};

    const marketConnected =
        document.getElementById(
            "marketConnected"
        );

    const marketAuthenticated =
        document.getElementById(
            "marketAuthenticated"
        );

    const marketWatchlist =
        document.getElementById(
            "marketWatchlist"
        );

    const marketReady =
        document.getElementById(
            "marketReady"
        );

    const marketMessage =
        document.getElementById(
            "marketMessage"
        );

    const marketHistoryRefresh =
        document.getElementById(
            "marketHistoryRefresh"
        );

    const marketRealtimeUpdate =
        document.getElementById(
            "marketRealtimeUpdate"
        );

    const marketError =
        document.getElementById(
            "marketError"
        );

    if(
        data.ok === false
    ){
        if(
            marketMessage
        ){
            marketMessage.innerText =
                (
                    "状态：读取行情失败："
                    +
                    (
                        data.message
                        ||
                        "--"
                    )
                );
        }

        const table =
            document.getElementById(
                "marketTable"
            );

        if(
            table
        ){
            table.innerHTML = `
                <tr>
                    <td colspan="10">
                        读取行情失败：
                        ${esc(data.message || "--")}
                    </td>
                </tr>
            `;
        }

        return;
    }

    if(
        marketConnected
    ){
        marketConnected.innerText =
            status.connected

                ? "已连接"

                : "未连接";
    }

    if(
        marketAuthenticated
    ){
        marketAuthenticated.innerText =
            status.authenticated

                ? "已认证"

                : "未认证";
    }

    if(
        marketWatchlist
    ){
        marketWatchlist.innerText =
            data.watchlist_count
            ||
            0;
    }

    if(
        marketReady
    ){
        marketReady.innerText =
            data.ready_count
            ||
            0;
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
                +
                " ｜ 实时控制："
                +
                realtimeControlLabel(
                    realtimeControl
                )
            );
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
            );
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
            );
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

                    status.history_last_error,

                    status.dynamic_snapshot_last_error
                )
            );
    }

    const table =
        document.getElementById(
            "marketTable"
        );

    if(
        !table
    ){
        return;
    }

    table.innerHTML = "";

    const rows =
        data.rows
        ||
        [];

    if(
        rows.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="10">
                    等待行情初始化
                </td>
            </tr>
        `;

        return;
    }

    rows.forEach(
        item => {
            const changeClass =
                Number(
                    item.change_pct
                ) >= 0

                    ? "green-text"

                    : "red-text";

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
            `;
        }
    );
}


/* ==========================================================
   加载市场信号
   ========================================================== */

async function loadSignals(){
    const data =
        await fetchJsonSingleFlight(
            "/api/signals/snapshot"
        );

    const status =
        data.status
        ||
        {};

    const summary =
        data.summary
        ||
        {};

    const table =
        document.getElementById(
            "signalTable"
        );

    const signalMessage =
        document.getElementById(
            "signalMessage"
        );

    if(
        data.ok === false
    ){
        if(
            signalMessage
        ){
            signalMessage.innerText =
                (
                    "状态：读取信号失败："
                    +
                    (
                        data.message
                        ||
                        "--"
                    )
                );
        }

        if(
            table
        ){
            table.innerHTML = `
                <tr>
                    <td colspan="12">
                        读取市场信号失败：
                        ${esc(data.message || "--")}
                    </td>
                </tr>
            `;
        }

        return;
    }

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
    };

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
                    );

                if(
                    element
                ){
                    element.innerText =
                        value;
                }
            }
        );

    const signalLastRefresh =
        document.getElementById(
            "signalLastRefresh"
        );

    if(
        signalLastRefresh
    ){
        signalLastRefresh.innerText =
            friendlyTime(
                status.last_refresh,

                "等待首次刷新"
            );
    }

    const signalEngineState =
        document.getElementById(
            "signalEngineState"
        );

    if(
        signalEngineState
    ){
        signalEngineState.innerText =
            status.started

                ? "运行中"

                : "已暂停";
    }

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
            );
    }

    const signalError =
        document.getElementById(
            "signalError"
        );

    if(
        signalError
    ){
        signalError.innerText =
            (
                "最近错误："
                +
                friendlyError(
                    status.last_error
                )
            );
    }

    const highlights =
        document.getElementById(
            "signalHighlights"
        );

    if(
        highlights
    ){
        highlights.innerHTML = "";

        if(
            data.waiting_for_market_data
        ){
            highlights.innerHTML = `
                <div class="summary-item">
                    等待行情缓存初始化完成
                </div>
            `;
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
            `;
        }
    }

    if(
        !table
    ){
        return;
    }

    table.innerHTML = "";

    const rows =
        data.rows
        ||
        [];

    if(
        rows.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="12">
                    等待行情初始化或暂无有效市场信号
                </td>
            </tr>
        `;

        return;
    }

    rows.forEach(
        item => {
            const changeClass =
                Number(
                    item.change_pct
                ) >= 0

                    ? "green-text"

                    : "red-text";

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
            `;
        }
    );
}


/* ==========================================================
   加载历史分钟线补漏状态
   ========================================================== */

async function loadHistoryBackfillStatus(){
    const data =
        await fetchJsonSingleFlight(
            "/api/history-backfill/status"
        );

    const status =
        data.status
        ||
        {};

    const automation =
        data.automation
        ||
        {};

    const automationKnown =
        (
            data.ok !== false

            &&

            typeof automation.enabled
            ===
            "boolean"
        );

    const automationEnabled =
        automationKnown

            ? automation.enabled

            : null;

    const initialDelaySeconds =
        automation.initial_delay_seconds
        ??
        "--";

    const intervalSeconds =
        automation.interval_seconds
        ??
        null;

    const intervalHours =
        (
            automation.interval_hours

            ??

            (
                intervalSeconds

                    ? (
                        Number(
                            intervalSeconds
                        )
                        /
                        3600
                    )

                    : "--"
            )
        );

    const historyBackfillRunning =
        document.getElementById(
            "historyBackfillRunning"
        );

    const historyBackfillLastSuccess =
        document.getElementById(
            "historyBackfillLastSuccess"
        );

    const historyBackfillFetchedRows =
        document.getElementById(
            "historyBackfillFetchedRows"
        );

    const historyBackfillSavedRows =
        document.getElementById(
            "historyBackfillSavedRows"
        );

    const historyBackfillMessage =
        document.getElementById(
            "historyBackfillMessage"
        );

    const historyBackfillAttempt =
        document.getElementById(
            "historyBackfillAttempt"
        );

    const historyBackfillWindow =
        document.getElementById(
            "historyBackfillWindow"
        );

    const historyBackfillSymbols =
        document.getElementById(
            "historyBackfillSymbols"
        );

    const historyBackfillFiles =
        document.getElementById(
            "historyBackfillFiles"
        );

    const historyBackfillError =
        document.getElementById(
            "historyBackfillError"
        );

    const historyBackfillAutomation =
        document.getElementById(
            "historyBackfillAutomation"
        );

    const historyBackfillInitialDelay =
        document.getElementById(
            "historyBackfillInitialDelay"
        );

    const historyBackfillFrequency =
        document.getElementById(
            "historyBackfillFrequency"
        );

    const historyBackfillNextRun =
        document.getElementById(
            "historyBackfillNextRun"
        );

    if(
        historyBackfillRunning
    ){
        historyBackfillRunning.innerText =
            status.running

                ? "执行中"

                : "空闲";
    }

    if(
        historyBackfillLastSuccess
    ){
        historyBackfillLastSuccess.innerText =
            friendlyTime(
                status.last_success,

                "尚未成功执行"
            );
    }

    if(
        historyBackfillFetchedRows
    ){
        historyBackfillFetchedRows.innerText =
            status.last_fetched_rows
            ||
            0;
    }

    if(
        historyBackfillSavedRows
    ){
        historyBackfillSavedRows.innerText =
            status.last_saved_rows
            ||
            0;
    }

    if(
        historyBackfillMessage
    ){
        historyBackfillMessage.innerText =
            (
                "状态："
                +
                (
                    data.ok === false

                        ? (
                            "读取失败："
                            +
                            (
                                data.message
                                ||
                                "--"
                            )
                        )

                        : (
                            status.last_message
                            ||
                            "--"
                        )
                )
            );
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
            );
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
            );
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
            );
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
            );
    }

    if(
        historyBackfillError
    ){
        historyBackfillError.innerText =
            (
                "最近错误："
                +
                friendlyError(
                    status.last_error,

                    data.ok === false

                        ? data.detail

                        : null
                )
            );
    }

    if(
        historyBackfillAutomation
    ){
        let label =
            "状态未知";

        if(
            automationEnabled === true
        ){
            label =
                "已启用";
        }

        else if(
            automationEnabled === false
        ){
            label =
                "已暂停";
        }

        historyBackfillAutomation.innerText =
            (
                "自动补漏："
                +
                label
            );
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
            );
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
            );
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

                    "状态未知"
                )
            );
    }
}


/* ==========================================================
   加载市场信号快照存储状态
   ========================================================== */

async function loadSignalStoreStatus(){
    const data =
        await fetchJsonSingleFlight(
            "/api/signal-store/status"
        );

    const status =
        data.status
        ||
        {};

    const signalStoreState =
        document.getElementById(
            "signalStoreState"
        );

    const signalStoreLastSaved =
        document.getElementById(
            "signalStoreLastSaved"
        );

    const signalStoreTotalSnapshots =
        document.getElementById(
            "signalStoreTotalSnapshots"
        );

    const signalStoreTotalRows =
        document.getElementById(
            "signalStoreTotalRows"
        );

    const signalStoreMessage =
        document.getElementById(
            "signalStoreMessage"
        );

    const signalStoreInterval =
        document.getElementById(
            "signalStoreInterval"
        );

    const signalStoreLatestRows =
        document.getElementById(
            "signalStoreLatestRows"
        );

    const signalStoreLatestFile =
        document.getElementById(
            "signalStoreLatestFile"
        );

    const signalStoreError =
        document.getElementById(
            "signalStoreError"
        );

    if(
        signalStoreState
    ){
        signalStoreState.innerText =
            status.started

                ? "运行中"

                : "已暂停";
    }

    if(
        signalStoreLastSaved
    ){
        signalStoreLastSaved.innerText =
            friendlyTime(
                status.last_saved_at,

                "尚未保存"
            );
    }

    if(
        signalStoreTotalSnapshots
    ){
        signalStoreTotalSnapshots.innerText =
            status.total_snapshots
            ||
            0;
    }

    if(
        signalStoreTotalRows
    ){
        signalStoreTotalRows.innerText =
            status.total_rows
            ||
            0;
    }

    if(
        signalStoreMessage
    ){
        signalStoreMessage.innerText =
            (
                "状态："
                +
                (
                    data.ok === false

                        ? (
                            "读取失败："
                            +
                            (
                                data.message
                                ||
                                "--"
                            )
                        )

                        : (
                            status.last_message
                            ||
                            "--"
                        )
                )
            );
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
            );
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
            );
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
            );
    }

    if(
        signalStoreError
    ){
        signalStoreError.innerText =
            (
                "最近错误："
                +
                friendlyError(
                    status.last_error,

                    data.ok === false

                        ? data.detail

                        : null
                )
            );
    }
}


/* ==========================================================
   加载最近信号历史快照
   ========================================================== */

async function loadRecentSignalHistory(){
    const data =
        await fetchJsonSingleFlight(
            "/api/signal-store/recent?limit=30"
        );

    const rows =
        normalizeRows(
            data
        );

    const table =
        document.getElementById(
            "recentHistoryTable"
        );

    if(
        !table
    ){
        return;
    }

    table.innerHTML = "";

    if(
        data
        &&
        data.ok === false
    ){
        table.innerHTML = `
            <tr>
                <td colspan="7">
                    读取历史快照失败：
                    ${esc(data.message || "--")}
                </td>
            </tr>
        `;

        return;
    }

    if(
        rows.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="7">
                    暂无历史快照
                </td>
            </tr>
        `;

        return;
    }

    rows
        .slice()
        .reverse()
        .forEach(
            item => {
                const summary =
                    item.summary
                    ||
                    {};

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
                `;
            }
        );
}


/* ==========================================================
   加载指定股票信号历史
   ========================================================== */

async function loadSymbolSignalHistory(){
    const input =
        document.getElementById(
            "historySymbolInput"
        );

    const summary =
        document.getElementById(
            "symbolHistorySummary"
        );

    const table =
        document.getElementById(
            "symbolHistoryTable"
        );

    if(
        !input
        ||
        !table
    ){
        return;
    }

    const symbol =
        String(
            input.value
            ||
            ""
        )
            .trim()
            .toUpperCase();

    if(
        !symbol
    ){
        alert(
            "请输入股票代码"
        );

        return;
    }

    const data =
        await fetchJsonSingleFlight(
            (
                "/api/signal-store/symbol/"
                +
                encodeURIComponent(
                    symbol
                )
                +
                "?limit=200"
            )
        );

    const rows =
        normalizeRows(
            data
        );

    table.innerHTML = "";

    if(
        data
        &&
        data.ok === false
    ){
        if(
            summary
        ){
            summary.innerText =
                (
                    `${symbol}：读取失败：`
                    +
                    (
                        data.message
                        ||
                        "--"
                    )
                );
        }

        table.innerHTML = `
            <tr>
                <td colspan="10">
                    读取 ${esc(symbol)} 历史记录失败
                </td>
            </tr>
        `;

        return;
    }

    if(
        summary
    ){
        summary.innerText =
            (
                `${symbol}：`
                +
                `共读取 ${rows.length} 条历史记录`
            );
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
        `;

        return;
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

                        : "red-text";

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
                `;
            }
        );
}


/* ==========================================================
   加载完整历史数据页面
   ========================================================== */

async function loadHistoryDashboard(){
    await Promise.all([
        loadHistoryBackfillStatus(),
        loadSignalStoreStatus(),
        loadRecentSignalHistory()
    ]);
}


/* ==========================================================
   加载系统总览
   ========================================================== */

async function loadSystemStatus(){
    const [
        data,
        market,
        signal
    ] =
        await Promise.all([
            fetchJsonSingleFlight(
                "/api/system/status"
            ),

            fetchJsonSingleFlight(
                "/api/market/status"
            ),

            fetchJsonSingleFlight(
                "/api/signals/status"
            )
        ]);

    const stats =
        data.stats
        ||
        {};

    const dispatcher =
        data.dispatcher
        ||
        {};

    const security =
        data.security
        ||
        {};

    const pipelineStatus =
        document.getElementById(
            "pipelineStatus"
        );

    if(
        pipelineStatus
    ){
        if(
            data.ok === false
        ){
            pipelineStatus.innerText =
                (
                    "流水线状态读取失败："
                    +
                    (
                        data.message
                        ||
                        "--"
                    )
                );
        }

        else{
            pipelineStatus.innerText =
                (
                    data.pipeline_enabled

                        ? "流水线：运行中"

                        : "流水线：已暂停"
                )
                +
                " ｜ 写接口保护："
                +
                (
                    security.admin_token_configured

                        ? "已启用"

                        : "尚未配置 ADMIN_TOKEN"
                );
        }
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
    };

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
                    );

                if(
                    element
                ){
                    element.innerText =
                        value;
                }
            }
        );

    const factoryStatus =
        document.getElementById(
            "factoryStatus"
        );

    if(
        factoryStatus
    ){
        factoryStatus.innerHTML =
            statusHtml(
                "Alpha 工厂",

                Boolean(
                    data.alpha_factory_enabled
                ),

                "每 180 秒一轮"
            );
    }

    const scannerStatus =
        document.getElementById(
            "scannerStatus"
        );

    if(
        scannerStatus
    ){
        scannerStatus.innerHTML =
            statusHtml(
                "候选扫描器",

                Boolean(
                    data.candidate_scanner_enabled
                ),

                "每 300 秒一轮"
            );
    }

    const mutatorStatus =
        document.getElementById(
            "mutatorStatus"
        );

    if(
        mutatorStatus
    ){
        mutatorStatus.innerHTML =
            statusHtml(
                "自动变异器",

                Boolean(
                    data.auto_mutator_enabled
                ),

                "每 180 秒一轮"
            );
    }

    const dispatcherStatus =
        document.getElementById(
            "dispatcherStatus"
        );

    if(
        dispatcherStatus
    ){
        dispatcherStatus.innerHTML =
            statusHtml(
                "统一 simulation 队列",

                true,

                "最多每 90 秒送入一个"
            );
    }

    const marketStatus =
        market.status
        ||
        {};

    const marketStatusTop =
        document.getElementById(
            "marketStatusTop"
        );

    if(
        marketStatusTop
    ){
        marketStatusTop.innerHTML =
            statusHtml(
                "Alpaca 行情",

                Boolean(
                    marketStatus.authenticated
                ),

                realtimeControlLabel(
                    marketStatus.realtime_control
                )
            );
    }

    const signalStatus =
        signal.status
        ||
        {};

    const signalStatusTop =
        document.getElementById(
            "signalStatusTop"
        );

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
            );
    }

    const moduleStatsTable =
        document.getElementById(
            "moduleStatsTable"
        );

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
        `;
    }

    loadDispatchTable(
        dispatcher.results
        ||
        []
    );

    await loadFactoryTable();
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
        );

    if(
        !table
    ){
        return;
    }

    table.innerHTML = "";

    if(
        results.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="6">
                    暂无记录
                </td>
            </tr>
        `;

        return;
    }

    results.forEach(
        item => {
            const badge =
                dispatcherBadge(
                    item
                );

            table.innerHTML += `
                <tr>

                    <td>
                        ${esc(item.time || "--")}
                    </td>

                    <td>
                        ${esc(item.source || "--")}
                    </td>

                    <td>
                        <span class="badge ${badge.className}">
                            ${esc(badge.text)}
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
            `;
        }
    );
}


/* ==========================================================
   加载 Alpha 工厂记录
   ========================================================== */

async function loadFactoryTable(){
    const data =
        await fetchJsonSingleFlight(
            "/api/alpha-factory/status"
        );

    const table =
        document.getElementById(
            "factoryTable"
        );

    if(
        !table
    ){
        return;
    }

    table.innerHTML = "";

    if(
        data.ok === false
    ){
        table.innerHTML = `
            <tr>
                <td colspan="3">
                    读取 Alpha 工厂状态失败：
                    ${esc(data.message || "--")}
                </td>
            </tr>
        `;

        return;
    }

    const results =
        data.results
        ||
        [];

    if(
        results.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="3">
                    暂无记录
                </td>
            </tr>
        `;

        return;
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
            `;
        }
    );
}


/* ==========================================================
   加载候选 Alpha
   ========================================================== */

async function loadCandidates(){
    const data =
        await fetchJsonSingleFlight(
            "/api/candidate-scanner/status"
        );

    cachedCandidates =
        data.candidates
        ||
        [];

    const candidateCount =
        document.getElementById(
            "candidateCount"
        );

    if(
        candidateCount
    ){
        candidateCount.innerText =
            (
                "当前候选："
                +
                `${cachedCandidates.length}`
            );
    }

    const table =
        document.getElementById(
            "candidateTable"
        );

    if(
        !table
    ){
        return;
    }

    table.innerHTML = "";

    if(
        data.ok === false
    ){
        table.innerHTML = `
            <tr>
                <td colspan="7">
                    读取候选 Alpha 失败：
                    ${esc(data.message || "--")}
                </td>
            </tr>
        `;

        return;
    }

    if(
        cachedCandidates.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="7">
                    暂无候选 Alpha
                </td>
            </tr>
        `;

        return;
    }

    cachedCandidates.forEach(
        alpha => {
            const id =
                alpha.id
                ||
                "--";

            table.innerHTML += `
                <tr>

                    <td>
                        <strong>
                            ${esc(id)}
                        </strong>
                    </td>

                    <td>
                        <button
                            class="gray copy-candidate-button"
                            data-candidate-id="${esc(id)}"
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
            `;
        }
    );

    table
        .querySelectorAll(
            ".copy-candidate-button"
        )
        .forEach(
            button => {
                button.addEventListener(
                    "click",

                    () => {
                        copyCandidateId(
                            button.dataset.candidateId
                            ||
                            ""
                        );
                    }
                );
            }
        );
}


/* ==========================================================
   加载 Alpha 变异结果
   ========================================================== */

async function loadMutations(){
    const data =
        await fetchJsonSingleFlight(
            "/api/alpha/mutation-status"
        );

    const table =
        document.getElementById(
            "mutationTable"
        );

    if(
        !table
    ){
        return;
    }

    table.innerHTML = "";

    if(
        data.ok === false
    ){
        table.innerHTML = `
            <tr>
                <td colspan="6">
                    读取变异结果失败：
                    ${esc(data.message || "--")}
                </td>
            </tr>
        `;

        return;
    }

    const mutations =
        data.latest_mutations
        ||
        [];

    if(
        mutations.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="6">
                    暂无变异结果
                </td>
            </tr>
        `;

        return;
    }

    mutations.forEach(
        (
            item,
            index
        ) => {
            const recommendation =
                item.recommendation
                ||
                "--";

            let badgeClass =
                "red";

            if(
                recommendation === "建议模拟"
                ||
                recommendation === "可提交"
            ){
                badgeClass =
                    "purple";
            }

            else if(
                recommendation === "观察"
            ){
                badgeClass =
                    "amber";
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
            `;
        }
    );
}


/* ==========================================================
   加载 Alpha 分类列表
   ========================================================== */

async function loadAlphas(){
    const data =
        await fetchJsonSingleFlight(
            "/api/brain/alphas",

            {
                timeoutMs:
                    30000
            }
        );

    const summary =
        document.getElementById(
            "alphaSummary"
        );

    const table =
        document.getElementById(
            "alphaTable"
        );

    if(
        !summary
        ||
        !table
    ){
        return;
    }

    summary.innerHTML = "";

    table.innerHTML = "";

    if(
        !data.ok
    ){
        summary.innerHTML = `
            <div class="summary-item">
                读取失败：
                ${esc(data.message || "--")}
            </div>
        `;

        table.innerHTML = `
            <tr>
                <td colspan="7">
                    暂无可展示 Alpha
                </td>
            </tr>
        `;

        return;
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
                `;
            }
        );

    const alphas =
        data.alphas
        ||
        [];

    if(
        alphas.length === 0
    ){
        table.innerHTML = `
            <tr>
                <td colspan="7">
                    暂无 Alpha
                </td>
            </tr>
        `;

        return;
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
            `;
        }
    );
}


/* ==========================================================
   页面初始化与自动刷新
   ========================================================== */

async function initializeDashboard(){
    await Promise.all([
        loadBrainStatus(),
        loadRuntime(),
        loadSystemStatus(),
        loadCandidates(),
        loadMutations(),
        loadMarketData(),
        loadSignals(),
        loadHistoryDashboard()
    ]);
}


function scheduleSafeInterval(
    task,
    intervalMs
){
    setInterval(
        () => {
            Promise
                .resolve()
                .then(
                    () =>
                        task()
                )
                .catch(
                    error => {
                        console.error(
                            "Dashboard 自动刷新异常：",
                            error
                        );
                    }
                );
        },

        intervalMs
    );
}


window.addEventListener(
    "DOMContentLoaded",

    () => {
        initializeDashboard();

        scheduleSafeInterval(
            loadRuntime,
            3000
        );

        scheduleSafeInterval(
            loadSystemStatus,
            5000
        );

        scheduleSafeInterval(
            loadMarketData,
            5000
        );

        scheduleSafeInterval(
            loadSignals,
            15000
        );

        scheduleSafeInterval(
            loadCandidates,
            15000
        );

        scheduleSafeInterval(
            loadMutations,
            15000
        );

        scheduleSafeInterval(
            loadHistoryBackfillStatus,
            15000
        );

        scheduleSafeInterval(
            loadSignalStoreStatus,
            15000
        );

        scheduleSafeInterval(
            loadRecentSignalHistory,
            60000
        );
    }
);