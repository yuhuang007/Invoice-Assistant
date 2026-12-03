<div align="center">

# 发票整理器 · V1.1.3

**把发票归到人，把明细导成表。**

面向工作室和小团队的 Windows 发票整理工具。<br>
本地识别 PDF 和图片、按人员归类、批量生成报销 Excel，全程离线。

[下载 Windows 免安装版](https://github.com/yuhuang007/Invoice-Assistant-/releases/download/V1.1.3/Invoice-Assistant-V1.1.3-Windows-x64.zip) · [发布页](https://github.com/yuhuang007/Invoice-Assistant-/releases/tag/V1.1.3) · [使用说明](使用说明.html)

**Windows 64 位 · 免安装 · 首次启动为空白**

<img src="docs/media/invoices.png" alt="发票管理首页：按状态查看、批量导入、关联人员和生成报销单" width="100%">

<sub>界面截图使用虚构数据，下载包不包含这些记录。</sub>

</div>

## 开始使用

1. 下载 Windows 压缩包，完整解压后双击 `发票整理器.exe`。无需安装 Python。
2. 点「导入发票」，可一次选多个 PDF 或图片；一份 PDF 里有多张票也可拆开识别。
3. 核对识别结果并绑定人员，勾选要报销的发票后生成报销单或批量导出。

## 功能与特色

- **批量识别：**读取 PDF 文本，扫描件和图片也可离线识别。识别结果可手动修正。
- **人员归属：**从 Excel 导入人员名单，发票导入后仍可绑定或更换人员。
- **报销导出：**使用空白内置模板或自定义模板，自动去掉项目名星号里的分类；已导出、已报销分别按批次折叠。

### 重复发票，先确认再导入

同时检查已有记录和本批文件。发现重复时可选「全部导入」「仅导入未重复」或「取消导入」，留下的重复件单独处理，不计入待报销。

<p align="center"><img src="docs/media/duplicates.png" alt="发现重复发票时，可全部导入、仅导入未重复或取消" width="380"></p>

发票原件和记录保存在本机，不需要账号。换电脑或升级前请备份程序的 `data` 目录；配置过其他数据路径时，请备份实际使用的目录。

## 从源码运行

```powershell
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe PySide6 rapidocr-onnxruntime openpyxl pypdfium2 pillow pyinstaller defusedxml
.venv\Scripts\python.exe run.py
```

打包：`powershell -ExecutionPolicy Bypass -File build\build.ps1`。`samples/` 中只有虚构的测试样例，不随免安装版分发。

源码许可尚未指定；第三方依赖见[组件与许可](THIRD_PARTY.md)。
