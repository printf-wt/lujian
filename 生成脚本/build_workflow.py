# -*- coding: utf-8 -*-
"""根据《工作流设计.md》生成 AgentArts 工作流 JSON（workflow_details），并输出一段可在浏览器中执行的 JS。
用法：python build_workflow.py  -> 生成 ../平台配置/workflow_details.json 和 put_workflow.js
"""
import json, os, re
from code_nodes_v2 import CODE_QUERY, CODE_REPORT, ADVICE_ONLY, EXTRA, CODE_DEADLINE, CODE_DOCS

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
DOC = open(os.path.join(PROJ, "工作流设计.md"), encoding="utf-8").read()
OUT = os.path.join(PROJ, "平台配置")
os.makedirs(OUT, exist_ok=True)

WF_ID = "e5d58238-78b6-4adc-a5af-0d298c18224b"
KB_LAW = {"id": "f696ea4ed2f343038240b6381e9fc8f4", "name": "交通法规库",
          "description": "道路交通安全法、实施条例、事故处理程序规定全文及责任判定要点。"}
KB_GUIDE = {"id": "5bc6e3e9d39b488db062accadaf5090a", "name": "事故处置指引库",
            "description": "事故现场处置、取证、保险理赔、事故认定复核与赔偿争议处理指引"}

def model(name, dep):
    return {"openai": "maasv2", "model_name": name, "model_type": "LLM", "model": dep, "model_deployment_id": dep}

GLM = model("glm-5.4", "maas-ff30dd72-9491-4cb0-8445-0336aff8a98a")
FAST = model("deepseek-v4.1-flash-1017", "maas-2559903f-267c-4b6b-9a13-797b106e4c50")
GLM52 = model("glm-5.2", "maas-1d0bf6e7-4c93-4622-a5b6-4b2f8c6195e0")


def section(title_prefix):
    i = DOC.index(title_prefix)
    j = DOC.find("\n## ", i + 1)
    return DOC[i:j if j > 0 else None]


def blocks(sec, lang=""):
    return re.findall(r"```" + lang + r"\n(.*?)\n```", sec, re.S)


# ---------- 通用构造 ----------
def ref(node, var, source="user"):
    return {"type": "ref", "content": {"ref_node_id": node, "ref_var_name": var, "source": source}}


def inp(name, value, typ="string", desc=""):
    return {"name": name, "type": typ, "description": desc, "required": True, "source": "user",
            "reflection": False, "value": value, "refWithout": False}


def lit(text):
    return {"type": "literal", "content": text, "hint": ""}


def out(name, typ="string", desc="", gen=False):
    return {"name": name, "type": typ, "description": desc, "required": True, "source": "user", "reflection": False,
            "value": ({"type": "generated", "content": None, "hint": "", "default": ""} if gen else
                      {"type": "literal", "content": "", "hint": ""})}


def llm(nid, name, inputs, system, template, temperature=0.2, history=False, max_tokens=8192, mdl=None, stream=False):
    return {"id": nid, "type": "LLM", "name": name, "inputs": inputs,
            "outputs": [out("raw_output", desc="该节点原始输出")],
            "configs": {"top_p": 0.5, "history_size": 6, "frequency_penalty": 0, "response_format": "text",
                        "stream": stream, "max_tokens": max_tokens, "template_content": template,
                        "temperature": temperature, "model": mdl or GLM, "system_prompt": system,
                        "enable_history": history, "enable_thinking": False, "isDefaultName": False}}


def code(nid, name, inputs, outputs, src):
    return {"id": nid, "type": "Code", "name": name, "inputs": inputs,
            "outputs": [out(n, t, d, gen=True) for n, t, d in outputs],
            "configs": {"code": src, "isDefaultName": False, "exec_env": "local"}}


def kb(nid, name, query_value, repo, top_k=6):
    return {"id": nid, "name": name, "type": "KnowledgeRepo",
            "inputs": [{"name": "query", "type": "string", "description": "检索query", "required": True,
                        "source": "user", "reflection": False, "value": query_value}],
            "outputs": [KB_OUTPUT],
            "configs": {"search_mode": "mix", "extra_params": [], "isDefaultName": False, "repos": [repo],
                        "top_k": top_k, "show_source": False, "faq_threshold": 0.9, "retrieve_image": False,
                        "need_extras_faq_search": False, "recall_threshold": 0.3}}


def cond(node, var, value):
    return {"left": {"description": "", "name": "", "required": False, "value": ref(node, var), "source": "user",
                     "refWithout": False},
            "operator": "eq",
            "right": {"description": "", "name": "", "required": False, "value": lit(value), "source": "user",
                      "refWithout": False}}


