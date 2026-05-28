"""BOSS直聘自动投递Agent - 主入口"""
import asyncio
import signal
import sys
from pathlib import Path

from config.settings import (
    load_config,
    get_deepseek_api_key,
    get_deepseek_api_base,
    get_resume_pdf_path,
)
from utils.logger import get_logger
from utils.anti_detect import AntiDetect
from automation.browser import BrowserManager
from automation.login import LoginManager
from automation.profile_fetcher import ProfileFetcher
from automation.job_scraper import JobScraper
from automation.job_detail import JobDetailParser
from automation.applier import JobApplier
from llm.deepseek_client import DeepSeekClient
from llm.matcher import JobMatcher
from resume.pdf_parser import ResumeParser
from resume.resume_sender import ResumeSender
from storage.db import Database
from storage.models import JobStatus

logger = get_logger("main")


class BossAgent:
    """BOSS直聘自动投递Agent主控制器"""

    def __init__(self, headless: bool = False):
        self.headless = headless
        self.config = load_config()
        self.anti = AntiDetect(self.config)
        self.db = Database()
        self._browser_mgr = BrowserManager(headless=headless)
        self._page = None
        self._resume_info = ""
        self._running = False

    async def initialize(self):
        """初始化所有模块"""
        logger.info("=" * 50)
        logger.info("BOSS直聘自动投递Agent 启动中...")
        logger.info("=" * 50)

        # 1. 解析简历
        logger.info("[1/6] 解析简历...")
        resume_path = get_resume_pdf_path(self.config)
        api_key = get_deepseek_api_key(self.config)
        api_base = get_deepseek_api_base(self.config)

        # 构建 DeepSeek thinking 模式
        extra_body = {}
        if self.config["matching"].get("model_mode") == "high":
            extra_body = {"thinking": {"type": "enabled"}}

        llm_client = DeepSeekClient(api_key=api_key, api_base=api_base, extra_body=extra_body)
        resume_parser = ResumeParser(resume_path, llm_client=llm_client)
        self._resume_info = resume_parser.get_match_text()
        logger.info(f"简历信息长度: {len(self._resume_info)} 字符")

        # 2. 启动浏览器
        logger.info("[2/6] 启动浏览器...")
        self._page = await self._browser_mgr.start()
        self._matcher = JobMatcher(llm_client, model=self.config["matching"]["model"])

        # 3. 登录
        logger.info("[3/6] 登录BOSS直聘...")
        login_mgr = LoginManager(self._page, self.anti)
        if not await login_mgr.ensure_logged_in():
            logger.error("登录失败，无法继续")
            return
        # 登录成功后保存 cookies，下次自动登录
        await self._browser_mgr.save_cookies()

        # 4. 从BOSS直聘网页自动读取求职配置
        logger.info("[4/6] 读取你在BOSS直聘上的求职意向...")
        fetcher = ProfileFetcher(self._page, self.anti)
        fetched = await fetcher.fetch()
        self.config = fetcher.update_config(self.config, fetched)
        # 更新anti_detect中的频率限制（如果配置文件有覆盖的话）
        self.anti = AntiDetect(self.config)
        cities = self.config['job_prefs'].get("cities", [self.config['job_prefs'].get("city", "")])
        logger.info(f"  当前配置: 岗位={self.config['job_prefs']['keywords']}, "
                    f"城市={cities}, "
                    f"薪资={self.config['job_prefs']['min_salary']}-{self.config['job_prefs']['max_salary']}, "
                    f"类型={self.config['job_prefs'].get('job_type', '全职')}")

        # 5. 初始化其他模块
        logger.info("[5/6] 初始化抓取和投递模块...")
        self._scraper = JobScraper(self._page, self.anti, self.db, self.config)
        await self._scraper.prepare()
        self._detail_parser = JobDetailParser(self._page, self.anti)
        self._applier = JobApplier(self._page, self.anti, self.db, self.config)
        self._resume_sender = ResumeSender(self._page, self.anti, self.db, resume_path)

        logger.info("[6/6] 初始化完成!")
        logger.info("=" * 50)

    async def run(self, max_pages_per_keyword: int = 1, monitor_chats: bool = True):
        """
        主运行流程 —— 边搜边投，搜到一个岗位立刻处理
        """
        if not self._page:
            logger.error("未初始化，请先调用 initialize()")
            return

        self._running = True
        self._run_applied = 0
        threshold = self.config["matching"]["threshold"]
        keywords = self.config["job_prefs"]["keywords"]
        cities = self.config["job_prefs"].get("cities", [self.config["job_prefs"].get("city", "北京")])
        max_per_run = self.config["anti_detect"].get("max_per_run", 50)

        # 启动HR消息监控
        monitor_task = None
        if monitor_chats:
            monitor_task = asyncio.create_task(
                self._resume_sender.monitor_and_reply(check_interval=60)
            )
            logger.info("已启动HR消息后台监控")

        # keywords固定顺序，每个keyword下城市按权重随机排序
        import random as _random
        city_weights = self.config["job_prefs"].get("city_weights", {})
        search_tasks = []
        for kw in keywords:
            # 加权随机排序：高权重城市更可能排在前面
            if city_weights:
                weighted = [(_random.random() ** (1.0 / city_weights.get(c, 1)), c) for c in cities]
                weighted.sort(reverse=True)
                shuffled_cities = [c for _, c in weighted]
            else:
                shuffled_cities = list(cities)
                _random.shuffle(shuffled_cities)
            for c in shuffled_cities:
                search_tasks.append((kw, c))
        logger.info(f"搜索任务: keywords固定顺序 × 城市加权随机，共 {len(search_tasks)} 组")

        try:
            for keyword, city in search_tasks:
                if not self._running or not self.anti.can_apply():
                    logger.warning("达到投递上限，暂停")
                    monitor_task and monitor_task.cancel()
                    return

                if self._run_applied >= max_per_run:
                    logger.warning(f"单次运行已投递 {self._run_applied}/{max_per_run}，自动终止")
                    monitor_task and monitor_task.cancel()
                    return

                logger.info(f"\n{'='*30} {keyword} @ {city} {'='*30}")
                jobs = await self._scraper.search_jobs(keyword, city, max_pages=max_pages_per_keyword)

                for job in jobs:
                    if not self._running or not self.anti.can_apply():
                        break
                    if self._run_applied >= max_per_run:
                        logger.warning(f"单次运行已达上限 {self._run_applied}/{max_per_run}，停止")
                        break

                    detail_page = None
                    try:
                        logger.info(f"处理: {job['title'][:35]} @ {job['company'][:15]} | {job.get('salary', '')}")

                        # 在新标签页打开详情
                        detail, detail_page = await self._detail_parser.open_and_parse(job["url"])
                        if not detail:
                            continue

                        if not detail.get("title"):
                            detail["title"] = job["title"]
                        if not detail.get("company"):
                            detail["company"] = job["company"]

                        # LLM匹配
                        match_result = await self._matcher.evaluate(
                            resume_info=self._resume_info,
                            job_title=detail["title"],
                            company=detail["company"],
                            salary=detail.get("salary", ""),
                            city=job.get("city", ""),
                            job_description=detail.get("jd_text", ""),
                            job_type=self.config["job_prefs"].get("job_type", "全职"),
                            intern_duration=self.config["job_prefs"].get("intern_duration", ""),
                            min_salary=self.config["job_prefs"].get("min_salary", 0) or 0,
                            max_salary=self.config["job_prefs"].get("max_salary", 9999) or 9999,
                        )

                        score = match_result.get("match_score", 0)
                        recommendation = match_result.get("recommendation", "skip")
                        logger.info(f"  匹配度: {score}分 | {recommendation}")

                        if self._matcher.should_apply(match_result, threshold):
                            logger.info(f"  >>> 投递!")
                            applied = await self._applier.apply(detail, match_result, page=detail_page)

                            # 先关闭详情页，再做长等待（避免页面开着傻等）
                            if detail_page:
                                try:
                                    await detail_page.close()
                                except Exception:
                                    pass
                            detail_page = None  # 标记已关闭

                            if applied:
                                self._run_applied += 1
                                logger.info(f"  单次已投递: {self._run_applied}/{max_per_run}")
                                await self.anti.random_sleep(
                                    self.anti.apply_interval_min,
                                    self.anti.apply_interval_max,
                                )
                        else:
                            import hashlib
                            job_id = hashlib.md5(job["url"].encode()).hexdigest()[:16]
                            self._save_skipped_job(job_id, detail, match_result)

                    except Exception as e:
                        logger.error(f"  处理岗位异常: {e}", exc_info=True)

                    finally:
                        # 兜底：确保详情页关闭
                        if detail_page:
                            try:
                                await detail_page.close()
                            except Exception:
                                pass
                        # 切回搜索页
                        try:
                            await self._page.bring_to_front()
                        except Exception:
                            pass

                await self.anti.random_sleep(5, 10)

        finally:
            if monitor_task:
                monitor_task.cancel()
                try:
                    await monitor_task
                except asyncio.CancelledError:
                    pass

        logger.info("\n" + "=" * 50)
        logger.info(f"投递完成! 本次: {self._run_applied}个 | 今日: {self.anti.daily_count}个")
        logger.info("=" * 50)

    def _save_skipped_job(self, job_id: str, detail: dict, match_result: dict):
        import json
        job_dict = {
            "id": job_id,
            "url": detail["url"],
            "title": detail.get("title", ""),
            "company": detail.get("company", ""),
            "salary": detail.get("salary", ""),
            "city": detail.get("city", ""),
            "experience": detail.get("experience", ""),
            "tags": json.dumps(detail.get("tags", []), ensure_ascii=False),
            "jd_text": detail.get("jd_text", ""),
            "match_score": match_result.get("match_score", 0),
            "match_reason": match_result.get("overall_assessment", ""),
            "status": JobStatus.SKIPPED,
        }
        self.db.save_job(job_dict)

    async def monitor_only(self, check_interval: int = 60):
        """仅监控HR消息模式"""
        if not self._page:
            logger.error("未初始化")
            return
        self._running = True
        logger.info("进入HR消息监控模式...")
        await self._resume_sender.monitor_and_reply(check_interval=check_interval)

    async def shutdown(self):
        """安全关闭"""
        self._running = False
        await self._browser_mgr.close()
        logger.info("Agent已关闭")

    async def show_stats(self):
        """显示统计信息"""
        today = self.db.get_applications_today()
        hour = self.db.get_applications_this_hour()
        logger.info(f"投递统计: 今日 {today} 个, 本小时 {hour} 个")
        logger.info(f"频率限制: 小时 {self.anti.hourly_count}/{self.anti.max_per_hour}, "
                    f"日 {self.anti.daily_count}/{self.anti.max_per_day}")


async def main():
    agent = BossAgent(headless=False)

    # 注册信号处理
    def signal_handler(sig, frame):
        logger.info("收到中断信号，正在安全退出...")
        asyncio.create_task(agent.shutdown())
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    try:
        await agent.initialize()
        await agent.run(max_pages_per_keyword=3, monitor_chats=True)
        await agent.show_stats()
    except Exception as e:
        logger.error(f"运行异常: {e}", exc_info=True)
    finally:
        await agent.shutdown()


if __name__ == "__main__":
    # 设置环境变量（也可通过.env文件设置）
    # export DEEPSEEK_API_KEY="your-api-key"
    # export BOSS_PHONE="your-phone"
    # export BOSS_PASSWORD="your-password"
    asyncio.run(main())
