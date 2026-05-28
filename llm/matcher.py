"""岗位匹配度分析模块"""
import asyncio
import json
from llm.deepseek_client import DeepSeekClient
from utils.logger import get_logger

logger = get_logger("matcher")

MATCH_PROMPT = """你是一位专业的招聘顾问和职业规划师。请根据以下信息，分析求职者与岗位的匹配程度。

## 求职者简历信息
{resume_info}

## 求职者硬性约束（以下为不可妥协的硬性要求，违反任意一条必须给出"skip"建议）
- 岗位类型必须为实习，不接受全职或兼职
- 日薪不低于{min_salary}元/天，不高于{max_salary}元/天
- 岗位不得要求必须是仅限27届毕业生的、出现暑期实习、转正实习则直接给0分
- 实习时长要求须在求职者可接受范围内：{intern_duration}
- 碰到字节跳动和华为直接给0分，但是可以考虑飞书、抖音
- 出现java、C++岗位时直接给0分

## 岗位要求
- 岗位名称: {job_title}
- 公司: {company}
- 薪资: {salary}
- 工作地点: {city}
- 岗位描述:
{job_description}

## 分析要求
请从以下维度进行匹配分析：
1. **硬性约束检查（一票否决）**：岗位是否为实习岗、薪资是否达标、是否要求27届、实习时长是否在可接受范围。违反任意一条则 match_score 必须 < 50 且 recommendation 必须为 "skip"。
2. 技能匹配度：求职者的技能栈与岗位要求的技术能力匹配程度
3. 经验匹配度：项目经验、学习能力与岗位要求的匹配程度
4. 学历匹配度：教育背景是否符合要求
5. 综合匹配度：综合所有因素的整体匹配评分

## 输出格式
请严格按照以下JSON格式输出，不要包含任何其他内容：
```json
{{
  "match_score": 75,
  "skill_match": {{
    "score": 80,
    "matched": ["Python", "Django"],
    "missing": ["Kubernetes"]
  }},
  "experience_match": {{
    "score": 70,
    "analysis": "3年后端经验，岗位要求3-5年，基本匹配"
  }},
  "education_match": {{
    "score": 80,
    "analysis": "本科学历符合要求"
  }},
  "overall_assessment": "整体匹配度较高，技能栈高度重合，主要差距在容器化部署经验，但可以通过学习快速弥补",
  "recommendation": "apply",
  "recommendation_reason": "核心技能匹配度高，且薪资范围符合预期"
}}
```

注意：
- match_score 为0-100的综合匹配分
- recommendation 必须是 "apply"（建议投递）、"consider"（可以考虑）、"skip"（建议跳过）之一
- 硬性约束检查是第一优先级，违反即"skip"
- 请客观分析，不要过于乐观或悲观
- 只输出JSON，不要有其他解释文字
"""


class JobMatcher:
    """岗位匹配分析器"""

    def __init__(self, client: DeepSeekClient, model: str = "deepseek-chat"):
        self.client = client
        self.model = model

    async def evaluate(
        self,
        resume_info: str,
        job_title: str,
        company: str,
        salary: str,
        city: str,
        job_description: str,
        job_type: str = "全职",
        intern_duration: str = "",
        min_salary: int = 0,
        max_salary: int = 9999,
    ) -> dict:
        """
        评估岗位匹配度
        """
        prompt = MATCH_PROMPT.format(
            resume_info=resume_info,
            job_title=job_title,
            company=company,
            salary=salary,
            city=city,
            job_description=job_description[:4000],
            job_type=job_type,
            intern_duration=intern_duration or "无要求",
            min_salary=min_salary,
            max_salary=max_salary,
        )

        messages = [
            {"role": "system", "content": "你是一位资深的招聘顾问，擅长分析岗位匹配度。你必须优先检查硬性约束（实习岗、薪资达标、非27届、实习时长），违反任意一条则必须输出 recommendation='skip' 且 match_score<50。请严格按照JSON格式输出分析结果。"},
            {"role": "user", "content": prompt},
        ]

        try:
            result = await asyncio.to_thread(self.client.chat_json, messages, self.model)
            logger.info(f"岗位 [{job_title}@{company}] 匹配度: {result.get('match_score', 0)}分, 建议: {result.get('recommendation', 'unknown')}")
            return result
        except json.JSONDecodeError as e:
            logger.error(f"DeepSeek返回JSON解析失败: {e}")
            return self._fallback_result()
        except Exception as e:
            logger.error(f"匹配分析失败: {e}")
            return self._fallback_result()

    def _fallback_result(self) -> dict:
        """当LLM调用失败时的兜底结果"""
        return {
            "match_score": 50,
            "skill_match": {"score": 50, "matched": [], "missing": []},
            "experience_match": {"score": 50, "analysis": "分析失败，使用默认值"},
            "education_match": {"score": 50, "analysis": "分析失败，使用默认值"},
            "overall_assessment": "LLM分析失败，建议人工审核",
            "recommendation": "consider",
            "recommendation_reason": "自动分析失败，默认标记为待考虑",
        }

    def should_apply(self, result: dict, threshold: int = 70) -> bool:
        """根据匹配分析结果判断是否应该投递"""
        recommendation = result.get("recommendation", "skip")
        score = result.get("match_score", 0)

        if recommendation == "apply":
            return True
        if recommendation == "skip":
            return False
        # recommendation == "consider": 达到阈值则投递
        return score >= threshold
