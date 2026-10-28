# Environment evolution viewer

在统一应用里打开 `http://localhost:5002/env-evo/`：

```bash
python src/app/viewer.py
```

也可以独立运行，不加载 log/data 的可选依赖：

```bash
python src/app/env_evo_viewer.py --port 5003
```

打开 `http://localhost:5003/env-evo/`。如果本机 Python 有 `PYTHONHOME`
冲突，可使用 `env -u PYTHONHOME .venv/bin/python` 替代 `python`。

默认读取项目的 `configs/environment_config.json` 和 `envs/evolution/*.json`。
其他数据源可通过启动参数指定：

```bash
python src/app/env_evo_viewer.py \
  --registry /path/to/environment_config.json \
  --evolution-dir /path/to/evolution
```

页面支持搜索环境名或 reason、按 action 筛选、只看有演进的环境、
点击版本节点、上一步/下一步及播放。选中的环境和 step 保存在 URL 中，
例如 `?env=ConsumerCreditCardServicingDesk&step=2`。

“导入 JSON”支持一个注册表、一个或多个历史文件，或选择历史目录。
文件通过同一套后端逻辑解析，结果只存在当前页面，不写入项目。
“项目数据”按钮重新读取磁盘。导入数据不关联本地批次附件。
每个 JSON/附件最多 4 MB，一次导入最多 1000 个文件、总计 30 MB。

## 记录与证据

- 轨迹保持 `revisions` 数组的顺序。Baseline 是首条 `before_sha256`，
  不表示环境首次创建或首次准入。
- 每步展示原始 reason、动作含义、发布时的检查摘要和运行元数据。
  `skipped` 与 `passed` 分别显示；缺失状态显示“未记录”。
- 相邻 hash 不连续时标记“链缺口”；注册表与最新发布不一致时单独提示。
  这两种提示不等同于判断当前源码无效。
- 详情按需读取本项目 `tasks/<trigger_batch>/logs/EnvEvo/` 中的
  `decision.json`、`revision.diff`、`validation.json`、`result.json`，
  展示行为目标、保持约束、改动定义、回归见证的 before/after 实际值及 diff。
  路径绑定已知修订，文件只能来自该项目的 tasks 目录。
- 历史文件不是源码归档。旧批次未同步到本机时，显示摘要和附件不可用提示。
  不通过当前源码猜测历史 diff，不执行环境代码。

独立入口默认只监听本机 `127.0.0.1`。统一 viewer 沿用原启动方式。
