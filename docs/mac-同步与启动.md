# 在 Mac 上同步数据与启动平台

代码走 Git（GitHub 仓库 `wahonet/WSC3D`）；数据文件夹不在 Git 里，用 U 盘拷贝。

## 一、拷什么

| 文件夹 | 大小 | 要不要拷 | 说明 |
|---|---|---|---|
| `resources/` | 约 31 GB | **必须** | 石刻图像与三维模型、文献、复原成果等全部原始资料 |
| `data/` | 约 2.8 GB | **必须**（可略去 `data/backups/`） | 数据库 `stonelab.db`（标注、文献索引等）、检索索引、布局 |
| `build/web/` | 约 28 MB | Mac 没装 Node.js 时必须 | 打包好的网页前端 |
| `config/creative.json`、`config/rag_config.json` | 很小 | 需要生图或检索的接口配置时 | 含个人密钥，不进 Git |
| `models/bge-m3/`、`models/bge-reranker-v2-m3/` | 各约 2.2 GB | 可选 | 仅在 Mac 上开启语义检索时需要 |

**不要拷**：`runtime/`（约 40 GB，是 Windows 专用的 Python 与工具包，Mac 用不了）、`models/` 里的其余模型（SAM、MinerU、NDL、Ollama 依赖 Windows 运行环境）、`logs/`、`tmp/`、`node_modules/`、`.pytest_cache/`。

`data/` 里这几项也不用拷：`backups/`、`launcher/`、`.workspace.lock`、`stonelab.db-shm`、`stonelab.db-wal`。

## 二、放哪

放到 Mac 上克隆下来的项目根目录里，保持**同样的相对位置**。例如项目克隆在 `~/Projects/WSC3D`：

```
~/Projects/WSC3D/
├── resources/        ← U 盘里的 resources
├── data/             ← U 盘里的 data
├── build/web/        ← U 盘里的 build/web（可选）
├── config/creative.json   ← 可选
├── models/bge-m3/    ← 可选
├── src/  tools/  ...（Git 克隆自带）
└── 启动平台.command
```

平台里所有路径都相对于项目根目录，数据库中也没有 Windows 盘符路径，放对位置即可直接使用。

## 三、操作步骤

### Windows 端（导出）
1. 双击 `停止平台.bat`。**拷数据库前必须先停平台**，否则可能拷到写了一半的数据库。
2. U 盘格式化为 **exFAT**。Mac 只能读、不能写 NTFS；FAT32 不支持 4 GB 以上的单个文件。
3. 在 PowerShell 中拷贝（U 盘盘符按实际修改，下例为 `F:`）：
   ```powershell
   robocopy E:\testproject\wsc-unified\resources F:\WSC\resources /E /R:1 /W:1
   robocopy E:\testproject\wsc-unified\data F:\WSC\data /E /R:1 /W:1 /XD backups launcher /XF .workspace.lock stonelab.db-shm stonelab.db-wal
   robocopy E:\testproject\wsc-unified\build\web F:\WSC\build\web /E
   ```

### Mac 端（首次）
1. 安装 Python 3.12（二选一）：`brew install python@3.12`，或从 python.org 下载安装包。没有拷 `build/web` 的话，再装 Node：`brew install node`。
2. 克隆代码并切到开发分支：
   ```bash
   cd ~/Projects
   git clone https://github.com/wahonet/WSC3D.git
   cd WSC3D
   git switch feat/barbieri-low-reconstruction
   ```
3. 从 U 盘拷入数据（U 盘名按实际修改）：
   ```bash
   rsync -a --progress /Volumes/U盘/WSC/resources/ ~/Projects/WSC3D/resources/
   rsync -a --progress /Volumes/U盘/WSC/data/ ~/Projects/WSC3D/data/
   rsync -a --progress /Volumes/U盘/WSC/build/web/ ~/Projects/WSC3D/build/web/
   ```
4. 双击 `启动平台.command`。首次会自动建 Python 环境（几分钟），完成后浏览器打开 http://127.0.0.1:8030 。
   - 提示“无法验证开发者”或“无权限”时：右键 → 打开；或在终端执行 `chmod +x *.command tools/mac_bootstrap.sh`。
5. 用完双击 `停止平台.command`。

### 之后的增量同步
- 代码：开工前 `git pull`，收工后 `git commit` 再 `git push`。
- 数据：只拷变化的部分。`robocopy /E` 与 `rsync -a` 都只复制新增或改动的文件。
- 删除也要同步时，Windows 用 `/MIR`、Mac 用 `rsync -a --delete`，但会删掉目标里多出来的文件，务必确认方向正确。

## 四、注意

- **数据库是单个文件，不能合并**：两台电脑之间，以最后拷过去的那份为准。两次同步之间只在一台电脑上做标注等写入工作，拷贝前先停平台。
- **Mac 上可用**：图像与三维浏览、标注、文献阅读与关键词检索、三维复原。
- **Mac 上不可用**：SAM 智能分割、MinerU/NDL OCR、本地大模型（都依赖 Windows 运行环境与显卡）。
- **可选的语义检索**：拷入 `models/bge-m3` 与 `models/bge-reranker-v2-m3` 后，在终端执行 `./tools/mac_bootstrap.sh install-ml`（约 2 GB 依赖）。
- **局域网模式**：先设置至少 8 位口令，再双击 `启动平台（局域网）.command`：
  ```bash
  mkdir -p ~/.config/wsc-unified && echo "export WSC_WORKSPACE_PASSWORD='你的口令'" >> ~/.config/wsc-unified/env
  ```
- Mac 上的 Python 环境装在 `~/Library/Application Support/WSC-Unified/venv`，缓存在 `~/Library/Caches/WSC-Unified`，都不在项目里，不需要同步。
