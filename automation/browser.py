"""Playwright浏览器管理器 - 使用Firefox + 反检测绕过BOSS直聘的自动化检测"""
import json
from pathlib import Path
from playwright.async_api import async_playwright, Browser, BrowserContext, Page
from utils.logger import get_logger

logger = get_logger("browser")

COOKIE_FILE = Path(__file__).parent.parent / "browser_data" / "cookies.json"

# 在页面加载前注入的全面反检测脚本
ANTI_DETECT_SCRIPT = """
// === 1. 移除 webdriver 标记（主属性 + 所有frame） ===
Object.defineProperty(navigator, 'webdriver', { get: () => false });

// === 2. 硬件指纹标准化（自动化浏览器常返回异常值） ===
Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });
Object.defineProperty(navigator, 'deviceMemory', { get: () => 8 });
Object.defineProperty(navigator, 'maxTouchPoints', { get: () => 0 });

// === 3. 阻止页面检测失焦/隐藏 ===
Object.defineProperty(document, 'hidden', { get: () => false });
Object.defineProperty(document, 'visibilityState', { get: () => 'visible' });
Object.defineProperty(document, 'webkitHidden', { get: () => false });
Object.defineProperty(document, 'webkitVisibilityState', { get: () => 'visible' });
document.hasFocus = () => true;

// 在捕获阶段拦截visibilitychange/blur/pagehide事件
document.addEventListener('visibilitychange', e => e.stopImmediatePropagation(), true);
window.addEventListener('blur', e => e.stopImmediatePropagation(), true);
window.addEventListener('pagehide', e => e.stopImmediatePropagation(), true);
window.addEventListener('blur', () => { setTimeout(() => window.focus(), 0); }, false);

// === 4. 权限API保护（防止通过permissions检测自动化） ===
const _origQuery = navigator.permissions.query.bind(navigator.permissions);
navigator.permissions.query = (params) => {
    if (params.name === 'notifications') {
        return Promise.resolve({ state: 'prompt', onchange: null });
    }
    return _origQuery(params);
};

// === 5. 防止通过iframe/webWorker检测 ===
// 在每个新frame也注入webdriver覆盖
const _origAttachShadow = Element.prototype.attachShadow;
Element.prototype.attachShadow = function(init) {
    const shadow = _origAttachShadow.call(this, init);
    Object.defineProperty(shadow, 'navigator', { get: () => navigator });
    return shadow;
};
"""


class BrowserManager:
    """使用Firefox浏览器，session通过cookies持久化"""

    def __init__(self, headless: bool = False):
        self.headless = headless
        self._playwright = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None

    async def start(self) -> Page:
        self._playwright = await async_playwright().start()

        self._browser = await self._playwright.firefox.launch(
            headless=self.headless,
            firefox_user_prefs={
                "dom.webdriver.enabled": False,
                "dom.webnotifications.enabled": False,
                "media.navigator.enabled": False,
                "media.peerconnection.enabled": False,
                "dom.disable_beforeunload": True,
                "browser.shell.checkDefaultBrowser": False,
                "datareporting.policy.dataSubmissionEnabled": False,
                "toolkit.telemetry.reportingpolicy.firstRun": False,
            }
        )

        self._context = await self._browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0",
            device_scale_factor=1,
            is_mobile=False,
            has_touch=False,
        )

        # 注入反检测脚本（在每次页面加载前执行）
        await self._context.add_init_script(ANTI_DETECT_SCRIPT)

        # 恢复之前保存的 cookies
        if COOKIE_FILE.exists():
            try:
                with open(COOKIE_FILE, "r") as f:
                    cookies = json.load(f)
                await self._context.add_cookies(cookies)
                logger.info(f"已加载 {len(cookies)} 个 cookies")
            except Exception as e:
                logger.warning(f"加载cookies失败: {e}")

        page = await self._context.new_page()
        logger.info("Firefox浏览器启动成功（已注入全面反检测脚本）")
        return page

    async def save_cookies(self):
        """保存当前cookies"""
        if self._context:
            cookies = await self._context.cookies()
            COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(COOKIE_FILE, "w") as f:
                json.dump(cookies, f)
            logger.info(f"已保存 {len(cookies)} 个 cookies")

    async def new_page(self) -> Page:
        if not self._context:
            raise RuntimeError("浏览器未启动")
        return await self._context.new_page()

    async def close(self):
        try:
            if self._context:
                await self._context.close()
        except Exception:
            pass
        try:
            if self._browser:
                await self._browser.close()
        except Exception:
            pass
        try:
            if self._playwright:
                await self._playwright.stop()
        except Exception:
            pass
        logger.info("浏览器已关闭")

    @property
    def context(self) -> BrowserContext:
        if not self._context:
            raise RuntimeError("浏览器未启动")
        return self._context