def branch(nid, name, rules):
    """rules: [(branch_id, node, var, value)]，最后自动加 default。"""
    return {"id": nid, "name": name, "type": "Branch", "configs": {"isDefaultName": False},
            "branches": [{"id": bid, "configs": {"logic": "and", "conditions": [cond(n, v, val)]}}
                         for bid, n, v, val in rules] + [{"id": "default"}]}


def questioner(nid, name, question, fields):
    outs = [{"name": "USER_RESPONSE", "cn_name": "", "type": "string", "description": "用户最近一轮对话输入",
             "required": False, "source": "user", "reflection": False,
             "value": {"default": "", "type": "literal", "content": "", "hint": ""}, "validator": []},
            {"name": "STATUS", "cn_name": "", "type": "integer", "description": "提问器运行状态码",
             "required": False, "source": "user", "reflection": False,
             "value": {"default": "", "type": "literal", "content": "", "hint": ""}, "validator": []}]
    for fname, cn, desc in fields:
        outs.append({"name": fname, "cn_name": cn, "type": "string", "description": desc, "required": True,
                     "source": "user", "reflection": False,
                     "value": {"default": "", "type": "literal", "content": "", "hint": ""}, "validator": []})
    return {"id": nid, "name": name, "type": "Questioner", "inputs": [], "outputs": outs,
            "configs": {"template_anthropomorphic": False, "isDefaultName": False, "example_content": "",
                        "enum_visible": False, "max_tokens": 2048, "extra_prompt_for_fields_extraction":
                            "用户回答“不确定”“不知道”时，该字段填“不确定”，不要继续追问。",
                        "max_response": 3, "auto_ask_template": "", "rewrite_chain": [], "mode": "effect",
                        "top_p": 0.5, "extract_fields_from_response": True, "with_chat_history": False,
                        "temperature": 0.2, "question_content": question, "model": FAST,
                        "allow_node_break": False, "allow_node_confirm": False}}


KB_OUTPUT = {"name": "output_list", "type": "array", "description": "查询结果列表", "required": True, "source": "user",
             "reflection": False, "value": {"default": "", "type": "generated", "content": "", "hint": ""},
             "schema": {"name": "", "type": "object", "schema": [
                 {"name": n, "required": True, "description": d, "type": t, "source": "user",
                  "value": {"default": "", "type": "generated", "hint": "", "content": ""}}
                 for n, d, t in [("document_name", "文件名", "string"), ("subtitle", "子标题，文档段落信息", "string"),
                                 ("content", "检索内容", "string"), ("score", "匹配度得分", "number"),
                                 ("knowledge_base_id", "知识库ID", "string"), ("file_id", "文件ID", "string"),
                                 ("knowledge_base_type", "知识库类型", "string")]]}}

# ---------- 提示词与代码（从设计文档读取） ----------
s_extract = blocks(section("## 3. "))
SYS_EXTRACT, TPL_EXTRACT = s_extract[0].replace("5. 用户消息中", "5. 方向和相对位置（如“对方从我右边的路口过来”“从右侧车道向左变道”）必须原样写进对应的 action 或 lane_signal 字段，不要丢掉；“追尾了我的车”说明对方是后车、碰撞前在直行。\n6. 对话历史只用于补充本次描述中没有的信息；历史与本次描述冲突时，以本次描述为准，不要写进 conflicts。\n7. 用户消息中"),"事故描述：{{query}}"
CODE_CHECK_SRC = blocks(section("## 4. "), "python")[0]
TPL_MERGE = blocks(section("## 7. "))[0]
CODE_SAFETY_SRC = blocks(section("## 8. "), "python")[0]
TPL_REWRITE = blocks(section("## 9. "))[0]
s_ana = blocks(section("## 11. "))
SYS_ANALYSIS, TPL_ANALYSIS = s_ana[0], s_ana[1]
CODE_CITE_SRC = blocks(section("## 12. "), "python")[0]
ADVICE_PROMPT = blocks(section("## 14. "))[0]
REPORT_TEMPLATE = blocks(section("## 15. "))[0] if blocks(section("## 15. ")) else ""


def adapt(src, params):
    """把设计文档中的 def main(a, b) 改成平台要求的 def main(args: dict) -> dict。"""
    src = re.sub(r"def main\([^)]*\)\s*->\s*dict:", "def main(args: dict) -> dict:\n" +
                 "".join(f"    {p} = args.get('{p}') or ''\n" for p in params), src, count=1)
    return src


CODE_CHECK = adapt(CODE_CHECK_SRC, ["facts"]).replace(
    '"missing_code": code,', '"missing_code": str(code),').replace('        "facts_obj": f,\n', "")
