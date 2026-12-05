# 图源录 · 本机素材溯源搜索

贴一张截图，找出你电脑里和它对应的源文件——PDF、AI、PSD、JPG、PNG、TIF 都行。

不是云端搜图，是把本地素材库变成可被"以图搜图"的索引：**给每个文件记下它长什么样，然后按相似度把候选排给你**。

![搜索界面](docs/screenshot-search.png)

---

## 它解决什么

设计师、印刷、市场岗都遇到过：客户发来一张截图问"这是哪个文件做的"，或者自己在两年前的稿子里翻一个 logo。

Windows 的资源管理器搜不了图片内容，云盘不认识 PSD。图源录做的事很简单：

1. 扫描指定目录，把每个文件渲染/提取成一张缩略图（PDF 按页渲染、PSD 取内嵌预览、AI 按 PDF 读）
2. 用 DINOv2 把缩略图变成 384 维向量，存成本地索引
3. 贴图或拖文件进来，算余弦相似度，按分数排序给你

**只做缩小范围，不做精确判定**——这是设计上的取舍：你需要的往往是从 9 万个文件里挑出 5 个，而不是一个不差的答案。

## 功能

| 能力 | 说明 |
|---|---|
| 格式覆盖 | JPG / PNG / TIF / WebP / BMP / GIF / HEIC / PDF（多页）/ AI / PSD / PSB |
| 检索方式 | 粘贴截图、拖入文件、按文件名/正文/图层名关键词 |
| **文字检索** | 文件名、PDF/AI 正文、PSD 图层名；中文子串匹配，不需要分词 |
| 范围与筛选 | 按索引位置限定范围、按格式筛选、**相似度阈值**（默认 80%） |
| 结果操作 | 打开文件、在资源管理器定位、复制路径、以此图再搜、双击打开 |
| 浮动对比窗 | 点缩略图浮出可拖动的对照窗，尺寸可切换 |
| 后台建库 | 可暂停 / 继续 / 停止，两阶段（先遍历登记、再取图向量化） |
| 资源控制 | 三档速度、按磁盘类型自适应的带宽限速、空闲时自动建库 |
| 索引管理 | 增删索引位置、可迁移索引目录、重建、清理缓存、一致性自检 |
| 隐私 | 全部本地运行，不联网（除了首次下载模型） |

![索引与设置](docs/screenshot-settings.png)

## 文字检索

图片检索解决"这图是哪来的"，文字检索解决"那个文件叫什么/里面写了什么"。

支持的三个来源：

| 来源 | 怎么来的 | 说明 |
|---|---|---|
| 文件名 + 路径 | 扫描时直接建 FTS 索引 | 例：搜「奖学金」命中 `2022研究生奖学金.pdf` |
| PDF / AI 正文 | 建库时用 PyMuPDF 抽文本层 | 每页取前 1200 字，单份文档上限 4000 字 |
| PSD 图层名 | psd-tools 遍历图层树 | 自动过滤 `Layer 1`、`组 3` 这类噪音名 |

**中文匹配方式**：把中文按单字切开再建 FTS5 索引，查询也做同样处理并作为短语检索——效果等于**任意长度的子串匹配**（搜「学」能中「奖学金」），不需要 jieba 之类的分词器。英文单词走前缀匹配。

首次需要建一次文字索引：设置 → 索引位置 → 「建文字索引」（可暂停/继续，一次建完后增量）。

**图文融合**：贴图的同时输入关键词，按 `视觉 60% + 文字 40%` 合并排序，文字命中的结果会在卡片上标出「正文」或「图层」并附一段片段。

## 原理

```
Edge 应用窗口（无地址栏）
   ↓ fetch JSON
本地 HTTP 服务 127.0.0.1:8765        app/server.py
   ↓
业务层           app/api.py           SQLite 元数据 + float16 向量文件
   ↓
DINOv2 ViT-S/14 ONNX（CPU ~70 张/秒）
```

- **索引粒度是"页"**：一份 200 页的 PDF 会变成 200 条记录（最多前 4 页）
- **向量用追加写 + fsync**，再提交数据库引用，进程被杀也不会出现悬空索引
- **界面与后端解耦**：前端只认 `window.pywebview.api.*` 这套接口，桌面壳用本地 HTTP + Edge 应用窗口实现，也可以用任意浏览器打开调试（`TYL_NO_WINDOW=1`）

