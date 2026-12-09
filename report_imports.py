"""实训报告与参考答案的文本提取。"""

import io
import json
import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree


MAX_FILE_BYTES = 50 * 1024 * 1024


def windows_ocr(extension, data, pages=None):
    if os.name != "nt":
        raise ValueError("图片和扫描页需要 Windows 文字识别，也可以手动粘贴正文。")
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / ("report" + extension)
        source.write_bytes(data)
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        arguments = [str(shell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                     "-File", str(Path(__file__).with_name("ocr.ps1")), "-SourceFile", str(source)]
        if pages is not None:
            arguments += ["-PageList", ",".join(str(index) for index in pages)]
        result = subprocess.run(arguments, capture_output=True, encoding="utf-8",
                                errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        if "OCR_LANGUAGE" in result.stderr:
            raise ValueError("请在 Windows 语言设置中安装中文的光学字符识别组件，或直接粘贴正文。")
        raise ValueError("系统未能识别文件，请换清晰的图片，或粘贴正文。")
    return [re.sub(r"(?<=[\u3400-\u9fff])[ \t]+(?=[\u3400-\u9fff])", "", line)
            for line in json.loads(result.stdout)]


def docx_text(content):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        document = ElementTree.fromstring(archive.read("word/document.xml"))
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs = []
    for paragraph in document.iter(ns + "p"):
        parts = []
        for node in paragraph.iter():
            if node.tag == ns + "t":
                parts.append(node.text or "")
            elif node.tag in (ns + "br", ns + "cr"):
                parts.append("\n")
            elif node.tag == ns + "tab":
                parts.append("\t")
        paragraphs.append("".join(parts))
    return "\n".join(paragraphs)


def pdf_text(content):
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(content))
    pages = [page.extract_text() or "" for page in reader.pages]
    # 页码等零星字不应遮住本页扫描正文。仅有文字的短页仍保留原文。
    scans = [index for index, text in enumerate(pages)
             if len(re.sub(r"\s", "", text)) < 30 and reader.pages[index].images.keys()]
    if scans:
        recognized = windows_ocr(".pdf", content, scans)
        for index, result in zip(scans, recognized):
            if result.strip():
                pages[index] = result
    return "\n\n".join(page.strip() for page in pages if page.strip())


def read_plain_text(content):
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("gb18030")


def extract_text(name, content):
    if len(content) > MAX_FILE_BYTES:
        raise ValueError("单个文件上限为 50 MB，请缩小文件后重新选择。")
    extension = Path(name).suffix.lower()
    try:
        if extension in (".txt", ".md"):
            text = read_plain_text(content)
        elif extension == ".docx":
            text = docx_text(content)
        elif extension == ".pdf":
            text = pdf_text(content)
        elif extension in (".png", ".jpg", ".jpeg"):
            text = windows_ocr(extension, content)[0]
        else:
            raise ValueError("请选择 PDF、DOCX、TXT、Markdown 或 PNG/JPG。旧版 Word 文件可另存为 DOCX。")
    except ValueError:
        raise
    except Exception as error:
        raise ValueError("文件未能读取。请检查格式，或直接粘贴正文。") from error
    if not text.strip():
        raise ValueError("文件中没有识别到文字，请选用清晰的文件或手动粘贴正文。")
    return text.strip()
