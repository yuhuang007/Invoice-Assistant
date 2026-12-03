# 第三方组件

Windows 免安装包含 Python、PySide6 / Qt、RapidOCR 及其模型、ONNX Runtime、PDFium / pypdfium2、openpyxl、Pillow、NumPy、OpenCV 和它们的依赖。各组件仍适用其原许可；随包提供的许可文本在 `第三方许可` 文件夹。

- [Python](https://www.python.org/downloads/release/python-31213/)
- [Qt for Python 6.11.2 源码](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.2-src/)
- [Qt 6.11.2 源码](https://download.qt.io/official_releases/qt/6.11/6.11.2/single/)
- [RapidOCR](https://github.com/RapidAI/RapidOCR) · [ONNX Runtime](https://github.com/microsoft/onnxruntime)
- [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) · [PyInstaller](https://github.com/pyinstaller/pyinstaller)

Qt 动态库保留在 `_internal` 目录中，不与应用程序静态链接。
