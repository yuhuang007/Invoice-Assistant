<div align="center">

# 发票整理器 · V1.1.5

**给工作室用的离线发票整理工具。**

**[下载 Windows 免安装版](https://github.com/yuhuang007/Invoice-Assistant/releases/download/V1.1.5/Invoice-Assistant-V1.1.5-Windows-x64.zip)**　·　[下载图文操作手册](https://github.com/yuhuang007/Invoice-Assistant/releases/download/V1.1.5/Invoice-Assistant-V1.1.5-Illustrated-Guide-zh-CN.html)　·　[版本发布页](https://github.com/yuhuang007/Invoice-Assistant/releases/tag/V1.1.5)

![V1.1.5 浅色发票管理界面：核对开票方、票号、金额和已勾选数量](docs/media/showcase-v115.png)

<sub>Windows 64 位 · 无需安装或登录 · 界面示意使用虚构数据，下载包不预置记录</sub>

</div>

## 导入与查重

一次选中多份 PDF 或图片，合并 PDF 也能按张识别。遇到重复发票时，可以只导入新票、把重复件单独留下，或取消本次导入。

<p align="center"><img src="docs/media/guide-duplicate-choice.png" width="430" alt="实际查重窗口：仅导入未重复、全部导入或取消导入"></p>

## 绑到人，导成表

导入后随时绑定或更换人员，双击可修正识别结果。报销表自动去掉票面项目名的 `*分类*` 前缀；已导出、已报销的记录按批次折叠。

![由软件导出的 Excel 节选，展示项目、票号、金额和汇总](docs/media/guide-export-result.png)

**开始使用：**完整解压下载包，双击 `发票整理器.exe`。发票、人员和报销记录都保存在本机。

## 日常整理更顺手

右上角可切换深浅主题。在发票、人员或竞赛栏目页，按 `Ctrl+F` 可直接定位搜索框。发票列表实时显示勾选数量，切到其他页面再回来也会保留仍在列表中的勾选。

![V1.1.5 深色发票管理界面，右上角可切回浅色主题](docs/media/guide-appearance-v115.png)

## 版本记录

- **[V1.1.5](https://github.com/yuhuang007/Invoice-Assistant/releases/tag/V1.1.5)**：新增深浅主题、当前页快捷搜索和实时勾选计数，修复切页丢勾选，改善窄窗口下的列表显示。
- **[V1.1.4](https://github.com/yuhuang007/Invoice-Assistant/releases/tag/V1.1.4)**：新增按导入日期预览和清空记录，修复历史批次勾选及人员导入取消。
- **[V1.1.3](https://github.com/yuhuang007/Invoice-Assistant/releases/tag/V1.1.3)**：首次公开发布，包含离线识别、重复件处理和报销导出。

[查看完整开发记录](CHANGELOG.md)

<details>
<summary>从源码运行</summary>

```powershell
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe PySide6 rapidocr-onnxruntime openpyxl pypdfium2 pillow pyinstaller defusedxml
.venv\Scripts\python.exe run.py
```

打包入口：`powershell -ExecutionPolicy Bypass -File build\build.ps1`。源码许可尚未指定，[第三方组件与许可](THIRD_PARTY.md)单独列出。

</details>
