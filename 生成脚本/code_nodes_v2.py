# -*- coding: utf-8 -*-
"""第二版新增的两个代码节点（源码以字符串形式提供给 build_workflow.py，同时可在本地直接测试）。"""

CODE_QUERY = r'''import json

RULES = [
    (("变道", "并线", "加塞", "变更车道"), "变道、并线、加塞时发生剐蹭 变更车道的机动车不得影响相关车道内行驶的机动车的正常行驶"),
    (("追尾", "后车", "没刹住", "刹不住", "跟车"), "追尾、后车撞前车、前车急刹被撞 后车应当与前车保持安全距离"),
    (("倒车",), "倒车时撞到车辆、行人或物体 机动车倒车时应当察明车后情况"),
    (("掉头",), "掉头时与其他车辆相撞 不得妨碍正常行驶的其他车辆"),
    (("车门", "开门"), "开车门撞到车辆或骑车人 开关车门不得妨碍其他车辆和行人通行"),
    (("左转", "右转", "转弯"), "转弯车与直行车相撞、左转与右转相撞 转弯的机动车让直行的车辆、行人先行"),
    (("红灯", "绿灯", "信号灯", "闯灯"), "有信号灯路口 一方闯红灯 绿灯亮时转弯的车辆不得妨碍被放行的直行车辆"),
    (("没有红绿灯", "无信号", "没有信号灯", "无红绿灯"), "无信号灯、无交警的路口相撞 让右方道路的来车先行"),
    (("行人", "电动车", "电动自行车", "自行车", "骑车", "非机动车"), "机动车撞到行人、电动自行车、自行车 机动车与非机动车驾驶人、行人之间发生交通事故"),
    (("起步", "驶离", "停车位", "车位", "并入"), "驶离停车地点时应当提前开启左转向灯 变更车道的机动车不得影响相关车道内行驶的机动车的正常行驶"),
    (("超车",), "超车时发生碰撞 不得超车"),
    (("酒",), "一方饮酒、醉酒、无证驾驶、无牌车辆"),
    (("逃逸", "跑了", "开走", "离开现场"), "一方逃逸、破坏现场、伪造证据"),
    (("停车", "停放", "违停"), "撞到停放的车辆、违法停车被撞"),
    (("争议", "都说", "各说", "不承认"), "双方说法不一致、没有影像、事实无法核实 迅速报警"),
]


def main(args: dict) -> dict:
    facts = args.get('facts') or ''
    text = facts.strip().strip("`").strip()
    if text.startswith("json"):
        text = text[4:].strip()
    try:
        f = json.loads(text)
        blob = json.dumps(f, ensure_ascii=False)
    except Exception:
        f, blob = {}, text
    parts = []
    for keys, phrase in RULES:
        if any(k in blob for k in keys):
            parts.append(phrase)
    loc = str(f.get("location_type") or "")
    if "路口" in loc and not any("交叉路口" in p for p in parts):
        parts.append("交叉路口 通行规定")
    my = str((f.get("my_vehicle") or {}).get("action") or "")
    ot = str((f.get("other_party") or {}).get("action") or "")
    head = "，".join(x for x in (loc, "我方" + my if my else "", "对方" + ot if ot else "") if x)
    query = (head + "。" if head else "") + "；".join(parts or ["交通事故 责任认定 当事人的行为对发生交通事故所起的作用以及过错的严重程度"])
    return {"raw_output": query[:400]}
'''

