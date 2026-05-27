"""岗位详情页解析"""
import asyncio
from playwright.async_api import Page
from utils.logger import get_logger
from utils.anti_detect import AntiDetect

logger = get_logger("job_detail")

SECURITY_CHECK_MARKER = "security-check"


class JobDetailParser:
    """岗位详情页解析器 — 新标签页打开，提取JD信息"""

    def __init__(self, page: Page, anti: AntiDetect):
        self.page = page
        self.anti = anti

    async def open_and_parse(self, job_url: str) -> tuple[dict | None, Page | None]:
        """
        在新标签页打开岗位详情并提取JD。
        使用原始URL（含追踪参数），保持与搜索会话的关联。
        """
        detail_page = None
        try:
            # 使用原始URL，不删参数——lid/sessionId/pk是页面正确渲染的关键
            logger.info(f"正在打开岗位详情: {job_url[:80]}...")

            detail_page = await self.page.context.new_page()
            await detail_page.goto(job_url, wait_until="domcontentloaded", timeout=30000)
            await self.anti.random_sleep(1, 2)

            if SECURITY_CHECK_MARKER in detail_page.url:
                logger.warning("  触发安全验证，跳过此岗位")
                await self._close_page(detail_page)
                return None, None

            if "job_detail" not in detail_page.url:
                logger.warning(f"  未到达详情页: {detail_page.url[:80]}")
                await self._close_page(detail_page)
                return None, None

            try:
                await self.anti.simulate_reading(detail_page)
            except Exception:
                pass

            await self._wait_for_content(detail_page)
            result = await self._extract_detail(detail_page)
            result["url"] = job_url
            return result, detail_page

        except Exception as e:
            logger.error(f"详情页解析失败: {e}")
            if detail_page:
                await self._close_page(detail_page)
            return None, None

    @staticmethod
    async def _close_page(page: Page):
        try:
            await page.close()
        except Exception:
            pass

    async def _wait_for_content(self, page: Page):
        selectors = [
            '[class*="job-detail"]',
            '[class*="job-sec"]',
            '.detail-content',
            '.job-main',
            '.job-detail-container',
        ]
        for sel in selectors:
            try:
                await page.wait_for_selector(sel, timeout=3000)
                return
            except Exception:
                continue
        await asyncio.sleep(1)

    async def _extract_detail(self, page: Page) -> dict:
        detail = {
            "title": "", "company": "", "salary": "",
            "city": "", "experience": "", "jd_text": "", "benefits": ""
        }

        if "job_detail" not in page.url:
            return detail

        try:
            detail = await page.evaluate("""
                () => {
                    const result = {
                        title: "", company: "", salary: "",
                        city: "", experience: "", jd_text: "", benefits: ""
                    };
                    // 标题: h1 或强匹配的job-name类
                    const titleEl = document.querySelector('h1, [class*="job-name"], [class*="job-title"]');
                    if (titleEl) result.title = titleEl.textContent.trim();
                    // 公司名: 优先精确匹配，排除宽泛的[class*="company"]（容易误匹配）
                    const companyEl = document.querySelector('[class*="company-name"], [class*="company-info"] a, [class*="employer"]');
                    if (companyEl) result.company = companyEl.textContent.trim();
                    // 薪资: 详情页上的红色或加粗薪资
                    const salaryEl = document.querySelector('.salary, [class*="salary"], .red');
                    if (salaryEl) result.salary = salaryEl.textContent.trim();
                    const jdSelectors = [
                        '[class*="job-sec"]', '[class*="job-detail"]',
                        '.detail-content', '[class*="job-main"]',
                        '.job-detail-container', '[class*="description"]',
                        '[class*="detail-box"]', '[class*="job-content"]'
                    ];
                    for (const sel of jdSelectors) {
                        const el = document.querySelector(sel);
                        if (el) {
                            const text = el.textContent.trim();
                            if (text.length > 100) { result.jd_text = text; break; }
                        }
                    }
                    if (!result.jd_text) {
                        const bodyText = document.body.innerText || '';
                        result.jd_text = bodyText.substring(0, 5000);
                    }
                    const tagEls = document.querySelectorAll('[class*="tag"], [class*="label"], .tag-list li, .tag-list span');
                    const tags = Array.from(tagEls).map(el => el.textContent.trim()).filter(t => t && t.length < 20);
                    if (tags.length >= 2) { result.city = tags[0] || ''; result.experience = tags[1] || ''; }
                    const welfareEl = document.querySelector('[class*="welfare"], [class*="benefit"], [class*="tag-container"]');
                    if (welfareEl) result.benefits = welfareEl.textContent.trim();
                    return result;
                }
            """)
        except Exception as e:
            logger.error(f"JS提取详情失败: {e}")

        logger.info(f"详情解析完成: {detail['title'][:30]} @ {detail['company'][:20]} | JD长度: {len(detail['jd_text'])}")
        return detail
