# -*- coding: utf-8 -*-
"""生成：作品信息收集表（替换作品相关各栏）、作品简介 PDF、操作说明 docx。
用法：python build_docs.py
"""
import os, sys, subprocess, html
from docx import Document
from docx.shared import Pt, Emu, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import content as C

ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))       # D:\华为ICT大赛
PROJ = os.path.abspath(os.path.join(HERE, ".."))             # 交通事故复盘助手
FIG = os.path.join(PROJ, "图")
FORM = os.path.join(ROOT, "【赛题2-模板1】创新赛-作品信息收集表-学校-队名-队长姓名-手机号 （初赛阶段）.docx")
FONT = "微软雅黑"
IMG_W = Emu(5256000)


def style_run(run, size=None, bold=False, color=None):
    run.font.name = FONT
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.insert(0, rfonts)
    for k in ("w:ascii", "w:eastAsia", "w:hAnsi"):
        rfonts.set(qn(k), FONT)
    if size:
        run.font.size = Pt(size)
    run.font.bold = bold or None
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


def fmt(p, before=0, after=4, center=False):
    pf = p.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.line_spacing = 1.2
    if center:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER


def write_items(cell_or_doc, items, first_para=None):
    """把内容项写入单元格或文档。"""
    def newp():
        nonlocal first_para
        if first_para is not None:
            p, first_para = first_para, None
            return p
        return cell_or_doc.add_paragraph()

    num = 0
    for it in items:
        kind = it[0]
        num = num + 1 if kind == "li" else 0
        if kind == "h":
            p = newp(); fmt(p, before=6, after=3)
            style_run(p.add_run(it[1]), size=11, bold=True)
        elif kind == "p":
            p = newp(); fmt(p)
            style_run(p.add_run(it[1]))
        elif kind == "li":
            p = newp(); fmt(p, after=2)
            p.paragraph_format.left_indent = Pt(16)
            p.paragraph_format.first_line_indent = Pt(-16)
            if len(it) >= 3:
                style_run(p.add_run(f"{num}. "))
                style_run(p.add_run(it[1]), bold=True)
                style_run(p.add_run("：" + it[2]))
            else:
                style_run(p.add_run(f"{num}. " + it[1]))
        elif kind == "img":
            p = newp(); fmt(p, before=4, after=0, center=True)
            p.add_run().add_picture(os.path.join(FIG, it[1]), width=IMG_W)
            cap = cell_or_doc.add_paragraph(); fmt(cap, after=6, center=True)
            style_run(cap.add_run(it[2]), size=9)
        elif kind == "shot":
            path = os.path.join(PROJ, it[1])
            p = newp(); fmt(p, before=4, after=0, center=True)
            p.add_run().add_picture(path, width=IMG_W)
            cap = cell_or_doc.add_paragraph(); fmt(cap, after=6, center=True)
            style_run(cap.add_run(it[2]), size=9)
        elif kind == "todo":
            p = newp(); fmt(p)
            style_run(p.add_run("【需补充】" + it[1] + "提交前删除本段。"), color="C00000")


def reset_cell(cell):
    tc = cell._tc
    for p in list(tc.iterchildren(qn("w:p"))):
        tc.remove(p)
    for t in list(tc.iterchildren(qn("w:tbl"))):
        tc.remove(t)
    return cell.add_paragraph()


def build_form():
    doc = Document(FORM)
    t = doc.tables[0]
    assert t.cell(10, 0).text.strip() == "作品名称" and t.cell(14, 0).text.strip() == "技术方案介绍"

    p = reset_cell(t.cell(10, 1)); style_run(p.add_run(C.NAME))
    write_items(t.cell(11, 1), C.FIELD, reset_cell(t.cell(11, 1)))
    write_items(t.cell(12, 1), C.TECH, reset_cell(t.cell(12, 1)))

    p = reset_cell(t.cell(13, 1)); fmt(p)
    style_run(p.add_run("1、方案的背景和价值，如应用场景和实际解决的问题等（500字以内）"), bold=True)
    write_items(t.cell(13, 1), C.INTRO)

    write_items(t.cell(14, 1), C.SCHEME, reset_cell(t.cell(14, 1)))
    p = t.cell(14, 1).add_paragraph(); fmt(p, before=10, after=4)
    style_run(p.add_run("十、方案效果（可量化指标、迭代过程与应用价值）"), size=11, bold=True)
    write_items(t.cell(14, 1), C.RESULT)

    write_items(t.cell(15, 1), C.SHOW, reset_cell(t.cell(15, 1)))
    doc.save(FORM)
    intro_len = sum(len(x[1]) for x in C.INTRO)
    print("作品信息收集表已更新：", FORM, "；作品介绍字数", intro_len)


