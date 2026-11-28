"""\n配置管理\n统一从项目根目录的 .env 文件加载配置\n"""

import os
import re
from dotenv import load_dotenv

# 加载项目根目录的 .env 文件
# 路径: MiroFish/.env (相对于 backend/app/config.py)
project_root_env = os.path.join(os.path.dirname(__file__), '../../.env')

if os.path.exists(project_root_env):
    load_dotenv(project_root_env, override=True)
else:
    # 如果根目录没有 .env，尝试加载环境变量（用于生产环境）
    load_dotenv(override=True)


def _env_number(name, default, cast, minimum, maximum=None):
    """Read a number from the environment; fall back to the default on junk or out-of-range values."""
    try:
        value = cast(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default
    if value != value or value < minimum or (maximum is not None and value > maximum):
        return default
    return value


def _env_platforms(name, default):
    """Read a comma-separated platform list (reddit, twitter); fall back to the default on junk."""
    raw = os.environ.get(name)
    if raw is None:
        return list(default)
    seen = []
    for item in raw.split(','):
        item = item.strip().lower()
        if not item:
            continue
        if item not in ('reddit', 'twitter'):
            return list(default)
        if item not in seen:
            seen.append(item)
    return seen or list(default)


def _env_flag(name, default):
    """Read a yes/no setting (1/0, true/false, yes/no, on/off); fall back to the default on junk."""
    raw = (os.environ.get(name) or '').strip().lower()
    if raw in ('1', 'true', 'yes', 'on'):
        return True
    if raw in ('0', 'false', 'no', 'off'):
        return False
    return default


def _env_language(name, default):
    """Read a two-letter language code; fall back to the default on junk (the locale layer checks it is known)."""
    raw = (os.environ.get(name) or '').strip().lower()
    return raw if re.fullmatch(r'[a-z]{2}', raw) else default


def _env_path(name, default):
    """A directory from the environment; a relative value is resolved against the repository root."""
    raw = (os.environ.get(name) or '').strip()
    if not raw:
        return default
    return raw if os.path.isabs(raw) else os.path.abspath(os.path.join(REPO_ROOT, raw))


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))


