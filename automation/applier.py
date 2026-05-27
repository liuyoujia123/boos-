"""投递执行模块"""
import asyncio
import random
import hashlib
from datetime import datetime
from playwright.async_api import Page
from utils.logger import get_logger
from utils.anti_detect import AntiDetect
from storage.db import Database
from storage.models import JobStatus

logger = get_logger("applier")


class JobApplier:
    """执行岗位投递操作"""

    def __init__(self, page: Page, anti: AntiDetect, db: Database, config: dict):
        self.page = page
        self.anti = anti
        self.db = db
        self.config = config

    async def apply(self, job_detail: dict, match_result: dict, page: Page = None) -> bool:
        target_page = page or self.page
        job_id = hashlib.md5(job_detail["url"].encode()).hexdigest()[:16]

        if self.db.job_exists(job_id) and self.db.get_job(job_id)["status"] == JobStatus.APPLIED:
            logger.info(f"岗位已投递过，跳过: {job_detail['title']} @ {job_detail['company']}")
            return False

        if not self.anti.can_apply():
            logger.warning(
                f"达到投递频率上限 (小时:{self.anti.hourly_count}/{self.anti.max_per_hour}, "
                f"日:{self.anti.daily_count}/{self.anti.max_per_day})，暂停投递"
            )
            return False

        if "job_detail" not in target_page.url:
            logger.warning(f"不在岗位详情页，无法投递: {target_page.url[:80]}")
            return False

        self._save_job_record(job_id, job_detail, match_result)

        try:
            success = await self._do_apply(target_page)
            if not success:
                self.db.update_job_status(job_id, JobStatus.FAILED)
                return False

            self.anti.record_apply()
            self._record_application(job_id, job_detail)
            logger.info(f"投递成功: {job_detail['title'][:30]} @ {job_detail['company'][:20]} "
                        f"(今日第{self.anti.daily_count}次)")
            return True

        except Exception as e:
            logger.error(f"投递失败: {e}")
            self.db.update_job_status(job_id, JobStatus.FAILED)
            return False

    async def _do_apply(self, page: Page) -> bool:
        """点击'立即沟通' → 处理弹窗 → 验证沟通"""

        btn_text = await self._click_apply_button(page)
        if not btn_text:
            return False

        # 等弹窗渲染
        await self.anti.random_sleep(3, 5)

        # 检查是否开了新页面
        new_pages = page.context.pages
        if len(new_pages) > 1:
            logger.info(f"  点击后页面数: {len(new_pages)}")
            for i, p in enumerate(new_pages):
                logger.info(f"    [{i}] {p.url[:100]}")

        # 处理弹窗：先选简历选项，再点确认
        await self._select_dialog_defaults(page)
        await self.anti.random_sleep(0.5, 1)
        await self._handle_confirm(page)
        await self.anti.random_sleep(2, 3)

        # 检查是否有新聊天页
        chat_page = None
        for p in page.context.pages:
            if p != page and ('chat' in p.url or 'im' in p.url):
                chat_page = p
                break

        # 验证沟通
        target = chat_page or page
        result = await self._verify_communication(target)
        if result:
            logger.info(f"沟通验证通过: {result}")
            if chat_page:
                try:
                    await chat_page.close()
                except Exception:
                    pass
            return True

        # 尝试补发招呼语
        if chat_page:
            logger.info("聊天页存在但未检测到消息，尝试补发...")
            sent = await self._send_greeting_fallback(chat_page)
            if sent:
                await self.anti.random_sleep(2, 3)
                result = await self._verify_communication(chat_page)
                if result:
                    logger.info(f"补发后验证通过")
                    try:
                        await chat_page.close()
                    except Exception:
                        pass
                    return True
            try:
                await chat_page.close()
            except Exception:
                pass

        logger.error("沟通验证失败")
        return False

    async def _send_greeting_fallback(self, page: Page) -> bool:
        """尝试在聊天输入框中补发招呼语（BOSS直聘自动招呼语可能失败）"""
        try:
            chat_input = page.locator('textarea:visible, [contenteditable="true"]:visible').first
            if await chat_input.count() == 0:
                return False

            greeting = "您好，我对该岗位很感兴趣，我的技能和经验与岗位要求较为匹配，期待您的回复。"
            if self.greetings:
                import random as _random
                greeting = _random.choice(self.greetings)

            await chat_input.click()
            await asyncio.sleep(0.5)
            await chat_input.fill(greeting)
            await asyncio.sleep(1)

            send_btn = page.locator('button:has-text("发送"), [class*="send-btn"]').first
            if await send_btn.count() > 0 and await send_btn.is_visible():
                await send_btn.click()
            else:
                await chat_input.press("Enter")

            await asyncio.sleep(2)
            logger.info(f"已补发招呼语: {greeting[:30]}...")
            return True
        except Exception as e:
            logger.error(f"补发招呼语失败: {e}")
            return False

    async def _verify_communication(self, page: Page) -> str | None:
        """检查BOSS直聘是否真的发起了沟通"""
        try:
            result = await page.evaluate("""
                () => {
                    // 1. 按钮是否变成了"继续沟通"或"已沟通"
                    const allEls = document.querySelectorAll('a, button, span, div');
                    for (const el of allEls) {
                        const text = el.textContent.trim();
                        if (text === '继续沟通' || text === '已沟通' || text === '发消息') {
                            return 'button-changed-' + text;
                        }
                    }
                    // 2. 是否有聊天侧边栏出现
                    const chatSels = ['[class*="chat-panel"]', '[class*="chat-sidebar"]',
                                      '[class*="dialog-panel"]', '[class*="im-panel"]',
                                      '[class*="chat-window"]', '[class*="message-panel"]'];
                    for (const sel of chatSels) {
                        const el = document.querySelector(sel);
                        if (el && el.offsetParent !== null) return 'chat-panel-found';
                    }
                    // 3. URL是否变成了chat
                    if (location.href.includes('/chat/')) return 'url-chat';
                    // 4. 是否有"沟通已发起"或类似的系统消息
                    for (const el of allEls) {
                        const text = el.textContent.trim();
                        if (text.includes('已发送') || text.includes('沟通已发起') || text.includes('期待您的回复')) {
                            return 'system-message-found';
                        }
                    }
                    return null;
                }
            """)
            return result
        except Exception as e:
            logger.error(f"验证沟通状态异常: {e}")
            return None

    async def _click_apply_button(self, page: Page) -> str | None:
        """点击沟通按钮 — 多种策略依次尝试"""
        try:
            await page.bring_to_front()
        except Exception:
            pass
        await asyncio.sleep(0.5)

        for text in ['立即沟通', '立即投递', '投递简历']:
            # 精确匹配可见按钮
            btn = page.get_by_text(text, exact=True).first
            if await btn.count() == 0 or not await btn.is_visible():
                btn = page.locator(f':text-is("{text}")').first
            if await btn.count() == 0 or not await btn.is_visible():
                btn = page.get_by_text(text).first
            if await btn.count() == 0 or not await btn.is_visible():
                continue  # 这个text没找到，试下一个

            # 诊断按钮状态
            tag = await btn.evaluate("el => el.tagName")
            cls = await btn.evaluate("el => (el.className || '').toString().substring(0, 50)")
            logger.info(f"  按钮[{text}] <{tag}.{cls}>")

            # 尝试滚入视口（短超时，失败不阻塞）
            try:
                await btn.scroll_into_view_if_needed(timeout=3000)
            except Exception:
                logger.info(f"  scroll_into_view超时，直接用JS scrollIntoView")
                await page.evaluate("el => el.scrollIntoView({block: 'center'})", await btn.element_handle())
            await asyncio.sleep(0.3)

            box = await btn.bounding_box()
            logger.info(f"  box={box}")

            # 策略1: force click（短超时，不等待actionability）
            try:
                await btn.click(force=True, timeout=5000)
                logger.info(f"点击按钮(force): {text}")
                return text
            except Exception as e:
                logger.info(f"  force click失败: {e}")

            # 策略2: JS click（绕过所有Playwright检查）
            try:
                await btn.evaluate("el => el.click()")
                logger.info(f"点击按钮(JS): {text}")
                return text
            except Exception as e:
                logger.info(f"  JS click失败: {e}")

            # 策略3: 鼠标移动+点击（需要box）
            if not box:
                logger.info(f"  无法获取按钮位置，跳过鼠标点击")
                continue
            try:
                target_x = box["x"] + box["width"] * random.uniform(0.3, 0.7)
                target_y = box["y"] + box["height"] * random.uniform(0.3, 0.7)
                start_x = random.uniform(100, 700)
                start_y = random.uniform(100, 500)
                steps = random.randint(10, 25)
                for i in range(steps + 1):
                    t = i / steps
                    cx = random.uniform(min(start_x, target_x), max(start_x, target_x))
                    cy = random.uniform(min(start_y, target_y), max(start_y, target_y))
                    cur_x = (1 - t) ** 2 * start_x + 2 * (1 - t) * t * cx + t ** 2 * target_x
                    cur_y = (1 - t) ** 2 * start_y + 2 * (1 - t) * t * cy + t ** 2 * target_y
                    await page.mouse.move(cur_x, cur_y)
                    await asyncio.sleep(random.uniform(0.003, 0.01))
                await page.mouse.click(target_x, target_y)
                logger.info(f"点击按钮(鼠标): {text}")
                return text
            except Exception as e:
                logger.info(f"  鼠标点击失败: {e}")

        logger.error("未找到可点击的投递/沟通按钮")
        return None

    async def _select_dialog_defaults(self, page: Page):
        """在弹窗中选择默认选项（如选择在线简历）"""
        try:
            selected = await page.evaluate("""
                () => {
                    // 找弹窗/对话框内的可选项
                    const dialogSels = ['[class*="dialog"]', '[class*="modal"]', '[class*="popup"]', '[class*="popover"]', '[role="dialog"]'];
                    let dialog = null;
                    for (const sel of dialogSels) {
                        const el = document.querySelector(sel);
                        if (el && el.offsetParent !== null) {
                            dialog = el;
                            break;
                        }
                    }
                    const scope = dialog || document;

                    // 1. 如果弹窗里有radio/checkbox，优先选"在线简历"或第一个选项
                    const radioLabels = scope.querySelectorAll('label, [class*="radio"], [class*="checkbox"], [class*="option"]');
                    for (const label of radioLabels) {
                        const text = label.textContent.trim();
                        if (text.includes('在线简历') || text.includes('默认')) {
                            // 找label关联的radio/checkbox并选中
                            const input = label.querySelector('input[type="radio"], input[type="checkbox"]');
                            if (input) { input.click(); return 'selected-online-resume'; }
                            label.click();
                            return 'clicked-online-resume-label';
                        }
                    }
                    // 2. 没找到"在线简历"，选弹窗中第一个radio（通常是默认项）
                    const firstRadio = scope.querySelector('input[type="radio"]:not(:checked)');
                    if (firstRadio) {
                        firstRadio.click();
                        return 'selected-first-radio';
                    }
                    return 'no-options-found';
                }
            """)
            logger.info(f"  对话框选项处理: {selected}")
        except Exception as e:
            logger.info(f"  对话框选项处理异常: {e}")

    async def _handle_confirm(self, page: Page) -> bool:
        """处理弹窗确认 — 先诊断弹窗内容再操作"""
        # 先诊断页面上出现了什么弹窗
        try:
            dialogs = await page.evaluate("""
                () => {
                    const results = [];
                    // 找各种弹窗/对话框容器
                    const sels = [
                        '[class*="dialog"]', '[class*="modal"]', '[class*="popup"]',
                        '[class*="popover"]', '[class*="toast"]', '[class*="notice"]',
                        '[class*="confirm"]', '[class*="guide"]', '[role="dialog"]',
                    ];
                    for (const sel of sels) {
                        const els = document.querySelectorAll(sel);
                        els.forEach(el => {
                            if (el.offsetParent !== null) {
                                const text = el.textContent.trim().substring(0, 200);
                                if (text.length > 5) {
                                    results.push({
                                        class: (el.className || '').toString().substring(0, 60),
                                        text: text,
                                    });
                                }
                            }
                        });
                    }
                    return results;
                }
            """)
            if dialogs:
                for d in dialogs[:3]:
                    logger.info(f"  弹窗内容: [{d['class'][:40]}] {d['text'][:120]}")
            else:
                logger.info("  未检测到弹窗")
        except Exception:
            pass

        # 按优先级尝试点击确认按钮
        for text in ['好的', '我知道了', '确定', '确认', '发送', '立即发送']:
            try:
                el = page.get_by_text(text, exact=True).first
                if await el.count() == 0:
                    el = page.get_by_text(text).first
                if await el.count() > 0 and await el.is_visible(timeout=2000):
                    await el.click()
                    logger.info(f"确认弹窗: {text}")
                    await self.anti.random_sleep(1, 2)
                    return True
            except Exception:
                continue
        return False

    def _save_job_record(self, job_id: str, job_detail: dict, match_result: dict):
        import json
        job_dict = {
            "id": job_id,
            "url": job_detail["url"],
            "title": job_detail.get("title", ""),
            "company": job_detail.get("company", ""),
            "salary": job_detail.get("salary", ""),
            "city": job_detail.get("city", ""),
            "experience": job_detail.get("experience", ""),
            "tags": json.dumps(job_detail.get("tags", []), ensure_ascii=False),
            "jd_text": job_detail.get("jd_text", ""),
            "match_score": match_result.get("match_score", 0),
            "match_reason": match_result.get("overall_assessment", ""),
            "status": JobStatus.MATCHED,
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
        }
        self.db.save_job(job_dict)

    def _record_application(self, job_id: str, job_detail: dict):
        self.db.update_job_status(job_id, JobStatus.APPLIED)
        app_dict = {
            "job_id": job_id,
            "job_title": job_detail.get("title", ""),
            "company": job_detail.get("company", ""),
            "applied_at": datetime.now().isoformat(),
            "status": "applied",
        }
        self.db.save_application(app_dict)
