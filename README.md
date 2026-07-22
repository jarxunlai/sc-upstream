# sc-upstream

`sc-upstream` 是一个面向单细胞上游处理的命令行工具，目标是把分散的下载、转换和定量脚本整理为一套可迁移、可配置、可复用的 CLI。

当前 v1 覆盖：

- `GEO -> BioProject -> ENA` 的 run 级 metadata 获取
- 宽表 metadata 标准化
- `prefetch` 下载 SRA，支持并发、重试、失败汇总
- `fasterq-dump` 将 `.sra` 转换为 FASTQ
- 10x `v2/v3` 数据的 `STARsolo` 处理
- 10x GEX 数据的 `cellranger count` 处理
- 10x GEX 数据的 `kb count` 处理

## 配合 Agent Skills 使用

本仓库自带 Agent Skill（位于 [`.agents/skills/sc-upstream/`](.agents/skills/sc-upstream/)），可让 Cursor / Claude Code 等代理按项目约定编写数据集脚本、TOML 配置，并审查 STARsolo manifest。

安装到本机（全局）：

```bash
npx skills add jarxunlai/sc-upstream@sc-upstream -g -y
```

或仅安装到当前项目：

```bash
npx skills add jarxunlai/sc-upstream@sc-upstream -y
```

安装后，直接用自然语言描述任务即可，例如：

- “用 scu 为这个 GSE 写上游 scripts 和 TOML，先不要跑重流程”
- “把旧的 prefetch/fasterq/STARsolo shell 改成 scu”
- “检查 `starsolo_manifest.tsv` 里的 read 角色是否正确”

Skill 会优先准备可复现脚本与配置，默认不自动执行 `prefetch` / `fasterq-dump` / STARsolo 等重步骤，除非你明确要求运行。

## 1. 功能概览

顶层命令为 `scu`，主要子命令如下：

```bash
pixi run scu metadata fetch-geo --help
pixi run scu metadata normalize --help
pixi run scu download sra --help
pixi run scu convert fasterq --help
pixi run scu run starsolo --help
pixi run scu run cellranger --help
pixi run scu run kb --help
```

工作目录默认包含这些运行目录：

- `metadata/`：原始和标准化后的 metadata
- `sra/`：下载得到的 `.sra`
- `fastq/`：转换后的 FASTQ
- `results/`：分析结果
- `logs/`：每个 run/sample 的命令日志
- `reports/`：流程级失败汇总

## 2. 安装与迁移

### 2.1 前置依赖

`scu` 的发布包不捆绑以下外部工具。这些工具需要在目标服务器上提前可用并在 `PATH` 中：

- `prefetch`
- `fasterq-dump`
- `STAR`
- `cellranger`
- `kb`

可选但常见的辅助工具：

- `gzip` / `zcat`
- `curl`

可以先执行：

```bash
scu doctor
```

集中检查这些工具是否可见，以及当前 `PATH` 是什么。

### 2.2 用户安装：release 包

推荐的最终用户安装方式是使用 release 包，而不是源码仓库。

下载 release 后：

```bash
tar -xzf scu-0.1.0-linux-x86_64.tar.gz
cd scu-0.1.0-linux-x86_64
export PATH="$(pwd)/bin:$PATH"
scu --help
```

也可以直接安装到固定目录：

```bash
./install.sh "$HOME/.local/opt/scu"
export PATH="$HOME/.local/opt/scu/bin:$PATH"
scu --help
```

release 包内部结构如下：

- `bin/scu`：固定 CLI 入口
- `libexec/venv/`：随发布包分发的 Python 运行环境
- `share/examples/`：示例配置
- `README.md`：使用说明

发布包可整体搬迁；`bin/scu` 通过相对路径定位内部环境，不依赖当前工作目录。

### 2.3 开发者安装：Pixi

```bash
git clone <your-repo-url> sc-upstream
cd sc-upstream
pixi install
pixi run scu --help
```