CODE_SAFETY = adapt(CODE_SAFETY_SRC, ["facts"]).replace(
    'return {"must_report": len(notes) > 0, "safety_notes": "\\n".join(notes)}',
    'return {"must_report": "是" if notes else "否", "safety_notes": "\\n".join(notes) if notes else "无"}')
CODE_CITE = adapt(CODE_CITE_SRC, ["analysis", "law_chunks"]).replace(
    'for c in a.get("citations", []):', 'for c in [x for x in a.get("citations", []) if norm_article(x.get("article", ""))]:')
assert "if norm_article(x.get" in CODE_CITE

# 结果模板：每个处置分支直接输出完整报告
REPORT_RULES = """
输出要求：按下面的 Markdown 结构输出完整报告，不要输出其他内容，不要输出 JSON：

## 🚨 先确保安全
（【安全提示】为“无”时省略本节）

## 📋 事故经过
（来自【责任分析】的 summary）

## ⚖️ 初步责任分析
**分类：{分类}**　**倾向：{tendency}**
- 通行权：……
- 注意义务：……
- 因果关系：……

## 📖 法规依据（{核对结果}）
逐条列出 citations：法规名称 + 条号 + 原文摘录 + 与本案的关系。verified 为 false 的条款后面注明“（未在检索原文中核实，仅供参考）”。

## ❓ 尚不确定的事实
（uncertain_points 和 evidence_needed）

## ✅ 接下来怎么做
（按先后顺序编号的处理清单，不超过 12 步）

---
本结果为非官方初步分析，正式责任以公安机关交通管理部门出具的道路交通事故认定书为准。
"""


def advice_prompt(kind):
    p = ADVICE_PROMPT.replace("【我方责任 / 对方责任 / 责任争议】（三个分支各写对应的一项）", f"【{kind}】")
    p = p.replace("{{analysis_checked}}", "{{analysis_checked}}\n【条款核对结果】{{citation_report}}")
    return p + "\n" + REPORT_RULES


# ---------- 节点 ----------
S = "node_start"
nodes, edges, layouts = [], [], {}


def add(node, x, y):
    nodes.append(node); layouts[node["id"]] = {"x": x, "y": y}


def link(a, b, br=None):
    e = {"source": a, "target": b, "exception_branch": False}
    if br: e["branch"] = br
    edges.append(e)


START = {"id": S, "type": "Start", "name": "开始", "outputs": None}  # outputs 由调用方从现有工作流复制
add(START, 0, 400)

add(llm("n_extract", "①要素提取", [inp("query", ref(S, "query", "system"), desc="用户输入")],
        SYS_EXTRACT, TPL_EXTRACT, temperature=0.1, history=False, mdl=FAST), 430, 400)
link(S, "n_extract")

add(code("n_check", "③完整性检查", [inp("facts", ref("n_extract", "raw_output"))],
         [("missing_code", "string", "缺失编码0-7"), ("missing_desc", "string", "缺失字段说明")], CODE_CHECK), 860, 400)

add(code("n_safety0", "②早期安全判断", [inp("facts", ref("n_extract", "raw_output"))],
         [("must_report", "string", "是否必须报警"), ("safety_notes", "string", "安全提示")], CODE_SAFETY.replace('if notes else "无"', 'if notes else ""').replace("notes.append(\"", "notes.append(\"⚠️ ")), 860, 700)
link("n_extract", "n_safety0")
link("n_safety0", "n_check")
rules = [("if" if c == 0 else f"elif_{c}", "n_check", "missing_code", str(c)) for c in range(8)]
add(branch("n_gap", "④缺失分流", rules), 1290, 400)
link("n_check", "n_gap")

F_MY = ("my_action", "我方车辆动作", "碰撞前我方车辆在做什么：直行/左转/右转/掉头/向左变道/向右变道/倒车/起步/停车静止/开关车门/其他/不确定")
F_OT = ("other_action", "对方车辆动作", "碰撞前对方在做什么：直行/左转/右转/掉头/变道/倒车/起步/停车/对方是行人或非机动车/其他/不确定")
F_IN = ("injury", "人员伤亡情况", "无人受伤/有人轻微受伤/有人受伤需送医/有人死亡/不确定")
Q = {1: ("我方动作", [F_MY]), 2: ("对方动作", [F_OT]), 3: ("双方动作", [F_MY, F_OT]), 4: ("伤亡情况", [F_IN]),
     5: ("我方动作+伤亡", [F_MY, F_IN]), 6: ("对方动作+伤亡", [F_OT, F_IN]), 7: ("三项全部", [F_MY, F_OT, F_IN])}
