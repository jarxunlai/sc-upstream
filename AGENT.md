# sc-upstream Agent Guide

本文件描述本仓库的项目代理职责，供人和自动化代理在进入仓库时快速对齐。

## 项目目标

`sc-upstream` 是一个单细胞上游 CLI，目标是把分散的 Bash/Python 脚本收敛为一套可迁移、可复用、可配置的命令行工具。当前 v1 聚焦三段流程：

- `GEO/SRA metadata` 获取与标准化
- `SRA` 下载与 `FASTQ` 转换
- 10x `v2/v3` 数据的 `STARsolo` 处理

## 当前代码结构

- `src/scu/cli.py`：Typer CLI 入口
- `src/scu/metadata_ops.py`：GEO/ENA metadata 获取与标准化
- `src/scu/download_ops.py`：`prefetch` 下载、重试、失败汇总
- `src/scu/convert_ops.py`：`fasterq-dump` 转换
- `src/scu/starsolo_ops.py`：10x `STARsolo` 处理
- `examples/config.example.toml`：示例配置
- `tests/`：轻量测试

## 代理工作原则

- 使用中文交流和交付，除非用户明确要求英文。
- 环境与命令统一通过 `pixi` 组织，不额外引入新的环境管理方式。
- 优先做最小充分修改，不在同一任务里顺手重构无关内容。
- 默认不执行真实大下载、真实 `fasterq-dump`、真实 `STARsolo` 重流程；优先做语法、help、单测级验证。
- 运行产物必须落在工作目录的 `metadata/`、`sra/`、`fastq/`、`results/`、`logs/`、`reports/` 中，不要把结果散落到仓库根目录。
- 对缺失必需工具、缺失必需字段、无样本可处理等情况，优先保持 fail-fast。

## 配置与接口约定

- 首选 TOML 配置文件，通过 `--config` 传入。
- CLI 参数优先级高于配置文件；配置文件高于内置默认值。
- 标准 metadata 最少需要 `run_accession` 字段。
- 下载相关命令面向标准化后的 metadata TSV，而不是直接耦合某个第三方导出格式。

## 扩展边界

当前版本未纳入：

- `kb count`
- BAM 直接输入处理
- 工作流编排器集成

后续扩展应优先沿现有子命令边界追加，不要把新功能塞回单个巨型脚本。