## 安装

需要 Windows（依赖 Edge 内核与 PowerShell 剪贴板脚本）+ Python 3.10 以上。

```powershell
git clone <repo>
cd tuyuanlu
pip install -r requirements.txt

# 下载识别模型（84 MB，只需一次）
python tools/fetch_model.py
```

## 使用

双击 `启动图源录.bat`，或者：

```powershell
python run.py                 # 起服务 + 打开应用窗口
python run.py                 # 再点一次只会把已有窗口切到前台
```

首次使用：

1. 左下「索引位置」点 `+`，填一个素材目录
2. 点「立即扫描全部」，先遍历登记、再慢慢建库（可随时暂停）
3. 平时贴图搜索即可

命令行也可以：

```powershell
python -m app.cli scan --root "D:\素材库"
python -m app.cli index --speed low|normal|high
python -m app.cli search --clipboard --top 12
python -m app.cli stats
python -m app.doctor          # 索引一致性自检，--fix 修复
```

## 速度参考

在 9.6 万个文件的真实素材库（机械盘，F:）上实测：

| 动作 | 耗时 |
|---|---|
| 扫描登记（遍历目录，不取图） | 约 20 秒 |
| 建库（取图 + 向量化） | ~30 文件/s（6 进程），10 万文件约 1 小时 |
| 单次检索（3 万条向量） | 3~10 ms |
| 查询开销 | 主要是首次渲染缩略图，之后有磁盘缓存 |

> 机械盘上进程越多越慢（随机寻道），6 进程是甜点；固态盘可以开到 14。

## 开源组件

| 组件 | 用途 | 许可 |
|---|---|---|
| [DINOv2 ViT-S/14](https://huggingface.co/facebook/dinov2-small)（Meta AI） | 图像向量化 | Apache-2.0 |
| ONNX Runtime（Microsoft） | 模型推理 | MIT |
| [PyMuPDF / MuPDF](https://pypi.org/project/pymupdf/)（Artifex） | PDF、AI 渲染 | **AGPL-3.0** |
| Pillow | 图片解码 | HPND |
| psd-tools | PSD 缩略图 | MIT |
| pillow-heif / libheif | HEIC 解码 | BSD-3 / LGPL-3 |
| NumPy | 向量运算 | BSD-3-Clause |

> **分发注意**：PyMuPDF / MuPDF 是 AGPL-3.0。自己用不受影响；一旦对外分发安装包，需要满足 AGPL（开源本项目）或向 Artifex 购买商业许可。想绕开可以换 pdfium（宽松许可），但要自行实现 PDF 渲染。

## 数据与隐私

- 索引、缩略图缓存、设置全部在本机，默认在 `data/`
- 可用 `data/storage.json` 或在界面里把索引目录迁到别的盘
- 除了首次下载模型，运行时不会发起任何外部请求
- 剪贴板读取走一个独立的 PowerShell 子进程，卡住也不会冻结界面

## 已知限制

- 结果只做粗排，需要人眼确认；白底线稿、纯文字页这类近重复内容区分度低
- 不支持 INDD（InDesign 没有开源渲染器）
- 只按页取图，不做局部裁切匹配——截一小块时命中率会下降
- 目前只有 Windows 版（剪贴板、盘符、Edge 应用窗口都依赖 Windows）

## 开发

界面是"设计稿 → 生成"的流程：

```powershell
# 改 design/prototype.html，然后重新生成 app/ui/index.html
python tools/build_ui.py

# 检查有没有"没接事件"的按钮
python tools/audit_controls.py

# 生成演示素材（截图用，不含任何真实文件）
python tools/make_demo.py D:\demo-assets
```

演示实例（不碰你自己的索引）：

```powershell
$env:TYL_DATA_DIR="D:\demo-data"; $env:TYL_PORT="8766"; python run.py
```

## License

代码以 MIT 发布，见 [LICENSE](LICENSE)。注意上面列出的第三方依赖许可。
