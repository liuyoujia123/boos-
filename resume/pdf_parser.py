"""PDF简历解析模块 - 提取文本 + LLM结构化"""
from pathlib import Path
from utils.logger import get_logger

logger = get_logger("resume_parser")

STRUCTURED_PROMPT = """请从以下简历文本中提取结构化的关键信息，用于后续的岗位匹配分析。

## 简历原文
{raw_text}

## 输出格式
请提取以下信息，以JSON格式输出：
```json
{{
  "name": "姓名",
  "skills": ["技能1", "技能2", ...],
  "programming_languages": ["语言1", "语言2", ...],
  "frameworks": ["框架1", "框架2", ...],
  "tools": ["工具1", "工具2", ...],
  "work_experience": [
    {{
      "company": "公司名",
      "title": "职位",
      "duration": "起止时间",
      "responsibilities": ["职责1", "职责2"],
      "tech_stack": ["技术1", "技术2"]
    }}
  ],
  "education": [
    {{
      "school": "学校",
      "degree": "学历",
      "major": "专业",
      "graduation_year": "毕业年份"
    }}
  ],
  "years_of_experience": 5,
  "summary": "一句话总结候选人核心优势",
  "job_preferences": {{
    "desired_role": "期望岗位",
    "desired_city": "期望城市",
    "desired_salary": "期望薪资"
  }}
}}
```

请客观提取，只输出JSON，不要添加任何解释。
"""


class ResumeParser:
    """PDF简历解析器"""

    def __init__(self, pdf_path: str, llm_client=None):
        self.pdf_path = Path(pdf_path)
        self.llm_client = llm_client
        self._structured_cache = None

    def extract_raw_text(self) -> str:
        """使用pdfplumber提取PDF中的原始文本"""
        if not self.pdf_path.exists():
            raise FileNotFoundError(f"简历文件不存在: {self.pdf_path}")

        try:
            import pdfplumber
            text_parts = []
            with pdfplumber.open(str(self.pdf_path)) as pdf:
                for page in pdf.pages:
                    text = page.extract_text()
                    if text:
                        text_parts.append(text)
            raw_text = "\n".join(text_parts)
            logger.info(f"从PDF提取到 {len(raw_text)} 个字符")
            return raw_text.strip()
        except ImportError:
            logger.error("pdfplumber未安装，请运行: pip install pdfplumber")
            raise
        except Exception as e:
            logger.error(f"PDF解析失败: {e}")
            raise

    def get_structured_info(self) -> dict:
        """获取结构化的简历信息（优先使用缓存）"""
        if self._structured_cache:
            return self._structured_cache

        raw_text = self.extract_raw_text()
        if not raw_text:
            logger.warning("PDF简历为空或无法解析")
            return self._empty_info()

        if self.llm_client:
            self._structured_cache = self._llm_parse(raw_text)
        else:
            logger.warning("未提供LLM客户端，使用原始文本作为简历信息")
            self._structured_cache = {"raw_text": raw_text, "skills": [], "summary": raw_text[:500]}

        return self._structured_cache

    def _llm_parse(self, raw_text: str) -> dict:
        """使用LLM提取结构化信息"""
        import json
        prompt = STRUCTURED_PROMPT.format(raw_text=raw_text[:6000])
        messages = [
            {"role": "system", "content": "你是一位专业的简历解析专家，请严格按照JSON格式输出。"},
            {"role": "user", "content": prompt},
        ]
        try:
            result = self.llm_client.chat_json(messages)
            logger.info(f"简历结构化完成，提取到 {len(result.get('skills', []))} 个技能")
            return result
        except (json.JSONDecodeError, Exception) as e:
            logger.error(f"LLM结构化简历失败: {e}")
            return {"raw_text": raw_text, "skills": [], "summary": raw_text[:500], "error": str(e)}

    def get_match_text(self) -> str:
        """获取用于匹配分析的简历文本"""
        info = self.get_structured_info()

        parts = []
        if info.get("summary"):
            parts.append(f"候选人概况: {info['summary']}")
        if info.get("years_of_experience"):
            parts.append(f"工作年限: {info['years_of_experience']}年")
        if info.get("skills"):
            parts.append(f"技能: {', '.join(info['skills'])}")
        if info.get("programming_languages"):
            parts.append(f"编程语言: {', '.join(info['programming_languages'])}")
        if info.get("frameworks"):
            parts.append(f"框架: {', '.join(info['frameworks'])}")
        if info.get("tools"):
            parts.append(f"工具: {', '.join(info['tools'])}")

        if info.get("work_experience"):
            parts.append("工作经历:")
            for exp in info["work_experience"]:
                parts.append(
                    f"  - {exp.get('company', '')} | {exp.get('title', '')} | "
                    f"{exp.get('duration', '')} | {', '.join(exp.get('tech_stack', []))}"
                )

        if info.get("education"):
            parts.append("教育背景:")
            for edu in info["education"]:
                parts.append(
                    f"  - {edu.get('school', '')} | {edu.get('degree', '')} | "
                    f"{edu.get('major', '')} | {edu.get('graduation_year', '')}"
                )

        return "\n".join(parts) if parts else info.get("raw_text", "")

    def _empty_info(self) -> dict:
        return {"skills": [], "summary": "", "raw_text": ""}
