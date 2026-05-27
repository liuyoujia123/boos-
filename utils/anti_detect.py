"""反检测工具模块 - 随机延迟、拟人化操作、频率限制"""
import random
import asyncio
from datetime import datetime, timedelta
from playwright.async_api import Page


class AntiDetect:
    """反检测核心类，封装所有拟人化操作"""

    def __init__(self, config: dict):
        anti = config["anti_detect"]
        self.page_stay_min = anti["page_stay_min"]
        self.page_stay_max = anti["page_stay_max"]
        self.apply_interval_min = anti["apply_interval_min"]
        self.apply_interval_max = anti["apply_interval_max"]
        self.max_per_hour = anti["max_per_hour"]
        self.max_per_day = anti["max_per_day"]
        self.work_hours_start = anti.get("work_hours_start", 9)
        self.work_hours_end = anti.get("work_hours_end", 18)
        self._hourly_count = 0
        self._daily_count = 0
        self._hour_reset_at = datetime.now()
        self._day_reset_at = datetime.now().replace(hour=0, minute=0, second=0)

    # ── 延迟类 ──────────────────────────────────────────

    async def random_sleep(self, min_sec: float, max_sec: float):
        """随机等待 min_sec ~ max_sec 秒"""
        delay = random.uniform(min_sec, max_sec)
        await asyncio.sleep(delay)

    async def human_delay(self, base: float = 1.0):
        """拟人化短暂停顿（阅读、思考），base 为基础秒数"""
        delay = base + random.uniform(0.3, 1.5)
        await asyncio.sleep(delay)

    async def page_stay(self):
        """模拟在详情页阅读岗位JD的停留时间"""
        delay = random.uniform(self.page_stay_min, self.page_stay_max)
        await asyncio.sleep(delay)

    # ── 鼠标类 ──────────────────────────────────────────

    async def human_click(self, page: Page, selector: str):
        """拟人化点击：先移动到元素附近，再微调后点击"""
        element = page.locator(selector).first
        box = await element.bounding_box()
        if box is None:
            return
        target_x = box["x"] + box["width"] * random.uniform(0.2, 0.8)
        target_y = box["y"] + box["height"] * random.uniform(0.3, 0.7)
        # 从随机位置移动过来（模拟鼠标轨迹）
        start_x = random.uniform(100, 600)
        start_y = random.uniform(100, 400)
        steps = random.randint(8, 20)
        for i in range(steps + 1):
            t = i / steps
            # 贝塞尔曲线模拟
            cx = random.uniform(min(start_x, target_x), max(start_x, target_x))
            cy = random.uniform(min(start_y, target_y), max(start_y, target_y))
            cur_x = (1 - t) ** 2 * start_x + 2 * (1 - t) * t * cx + t ** 2 * target_x
            cur_y = (1 - t) ** 2 * start_y + 2 * (1 - t) * t * cy + t ** 2 * target_y
            await page.mouse.move(cur_x, cur_y)
            await asyncio.sleep(random.uniform(0.002, 0.008))
        await page.mouse.click(target_x, target_y)

    async def human_scroll(self, page: Page, distance: int | None = None):
        """随机滚动页面（JS scrollBy，不依赖窗口焦点）"""
        if distance is None:
            distance = random.randint(100, 500)
        steps = random.randint(3, 8)
        step_dist = distance // steps
        for _ in range(steps):
            d = step_dist + random.randint(-20, 20)
            await page.evaluate(f"window.scrollBy(0, {d})")
            await asyncio.sleep(random.uniform(0.1, 0.4))

    async def simulate_reading(self, page: Page):
        """模拟阅读JD：JS滚动，不依赖窗口焦点（约8-15秒）"""
        await self.human_delay(random.uniform(1, 2))

        scrolls = random.randint(2, 4)
        for i in range(scrolls):
            dist = random.randint(200, 500)
            steps = random.randint(3, 6)
            step_dist = dist // steps
            for _ in range(steps):
                d = step_dist + random.randint(-30, 30)
                await page.evaluate(f"window.scrollBy(0, {d})")
                await asyncio.sleep(random.uniform(0.03, 0.15))

            if random.random() < 0.2:
                await self.human_delay(random.uniform(2, 4))
            else:
                await self.human_delay(random.uniform(0.8, 2))

            if random.random() < 0.2:
                back_dist = random.randint(50, 150)
                await page.evaluate(f"window.scrollBy(0, {-back_dist})")
                await self.human_delay(random.uniform(0.3, 1))

        if random.random() < 0.3:
            d = random.randint(200, 600)
            await page.evaluate(f"window.scrollBy(0, {-d})")
            await self.human_delay(0.3)

    # ── 频率限制 ────────────────────────────────────────

    def _reset_counters(self):
        now = datetime.now()
        if now - self._hour_reset_at > timedelta(hours=1):
            self._hourly_count = 0
            self._hour_reset_at = now
        if now.date() > self._day_reset_at.date():
            self._daily_count = 0
            self._day_reset_at = now.replace(hour=0, minute=0, second=0)

    def can_apply(self) -> bool:
        """检查是否还能继续投递"""
        self._reset_counters()
        return self._hourly_count < self.max_per_hour and self._daily_count < self.max_per_day

    def record_apply(self):
        self._reset_counters()
        self._hourly_count += 1
        self._daily_count += 1

    @property
    def hourly_count(self) -> int:
        self._reset_counters()
        return self._hourly_count

    @property
    def daily_count(self) -> int:
        self._reset_counters()
        return self._daily_count

    def is_work_time(self) -> bool:
        """检查当前是否在模拟工作时间段内"""
        hour = datetime.now().hour
        return self.work_hours_start <= hour < self.work_hours_end

    async def wait_if_needed(self):
        """如果需要（不在工作时间），等待到工作时间"""
        while not self.is_work_time():
            now = datetime.now()
            next_start = now.replace(hour=self.work_hours_start, minute=0, second=0)
            if now.hour >= self.work_hours_end:
                next_start += timedelta(days=1)
            wait_sec = (next_start - now).total_seconds()
            from utils.logger import get_logger
            logger = get_logger("anti_detect")
            logger.info(f"非工作时间，等待 {wait_sec / 3600:.1f} 小时...")
            await asyncio.sleep(min(wait_sec, 3600))  # 每小时检查一次