QTEXT = {"my_action": "碰撞前您的车在做什么？（直行、左转、右转、掉头、变道、倒车、起步、停车、开车门……）",
         "other_action": "碰撞前对方在做什么？（直行、转弯、掉头、变道、倒车……；如果对方是行人或电动车也请说明）",
         "injury": "有没有人受伤？（无人受伤 / 轻微受伤 / 需要送医 / 不确定）"}
merge_inputs = [inp("facts", ref("n_extract", "raw_output"))]
for c, (label, fields) in Q.items():
    qs = "为了判断责任和处理方式，还需要确认：\n" + "\n".join(f"{i + 1}. {QTEXT[f[0]]}" for i, f in enumerate(fields)) + \
         "\n不确定的话直接说“不确定”，不要猜测。"
    nid = f"n_q{c}"
    qn = questioner(nid, f"⑤-{c} 补全：{label}", "{{safety}}\n\n" + qs, fields)
    qn["inputs"] = [inp("safety", ref("n_safety0", "safety_notes"), desc="安全提示")]
    add(qn, 1720, (c - 1) * 480 - 400)
    link("n_gap", nid, f"elif_{c}")
    link(nid, "n_merge")
    merge_inputs.append(inp(f"a{c}", ref(nid, "USER_RESPONSE")))

TPL_MERGE2 = TPL_MERGE.replace("{{answers}}", "".join(f"{{{{a{c}}}}}" for c in range(1, 8)))
add(llm("n_merge", "⑥补充合并", merge_inputs,
        "你负责合并事故要素。没有补充内容时，原样输出已有要素 JSON。只输出 JSON。", TPL_MERGE2, temperature=0.0, mdl=FAST),
    2150, 1000)
link("n_gap", "n_merge", "if")
link("n_gap", "n_merge", "default")

add(code("n_safety", "⑦安全与报警判断", [inp("facts", ref("n_merge", "raw_output"))],
         [("must_report", "string", "是否必须报警"), ("safety_notes", "string", "安全提示")], CODE_SAFETY), 2580, 1000)
link("n_merge", "n_safety")

add(code("n_rewrite", "⑧检索词生成", [inp("facts", ref("n_merge", "raw_output"))],
         [("raw_output", "string", "检索用语")], CODE_QUERY), 3010, 1000)
link("n_safety", "n_rewrite")

add(kb("n_kb_law", "⑨法规检索", ref("n_rewrite", "raw_output"), KB_LAW, top_k=8), 3440, 1000)
link("n_rewrite", "n_kb_law")

add(llm("n_analysis", "⑩责任分析",
        [inp("facts", ref("n_merge", "raw_output")), inp("safety_notes", ref("n_safety", "safety_notes")),
         inp("law_chunks", ref("n_kb_law", "output_list"), typ="array")],
        SYS_ANALYSIS, TPL_ANALYSIS, temperature=0.2, mdl=FAST, max_tokens=3000), 3870, 1000)
link("n_kb_law", "n_analysis")

add(code("n_cite", "⑪条款核对",
         [inp("analysis", ref("n_analysis", "raw_output")), inp("law_chunks", ref("n_kb_law", "output_list"), typ="array")],
         [("result_type", "string", "我方责任/对方责任/责任争议"), ("analysis_checked", "string", "核对后的分析"),
          ("citation_ok", "boolean", "引用是否全部核实"), ("citation_report", "string", "核对结果")], CODE_CITE),
    4300, 1000)
link("n_analysis", "n_cite")

add(code("n_deadline", "⑫关键时限", [inp("must_report", ref("n_safety", "must_report")), inp("result_type", ref("n_cite", "result_type"))],
         [("deadlines", "string", "关键时限表")], CODE_DEADLINE), 4300, 1350)
link("n_cite", "n_deadline")
add(code("n_docs", "⑬文书生成", [inp("facts", ref("n_merge", "raw_output")), inp("analysis_checked", ref("n_cite", "analysis_checked")),
                                 inp("result_type", ref("n_cite", "result_type")), inp("must_report", ref("n_safety", "must_report"))],
         [("documents", "string", "协议书草稿与报案信息单")], CODE_DOCS), 4300, 1700)
link("n_deadline", "n_docs")
add(branch("n_split", "⑭责任分流", [("if", "n_cite", "result_type", "我方责任"),
                                     ("elif_1", "n_cite", "result_type", "对方责任")]), 4730, 1000)
link("n_docs", "n_split")