如果只需要测试当前项目命令是否可用：

```bash
pixi run test
```

如果你希望进入环境后直接使用 `scu`，可以：

```bash
pixi shell
scu --help
```

如果你不在项目目录下，也可以显式指定 manifest 路径：

```bash
pixi run -m /path/to/sc-upstream scu --help
pixi shell -m /path/to/sc-upstream
```

当前项目已经作为 editable package 安装进 pixi 环境，因此进入 `pixi shell` 后可以直接运行 `scu`，不需要手动设置 `PYTHONPATH`。

### 2.4 从一台服务器迁移到另一台服务器

推荐的迁移步骤：

1. 在新服务器确认 `prefetch`、`fasterq-dump`、`STAR` 已安装并可执行
2. 拷贝或下载 `scu-<version>-linux-x86_64.tar.gz`
3. 解压到目标目录，或执行 `install.sh`
4. 把 `bin/` 加入 `PATH`
5. 运行 `scu doctor`
6. 根据新服务器路径修改配置文件中的参考索引和 whitelist 路径
7. 先运行 `scu --help`
8. 再运行真实流程

需要重点检查的新机器差异：

- `STAR` genome index 路径是否变化
- 10x whitelist 文件路径是否变化
- 代理配置是否需要调整
- CPU/线程数是否需要重设
- 输出目录是否有足够磁盘空间

### 2.5 不建议迁移的内容

以下内容是运行产物或可再生内容，不建议直接纳入仓库版本控制：

- `metadata/`
- `sra/`
- `fastq/`
- `results/`
- `logs/`
- `reports/`
- `.pixi/`

### 2.5 开发者构建 release

如果你是维护者，可在仓库内构建 release：

```bash
pixi run release
```

产物默认输出到 `dist/`：

```bash
dist/scu-<version>-linux-x86_64.tar.gz
```

### 2.6 不建议迁移的内容

以下内容是运行产物或可再生内容，不建议直接纳入仓库版本控制：

- `metadata/`
- `sra/`
- `fastq/`
- `results/`
- `logs/`
- `reports/`
- `.pixi/`

## 3. 快速开始

### 3.1 最短路径示例

```bash
scu metadata fetch-geo --geo GSE307675 --out metadata/GSE307675.tsv
scu metadata normalize --input metadata/GSE307675.tsv --out metadata/runs.tsv
scu download sra --metadata metadata/runs.tsv --jobs 4 --retries 3 --max-size 100G
scu convert fasterq --sra-dir sra --fastq-dir fastq --threads 16 --include-technical
scu run starsolo \
  --fastq-dir fastq \
  --chemistry v3 \
  --genome-dir /data/ref/star/GRCh38-2020-A \
  --whitelist /data/ref/whitelist/3M-february-2018.txt \
  --out-dir results/starsolo \
  --threads 16 \
  --jobs 2
```

### 3.2 只看计划，不实际执行

任何命令都可以加 `--dry-run`：

```bash
scu download sra --metadata metadata/runs.tsv --dry-run
scu run starsolo --fastq-dir fastq --chemistry v2 --genome-dir /ref/mm10 --whitelist /ref/737K.txt --dry-run
```

## 4. 配置文件使用

项目支持两种输入方式：

- 全部通过命令行参数直接传入
- 通过 `--config <toml>` 加载配置，再由 CLI 局部覆盖

优先级规则：

`CLI 参数 > TOML 配置 > 代码默认值`

路径解析规则：

- 配置文件中的相对路径会统一按 `runtime.workdir` 解析
- 若 `runtime.workdir` 自身是相对路径，则按配置文件所在目录解析
- CLI 显式传入的相对路径也会按最终 `workdir` 解析

示例配置文件见 [examples/config.example.toml](examples/config.example.toml)。

一个更接近实际部署的例子：

