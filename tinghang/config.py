"""配置读取：环境变量优先，其次是项目根目录的 .env 文件。"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> dict[str, str]:
    values: dict[str, str] = {}
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        return values
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


_DOTENV = _load_dotenv()


def get(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name) or _DOTENV.get(name) or default


def require(name: str) -> str:
    value = get(name)
    if not value:
        raise SystemExit(
            f"缺少配置项 {name}。请在环境变量或 {PROJECT_ROOT / '.env'} 中设置，"
            "可参考 .env.example。"
        )
    return value


def state_dir() -> Path:
    path = Path(get("TINGHANG_STATE_DIR", str(PROJECT_ROOT / ".state")))
    path.mkdir(parents=True, exist_ok=True)
    return path


def bills_dir() -> Path:
    default = Path.home() / "Documents" / "听行账单"
    path = Path(get("TINGHANG_BILLS_DIR", str(default)))
    path.mkdir(parents=True, exist_ok=True)
    return path


def downloads_dir() -> Path:
    path = Path(get("TINGHANG_DOWNLOADS_DIR", str(Path.home() / "Downloads")))
    path.mkdir(parents=True, exist_ok=True)
    return path


def backups_dir() -> Path:
    path = state_dir() / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def documents_dir() -> Path:
    default = Path.home() / "Documents" / "听行文档"
    path = Path(get("TINGHANG_DOCUMENTS_DIR", str(default)))
    path.mkdir(parents=True, exist_ok=True)
    return path


def roots() -> dict[str, Path]:
    """契约中可以引用的位置。验证器只在这些位置之内查找文件。"""
    return {
        "bills": bills_dir(),
        "downloads": downloads_dir(),
        "documents": documents_dir(),
    }


def evidence_dir() -> Path:
    path = state_dir() / "evidence"
    path.mkdir(parents=True, exist_ok=True)
    return path


CLOUD_HOST = get("TINGHANG_CLOUD_HOST", "127.0.0.1")
CLOUD_PORT = int(get("TINGHANG_CLOUD_PORT", "8710"))
CLOUD_URL = get("TINGHANG_CLOUD_URL", f"http://127.0.0.1:{CLOUD_PORT}")
MOCK_BILLS_PORT = int(get("TINGHANG_MOCK_BILLS_PORT", "8765"))
MOCK_BILLS_URL = get("TINGHANG_MOCK_BILLS_URL", f"http://127.0.0.1:{MOCK_BILLS_PORT}")
DEVICE_ID = get("TINGHANG_DEVICE_ID", "pc-1")

# 模拟账单网站的演示账号。只存在于本项目的模拟网站中，不是任何真实服务的凭据。
MOCK_USER = get("TINGHANG_MOCK_USER", "demo")
MOCK_PASSWORD = get("TINGHANG_MOCK_PASSWORD", "tinghang-demo")

# 模拟账单网站的慢速模式：每个账单页面延迟的秒数，用来模拟响应慢的真实网站。
MOCK_BILL_DELAY = float(get("TINGHANG_MOCK_BILL_DELAY", "0") or "0")

# 模拟网页邮箱。审计密钥只用于验证器读取"已发送"记录，同样只存在于模拟环境中。
MOCK_MAIL_PORT = int(get("TINGHANG_MOCK_MAIL_PORT", "8766"))
MOCK_MAIL_URL = get("TINGHANG_MOCK_MAIL_URL", f"http://127.0.0.1:{MOCK_MAIL_PORT}")
MOCK_AUDIT_KEY = get("TINGHANG_MOCK_AUDIT_KEY", "tinghang-audit")
MOCK_MAIL_AUDIT_KEY = MOCK_AUDIT_KEY

# 模拟活动报名网站。
MOCK_FORMS_PORT = int(get("TINGHANG_MOCK_FORMS_PORT", "8767"))
MOCK_FORMS_URL = get("TINGHANG_MOCK_FORMS_URL", f"http://127.0.0.1:{MOCK_FORMS_PORT}")


def services() -> dict[str, str]:
    """验证器核对外部状态时使用的只读访问信息。"""
    return {
        "mail_url": MOCK_MAIL_URL,
        "mail_audit_key": MOCK_AUDIT_KEY,
        "forms_url": MOCK_FORMS_URL,
        "forms_audit_key": MOCK_AUDIT_KEY,
    }


# 浏览器：使用本机已安装的 Chrome 或 Edge。演示时显示窗口，测试时可设为无头。
BROWSER_CHANNEL = get("TINGHANG_BROWSER_CHANNEL", "chrome")
BROWSER_HEADLESS = (get("TINGHANG_BROWSER_HEADLESS", "0") or "0") == "1"
