"""生成演示和测试用的样例文件。内容均为虚构。"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

APPLICATION_TEXT = [
    "奖学金申请书",
    "一、基本情况",
    "本人是信息学院二年级学生，入学以来学习认真，各门课程成绩良好，上一学年综合测评位列专业前百分之十。",
    "二、申请理由",
    "在学习之外，本人积极参加志愿服务，累计服务时长超过八十小时，并担任班级学习委员，协助同学解决课程中的困难。",
    "本人家庭经济条件一般，希望通过奖学金减轻家庭负担，把更多时间投入到学习和实践中。",
    "三、今后计划",
    "如果获得奖学金，本人将继续保持良好的学习状态，并在下一学年参加学科竞赛，争取取得更好的成绩。",
]


REGISTRATION_INFO = [
    "活动报名信息",
    "姓名：林晓",
    "学号：20240001",
    "学院：信息学院",
    "手机：13800000000",
    "邮箱：linxiao@example.test",
    "场次：下午场",
    "无障碍支持：需要",
    "备注：希望提供读屏软件可用的电子版材料。",
]


def make_registration_info(path: Path) -> None:
    """生成一份报名用的个人材料。姓名、学号、手机、邮箱均为虚构。"""
    document = Document()
    for line in REGISTRATION_INFO:
        document.add_paragraph(line)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))


def _add(document, text: str, font: str, size: float, align=None) -> None:
    paragraph = document.add_paragraph()
    run = paragraph.add_run(text)
    run.font.name = font
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), font)
    run.font.size = Pt(size)
    if align is not None:
        paragraph.alignment = align


GRANT_TEXT = [
    "助学金申请书",
    "一、家庭情况",
    "本人来自一个四口之家，父母务农，家庭年收入有限，弟弟正在读高中，家中需要同时负担两个孩子的学费。",
    "二、在校表现",
    "入学以来本人按时上课，认真完成作业，上学期各门课程全部通过，并利用课余时间在图书馆勤工助学。",
    "三、申请说明",
    "本人申请本学年的助学金，用于支付住宿费和教材费。",
    "获得资助后，本人会合理使用每一笔钱，并在力所能及的范围内帮助有同样困难的同学。",
]


def make_bad_application(path: Path, texts: list[str] | None = None) -> None:
    """生成一份版式有问题的申请书：这些问题用读屏软件是听不出来的。

    问题包括：标题没有居中、字体字号混乱、正文没有首行缩进、单倍行距、
    页边距不对、段落之间夹着空行。
    """
    document = Document()
    section = document.sections[0]
    section.top_margin = section.bottom_margin = Cm(2.0)
    section.left_margin = section.right_margin = Cm(2.0)
    for element in list(document.element.body):
        if element.tag == qn("w:p"):
            document.element.body.remove(element)

    title, *rest = texts or APPLICATION_TEXT
    _add(document, title, "宋体", 14, WD_ALIGN_PARAGRAPH.LEFT)
    document.add_paragraph()
    sizes = [12, 14, 10.5]
    fonts = ["宋体", "楷体", "微软雅黑"]
    body_index = 0
    for text in rest:
        if text[1] == "、":
            _add(document, text, "宋体", 12)
        else:
            _add(document, text, fonts[body_index % 3], sizes[body_index % 3])
            body_index += 1
            if body_index == 2:
                document.add_paragraph()
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))
