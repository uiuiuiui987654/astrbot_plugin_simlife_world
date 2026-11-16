# 构建与验证发布候选包

当前源码版本由 `metadata.yaml` 声明。`CHANGELOG.md` 的「未发布」部分仍是候选内容；生成 ZIP 不代表已推送 GitHub、更新插件市场或替换正在运行的 AstrBot 插件。

在插件源码根目录安装开发依赖并检查：

```sh
python -m pip install -r requirements.txt pytest ruff playwright
python -m playwright install chromium
python -m ruff check .
python tools/build_frontend.py --check
python -m pytest -o addopts="-p no:cacheprovider" -q
```

测试使用 AstrBot 替身和临时数据目录，不调用真实模型。面板测试覆盖 2D、3D、室外资源按需加载、画面切换、聊天互动提交和功能菜单。Playwright 或浏览器缺失时，这些测试会跳过；发布验证应确认它们实际通过。

另外，用 AstrBot 自己的 Python 环境运行真实框架检查：

```sh
python tools/check_astrbot.py --astrbot-source /path/to/AstrBot
```

路径应指向含有 `astrbot/__init__.py` 的源码目录。脚本在子进程中设置临时 `ASTRBOT_ROOT`，不使用现有账号或数据。检查真实处理器注册、插件启动与关闭、私聊和群聊的最终回复钩子、历史序列化是否与修正后的文本一致，以及回复整理不会改写指令、错误提示、流式控制消息和富媒体空白段；不连接真实模型和消息平台。临时数据在子进程退出后删除。当前已针对本机 AstrBot 4.29.3 验证。

如需单独验证多天刷新、主动消息及记忆连续性：

```sh
python tools/simulate.py --days 14 --start 2026-11-16
```

构建候选包：

```sh
python tools/build_release.py --output dist/simlife-v3.0.0-candidate.zip
```

脚本输出 ZIP、同名 `.manifest.json` 和 `.zip.sha256`。ZIP 中仅有一个插件根目录，包含入口、配置结构、依赖说明、完整 `core` / `views` / `templates`、文档、测试、工具及插件国际化文件；未提交但位于这些目录内的新功能文件也会包含。根目录的 `data`、`.git`、`.claude`、`.env`、本地环境以及各目录中的缓存、日志和备份不进入包。

每个文件的大小与 SHA-256 都列在清单里。同一份源码重复构建可得到相同 ZIP；文件修改时间不会影响结果。缺失必要入口或前端资源时构建失败，并保留原有 ZIP。确认清单、更新说明与 ZIP 一致后，再按项目的发布流程上传。

安装验证应在独立 AstrBot 实例进行，保留原有插件数据目录。特别检查 `/模拟人生 自检`、私聊和群聊回复、模型工具调用以及数据升级；本地替身测试不能代替各消息平台的实际收发验证。
