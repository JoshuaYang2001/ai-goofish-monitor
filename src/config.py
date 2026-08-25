import os
from dotenv import load_dotenv

# --- Runtime Configuration ---
load_dotenv()

# --- File Paths & Directories ---
STATE_DIR = "state"
IMAGE_SAVE_DIR = "images"
CONFIG_FILE = "config.json"
os.makedirs(IMAGE_SAVE_DIR, exist_ok=True)
os.makedirs(STATE_DIR, exist_ok=True)

# 动态获取状态文件（优先使用 state/ 目录下的账户文件）
STATE_FILE = None  # 运行时通过 get_state_file() 获取


def get_state_file() -> str:
    """
    获取当前使用的状态文件
    API/worker 租户上下文内优先读取租户账号目录；独立旧版 CLI 保持根目录兼容。
    """
    import glob
    from src.infrastructure.config.env_manager import env_manager
    from src.tenancy.context import has_tenant_context
    from src.tenancy.paths import tenant_path

    configured_dir = env_manager.get_value("ACCOUNT_STATE_DIR", STATE_DIR) or STATE_DIR
    configured_dir = configured_dir.strip().strip("\"'") or STATE_DIR
    if os.path.isabs(configured_dir):
        state_dir = configured_dir
    elif has_tenant_context():
        state_dir = tenant_path(configured_dir)
    else:
        state_dir = configured_dir

    state_files = glob.glob(os.path.join(state_dir, "*.json"))
    if state_files:
        return sorted(state_files)[0]

    legacy_file = (
        tenant_path("xianyu_state.json")
        if has_tenant_context()
        else "xianyu_state.json"
    )
    if os.path.exists(legacy_file):
        return legacy_file
    return os.path.join(state_dir, "default.json")

# 任务隔离的临时图片目录前缀
TASK_IMAGE_DIR_PREFIX = "task_images_"

# --- API URL Patterns ---
API_URL_PATTERN = "h5api.m.goofish.com/h5/mtop.taobao.idlemtopsearch.pc.search"
DETAIL_API_URL_PATTERN = "h5api.m.goofish.com/h5/mtop.taobao.idle.pc.detail"

# --- Environment Variables ---
PROXY_URL = os.getenv("PROXY_URL")
NTFY_TOPIC_URL = os.getenv("NTFY_TOPIC_URL")
GOTIFY_URL = os.getenv("GOTIFY_URL")
GOTIFY_TOKEN = os.getenv("GOTIFY_TOKEN")
BARK_URL = os.getenv("BARK_URL")
WX_BOT_URL = os.getenv("WX_BOT_URL")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
WEBHOOK_URL = os.getenv("WEBHOOK_URL")
WEBHOOK_METHOD = os.getenv("WEBHOOK_METHOD", "POST").upper()
WEBHOOK_HEADERS = os.getenv("WEBHOOK_HEADERS")
WEBHOOK_CONTENT_TYPE = os.getenv("WEBHOOK_CONTENT_TYPE", "JSON").upper()
WEBHOOK_QUERY_PARAMETERS = os.getenv("WEBHOOK_QUERY_PARAMETERS")
WEBHOOK_BODY = os.getenv("WEBHOOK_BODY")
PCURL_TO_MOBILE = os.getenv("PCURL_TO_MOBILE", "false").lower() == "true"
RUN_HEADLESS = os.getenv("RUN_HEADLESS", "true").lower() != "false"
LOGIN_IS_EDGE = os.getenv("LOGIN_IS_EDGE", "false").lower() == "true"
RUNNING_IN_DOCKER = os.getenv("RUNNING_IN_DOCKER", "false").lower() == "true"
DEBUG_MODE = os.getenv("DEBUG_MODE", "false").lower() == "true"

# --- Headers ---
IMAGE_DOWNLOAD_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:139.0) Gecko/20100101 Firefox/139.0',
    'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
    'Connection': 'keep-alive',
    'Upgrade-Insecure-Requests': '1',
}