```toml
[runtime]
workdir = "."
log_level = "INFO"
dry_run = false

[download]
metadata = "metadata/runs.tsv"
out_dir = "sra"
jobs = 4
retries = 3
max_size = "100G"
proxy = "http://127.0.0.1:7897"

[convert]
sra_dir = "sra"
fastq_dir = "fastq"
threads = 16
include_technical = true

[starsolo]
manifest = "metadata/starsolo_manifest.tsv"
fastq_dir = "fastq"
out_dir = "results/starsolo"
threads = 16
jobs = 2
solo_features = ["Gene", "Velocyto"]
out_sam_type = "None"

[cellranger]
manifest = "metadata/starsolo_manifest.tsv"
out_dir = "results/cellranger"
jobs = 1
localcores = 16
localmem = 64
create_bam = true

[kb]
manifest = "metadata/starsolo_manifest.tsv"
index = "/path/to/kb/index.idx"
t2g = "/path/to/kb/t2g.txt"
out_dir = "results/kb"
threads = 16
jobs = 1
memory = "48G"

[references]
genome_dir = "/data/reference/star/GRCh38-2020-A"
whitelist_v2 = "/data/reference/whitelist/737K-august-2016.txt"
whitelist_v3 = "/data/reference/whitelist/3M-february-2018.txt"
```

使用方式：

```bash
pixi run scu download sra --config examples/config.example.toml
pixi run scu convert fasterq --config examples/config.example.toml
pixi run scu run prepare-starsolo-manifest --config examples/config.example.toml
pixi run scu run starsolo --config examples/config.example.toml
pixi run scu run cellranger --config examples/config.example.toml --transcriptome /path/to/transcriptome
pixi run scu run kb --config examples/config.example.toml
```

如果你想用配置文件，但临时覆盖一个参数：

```bash
pixi run scu download sra --config my-config.toml --jobs 8
pixi run scu run starsolo --config my-config.toml --threads 32
```

## 5. 命令详解

### 5.1 `metadata fetch-geo`

用途：输入 `GSE`，先从 GEO 文本页解析 `BioProject`，再到 ENA 拉取 run 级 metadata TSV。

示例：

```bash
pixi run scu metadata fetch-geo \
  --geo GSE307675 \
  --out metadata/GSE307675.tsv
```

常用参数：

- `--geo`：必填，GEO accession，例如 `GSE307675`
- `--out`：输出 TSV 路径
- `--config`：TOML 配置文件
- `--workdir`：工作目录
- `--dry-run`：只打印计划
- `--log-level`：日志级别

输出：ENA 宽表 TSV，至少会包含 `run_accession`、`study_accession`、`experiment_accession`、`sample_accession`、`sample_alias`、`library_layout`、`fastq_ftp`、`sra_ftp` 等字段。

### 5.2 `metadata normalize`

用途：把外部 metadata 规整成内部标准字段顺序，并保留额外字段。

示例：

```bash
pixi run scu metadata normalize \
  --input metadata/GSE307675.tsv \
  --out metadata/runs.tsv
```

要求：

- 输入文件必须有 `run_accession`
- 标准化后仍然是 TSV
- 额外列会被保留，不会直接丢弃

### 5.3 `download sra`

用途：按标准 metadata 中的 `run_accession` 调用 `prefetch` 下载 `.sra`。

跳过规则：

- 若已存在 `sra/<run_accession>/<run_accession>.sra`，该 run 会自动跳过
- 兼容平铺目录；若已存在 `sra/<run_accession>.sra`，也会跳过
- CLI 汇总会显示 `skipped=<n>`

示例：

```bash
pixi run scu download sra \
  --metadata metadata/runs.tsv \
  --out-dir sra \
  --jobs 4 \
  --retries 3 \
  --max-size 100G
```

带代理下载：

```bash
pixi run scu download sra \
  --metadata metadata/runs.tsv \
  --proxy http://10.10.10.215:7897
```

行为说明：

- 每个 `run_accession` 独立记录日志
- 单个 run 失败时最多重试 `--retries` 次
- 最终失败对象会汇总到 `reports/download_failures.tsv`
- `--dry-run` 时只记录计划，不真正执行 `prefetch`

