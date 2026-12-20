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

默认模拟使用假模型，只验证流程。若要评估实际对话，需先确认模型服务能够完成请求；Ollama 清单中的名称可能仍存在，但权重文件已被删除。使用已准备好的本地 Ollama 模型时可运行：

```sh
python tools/simulate.py --real --base-url http://127.0.0.1:11434 --model YOUR_MODEL --num-ctx 16384 --days 1 -t
```

日程提示词约 1.2 万 token，`--num-ctx` 低于 16384 时日程会全部失败。`--num-ctx` 使用 Ollama 原生接口，不需要占位 API 密钥。其他兼容接口继续通过 `SIMLIFE_EVAL_API_KEY` 读取密钥。真实聊天请求失败或返回空文本会记录为 `chat_failures`，进入 `problems` 并使命令返回非零状态；这些失败不会伪造成助手回复或写入对话历史。脚本报告的完整模型效果应与假模型流程验证分开记录。

构建完整源码候选包与安装包：

```sh
python tools/build_release.py --output dist/simlife-v3.0.0-candidate.zip
python tools/build_release.py --kind runtime --output dist/simlife-v3.0.0-install.zip
```

脚本输出 ZIP、同名 `.manifest.json` 和 `.zip.sha256`。ZIP 中仅有一个插件根目录，包含入口、配置结构、依赖说明、完整 `core` / `views` / `templates`、文档、测试、工具及插件国际化文件；未提交但位于这些目录内的新功能文件也会包含。根目录的 `data`、`.git`、`.claude`、`.env`、本地环境以及各目录中的缓存、日志和备份不进入包。

默认 `--kind full` 对应上述完整源码包。`--kind runtime` 生成可安装的运行包：排除 `tests`、`tools`、`.github`、`pyproject.toml` 和 `views/life/src` 前端片段，保留生成后的 JS/CSS、第三方前端资源、菜谱、书籍、文档、许可证与国际化文件。完整源码包用于存档和开发，安装包用于导入插件。两种包共用同一文件选择及校验逻辑。

每个文件的大小与 SHA-256 都列在清单里。同一份源码以同一种包类型重复构建可得到相同 ZIP；文件修改时间不会影响结果。临时 ZIP 在替换目标文件前校验内容，缺失必要入口、资源或内容校验失败时保留原有 ZIP。

已有包可独立校验，ZIP 与两份同名校验文件须位于同一目录：

```sh
python tools/build_release.py --verify dist/simlife-v3.0.0-install.zip
```

该命令核对 ZIP 总大小和 SHA-256、校验文件、CRC、文件集合、重复条目、每个文件的大小和 SHA-256，以及包内元数据与清单的一致性；不会解压清单中的路径。校验失败返回非零退出码。旧版没有 `kind` 字段的清单仍支持校验。这些校验用于检查内容一致性，不提供发布者签名，也不替代模型、平台或界面功能测试。

构建脚本本身的离线回归：`python -m pytest tests/test_release_package.py`。确认清单、更新说明与 ZIP 一致后，再按项目的发布流程上传。

安装验证应在独立 AstrBot 实例进行，保留原有插件数据目录。特别检查 `/模拟人生 自检`、私聊和群聊回复、模型工具调用以及数据升级；本地替身测试不能代替各消息平台的实际收发验证。
