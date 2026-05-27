"""数据模型定义"""
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class JobStatus(str, Enum):
    VIEWED = "viewed"           # 已查看未决定
    MATCHED = "matched"         # LLM分析完毕
    APPLIED = "applied"         # 已投递
    SKIPPED = "skipped"         # 匹配度低，跳过
    FAILED = "failed"           # 投递失败


class ChatStatus(str, Enum):
    WAITING = "waiting"         # 等待HR回复
    HR_REPLIED = "hr_replied"   # HR已回复
    RESUME_SENT = "resume_sent" # 已发送简历
    CLOSED = "closed"           # 对话结束


@dataclass
class Job:
    """岗位数据模型"""
    url: str
    title: str
    company: str
    salary: str = ""
    city: str = ""
    experience: str = ""
    tags: str = ""              # JSON数组字符串
    jd_text: str = ""           # 岗位描述全文
    match_score: int = 0
    match_reason: str = ""
    status: JobStatus = JobStatus.VIEWED
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())

    @property
    def job_id(self) -> str:
        """用URL的hash做唯一标识"""
        import hashlib
        return hashlib.md5(self.url.encode()).hexdigest()[:16]


@dataclass
class Application:
    """投递记录"""
    job_id: str
    job_title: str
    company: str
    applied_at: str = field(default_factory=lambda: datetime.now().isoformat())
    status: str = "applied"
    greeting_sent: str = ""
    hr_reply: str = ""
    hr_reply_at: str = ""


@dataclass
class ChatSession:
    """聊天会话跟踪"""
    job_id: str
    hr_name: str = ""
    last_message: str = ""
    last_message_from: str = ""  # "me" or "hr"
    status: ChatStatus = ChatStatus.WAITING
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())