常用参数：

- `--metadata`：标准化 metadata TSV
- `--out-dir`：SRA 输出目录
- `--jobs`：并发数
- `--retries`：失败重试次数
- `--max-size`：透传给 `prefetch --max-size`
- `--proxy`：HTTP/HTTPS 代理

### 5.4 `convert fasterq`

用途：将 `.sra` 转换为 FASTQ。

示例：

```bash
pixi run scu convert fasterq \
  --sra-dir sra \
  --fastq-dir fastq \
  --threads 16 \
  --include-technical
```

行为说明：

- 会递归扫描 `--sra-dir` 下的 `.sra`
- 每个 run 输出到 `fastq/<run_accession>/`
- 如果已存在成对的 `_1/_2.fastq` 或 `_1/_2.fastq.gz`，会跳过
- 任一 run 转换失败会直接返回非零并停止

常用参数：

- `--sra-dir`：SRA 根目录
- `--fastq-dir`：FASTQ 输出根目录
- `--threads`：`fasterq-dump` 线程数
- `--include-technical`：保留 technical reads
- `--no-include-technical`：不保留 technical reads

### 5.5 `run prepare-starsolo-manifest`

用途：按 `experiment_accession` 聚合同一 experiment 下的多个 run，并基于 FASTQ 序列抽样生成 STARsolo manifest 草案。

示例：

```bash
pixi run scu run prepare-starsolo-manifest \
  --metadata metadata/runs.tsv \
  --fastq-dir fastq \
  --out metadata/starsolo_manifest.tsv
```

行为说明：

- 每个 manifest 行对应一个 experiment 级 STARsolo 任务
- 会扫描 `fastq/<run_accession>/` 下的 FASTQ，并按序列长度特征识别 `cDNA` 与 `barcode+UMI`
- 若 barcode+UMI read 长度特征稳定，会自动推断 `v2` 或 `v3`
- 对无法可靠判断或 chemistry 冲突的 experiment，会写入 `status=needs_review`
- `status=needs_review` 的 manifest 行不会被 `run starsolo` 执行，必须先人工修正

manifest 关键字段：

- `experiment_accession`
- `sample_id`
- `cdna_files`
- `barcode_umi_files`
- `chemistry`
- `status`
- `notes`
- `cellranger_sample`
- `kb_technology`

### 5.6 `run starsolo`

用途：对 experiment manifest 执行 `STARsolo`，当前只支持 10x `v2` 和 `v3`。

推荐示例：

```bash
pixi run scu run starsolo \
  --manifest metadata/starsolo_manifest.tsv \
  --genome-dir /data/reference/star/GRCh38-2020-A \
  --threads 24 \
  --jobs 2
```

legacy 兼容示例：

```bash
pixi run scu run starsolo \
  --fastq-dir fastq \
  --chemistry v3 \
  --genome-dir /data/reference/star/GRCh38-2020-A \
  --whitelist /data/reference/whitelist/3M-february-2018.txt \
  --out-dir results/starsolo-v3 \
  --threads 24 \
  --jobs 2 \
  --solo-feature Gene \
  --solo-feature Velocyto \
  --out-sam-type None
```

行为说明：

- 推荐模式下，一个 manifest 行对应一个 experiment
- 同一 experiment 的多个 run 会在运行时按 read 角色虚拟合并，不生成物理合并 FASTQ
- manifest 模式会对显式指定的 `cdna_files` / `barcode_umi_files` 做序列抽样校验，并在未提供 chemistry 时自动推断
- 若 manifest 行的 `status` 不是 `ready`，命令会直接报错并阻止执行
- 若发现所有输入 FASTQ 都是 `.gz`，会自动加 `--readFilesCommand zcat`
- 若输出中已存在 `Solo.out/Gene/Summary.csv`，该 experiment 会跳过
- legacy 模式仍支持按固定文件名规则从 `--fastq-dir` 扫描，但仅作为兼容入口
- 任一 experiment 失败，命令返回非零
- `soloFeatures` 现在按 token 传递；CLI 用重复的 `--solo-feature`，TOML 用数组