CODE_REPORT = r'''import json


def _load(s):
    s = (s or "").strip().strip("`").strip()
    if s.startswith("json"):
        s = s[4:].strip()
    try:
        return json.loads(s)
    except Exception:
        return {}


def _lines(v):
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    v = str(v or "").strip()
    return [v] if v else []


def main(args: dict) -> dict:
    a = _load(args.get('analysis_checked'))
    advice = "".join(str(args.get(k) or "") for k in ("adv_a", "adv_b", "adv_c")).strip()
    safety = str(args.get('safety_notes') or "").strip()
    report = str(args.get('citation_report') or "").strip()
    rt = str(args.get('result_type') or a.get("result_type") or "责任争议")
    out = []
    if safety and safety != "无":
        out += ["## 🚨 先确保安全", ""] + ["- " + s for s in safety.split("\n") if s.strip()] + [""]
    out += ["## 📋 事故经过", "", str(a.get("summary") or "（未能整理出事故经过，请补充描述）"), ""]
    out += ["## ⚖️ 初步责任分析", "", f"**分类：{rt}**　**倾向：{a.get('tendency') or '暂无法判断'}**", ""]
    for label, key in (("通行权", "right_of_way"), ("注意与避让义务", "duty_of_care"), ("因果关系", "causation")):
        if a.get(key):
            out.append(f"- **{label}**：{a.get(key)}")
    out += ["", f"## 📖 法规依据（{report or '无引用'}）", ""]
    cites = a.get("citations") or []
    if not cites:
        out.append("知识库中未检索到直接对应的条款。")
    for i, c in enumerate(cites, 1):
        line = f"{i}. **{c.get('law', '')} {c.get('article', '')}**"
        if c.get("quote"):
            line += f"：“{c.get('quote')}”"
        if c.get("why"):
            line += f"——{c.get('why')}"
        if not c.get("verified", True):
            line += "（未在检索原文中核实，仅供参考）"
        out.append(line)
    unc, ev = _lines(a.get("uncertain_points")), _lines(a.get("evidence_needed"))
    if unc or ev:
        out += ["", "## ❓ 尚不确定的事实", ""] + ["- " + x for x in unc]
        if ev:
            out += ["", "**可以澄清这些事实的证据：**", ""] + ["- " + x for x in ev]
    out += ["", "## ✅ 接下来怎么做", "", advice or "（未生成处理清单）"]
    dl = str(args.get('deadlines') or "").strip()
    if dl:
        out += ["", "## 🗓️ 关键时限", "", dl]
    docs = str(args.get('documents') or "").strip()
    if docs:
        out += ["", "## 📄 可直接使用的材料", "", docs]
    out += ["", "---",
            "本结果为非官方初步分析，正式责任以公安机关交通管理部门出具的道路交通事故认定书为准。"]
    return {"report": "\n".join(out)}
'''

ADVICE_ONLY = """本次事故的初步分类是【{kind}】。根据事故要素、责任分析和检索到的处置指引，写一份按先后顺序执行的处理清单。

要求：
- 只输出编号清单本身（1. 2. 3. ……），不要标题，不要复述事故经过和责任分析，不超过 10 步，每步不超过 60 字。
- 【安全提示】不为“无”时，前两步必须是安全和报警相关的动作。
- 每一步都是用户能马上照做的动作，例如“站在车后 20 米拍远景，拍清车道线和信号灯”，不要写“注意收集证据”这类空话。
- 涉及时限的（48 小时报险、3 日内申请复核、10 日内申请调解）写明时限和依据。
- 只引用【处置指引】里出现的条款和数字，没有的就不写。
{extra}
【事故要素】{{{{facts}}}}
【责任分析】{{{{analysis_checked}}}}
【安全提示】{{{{safety_notes}}}}
【处置指引】{{{{guide_chunks}}}}"""

EXTRA = {"我方责任": "- 侧重：主动报险、配合对方定损、保留赔付凭证；可能的违法处罚只引用指引中的条款。",
         "对方责任": "- 侧重：要求对方报险并记下保单号、自己先定损、对方不履行时的调解和诉讼途径。",
         "责任争议": "- 必须包含“不要在现场签字认责”，并针对每个不确定的事实写出能澄清它的取证动作。"}

CODE_DEADLINE = r'''import json
from datetime import datetime, timedelta

WEEK = "一二三四五六日"


def _now():
    # 运行环境为 UTC，换算为北京时间
    return datetime.utcnow() + timedelta(hours=8)


def _fmt(d, with_time=False):
    s = f"{d.month} 月 {d.day} 日（周{WEEK[d.weekday()]}）"
    return s + d.strftime(" %H:%M") if with_time else s


def _add_workdays(d, n):
    # 程序规定第一百一十二条：日指工作日，不包括节假日。此处只跳过周六周日，法定节假日需顺延。
    cur = d
    while n > 0:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            n -= 1
    return cur


def main(args: dict) -> dict:
    must = str(args.get('must_report') or '') == '是'
    rt = str(args.get('result_type') or '')
    now = _now()
    rows = []
    if must or rt == "责任争议":
        rows.append(("报警（122）", "立即", "现在", "《道路交通事故处理程序规定》第十三条；《道路交通安全法实施条例》第八十六条"))
    else:
        rows.append(("拍照固定证据后撤离现场", "立即", "现在", "《道路交通事故处理程序规定》第十九条"))
    rows.append(("通知保险公司报案", "事故发生后 48 小时内", _fmt(now + timedelta(hours=48), True), "多数机动车保险条款的约定，以保单为准"))
    ren = _add_workdays(now, 10)
    rows.append(("交警制作事故认定书（报警处理时）", "现场调查之日起 10 个工作日内", "最晚约 " + _fmt(ren), "《道路交通事故处理程序规定》第六十二条"))
    rows.append(("对认定书有异议，申请复核", "认定书送达之日起 3 个工作日内", "若 " + _fmt(ren) + " 送达，最晚 " + _fmt(_add_workdays(ren, 3)), "《道路交通事故处理程序规定》第七十一条，同一事故复核以一次为限"))
    rows.append(("申请交警调解赔偿", "收到认定书之日起 10 个工作日内，双方一致书面申请", "若 " + _fmt(ren) + " 收到，最晚 " + _fmt(_add_workdays(ren, 10)), "《道路交通事故处理程序规定》第八十六条"))
    lines = ["| 事项 | 期限 | 按今天推算 | 依据 |", "|---|---|---|---|"]
    lines += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in rows]
    lines.append("")
    lines.append(f"按事故发生在今天（{_fmt(now, True)}）推算。程序规定所称的“日”指工作日、不含节假日（第一百一十二条），上表只跳过了周末，遇法定节假日请顺延；认定书以实际送达日期为准。")
    return {"deadlines": "\n".join(lines)}
'''

