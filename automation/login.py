"""BOSS直聘登录模块"""
import asyncio
import sys
from playwright.async_api import Page
from utils.logger import get_logger
from utils.anti_detect import AntiDetect

logger = get_logger("login")

BOSS_BASE = "https://www.zhipin.com"
CHAT_URL = "https://www.zhipin.com/web/geek/chat"


class LoginManager:
    """处理BOSS直聘的登录流程"""

    def __init__(self, page: Page, anti_detect: AntiDetect):
        self.page = page
        self.anti = anti_detect

    async def ensure_logged_in(self) -> bool:
        """让你来判断登录状态，程序不自动检测"""
        try:
            logger.info(f"正在导航到 {BOSS_BASE} ...")
            await self.page.goto(BOSS_BASE, wait_until="load", timeout=30000)
        except Exception as e:
            logger.error(f"打开BOSS直聘失败: {e}")
            logger.error(f"当前页面URL: {self.page.url}")
            return False

        logger.info(f"当前URL: {self.page.url}")
        await asyncio.sleep(3)

        print()
        logger.info("=" * 50)
        logger.info("浏览器已打开 BOSS 直聘首页")
        logger.info("如果你已经登录了（能看到用户头像），直接按 Enter")
        logger.info("如果还没登录，请点击右上角登录后再按 Enter")
        logger.info("=" * 50)
        print()

        await asyncio.to_thread(sys.stdin.readline)

        # 验证登录
        try:
            await self.page.goto(CHAT_URL, wait_until="load", timeout=15000)
        except Exception as e:
            logger.error(f"打开聊天页失败: {e}")

        await asyncio.sleep(3)
        logger.info(f"验证URL: {self.page.url}")

        if "web/user" not in self.page.url and "login" not in self.page.url.lower():
            logger.info("登录验证通过!")
            return True

        logger.warning("检测到仍未登录，请登录后按 Enter 重试...")
        await self.page.goto(BOSS_BASE, wait_until="load", timeout=30000)
        await asyncio.to_thread(sys.stdin.readline)

        await self.page.goto(CHAT_URL, wait_until="load", timeout=15000)
        await asyncio.sleep(3)

        if "web/user" not in self.page.url and "login" not in self.page.url.lower():
            logger.info("登录验证通过!")
            return True

        logger.error("登录失败，退出")
        return False