QUERIES = {"A": "我方责任 违法处罚 保险报案 配合定损 自行协商协议书 现场取证",
           "B": "对方责任 要求对方报险 定损 赔偿 调解 诉讼 现场取证",
           "C": "责任争议 必须报警 保全证据 行车记录仪 事故认定书 复核 三日"}
KIND = {"A": "我方责任", "B": "对方责任", "C": "责任争议"}
BR = {"A": "if", "B": "elif_1", "C": "default"}
end_inputs = []
for i, k in enumerate("ABC"):
    kid, aid = f"n_kb_{k}", f"n_adv_{k}"
    add(kb(kid, f"⑮-{k} 处置指引检索（{KIND[k]}）", lit(QUERIES[k]), KB_GUIDE, top_k=5), 5160, 600 + i * 500)
    link("n_split", kid, BR[k])
    add(llm(aid, f"⑮-{k} 处置建议（{KIND[k]}）",
            [inp("facts", ref("n_merge", "raw_output")), inp("analysis_checked", ref("n_cite", "analysis_checked")),
             inp("citation_report", ref("n_cite", "citation_report")),
             inp("safety_notes", ref("n_safety", "safety_notes")),
             inp("guide_chunks", ref(kid, "output_list"), typ="array")],
            "你是道路交通事故复盘助手“路鉴”，只负责写处理清单。", ADVICE_ONLY.format(kind=KIND[k], extra=EXTRA[KIND[k]]),
            temperature=0.3, mdl=FAST, max_tokens=1200, stream=True), 5590, 600 + i * 500)
    link(kid, aid)
    link(aid, "n_report")
    end_inputs.append(inp(f"adv_{k.lower()}", ref(aid, "raw_output")))

add(code("n_report", "⑯报告排版",
         end_inputs + [inp("analysis_checked", ref("n_cite", "analysis_checked")),
                       inp("citation_report", ref("n_cite", "citation_report")),
                       inp("result_type", ref("n_cite", "result_type")),
                       inp("safety_notes", ref("n_safety", "safety_notes")),
                       inp("deadlines", ref("n_deadline", "deadlines")),
                       inp("documents", ref("n_docs", "documents"))],
         [("report", "string", "完整研判报告")], CODE_REPORT), 6020, 1000)
link("n_report", "node_end")
end_inputs = [inp("report", ref("n_report", "report"))]

END = {"id": "node_end", "type": "End", "name": "结束", "inputs": end_inputs,
       "outputs": [{"name": "response_content", "type": "string", "description": "最终输出", "required": True,
                    "source": "system", "reflection": False, "value": {"type": "generated"}}],
       "configs": {"is_stream_out": True, "response_template": "{{report}}", "response_mode": "directResponse"}}
add(END, 6450, 1000)

for n in nodes:
    for i in n.get("inputs") or []:
        i["required"] = True

details = {"nodes": nodes, "edges": edges, "layouts": layouts}
json.dump(details, open(os.path.join(OUT, "workflow_details.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

js = """async () => {
  const D = %s;
  const ck = Object.fromEntries(document.cookie.split('; ').map(s => { const i = s.indexOf('='); return [s.slice(0, i), s.slice(i + 1)]; }));
  const H = {'content-type': 'application/json; charset=UTF-8', 'cftk': ck.cftk, 'region': 'cn-southwest-2', 'projectname': 'cn-southwest-2', 'agencyid': ck.agencyID, 'x-language': 'zh-cn', 'x-requested-with': 'XMLHttpRequest'};
  const url = '/agentarts/v1/studio/workflows/%s';
  const wf = await (await fetch(url, {headers: H})).json();
  delete wf.avatar;
  wf.name = '事故研判';
  wf.description = '提取事故要素、定向补全缺失信息、检索法规并核对引用条款，给出初步责任研判、处理清单、关键时限和可直接使用的协议书与报案信息单。';
  wf.workflow_details.description = wf.description;
  const start = wf.workflow_details.nodes.find(n => n.id === 'node_start');
  D.nodes.find(n => n.id === 'node_start').outputs = start.outputs;
  wf.workflow_details.nodes = D.nodes;
  wf.workflow_details.edges = D.edges;
  wf.workflow_details.layouts = D.layouts;
  const r = await fetch(url, {method: 'PUT', headers: H, body: JSON.stringify(wf)});
  return r.status + ' ' + (await r.text()).slice(0, 400);
}""" % (json.dumps(details, ensure_ascii=False), WF_ID)
open(os.path.join(OUT, "put_workflow.js"), "w", encoding="utf-8").write(js)
print("nodes", len(nodes), "edges", len(edges))
for n in nodes:
    if n["type"] == "Code":
        compile(n["configs"]["code"], n["id"], "exec")
print("code nodes compile OK")