CODE_DOCS = r'''import json


def _load(s):
    s = (s or "").strip().strip("`").strip()
    if s.startswith("json"):
        s = s[4:].strip()
    try:
        return json.loads(s)
    except Exception:
        return {}


def _v(x, blank="________"):
    x = "" if x is None else str(x).strip()
    return blank if x in ("", "null", "None", "未提及", "未知", "不确定", "图片中无法确认") else x


def main(args: dict) -> dict:
    f = _load(args.get('facts'))
    a = _load(args.get('analysis_checked'))
    rt = str(args.get('result_type') or a.get("result_type") or "")
    must = str(args.get('must_report') or '') == '是'
    my = f.get("my_vehicle") or {}
    ot = f.get("other_party") or {}
    injury = str(f.get("injury") or "")
    hurt = any(k in injury for k in ("伤", "死亡", "送医")) and not any(k in injury for k in ("无人受伤", "没人受伤", "无伤亡"))
    shape = "、".join(x for x in (("我方" + str(my.get("action"))) if my.get("action") else "", ("对方" + str(ot.get("action"))) if ot.get("action") else "") if x) or "________"
    tendency = _v(a.get("tendency"), "暂无法判断")
    out = []
    can_self = not must and not hurt and rt != "责任争议"
    if can_self:
        out += ["### 道路交通事故自行协商协议书（草稿）", "",
                "按《道路交通事故处理程序规定》第二十一条的必备内容预填。横线处请双方现场核对填写，确认无误后共同签名，各执一份。", "",
                "| 项目 | 内容 |", "|---|---|",
                f"| 事故时间 | {_v(f.get('time'), '____年__月__日__时__分')} |",
                f"| 事故地点 | ________（{_v(f.get('location_type'), '路段类型未提及')}） |",
                f"| 天气 | {_v(f.get('weather_road'))} |",
                f"| 当事人甲（我方） | 姓名 ________　驾驶证号或身份证号 ________　联系电话 ________ |",
                f"| 甲方车辆 | 种类 {_v(my.get('type'))}　号牌 ________　保险公司 ________　保险凭证号 ________ |",
                f"| 当事人乙（对方） | 姓名 ________　驾驶证号或身份证号 ________　联系电话 ________ |",
                f"| 乙方车辆 | 种类 {_v(ot.get('type'))}　号牌 ________　保险公司 ________　保险凭证号 ________ |",
                f"| 事故形态 | {shape} |",
                f"| 碰撞部位 | {_v(f.get('collision'))} |",
                f"| 当事人的责任 | 双方协商确定：________（路鉴初步倾向：{tendency}，仅供参考） |",
                "| 赔偿方式 | □ 当事人自行赔偿　□ 到投保的保险公司办理（第二十二条） |",
                "| 签名 | 甲方 ________　乙方 ________　日期 ________ |", ""]
    else:
        why = "有人员受伤" if hurt else ("属于必须报警的情形" if must else "双方对责任存在争议")
        out += [f"本次事故{why}，不适用自行协商，请勿签署任何认责协议，由交警处理。下面的信息单可在报警和报险时直接使用。", ""]
    out += ["### 报警与保险报案信息单", "",
            "| 项目 | 内容 |", "|---|---|",
            f"| 出险时间 | {_v(f.get('time'), '________')} |",
            f"| 出险地点 | ________（{_v(f.get('location_type'), '路段类型未提及')}） |",
            f"| 事故经过 | {_v(a.get('summary'))} |",
            f"| 碰撞部位 | {_v(f.get('collision'))} |",
            f"| 人员伤亡 | {_v(injury, '未说明')} |",
            f"| 是否报警 | {'是，已/应拨打 122' if (must or rt == '责任争议') else '否，双方自行协商'} |",
            f"| 对方车辆 | {_v(ot.get('type'))}，号牌 ________，保险公司 ________ |",
            f"| 初步责任倾向 | {tendency}（非官方意见，以交警认定或协商结果为准） |",
            "| 已留存证据 | □ 远景照片　□ 两车位置照片　□ 碰撞部位近景　□ 对方证件和保单　□ 行车记录仪原始视频　□ 目击者联系方式 |", ""]
    return {"documents": "\n".join(out)}
'''