def build_brief_pdf():
    paras = "".join(f"<p>{html.escape(x[1])}</p>" for x in C.INTRO)
    paras += f"<p>在线体验：{html.escape(C.APP_URL)}（使用华为云账号登录后即可对话）。</p>"
    page = f"""<html><head><meta charset="utf-8"><style>
@page {{ size: A4; margin: 25mm 25mm 25mm 25mm; }}
body {{ font-family: "Times New Roman", "SimSun", "宋体", serif; font-size: 12pt; line-height: 1.75; color:#000; }}
h1 {{ text-align:center; font-family:"SimHei","黑体",sans-serif; font-size:16pt; margin: 0 0 18pt; }}
p {{ text-indent: 2em; margin: 0 0 6pt; text-align: justify; }}
</style></head><body><h1>作品简介</h1>{paras}</body></html>"""
    src = os.path.join(HERE, "_brief.html")
    open(src, "w", encoding="utf-8").write(page)
    out = os.path.join(PROJ, f"爱莉希雅_{C.NAME.replace('——', '')}_作品简介.pdf")
    chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={out}", "file:///" + src.replace("\\", "/")],
                   check=True, capture_output=True)
    os.remove(src)
    print("作品简介：", out)


def build_guide():
    doc = Document()
    st = doc.styles["Normal"]; st.font.name = FONT; st.font.size = Pt(10.5)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    p = doc.add_paragraph(); fmt(p, after=12, center=True)
    style_run(p.add_run(f"《{C.NAME}》操作说明"), size=16, bold=True)

    def h(text):
        q = doc.add_paragraph(); fmt(q, before=10, after=4); style_run(q.add_run(text), size=12, bold=True)

    def para(text):
        q = doc.add_paragraph(); fmt(q, after=4); q.paragraph_format.first_line_indent = Pt(21)
        style_run(q.add_run(text))

    h("一、一分钟上手")
    para(f"打开网页应用 {C.APP_URL}（使用华为云账号登录）。首页有四个示例问题，点一下即可体验；也可以直接用自己的话描述事故：在哪里、双方当时在做什么（直行、转弯、变道、倒车、起步……）、撞到了哪里、有没有人受伤。可以附上现场照片或行车记录仪截图。")
    para("描述不完整也没关系：路鉴只会追问真正缺少的信息。遇到伤人、酒驾、对方逃逸、双方各执一词等情形，回复的第一行会先提醒报警。")
    h("二、你会得到一份什么样的报告")
    para("每份报告由八个部分组成，按需要出现：先确保安全；事故经过；初步责任分析（分类、倾向，以及通行权、注意与避让义务、因果关系三步推理）；法规依据（每一条都注明是否已在法规原文中核实）；尚不确定的事实（以及这些事实会如何改变结论）；接下来怎么做（不超过 10 步的清单）；关键时限（报险、认定书、复核、调解的具体截止日期）；可直接使用的材料（协商协议书草稿和报案信息单）。")
    para("协议书草稿只在可以自行协商时出现（无人受伤、无须报警、责任没有争议）；个人姓名、证件号、车牌等信息一律留空，请双方在现场核对后填写。不能自行协商时，报告会提醒不要签署任何认责协议，并只给出报案信息单。")
    h("三、推荐的体验路线")
    para("以下六个案例覆盖了路鉴的主要能力，建议每个案例新建一次对话，避免上一个案例的信息被带入。")
    for name, inp, look in C.GUIDE_TESTS:
        para(f"{name}：输入“{inp}”。看点：{look}")
    h("四、继续提问")
    para("拿到报告后，可以在同一对话里接着问处理细节，例如“交强险能赔多少”“快处快赔怎么操作”“对认定书不服怎么办”。路鉴会检索处置指引库作答，并注明依据。")
    h("五、请注意")
    para(f"{C.SHORT}给出的是非官方的初步意见，不能替代公安机关交通管理部门的事故认定，也不处理死亡事故、刑事责任和赔偿金额计算。截止日期按工作日推算，只跳过了周末，遇法定节假日需顺延，以实际送达日期为准。上传图片时请遮挡车牌和人脸。现场有人受伤或存在危险时，请先报警求助，确保安全。")
    out = os.path.join(PROJ, f"{C.NAME.replace('——', '')}操作说明.docx")
    doc.save(out)
    print("操作说明：", out)


if __name__ == "__main__":
    build_form()
    build_brief_pdf()
    build_guide()
