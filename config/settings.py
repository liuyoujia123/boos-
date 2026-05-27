"""全局配置加载模块"""
import os
import yaml
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).parent.parent


def load_config() -> dict:
    config_path = BASE_DIR / "config" / "user_profile.yaml"
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def get_deepseek_api_key(config: dict) -> str:
    return config["matching"].get("api_key") or os.getenv("DEEPSEEK_API_KEY", "")


def get_deepseek_api_base(config: dict) -> str:
    return config["matching"].get("api_base") or os.getenv("DEEPSEEK_API_BASE", "https://api.deepseek.com")


def get_db_path() -> str:
    return str(BASE_DIR / "storage" / "boss_agent.db")


def get_resume_pdf_path(config: dict | None = None) -> str:
    path = BASE_DIR / "resume.pdf"
    return str(path)
