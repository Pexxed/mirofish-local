"""
API路由模块
"""

from flask import Blueprint

graph_bp = Blueprint('graph', __name__)
simulation_bp = Blueprint('simulation', __name__)
report_bp = Blueprint('report', __name__)
consumer_bp = Blueprint('consumer', __name__)  # mirofish-local fork: verdict
meta_bp = Blueprint('meta', __name__)  # mirofish-local fork: GET /api/meta

from . import graph  # noqa: E402, F401
from . import simulation  # noqa: E402, F401
from . import report  # noqa: E402, F401
from . import consumer  # noqa: E402, F401
from . import world  # noqa: E402, F401  (mirofish-local fork F5: usage and graph stats)
