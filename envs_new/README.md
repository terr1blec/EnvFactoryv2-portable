# envs_new

正式库由[环境注册表](../configs/environment_config.json)和[生态注册表](../configs/ecosystem_config.json)定义：257 个环境、23 个生态。

每个环境保留同名的 `tools/*.py`、`sketches/*.json`、`research/*.md` 和 `judges/*.json`。这些 research 和最终 sketch 是业务契约及验证依据，不是未完成候选；文件齐全也不能替代源哈希绑定的 Judge 和实际调用证明。

每个生态的当前协议原生重放证明位于 `verification/` 下，由注册记录的 `handoff_validation.artifact` 引用。[发布清单](publication_manifest.json)保存文件哈希、已重放公开调用数量和排除原因。

2026-11-24 恢复 HarborCloud 客服链。HarborDesk、Ledgerline 修复可空 SLA 目标字段后分别取得新的源绑定成员 Judge；[联合原生重放](verification/ecosystem/HarborCloud/802df6fabc744acd8748285605e1eafe/replay.json)通过全部九条交接，[选择器证明](verification/ecosystem/HarborCloud/802df6fabc744acd8748285605e1eafe/reachability.json)覆盖五个成员。其他隔离链未变更。

2026-11-23 严格清理剔除了旧 KestrelLift、DonorHospitalStandalone 的 7 个成员及 2 个生态：旧单体通过记录不足以证明它们在当前协议下组合可用。KestrelLift 旧账本与共享时钟不兼容；医院生态缺少已发布的当前原生证明，其源哈希一致的旧回归受到时钟参数和生产端证据约束拒绝。这是证明链问题，不等同于确认源码有 bug。

旧 `envs` 发布目录仅保留 Author、Clock 和接口模板。四个回归测试使用的旧环境迁至 `tests/fixtures/envs`，不进入正式注册库。其余旧源码、孤立 research/sketch 和演进产物移出发布库。

启动配置使用 `configs/gen/env_gen.yaml`、`configs/gen/eco_gen.yaml` 和 `configs/gen/scen_gen.yaml`。不使用旧 `_new` 或版本化配置。日志、临时产物、失败候选、原始证据归档和 `envs_v2` 不发布；devbox 未提交开发文件保留，不代表已准入。

验证范围是保存的源哈希绑定业务场景与当前原生重放，不覆盖全部参数组合、并发或训练收益。
