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

默认读取项目的 `configs/environment_config.json`，并根据注册表中源码的
`<library>/tools/*.py` 路径读取对应的 `<library>/evolution/*.json`。
当前标准注册表指向 `envs_new/tools`，因此默认历史目录是 `envs_new/evolution`。
其他数据源可通过启动参数指定：

```bash
python src/app/env_evo_viewer.py \
  --registry /path/to/environment_config.json \
  --evolution-dir /path/to/evolution
```

右上角的 **Project Data** 将 registry 与 history 配对切换。自动识别项目内的
注册表及其源码库，注册表文件名不决定历史目录。旧注册表若没有明确一致的源码路径，
则回退到注册表与 `envs` 的同名后缀约定。
启动参数指定的组合为默认项；其他自定义路径显示为 Custom。
展开 **Registry & History** 可查看所选路径。URL 的 `source` 参数保留数据源，
例如 `?source=envs_new&env=KestrelBuildings`。
Refresh Project Data 重新读取当前组合；Import JSON 仅保存在当前页面，
浏览器前进/后退可恢复导入的步骤，刷新整页不会保留导入数据。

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
  路径绑定所选数据源的已知修订，也支持记录的 `tasks_new`、`tasks_gg_50`
  等 `tasks_*` 集合；跨机器绝对路径映射到本项目的同名集合。
  记录的集合缺失时显示附件不可用，不回退到其他集合的同名批次。
- 历史文件不是源码归档。旧批次未同步到本机时，显示摘要和附件不可用提示。
  不通过当前源码猜测历史 diff，不执行环境代码。

独立入口默认只监听本机 `127.0.0.1`。统一 viewer 沿用原启动方式。
