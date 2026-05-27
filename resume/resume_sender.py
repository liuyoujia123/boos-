"""自动发送简历给HR模块"""
import asyncio
from datetime import datetime
from playwright.async_api import Page
from utils.logger import get_logger
from utils.anti_detect import AntiDetect
from storage.db import Database
from storage.models import ChatStatus

logger = get_logger("resume_sender")

# HR要求简历的关键词
HR_RESUME_KEYWORDS = [
    "简历", "发我", "发一下", "发送", "给一份",
    "发来", "看看简历", "发简历", "发份简历",
    "发您的简历", "能给份简历吗", "简历发",
]


class ResumeSender:
    """监控HR消息并在合适时自动发送简历PDF"""

    def __init__(self, page: Page, anti: AntiDetect, db: Database, resume_pdf_path: str):
        self.page = page
        self.anti = anti
        self.db = db
        self.resume_pdf_path = resume_pdf_path

    async def monitor_and_reply(self, check_interval: int = 60, max_rounds: int | None = None):
        """
        持续监控HR消息，检测到要求简历时自动发送

        Args:
            check_interval: 检查间隔（秒）
            max_rounds: 最大检查轮次，None表示无限循环
        """
        logger.info("开始监控HR消息...")
        rounds = 0

        try:
            while max_rounds is None or rounds < max_rounds:
                rounds += 1
                await self._check_all_chats()
                await asyncio.sleep(check_interval)
        except asyncio.CancelledError:
            logger.info("HR消息监控已停止")
        except Exception as e:
            logger.error(f"HR消息监控异常: {e}")

    async def check_once(self) -> int:
        """单次检查所有活跃聊天，返回发送简历数量"""
        return await self._check_all_chats()

    async def _check_all_chats(self) -> int:
        """检查所有活跃聊天"""
        active_chats = self.db.get_active_chats()
        sent_count = 0

        for chat in active_chats:
            try:
                job_id = chat["job_id"]
                if chat["status"] == ChatStatus.RESUME_SENT:
                    continue

                if await self._check_single_chat(job_id):
                    sent_count += 1
            except Exception as e:
                logger.error(f"检查聊天失败 [job:{chat.get('job_id', 'unknown')}]: {e}")

        return sent_count

    async def _check_single_chat(self, job_id: str) -> bool:
        """检查单个聊天对话"""
        # 导航到聊天页面
        chat_url = "https://www.zhipin.com/web/geek/chat"
        await self.page.goto(chat_url, wait_until="domcontentloaded", timeout=30000)
        await self.anti.random_sleep(2, 4)

        # 查找HR的消息
        try:
            hr_messages = self.page.locator('[class*="chat-message"], [class*="message-text"], .msg-text')
            count = await hr_messages.count()

            latest_msg = ""
            for i in range(count):
                # 从后往前找HR的消息
                idx = count - 1 - i
                msg_el = hr_messages.nth(idx)
                text = (await msg_el.text_content() or "").strip().lower()
                # 检查是否包含简历关键词
                if any(kw in text for kw in HR_RESUME_KEYWORDS):
                    latest_msg = text
                    break

            if latest_msg:
                logger.info(f"检测到HR要求简历: {latest_msg[:100]}")
                await self._send_resume()
                # 更新聊天状态
                self.db.save_chat_session({
                    "job_id": job_id,
                    "last_message": latest_msg,
                    "last_message_from": "hr",
                    "status": ChatStatus.RESUME_SENT,
                    "updated_at": datetime.now().isoformat(),
                })
                return True
        except Exception as e:
            logger.debug(f"检查聊天消息失败: {e}")

        return False

    async def _send_resume(self):
        """执行发送简历文件的操作"""
        await self.anti.random_sleep(2, 5)

        try:
            # 查找文件上传按钮
            upload_selectors = [
                'input[type="file"]',
                '[class*="upload"]',
                '[class*="file-upload"]',
                '[class*="attach"]',
                'text=发送文件',
                'text=上传',
                '.icon-file',
                '[title*="文件"]',
            ]

            file_input = None
            for sel in upload_selectors:
                try:
                    el = self.page.locator(sel).first
                    if await el.count() > 0:
                        file_input = el
                        break
                except Exception:
                    continue

            if file_input:
                await file_input.set_input_files(self.resume_pdf_path)
                logger.info(f"已选择简历文件: {self.resume_pdf_path}")
                await self.anti.random_sleep(1, 3)

                # 点击发送
                send_btn = self.page.locator('text=发送, button:has-text("发送")').first
                if await send_btn.count() > 0:
                    await self.anti.human_click(self.page, 'text=发送')
                    logger.info("简历已发送给HR!")
            else:
                # 尝试直接发送消息告知已有简历
                logger.warning("未找到文件上传按钮，尝试发送文字消息")
                input_el = self.page.locator('textarea, [contenteditable="true"]').first
                if await input_el.count() > 0:
                    await input_el.fill("您好，这是我的简历，请您查收～")
                    await self.anti.human_delay(0.5)
                    send_btn = self.page.locator('text=发送, button:has-text("发送")').first
                    if await send_btn.count() > 0:
                        await self.anti.human_click(self.page, 'text=发送')
                        logger.info("文字消息已发送")

        except Exception as e:
            logger.error(f"发送简历失败: {e}")
