"""BOSS直聘岗位列表抓取"""
from urllib.parse import quote
from playwright.async_api import Page
from utils.logger import get_logger
from utils.anti_detect import AntiDetect
from storage.db import Database

logger = get_logger("job_scraper")

BOSS_SEARCH_URL = "https://www.zhipin.com/web/geek/job?city={city}&query={keyword}"


class JobScraper:
    """岗位搜索与列表抓取"""

    def __init__(self, page: Page, anti: AntiDetect, db: Database, config: dict):
        self.page = page
        self.anti = anti
        self.db = db
        self.config = config
        self.skipped_urls = set()

    async def prepare(self):
        self.skipped_urls = self.db.get_skipped_job_urls()
        logger.info(f"已加载 {len(self.skipped_urls)} 个已处理岗位用于过滤")

    async def search_jobs(self, keyword: str, city: str, max_pages: int = 3) -> list[dict]:
        """从BOSS直聘首页搜索框输入关键词，在结果页上用UI筛选实习"""
        all_jobs = []
        job_type = self.config.get("job_prefs", {}).get("job_type", "")

        try:
            logger.info(f"搜索 [{keyword}] @ [{city}] — 从首页搜索框输入")
            await self.page.goto("https://www.zhipin.com/", wait_until="domcontentloaded", timeout=30000)
            await self.anti.random_sleep(3, 5)

            submitted = await self.page.evaluate(f"""
                () => {{
                    const inputs = document.querySelectorAll('input[type="text"], input[placeholder*="搜索"], input[placeholder*="职位"], input[placeholder*="公司"], input.search-input');
                    for (const input of inputs) {{
                        if (input.offsetParent !== null) {{
                            input.focus();
                            input.value = '';
                            const kw = '{keyword}';
                            for (const ch of kw) {{
                                input.value += ch;
                                input.dispatchEvent(new Event('input', {{ bubbles: true }}));
                            }}
                            const form = input.closest('form');
                            if (form) {{
                                form.dispatchEvent(new Event('submit', {{ bubbles: true, cancelable: true }}));
                            }}
                            input.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Enter', bubbles: true }}));
                            input.dispatchEvent(new KeyboardEvent('keyup', {{ key: 'Enter', bubbles: true }}));
                            return 'submitted';
                        }}
                    }}
                    return 'no-input-found';
                }}
            """)
            logger.info(f"  首页搜索提交: {submitted}")
            await self.anti.random_sleep(5, 8)

        except Exception as e:
            logger.error(f"  首页搜索失败: {e}")
            return all_jobs

        # 在搜索结果页面上直接用UI切换筛选条件（不跳转URL！）
        if job_type == "实习":
            await self._click_internship_tab()
            await self.anti.random_sleep(3, 5)

        # 如果当前城市不对，切换城市
        await self._select_city(city)
        await self.anti.random_sleep(3, 5)

        # 第二步：逐页解析
        for page_num in range(1, max_pages + 1):
            # 第一页已经在上面加载好了，后续页点击"下一页"按钮（保持筛选状态）
            if page_num > 1:
                logger.info(f"  翻到第{page_num}页")
                try:
                    ok = await self._click_next_page()
                    if not ok:
                        break
                    await self.anti.random_sleep(5, 8)
                except Exception as e:
                    logger.error(f"  翻页失败: {e}")
                    break

            # 等列表渲染 + 拟人滚动
            try:
                await self.anti.human_scroll(self.page, 300)
                await self.anti.random_sleep(2, 3)
            except Exception:
                pass

            if "web/geek/job" not in self.page.url and "job_detail" not in self.page.url:
                logger.warning(f"  不在搜索页: {self.page.url[:80]}")
                break

            jobs = await self._parse_job_list()
            new_jobs = [j for j in jobs if j["url"] not in self.skipped_urls]
            all_jobs.extend(new_jobs)
            logger.info(f"  第{page_num}页: 共{len(jobs)}个, 新{len(new_jobs)}个")

            if len(jobs) == 0:
                break
            if not await self._has_next_page():
                break

            await self.anti.random_sleep(5, 10)

        logger.info(f"[{keyword}] @ [{city}] 共获取 {len(all_jobs)} 个新岗位")
        return all_jobs

    async def _click_internship_tab(self):
        """在搜索结果页找到并点击'实习'tab，切换职位类型筛选"""
        try:
            # 先诊断：看看页面DOM结构
            diagnosis = await self.page.evaluate("""
                () => {
                    const results = [];
                    const allEls = document.querySelectorAll('span, div, a, li, button');
                    for (const el of allEls) {
                        const text = el.textContent.trim();
                        if ((text === '实习' || text === '全职' || text === '兼职') && el.offsetParent !== null) {
                            // 找祖辈容器（往上3层）
                            let ancestor = el.parentElement;
                            let ancestorInfo = '';
                            for (let i = 0; i < 3 && ancestor; i++) {
                                const cls = (ancestor.className || '').toString().substring(0, 60);
                                ancestorInfo += ancestor.tagName + '.' + cls + ' > ';
                                ancestor = ancestor.parentElement;
                            }
                            results.push({
                                text: text,
                                tag: el.tagName,
                                class: (el.className || '').toString().substring(0, 80),
                                ancestors: ancestorInfo,
                                clickable: el.onclick !== null || el.tagName === 'A' || el.tagName === 'BUTTON',
                            });
                        }
                    }
                    return results;
                }
            """)
            logger.info(f"  职位类型tab诊断: 找到{len(diagnosis)}个候选 (全职/实习/兼职)")
            for d in diagnosis[:8]:
                logger.info(f"    '{d['text']}' [{d['tag']}] class={d['class'][:50]}")
                logger.info(f"      DOM层级: {d['ancestors'][:100]}")

            # 方式1: Playwright locator + force click
            try:
                tab = self.page.locator('span:text-is("实习"), div:text-is("实习"), li:text-is("实习")').first
                if await tab.count() > 0 and await tab.is_visible():
                    await tab.click(force=True, timeout=5000)
                    logger.info("  实习tab: Playwright force click → 成功")
                    return
            except Exception as e:
                logger.info(f"  方式1失败: {e}")

            # 方式2: 通过text匹配点击
            try:
                tab = self.page.get_by_text("实习", exact=True).first
                if await tab.count() > 0 and await tab.is_visible():
                    await tab.click(force=True, timeout=5000)
                    logger.info("  实习tab: get_by_text click → 成功")
                    return
            except Exception as e:
                logger.info(f"  方式2失败: {e}")

            # 方式3: JS找到"求职类型"附近的"实习"并触发React事件
            result = await self.page.evaluate("""
                () => {
                    // 找带有"求职类型"或"职位类型"文字的容器
                    let container = null;
                    const allEls = document.querySelectorAll('*');
                    for (const el of allEls) {
                        if (el.children.length >= 2 && el.children.length <= 10) {
                            const text = el.textContent;
                            if (text.includes('求职类型') || text.includes('职位类型') || text.includes('全职')) {
                                if (text.includes('全职') && text.includes('实习')) {
                                    container = el;
                                    break;
                                }
                            }
                        }
                    }
                    if (!container) {
                        // 兜底：找同时包含"全职"和"实习"的最小容器
                        const candidates = [];
                        for (const el of allEls) {
                            const text = el.textContent.trim();
                            if (text.includes('全职') && text.includes('实习') && el.children.length <= 15) {
                                candidates.push({el: el, len: text.length});
                            }
                        }
                        candidates.sort((a, b) => a.len - b.len);
                        if (candidates.length > 0) container = candidates[0].el;
                    }

                    if (!container) return 'no-container';

                    // 在容器内找"实习"元素并点击
                    const items = container.querySelectorAll('span, div, li, a, button');
                    for (const item of items) {
                        if (item.textContent.trim() === '实习') {
                            // 模拟完整鼠标事件链
                            ['pointerover', 'pointerdown', 'mousedown', 'focus', 'pointerup', 'mouseup', 'click'].forEach(type => {
                                item.dispatchEvent(new PointerEvent(type, {
                                    bubbles: true, cancelable: true, view: window, pointerId: 1
                                }));
                            });
                            return 'clicked';
                        }
                    }
                    return 'no-internship-element';
                }
            """)
            logger.info(f"  实习tab 方式3: {result}")

            if result != 'clicked':
                logger.warning("  实习tab: 所有方式均失败")

        except Exception as e:
            logger.warning(f"  点击实习tab异常: {e}")

    async def _select_city(self, target_city: str):
        """在搜索结果页上切换城市（通过UI交互，不跳转URL）"""
        try:
            # 先检查当前城市是否已经正确
            current = await self._get_current_city()
            if current and target_city in current:
                logger.info(f"  城市已匹配: {current}")
                return

            logger.info(f"  切换城市: {current or '未知'} → {target_city}")
            await self.page.evaluate(f"""
                () => {{
                    // 找城市切换入口
                    const citySelectors = [
                        '[class*="city"]', '[class*="area"]',
                        '[class*="location"]', '[class*="address-switch"]',
                    ];
                    let cityEl = null;
                    for (const sel of citySelectors) {{
                        const el = document.querySelector(sel);
                        if (el && el.offsetParent !== null) {{
                            const text = el.textContent.trim();
                            if (text.length < 20) {{ cityEl = el; break; }}
                        }}
                    }}
                    if (cityEl) {{
                        cityEl.click();
                        // 城市面板打开后，延迟找目标城市
                        setTimeout(() => {{
                            const allEls = document.querySelectorAll('span, div, a, li');
                            for (const el of allEls) {{
                                if (el.textContent.trim() === '{target_city}' && el.offsetParent !== null) {{
                                    el.click();
                                    break;
                                }}
                            }}
                        }}, 800);
                        return 'clicked';
                    }}
                    return 'city-btn-not-found';
                }}
            """)
            await self.anti.random_sleep(2, 3)
        except Exception as e:
            logger.warning(f"  切换城市失败: {e}")

    async def _get_current_city(self) -> str | None:
        """获取搜索结果页当前城市"""
        try:
            city = await self.page.evaluate("""
                () => {
                    const sels = [
                        '[class*="city-name"]', '[class*="city-text"]',
                        '[class*="selected-city"]', '[class*="current-city"]',
                        '[class*="city-switch"] span',
                    ];
                    for (const sel of sels) {
                        const el = document.querySelector(sel);
                        if (el && el.textContent.trim().length < 10) {
                            return el.textContent.trim();
                        }
                    }
                    return '';
                }
            """)
            return city or None
        except Exception:
            return None

    async def _parse_job_list(self) -> list[dict]:
        """用 JavaScript 从页面提取岗位列表（只取搜索结果，排除推荐区域）"""
        jobs = []
        try:
            jobs = await self.page.evaluate("""
                () => {
                    const results = [];
                    const selectors = [
                        '.search-job-result',
                        '.job-list-box',
                        '.search-result-list',
                        '[class*="search-job-result"]',
                        '[class*="job-result-list"]',
                    ];
                    let container = null;
                    for (const sel of selectors) {
                        container = document.querySelector(sel);
                        if (container) break;
                    }
                    if (!container) {
                        const uls = document.querySelectorAll('ul');
                        for (const ul of uls) {
                            if (ul.querySelectorAll('a[href*="/job_detail/"]').length >= 3) {
                                container = ul;
                                break;
                            }
                        }
                    }
                    // 找不到专用容器，兜底从页面提取（宁可多不要少，LLM会过滤）
                    if (!container) {
                        const allPageLinks = document.querySelectorAll('a[href*="/job_detail/"]');
                        if (allPageLinks.length > 0) {
                            container = document;
                        } else {
                            return results;
                        }
                    }

                    const links = container.querySelectorAll('a[href*="/job_detail/"]');
                    const seen = new Set();
                    links.forEach(link => {
                        const title = link.textContent.trim();
                        if (!title || title.length < 3) return;
                        const href = link.getAttribute('href');
                        if (!href || seen.has(href)) return;
                        seen.add(href);
                        let card = link.closest('li');
                        if (!card) card = link.parentElement;
                        if (!card) card = link;
                        // 公司名：精确匹配 company-name，排除 company-location 等
                        const companyEl = card.querySelector('[class*="company-name"]');
                        const company = companyEl ? companyEl.textContent.trim() : '';
                        const salaryEl = card.querySelector('[class*="salary"], .red');
                        const salary = salaryEl ? salaryEl.textContent.trim() : '';
                        const tagEls = card.querySelectorAll('.tag-list li, .tag-list span, [class*="tag-item"]');
                        const tags = Array.from(tagEls).map(el => el.textContent.trim()).filter(t => t);
                        results.push({
                            title: title,
                            company: company,
                            salary: salary,
                            url: href.startsWith('http') ? href : 'https://www.zhipin.com' + href,
                            tags: tags,
                            city: tags[0] || '',
                            experience: tags[1] || '',
                        });
                    });
                    return results;
                }
            """)
            logger.info(f"  提取到 {len(jobs)} 个岗位")
            if len(jobs) == 0:
                await self._diagnose_empty_page()
        except Exception as e:
            logger.error(f"  岗位列表解析失败: {e}")

        return jobs

    async def _diagnose_empty_page(self):
        """诊断为什么提取不到岗位"""
        try:
            info = await self.page.evaluate("""
                () => {
                    const url = location.href;
                    const title = document.title;
                    const allJobLinks = document.querySelectorAll('a[href*="/job_detail/"]');
                    const bodyText = (document.body ? document.body.innerText : '').substring(0, 500);

                    // 检测各种可能的容器
                    const containers = {};
                    const sels = [
                        '.search-job-result', '.job-list-box', '.search-result-list',
                        '[class*="search-result"]', '[class*="job-list"]', '.job-list',
                        '[class*="job-card"]', '[class*="job-item"]'
                    ];
                    sels.forEach(sel => {
                        const el = document.querySelector(sel);
                        containers[sel] = el ? 'found' : 'not-found';
                    });

                    return {
                        url: url,
                        title: title,
                        allJobLinksCount: allJobLinks.length,
                        bodyPreview: bodyText,
                        containers: containers
                    };
                }
            """)
            logger.info(f"  [诊断] URL: {info['url'][:80]}")
            logger.info(f"  [诊断] 标题: {info['title'][:60]}")
            logger.info(f"  [诊断] 页面岗位链接总数: {info['allJobLinksCount']}")
            logger.info(f"  [诊断] 容器检测: {info['containers']}")
            logger.info(f"  [诊断] 页面文本预览: {info['bodyPreview'][:200]}")
        except Exception as e:
            logger.error(f"  诊断失败: {e}")

    async def _has_next_page(self) -> bool:
        """检查是否有下一页（下一页按钮存在且未disabled）"""
        try:
            result = await self.page.evaluate("""
                () => {
                    const selectors = [
                        '.options-pages .next', '.pagination .next',
                        '[class*="pagination"] .next', '.page .next',
                        'a:has-text("下一页")', 'button:has-text("下一页")',
                        'span:has-text("下一页")',
                    ];
                    for (const sel of selectors) {
                        try {
                            const el = document.querySelector(sel);
                            if (el && el.offsetParent !== null) {
                                const cls = el.className || '';
                                if (!cls.includes('disabled') && !cls.includes('disable')) {
                                    return true;
                                }
                            }
                        } catch(e) {}
                    }
                    return false;
                }
            """)
            return bool(result)
        except Exception:
            return False

    async def _click_next_page(self) -> bool:
        """点击'下一页'按钮（而非URL导航），保持筛选状态"""
        try:
            result = await self.page.evaluate("""
                () => {
                    // 优先找不带disabled的下一页
                    const candidates = document.querySelectorAll('a, button, span, div');
                    for (const el of candidates) {
                        const text = el.textContent.trim();
                        const cls = (el.className || '').toString();
                        if ((text === '下一页' || text.includes('下一页')) &&
                            el.offsetParent !== null &&
                            !cls.includes('disabled') && !cls.includes('disable')) {
                            el.click();
                            return 'clicked';
                        }
                    }
                    return 'not-found';
                }
            """)
            logger.info(f"  下一页: {result}")
            return result == 'clicked'
        except Exception:
            return False

    async def search_jobs_by_page(self, keyword: str, city: str, max_pages: int = 3):
        """逐页搜索，每页结果立即yield，方便在搜索结果页上直接点击链接"""
        encoded_city = quote(city)
        encoded_keyword = quote(keyword)
        search_url = BOSS_SEARCH_URL.format(city=encoded_city, keyword=encoded_keyword)

        for page_num in range(1, max_pages + 1):
            page_url = f"{search_url}&page={page_num}"
            logger.info(f"搜索 [{keyword}] @ [{city}] 第{page_num}页")

            try:
                # 第一页先导航到岗位大厅首页建立合法的浏览链，再搜
                if page_num == 1:
                    await self.page.goto(
                        "https://www.zhipin.com/web/geek/job",
                        wait_until="domcontentloaded", timeout=30000
                    )
                    await self.anti.random_sleep(3, 5)

                await self.page.goto(page_url, wait_until="domcontentloaded", timeout=30000,
                                     referer="https://www.zhipin.com/web/geek/job")
                await self.anti.random_sleep(5, 8)

                # 滚动是非关键操作
                try:
                    await self.anti.human_scroll(self.page, 300)
                    await self.anti.random_sleep(2, 3)
                except Exception:
                    pass

                # 检查是否被重定向
                if "web/geek/job" not in self.page.url and "job_detail" not in self.page.url:
                    logger.warning(f"  页面被重定向: {self.page.url[:80]}")
                    break

                jobs = await self._parse_job_list()
                new_jobs = [j for j in jobs if j["url"] not in self.skipped_urls]
                logger.info(f"  第{page_num}页: 共{len(jobs)}个, 新{len(new_jobs)}个")

                yield new_jobs, page_url

                if len(jobs) == 0:
                    break
                if not await self._has_next_page():
                    break

                await self.anti.random_sleep(5, 10)
            except Exception as e:
                logger.error(f"  抓取失败: {e}")
                break

    async def search_all_keywords(self, max_pages_per_keyword: int = 3) -> list[dict]:
        keywords = self.config["job_prefs"]["keywords"]
        cities = self.config["job_prefs"].get("cities", [self.config["job_prefs"].get("city", "北京")])

        all_jobs = []
        for city in cities:
            for keyword in keywords:
                jobs = await self.search_jobs(keyword, city, max_pages=max_pages_per_keyword)
                all_jobs.extend(jobs)
                await self.anti.random_sleep(5, 10)

        seen = set()
        unique_jobs = []
        for job in all_jobs:
            if job["url"] not in seen:
                seen.add(job["url"])
                unique_jobs.append(job)

        logger.info(f"全部搜索完成: {len(keywords)}关键词 × {len(cities)}城市 → 去重后 {len(unique_jobs)} 个岗位")
        return unique_jobs
