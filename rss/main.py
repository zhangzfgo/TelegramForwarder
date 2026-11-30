from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from rss.app.routes.auth import router as auth_router
from rss.app.routes.rss import router as rss_router
from rss.app.routes.rules import router as rules_router
from rss.app.api.endpoints import feed
import uvicorn
import logging
import sys
import os
from pathlib import Path
from utils.log_config import setup_logging



root_dir = Path(__file__).resolve().parent.parent
sys.path.append(str(root_dir))


# 获取日志记录器
logger = logging.getLogger(__name__)

app = FastAPI(title="TG Forwarder RSS")
app.mount('/admin-assets', StaticFiles(directory=root_dir / 'rss/app/static'), name='admin-assets')

# 注册路由
app.include_router(auth_router)
app.include_router(rss_router)
app.include_router(rules_router)
app.include_router(feed.router)

# 模板配置
templates = Jinja2Templates(directory="rss/app/templates")

def run_server(host: str = "0.0.0.0", port: int = 8000):
    """运行 RSS 服务器"""
    uvicorn.run(app, host=host, port=port)


class SharedLoopServer(uvicorn.Server):
    def install_signal_handlers(self):
        # The main program owns process signals and shuts down this task.
        # Uvicorn's handlers would otherwise stop only the web server.
        pass


async def serve_web(server):
    """Contain web startup failures so forwarding can keep running."""
    try:
        await server.serve()
    except SystemExit as exc:
        logger.error('Web 服务启动失败（退出码 %s），转发服务继续运行', exc.code)
    except Exception:
        logger.exception('Web 服务异常退出，转发服务继续运行')

# 添加直接运行支持
if __name__ == "__main__":
    # 只有在直接运行时才设置日志（而不是被导入时）
    setup_logging()
    run_server()
