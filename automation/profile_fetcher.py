"""从BOSS直聘网页自动读取用户求职配置"""
from playwright.async_api import Page
from utils.logger import get_logger
from utils.anti_detect import AntiDetect

logger = get_logger("profile_fetcher")

RESUME_URL = "https://www.zhipin.com/web/geek/resume"


class ProfileFetcher:
    """从BOSS直聘抓取用户的求职意向和个人信息"""

    def __init__(self, page: Page, anti: AntiDetect):
        self.page = page
        self.anti = anti

    async def fetch(self) -> dict:
        """
        抓取用户在BOSS直聘上填写的求职信息
        返回与 user_profile.yaml 兼容的 dict
        """
        logger.info("正在从BOSS直聘读取你的求职信息...")
        info = {
            "keywords": [],
            "city": "",
            "min_salary": 0,
            "max_salary": 0,
            "name": "",
            "phone": "",
        }

        try:
            # 访问在线简历页
            await self.page.goto(RESUME_URL, wait_until="domcontentloaded", timeout=30000)
            await self.anti.random_sleep(3, 5)

            # 提取期望职位（keywords）
            job_titles = await self._extract_job_titles()
            if job_titles:
                info["keywords"] = job_titles
                logger.info(f"  期望岗位: {', '.join(job_titles)}")

            # 提取期望城市
            city = await self._extract_city()
            if city:
                info["city"] = city
                logger.info(f"  期望城市: {city}")

            # 提取期望薪资
            salary = await self._extract_salary()
            if salary:
                info["min_salary"] = salary["min"]
                info["max_salary"] = salary["max"]
                logger.info(f"  期望薪资: {salary['min']} - {salary['max']}")

            # 提取个人信息
            name = await self._extract_name()
            if name:
                info["name"] = name
                logger.info(f"  姓名: {name}")

            logger.info("求职信息读取完成")
        except Exception as e:
            logger.warning(f"自动读取配置失败: {e}，将使用 user_profile.yaml 中的配置")

        return info

    async def _extract_job_titles(self) -> list[str]:
        """提取期望职位"""
        selectors = [
            '[class*="expect-job"]',
            '[class*="expect-position"]',
            '[class*="job-title"]',
            '[class*="resume-job"]',
        ]
        for sel in selectors:
            try:
                el = self.page.locator(sel).first
                if await el.count() > 0:
                    text = (await el.text_content() or "").strip()
                    if text:
                        return [t.strip() for t in text.replace("，", ",").split(",") if t.strip()]
            except Exception:
                continue
        return []

    async def _extract_city(self) -> str:
        """提取期望城市"""
        selectors = [
            '[class*="expect-city"]',
            '[class*="expect-area"]',
            '[class*="expect-location"]',
            '[class*="work-city"]',
        ]
        for sel in selectors:
            try:
                el = self.page.locator(sel).first
                if await el.count() > 0:
                    return (await el.text_content() or "").strip()
            except Exception:
                continue

        # 也可以从页面整体文本中正则匹配
        try:
            body = await self.page.locator("body").text_content() or ""
            import re
            # 匹配常见城市名
            cities = ["北京", "上海", "广州", "深圳", "杭州", "成都", "武汉", "南京",
                       "西安", "苏州", "重庆", "天津", "长沙", "郑州", "东莞", "青岛"]
            for city in cities:
                if city in body:
                    return city
        except Exception:
            pass
        return ""

    async def _extract_salary(self) -> dict:
        """提取期望薪资，返回 {min, max}"""
        selectors = [
            '[class*="expect-salary"]',
            '[class*="salary-range"]',
        ]
        for sel in selectors:
            try:
                el = self.page.locator(sel).first
                if await el.count() > 0:
                    text = (await el.text_content() or "").strip()
                    return self._parse_salary(text)
            except Exception:
                continue
        return {"min": 0, "max": 0}

    def _parse_salary(self, text: str) -> dict:
        """解析薪资文本，如 '15K-25K' 或 '15000-25000'"""
        import re
        # 去除非数字字符，保留数字和K/k
        text = text.replace(" ", "").upper()
        # 匹配 15K-25K 格式
        match = re.search(r'(\d+)\s*K?\s*[-~至到]\s*(\d+)\s*K?', text)
        if match:
            low, high = int(match.group(1)), int(match.group(2))
            # 如果是K为单位
            if "K" in text.upper():
                low *= 1000
                high *= 1000
            return {"min": low, "max": high}
        # 匹配纯数字格式 15000-25000
        match = re.search(r'(\d{4,6})\s*[-~至到]\s*(\d{4,6})', text)
        if match:
            return {"min": int(match.group(1)), "max": int(match.group(2))}
        return {"min": 0, "max": 0}

    async def _extract_name(self) -> str:
        """提取用户姓名"""
        selectors = [
            '[class*="user-name"]',
            '[class*="resume-name"]',
            '[class*="real-name"]',
            '[class*="profile-name"]',
        ]
        for sel in selectors:
            try:
                el = self.page.locator(sel).first
                if await el.count() > 0:
                    return (await el.text_content() or "").strip()
            except Exception:
                continue
        return ""

    def update_config(self, config: dict, fetched: dict) -> dict:
        """
        合并策略:
          - keywords: YAML + BOSS直聘 合并去重
          - cities: YAML + BOSS直聘 合并去重
          - salary: YAML优先，BOSS直聘仅作默认值
          - name: BOSS直聘优先
        """
        # keywords: 合并去重
        yaml_keywords = config["job_prefs"].get("keywords", [])
        fetched_keywords = fetched.get("keywords", [])
        merged_kw = list(dict.fromkeys(yaml_keywords + fetched_keywords))
        if merged_kw:
            config["job_prefs"]["keywords"] = merged_kw

        # cities: 合并去重
        yaml_cities = config["job_prefs"].get("cities", [])
        fetched_city = fetched.get("city", "")
        if fetched_city and fetched_city not in yaml_cities:
            yaml_cities.append(fetched_city)
        # 确保 cities 字段存在
        if yaml_cities:
            config["job_prefs"]["cities"] = yaml_cities

        # salary: YAML > BOSS直聘
        if not config["job_prefs"].get("min_salary") and fetched.get("min_salary"):
            config["job_prefs"]["min_salary"] = fetched["min_salary"]
        if not config["job_prefs"].get("max_salary") and fetched.get("max_salary"):
            config["job_prefs"]["max_salary"] = fetched["max_salary"]

        # name: BOSS直聘优先
        if fetched.get("name"):
            config["user"]["name"] = fetched["name"]

        return config