### 5.7 `run cellranger`

用途：对共享 quant manifest 执行 `cellranger count`，首版只支持 10x GEX。

示例：

```bash
scu run cellranger \
  --manifest metadata/starsolo_manifest.tsv \
  --transcriptome /data/reference/cellranger/GRCh38 \
  --out-dir results/cellranger \
  --localcores 16 \
  --localmem 64
```

行为说明：

- 每个 manifest 行对应一个 experiment
- 执行前会建立 staging 目录，并把 FASTQ 软链接重命名为 cellranger 可识别的命名规则
- 默认不强制传 `--chemistry`，优先使用 cellranger 自动检测
- 若 `outs/metrics_summary.csv` 已存在，则该 experiment 会跳过

### 5.8 `run kb`

用途：对共享 quant manifest 执行 `kb count`，首版只支持 10x GEX。

示例：

```bash
scu run kb \
  --manifest metadata/starsolo_manifest.tsv \
  --index /data/reference/kb/index.idx \
  --t2g /data/reference/kb/t2g.txt \
  --out-dir results/kb \
  --threads 16
```

行为说明：

- 默认从 `PATH` 查找 `kb`
- manifest 中的 `v2/v3` 默认映射到 `10xv2/10xv3`
- 可通过 `--technology` 或 manifest 的 `kb_technology` 显式覆盖
- 可通过 `--kb-binary` 或配置文件中的 `[kb].binary` 显式指定二进制路径
- 若 `counts_unfiltered/` 或 `counts_filtered/` 已存在，则该 experiment 会跳过

## 6. Example

### 6.1 从 GEO 到标准化 metadata

```bash
pixi run scu metadata fetch-geo --geo GSE307675 --out metadata/GSE307675.tsv
pixi run scu metadata normalize --input metadata/GSE307675.tsv --out metadata/runs.tsv
```

### 6.2 纯配置文件驱动

```bash
cp examples/config.example.toml my-config.toml

# 编辑 my-config.toml 中的 genome_dir、whitelist、proxy、threads 等字段

pixi run scu download sra --config my-config.toml
pixi run scu convert fasterq --config my-config.toml
pixi run scu run prepare-starsolo-manifest --config my-config.toml
pixi run scu run starsolo --config my-config.toml
```

### 6.3 配置文件 + CLI 覆盖

```bash
pixi run scu download sra --config my-config.toml --jobs 8
pixi run scu run starsolo --config my-config.toml --threads 32
```

### 6.4 单步 dry-run

```bash
pixi run scu convert fasterq --config my-config.toml --dry-run
pixi run scu run prepare-starsolo-manifest --config my-config.toml --dry-run
pixi run scu run starsolo --config my-config.toml --dry-run
```

## 7. 输出与日志

典型目录结构如下：

```text
.
├── metadata/
├── sra/
├── fastq/
├── results/
├── logs/
│   ├── download/
│   ├── convert/
│   └── starsolo/
└── reports/
    └── download_failures.tsv
```

你通常需要重点检查：

- `logs/download/*.log`
- `logs/convert/*.log`
- `logs/starsolo/*.log`
- `reports/download_failures.tsv`

## 8. 当前边界

当前版本未实现：

- `kb count`
- BAM 直接输入处理
- 更复杂的 GEO 页面解析兜底
- 工作流编排器集成

## 9. 验证

当前仓库内已提供轻量测试：

```bash
pixi run test
```

这类验证只覆盖：

- 配置加载
- CLI 参数解析
- metadata 标准化
- 下载重试逻辑
- 局部 dry-run / skip 行为

它不代表已经验证过真实大规模下载或真实 `STARsolo` 跑通。真实数据和真实工具链仍需要你在目标环境中手动确认。
