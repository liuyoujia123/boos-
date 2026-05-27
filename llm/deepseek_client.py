"""DeepSeek API客户端 - 兼容OpenAI SDK"""
import json
from openai import OpenAI
from utils.logger import get_logger

logger = get_logger("deepseek")


class DeepSeekClient:
    """封装DeepSeek API调用"""

    def __init__(self, api_key: str, api_base: str = "https://api.deepseek.com", extra_body: dict | None = None):
        self.client = OpenAI(api_key=api_key, base_url=api_base)
        self.extra_body = extra_body or {}

    def chat(self, messages: list[dict], model: str = "deepseek-chat", temperature: float = 0.3) -> str:
        """发送对话请求，返回文本响应"""
        try:
            kwargs = {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": 4096,
            }
            if self.extra_body:
                kwargs["extra_body"] = self.extra_body
            response = self.client.chat.completions.create(**kwargs)
            content = response.choices[0].message.content
            logger.debug(f"DeepSeek响应长度: {len(content)} 字符")
            return content
        except Exception as e:
            logger.error(f"DeepSeek API调用失败: {e}")
            raise

    def chat_json(self, messages: list[dict], model: str = "deepseek-chat") -> dict:
        """发送对话请求，返回解析后的JSON对象"""
        text = self.chat(messages, model, temperature=0.1)
        # 尝试从可能包含 markdown code block 的响应中提取JSON
        text = text.strip()
        if text.startswith("```"):
            # 移除markdown代码块标记
            lines = text.split("\n")
            # 去掉第一行 (```json 或 ```)
            if lines[0].startswith("```"):
                lines = lines[1:]
            # 去掉最后一行 (```)
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines)
        return json.loads(text)