class Config:
    """Flask配置类"""
    
    # Flask配置
    SECRET_KEY = os.environ.get('SECRET_KEY', 'mirofish-secret-key')
    DEBUG = os.environ.get('FLASK_DEBUG', 'False').lower() == 'true'
    
    # JSON配置 - 禁用ASCII转义，让中文直接显示
    JSON_AS_ASCII = False
    
    # LLM配置（统一使用OpenAI格式）
    LLM_API_KEY = os.environ.get('LLM_API_KEY')
    LLM_BASE_URL = os.environ.get('LLM_BASE_URL', 'https://api.openai.com/v1')
    LLM_MODEL_NAME = os.environ.get('LLM_MODEL_NAME', 'gpt-4o-mini')
    
    # Zep配置
    # mirofish-local fork: the graph is local, no Zep key is needed. A non-empty
    # placeholder keeps the existing `if not Config.ZEP_API_KEY` guards passing.
    ZEP_API_KEY = os.environ.get('ZEP_API_KEY') or 'local'
    
    # 文件上传配置
    MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50MB
    UPLOAD_FOLDER = os.path.join(os.path.dirname(__file__), '../uploads')
    ALLOWED_EXTENSIONS = {'pdf', 'md', 'txt', 'markdown'}
    
    # 文本处理配置
    # mirofish-local fork: 1800 characters per chunk (upstream 500, Zep's per-episode limit);
    # fewer chunks means fewer extraction calls. Override with MIROFISH_CHUNK_SIZE.
    DEFAULT_CHUNK_SIZE = _env_number('MIROFISH_CHUNK_SIZE', 1800, int, 100)
    # mirofish-local fork: share of chunks whose extraction may fail while the graph build still
    # completes (0 = strict, 1 = never fail on chunk errors). Override with MIROFISH_MAX_FAILED_CHUNKS.
    MAX_FAILED_CHUNK_SHARE = _env_number('MIROFISH_MAX_FAILED_CHUNKS', 0.25, float, 0.0, 1.0)
    DEFAULT_CHUNK_OVERLAP = 50  # 默认重叠大小

    # mirofish-local fork (package F2): run settings, small defaults for a quick consumer run.
    # Invalid values fall back to the defaults.
    # Upper limit of simulation rounds; /api/simulation/start's max_rounds may only lower it.
    ROUNDS = _env_number('MIROFISH_ROUNDS', 3, int, 1)
    # prepare keeps the first N entities (graph order, which is stable).
    MAX_PERSONAS = _env_number('MIROFISH_MAX_PERSONAS', 8, int, 1)
    # Platforms the simulation may use, one or both of reddit, twitter.
    PLATFORMS = _env_platforms('MIROFISH_PLATFORMS', ['reddit'])
    # Report outline: at most this many sections (upstream asks for 2-5).
    REPORT_SECTIONS = _env_number('MIROFISH_REPORT_SECTIONS', 2, int, 1)
    # Report: tool calls per section (the minimum before a final answer is accepted is capped by it).
    REPORT_TOOL_CALLS = _env_number('MIROFISH_REPORT_TOOL_CALLS', 3, int, 1)
    # Small runs: every simulated hour is active, every agent is active all day, no hour multipliers, and at
    # least MIN_ACTIVE_AGENTS agents act per round. Without it the generated rhythm can mark the first
    # simulated hours (0, 1, 2 for a 3-round run) as dead hours in which nobody acts and no model is called.
    FLAT_SCHEDULE = _env_flag('MIROFISH_FLAT_SCHEDULE', True)
    MIN_ACTIVE_AGENTS = _env_number('MIROFISH_MIN_ACTIVE_AGENTS', 5, int, 0)
    # At most this many organisations survive the persona cap (individual consumers are kept first).
    MAX_ORGANISATIONS = _env_number('MIROFISH_MAX_ORGANISATIONS', 2, int, 0)
    # Report agent: give it the posts and comments of the simulation as a tool (no model call), and
    # allow its interview_agents tool (many model calls: off by default).
    REPORT_FEED = _env_flag('MIROFISH_REPORT_FEED', True)
    REPORT_INTERVIEWS = _env_flag('MIROFISH_REPORT_INTERVIEWS', False)
    # Default language of prompts and messages when a request carries no known Accept-Language.
    LANGUAGE = _env_language('MIROFISH_LANGUAGE', 'en')

    # Service address. Local only by default.
    HOST = os.environ.get('FLASK_HOST') or '127.0.0.1'
    PORT = _env_number('FLASK_PORT', 5841, int, 1, 65535)
    # Built front end, served under /consumers/ (relative values are resolved against the repository root).
    STATIC_DIR = _env_path('MIROFISH_STATIC_DIR', os.path.join(REPO_ROOT, 'frontend', 'dist'))
    
    # OASIS模拟配置
    OASIS_DEFAULT_MAX_ROUNDS = int(os.environ.get('OASIS_DEFAULT_MAX_ROUNDS', '10'))
    OASIS_SIMULATION_DATA_DIR = os.path.join(os.path.dirname(__file__), '../uploads/simulations')
    
    # OASIS平台可用动作配置
    OASIS_TWITTER_ACTIONS = [
        'CREATE_POST', 'LIKE_POST', 'REPOST', 'FOLLOW', 'DO_NOTHING', 'QUOTE_POST'
    ]
    OASIS_REDDIT_ACTIONS = [
        'LIKE_POST', 'DISLIKE_POST', 'CREATE_POST', 'CREATE_COMMENT',
        'LIKE_COMMENT', 'DISLIKE_COMMENT', 'SEARCH_POSTS', 'SEARCH_USER',
        'TREND', 'REFRESH', 'DO_NOTHING', 'FOLLOW', 'MUTE'
    ]
    
    # Report Agent配置
    REPORT_AGENT_MAX_TOOL_CALLS = int(os.environ.get('REPORT_AGENT_MAX_TOOL_CALLS', '5'))
    REPORT_AGENT_MAX_REFLECTION_ROUNDS = int(os.environ.get('REPORT_AGENT_MAX_REFLECTION_ROUNDS', '2'))
    REPORT_AGENT_TEMPERATURE = float(os.environ.get('REPORT_AGENT_TEMPERATURE', '0.5'))
    
    @classmethod
    def validate(cls) -> list[str]:
        """验证必要配置"""
        errors: list[str] = []
        if not cls.LLM_API_KEY:
            errors.append("LLM_API_KEY 未配置")
        if cls.DEBUG:
            import warnings
            warnings.warn("Flask DEBUG mode is enabled. Do not use in production.", RuntimeWarning)
        return errors
