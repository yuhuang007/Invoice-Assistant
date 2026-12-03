# 发票整理器

[![发票整理器 V1.1.3 实机界面：顶部按报销状态筛选，下方集中核对发票](docs/media/readme-cover.png)](https://github.com/yuhuang007/Invoice-Assistant/releases/tag/V1.1.3)

**[下载 Windows 免安装版](https://github.com/yuhuang007/Invoice-Assistant/releases/download/V1.1.3/Invoice-Assistant-V1.1.3-Windows-x64.zip)** · [下载图文手册](https://github.com/yuhuang007/Invoice-Assistant/releases/download/V1.1.3/Invoice-Assistant-V1.1.3-Guide-zh-CN.html) · [版本发布页](https://github.com/yuhuang007/Invoice-Assistant/releases/tag/V1.1.3)

Windows 64 位 · 无需安装或登录 · 首次启动没有业务记录

## 从发票到报销表

1. **导入。** 一次选择多份 PDF 或图片；同一个 PDF 中的多张发票也能分别识别。
2. **核对。** 查看开票方、票号和价税合计，双击可修正。可以先导入，之后再给发票绑定或更换人员。
3. **导出。** 勾选发票生成报销单，或批量导出 Excel。已导出、已报销的票按批次折叠，首页只留未报销。

![真实查重弹窗：仅导入未重复、全部导入、取消导入](docs/media/readme-duplicates.png)

查重同时比对已有记录和本批文件。选「全部导入」时，重复件单独留待处理，不会多出一条待报销记录。

## 第一次打开

把下载的压缩包**完整解压**，双击 `发票整理器.exe`。发票和记录保存在本机；图里都是虚构演示数据，程序不会自带。换电脑前请备份实际使用的数据目录。

<details>
<summary>从源码运行</summary>

```powershell
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe PySide6 rapidocr-onnxruntime openpyxl pypdfium2 pillow pyinstaller defusedxml
.venv\Scripts\python.exe run.py
```

打包入口：`powershell -ExecutionPolicy Bypass -File build\build.ps1`。源码许可尚未指定，[第三方组件与许可](THIRD_PARTY.md)单独列出。

</details>
